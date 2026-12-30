// Adding places of Confluence or Jira to the wiki, and removing them.
// A site is `{ projectId, kind, name }`, and an item is `{ node, title, trail }`.
// `onDone` runs once the server has done it, and before the page is drawn again.
import { api } from "../../app/api.js";
import { refresh } from "../../app/router.js";
import { confirm, toast } from "../../lib/dialogs.js";
import { describeLoss } from "./shared.js";

const nothing = () => {};

/** `mode` is "tree", which takes everything below too, or "one". */
export async function addPicks(
  { projectId, kind },
  items,
  mode = "tree",
  { onDone = nothing } = {},
) {
  await api.post(`/projects/${projectId}/picks/${kind}`, { items, mode });
  onDone();
  await refresh();
}

export const removePicks = (site, items, question, { onDone = nothing } = {}) =>
  clear(site, { items }, { question, lastDetail: `Nothing changes in ${site.name}.`, onDone });

export const removeEverything = (site) =>
  clear(
    site,
    {},
    {
      question: `Remove everything from ${site.name}?`,
      lastDetail: `What you picked is forgotten. Nothing changes in ${site.name}.`,
      onDone: nothing,
    },
  );

async function clear({ projectId, kind }, what, { question, lastDetail, onDone }) {
  const address = `/projects/${projectId}/clear/${kind}`;
  const loss = await api.post(address, { ...what, dry: true }); // only counts, removes nothing
  const agreed = await confirm({
    question,
    details: [...describeLoss(loss), lastDetail],
    button: "Remove",
    isDanger: true,
  });
  if (!agreed) return;
  await api.post(address, what);
  onDone();
  await refresh();
  toast("Removed from the wiki.");
}
