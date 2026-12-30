// Results and severities, each as a small drawing with its word.
import { html, svg } from "../lib/dom.js";
import { capitalize } from "../lib/format.js";

export const SEVERITIES = ["critical", "high", "medium", "low", "info"];

/** The drawing and its word. Levels: a severity, or pass, fail, warn, running, "" for none. */
export const status = (level, text) =>
  html`<span class="status ${level}">${drawing(level)}<span>${text}</span></span>`;

/** The drawing alone. The word is shown when the mouse is over it, and read aloud. */
export const statusIcon = (level, text) =>
  html`<span class="status ${level}" role="img" aria-label=${text} title=${text}>${drawing(level)}</span>`;

/** The number of open findings of each severity, such as `{ high: 2 }`. */
export const severityCounts = (counts) => html`
  <span class="counts">
    ${
      counts &&
      SEVERITIES.filter((severity) => counts[severity]).map(
        (severity) => html`
          <span>${statusIcon(severity, `${counts[severity]} ${severity}`)}${counts[severity]}</span>
        `,
      )
    }
  </span>
`;

// How a review ended, as [level, text].
const REVIEW_RESULTS = {
  pass: ["pass", "Passed"],
  fail: ["fail", "Needs changes"],
  failed: ["warn", "Failed"],
  running: ["running", "Running"],
  cancelled: ["", "Cancelled"],
  trial: ["", "Prompt trial"],
};

/** "pass" or "fail" for a finished review, otherwise what happened to it. */
export const reviewResult = (review) => (review.status === "done" ? review.verdict : review.status);

/** The level and text for a result of `reviewResult`. */
export const describeResult = (result) => REVIEW_RESULTS[result] || ["", capitalize(result)];

export function reviewStatus(review) {
  if (review.status === "trial") return status(review.verdict, "Prompt trial");
  return status(...describeResult(reviewResult(review)));
}

// ---- the drawings: bars like a phone signal for severities, circles for results ----------------

const BARS_LIT = { high: 3, medium: 2, low: 1, info: 0 };

function drawing(level) {
  const className = `status-sign ${level || "none"}`;
  return svg(
    "svg",
    { viewBox: "0 0 16 16", class: className, "aria-hidden": "true" },
    shape(level),
  );
}

function shape(level) {
  if (level in BARS_LIT) return signalBars(BARS_LIT[level]);
  switch (level) {
    case "critical":
      return [
        svg("rect", { x: 1.5, y: 1.5, width: 13, height: 13, rx: 3 }),
        cutOut("M8 4.5v4.2M8 11.3v.1"),
      ];
    case "pass":
      return [disc(), cutOut("M5.2 8.3l2 2 3.7-4.3")];
    case "fail":
    case "failed":
      return [disc(), cutOut("M5.9 5.9l4.2 4.2M10.1 5.9l-4.2 4.2")];
    case "running":
      return [
        ring("ring faint", 5.5),
        svg("path", { d: "M8 2.5A5.5 5.5 0 0 1 13.5 8", class: "ring spin" }),
      ];
    case "warn":
      return [ring("ring"), svg("path", { d: "M8 5a3 3 0 0 1 0 6z" })];
    default:
      return ring("ring dash");
  }
}

const disc = () => svg("circle", { cx: 8, cy: 8, r: 6.5 });
const ring = (className, r = 5.7) => svg("circle", { cx: 8, cy: 8, r, class: className });
const cutOut = (d) => svg("path", { d, class: "cut" });

const signalBars = (lit) =>
  [
    { x: 2, y: 9, height: 5 },
    { x: 6.5, y: 6, height: 8 },
    { x: 11, y: 3, height: 11 },
  ].map((bar, index) => svg("rect", { ...bar, width: 3, rx: 1, class: index < lit ? "" : "off" }));
