// How the change fits into the memory of an embedded target.
import { meter } from "../../components/basics.js";
import { card } from "../../components/layout.js";
import { numberCell, numeric, table } from "../../components/table.js";
import { html } from "../../lib/dom.js";
import { fileSize } from "../../lib/format.js";
import { icon } from "../../lib/icons.js";

export const memoryCard = ({ regions, stack, moves, profiled }) =>
  card(
    { title: "Memory fitment", isFlush: true },
    regionTable(regions),
    (stack || moves.length > 0) && html`<div class="pad">${stack && worstCaseStack(stack)}</div>`,
    moves.length > 0 && placementPlan(moves, profiled),
  );

function change(bytes) {
  if (bytes === null || bytes === undefined) return "–";
  return (bytes > 0 ? "+" : "") + fileSize(bytes);
}

const regionTable = (regions) =>
  table(
    ["Region", "Fill", numeric("Used"), numeric("Size"), numeric("This change")],
    regions.map(
      (region) => html`
        <tr>
          <td><strong>${region.name}</strong></td>
          <td class="fill"><div>${meter(region.pct)}${region.pct}%</div></td>
          ${numberCell(fileSize(region.used))}
          ${numberCell(fileSize(region.size))}
          ${numberCell(change(region.delta))}
        </tr>
      `,
    ),
  );

const worstCaseStack = ({ worst, size, path, uncounted }) => [
  html`
    <p>
      <strong>Worst-case stack </strong>
      ${fileSize(worst)}${size && ` of ${fileSize(size)} reserved`}
      <br />
      <span class="path">
        ${path.map((name, index) => [index > 0 && icon("chevron"), html`<code>${name}</code>`])}
      </span>
    </p>
  `,
  uncounted?.length > 0 &&
    html`<p class="small">Not counted, stack use unknown: ${uncounted.join(", ")}</p>`,
];

/** What to move into or out of the fast memory. */
const placementPlan = (moves, isMeasured) => [
  html`
    <div class="pad">
      <h3>Placement plan</h3>
      <p class="small">
        ${
          isMeasured
            ? "Based on measured cycles."
            : "Based on names and interrupt call paths. Confirm with a profile."
        }
      </p>
    </div>
  `,
  table(
    ["Symbol", numeric("Size"), "From", "To", "Why"],
    moves.map(
      (move) => html`
        <tr>
          <td><code>${move.symbol}</code></td>
          ${numberCell(fileSize(move.size))}
          <td>${move.from}</td>
          <td>${move.to}</td>
          <td>${move.why}</td>
        </tr>
      `,
    ),
  ),
];
