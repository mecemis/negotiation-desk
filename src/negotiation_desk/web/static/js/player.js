// Plays the events of a recording. It stops where the buyer had to decide, and lets the visitor do it.

const LONGEST_MS = 1800; // a model thinks for many seconds, nobody wants to watch that
const READING_MS = 450;
const TO_READ = new Set(["reply", "withheld", "sent", "turned_down", "closing"]);

export function delay(previous, next, speed) {
  const recorded = Math.min(Math.max(next.at - previous.at, 0), LONGEST_MS);
  return Math.max(recorded, TO_READ.has(previous.type) ? READING_MS : 0) / speed;
}

export class Player {
  #events;
  #onEvent;
  #onChange;
  #next = 0;
  #timer = null;

  constructor(events, onEvent, onChange) {
    this.#events = events;
    this.#onEvent = onEvent;
    this.#onChange = onChange;
    this.speed = 1;
    this.status = "paused"; // playing, paused, waiting, ended
  }

  get progress() {
    return this.#next / this.#events.length;
  }

  /** The recorded decision or answer that comes next, while the player waits for the visitor. */
  get awaiting() {
    return this.status === "waiting" ? this.#events[this.#next] : null;
  }

  play() {
    if (this.status !== "paused") return;
    this.#set("playing");
    this.#step();
  }

  pause() {
    if (this.status !== "playing") return;
    clearTimeout(this.#timer);
    this.#set("paused");
  }

  decide() {
    if (this.status !== "waiting") return;
    this.#set("playing");
    this.#show();
    this.#schedule();
  }

  skip() {
    if (this.status !== "playing" && this.status !== "paused") return;
    clearTimeout(this.#timer);
    while (!this.#stopsHere()) this.#show();
  }

  destroy() {
    clearTimeout(this.#timer);
    this.status = "ended";
  }

  #step() {
    if (this.#stopsHere()) return;
    this.#show();
    this.#schedule();
  }

  #schedule() {
    if (this.#stopsHere()) return;
    const wait = delay(this.#events[this.#next - 1], this.#events[this.#next], this.speed);
    this.#timer = setTimeout(() => this.#step(), wait);
  }

  #show() {
    this.#onEvent(this.#events[this.#next++]);
  }

  #stopsHere() {
    const next = this.#events[this.#next];
    if (!next) this.#set("ended");
    else if (next.type === "decision" || next.type === "answer") this.#set("waiting");
    else return false;
    return true;
  }

  #set(status) {
    this.status = status;
    this.#onChange();
  }
}
