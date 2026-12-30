// The same numbers side by side for each group, or for each project of a group.
import { groupAddress, projectAddress } from "../../app/places.js";
import { projectsIn, state } from "../../app/state.js";
import { card } from "../../components/layout.js";
import { projectMark } from "../../components/names.js";
import { numberCell, numeric, table } from "../../components/table.js";
import { html } from "../../lib/dom.js";
import { dollars, percent, plural } from "../../lib/format.js";
import { icon } from "../../lib/icons.js";

const SUMMED = ["reviews", "passed", "raised", "fixed", "dismissed", "open_blocking", "cost"];

export function breakdownCard(metrics, groupId) {
  const byGroup = groupId === undefined && state.groups.length > 0;
  const rows = byGroup
    ? [...state.groups.map(groupLine), ...projectsIn(0).map(projectLine)]
    : (groupId === undefined ? state.projects : projectsIn(groupId)).map(projectLine);
  if (!rows.length) return null;

  const columns = [
    byGroup ? "Group" : "Project",
    ...["Reviews", "Passed", "Findings", "Acted on", "Open high or critical", "Model cost"].map(
      numeric,
    ),
  ];
  return card(
    { title: byGroup ? "By group" : "By project", isFlush: true },
    table(
      columns,
      rows.map(({ heading, projects }) => numbersRow(heading, sumOf(projects, metrics.projects))),
    ),
  );
}

function groupLine(group) {
  const projects = projectsIn(group.id);
  const heading = html`
    <a class="who" href=${groupAddress(group.id)}>
      <span class="project-mark colour-off">${icon("folder")}</span>
      <span>${group.name}</span>
      <span class="small">${plural(projects.length, "project")}</span>
    </a>
  `;
  return { heading, projects };
}

function projectLine(project) {
  const heading = html`
    <a class="who" href=${projectAddress(project.id)}>
      ${projectMark(project.name, { isOff: !project.enabled })}<span>${project.name}</span>
    </a>
  `;
  return { heading, projects: [project] };
}

/** Adds up the numbers of these projects. */
function sumOf(projects, numbers) {
  const ids = new Set(projects.map((project) => project.id));
  const wanted = numbers.filter((one) => ids.has(one.id));
  const sum = (name) => wanted.reduce((total, one) => total + one[name], 0);
  return Object.fromEntries(SUMMED.map((name) => [name, sum(name)]));
}

function numbersRow(heading, total) {
  const closed = total.fixed + total.dismissed;
  return html`
    <tr>
      <td class="wrap">${heading}</td>
      ${numberCell(total.reviews)}
      ${numberCell(total.reviews ? `${percent(total.passed, total.reviews)}%` : "–")}
      ${numberCell(total.raised)}
      ${numberCell(closed ? `${percent(total.fixed, closed)}%` : "–")}
      ${numberCell(total.open_blocking, total.open_blocking ? "hot" : "")}
      ${numberCell(dollars(total.cost))}
    </tr>
  `;
}
