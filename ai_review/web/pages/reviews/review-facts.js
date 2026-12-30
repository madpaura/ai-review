// The panel at the side of a review: its result, who should look at it, memory and checks.
import { projectAddress } from "../../app/places.js";
import { meter } from "../../components/basics.js";
import { property } from "../../components/layout.js";
import { avatar, projectMark } from "../../components/names.js";
import { reviewStatus, SEVERITIES, status, statusIcon } from "../../components/status.js";
import { html } from "../../lib/dom.js";
import { capitalize, duration } from "../../lib/format.js";

const TOOL_LEVELS = {
  ok: "pass",
  passed: "pass",
  failed: "fail",
  error: "fail",
  skipped: "",
  running: "running",
};
const RISK_LEVELS = { high: "high", medium: "medium", low: "low" };

export function reviewFacts(review, openCounts) {
  const { summary, metrics, tools } = review;
  const { memory, seconds, diff_coverage: coverage } = metrics;
  return html`
    <aside class="rail" aria-label="About this review">
      <dl>
        ${property("Result", reviewStatus(review))}
        ${
          summary.risk &&
          property(
            "Risk",
            status(RISK_LEVELS[summary.risk] || "info", capitalize(summary.risk)),
            html`<p class="small">${summary.risk_reason}</p>`,
          )
        }
        ${property("Open", openFindings(openCounts))}
        ${summary.since && sinceLast(summary.since)}
        ${
          summary.review_minutes &&
          property("Time for a person", `About ${summary.review_minutes} min`)
        }
        ${
          summary.reviewers?.length > 0 &&
          property(
            "Suggested reviewers",
            summary.reviewers.map((name) => html`<div class="who">${avatar(name)}${name}</div>`),
          )
        }
        ${property(
          "Project",
          html`
            <a class="who" href=${projectAddress(review.project_id)}>
              ${projectMark(review.project)}${review.project}
            </a>
          `,
        )}
        ${isKnown(seconds) && property("Took", duration(seconds))}
        ${isKnown(coverage) && property("Tested lines", `${coveragePercent(coverage)}%`)}
      </dl>
      ${memory && [html`<h3>Memory</h3>`, memory.regions.map(regionLine)]}
      ${tools.length > 0 && [html`<h3>Checks</h3>`, checkList(tools)]}
    </aside>
  `;
}

const isKnown = (value) => value !== null && value !== undefined;

/** Older reviews hold the number itself. */
const coveragePercent = (coverage) =>
  typeof coverage === "object" ? (coverage.pct ?? "–") : coverage;

function openFindings(counts) {
  const found = SEVERITIES.filter((severity) => counts[severity]);
  if (!found.length) return "No findings";
  return found.map(
    (severity) => html`<div>${status(severity, `${counts[severity]} ${severity}`)}</div>`,
  );
}

const sinceLast = ({ run, fixed, new: added, open }) =>
  property(
    "Since the last",
    html`<a href="#/runs/${run}">${fixed} fixed, ${added.length} new</a>`,
    html`<p class="small">${open} still open</p>`,
  );

const regionLine = ({ name, pct }) => html`
  <div class="region"><span>${name}</span>${meter(pct)}<span>${pct}%</span></div>
`;

const checkList = (tools) => html`
  <ul class="list checks">
    ${tools.map((tool) => {
      const result = capitalize(tool.status);
      return html`
        <li>
          ${statusIcon(TOOL_LEVELS[tool.status] ?? "", result)}
          <span class="wrap">${tool.name}</span>
          <span class="small">${isKnown(tool.seconds) ? `${tool.seconds} s` : result}</span>
        </li>
      `;
    })}
  </ul>
`;
