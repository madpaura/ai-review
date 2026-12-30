// The settings of a project or a group: the list of pages, and the one that is open.
import { api } from "../../app/api.js";
import { addressIn } from "../../app/places.js";
import { goTo } from "../../app/router.js";
import { groupById } from "../../app/state.js";
import { testOutput } from "../../components/form.js";
import { pageTitle } from "../../components/layout.js";
import { sideNav } from "../../components/side-nav.js";
import { html } from "../../lib/dom.js";
import { codeStyleSection } from "./code-style/code-style.js";
import { groupGeneralSection, projectGeneralSection } from "./general.js";
import { modelSection } from "./model.js";
import { promptsSection } from "./prompts.js";
import { repositorySection } from "./repository.js";
import { readSchema } from "./schema.js";
import { plainSection } from "./section-form.js";
import { GROUP_PARTS, PROJECT_PARTS } from "./sections.js";
import { confluenceSection, jiraSection } from "./sites.js";
import { webhookSection } from "./webhook.js";

const customSection = (context) =>
  plainSection(
    context,
    "Any command in your container that writes a SARIF file, such as a commercial analyzer.",
  );

/** The pages that are more than their fields. The others are drawn by `plainSection`. */
const SPECIAL_SECTIONS = {
  host: repositorySection,
  webhook: webhookSection,
  confluence: confluenceSection,
  jira: jiraSection,
  model: modelSection,
  style: codeStyleSection,
  prompts: promptsSection,
  custom: customSection,
};

export const projectSettingsPage = (place) =>
  settingsPage(place, {
    parts: PROJECT_PARTS,
    navLabel: "Project settings",
    sections: { ...SPECIAL_SECTIONS, general: projectGeneralSection },
  });

export const groupSettingsPage = (place) =>
  settingsPage(place, {
    parts: GROUP_PARTS,
    navLabel: "Group settings",
    sections: { ...SPECIAL_SECTIONS, general: groupGeneralSection },
  });

async function settingsPage(place, { parts, navLabel, sections }) {
  const name = place.params.section ?? "general";
  const section = parts.flatMap((part) => part.sections).find((one) => one.name === name);
  if (!section) return pageTitle("Page not found");

  place.trail = [
    { title: "Settings", address: addressIn(place, "settings") },
    { title: section.title },
  ];
  const context = await readContext(place, section);
  const content = await (sections[name] ?? plainSection)(context);
  return html`
    <div class="split">
      ${sectionNav(place, parts, navLabel, section)}
      ${sectionPicker(place, parts, section)}
      <div class="form-page">${content}${testOutput()}</div>
    </div>
  `;
}

/**
 * What every section needs to draw itself:
 *
 *   id, isGroup, section   whose settings these are, and which page
 *   owner                  the project or the group's settings, as the server sends them
 *   schema, server         the schema of the settings, and the rest that came with it
 *   groupName, groupValues what a project takes over from its group
 *   save(body)             stores a part of the settings
 */
async function readContext({ projectId, groupId }, section) {
  const isGroup = projectId === undefined;
  const address = isGroup ? `/groups/${groupId}/settings` : `/projects/${projectId}`;
  const [server, owner] = await Promise.all([api.get("/schema"), api.get(address)]);
  return {
    id: isGroup ? groupId : projectId,
    isGroup,
    section,
    owner,
    schema: readSchema(server.settings),
    server,
    groupName: isGroup ? "" : (groupById(owner.group_id)?.name ?? ""),
    groupValues: owner.from_group ?? {},
    save: (body) => api.patch(address, body),
  };
}

const sectionAddress = (place, name) => addressIn(place, `settings/${name}`);

/** Beside the form on a wide screen. */
const sectionNav = (place, parts, label, current) =>
  sideNav(
    label,
    parts.map(({ title, sections }) => ({
      title,
      links: sections.map((section) => ({
        ...section,
        address: sectionAddress(place, section.name),
        isCurrent: section === current,
      })),
    })),
  );

/** A drop-down list instead on a narrow screen. */
function sectionPicker(place, parts, current) {
  const open = (event) => {
    const wanted = event.target.value;
    event.target.value = current.name; // stays if the person keeps unsaved changes
    goTo(sectionAddress(place, wanted));
  };
  return html`
    <label class="labelled narrow">
      <span>Settings page</span>
      <select onchange=${open}>
        ${parts.map(
          ({ title, sections }) => html`
            <optgroup label=${title}>
              ${sections.map(
                (section) => html`
                  <option value=${section.name} selected=${section === current}>
                    ${section.title}
                  </option>
                `,
              )}
            </optgroup>
          `,
        )}
      </select>
    </label>
  `;
}
