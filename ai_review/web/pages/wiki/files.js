// Files a person adds to the wiki.
import { api } from "../../app/api.js";
import { refresh } from "../../app/router.js";
import { isAdmin } from "../../app/state.js";
import { card, emptyState } from "../../components/layout.js";
import { action, toast } from "../../lib/dialogs.js";
import { html } from "../../lib/dom.js";
import { icon } from "../../lib/icons.js";
import { documentTable, waitingNotice, wikiStep, wikiTabs } from "./shared.js";

const FILE_TYPES =
  ".pdf,.docx,.drawio,.svg,.xml,.html,.htm,.md,.txt,.rst,.adoc,.csv,.json,.yaml,.yml";

export async function filesPage(place) {
  const { projectId } = place;
  const { sources, build } = await api.get(`/projects/${projectId}/wiki`);
  const files = sources.filter((source) => source.kind === "upload");
  place.trail = [wikiStep(projectId), { title: "Files" }];
  return [
    html`<div class="tools">${wikiTabs(projectId, "wiki/files")}</div>`,
    waitingNotice(projectId, build),
    isAdmin() && dropArea(projectId),
    files.length > 0 && card({ title: "Files", isFlush: true }, documentTable(projectId, files)),
    !files.length &&
      !isAdmin() &&
      emptyState("file", "No files yet", "An administrator can add them."),
  ];
}

/** Takes files that are dropped on it, or chosen after a click. */
function dropArea(projectId) {
  const upload = action(async () => {
    for (const file of input.files) {
      const form = new FormData();
      form.append("file", file);
      await api.post(`/projects/${projectId}/documents`, form);
    }
    await refresh();
    toast("Added. The documents wait for the next wiki update.");
  });
  const input = html`<input type="file" multiple accept=${FILE_TYPES} onchange=${upload} />`;

  const highlight = (isOver) => area.classList.toggle("over", isOver);
  const onDragOver = (event) => {
    event.preventDefault(); // says that a drop is welcome here
    highlight(true);
  };
  const onDrop = (event) => {
    highlight(false);
    input.files = event.dataTransfer.files;
    upload(event);
  };
  const area = html`
    <label
      class="drop"
      ondragover=${onDragOver}
      ondragleave=${() => highlight(false)}
      ondrop=${onDrop}
    >
      ${icon("file")}
      <span><strong>Choose files</strong> or drop them here</span>
      <span class="small">Design documents, user guides, draw.io diagrams or notes</span>
      ${input}
    </label>
  `;
  return area;
}
