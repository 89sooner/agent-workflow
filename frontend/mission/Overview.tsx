import { useEffect, useMemo, useState } from "react";
import { usePoll } from "./api";
import { clock, pathName, when } from "./model";
import {
  compareRows,
  filters,
  monitorRow,
  type Filter,
  type OverviewItem,
} from "./monitor";
import type { Capabilities } from "./types";
import { SessionMetrics } from "./SessionMetrics";
import { SessionBookmarks } from "./SessionBookmarks";
import { SessionEvidence } from "./SessionEvidence";
import { ConnectionDiagnostics } from "./ConnectionDiagnostics";

type OverviewData = {
  projects: { id: string; path: string; managed: number; native: number }[];
  items: OverviewItem[];
  errors: { source: string; error: string }[];
};

const pageSize = 30;
const initial = new URLSearchParams(location.search);
const initialFilter = initial.get("status") || "";
const initialKind = initial.get("kind") || "";

export default function Overview() {
  const [project, setProject] = useState(initial.get("project") || "");
  const [search, setSearch] = useState(initial.get("q") || "");
  const [filter, setFilter] = useState<Filter>(
    Object.hasOwn(filters, initialFilter) ? (initialFilter as Filter) : "all",
  );
  const [kind, setKind] = useState(
    ["managed", "native"].includes(initialKind) ? initialKind : "",
  );
  const [limit, setLimit] = useState(pageSize);
  const [refresh, setRefresh] = useState(0);
  const result = usePoll<OverviewData>("/api/overview", 5000, refresh);
  const capabilities = usePoll<Capabilities>(
    "/api/capabilities",
    60000,
    refresh,
  );
  const data = result.data;

  useEffect(() => {
    const query = new URLSearchParams();
    if (project) query.set("project", project);
    if (kind) query.set("kind", kind);
    if (search) query.set("q", search);
    if (filter !== "all") query.set("status", filter);
    history.replaceState(
      null,
      "",
      "/overview" + (query.size ? "?" + query : ""),
    );
    setLimit(pageSize);
  }, [project, kind, search, filter]);

  const projects = useMemo(
    () => new Map(data?.projects.map((p) => [p.id, p.path])),
    [data],
  );
  const scoped = useMemo(() => {
    const term = search.trim().toLowerCase();
    return (data?.items || [])
      .filter(
        (i) =>
          (!project || project === i.project_id) && (!kind || i.kind === kind),
      )
      .map((i) => monitorRow(i, result.fresh))
      .filter(
        (i) =>
          !term ||
          [
            i.native_id,
            i.name,
            projects.get(i.project_id),
            i.providerLabel,
            i.source,
          ]
            .join(" ")
            .toLowerCase()
            .includes(term),
      )
      .sort(compareRows);
  }, [data, result.fresh, projects, project, kind, search]);
  const counts = {
    all: scoped.length,
    attention: 0,
    active: 0,
    pending: 0,
    unknown: 0,
    done: 0,
  };
  for (const row of scoped) counts[row.group]++;
  const rows =
    filter === "all" ? scoped : scoped.filter((i) => i.group === filter);
  const missingProject = Boolean(project && !projects.has(project));
  const reset = () => {
    setSearch("");
    setProject("");
    setFilter("all");
    setKind("");
  };

  return (
    <main className="native-page overview-page">
      <header className="monitor-heading">
        <div>
          <h1>프로젝트 통합 관제실</h1>
          <p>승인과 입력 요청, 보류된 작업을 먼저 보여줍니다.</p>
        </div>
        <div className="monitor-refresh">
          <span>
            {result.at
              ? "마지막 조회 " + clock(new Date(result.at).toISOString())
              : "동기화 대기"}
          </span>
          <button onClick={() => setRefresh((v) => v + 1)}>새로고침</button>
        </div>
      </header>
      <section className="panel monitor" aria-label="작업과 세션">
        <div className="monitor-filters">
          <select
            aria-label="통합 프로젝트"
            value={project}
            onChange={(e) => setProject(e.target.value)}
          >
            <option value="">전체 프로젝트</option>
            {missingProject && (
              <option value={project}>선택한 프로젝트 조회 대기</option>
            )}
            {data?.projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.path} · 작업 {p.managed} / 세션 {p.native}
              </option>
            ))}
          </select>
          <select
            aria-label="기록 종류"
            value={kind}
            onChange={(e) => setKind(e.target.value)}
          >
            <option value="">모든 기록</option>
            <option value="managed">관리형 작업</option>
            <option value="native">일상 세션</option>
          </select>
          <input
            type="search"
            aria-label="통합 검색"
            placeholder="프로젝트, 목표, 도구, ID 검색"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <button
            disabled={!search && !project && !kind && filter === "all"}
            onClick={reset}
          >
            초기화
          </button>
        </div>
        <div className="monitor-tabs" role="group" aria-label="상태별 보기">
          {(Object.keys(filters) as Filter[]).map((key) => (
            <button
              key={key}
              data-group={key}
              aria-pressed={filter === key}
              onClick={() => setFilter(key)}
            >
              {filters[key]} <b>{data ? counts[key] : "–"}</b>
            </button>
          ))}
        </div>
        {result.loading && <p role="status">관측 기록을 불러오는 중입니다.</p>}
        {result.error && (
          <p role="alert" className="notice error">
            {result.error}{" "}
            {data &&
              "마지막 조회 기록입니다. 일상 세션의 현재 상태는 미확인입니다."}
          </p>
        )}
        {data?.errors.map((e, i) => (
          <p className="notice" role="status" key={i}>
            {e.source} · {e.error}
          </p>
        ))}
        {data && !rows.length && (
          <div className="monitor-empty">
            {!data.items.length ? (
              <p>
                관측 기록이 없습니다.{" "}
                <a href="/sessions">프로젝트와 도구 연결하기 →</a>
              </p>
            ) : (
              <>
                <p>
                  {missingProject
                    ? "선택한 프로젝트를 현재 조회할 수 없습니다."
                    : "조건에 맞는 기록이 없습니다."}
                </p>
                <button onClick={reset}>전체 기록 보기</button>
              </>
            )}
          </div>
        )}
        {rows.length > 0 && (
          <>
            <div aria-hidden="true" className="monitor-row monitor-columns">
              <span>상태</span>
              <span>작업 목표 / 세션 이름</span>
              <span>프로젝트</span>
              <span>도구</span>
              <span>최근 기록</span>
            </div>
            <ul className="monitor-list" aria-label="통합 기록">
              {rows.slice(0, limit).map((row) => {
                const path = projects.get(row.project_id) || "";
                return (
                  <li key={row.id}>
                    <a
                      className="monitor-row"
                      href={row.href}
                      data-group={row.group}
                    >
                      <span className="monitor-state">{row.status}</span>
                      <span className="monitor-name">
                        <strong>{row.name}</strong>
                        <small>
                          {row.kind === "managed" ? "관리형 작업" : "일상 세션"}{" "}
                          · {row.native_id}
                          {row.kind === "managed" && (
                            <span title={row.source}>
                              {" "}
                              · 원장 {row.source.slice(-6)}
                            </span>
                          )}
                        </small>
                      </span>
                      <span className="monitor-project" title={path}>
                        {pathName(path)}
                      </span>
                      <span className="monitor-provider">
                        {row.providerLabel}
                      </span>
                      <time>
                        {row.timestamp
                          ? when(new Date(row.timestamp).toISOString())
                          : "미기록"}
                      </time>
                      <span aria-hidden="true" className="monitor-arrow">
                        →
                      </span>
                    </a>
                  </li>
                );
              })}
            </ul>
            <div className="monitor-end">
              <span>
                {Math.min(rows.length, limit)} / {rows.length}건 · 관리형 작업은
                원장에 기록된 상태입니다.
              </span>
              {limit < rows.length && (
                <button onClick={() => setLimit((v) => v + pageSize)}>
                  기록 더 보기
                </button>
              )}
            </div>
          </>
        )}
      </section>
      <div className="monitor-tools">
        <SessionMetrics project={project} />
        <ConnectionDiagnostics />
      </div>
      <h2>전체 프로젝트의 저장 기록</h2>
      <div className="monitor-tools saved-records">
        <SessionBookmarks capabilities={capabilities.data} />
        <SessionEvidence capabilities={capabilities.data} />
      </div>
    </main>
  );
}
