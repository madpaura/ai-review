// What the wiki takes from Confluence or Jira. Both pages work the same way.
import { api } from "../../app/api.js";
import { projectAddress } from "../../app/places.js";
import { refresh } from "../../app/router.js";
import { isAdmin } from "../../app/state.js";
import { button, labelled, link, textButton } from "../../components/basics.js";
import { jobCard } from "../../components/job-card.js";
import { calmLine, card, emptyState, foldedCard } from "../../components/layout.js";
import { status } from "../../components/status.js";
import { numberCell, numeric, table } from "../../components/table.js";
import { action, toast } from "../../lib/dialogs.js";
import { html } from "../../lib/dom.js";
import { dateAndTime, plural } from "../../lib/format.js";
import { addPicks, removeEverything, removePicks } from "./picks.js";
import { documentTable, SITE_NAMES, waitingNotice, wikiStep, wikiTabs } from "./shared.js";
import { siteTree } from "./site-tree.js";

export const confluencePage = (place) => sitePage(place, "confluence");
export const jiraPage = (place) => sitePage(place, "jira");

async function sitePage(place, kind) {
  const { projectId } = place;
  const site = { projectId, kind, name: SITE_NAMES[kind] };
  const [{ set_up: isSetUp, picks, job, rate }, { sources, build }] = await Promise.all([
    api.get(`/projects/${projectId}/picks/${kind}`),
    api.get(`/projects/${projectId}/wiki`),
  ]);
  const documents = sources.filter((source) => source.kind === kind);
  const needsAttention =
    job && (job.active || job.error || ["paused", "cancelled"].includes(job.state));

  place.trail = [wikiStep(projectId), { title: site.name }];
  return [
    html`
      <div class="tools">
        ${wikiTabs(projectId, `wiki/${kind}`)}
        <span class="grow"></span>
        ${job && !needsAttention && lastRead(job)}
      </div>
    `,
    waitingNotice(projectId, build),
    !isSetUp && notSetUp(site),
    needsAttention && jobCard(job),
    isSetUp && isAdmin() && [pickCard(site, rate), kind === "jira" && queryForm(site)],
    (isSetUp || picks.length > 0) && pickedCard(site, { isSetUp, picks, job, documents }),
    documents.length > 0 &&
      foldedCard(plural(documents.length, "document"), documentTable(projectId, documents)),
  ];
}

const lastRead = (job) => html`
  <p class="small">
    Last read ${dateAndTime(job.finished || job.at)}.${" "}${link(`#/jobs/${job.id}`, "Log")}
  </p>
`;

const notSetUp = ({ projectId, kind, name }) =>
  emptyState(
    "link",
    `${name} is not set up`,
    "Give ai-review its address and a token, then pick what goes into the wiki.",
    isAdmin() &&
      button(`Set up ${name}`, {
        kind: "main",
        href: projectAddress(projectId, `settings/${kind}`),
      }),
  );

function pickCard(site, requestsPerMinute) {
  const { projectId, kind, name } = site;
  const items = kind === "jira" ? "issues" : "pages";
  return card(
    {
      title: `Pick from ${name}`,
      note: `Tick a row and add it to the wiki. With everything below, ${items} added there later are taken in too. Reading uses no language model.`,
    },
    html`
      <p class="small">
        Asks ${name} at most ${requestsPerMinute.toLocaleString()} times a minute, and less when
        ${` ${name} says so. `}
        ${link(projectAddress(projectId, `settings/${kind}`), "Change the speed")}
      </p>
    `,
    siteTree(site),
  );
}

/** Jira can also be picked from with its own query language. */
function queryForm(site) {
  const query = html`
    <input placeholder="project = FW AND labels = design" maxlength="600" required />
  `;
  const add = action(async () => {
    const text = query.value.trim();
    await addPicks(site, [{ node: QUERY_PREFIX + text, title: text, trail: [] }]);
    toast("Picked. It is being read now.");
  });
  return html`
    <form class="card stack" onsubmit=${add}>
      <h2>Or add issues by a query</h2>
      <div class="bar last">${labelled("JQL", query, "grow")}<button>Add to wiki</button></div>
    </form>
  `;
}

// ---- what is picked already --------------------------------------------------------------------

const QUERY_PREFIX = "query:";
const LEFT_OUT = "none";
const MODES = { tree: "With everything below", one: "Alone", [LEFT_OUT]: "Left out" };

function pickedCard(site, { isSetUp, picks, job, documents }) {
  const readAgain = action(async () => {
    await api.post(`/projects/${site.projectId}/sync/${site.kind}`);
    await refresh();
  });
  const hasPicks = picks.length > 0;
  const canReadAgain = isSetUp && hasPicks && !job?.active;
  return card(
    { title: "Picked", isFlush: true },
    hasPicks
      ? table(
          ["Place", "What", numeric("Documents"), ""],
          picks.map((pick) => pickRow(site, pick)),
        )
      : calmLine("Nothing is picked yet."),
    isAdmin() &&
      (hasPicks || documents.length > 0) &&
      html`
        <div class="bar pad">
          ${canReadAgain && html`<button onclick=${readAgain}>Read ${site.name} again</button>`}
          <button class="bad" onclick=${action(() => removeEverything(site))}>
            Remove everything from ${site.name}
          </button>
        </div>
      `,
  );
}

const pickRow = (site, pick) => html`
  <tr>
    <td class="wrap">
      ${pick.title}
      ${pick.note && html`<div class="small">${status("fail", pick.note)}</div>`}
    </td>
    <td>${pick.node.startsWith(QUERY_PREFIX) ? "What the query finds" : MODES[pick.mode]}</td>
    ${numberCell(pick.mode === LEFT_OUT ? "" : pick.documents)}
    <td>${isAdmin() && pickButton(site, pick)}</td>
  </tr>
`;

function pickButton(site, { node, title, trail, mode }) {
  const item = { node, title, trail };
  if (mode === LEFT_OUT) {
    const include = action(() => addPicks(site, [item]));
    return textButton("Include again", include, { label: `Include ${title} again` });
  }
  const remove = action(() => removePicks(site, [item], `Remove ${title} from the wiki?`));
  return textButton("Remove", remove, { label: `Remove ${title}` });
}
