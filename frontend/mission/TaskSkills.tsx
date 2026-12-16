import { useEffect, useState } from "react";
import { configure } from "./api";

export interface SkillOptions {
  mode: "off" | "manual" | "suggest" | "auto";
  digest: string;
  error?: string;
  suggested: string[];
  selected: string[];
  choices: {
    name: string;
    title: string;
    group?: string;
    match: string[];
    files: string[];
    unavailable?: string;
  }[];
}

type Query = { profile: string; profile_digest: string; goal: string; criteria: string[]; isolate: boolean };

export function useTaskSkills(query: Query | null, token: string) {
  const key = query ? JSON.stringify(query) : "";
  const [state, setState] = useState<{ key: string; result?: SkillOptions; error?: string }>();
  const [manual, select] = useState<string[] | null>(null);
  const [attempt, reload] = useState(0);
  useEffect(() => {
    if (!key) return;
    const request = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const result = await configure<SkillOptions>("/api/skills/preview", JSON.parse(key), token, request.signal);
        if (!request.signal.aborted) setState({ key, result });
      } catch (e) {
        if (!request.signal.aborted) setState({ key, error: e instanceof Error ? e.message : "목록을 불러오지 못했어요." });
      }
    }, 220);
    return () => { clearTimeout(timer); request.abort(); };
  }, [key, token, attempt]);
  const current = key && state?.key === key ? state : undefined;
  const info = current?.result;
  const chosen = manual ?? info?.selected ?? [];
  const skip = manual !== null && !manual.length;
  const blocked = !!key && !skip && (!info || chosen.some(name =>
    !info.choices.some(c => c.name === name && !c.unavailable)));
  const fields = key ? {
    ...(manual !== null ? { skills: manual } : {}),
    ...(info && !skip ? { skill_digest: info.digest } : {}),
  } : {};
  const picker = key && (
    <fieldset className="create-group-set task-skills" id="create-skills">
      <legend>이 작업에 쓸 스킬 · {chosen.length}개 선택</legend>
      <p className="create-muted">
        {info?.mode === "auto" ? "목표와 일치하는 자동 선택 대상만 미리 골랐어요. " : ""}
        지침은 담당자에게 전달해요. 검사 묶음이 연결된 경우에만 명령을 실행해요.
      </p>
      {current?.error && <p role="alert">{current.error}</p>}
      {!current && <p role="status">허용된 스킬을 확인하고 있어요.</p>}
      <div className="task-skills-actions">
        {!!info?.suggested.length &&
          <button type="button" onClick={() => select(info.suggested)}>추천대로 선택</button>}
        <button type="button" onClick={() => select([])}>스킬 없이</button>
        <button type="button" onClick={() => { select(null); setState(undefined); reload(n => n + 1); }}>기본값 다시 확인</button>
      </div>
      {info?.choices.length === 0 && <p>허용된 스킬이 없어요.</p>}
      {info && blocked && <p role="alert">지금 사용할 수 없는 선택을 해제하거나 기본값을 다시 확인해 주세요.</p>}
      <div className="task-skill-options">
        {info?.choices.map(c => {
          const checked = chosen.includes(c.name);
          const why = [...c.match, ...c.files].join(", ");
          return <label key={c.name}>
            <input type="checkbox" checked={checked} value={c.name}
              disabled={!checked && (!!c.unavailable || chosen.length >= 8)}
              onChange={() => select(checked ? chosen.filter(n => n !== c.name) : [...chosen, c.name])} />
            <span>
              {info.suggested.includes(c.name) && <strong>추천 · </strong>}{c.title}
              <small>{c.name} · {c.unavailable || (c.group ? "검사 " + c.group : "지침")}{why && " · " + why}</small>
            </span>
          </label>;
        })}
      </div>
    </fieldset>
  );
  return { fields, blocked, picker, reset: () => select(null) };
}
