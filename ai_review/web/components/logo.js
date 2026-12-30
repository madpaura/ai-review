// The mark of ai-review.
import { html } from "../lib/dom.js";
import { icon } from "../lib/icons.js";

export const logo = () => html`<span class="logo" aria-hidden="true">${icon("check")}</span>`;
