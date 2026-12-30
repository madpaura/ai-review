// Tables. Columns with numbers can be sorted by a click on the heading.
import { html } from "../lib/dom.js";

/** The heading of a column that holds numbers. */
export const numeric = (title) => ({ title, isNumeric: true });

export const numberCell = (value, className = "") =>
  html`<td class="num ${className}">${value === null || value === undefined ? "" : String(value)}</td>`;

/** `columns` are titles, or `numeric(title)`. `rows` are `<tr>` nodes. */
export function table(columns, rows) {
  const body = html`<tbody>${rows}</tbody>`;
  const canSort = rows.length > 1;

  const heading = (column, index) => {
    if (!column.isNumeric) return html`<th class="" scope="col">${column}</th>`;
    if (!canSort) return html`<th class="num" scope="col">${column.title}</th>`;
    const cell = html`
      <th class="num" scope="col">
        <button type="button" class="sort" onclick=${() => sortBy(cell, index, body)}>
          ${column.title}
        </button>
      </th>
    `;
    return cell;
  };

  return html`
    <div class="scroll">
      <table>
        <thead><tr>${columns.map(heading)}</tr></thead>
        ${body}
      </table>
    </div>
  `;
}

/** The numbers of a chart as a table that opens on a click, for people who cannot see the chart. */
export const tableBehindChart = (columns, rows) => html`
  <details class="plain">
    <summary class="small">Show as table</summary>
    ${table(
      columns,
      rows.map(
        ([first, ...numbers]) =>
          html`<tr><td>${String(first)}</td>${numbers.map((value) => numberCell(value))}</tr>`,
      ),
    )}
  </details>
`;

/** The largest first, then the other way round on the next click. */
function sortBy(heading, index, body) {
  const isDescending = heading.getAttribute("aria-sort") !== "descending";
  for (const other of heading.parentNode.children) other.removeAttribute("aria-sort");
  heading.setAttribute("aria-sort", isDescending ? "descending" : "ascending");

  const valueOf = (row) => sortValue(row.children[index]?.textContent.trim() ?? "");
  const rows = [...body.children].map((row) => ({ row, value: valueOf(row) }));
  rows.sort((a, b) => (isDescending ? compare(b.value, a.value) : compare(a.value, b.value)));
  body.append(...rows.map(({ row }) => row));
}

function sortValue(text) {
  if (text === "–") return -Infinity;
  const number = parseFloat(text.replace(/[$,%\s]/g, ""));
  const looksNumeric = /^[\s$+-]*[\d.,]/.test(text);
  return looksNumeric && !Number.isNaN(number) ? number : text.toLowerCase();
}

/** Numbers count as more than words, so the first click puts them at the top. */
function compare(a, b) {
  if (typeof a !== typeof b) return typeof a === "number" ? 1 : -1;
  return (a > b) - (a < b);
}
