// Builds the page. Every value becomes a DOM node and is never parsed as HTML, so text from a pull
// request cannot run as code.
import htm from "../vendor/htm.js";

const isShown = (child) => child !== null && child !== undefined && child !== false && child !== "";

const flatten = (children) => children.flat(Infinity).filter(isShown);

/** One element. `onclick` and the like take a function. null, undefined and false leave a prop out. */
export function element(tag, props, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(props ?? {})) setProp(node, name, value);
  node.append(...flatten(children));
  return node;
}

// These exist on the element but cannot be written, or differ from the attribute of the same name.
const ATTRIBUTE_ONLY = ["list", "form", "spellcheck"];

function setProp(node, name, value) {
  if (value === null || value === undefined || value === false) return;
  if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
  else if (name === "class") node.className = value;
  else if (name in node && !ATTRIBUTE_ONLY.includes(name)) node[name] = value;
  else node.setAttribute(name, value === true ? "" : value);
}

/**
 * Markup with values in it:
 *
 *   html`<a class="row" href=${address} onclick=${open}>${title}</a>`
 *
 * It gives a node, or a list of nodes if there are several at the top. A value can be text, a node,
 * a list of these, or null and false for nothing.
 */
export const html = htm.bind(function (tag, props, ...children) {
  this[0] = 3; // tells htm to build new nodes each time, because a node can be in one place only
  return element(tag, props, ...children);
});

/** Joins the class names that apply: `classNames("card", isFlush && "flush")`. */
export const classNames = (...names) => names.filter(Boolean).join(" ");

const SVG = "http://www.w3.org/2000/svg";

/** One element of a drawing. */
export function svg(tag, attributes, ...children) {
  const node = document.createElementNS(SVG, tag);
  for (const [name, value] of Object.entries(attributes ?? {})) {
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else node.setAttribute(name, value);
  }
  node.append(...flatten(children));
  return node;
}

/** Puts `content` in place of what the node holds. */
export const fill = (node, ...content) => node.replaceChildren(...flatten(content));

let lastId = 0;

/** An id for a control, so its label can point to it. */
export const newId = () => `control-${++lastId}`;
