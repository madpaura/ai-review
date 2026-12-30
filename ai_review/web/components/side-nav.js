// The list of pages beside a form or an article.
import { html } from "../lib/dom.js";
import { icon } from "../lib/icons.js";

/** Parts are `{ title, links }`, and links are `{ title, address, icon, isCurrent }`. */
export const sideNav = (label, parts) => html`
  <nav class="sub-nav" aria-label=${label}>
    ${parts.map(({ title, links }) => [
      html`<h3>${title}</h3>`,
      html`
        <ul class="list">
          ${links.map(
            (link) => html`
              <li>
                <a href=${link.address} aria-current=${link.isCurrent ? "page" : null}>
                  ${icon(link.icon)}${link.title}
                </a>
              </li>
            `,
          )}
        </ul>
      `,
    ])}
  </nav>
`;
