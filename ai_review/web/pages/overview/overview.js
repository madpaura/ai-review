// The overview of everything, one group or one project: numbers, what needs attention, and charts.
import { api } from "../../app/api.js";
import { addressIn, projectAddress, scopeQuery } from "../../app/places.js";
import { goTo } from "../../app/router.js";
import { isAdmin, projectById, state } from "../../app/state.js";
import { button, link, segments } from "../../components/basics.js";
import { calmLine, card, emptyState, notice } from "../../components/layout.js";
import { reviewRow } from "../../components/review-row.js";
import { reviewResult, SEVERITIES } from "../../components/status.js";
import { html } from "../../lib/dom.js";
import { plural } from "../../lib/format.js";
import { icon } from "../../lib/icons.js";
import { breakdownCard } from "./breakdown.js";
import { chartCards } from "./charts.js";
import { ruleOutcomesCard } from "./rule-outcomes.js";
import { setupCard } from "./setup.js";
import { numberTiles } from "./tiles.js";

const PERIODS = [7, 30, 90].map((days) => ({ value: days, text: `${days} days` }));
const DEFAULT_DAYS = 30;
const MOST_ROWS = 7;

export async function overviewPage(place) {
  if (!state.projects.length) return welcome();

  const { projectId } = place;
  const days = Number(place.query.get("days") || DEFAULT_DAYS);
  place.actions = segments("Period", PERIODS, days, (chosen) =>
    goTo(`${addressIn(place)}?days=${chosen}`),
  );

  const scope = scopeQuery(place);
  const [metrics, { runs: reviews }, adminNotices] = await Promise.all([
    api.get(`/metrics?days=${days}&${scope}`),
    api.get(`/runs?${scope}`),
    projectId && isAdmin() && noticesForAdmin(projectId),
  ]);

  return [
    adminNotices,
    numberTiles(metrics),
    reviewLists(reviews, place),
    chartCards(metrics, projectId),
    !projectId && breakdownCard(metrics, place.groupId),
    ruleOutcomesCard(metrics.rules),
  ];
}

const welcome = () =>
  emptyState(
    "projects",
    "Add your first project",
    "A project is one repository. Once it is connected, ai-review reads every new pull request in it.",
    isAdmin() && button("Add project", { icon: "plus", kind: "main", href: "#/projects/new" }),
  );

/** What is left to set up or to decide in this project. */
async function noticesForAdmin(projectId) {
  const wasReviewed = projectById(projectId).last;
  const [project, noise, setup] = await Promise.all([
    api.get(`/projects/${projectId}`),
    api.get(`/projects/${projectId}/noise`),
    !wasReviewed && setupCard(projectId),
  ]);
  return [
    setup,
    project.settings.features.silent &&
      notice(
        "",
        "Silent mode is on. Reviews show only here and nothing is posted to pull requests. ",
        link(
          projectAddress(projectId, "settings/features"),
          "Turn it off when you trust the results",
        ),
      ),
    noise.rules.length > 0 &&
      notice(
        "",
        `The team mostly dismisses ${plural(noise.rules.length, "rule")}. `,
        link(projectAddress(projectId, "preferences"), "Decide whether to silence"),
      ),
  ];
}

// ---- the two lists of reviews ------------------------------------------------------------------

function reviewLists(reviews, place) {
  const newest = newestOfEachPullRequest(reviews);
  const waiting = newest.filter(needsAttention).sort((a, b) => weight(b) - weight(a));
  const allReviews = () => link(addressIn(place, "runs"), "All reviews");
  const rows = (list) => html`
    <div class="items">
      ${list
        .slice(0, MOST_ROWS)
        .map((review) => reviewRow(review, { showProject: !place.projectId, isShort: true }))}
    </div>
  `;

  return html`
    <div class="grid">
      ${card(
        {
          title: "Needs attention",
          note: "Open pull requests with findings that block them",
          end: allReviews(),
          isFlush: true,
        },
        waiting.length ? rows(waiting) : calmLine(icon("check"), "Nothing is waiting for changes."),
      )}
      ${card(
        { title: "Latest reviews", end: allReviews(), isFlush: true },
        newest.length ? rows(newest) : calmLine("They start when a pull request is opened."),
      )}
    </div>
  `;
}

/** The server sends the newest reviews first. */
function newestOfEachPullRequest(reviews) {
  const newest = new Map();
  for (const review of reviews) {
    const pullRequest = `${review.project_id}:${review.number}`;
    if (review.status !== "trial" && !newest.has(pullRequest)) newest.set(pullRequest, review);
  }
  return [...newest.values()];
}

const needsAttention = (review) =>
  review.pr_state === "open" && ["fail", "failed"].includes(reviewResult(review));

/** One critical finding weighs more than any usual number of lesser ones. */
const weight = ({ open }) =>
  SEVERITIES.reduce((sum, severity) => sum * 100 + (open?.[severity] || 0), 0);
