// The first page of a project's settings: every page with its state.
import { api } from "../../app/api.js";
import { projectAddress } from "../../app/places.js";
import { button, small } from "../../components/basics.js";
import { connectionResults } from "../../components/form.js";
import { card } from "../../components/layout.js";
import { status } from "../../components/status.js";
import { action } from "../../lib/dialogs.js";
import { fill, html } from "../../lib/dom.js";
import { icon } from "../../lib/icons.js";
import { describeConnections, OFF, TO_DO, WORKS } from "./connections.js";
import { PROJECT_PARTS } from "./sections.js";

const STATE_TEXTS = { [WORKS]: "Set up", [TO_DO]: "To do", [OFF]: "Off" };

export async function settingsListPage({ projectId }) {
  const [project, model] = await Promise.all([api.get(`/projects/${projectId}`), api.get("/llm")]);
  const states = describeConnections(project, model);
  const results = html`<div></div>`;
  const testAll = action(async () => {
    fill(results, connectionResults(await api.post(`/projects/${projectId}/test`)));
  });

  const rows = (sections) => html`
    <ul class="list items">
      ${sections.map((section) => sectionRow(projectId, section, states[section.name]))}
    </ul>
  `;
  const [general, connections, reviews] = PROJECT_PARTS;
  return [
    card(
      {
        title: connections.title,
        end: button("Test all connections", { icon: "play", onclick: testAll }),
        isFlush: true,
      },
      rows(connections.sections),
    ),
    results,
    card({ title: reviews.title, isFlush: true }, rows(reviews.sections)),
    card({ title: general.title, isFlush: true }, rows(general.sections)),
  ];
}

const sectionRow = (projectId, section, state) => html`
  <li>
    <a class="item set" href=${projectAddress(projectId, `settings/${section.name}`)} data-nav>
      ${icon(section.icon)}
      <strong>${section.title}</strong>
      ${small(state?.note ?? section.about)}
      <span class="end">
        ${state && status(state.level, STATE_TEXTS[state.level])}
        ${icon("chevron")}
      </span>
    </a>
  </li>
`;
