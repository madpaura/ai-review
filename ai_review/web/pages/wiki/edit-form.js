// The form to write or change a wiki page.
import { api } from "../../app/api.js";
import { forgetChanges } from "../../app/unsaved.js";
import { labelled } from "../../components/basics.js";
import { switchField } from "../../components/form.js";
import { action } from "../../lib/dialogs.js";
import { html } from "../../lib/dom.js";
import { linesOf } from "../../lib/text.js";

const NEW_PAGE = { slug: "", title: "", body: "", rules: [] };

/** `onSaved` gets the slug of the page, or "" if it is a new one. */
export function editForm(projectId, page = NEW_PAGE, onSaved) {
  const title = html`<input value=${page.title} required />`;
  const body = html`<textarea class="code tall" value=${page.body}></textarea>`;
  const rules = html`<textarea value=${page.rules.join("\n")}></textarea>`;
  const isLocked = html`<input type="checkbox" checked />`;

  const save = action(async () => {
    const slug = page.slug || title.value;
    await api.put(`/projects/${projectId}/wiki/${encodeURIComponent(slug)}`, {
      title: title.value,
      body: body.value,
      rules: linesOf(rules.value),
      locked: isLocked.checked,
    });
    forgetChanges();
    onSaved(page.slug);
  });

  return html`
    <form class="card stack" data-guard onsubmit=${save}>
      ${labelled("Title", title)}
      ${labelled("Text (Markdown)", body)}
      ${labelled("Rules that reviews enforce, one per line", rules)}
      ${switchField("Keep my version", isLocked, "The model will not rewrite this page.")}
      <div class="bar">
        <button class="main">Save</button>
        <button type="button" onclick=${() => history.back()}>Cancel</button>
      </div>
    </form>
  `;
}
