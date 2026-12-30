// One review as a row of a list.
import { duration } from "../lib/format.js";
import { html } from "../lib/dom.js";
import { pill, timeAgo } from "./basics.js";
import { avatar, projectMark, projectTag } from "./names.js";
import { describeResult, reviewResult, severityCounts, statusIcon } from "./status.js";

/** `showProject` names the project, `isShort` leaves out what does not fit into half a page. */
export const reviewRow = (review, { showProject, isShort = false }) => html`
  <a class="item run" href="#/runs/${review.id}" data-nav>
    ${statusIcon(...describeResult(reviewResult(review)))}
    <span class="number">#${review.number}</span>
    <span class="name">${review.title}</span>
    <span class="end">
      ${review.trial && pill("Trial")}
      ${showProject && (isShort ? markWithName(review.project) : projectTag(review.project))}
      ${severityCounts(review.open)}
      ${!isShort && html`<span class="duration">${tookTime(review)}</span>`}
      ${avatar(review.author)}
      ${timeAgo(review.at)}
    </span>
  </a>
`;

const markWithName = (project) => html`<span title=${project}>${projectMark(project)}</span>`;

const tookTime = ({ seconds }) => (seconds === null ? "" : duration(seconds));
