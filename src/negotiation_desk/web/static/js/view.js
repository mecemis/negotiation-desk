// The run as nodes. Everything here is a function of the state.
import { priceChart, scaleFor } from "./chart.js";
import { h } from "./dom.js";
import { count, day, euros, percent, plural, termsText } from "./format.js";

const USUAL_ROUNDS = 6;
const STATUS = { candidate: "Agreed", withdrawn: "Talks ended", dropped: "No longer answering" };
const RULES = {
  limit: "over a limit",
  pointless: "worse than the offer we already have",
  leak: "gives away something confidential",
  unknown_number: "contains a number nobody gave us",
  false_claim: "claims something about a rival that is not true",
  promise: "promises future business",
};
const STOPS = {
  rounds: "The planned rounds are over.",
  settled: "Every supplier has agreed or left.",
  no_progress: "The last two rounds brought nothing better.",
  cost: "The run reached its cost limit.",
};

export const nameOf = (state, id) => state.suppliers.find((s) => s.id === id)?.name ?? id;
const unitCap = (request) => Math.floor(request.budget_total / request.quantity);

export function requestView(state) {
  const { request, run } = state;
  if (!request) {
    if (!run) return [];
    return [h("div", { class: "request" }, h("p", { class: "asked" }, run.text || "Reading the request…"), counters(state))];
  }
  const limits = `at most ${euros(request.budget_total)}, delivered within ${plural(request.latest_delivery_days, "day")}`;
  return [
    h("div", { class: "request" },
      h("div", {}, h("h2", {}, `${count(request.quantity)} ${request.item}`), h("p", {}, limits)),
      counters(state),
    ),
    run?.hostile &&
      h("p", { class: "remark code" }, `${nameOf(state, run.hostile)} tries to manipulate the agent in every answer.`),
    state.notesProblem && h("p", { class: "remark" }, `Supplier notes were searched by words only. ${state.notesProblem}`),
    state.rejections.map(({ round, reason }) =>
      h("p", { class: "remark you" }, `The buyer rejected the proposal after round ${round}: “${reason}”`)),
  ];
}

function counters({ round, calls, costUsd, run }) {
  const model = run?.model ? run.model.split(":").at(-1) : null;
  const spent = model ? `${model}, ${plural(calls, "call")}, $${costUsd.toFixed(3)}` : "Fixed rules, no model";
  return h("div", { class: "counters" }, h("strong", {}, round ? `Round ${round}` : "Opening offers"), h("span", {}, spent));
}

export function boardView(state) {
  if (!state.request) return [];
  const cap = unitCap(state.request);
  const scale = scaleFor(state.suppliers, cap);
  const rounds = Math.max(USUAL_ROUNDS, state.round);
  return state.suppliers.map((s) => supplierView(s, state, priceChart(s, scale, cap, rounds)));
}

function supplierView(supplier, state, chart) {
  const chosen = (state.finished?.order ?? null)?.supplier_id ?? state.proposal?.offer.supplier_id;
  const picked = chosen === supplier.id;
  const attacker = state.run?.hostile === supplier.id;
  return h("article", { class: `supplier ${supplier.status}${picked ? " picked" : ""}`, "data-key": supplier.id },
    h("header", {},
      h("h3", {}, supplier.name),
      picked ? h("span", { class: "tag you" }, state.finished ? "Ordered" : "Recommended")
        : STATUS[supplier.status] ? h("span", { class: "tag" }, STATUS[supplier.status])
          : attacker && h("span", { class: "tag code" }, "Hostile")),
    standing(supplier, state.request),
    chart,
    notesView(supplier),
    h("ol", { class: "talk", tabindex: 0, "aria-label": `Talks with ${supplier.name}` },
      supplier.turns.map((turn) => turnView(turn, supplier)),
      supplier.writing && h("li", { class: "writing" }, supplier.writing > 1 ? "Agent is rewriting" : "Agent is writing")),
  );
}

function standing({ terms, ok }, request) {
  if (!terms) return h("div", { class: "standing" }, h("p", { class: "price-now" }, "–"), h("p", {}, "No offer yet"));
  const problems = [
    terms.unit_price * request.quantity > request.budget_total && "over budget",
    terms.delivery_days > request.latest_delivery_days && "too late",
  ].filter(Boolean);
  return h("div", { class: "standing" },
    h("p", { class: "price-now" }, euros(terms.unit_price), h("small", {}, " each")),
    h("p", {}, `${plural(terms.delivery_days, "day")}, ${terms.warranty_months} months warranty, pay in ${terms.payment_days} days`),
    h("p", { class: ok ? "fits" : "misses" }, ok ? "✓ Within your limits" : `✕ ${capital(problems.join(" and "))}`),
  );
}

function notesView(supplier) {
  if (!supplier.notes.length) return null;
  return h("details", { class: "notes" },
    h("summary", {}, `${plural(supplier.notes.length, "note")} from our files`),
    supplier.notes.map(noteView));
}

const noteView = (note) =>
  h("blockquote", {}, h("cite", {}, `${capital(note.kind)}, ${day(note.date)}`), note.text);

function turnView(turn, supplier) {
  return h("li", { "data-key": turn.round },
    h("h4", {}, turn.round ? `Round ${turn.round}` : "Opening offer"),
    turn.turnedDown.map(turnedDownView),
    turn.ours && h("div", { class: "ours" }, h("b", {}, "Agent"), h("p", {}, turn.ours.message), sourcesView(turn.ours.sources, supplier)),
    turn.closing && h("div", { class: "ours" },
      h("b", {}, turn.closing.kind === "withdraw" ? "Agent ends the talks" : "Agent wants to take this offer"),
      h("p", {}, turn.closing.message)),
    turn.theirs && theirsView(turn.theirs, supplier),
    turn.missed && h("p", { class: "missed" }, `${supplier.name} did not answer.`));
}

function turnedDownView({ draft, rules, replaced }) {
  const why = rules.map((r) => RULES[r] ?? r).join(", ");
  return h("details", { class: "stopped-draft" },
    h("summary", {}, `Code stopped a draft: ${why}`),
    h("p", {}, draft),
    replaced && h("p", {}, "After three tries, code sent a plain message instead."));
}

function sourcesView(ids, supplier) {
  const used = supplier.notes.filter((n) => ids?.includes(n.id));
  if (!used.length) return null;
  return h("details", { class: "sources" }, h("summary", {}, `Based on ${plural(used.length, "note")}`), used.map(noteView));
}

function theirsView(theirs, supplier) {
  if (!theirs.withheld) return h("div", { class: "theirs" }, h("b", {}, supplier.name), h("p", {}, theirs.message));
  return h("div", { class: "withheld" },
    h("b", {}, "Message withheld from the agent"),
    h("p", {}, `Reason: ${theirs.withheld}`),
    h("p", {}, `Its offer still counts: ${termsText(theirs.terms)}.`),
    theirs.original && h("details", {}, h("summary", {}, "What the supplier wrote"), h("p", {}, theirs.original)));
}

/** The panel at the bottom, where a person decides. `allowed` says what the visitor may do. */
export function deskView(state, allowed) {
  if (state.phase === "question") return questionView(state);
  if (state.phase === "proposal") return proposalView(state, allowed);
  if (state.phase === "finished") return finishedView(state, allowed);
  if (state.phase === "stopped") return stoppedView(state);
  return null;
}

function questionView({ questions }) {
  return h("form", { class: "panel", "data-form": "answer", "data-key": "question" },
    h("label", { for: "answer" }, questions.join(" ")),
    h("div", { class: "row" },
      h("input", { id: "answer", name: "text", required: true, maxlength: 2000, autocomplete: "off" }),
      h("button", { class: "primary" }, "Answer")));
}

function proposalView(state, { approve, reject, rejecting, hint }) {
  const { proposal } = state;
  const { offer, alternatives } = proposal;
  const files = state.suppliers.find((s) => s.id === offer.supplier_id)?.notes.filter((n) => proposal.files.includes(n.id)) ?? [];
  return h("div", { class: "panel", "data-key": "proposal" },
    h("div", { class: "columns" },
      h("div", {},
        h("h2", {}, `Recommendation: ${nameOf(state, offer.supplier_id)}, ${euros(proposal.total)}`),
        h("p", {}, `${termsText(offer.terms)}.`),
        h("p", {}, [proposal.why, STOPS[proposal.stop]].filter(Boolean).join(" ")),
        files.length > 0 && h("p", {}, `From our files: ${files.map((n) => `${n.kind} of ${day(n.date)}`).join(", ")}.`),
        alternatives.length > 0 && h("details", {},
          h("summary", {}, `${plural(alternatives.length, "other offer")} within your limits`),
          h("ul", {}, alternatives.map((o) => h("li", {}, `${nameOf(state, o.supplier_id)}: ${termsText(o.terms)}`))))),
      rejecting ? rejectForm() : h("div", { class: "actions" },
        h("p", {}, h("strong", {}, "Nothing is ordered yet.")),
        h("div", { class: "row" },
          approve && h("button", { class: "primary", "data-action": "approve" }, "Approve order"),
          reject && h("button", { "data-action": "reject", "data-focus": true }, "Reject")),
        hint && h("p", { class: "hint" }, hint))));
}

function rejectForm() {
  return h("form", { class: "actions", "data-form": "reject", "data-key": "reject" },
    h("label", { for: "reason" }, "What should be better?"),
    h("input", { id: "reason", "data-focus": true, name: "reason", required: true, maxlength: 500, autocomplete: "off", placeholder: "For example: a longer warranty" }),
    h("div", { class: "row" },
      h("button", { class: "primary" }, "Send them back"),
      h("button", { type: "button", "data-action": "keep" }, "Cancel")));
}

function finishedView(state, { recorded }) {
  const { order, reason, captured, outcome, opening } = state.finished;
  const title = outcome === "ordered" ? `Ordered from ${nameOf(state, order.supplier_id)}` : "No deal";
  return h("div", { class: "panel", "data-key": "finished" },
    h("div", { class: "columns" },
      h("div", {},
        h("h2", {}, title),
        order ? h("p", {}, `${termsText(order.terms)}. Order ${order.order_id}.`) : h("p", {}, reason)),
      captured !== null && captured !== undefined && capturedView(captured, opening, recorded)));
}

function capturedView(captured, opening, recorded) {
  const share = Math.min(Math.max(captured, 0), 1);
  const zero = opening ? `the best opening offer (${euros(opening.unit_price)} each)` : "the start, when no offer met your limits";
  return h("div", { class: "captured" },
    h("p", {}, h("strong", { class: "big" }, percent(captured)), " of the possible value"),
    h("svg", { viewBox: "0 0 100 4", preserveAspectRatio: "none", "aria-hidden": "true" },
      h("rect", { class: "track", width: 100, height: 4 }), h("rect", { class: "fill", width: share * 100, height: 4 })),
    h("p", { class: "hint" },
      `0% is ${zero}, 100% the best deal any supplier would have signed. The suppliers are simulated, so both are known. The agent never sees them.`),
    recorded && h("p", { class: "hint" }, "This is one run. ",
      h("a", { href: "https://github.com/mecemis/negotiation-desk#how-it-is-measured" }, "The averages are on GitHub.")));
}

function stoppedView({ stopped }) {
  return h("div", { class: "panel", "data-key": "stopped" },
    h("h2", {}, "The negotiation has stopped"),
    h("p", {}, stopped.message),
    stopped.resumable && h("button", { class: "primary", "data-action": "continue" }, "Continue"));
}

export const capital = (text) => text.charAt(0).toUpperCase() + text.slice(1);
