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
    cmd.add_argument("--goal", required=True)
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
