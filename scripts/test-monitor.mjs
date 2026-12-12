import assert from "node:assert/strict";
import { build } from "esbuild";

const result = await build({
  entryPoints: ["frontend/mission/monitor.ts"],
  bundle: true,
  write: false,
  platform: "node",
  format: "esm",
});
const { compareRows, monitorRow, taskStatus } = await import(
  "data:text/javascript;base64," +
    Buffer.from(result.outputFiles[0].text).toString("base64")
);
const native = {
  id: "input",
  kind: "native",
  state: "input",
  fresh: true,
  waiting_since: 10,
};
const task = { id: "task", kind: "managed", state: "implementing" };
const items = [
  { ...task, id: "archived", state: "completed" },
  { ...task, id: "live", execution: "running" },
  { ...task, id: "held", state: "held" },
  { ...task, id: "queued", execution: "queued" },
  native,
  { ...native, id: "first", waiting_since: 5 },
];
assert.deepEqual(
  items
    .map((item) => monitorRow(item, true))
    .sort(compareRows)
    .map((item) => item.id),
  ["first", "input", "held", "live", "queued", "archived"],
);
assert.equal(monitorRow(task, true).group, "unknown");
assert.equal(
  monitorRow({ ...task, execution: "running" }, false).group,
  "unknown",
);
assert.equal(
  monitorRow({ ...task, state: "completed", attention: true }, true).group,
  "attention",
);
assert.equal(monitorRow(native, false).group, "unknown");
assert.equal(monitorRow({ ...native, fresh: false }, true).group, "unknown");
assert.equal(monitorRow({ ...native, state: "ended" }, false).group, "done");
assert.equal(taskStatus({ status: "ready", hold: { reason: "test" } }), "held");
console.log(
  "Monitor ordering, queue, holds, partial releases and stale activity passed.",
);
