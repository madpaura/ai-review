// Name, group, on or off, and deleting. A project and a group each have their own page.
import { api } from "../../app/api.js";
import { projectAddress } from "../../app/places.js";
import { clearReviews, deleteProject } from "../../app/project-actions.js";
import { goTo, refresh } from "../../app/router.js";
import { groupById, projectsIn } from "../../app/state.js";
import { link } from "../../components/basics.js";
import { dangerZone, field, groupPicker, saveBar, switchField } from "../../components/form.js";
import { card } from "../../components/layout.js";
import { action, confirm, toast } from "../../lib/dialogs.js";
import { html } from "../../lib/dom.js";
import { plural } from "../../lib/format.js";
import { sectionForm } from "./section-form.js";

const nameInput = (name) => html`<input value=${name} required maxlength="120" />`;

export function projectGeneralSection(context) {
  const { owner: project } = context;
  const name = nameInput(project.name);
  const group = groupPicker(project.group_id);
  const isOn = html`<input type="checkbox" checked=${project.enabled} />`;
  const content = html`
    <div class="fields">
      ${field("Name", name)}
      ${field(
        "Group",
        group,
        "Its settings apply where this project sets nothing itself. A project that leaves its group keeps the settings it has.",
      )}
      ${switchField("Review pull requests", isOn)}
    </div>
  `;
  const read = () => ({
    name: name.value.trim(),
    group_id: Number(group.value) || null,
    enabled: isOn.checked,
  });
  return [
    sectionForm(context, { content, read }),
    graphCard(project),
    dangerZone(
      {
        title: "Clear reviews",
        note: "Deletes this project's reviews, findings and statistics. Its settings, wiki and preferences stay.",
        button: "Clear reviews",
        run: () => clearReviews(project),
      },
      {
        title: "Delete project",
        note: "Deletes the project with everything ai-review holds about it. The repository is not touched.",
        button: "Delete project",
        run: () => deleteProject(project),
      },
    ),
  ];
}

const graphCard = ({ id, indexed }) =>
  card(
    { title: "Code graph" },
    html`
      <p>
        ${
          indexed
            ? `Built from commit ${indexed}. It updates when a pull request is merged. `
            : "Not built yet. "
        }
        ${link(projectAddress(id, "graph"), "Choose its branch or rebuild it")}
      </p>
    `,
  );

export function groupGeneralSection({ id }) {
  const group = groupById(id);
  const count = projectsIn(id).length;
  const name = nameInput(group.name);
  const description = html`<textarea value=${group.description} maxlength="1000"></textarea>`;

  const save = action(async () => {
    await api.put(`/groups/${id}`, { name: name.value, description: description.value });
    await refresh();
    toast("Saved.");
  });
  const remove = async () => {
    const agreed = await confirm({
      question: `Delete the group ${group.name}?`,
      details: "Its projects stay.",
      button: "Delete",
      isDanger: true,
    });
    if (!agreed) return;
    await api.delete(`/groups/${id}`);
    goTo("#/projects");
  };

  return [
    html`
      <form data-guard onsubmit=${save}>
        ${card(
          {
            title: "General",
            note: "Move a project into this group on its own settings page, under General.",
          },
          html`
            <div class="fields">${field("Name", name)}${field("Description", description)}</div>
          `,
        )}
        ${saveBar()}
      </form>
    `,
    dangerZone({
      title: "Delete this group",
      note: count
        ? `Its ${plural(count, "project")} will stay, without a group, and keep the settings they have now.`
        : "It has no projects.",
      button: "Delete group",
      run: remove,
    }),
  ];
}
