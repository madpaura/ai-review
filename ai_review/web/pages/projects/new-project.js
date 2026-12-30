// The form for a new project.
import { api } from "../../app/api.js";
import { projectAddress } from "../../app/places.js";
import { goTo } from "../../app/router.js";
import { field, groupPicker, switchField } from "../../components/form.js";
import { card } from "../../components/layout.js";
import { action } from "../../lib/dialogs.js";
import { html } from "../../lib/dom.js";
import { repositoryFields } from "../settings/repository-fields.js";
import { rememberNewSecret } from "../settings/webhook.js";

export async function newProjectPage(place) {
  place.trail = [{ title: "Add project" }];
  const name = html`<input required maxlength="120" />`;
  const group = groupPicker(Number(place.query.get("group")));
  const repository = repositoryFields();
  const silent = html`<input type="checkbox" checked />`;

  const add = action(async () => {
    const project = await api.post("/projects", {
      name: name.value.trim(),
      group_id: Number(group.value) || null,
      ...repository.read(),
      settings: { features: { silent: silent.checked } },
    });
    rememberNewSecret(project.id, project.webhook_secret);
    goTo(projectAddress(project.id, "settings/webhook"));
  });

  return html`
    <p class="intro">Everything else has working defaults, which you can change afterwards.</p>
    <form class="form-page" onsubmit=${add}>
      ${card(
        { title: "Project" },
        html`
          <div class="fields">
            ${field("Name", name)}
            ${field("Group", group)}
            ${switchField(
              "Start in silent mode",
              silent,
              "Reviews show only here, and nothing is posted to pull requests, until you turn this off under Settings, Optional features.",
            )}
          </div>
        `,
      )}
      ${card({ title: "Git repo" }, repository.node)}
      <div class="bar"><button class="main big">Add project</button></div>
    </form>
  `;
}
