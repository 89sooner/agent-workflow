import { isAttention } from "./attention";
import { label } from "./model";
import type { Task } from "./types";

export const sessionStates: Record<string, string> = {
  running: "작업 중",
  input: "입력 대기",
  approval: "승인 대기",
  idle: "유휴",
  ended: "종료",
  unknown: "관측 미확인",
  attention: "확인 필요",
  retrying: "재시도 대기",
};

export const providerName = (key?: string) =>
  ({ claude: "Claude Code", codex: "Codex", opencode: "OpenCode" })[
    key || ""
  ] ||
  key ||
  "담당 미기록";

export function needsAttention(
  task: Pick<Task, "hold" | "status" | "attention">,
) {
  return Boolean(
    task.hold ||
      task.attention ||
      ["blocked", "retrying", "waiting_for_input", "held"].includes(
        task.status,
      ),
  );
}

export function taskStatus(task: Task) {
  if (task.hold) return "held";
  if (
    task.attention &&
    !["blocked", "retrying", "waiting_for_input"].includes(task.status)
  )
    return "blocked";
  return task.status;
}

export const activeStatus = (state: string) =>
  ["running", "implementing", "checking", "reviewing"].includes(state);

export type OverviewItem = {
  id: string;
  native_id: string;
  source: string;
  kind: "managed" | "native";
  project_id: string;
  name: string;
  state: string;
  href: string;
  execution?: "running" | "queued" | "unknown" | null;
  owner?: string;
  provider?: string;
  attention?: boolean;
  updated_at?: string;
  fresh?: boolean;
  last_seen?: number;
  waiting_since?: number | null;
};

export const filters = {
  all: "전체",
  attention: "확인 필요",
  active: "진행 중",
  pending: "대기",
  unknown: "미확인",
  done: "완료·종료",
};

export type Filter = keyof typeof filters;

export function monitorRow(item: OverviewItem, fresh: boolean) {
  const native = item.kind === "native";
  const observed = !native || (item.fresh && fresh) || item.state === "ended";
  const state = !observed
    ? "unknown"
    : item.state === "held"
      ? "held"
      : !native && item.execution
        ? fresh
          ? item.execution
          : "unknown"
        : !native && activeStatus(item.state)
          ? "unknown"
          : item.state;
  const attention = native
    ? isAttention({ id: item.id, state })
    : needsAttention({ attention: item.attention, status: state });
  let group: Exclude<Filter, "all"> = "pending";
  if (attention) group = "attention";
  else if (state === "unknown") group = "unknown";
  else if (activeStatus(state)) group = "active";
  else if (state === "completed" || state === "ended") group = "done";
  const status = native
    ? sessionStates[state] || state
    : state === "running" && activeStatus(item.state)
      ? label(item.state)
      : label(state);
  const timestamp = native
    ? (item.last_seen ?? 0) * 1000
    : Date.parse(item.updated_at || "") || 0;
  return {
    ...item,
    group,
    timestamp,
    status:
      attention && !native && state !== "held" && state !== "blocked"
        ? "확인 필요 · " + status
        : status,
    providerLabel: providerName(native ? item.provider : item.owner),
  };
}

export type MonitorRow = ReturnType<typeof monitorRow>;
const priority = { attention: 0, active: 1, pending: 2, unknown: 3, done: 4 };
export function compareRows(a: MonitorRow, b: MonitorRow) {
  return (
    priority[a.group] - priority[b.group] ||
    (a.group === "attention" && b.group === "attention"
      ? (a.waiting_since ?? Infinity) - (b.waiting_since ?? Infinity)
      : 0) ||
    b.timestamp - a.timestamp ||
    a.id.localeCompare(b.id)
  );
}
