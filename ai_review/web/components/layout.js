// The larger parts of a page: cards, lists, messages, and what shows while a page loads.
import { classNames, html } from "../lib/dom.js";
import { icon } from "../lib/icons.js";
import { countLabel } from "./basics.js";

/**
 * A framed part of a page.
 * `note` explains it under the title, `end` stands at the right side of the title, and `isFlush`
 * lets a table or a list reach the frame.
 */
export function card({ title, note, end, isFlush = false, className = "" }, ...content) {
  const hasHead = title || end;
  return html`
    <section class=${classNames("card", isFlush && "flush", className)}>
      ${
        hasHead &&
        html`
          <div class="cardhead">
            <div>
              ${title && html`<h2>${title}</h2>`}
              ${note && html`<p class="small">${note}</p>`}
            </div>
            ${end && html`<div class="end">${end}</div>`}
          </div>
        `
      }
      ${content}
    </section>
  `;
}

/** A card that opens when its title is clicked. */
export const foldedCard = (title, ...content) => html`
  <details class="card flush"><summary>${title}</summary>${content}</details>
`;

/** What a page says when it has nothing to show, and what to do about it. */
export const emptyState = (iconName, title, text, ...actions) => html`
  <div class="empty">
    <span class="disc">${icon(iconName)}</span>
    <h2>${title}</h2>
    ${text && html`<p>${text}</p>`}
    ${actions.length > 0 && html`<div class="bar center">${actions}</div>`}
  </div>
`;

/** A message in the page. Levels: "" (good to know), "care" and "bad". */
export const notice = (level, ...content) => html`
  <div class="notice ${level}">${icon(level ? "warn" : "info")}<div>${content}</div></div>
`;

/** A quiet line in place of an empty list. */
export const calmLine = (...content) => html`<p class="calm">${content}</p>`;

/** Rows under a common heading, with their number. */
export const rowGroup = ({ title, count, sign }, ...rows) => html`
  <section class="row-group">
    <h2 class="row-group-head">${sign}${title}${countLabel(count)}</h2>
    ${rows}
  </section>
`;

/** One line of a side panel: what it is, and its value. Use it inside a `<dl>`. */
export const property = (label, ...value) => html`
  <div class="property"><dt>${label}</dt><dd>${value}</dd></div>
`;

export const pageTitle = (text) => html`<h2 class="page">${text}</h2>`;

/** Grey shapes where the page will be. */
export const skeleton = () => html`
  <div class="skeleton" role="status" aria-label="Loading">
    <div class="skeleton-part row"><i></i><i></i><i></i><i></i></div>
    <div class="skeleton-part big"></div>
    <div class="skeleton-part lines"><i></i><i></i><i></i><i></i><i></i></div>
  </div>
`;
