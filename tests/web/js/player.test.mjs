import assert from "node:assert/strict";
import { mock, test } from "node:test";
import { delay, Player } from "../../../src/negotiation_desk/web/static/js/player.js";

const EVENTS = [
  { type: "round", at: 0 }, { type: "writing", at: 10 }, { type: "sent", at: 60000 },
  { type: "proposal", at: 60010 }, { type: "decision", approved: true, at: 900000 }, { type: "finished", at: 900100 },
];

function start(speed = 1) {
  mock.timers.enable({ apis: ["setTimeout"] });
  const seen = [];
  const player = new Player(EVENTS, (event) => seen.push(event.type), () => {});
  player.speed = speed;
  player.play();
  return { player, seen };
}

// In small steps, because a timer may start the next one.
function wait() {
  for (let i = 0; i < 100; i += 1) mock.timers.tick(100);
}

test("long waits are cut and faster means shorter", () => {
  const long = delay(EVENTS[1], EVENTS[2], 1);
  assert.ok(long <= 2000);
  assert.equal(delay(EVENTS[1], EVENTS[2], 2), long / 2);
  assert.ok(delay({ type: "reply", at: 5 }, { type: "sent", at: 5 }, 1) > 0, "a message stays readable");
});

test("it plays up to the decision and waits for the visitor", () => {
  const { player, seen } = start();
  wait();
  assert.deepEqual(seen, ["round", "writing", "sent", "proposal"]);
  assert.deepEqual(player.awaiting, EVENTS[4]);
  player.decide();
  wait();
  assert.equal(seen.at(-1), "finished");
  assert.equal(player.status, "ended");
  mock.timers.reset();
});

test("pause holds and play goes on without repeating", () => {
  const { player, seen } = start();
  player.pause();
  wait();
  assert.deepEqual(seen, ["round"]);
  player.play();
  player.play();
  wait();
  assert.deepEqual(seen, ["round", "writing", "sent", "proposal"]);
  mock.timers.reset();
});

test("skip jumps to the decision, then to the end", () => {
  const { player, seen } = start();
  player.skip();
  assert.equal(seen.at(-1), "proposal");
  player.decide();
  player.skip();
  assert.equal(seen.at(-1), "finished");
  assert.equal(seen.length, EVENTS.length);
  mock.timers.reset();
});

test("a stopped player stays silent", () => {
  const { player, seen } = start();
  player.destroy();
  wait();
  assert.deepEqual(seen, ["round"]);
  mock.timers.reset();
});
