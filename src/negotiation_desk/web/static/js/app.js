// Connects a source of events, a live run or a recording, to the page.
import { h, show } from "./dom.js";
import { readStart, startForm } from "./form.js";
import { follow, get, post } from "./live.js";
import { Player } from "./player.js";
import { initial, reduce } from "./state.js";
import { boardView, deskView, requestView } from "./view.js";

const LIVE = document.querySelector('meta[name="desk-mode"]').content === "live";
const SPEEDS = [1, 2, 4];
const HOW_TO_RUN = "https://github.com/mecemis/negotiation-desk#quick-start";
const NEAR_END_PX = 40;
const STATUS = {
  question: "has a question", proposal: "waits for you", stopped: "stopped", finished: "finished",
};
const [runsNode, requestNode, boardNode, deskNode] = ["runs", "request", "board", "desk"].map((id) => document.getElementById(id));

const page = {
  recordings: [], history: [], model: "",
  selected: null, // the name of a recording, the id of a run, or null for the form
  state: initial(), player: null, unfollow: null,
  offline: false, rejecting: false, busy: false, problem: null, speed: 1,
};

// Showing

let planned = false;
const shown = new WeakSet(); // the talks that have been scrolled to their end once

function render() {
  if (planned) return;
  planned = true;
  requestAnimationFrame(() => {
    planned = false;
    draw();
  });
}

function draw() {
  const atEnd = new Set([...document.querySelectorAll(".talk")].filter(isAtEnd));
  const deciding = deskNode.contains(document.activeElement);
  const { state } = page;
  show(runsNode, navigation());
  show(requestNode, page.selected ? requestView(state) : LIVE && startForm(page.offline, page.model));
  show(boardNode, page.selected ? boardView(state) : []);
  show(deskNode,
    page.problem && h("p", { class: "problem", role: "alert", "data-key": "problem" }, page.problem),
    page.selected && deskView(state, allowed()));
  document.body.classList.toggle("busy", page.busy);
  for (const talk of document.querySelectorAll(".talk")) {
    if (atEnd.has(talk) || !shown.has(talk)) talk.scrollTop = talk.scrollHeight;
    shown.add(talk);
  }
  // The panel changes under the keyboard. Without this, the next Tab would start at the top of the page.
  if (deciding && !deskNode.contains(document.activeElement)) (deskNode.querySelector("[data-focus]") ?? deskNode).focus();
}

const isAtEnd = (node) => node.scrollHeight - node.scrollTop - node.clientHeight < NEAR_END_PX;

function navigation() {
  const recording = page.recordings.find((r) => r.name === page.selected);
  return [
    h("div", { class: "tabs" },
      LIVE && h("button", { "data-action": "new", "aria-current": page.selected ? null : "true" }, "New negotiation"),
      page.recordings.map((r) => tab(r.name, r.title)),
      LIVE && page.history.length > 0 && h("details", { class: "history", "data-key": "history" },
        h("summary", {}, "My negotiations"),
        h("div", {}, page.history.map((r) => tab(r.run_id, `${r.title}, ${STATUS[r.status] ?? "running"}`))))),
    recording && h("p", { class: "about" }, recording.about),
    page.player && controls(page.player),
  ];
}

const tab = (name, title) =>
  h("button", { "data-select": name, "data-key": name, "aria-current": name === page.selected ? "true" : null }, title);

function controls(player) {
  const playing = player.status === "playing";
  const idle = player.status === "waiting" || player.status === "ended";
  return h("div", { class: "controls" },
    player.status === "ended"
      ? h("button", { "data-action": "restart", "data-key": "restart" }, "Play again")
      : h("button", { "data-action": playing ? "pause" : "play", "data-key": "play", disabled: idle }, playing ? "Pause" : "Play"),
    h("button", { "data-action": "skip", disabled: idle }, "Skip ahead"),
    h("div", { class: "speeds", role: "group", "aria-label": "Speed" },
      SPEEDS.map((s) => h("button", { "data-speed": s, "aria-pressed": String(s === page.speed) }, `${s}×`))),
    h("progress", { max: 1, value: player.progress, "aria-label": "Progress" }),
    h("span", { class: "hint" }, `Recorded ${page.recordings.find((r) => r.name === page.selected)?.recorded ?? ""}`));
}

function allowed() {
  if (!page.player) return { approve: true, reject: true, rejecting: page.rejecting, recorded: false };
  const next = page.player.awaiting;
  const approve = next?.approved === true;
  const hint = !next ? null
    : approve ? ["In this recording the buyer approved. To decide for yourself, ", h("a", { href: HOW_TO_RUN }, "run the desk on your computer"), "."]
      : `In this recording the buyer rejected: “${next.reason}”`;
  return { approve, reject: Boolean(next) && !approve, hint, recorded: true };
}

// Choosing what to show

function leave() {
  page.player?.destroy();
  page.unfollow?.();
  Object.assign(page, { player: null, unfollow: null, state: initial(), rejecting: false, problem: null });
}

const onEvent = (event) => {
  page.state = reduce(page.state, event);
  if (event.type === "proposal") page.rejecting = false;
  render();
};

async function select(name) {
  leave();
  page.selected = name;
  history.replaceState(null, "", name ? `#${name}` : location.pathname);
  render();
  if (!name) return;
  if (name.startsWith("run-")) {
    page.unfollow = follow(name, onEvent, (connected) => {
      page.problem = connected ? null : "The desk does not answer. Start it again with: desk web";
      render();
    });
    return;
  }
  const { events } = await get(`recordings/${name}.json`);
  if (page.selected !== name || page.player) return; // the visitor has moved on
  page.player = new Player(events, onEvent, render);
  page.player.speed = page.speed;
  page.player.play();
}

const refreshHistory = async () => {
  if (LIVE) page.history = await get("api/runs");
  render();
};

/** One request at a time. A refusal is shown in the words of the desk. */
async function ask(action) {
  if (page.busy) return;
  Object.assign(page, { busy: true, problem: null });
  try {
    await action();
  } catch (error) {
    page.problem = error.message;
  } finally {
    page.busy = false;
    render();
  }
}

// What the visitor does

const run = (path) => `api/runs/${page.selected}/${path}`;
const ACTIONS = {
  new: () => ask(async () => {
    await select(null);
    await refreshHistory();
  }),
  play: () => page.player.play(),
  pause: () => page.player.pause(),
  skip: () => page.player.skip(),
  restart: () => select(page.selected),
  approve: () => (page.player ? page.player.decide() : ask(() => post(run("decision"), { approved: true }))),
  reject: () => {
    if (page.player) page.player.decide();
    else page.rejecting = true;
  },
  keep: () => { page.rejecting = false; },
  continue: () => ask(() => post(run("continue"))),
};
const FORMS = {
  start: (form) => ask(async () => {
    const { run_id: runId } = await post("api/runs", readStart(form));
    await select(runId);
    await refreshHistory();
  }),
  answer: (form) => ask(() => post(run("answer"), { text: form.elements.text.value })),
  reject: (form) => ask(() => post(run("decision"), { approved: false, reason: form.elements.reason.value })),
};

document.addEventListener("click", ({ target }) => {
  const button = target.closest("button");
  if (!button) return;
  const { action, select: name, speed } = button.dataset;
  if (name) ask(() => select(name));
  if (speed) {
    page.speed = Number(speed);
    if (page.player) page.player.speed = page.speed;
  }
  if (action) ACTIONS[action]();
  render();
});

document.addEventListener("submit", (event) => {
  event.preventDefault();
  FORMS[event.target.dataset.form]?.(event.target);
});

document.addEventListener("change", ({ target }) => {
  if (target.name !== "who") return;
  page.offline = target.value === "rules";
  render();
});

document.addEventListener("pointerover", ({ target }) => {
  const chart = target.closest?.(".chart");
  if (!chart) return;
  const caption = chart.querySelector("figcaption");
  if (target.dataset.hint && caption) caption.textContent = target.dataset.hint;
});
document.addEventListener("pointerout", ({ target }) => {
  if (target.dataset?.hint) render();
});

// Start

await ask(async () => {
  page.recordings = await get("recordings/index.json");
  if (LIVE) page.model = (await get("api/info")).model;
  await refreshHistory();
  const wanted = decodeURIComponent(location.hash.slice(1));
  const known = [...page.recordings.map((r) => r.name), ...page.history.map((r) => r.run_id)];
  await select(known.includes(wanted) ? wanted : LIVE ? null : page.recordings[0]?.name ?? null);
});
