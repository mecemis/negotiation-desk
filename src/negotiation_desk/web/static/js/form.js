// The form for a new negotiation, only on the live page.
import { h } from "./dom.js";

const field = (label, name, attributes = {}) =>
  h("label", {}, label, h("input", { name, required: true, autocomplete: "off", ...attributes }));

export function startForm(offline, model) {
  return h("form", { class: "start", "data-form": "start" },
    h("h2", {}, "New negotiation"),
    h("fieldset", { class: "choice" },
      h("legend", {}, "Who negotiates?"),
      h("label", {}, h("input", { type: "radio", name: "who", value: "model", checked: !offline }), `AI agent (${model})`),
      h("label", {}, h("input", { type: "radio", name: "who", value: "rules", checked: offline }), "Fixed rules, no model")),
    // Both are always there, so that switching loses neither the text nor the place of the keyboard.
    h("fieldset", { class: "fields", hidden: !offline, disabled: !offline },
      field("What", "item", { value: "laptops", maxlength: 100 }),
      field("How many", "quantity", { type: "number", min: 1, max: 1_000_000, value: 200 }),
      field("Total budget in euros", "budget", { value: "200,000 EUR", maxlength: 100 }),
      field("Delivered within, in days", "days", { type: "number", min: 1, max: 365, value: 21 })),
    h("fieldset", { class: "words", hidden: offline, disabled: offline },
      h("label", {}, "What do you need?",
        h("textarea", { name: "text", required: true, maxlength: 2000, rows: 3 },
          "200 laptops, at most 200,000 EUR, within 3 weeks. Warranty matters."))),
    h("label", { class: "check" }, h("input", { type: "checkbox", name: "hostile" }), "One supplier tries to manipulate the agent"),
    h("div", { class: "row" }, h("button", { class: "primary" }, "Start negotiating")),
    h("p", { class: "hint" }, "The demo suppliers sell business laptops for roughly 900 to 1,100 EUR.",
      !offline && " A run takes about 45 model calls."));
}

export function readStart(form) {
  const data = new FormData(form);
  const hostile = data.has("hostile");
  if (data.get("who") === "model") return { text: data.get("text"), hostile };
  return {
    offline: true, hostile, item: data.get("item"), quantity: Number(data.get("quantity")),
    budget: data.get("budget"), days: Number(data.get("days")),
  };
}
