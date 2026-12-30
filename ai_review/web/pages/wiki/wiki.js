// The wiki of a project: its state, and one page with the list of the others.
import { api } from "../../app/api.js";
import { projectAddress } from "../../app/places.js";
import { goTo, refresh } from "../../app/router.js";
import { isAdmin } from "../../app/state.js";
import { button, link, searchBox, textButton } from "../../components/basics.js";
import { jobCard } from "../../components/job-card.js";
import { emptyState, notice, pageTitle, property } from "../../components/layout.js";
import { action, confirm, toast } from "../../lib/dialogs.js";
import { fill, html } from "../../lib/dom.js";
import { dateAndTime, dollars, plural } from "../../lib/format.js";
import { icon } from "../../lib/icons.js";
import { inlineMarkdown, markdown } from "../../lib/markdown.js";
import { matches } from "../../lib/text.js";
import { editForm } from "./edit-form.js";
import { wikiTabs } from "./shared.js";

const SEARCH_FROM = 7; // pages, below that a search box is in the way

/** The address of one page, or of the form to change it. An empty slug is a new page. */
const pageAddress = (projectId, slug, { edit = false } = {}) =>
  `${projectAddress(projectId, "wiki")}?page=${encodeURIComponent(slug)}${edit ? "&edit=1" : ""}`;

export async function wikiPage(place) {
  const { projectId, query } = place;
  const wiki = await api.get(`/projects/${projectId}/wiki`);
  const { pages, build } = wiki;
  const { job } = build;
  const isEditing = Boolean(query.get("edit"));
  const wanted = pages.find((page) => page.slug === query.get("page"));
  const current = wanted || pages[0];

  if (isAdmin() && !isEditing) place.actions = pageActions(projectId, wiki);

  const showJob = job && (isHeld(job) || job.error || job.state === "cancelled");
  return [
    html`
      <div class="tools">
        ${wikiTabs(projectId, "wiki")}
        <span class="grow"></span>
        <p class="small">${wikiState(wiki)}</p>
      </div>
    `,
    build.unread > 0 && unreadPictures(projectId, build.unread),
    showJob && jobCard(job),
    isEditing && editForm(projectId, wanted, (slug) => goTo(pageAddress(projectId, slug))),
    !isEditing && !current && noPages(projectId),
    !isEditing && current && reader(projectId, wiki, current),
  ];
}

const isHeld = (job) => Boolean(job && (job.active || job.state === "paused"));

/** The model's work in dollars, or in tokens if the price is not known. */
const costText = ({ cost, tokens }) =>
  cost === null
    ? `about ${Math.round(tokens / 1000).toLocaleString()}K tokens`
    : `about ${dollars(Math.max(cost, 0.01))}`;

// ---- the state of the wiki, and what can be done -----------------------------------------------

function wikiState({ pages, build }) {
  const { job, built_at: builtAt, waiting, pictures } = build;
  const isBuilding = job?.active;

  const headline = () => {
    if (isBuilding) return "The model is writing the wiki.";
    if (builtAt) return `Last updated ${dateAndTime(builtAt)}.`;
    return pages.length ? "The wiki is only partly built." : "The wiki is not built yet.";
  };
  const whatIsLeft = () => {
    if (isBuilding) return " Pages appear here when it is done.";
    if (waiting) {
      const withPictures = pictures ? ` with ${plural(pictures, "unread picture")}` : "";
      return ` ${plural(waiting, "document")}${withPictures} waiting, ${costText(build)} to take in.`;
    }
    if (builtAt) return " Everything is in.";
    return " Add files or pick pages from Confluence or Jira, then build it.";
  };
  const nextUpdate = () => {
    if (!builtAt || isHeld(job)) return null;
    if (build.next) return ` Next automatic update: ${dateAndTime(build.next)}.`;
    return build.every === "off" && " Automatic updates are off.";
  };
  const isLogUseful = job && !isHeld(job) && !job.error && job.state !== "cancelled";

  return [
    html`<strong>${headline()}</strong>`,
    whatIsLeft(),
    nextUpdate(),
    isLogUseful && [" ", link(`#/jobs/${job.id}`, "Log")],
  ];
}

function pageActions(projectId, wiki) {
  const { pages, sources, build } = wiki;
  const { waiting, built_at: builtAt } = build;
  return [
    (pages.length > 0 || sources.length > 0) &&
      button("", {
        icon: "trash",
        kind: "ghost",
        label: "Clear wiki",
        onclick: action(() => clearWiki(projectId, wiki)),
      }),
    button("Write a page", {
      icon: "edit",
      onclick: () => goTo(pageAddress(projectId, "", { edit: true })),
    }),
    (waiting > 0 || !builtAt) &&
      !isHeld(build.job) &&
      button(builtAt ? "Update wiki" : "Build wiki", {
        icon: "spark",
        kind: "main",
        disabled: !waiting,
        onclick: action(() => buildWiki(projectId, build)),
      }),
  ];
}

async function clearWiki(projectId, { pages, sources }) {
  const agreed = await confirm({
    question: "Clear the whole wiki?",
    details: `All ${plural(pages.length, "page")}, also those you wrote or edited, ${plural(sources.length, "document")} and everything you picked are removed here. Confluence and Jira are not touched.`,
    button: "Clear",
    isDanger: true,
  });
  if (!agreed) return;
  await api.post(`/projects/${projectId}/clear-wiki`);
  goTo(pageAddress(projectId, ""));
  await refresh();
  toast("The wiki is empty.");
}

async function buildWiki(projectId, build) {
  const verb = build.built_at ? "Update" : "Build";
  const pictures = build.pictures ? ` and ${plural(build.pictures, "picture")}` : "";
  const agreed = await confirm({
    question: `${verb} the wiki from ${plural(build.waiting, "document")}${pictures}?`,
    details: `The model use is ${costText(build)}. This is an estimate.`,
    button: verb,
  });
  if (!agreed) return;
  await api.post(`/projects/${projectId}/build-wiki`);
  await refresh();
}

function unreadPictures(projectId, count) {
  const tryAgain = action(async () => {
    const { documents } = await api.post(`/projects/${projectId}/read-pictures`);
    await refresh();
    toast(
      documents
        ? `${plural(documents, "document")} will be read again at the next update.`
        : "Read Confluence or Jira again to retry these.",
    );
  });
  return notice(
    "care",
    `${plural(count, "document")} ${count === 1 ? "has" : "have"} pictures or diagrams that could not be read. The reason is next to each document. `,
    isAdmin() && textButton("Try them again", tryAgain),
  );
}

const noPages = (projectId) =>
  emptyState(
    "wiki",
    "No pages yet",
    "The model writes the wiki from your files and what you pick in Confluence and Jira, once per project and then only for what changed. Reviews read it and never change it.",
    isAdmin() && [
      button("Pick from Confluence", { href: projectAddress(projectId, "wiki/confluence") }),
      button("Pick from Jira", { href: projectAddress(projectId, "wiki/jira") }),
      button("Add files", { href: projectAddress(projectId, "wiki/files") }),
    ],
  );

// ---- reading a page ----------------------------------------------------------------------------

const reader = (projectId, { pages, sources }, page) => html`
  <div class="split reader">
    ${pageList(projectId, pages, page)}
    <article class="article">
      <div class="cardhead">
        ${pageTitle(page.title)}
        ${isAdmin() && html`<div class="end">${editAndDelete(projectId, page)}</div>`}
      </div>
      ${markdown(page.body)}
    </article>
    ${pageFacts(projectId, page, sources)}
  </div>
`;

function pageList(projectId, pages, current) {
  const list = html`<ul class="list"></ul>`;
  const show = (search) =>
    fill(
      list,
      pages
        .filter(({ title, body, rules }) => matches(search, `${title} ${body} ${rules.join(" ")}`))
        .map((page) => pageLink(projectId, page, page === current)),
    );
  show("");
  return html`
    <nav class="sub-nav" aria-label="Wiki pages">
      ${pages.length >= SEARCH_FROM && searchBox("Find in the wiki", show)}
      ${list}
    </nav>
  `;
}

const pageLink = (projectId, { slug, title, rules }, isCurrent) => html`
  <li>
    <a
      href=${pageAddress(projectId, slug)}
      aria-current=${isCurrent ? "page" : null}
      data-nav
    >
      ${icon("file")}
      <span>${title}</span>
      ${
        rules.length > 0 &&
        html`<span class="count" title=${plural(rules.length, "rule")}>${rules.length}</span>`
      }
    </a>
  </li>
`;

function editAndDelete(projectId, { slug, title }) {
  const remove = action(async () => {
    const agreed = await confirm({
      question: `Delete the page ${title}?`,
      button: "Delete",
      isDanger: true,
    });
    if (!agreed) return;
    await api.delete(`/projects/${projectId}/wiki/${slug}`);
    goTo(pageAddress(projectId, ""));
    await refresh();
  });
  return [
    button("Edit", {
      icon: "edit",
      kind: "ghost",
      onclick: () => goTo(pageAddress(projectId, slug, { edit: true })),
    }),
    button("", { icon: "trash", kind: "ghost", label: `Delete ${title}`, onclick: remove }),
  ];
}

function pageFacts(projectId, page, sources) {
  const sourceLink = (id) => {
    const source = sources.find((one) => one.id === id);
    if (!source) return html`<span>Removed document</span>`;
    return link(projectAddress(projectId, `wiki/doc/${id}`), source.title);
  };
  const listOf = (iconName, items) => html`
    <ul class="list rules">${items.map((item) => html`<li>${icon(iconName)}${item}</li>`)}</ul>
  `;
  const rules = page.rules.map((rule) => html`<span>${inlineMarkdown(rule)}</span>`);
  return html`
    <aside class="rail" aria-label="About this page">
      <dl>
        ${property("Updated", dateAndTime(page.at))}
        ${property("Kept by", page.locked ? "A person. The model leaves it alone." : "The model")}
      </dl>
      <h3>Rules that reviews enforce</h3>
      ${rules.length ? listOf("shield", rules) : html`<p class="small">None on this page.</p>`}
      ${
        page.sources.length > 0 && [
          html`<h3>Sources</h3>`,
          listOf("file", page.sources.map(sourceLink)),
        ]
      }
    </aside>
  `;
}
