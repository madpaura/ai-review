// The tree of Confluence or Jira, read one level at a time.
import { api } from "../../app/api.js";
import { notice } from "../../components/layout.js";
import { status } from "../../components/status.js";
import { action, toast } from "../../lib/dialogs.js";
import { fill, html, newId } from "../../lib/dom.js";
import { plural } from "../../lib/format.js";
import { icon } from "../../lib/icons.js";
import { addPicks, removePicks } from "./picks.js";
import { documentStatus } from "./shared.js";

const TYPE_ICONS = { space: "wiki", project: "projects", page: "file" };
const PLAIN_TYPES = ["page", "space", "project", "group"]; // the icon says enough

// What is open and ticked stays while the page is drawn again.
const memories = new Map();

function memoryOf({ projectId, kind }) {
  const key = `${projectId}:${kind}`;
  if (!memories.has(key)) memories.set(key, { open: new Set(), ticked: new Map() });
  return memories.get(key);
}

export function siteTree(site) {
  const { ticked } = memoryOf(site);
  const count = html`<span class="small" role="status"></span>`;
  const showCount = () =>
    (count.textContent = ticked.size ? `${ticked.size} ticked` : "Nothing ticked");
  const withAllBelow = html`<input type="checkbox" checked />`;

  const tickedItems = () => {
    if (!ticked.size) throw new Error("Tick a row first.");
    return [...ticked.values()];
  };
  const add = action(async () => {
    await addPicks(site, tickedItems(), withAllBelow.checked ? "tree" : "one", {
      onDone: () => ticked.clear(),
    });
    toast("Picked. It is being read now.");
  });
  const remove = action(async () => {
    const items = tickedItems();
    const what = items.length === 1 ? items[0].title : plural(items.length, "ticked row");
    await removePicks(site, items, `Remove ${what}, with everything below, from the wiki?`, {
      onDone: () => ticked.clear(),
    });
  });

  const tree = html`<div class="site" role="group" aria-label="${site.name} tree"></div>`;
  loadLevel(tree, { site, onTick: showCount }, "", []);
  showCount();
  return html`
    ${tree}
    <div class="bar act">
      <button class="main" onclick=${add}>Add to wiki</button>
      <button class="bad" onclick=${remove}>Remove from wiki</button>
      <label class="inline">${withAllBelow}Add with everything below</label>
      ${count}
    </div>
  `;
}

/** Fills `box` with the rows below `node`. The top level has the node "". */
async function loadLevel(box, context, node, trail) {
  const { projectId, kind, name } = context.site;
  fill(box, html`<p class="small asking">Asking ${name}…</p>`);
  try {
    const { rows, more: hasMore } = await api.get(
      `/projects/${projectId}/browse/${kind}?node=${encodeURIComponent(node)}`,
    );
    fill(
      box,
      rows.length
        ? html`<ul>${rows.map((row) => treeRow(row, context, trail))}</ul>`
        : html`<p class="small">${nothingBelow(node, kind)}</p>`,
      hasMore && html`<p class="small">${moreThanShown(rows.length, kind)}</p>`,
    );
  } catch (error) {
    fill(box, notice("bad", error.message));
  }
}

function nothingBelow(node, kind) {
  if (node) return "Nothing below.";
  return `This login sees no ${kind === "jira" ? "projects" : "spaces"}.`;
}

function moreThanShown(shown, kind) {
  const advice =
    kind === "jira" ? "Use a query for the others." : "Pick the page above to take all of them.";
  return `Only the first ${shown} are shown. ${advice}`;
}

function treeRow(row, context, trail) {
  const { site, onTick } = context;
  const { open, ticked } = memoryOf(site);
  const below = html`<div class="below" hidden></div>`;

  const setOpen = (isOpen) => {
    below.hidden = !isOpen;
    toggle.setAttribute("aria-expanded", isOpen);
    if (isOpen) open.add(row.id);
    else open.delete(row.id);
    if (isOpen && !below.childNodes.length) loadLevel(below, context, row.id, [...trail, row.id]);
  };
  const toggle = html`
    <button
      type="button"
      class="twist"
      aria-expanded="false"
      aria-label="Show what is in ${row.title}"
      onclick=${() => setOpen(below.hidden)}
    >${icon("chevron")}</button>
  `;
  if (row.below && open.has(row.id)) setOpen(true);

  const onChange = () => {
    if (tick.checked) ticked.set(row.id, { node: row.id, title: row.title, trail });
    else ticked.delete(row.id);
    onTick();
  };
  const tick = html`
    <input type="checkbox" id=${newId()} checked=${ticked.has(row.id)} onchange=${onChange} />
  `;

  return html`
    <li>
      <div class="line">
        ${row.below ? toggle : html`<span class="gap"></span>`}
        ${tick}
        ${icon(TYPE_ICONS[row.type] || (row.below ? "folder" : "file"))}
        <label for=${tick.id}>${row.title}</label>
        ${!PLAIN_TYPES.includes(row.type) && html`<span class="small">${row.type}</span>`}
        ${rowState(row)}
        ${
          row.url &&
          html`
            <a
              class="small open"
              href=${row.url}
              rel="noreferrer"
              target="_blank"
              aria-label="Open ${row.title} in ${site.name}"
            >Open</a>
          `
        }
      </div>
      ${below}
    </li>
  `;
}

/** If the row is in the wiki, picked, or left out, and how much below it is. */
const rowState = ({ status: documentState, mode, inside }) => [
  documentState && documentStatus(documentState),
  mode === "none" && status("", "Left out"),
  !documentState && mode && mode !== "none" && status("", "Picked"),
  inside > 0 && html`<span class="small">${inside} below added</span>`,
];
