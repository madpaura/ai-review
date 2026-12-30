// Everything the server does in the background, and the log of each job.
import { api } from "../../app/api.js";
import { addressIn, scopeQuery } from "../../app/places.js";
import { meter, segments, small, timeAgo } from "../../components/basics.js";
import {
  isUnfinished,
  jobCard,
  jobDuration,
  jobStateText,
  jobStatusIcon,
} from "../../components/job-card.js";
import { calmLine, emptyState, rowGroup } from "../../components/layout.js";
import { projectTag } from "../../components/names.js";
import { classNames, fill, html } from "../../lib/dom.js";
import { icon } from "../../lib/icons.js";

const LOOK_AGAIN_AFTER = 4000; // milliseconds

const KIND_ICONS = {
  review: "reviews",
  index: "graph",
  style: "file",
  sync: "retry",
  wiki: "wiki",
  chat: "chat",
  likes: "preferences",
};

const hasFailed = (job) => ["failed", "retrying"].includes(job.state);
const isKind =
  (...kinds) =>
  (job) =>
    kinds.includes(job.kind);

const FILTERS = [
  { value: "", text: "Everything", includes: () => true },
  { value: "now", text: "Active", includes: isUnfinished },
  { value: "failed", text: "Failed", includes: hasFailed },
  { value: "wiki", text: "Wiki", includes: isKind("wiki") },
  { value: "sync", text: "Confluence and Jira", includes: isKind("sync") },
  { value: "index", text: "Code graph", includes: isKind("index") },
  { value: "style", text: "Code style", includes: isKind("style") },
  { value: "review", text: "Reviews", includes: isKind("review") },
  { value: "chat", text: "Comments", includes: isKind("chat", "likes") },
];
const ALWAYS_SHOWN = ["", "now"];

export async function activityPage(place) {
  const readJobs = () => api.get(`/jobs?${scopeQuery(place)}`);
  let jobs = await readJobs();
  let filter = FILTERS[0];

  const tools = html`<div class="tools"></div>`;
  const list = html`<div class="items"></div>`;

  const drawFilters = () => {
    const choices = FILTERS.map((one) => ({ ...one, count: jobs.filter(one.includes).length }));
    const useful = choices.filter(
      ({ value, count }) => ALWAYS_SHOWN.includes(value) || value === filter.value || count,
    );
    const choose = (value) => {
      filter = FILTERS.find((one) => one.value === value);
      drawList();
    };
    fill(tools, segments("Show", useful, filter.value, choose));
  };

  const drawList = () => {
    const focusedAddress = document.activeElement?.getAttribute("href");
    fill(list, jobGroups(jobs.filter(filter.includes), { place, hasAny: jobs.length > 0 }));
    // The rows are new nodes, so a focused row gets the focus back.
    const lostFocus = focusedAddress && document.activeElement === document.body;
    if (lostFocus)
      list.querySelector(`a[href="${focusedAddress}"]`)?.focus({ preventScroll: true });
  };

  const updateLater = () =>
    setTimeout(async () => {
      if (!list.isConnected) return; // the person went to another page
      try {
        jobs = await readJobs();
        drawList();
        if (!tools.contains(document.activeElement)) drawFilters();
      } catch {
        // The next try may work.
      }
      updateLater();
    }, LOOK_AGAIN_AFTER);

  drawFilters();
  drawList();
  updateLater();
  return [tools, list, html`<p class="small">Logs are kept for 30 days.</p>`];
}

function jobGroups(jobs, { place, hasAny }) {
  if (!jobs.length) {
    return hasAny
      ? calmLine("Nothing here.")
      : emptyState(
          "activity",
          "Nothing has run yet",
          "Reviews, wiki builds and code graph builds show here with their logs.",
        );
  }
  const groupOf = (title, members) =>
    members.length > 0 &&
    rowGroup(
      { title, count: members.length },
      members.map((job) => jobRow(job, { showProject: !place.projectId })),
    );
  return [
    groupOf("Active", jobs.filter(isUnfinished)),
    groupOf(
      "Finished",
      jobs.filter((job) => !isUnfinished(job)),
    ),
  ];
}

function jobRow(job, { showProject }) {
  const isObvious = ["done", "running"].includes(job.state); // the drawing says it already
  return html`
    <a class="item job-row" href="#/jobs/${job.id}" data-nav>
      ${jobStatusIcon(job)}
      ${icon(KIND_ICONS[job.kind] || "activity")}
      <span class="name">
        ${job.title}
        <span class=${classNames("small", job.error && "hot")}>${job.error || (job.active && job.step)}</span>
      </span>
      <span class="end">
        ${
          job.active &&
          job.total > 0 && [
            meter((100 * job.done) / job.total, { isPlain: true }),
            small(`${job.done} of ${job.total}`),
          ]
        }
        ${!isObvious && small(jobStateText(job))}
        ${showProject && projectTag(job.project)}
        <span class="duration">${jobDuration(job)}</span>
        ${timeAgo(job.at)}
      </span>
    </a>
  `;
}

/** One job with its whole log. */
export async function jobPage(place) {
  const job = await api.get(`/jobs/${place.params.jobId}`);
  place.projectId = job.project_id;
  place.trail = [
    { title: "Activity", address: addressIn(place, "activity") },
    { title: job.title },
  ];
  return jobCard(job, { isLogOpen: true });
}
