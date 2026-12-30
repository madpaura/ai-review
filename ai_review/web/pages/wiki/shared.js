// What the pages of the wiki have in common.
import { api } from "../../app/api.js";
import { projectAddress } from "../../app/places.js";
import { refresh } from "../../app/router.js";
import { isAdmin } from "../../app/state.js";
import { link, textButton } from "../../components/basics.js";
import { notice } from "../../components/layout.js";
import { status } from "../../components/status.js";
import { numberCell, numeric, table } from "../../components/table.js";
import { action, confirm, toast } from "../../lib/dialogs.js";
import { html } from "../../lib/dom.js";
import { plural } from "../../lib/format.js";
import { icon } from "../../lib/icons.js";

export const SITE_NAMES = { confluence: "Confluence", jira: "Jira" };

/** Where a document comes from: a site, or a file that was added here. */
export const originName = (kind) => SITE_NAMES[kind] || "Files";

const TABS = [
  { path: "wiki", title: "Pages", icon: "wiki" },
  { path: "wiki/confluence", title: "Confluence", icon: "folder" },
  { path: "wiki/jira", title: "Jira", icon: "check" },
  { path: "wiki/files", title: "Files", icon: "file" },
];

export const wikiTabs = (projectId, currentPath) => html`
  <nav class="segments" aria-label="Wiki">
    ${TABS.map(
      ({ path, title, icon: iconName }) => html`
        <a
          href=${projectAddress(projectId, path)}
          aria-current=${path === currentPath ? "page" : null}
        >${icon(iconName)}${title}</a>
      `,
    )}
  </nav>
`;

/** The first step of the way back, for the pages below the wiki. */
export const wikiStep = (projectId) => ({
  title: "Wiki",
  address: projectAddress(projectId, "wiki"),
});

/** Says that documents were read but are not in the wiki yet. */
export function waitingNotice(projectId, { waiting, job, built_at: builtAt }) {
  const isBuilding = ["queued", "running"].includes(job?.state);
  if (!waiting || isBuilding) return null;
  return notice(
    "",
    `${plural(waiting, "document")} ${waiting === 1 ? "waits" : "wait"} for the next wiki update. `,
    link(projectAddress(projectId, "wiki"), builtAt ? "Update the wiki" : "Build the wiki"),
  );
}

/** What leaves the wiki with some documents, as paragraphs for a question. */
export function describeLoss({ documents, deleted, rewritten, kept }) {
  const isOne = rewritten === 1;
  return [
    `${plural(documents, "document")} will leave the wiki.`,
    deleted && `${plural(deleted, "wiki page")} written only from there will be deleted.`,
    rewritten &&
      `${plural(rewritten, "wiki page")} that also ${isOne ? "rests" : "rest"} on other documents will be deleted too, and written again from those at the next wiki update.`,
    kept &&
      `${plural(kept, "page")} edited by a person will stay, so check ${kept === 1 ? "it" : "them"} yourself.`,
  ].filter(Boolean);
}

// ---- the table of documents --------------------------------------------------------------------

const DOCUMENT_STATUSES = {
  new: ["warn", "Waiting"],
  compiled: ["pass", "In the wiki"],
  failed: ["fail", "Failed"],
};

export const documentStatus = (name) => status(...DOCUMENT_STATUSES[name]);

export const documentTable = (projectId, documents) =>
  table(
    ["Document", "Status", numeric("Length"), ""],
    documents.map(
      (one) => html`
        <tr>
          <td class="wrap">
            ${link(projectAddress(projectId, `wiki/doc/${one.id}`), one.title)}
            ${one.note && html`<div class="small">${one.note}</div>`}
          </td>
          <td>${documentStatus(one.status)}</td>
          ${numberCell(one.size.toLocaleString())}
          <td>${isAdmin() && removeButton(one)}</td>
        </tr>
      `,
    ),
  );

function removeButton({ id, title }) {
  const remove = action(async () => {
    const loss = await api.delete(`/sources/${id}?dry=true`); // only counts, deletes nothing
    const agreed = await confirm({
      question: `Remove ${title}?`,
      details: describeLoss(loss),
      button: "Remove",
      isDanger: true,
    });
    if (!agreed) return;
    await api.delete(`/sources/${id}`);
    await refresh();
    toast("Removed.");
  });
  return textButton("Remove", remove, { label: `Remove ${title}` });
}
