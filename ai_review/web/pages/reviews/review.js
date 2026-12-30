// One review: its summary, its findings, and the facts about it at the side.
import { api } from "../../app/api.js";
import { projectAddress } from "../../app/places.js";
import { goTo } from "../../app/router.js";
import { isAdmin } from "../../app/state.js";
import { button } from "../../components/basics.js";
import { jobCard } from "../../components/job-card.js";
import { card, foldedCard, notice } from "../../components/layout.js";
import { avatar } from "../../components/names.js";
import { reviewStatus, severityCounts, status } from "../../components/status.js";
import { table } from "../../components/table.js";
import { action, toast } from "../../lib/dialogs.js";
import { html } from "../../lib/dom.js";
import { capitalize, dateAndTime } from "../../lib/format.js";
import { icon } from "../../lib/icons.js";
import { inlineMarkdown, markdown } from "../../lib/markdown.js";
import { countOpen, findingsList } from "./findings.js";
import { memoryCard } from "./memory-card.js";
import { reviewFacts } from "./review-facts.js";
import { wikiRulesCard } from "./wiki-rules-card.js";

export async function reviewPage(place) {
  const review = await api.get(`/runs/${place.params.reviewId}`);
  const { memory, context, ai } = review.metrics;
  const openCounts = countOpen(review.findings);

  place.projectId = review.project_id;
  place.trail = [
    { title: "Reviews", address: projectAddress(review.project_id, "runs") },
    { title: `#${review.number}` },
  ];
  place.actions = pageActions(review);

  return html`
    <div class="issue">
      ${reviewHeading(review, openCounts)}
      <div>
        ${reviewNotices(review)}
        ${review.summary.summary && html`<div class="lead">${markdown(review.summary.summary)}</div>`}
        ${findingsList(review.findings)}
        ${requirementsCard(review.summary.requirements)}
        ${context && ai && wikiRulesCard(review)}
        ${memory && memoryCard(memory)}
        ${toolOutput(review.tools)}
      </div>
      ${reviewFacts(review, openCounts)}
    </div>
  `;
}

function pageActions(review) {
  const reviewAgain = action(async () => {
    await api.post(`/projects/${review.project_id}/review`, { number: review.number });
    goTo(projectAddress(review.project_id, "runs"));
    toast("The review is queued.");
  });
  return [
    review.job &&
      button("Log", { icon: "activity", kind: "ghost", href: `#/jobs/${review.job.id}` }),
    isAdmin() &&
      !review.job?.active &&
      button("Review again", { icon: "retry", kind: "ghost", onclick: reviewAgain }),
    review.url &&
      html`
        <a class="btn main" href=${review.url} rel="noreferrer" target="_blank">
          ${icon("out")}Open pull request
        </a>
      `,
  ];
}

const reviewHeading = (review, openCounts) => html`
  <div>
    <h2 class="page">${review.title}<span class="number">${` #${review.number}`}</span></h2>
    <div class="byline">
      <span class="short">${reviewStatus(review)}${severityCounts(openCounts)}</span>
      ${avatar(review.author)}
      <strong>${review.author}</strong>
      <span>Reviewed ${dateAndTime(review.at)} at commit</span>
      <code>${review.sha.slice(0, 10)}</code>
    </div>
  </div>
`;

/** What a person should know before reading on. */
const reviewNotices = (review) => [
  review.trial &&
    notice(
      "",
      "This was a trial of prompts. Nothing was posted to the pull request, and it does not count in the metrics.",
    ),
  review.summary.silent &&
    notice("", "Silent mode was on, so nothing was posted to the pull request."),
  review.error && notice("bad", review.error),
  review.job?.active && review.status === "running" && jobCard(review.job),
  review.summary.notes?.map((note) => notice("care", note)),
];

const REQUIREMENT_LEVELS = { met: "pass", missing: "fail", partial: "warn" };

/** What the ticket asks for, and if the change does it. */
function requirementsCard(requirements) {
  if (!requirements?.length) return null;
  const rows = requirements.map(
    ({ item, status: result, note }) => html`
      <tr>
        <td>${item}</td>
        <td class="nowrap">${status(REQUIREMENT_LEVELS[result] ?? "", capitalize(result))}</td>
        <td>${inlineMarkdown(note)}</td>
      </tr>
    `,
  );
  return card(
    { title: "Requirements", isFlush: true },
    table(["Requirement", "Status", "Note"], rows),
  );
}

function toolOutput(tools) {
  const withOutput = tools.filter((tool) => tool.detail);
  if (!withOutput.length) return null;
  const isLong = (text) => text.length > 120 || text.includes("\n");
  return foldedCard(
    "Output of the tools",
    html`
      <div class="pad">
        ${withOutput.map(({ name, detail }) => [
          html`<h3>${name}</h3>`,
          isLong(detail) ? html`<pre>${detail}</pre>` : html`<p class="small wrap">${detail}</p>`,
        ])}
      </div>
    `,
  );
}
