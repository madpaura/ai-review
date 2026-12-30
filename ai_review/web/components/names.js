// People and projects, each with a coloured mark of its first letters.
import { html } from "../lib/dom.js";

const COLOURS = 8;

/** The same name always gets the same colour. */
const colourOf = (name) =>
  [...String(name)].reduce((sum, letter) => (sum * 31 + letter.charCodeAt(0)) >>> 0, 7) % COLOURS;

function initials(name) {
  const [first, second] = String(name)
    .split(/[\s._-]+/)
    .filter(Boolean);
  return ((first?.[0] || "?") + (second?.[0] || "")).toUpperCase();
}

export const avatar = (name) =>
  html`<span class="avatar colour-${colourOf(name)}" title=${name} aria-hidden="true">${initials(name)}</span>`;

/** The mark of a project. It is grey if the project is switched off. */
export const projectMark = (name, { isOff = false } = {}) =>
  html`<span class="project-mark colour-${isOff ? "off" : colourOf(name)}" aria-hidden="true">${initials(name)[0]}</span>`;

/** The project's mark and name in one frame, for lists that hold several projects. */
export const projectTag = (name) => html`<span class="tag">${projectMark(name)}${name}</span>`;
