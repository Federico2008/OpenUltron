import { test } from "node:test";
import assert from "node:assert/strict";
import { Reconnector, reconnectDelay } from "./reconnect";

function fake() {
  const timers: { fn: () => void; ms: number; cleared: boolean }[] = [];
  let starts = 0;
  const r = new Reconnector(
    () => {
      starts += 1;
    },
    (fn, ms) => {
      const t = { fn, ms, cleared: false };
      timers.push(t);
      return t;
    },
    (t) => {
      t.cleared = true;
    },
  );
  return { r, timers, starts: () => starts };
}

test("reconnectDelay doubles from 1 s and stops at 60 s", () => {
  assert.deepEqual(
    [0, 1, 2, 3, 4, 5, 6, 7, 5000].map(reconnectDelay),
    [1000, 2000, 4000, 8000, 16000, 32000, 60000, 60000, 60000],
  );
});

test("each failure waits longer, reset goes back to 1 s", () => {
  const { r, timers, starts } = fake();
  for (let i = 0; i < 3; i++) {
    r.schedule();
    timers[i].fn();
  }
  r.reset();
  r.schedule();
  assert.deepEqual(timers.map((t) => t.ms), [1000, 2000, 4000, 1000]);
  assert.equal(starts(), 3);
});

test("two closes in a row make only one timer", () => {
  const { r, timers } = fake();
  r.schedule();
  r.schedule();
  assert.equal(timers.length, 1);
});

test("nothing reconnects after stop", () => {
  const { r, timers, starts } = fake();
  r.schedule();
  r.stop();
  assert.equal(timers[0].cleared, true);
  timers[0].fn(); // even if it was already firing
  r.schedule();
  assert.equal(timers.length, 1);
  assert.equal(starts(), 0);
});
