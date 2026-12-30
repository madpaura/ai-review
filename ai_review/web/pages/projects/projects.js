// The projects, in their groups.
import { api } from "../../app/api.js";
import { projectAddress, scopeQuery } from "../../app/places.js";
import { deleteProject } from "../../app/project-actions.js";
import { refresh } from "../../app/router.js";
import { isAdmin, projectsIn, repositoryName, state } from "../../app/state.js";
import { button, link, pill } from "../../components/basics.js";
import { calmLine, emptyState, rowGroup } from "../../components/layout.js";
import { projectMark } from "../../components/names.js";
import { reviewStatus, status } from "../../components/status.js";
import { action, askFor } from "../../lib/dialogs.js";
import { html } from "../../lib/dom.js";
import { dateAndTime, plural } from "../../lib/format.js";
import { icon } from "../../lib/icons.js";

const ABOUT_PROJECTS =
  "Each project is one repository with its own settings, wiki, code graph and container.";

export async function projectsPage(place) {
  const { groupId } = place;
  const { groups, projects } = state;
  const metrics = await api.get(`/metrics?days=30&${scopeQuery(place)}`);
  const numbers = new Map(metrics.projects.map((one) => [one.id, one]));
  const rowsOf = (members) =>
    members.map((project) => projectRow(project, numbers.get(project.id)));
  const rowsOrNone = (members) =>
    members.length ? rowsOf(members) : calmLine("No projects here yet.");

  if (isAdmin()) place.actions = pageActions(groupId);

  if (groupId !== undefined) {
    return html`<div class="items">${rowsOrNone(projectsIn(groupId))}</div>`;
  }
  if (!projects.length && !groups.length) {
    return emptyState(
      "projects",
      "No projects yet",
      ABOUT_PROJECTS,
      isAdmin() && addProjectButton(),
    );
  }

  const withoutGroup = projectsIn(0);
  return html`
    <p class="intro">${ABOUT_PROJECTS} Numbers are for the last 30 days.</p>
    <div class="items">
      ${groups.map((group) => {
        const members = projectsIn(group.id);
        return rowGroup(
          { title: groupTitle(group), count: members.length, sign: icon("folder") },
          rowsOrNone(members),
        );
      })}
      ${
        withoutGroup.length > 0 &&
        rowGroup(
          { title: "No group", count: withoutGroup.length, sign: icon("projects") },
          rowsOf(withoutGroup),
        )
      }
    </div>
  `;
}

const addProjectButton = (groupId) =>
  button("Add project", {
    icon: "plus",
    kind: "main",
    href: `#/projects/new${groupId ? `?group=${groupId}` : ""}`,
  });

const pageActions = (groupId) => [
  groupId === undefined &&
    button("Add group", { icon: "folder", kind: "ghost", onclick: action(addGroup) }),
  addProjectButton(groupId),
];

async function addGroup() {
  const name = await askFor({
    title: "Add a group",
    label: "Name",
    button: "Add group",
    input: { maxLength: 120, placeholder: "Firmware team" },
  });
  if (!name) return;
  await api.post("/groups", { name });
  await refresh();
}

const groupTitle = ({ id, name, description }) => html`
  <span>
    ${link(`#/groups/${id}`, name)}
    ${description && html`<span class="small">${`  ${description}`}</span>`}
  </span>
`;

function projectRow(project, numbers) {
  const { id, name, enabled, last } = project;
  return html`
    <div class="item project">
      <a class="cover" href=${projectAddress(id)} data-nav aria-label=${name}></a>
      ${projectMark(name, { isOff: !enabled })}
      <span class="name">
        <strong>${name}</strong>
        <span class="small">${repositoryName(project)}</span>
      </span>
      <span class="end">
        ${!enabled && pill("Off")}
        <span class="stat">${numbers ? plural(numbers.reviews, "review") : "No reviews"}</span>
        <span class="stat">
          ${numbers?.open_blocking > 0 && status("high", `${numbers.open_blocking} open`)}
        </span>
        <span class="stat">${last ? lastReview(last) : status("", "Not reviewed")}</span>
        ${isAdmin() && rowActions(project)}
      </span>
    </div>
  `;
}

const lastReview = (review) => html`
  <a href="#/runs/${review.id}" title="Last review ${dateAndTime(review.at)}">
    ${reviewStatus(review)}
  </a>
`;

const rowActions = (project) => [
  button("", {
    icon: "settings",
    kind: "ghost",
    href: projectAddress(project.id, "settings"),
    label: `Settings of ${project.name}`,
  }),
  button("", {
    icon: "trash",
    kind: "ghost",
    label: `Delete ${project.name}`,
    onclick: action(() => deleteProject(project)),
  }),
];
