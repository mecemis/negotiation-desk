// The standing price of one supplier, round by round. All suppliers share one scale and one budget line.
import { h } from "./dom.js";
import { euros } from "./format.js";

const WIDTH = 240;
const HEIGHT = 56;
const PAD = 8;

export function scaleFor(suppliers, cap) {
  const prices = [cap, ...suppliers.flatMap((s) => s.prices.map((p) => p.price))];
  const low = Math.min(...prices);
  const high = Math.max(...prices);
  return { low, high: high === low ? low + 1 : high };
}

export function priceChart(supplier, scale, cap, rounds) {
  if (!supplier.prices.length) return h("div", { class: "chart" });
  const x = (round) => PAD + (round / Math.max(rounds, 1)) * (WIDTH - 2 * PAD);
  const y = (price) => PAD + ((scale.high - price) / (scale.high - scale.low)) * (HEIGHT - 2 * PAD);
  const points = supplier.prices.map(({ round, price }) => [x(round), y(price)]);
  const [endX, endY] = points.at(-1);
  const story = supplier.prices.map((p) => `${p.round ? `round ${p.round}` : "opening"} ${euros(p.price)}`).join(", ");
  return h("figure", { class: "chart" },
    h("svg", { viewBox: `0 0 ${WIDTH} ${HEIGHT}`, role: "img", "aria-label": `Price per unit: ${story}. Budget limit ${euros(cap)}.` },
      h("line", { class: "cap", x1: 0, x2: WIDTH, y1: y(cap), y2: y(cap) }),
      h("path", { class: "price", d: points.map(([px, py], i) => `${i ? "L" : "M"}${px.toFixed(1)} ${py.toFixed(1)}`).join("") }),
      h("circle", { class: "end", cx: endX, cy: endY, r: 4 }),
      supplier.prices.map(({ round, price }) => {
        const label = `${round ? `Round ${round}` : "Opening"}: ${euros(price)}`;
        return h("rect", { class: "hit", "data-hint": label, x: x(round) - 14, y: 0, width: 28, height: HEIGHT });
      }),
    ),
    h("figcaption", {}, `Dashed line: your limit, ${euros(cap)}`),
  );
}
