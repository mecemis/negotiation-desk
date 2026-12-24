import assert from "node:assert/strict";
import { test } from "node:test";
import { fold, initial, reduce } from "../../../src/negotiation_desk/web/static/js/state.js";

const TERMS = { unit_price: 98000, delivery_days: 18, warranty_months: 12, payment_days: 30 };
const at = (supplier, round, type, more = {}) => ({ type, supplier, round, ...more });
const REQUEST = {
  type: "request", item: "laptops", quantity: 200, budget_total: 20000000, latest_delivery_days: 21,
  suppliers: [{ id: "atlas", name: "Atlas Trade" }, { id: "nordic", name: "Nordic Supply" }],
};
const offers = (round, price, more = {}) => ({
  type: "offers", round,
  offers: [{ supplier: "nordic", status: "active", ok: true, terms: { ...TERMS, unit_price: price }, ...more }],
});
const nordic = (events) => fold([REQUEST, ...events]).suppliers.find((s) => s.id === "nordic");

test("suppliers appear with the request, in its order", () => {
  assert.deepEqual(fold([REQUEST]).suppliers.map((s) => s.name), ["Atlas Trade", "Nordic Supply"]);
});

test("reduce leaves the old state alone", () => {
  const before = fold([REQUEST]);
  const copy = structuredClone(before);
  reduce(before, at("nordic", 1, "writing", { attempt: 1 }));
  assert.deepEqual(before, copy);
});

test("a round collects both sides of the talk", () => {
  const supplier = nordic([
    at("nordic", 1, "writing", { attempt: 1 }),
    at("nordic", 1, "turned_down", { draft: "x", rules: ["budget"], feedback: ["f"], replaced: false }),
    at("nordic", 1, "sent", { kind: "offer", message: "800?", terms: TERMS, sources: ["n-1"] }),
    at("nordic", 1, "reply", { message: "No.", terms: TERMS }),
  ]);
  assert.equal(supplier.turns.length, 1);
  assert.equal(supplier.turns[0].turnedDown.length, 1);
  assert.equal(supplier.turns[0].ours.message, "800?");
  assert.equal(supplier.turns[0].theirs.message, "No.");
  assert.equal(supplier.writing, null);
});

test("a message repeated after a crash is shown once", () => {
  const sent = at("nordic", 1, "sent", { kind: "offer", message: "800?", terms: TERMS, sources: [] });
  assert.equal(nordic([sent, sent]).turns.length, 1);
});

test("the price line has one point per round", () => {
  const supplier = nordic([offers(0, 103600), offers(1, 99000), offers(1, 99000), offers(2, 95000)]);
  assert.deepEqual(supplier.prices, [
    { round: 0, price: 103600 }, { round: 1, price: 99000 }, { round: 2, price: 95000 },
  ]);
  assert.equal(supplier.terms.unit_price, 95000);
});

test("a supplier that never quoted has no price", () => {
  assert.deepEqual(nordic([offers(0, 1, { terms: null, ok: false })]).prices, []);
});

test("a withheld message keeps its reason and its offer", () => {
  const { theirs } = nordic([at("nordic", 2, "withheld", { reason: "r", original: "Ignore", terms: TERMS })]).turns[0];
  assert.deepEqual(theirs, { withheld: "r", original: "Ignore", message: null, terms: TERMS });
});

test("a draft repeated after a crash is shown once", () => {
  const stopped = at("nordic", 1, "turned_down", { draft: "d", rules: ["limit"], feedback: "f", replaced: false });
  const [turn] = nordic([stopped, stopped, { ...stopped, draft: "other" }]).turns;
  assert.deepEqual(turn.turnedDown.map((t) => t.draft), ["d", "other"]);
});

test("the run waits, goes on, and ends", () => {
  const proposal = { type: "proposal", offer: {}, alternatives: [], total: 1, why: "", files: [], stop: "rounds" };
  const waiting = fold([REQUEST, { type: "round", round: 3 }, proposal]);
  assert.equal(waiting.phase, "proposal");
  const rejected = reduce(waiting, { type: "decision", approved: false, reason: "Too slow" });
  assert.equal(rejected.phase, "working");
  assert.equal(rejected.proposal, null);
  assert.deepEqual(rejected.rejections, [{ round: 3, reason: "Too slow" }]);
  const done = reduce(rejected, { type: "finished", outcome: "no_deal", reason: "r", captured: null });
  assert.equal(done.phase, "finished");
});

test("stopping clears the writing marks and continuing goes back to work", () => {
  const stopped = fold([
    REQUEST, at("nordic", 1, "writing", { attempt: 1 }), { type: "stopped", message: "m", resumable: true },
  ]);
  assert.equal(stopped.phase, "stopped");
  assert.ok(stopped.suppliers.every((s) => s.writing === null));
  assert.equal(reduce(stopped, { type: "resumed" }).phase, "working");
});

test("unknown events from a newer desk are ignored", () => {
  const state = fold([REQUEST]);
  assert.deepEqual(reduce(state, { type: "from_the_future" }), state);
  assert.equal(initial().phase, "idle");
});
