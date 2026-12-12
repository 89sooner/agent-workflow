import { lazy, Suspense, type ComponentProps } from "react";
import type { Room as RoomView } from "./Room";

const LazyRoom = lazy(() =>
  import("./Room")
    .then((module) => ({ default: module.Room }))
    .catch(() => ({
      default: () => (
        <p className="notice" role="alert">
          3D 공간을 불러오지 못했습니다. 목록을 사용하거나 페이지를 다시 여세요.
        </p>
      ),
    })),
);

export function Room(props: ComponentProps<typeof RoomView>) {
  return (
    <Suspense
      fallback={
        <p className="muted" role="status">
          3D 공간을 준비하는 중입니다.
        </p>
      }
    >
      <LazyRoom {...props} />
    </Suspense>
  );
}
