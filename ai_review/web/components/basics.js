// The small parts every page is made of.
import { html } from "../lib/dom.js";
import { age, dateAndTime } from "../lib/format.js";
import { icon } from "../lib/icons.js";

export const link = (href, ...content) => html`<a href=${href}>${content}</a>`;

/** A link to another server, such as the pull request. */
export const outsideLink = (href, ...content) =>
  html`<a href=${href} rel="noreferrer">${content}</a>`;

export const small = (...content) => html`<span class="small">${content}</span>`;

export const pill = (...content) => html`<span class="pill">${content}</span>`;

/**
 * A button, or a link that looks like one if it has an `href`.
 * `kind` is "" (plain), "main" (the one main action of a page) or "ghost" (without a frame).
 * A button without text needs a `label`.
 */
export function button(
  text,
  { icon: iconName, kind = "", href, onclick, type = "button", label, disabled } = {},
) {
  const title = label && !text ? label : null;
  const content = [iconName && icon(iconName), text];
  if (href) {
    return html`<a class="btn ${kind}" href=${href} aria-label=${label} title=${title}>${content}</a>`;
  }
  return html`
    <button
      class=${kind}
      type=${type}
      onclick=${onclick}
      aria-label=${label}
      title=${title}
      disabled=${disabled}
    >${content}</button>
  `;
}

/** A button that looks like a link in the text. */
export const textButton = (text, onclick, { label, isSmall = false } = {}) => html`
  <button
    type="button"
    class=${isSmall ? "link small" : "link"}
    aria-label=${label}
    onclick=${onclick}
  >${text}</button>
`;

/** How long ago something was, with the full time when the mouse is over it. */
export const timeAgo = (time) =>
  html`<time title=${dateAndTime(time)} datetime=${time + "Z"}>${age(time)}</time>`;

/** One choice out of a few, as joined buttons. Items are `{ value, text, count }`. */
export function segments(label, items, selected, onchange) {
  const box = html`<div class="segments" role="group" aria-label=${label}></div>`;
  const choose = (value) => {
    if (value === selected) return;
    selected = value;
    draw();
    box.querySelector("[aria-pressed=true]").focus();
    onchange(value);
  };
  const draw = () =>
    box.replaceChildren(
      ...items.map(
        ({ value, text, count }) => html`
          <button
            type="button"
            aria-pressed=${String(value === selected)}
            onclick=${() => choose(value)}
          >${text}${count !== undefined && countLabel(count)}</button>
        `,
      ),
    );
  draw();
  return box;
}

export const countLabel = (count) => html`<span class="count">${count}</span>`;

/** A drop-down list. Options are `{ value, text }`. */
export const select = (options, selected, props = {}) => html`
  <select ...${props}>
    ${options.map(
      ({ value, text }) =>
        html`<option value=${value} selected=${String(value) === String(selected)}>${text}</option>`,
    )}
  </select>
`;

/** A search box. `onsearch` gets the text on every key. */
export const searchBox = (placeholder, onsearch) => html`
  <label class="searchbox">
    ${icon("search")}
    <input
      type="search"
      placeholder=${placeholder}
      aria-label=${placeholder}
      oninput=${(event) => onsearch(event.target.value)}
    />
  </label>
`;

/** A label above its input. */
export const labelled = (text, input, className = "") =>
  html`<label class="labelled ${className}"><span>${text}</span>${input}</label>`;

/** How full something is, from 0 to 100. It turns yellow and then red unless `isPlain`. */
export function meter(percent, { isPlain = false } = {}) {
  const level = percent >= 95 ? "bad" : percent >= 85 ? "warn" : "";
  const bar = html`<i></i>`;
  bar.style.width = `${Math.min(percent, 100)}%`;
  return html`<div class="meter ${isPlain ? "plain" : level}">${bar}</div>`;
}
