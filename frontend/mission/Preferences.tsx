import {
  createContext,
  useContext,
  useLayoutEffect,
  useState,
  type ReactNode,
} from "react";
import { useReducedMotion } from "./api";

type Theme = "light" | "dark";
export function readPreference(key: string) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}
export function storePreference(key: string, value: string) {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* Private browsing can disable storage. */
  }
}
function oldPreferences() {
  try {
    return (
      JSON.parse(readPreference("agent-workflow-preferences") || "{}") || {}
    );
  } catch {
    return {};
  }
}
interface Preferences {
  room: boolean;
  reduce: boolean;
  systemReduce: boolean;
  setRoom: (enabled: boolean) => void;
  setReduce: (enabled: boolean) => void;
}
const Context = createContext<Preferences | null>(null);
export function useConsolePreferences() {
  const value = useContext(Context);
  if (!value) throw new Error("Console preferences provider is missing");
  return value;
}

export function MotionToggle() {
  const { reduce, setReduce, systemReduce } = useConsolePreferences();
  return (
    <label>
      <input
        type="checkbox"
        checked={reduce || systemReduce}
        disabled={systemReduce}
        onChange={(e) => setReduce(e.target.checked)}
      />
      움직임 줄이기
    </label>
  );
}

export function ConsoleShell({ children }: { children: ReactNode }) {
  const [theme, setTheme] = useState<Theme>(() =>
    readPreference("agent-workflow-theme") === "light" ? "light" : "dark",
  );
  const [room, updateRoom] = useState(() =>
    readPreference("mission-room")
      ? readPreference("mission-room") !== "off"
      : oldPreferences().threeD !== false,
  );
  const [reduce, updateReduce] = useState(
    () =>
      (readPreference("mission-motion") || oldPreferences().motion) ===
      "reduce",
  );
  const systemReduce = useReducedMotion();
  const setRoom = (on: boolean) => {
    updateRoom(on);
    storePreference("mission-room", on ? "on" : "off");
  };
  const setReduce = (on: boolean) => {
    updateReduce(on);
    storePreference("mission-motion", on ? "reduce" : "system");
  };
  useLayoutEffect(() => {
    document.documentElement.dataset.theme = theme;
    document.documentElement.dataset.motion =
      reduce || systemReduce ? "reduce" : "system";
    storePreference("agent-workflow-theme", theme);
  }, [theme, reduce, systemReduce]);
  return (
    <Context.Provider
      value={{ room, reduce, systemReduce, setRoom, setReduce }}
    >
      <nav className="console-nav" aria-label="워크스페이스">
        {[
          ["/", "실행 관제실"],
          ["/overview", "프로젝트 통합 관제실"],
          ["/sessions", "일상 세션"],
        ].map(([href, text]) => (
          <a
            key={href}
            href={href}
            aria-current={
              location.pathname === href ||
              (href === "/" && location.pathname.startsWith("/mission"))
                ? "page"
                : undefined
            }
          >
            {text}
          </a>
        ))}
        <button
          type="button"
          className="theme-switch"
          role="switch"
          aria-checked={theme === "dark"}
          onClick={() =>
            setTheme((current) => (current === "dark" ? "light" : "dark"))
          }
        >
          다크 모드
          <span className="theme-switch-track" aria-hidden="true" />
        </button>
        <details className="console-preferences">
          <summary>화면 설정</summary>
          <div>
            <label>
              <input
                type="checkbox"
                checked={room}
                onChange={(e) => setRoom(e.target.checked)}
              />
              3D 공간 표시
            </label>
            <MotionToggle />
          </div>
        </details>
      </nav>
      {children}
    </Context.Provider>
  );
}
