// Builds nodes from plain data. Text always becomes a text node, so no message can turn into markup.

const SVG = "http://www.w3.org/2000/svg";
const SVG_TAGS = new Set(["svg", "path", "line", "circle", "g", "rect"]);

export function h(tag, attributes = {}, ...children) {
  const node = SVG_TAGS.has(tag) ? document.createElementNS(SVG, tag) : document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (value === null || value === undefined || value === false) continue;
    node.setAttribute(name, value === true ? "" : String(value));
  }
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : String(child));
  }
  return node;
}

/** Makes `parent` look like `next` and touches only what differs, so focus and opened details survive. */
export function show(parent, ...next) {
  const wanted = next.flat(Infinity).filter((n) => n !== null && n !== undefined && n !== false);
  wanted.forEach((node, i) => {
    const current = parent.childNodes[i];
    if (!current) parent.append(node);
    else if (!alike(current, node)) current.replaceWith(node);
    else if (node.nodeType === Node.TEXT_NODE) {
      if (current.data !== node.data) current.data = node.data;
    } else {
      copyAttributes(current, node);
      show(current, [...node.childNodes]);
    }
  });
  while (parent.childNodes.length > wanted.length) parent.lastChild.remove();
}

function alike(a, b) {
  return a.nodeName === b.nodeName && a.nodeType === b.nodeType && key(a) === key(b);
}

const key = (node) => node.getAttribute?.("data-key") ?? null;

function copyAttributes(current, next) {
  const kept = current.nodeName === "DETAILS" ? "open" : null; // the visitor's choice
  for (const { name } of [...current.attributes]) {
    if (name !== kept && !next.hasAttribute(name)) current.removeAttribute(name);
  }
  for (const { name, value } of next.attributes) {
    if (current.getAttribute(name) !== value) current.setAttribute(name, value);
  }
}
