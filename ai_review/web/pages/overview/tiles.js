// The row of numbers at the top of the overview.
import { sparkline } from "../../lib/charts.js";
import { html } from "../../lib/dom.js";
import { dollars, duration, percent, plural } from "../../lib/format.js";

const BETTER_WHEN_LOWER = -1;
const NEITHER = 0;

export function numberTiles({ kpi: now, before, reviews, passed, spend }) {
  const withUnit = (value, unit) => (value === null ? null : value + unit);
  const tokens = (now.tokens / 1000).toLocaleString(undefined, { maximumFractionDigits: 0 });
  const failed = now.failed_runs ? `, ${now.failed_runs} failed` : "";
  return html`
    <div class="tiles">
      ${tile("Reviews", now.reviews, {
        note: plural(now.pull_requests, "pull request") + failed,
        change: change(now.reviews, before.reviews, NEITHER),
        line: reviews,
      })}
      ${tile("Passed the gate", withUnit(now.pass_rate, "%"), {
        note: "of reviews",
        change: changeInPoints(now.pass_rate, before.pass_rate),
        line: passed,
      })}
      ${tile("Open high or critical", now.open_blocking, { note: "findings" })}
      ${tile("Acted on", withUnit(now.accepted, "%"), {
        note: now.decided ? `of ${now.decided} closed findings` : "none closed yet",
      })}
      ${tile("Time to review", duration(now.median_seconds), {
        note: "median",
        change: change(now.median_seconds, before.median_seconds, BETTER_WHEN_LOWER),
      })}
      ${tile("Time to merge", withUnit(now.median_hours_to_merge, " h"), {
        note: "median",
        change: change(now.median_hours_to_merge, before.median_hours_to_merge, BETTER_WHEN_LOWER),
      })}
      ${tile("Model cost", dollars(now.cost), {
        note: `${tokens}K tokens, estimate`,
        change: change(now.cost, before.cost, NEITHER),
        line: spend,
      })}
    </div>
  `;
}

const tile = (label, value, { note, change: moved, line }) => html`
  <div class="tile">
    <span class="label">${label}</span>
    <div class="value"><b>${value ?? "–"}</b>${moved}</div>
    <span class="small">${note}</span>
    ${line?.some(Boolean) && sparkline(line)}
  </div>
`;

/** How a number moved since the period before, in percent. */
function change(now, before, direction) {
  if (now === null || !before) return null;
  const moved = percent(Math.abs(now - before), before);
  if (moved === 0) return null;
  const isUp = now > before;
  if (direction === NEITHER) return changeLabel(isUp, `${moved}%`, "");
  return changeLabel(isUp, `${moved}%`, isUp ? "worse" : "better");
}

/** The same for a number that is a percentage itself. Higher is better. */
function changeInPoints(now, before) {
  if (now === null || before === null || now === before) return null;
  const isUp = now > before;
  return changeLabel(isUp, `${Math.abs(now - before)} pts`, isUp ? "better" : "worse");
}

const changeLabel = (isUp, text, className) => html`
  <span class="moved ${className}" title="Compared with the period before">
    ${isUp ? "↑" : "↓"}${` ${text}`}
  </span>
`;
