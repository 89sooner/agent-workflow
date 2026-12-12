import { clock, label, when } from "./model";
import { needsAttention, taskStatus } from "./monitor";
import type { Task, Trace } from "./types";

type Props = {
  taskId: string;
  task?: Task;
  tasks: Task[];
  data: Trace;
  historical: boolean;
  isActive: (task: Task) => boolean;
  onTask: (id: string) => void;
  onStep: (id: string) => void;
  onAttention: () => void;
  manage?: (id: string) => void;
};

export function WorkFocus({
  taskId,
  task,
  tasks,
  data,
  historical,
  isActive,
  onTask,
  onStep,
  onAttention,
  manage,
}: Props) {
  if (taskId) {
    const recent = data.events.slice(-3).reverse();
    const latest = data.spans.at(-1);
    return (
      <section className="panel inspector work-focus" aria-label="작업 요약">
        <h2>{historical ? "선택한 실행 기록" : "최근 진행 상황"}</h2>
        {recent.length ? (
          <ol>
            {recent.map((event) => (
              <li key={event.seq}>
                <time>{clock(event.at)}</time>
                <strong>{event.summary || event.kind}</strong>
              </li>
            ))}
          </ol>
        ) : (
          <p>
            {task
              ? "이 작업에는 아직 실행 기록이 없습니다."
              : "작업을 확인하고 있습니다."}
          </p>
        )}
        {latest && (
          <button onClick={() => onStep(latest.id)}>
            마지막 단계 상세 보기
          </button>
        )}
        {manage && task && (
          <button className="focus-action" onClick={() => manage(task.id)}>
            {historical ? "현재 작업 상태 보기" : "다음 행동과 근거 보기"} →
          </button>
        )}
      </section>
    );
  }

  const pending = tasks.filter(needsAttention);
  const others = tasks.filter((t) => !needsAttention(t));
  const byDate = (a: Task, b: Task) =>
    (b.updated_at || "").localeCompare(a.updated_at || "");
  pending.sort(byDate);
  others.sort(
    (a, b) => Number(isActive(b)) - Number(isActive(a)) || byDate(a, b),
  );
  function row(item: Task) {
    const attention = needsAttention(item);
    return (
      <li key={item.id}>
        <button
          onClick={() =>
            attention && manage ? manage(item.id) : onTask(item.id)
          }
        >
          <span
            data-group={
              attention ? "attention" : isActive(item) ? "active" : ""
            }
            className="monitor-state"
          >
            {label(taskStatus(item))}
          </span>
          <strong>{item.goal}</strong>
          <small>
            {item.id} · {when(item.updated_at)}
          </small>
        </button>
      </li>
    );
  }

  return (
    <section className="panel inspector work-focus" aria-label="작업 바로가기">
      {pending.length > 0 && (
        <>
          <h2>
            확인 필요 <b>{pending.length}</b>
          </h2>
          <ul>{pending.slice(0, 3).map(row)}</ul>
          {pending.length > 2 && (
            <button onClick={onAttention}>확인 필요 목록 열기</button>
          )}
        </>
      )}
      {others.length > 0 && (
        <>
          <h2>실행 중·최근 작업</h2>
          <ul>{others.slice(0, pending.length ? 2 : 4).map(row)}</ul>
        </>
      )}
      <a href="/overview">모든 원장과 세션 보기 →</a>
    </section>
  );
}
