// A job of the server, such as a wiki build: how far it is, its log, and the buttons to steer it.
import { api } from "../app/api.js";
import { refresh, refreshUnlessEditing } from "../app/router.js";
import { isAdmin } from "../app/state.js";
import { action, confirm } from "../lib/dialogs.js";
import { fill, html } from "../lib/dom.js";
import { capitalize, clockTime, dateAndTime, duration, parseTime, percent } from "../lib/format.js";
import { icon } from "../lib/icons.js";
import { status, statusIcon } from "./status.js";

const LOOK_AGAIN_AFTER = 2000; // milliseconds
const LOOK_AGAIN_AFTER_ERROR = 10_000;

const STATES = {
  queued: ["", "Waiting"],
  running: ["running", "Running"],
  pausing: ["running", "Pausing after this step"],
  paused: ["warn", "Paused"],
  cancelling: ["running", "Cancelling after this step"],
  retrying: ["warn", "Failed, will try again"],
  done: ["pass", "Done"],
  failed: ["fail", "Failed"],
  cancelled: ["", "Cancelled"],
};

const UNFINISHED = ["queued", "running", "pausing", "cancelling", "retrying", "paused"];

export const isUnfinished = (job) => UNFINISHED.includes(job.state);
export const jobStatus = (job) => status(...STATES[job.state]);
export const jobStatusIcon = (job) => statusIcon(...STATES[job.state]);
export const jobStateText = (job) => STATES[job.state][1];

/** How long the job took, or has run so far. */
export function jobDuration(job) {
  if (!job.started) return "";
  const end = job.finished ? parseTime(job.finished) : new Date();
  return duration((end - parseTime(job.started)) / 1000);
}

/**
 * A card that keeps itself up to date while the job is at work, and reads the page again once the
 * job ends or pauses.
 */
export function jobCard(job, { isLogOpen = false } = {}) {
  let current = job;
  let lastLine = 0;
  let timer;

  const head = html`<div class="head"></div>`;
  const progress = progressBar(job.title);
  const facts = html`<p class="small" role="status"></p>`;
  const problem = html`<div class="notice bad" hidden></div>`;
  const log = logLines();
  const card = html`
    <section class="card job">
      ${head}
      ${progress.node}
      ${facts}
      ${problem}
      <details open=${isLogOpen || job.active || job.state === "failed"}>
        <summary>Log</summary>
        ${log.node}
      </details>
    </section>
  `;

  const draw = () => {
    fill(
      head,
      html`<h2>${current.title}</h2>`,
      jobStatus(current),
      html`<span class="buttons">${isAdmin() && steerButtons(current, update)}</span>`,
    );
    progress.show(current);
    facts.textContent = describe(current);
    problem.hidden = !current.error;
    fill(problem, icon("warn"), html`<div>${current.error}</div>`);
  };

  async function update() {
    clearTimeout(timer);
    const wasActive = current.active;
    current = await api.get(`/jobs/${job.id}?after=${lastLine}`);
    lastLine = current.log.at(-1)?.id ?? lastLine;
    log.add(current.log);
    draw();
    if (current.active) updateLater(LOOK_AGAIN_AFTER);
    else if (wasActive) refreshUnlessEditing();
  }

  function updateLater(delay) {
    timer = setTimeout(() => {
      if (!card.isConnected) return; // the person went to another page
      update().catch(() => updateLater(LOOK_AGAIN_AFTER_ERROR));
    }, delay);
  }

  draw();
  setTimeout(() => update().catch((error) => (facts.textContent = error.message)));
  return card;
}

const percentDone = (job) => {
  if (job.state === "done") return 100;
  return job.total > 0 ? Math.min(100, percent(job.done, job.total)) : null;
};

function progressBar(title) {
  const bar = html`<i></i>`;
  const node = html`<div class="meter big" role="progressbar" aria-label=${title}>${bar}</div>`;

  const show = (job) => {
    const done = percentDone(job); // null if nobody knows how much there is
    const saysNothing = !(job.total > 0) && !job.active;
    node.hidden = ["queued", "retrying"].includes(job.state) || saysNothing;
    node.classList.toggle("busy", job.active && done === null);
    node.classList.toggle("bad", job.state === "failed");
    bar.style.width = done === null ? "" : `${done}%`;
    if (done === null) node.removeAttribute("aria-valuenow");
    else node.setAttribute("aria-valuenow", done);
  };
  return { node, show };
}

/** Everything else in one line, such as "40%, 2 of 5. Reading pages. Running for 12 s. Started …". */
function describe(job) {
  const isCounted = job.total > 0;
  const time = jobDuration(job);
  const showTime = time && (job.finished || job.active) && job.state !== "retrying";
  const facts = [
    isCounted && `${percentDone(job)}%, ${job.done} of ${job.total}`,
    !isCounted && job.done > 0 && `${job.done} so far`,
    job.active && job.step,
    job.state === "queued" && "Waiting for a free worker",
    job.next_try && `Next try ${dateAndTime(job.next_try)}`,
    showTime && `${job.finished ? "Took" : "Running for"} ${time}`,
    `Started ${dateAndTime(job.started || job.at)}`,
  ];
  return facts.filter(Boolean).join(". ") + ".";
}

function logLines() {
  const node = html`<ol class="log"></ol>`;
  const isAtEnd = () => node.scrollHeight - node.scrollTop - node.clientHeight < 40;

  const add = (entries) => {
    if (!entries.length) {
      if (!node.children.length) node.append(html`<li class="none">Nothing yet.</li>`);
      return;
    }
    const follow = isAtEnd(); // a person who scrolled up is reading, so stay there
    node.querySelector(".none")?.remove();
    node.append(...entries.map(logLine));
    if (follow) node.scrollTop = node.scrollHeight;
  };
  return { node, add };
}

const logLine = ({ level, at, text }) => html`
  <li class=${level}>
    <time>${clockTime(at)}</time>
    <span>${level !== "info" && `${capitalize(level)}: `}${text}</span>
  </li>
`;

// ---- pause, resume, cancel, run again ------------------------------------------------------------

function steerButtons(job, update) {
  const texts = {
    pause: "Pause",
    resume: "Resume",
    cancel: "Cancel",
    retry: job.state === "retrying" ? "Try now" : "Run again",
  };
  return Object.entries(texts)
    .filter(([command]) => job.can.includes(command))
    .map(([command, text]) => {
      const run = action(() => steer(job, command, update));
      return html`<button onclick=${run}>${text}</button>`;
    });
}

async function steer(job, command, update) {
  if (command === "cancel" && !(await confirmCancel(job))) return;
  const answer = await api.post(`/jobs/${job.id}/${command}`);
  const isAnotherJob = answer.id !== job.id; // running it again makes a new one
  if (isAnotherJob || command === "resume") await refresh();
  else await update();
}

const confirmCancel = (job) =>
  confirm({
    question: `Cancel "${job.title}"?`,
    details:
      job.kind === "wiki" && "Pages written so far stay, and the other documents keep waiting.",
    button: "Yes, cancel it",
    isDanger: true,
  });
