"""Skill CLI. Registration and trust changes are never offered by the HTTP API."""
from contextlib import closing

from . import profiles, skill_catalog, task_skills
from .core import Store, WorkflowError


def selection(parser):
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--skill", action="append", dest="skills", metavar="NAME", help="이번 작업에만 적용할 스킬. 여러 번 지정 가능")
    group.add_argument("--no-skills", action="store_const", const=[], dest="skills", help="이번 작업에서 스킬 사용 안 함")


def register(commands):
    root = commands.add_parser("skills", help="로컬 스킬 연결·추천·실행 설정")
    sub = root.add_subparsers(dest="operation", required=True)
    cmd = sub.add_parser("register", help="신뢰하는 스킬 폴더의 현재 버전을 원장에 등록")
    cmd.add_argument("path")
    cmd.add_argument("--mode", choices=skill_catalog.MODES, default="suggest")
    cmd.add_argument("--allow", action="append", help="허용할 이름을 여러 번 지정. 생략하면 현재 사용 가능한 전체")
    cmd.add_argument("--follow", action="store_true", help="허용한 이름의 로컬 변경을 새 작업에 자동 반영")
    sub.add_parser("set-mode").add_argument("mode", choices=skill_catalog.MODES)
    sub.add_parser("allow", help="허용 목록 교체").add_argument("names", nargs="+")
    sub.add_parser("scan").add_argument("--apply", action="store_true", help="로컬 변경 승인")
    sub.add_parser("sync", help="현재 로컬 버전 승인").add_argument("--pull", action="store_true",
        help="등록한 저장소의 깨끗한 main을 먼저 fast-forward")
    for op in ("list", "stats", "doctor"):
        sub.add_parser(op)
    cmd = sub.add_parser("suggest")
    cmd.add_argument("--profile")
    source = cmd.add_mutually_exclusive_group(required=True)
    source.add_argument("--goal")
    source.add_argument("--task", metavar="ID", help="진행 중인 작업의 목표와 실제 작업 폴더에서 추천")
    cmd.add_argument("--criterion", action="append", default=[])
    sub.add_parser("refresh", help="선택된 스킬 버전을 갱신하고 검사와 리뷰 초기화").add_argument("id")
    cmd = sub.add_parser("add")
    cmd.add_argument("id")
    cmd.add_argument("names", nargs="+")
    cmd = sub.add_parser("feedback")
    cmd.add_argument("id")
    group = cmd.add_mutually_exclusive_group(required=True)
    group.add_argument("--expected", action="append")
    group.add_argument("--none", action="store_const", const=[], dest="expected")


def dispatch(args):
    op = args.operation
    read = op in ("doctor", "stats", "suggest", "list") or (op == "scan" and not args.apply)
    with closing(Store(args.home, read_only=read)) as store:
        if op == "suggest":
            if args.task is not None:
                if args.profile or args.criterion:
                    raise WorkflowError("--task는 저장된 프로필과 완료 조건을 사용해요.")
                task = store.get(args.task)
                return task_skills.preview(store, task.get("project_config") or {}, task["goal"], task["criteria"],
                                           profile=(task.get("profile") or {}).get("name"), project=task["project"])
            cfg = profiles.get(store, args.profile)["config"] if args.profile else {}
            return task_skills.preview(store, cfg, args.goal, args.criterion, profile=args.profile,
                                       project=cfg.get("project"))
        if op in ("add", "refresh"):
            return task_skills.change(store, args.id, getattr(args, "names", []), refresh=op == "refresh")
        if op == "stats":
            return task_skills.stats(store)
        if op == "feedback":
            return task_skills.feedback(store, args.id, args.expected)
        return skill_catalog.configure(store, args)


def render(operation, result):
    """Compact interactive output. Pipes and --json keep the full receipt."""
    def joined(values):
        return ", ".join(values) or "없음"

    if operation == "suggest":
        lines = ["추천 스킬 · " + joined(result["suggested"]), "기본 선택 · " + joined(result["selected"])]
        for row in result["choices"]:
            if row["name"] in result["suggested"] or row["name"] in result["selected"]:
                action = "검사 " + row["group"] if row["group"] else "지침"
                why = row["unavailable"] or joined(row["match"] + row["files"])
                lines.append(f"  {row['title']} ({row['name']}) · {action} · {why}")
        return "\n".join(lines)
    if operation in ("add", "refresh"):
        return "현재 작업에 적용한 스킬 · " + joined(i["name"] for i in result["skills"]["items"])
    if operation == "feedback":
        return f"빠진 추천 · {joined(result['missed'])}\n불필요한 추천 · {joined(result['unnecessary'])}"
    if operation == "stats":
        lines = [f"추천을 평가한 작업이 {result['rated_tasks']}개예요."]
        for key, title in (("selected", "선택"), ("checks", "검사"), ("passed", "통과"), ("missed", "누락"),
                           ("unnecessary", "과잉"), ("confirmed_pairs", "완료 후 확인한 조합")):
            lines.append(title + " · " + joined(f"{name} {n}회" for name, n in sorted(result[key].items())))
        return "\n".join(lines)
    if result.get("note"):
        return result["note"]
    if not result.get("root"):
        return "스킬 사용을 중지했어요."
    lines = [f"{result['root']} · {result['mode']} · 허용한 스킬 {len(result['allow'])}개"]
    for key, title in (("added", "추가"), ("changed", "변경"), ("removed", "삭제")):
        if result["changes"][key]:
            lines.append(title + " · " + joined(result["changes"][key]))
    for row in result["skills"]:
        name = row["name"]
        note = ("짧은 지침 필요" if row["needs_guide"] else "선택 제외" if row["reserved"] else
                "미허용" if name not in result["allow"] else "필요한 도구 · " + joined(row["missing"])
                if row["missing"] else "사용 가능")
        if name in result["allow"] and not result["follow"] and name in result["pending"]["changed"]:
            note = "버전 승인 필요"
        if operation == "list" or (operation == "doctor" and name in result["allow"] and note != "사용 가능"):
            lines.append(f"  {row['title']} ({name}) · {note}")
    if not result["healthy"]:
        lines.append("사용할 수 없는 스킬이 있어요. 변경된 파일과 필요한 도구를 확인해 주세요.")
    elif operation == "doctor":
        lines.append("허용한 스킬을 사용할 수 있어요.")
    return "\n".join(lines)
