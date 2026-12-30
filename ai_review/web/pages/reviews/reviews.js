// The list of reviews.
import { api } from "../../app/api.js";
import { addressIn, scopeQuery } from "../../app/places.js";
import { clearReviews, startReview } from "../../app/project-actions.js";
import { isAdmin, projectById } from "../../app/state.js";
import { button, link, searchBox, segments, select } from "../../components/basics.js";
import { jobCard } from "../../components/job-card.js";
import { calmLine, emptyState, rowGroup } from "../../components/layout.js";
import { projectMark } from "../../components/names.js";
import { reviewRow } from "../../components/review-row.js";
import { describeResult, reviewResult, statusIcon } from "../../components/status.js";
import { action } from "../../lib/dialogs.js";
import { fill, html } from "../../lib/dom.js";
import { capitalize, dateAndTime, dayHeading, plural } from "../../lib/format.js";
import { icon } from "../../lib/icons.js";
import { recall, remember } from "../../lib/storage.js";
import { groupBy, matches } from "../../lib/text.js";

const MOST_REVIEWS = 100; // the server sends no more
const MOST_JOBS = 5;

const RESULTS = [
  { value: "", text: "All" },
  { value: "fail", text: "Needs changes" },
  { value: "pass", text: "Passed" },
  { value: "running", text: "Running" },
  { value: "failed", text: "Failed" },
  { value: "cancelled", text: "Cancelled" },
  { value: "trial", text: "Trials" },
];

export async function reviewsPage(place) {
  const scope = scopeQuery(place);
  const [{ runs: reviews, failed }, jobs] = await Promise.all([
    api.get(`/runs?${scope}`),
    api.get(`/jobs?${scope}`),
  ]);
  const running = jobs.filter(
    (job) => job.kind === "review" && (job.active || job.state === "paused"),
  );

  if (place.projectId && isAdmin()) place.actions = pageActions(place.projectId, reviews);

  return [
    running.slice(0, MOST_JOBS).map((job) => jobCard(withProjectName(job, place))),
    failed.length > 0 && failedJobs(failed, place),
    reviews.length > 0 && reviewList(reviews, place),
    !reviews.length && !running.length && noReviews(place),
  ];
}

const withProjectName = (job, { projectId }) =>
  projectId ? job : { ...job, title: `${job.title}, ${job.project}` };

const reviewButton = (projectId, props) =>
  button("Review a pull request", {
    kind: "main",
    onclick: action(() => startReview(projectId)),
    ...props,
  });

const pageActions = (projectId, reviews) => [
  reviews.length > 0 &&
    button("", {
      icon: "trash",
      kind: "ghost",
      label: "Clear reviews",
      onclick: action(() => clearReviews(projectById(projectId))),
    }),
  reviewButton(projectId, { icon: "play" }),
];

const noReviews = ({ projectId }) =>
  emptyState(
    "reviews",
    "No reviews yet",
    "They start when a pull request is opened.",
    projectId && isAdmin() && reviewButton(projectId),
  );

const failedJobs = (jobs, place) => html`
  <details class="notice bad">
    <summary>${icon("warn")}${plural(jobs.length, "job")} failed lately</summary>
    <div>
      ${jobs.map((job) => {
        const where = place.projectId ? "" : `${job.project}, `;
        return html`
          <p class="wrap">
            <strong>${capitalize(job.kind)}</strong>${` ${where}${dateAndTime(job.at)}: ${job.error}`}
          </p>
        `;
      })}
      ${link(addressIn(place, "activity"), "Open their logs")}
    </div>
  </details>
`;

// ---- the list with its filters -----------------------------------------------------------------

function reviewList(reviews, place) {
  let result = place.query.get("show") || "";
  let grouping = recall("runs-by") || "day";
  let search = "";
  const list = html`<div class="items"></div>`;

  const isShown = (review) =>
    (!result || reviewResult(review) === result) &&
    matches(search, `#${review.number} ${review.title} ${review.author} ${review.project}`);

  const draw = () => {
    const groups = reviewGroups(reviews.filter(isShown), grouping);
    const showProject = !place.projectId && grouping !== "project";
    fill(
      list,
      groups.length
        ? groups.map(({ reviews: members, ...heading }) =>
            rowGroup(
              { ...heading, count: members.length },
              members.map((review) => reviewRow(review, { showProject })),
            ),
          )
        : calmLine("No review matches."),
    );
  };
  draw();

  const filters = RESULTS.map(({ value, text }) => ({
    value,
    text,
    count: reviews.filter((review) => !value || reviewResult(review) === value).length,
  })).filter(({ value, count }) => !value || count);

  const groupings = [
    { value: "day", text: "Day" },
    { value: "result", text: "Result" },
    ...(place.projectId ? [] : [{ value: "project", text: "Project" }]),
  ];

  const onResult = (value) => {
    result = value;
    draw();
  };
  const onSearch = (text) => {
    search = text;
    draw();
  };
  const onGrouping = (event) => {
    grouping = event.target.value;
    remember("runs-by", grouping);
    draw();
  };

  return [
    html`
      <div class="tools">
        ${segments("Result", filters, result, onResult)}
        <span class="grow"></span>
        ${searchBox("Title, number or author", onSearch)}
        <label class="inline">
          Group by${select(groupings, grouping, { onchange: onGrouping })}
        </label>
      </div>
    `,
    list,
    reviews.length === MOST_REVIEWS &&
      html`<p class="small">The newest ${MOST_REVIEWS} reviews are shown.</p>`,
  ];
}

/** The reviews in groups, each with the title and the sign for its heading. */
function reviewGroups(reviews, grouping) {
  const toGroups = (keyOf, heading) =>
    [...groupBy(reviews, keyOf)].map(([key, members]) => ({
      ...heading(key),
      key,
      reviews: members,
    }));

  if (grouping === "project") {
    return toGroups(
      (review) => review.project,
      (name) => ({ title: name, sign: projectMark(name) }),
    );
  }
  if (grouping === "result") {
    const order = RESULTS.map(({ value }) => value);
    return toGroups(reviewResult, (result) => {
      const [level, title] = describeResult(result);
      return { title, sign: statusIcon(level, title) };
    }).sort((a, b) => order.indexOf(a.key) - order.indexOf(b.key));
  }
  return toGroups(
    (review) => dayHeading(review.at),
    (title) => ({ title }),
  );
}
