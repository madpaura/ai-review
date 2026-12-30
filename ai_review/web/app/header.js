// The top of a page: the way back, what can be done here, and the other pages of this place.
import { pill } from "../components/basics.js";
import { projectMark } from "../components/names.js";
import { fill, html } from "../lib/dom.js";
import { icon } from "../lib/icons.js";
import { addressIn, groupPages, projectPages, SERVER_PAGES, TOP_PAGES } from "./places.js";
import { toggleMenu } from "./sidebar.js";
import { groupById, projectById, repositoryName } from "./state.js";

export function drawHeader(place) {
  const header = document.querySelector("#top");
  const heading = describePlace(place);
  const trail = place.trail ?? [];
  const steps = [...heading.steps, ...trail];
  const tabs = tabsOf(place);

  header.hidden = false;
  fill(
    header,
    html`
      <div class="line">
        <button
          id="menu"
          class="ghost"
          aria-label="Menu"
          aria-expanded="false"
          aria-controls="side"
          onclick=${() => toggleMenu()}
        >${icon("menu")}</button>
        <nav class="crumbs" aria-label="Where you are"><ol>${steps.map(drawStep)}</ol></nav>
        ${heading.note && !trail.length && html`<span class="small about">${heading.note}</span>`}
        <div class="actions">${place.actions}</div>
      </div>
    `,
    tabs.length > 0 && drawTabs(tabs, place.tab, heading.title),
  );
  bringTabIntoView(header);
  document.title = windowTitle(place, heading.title, tabs);
}

/** The title of the place, the steps that lead to it, and a note such as the repository. */
function describePlace(place) {
  const { projectId, groupId, title } = place;
  const project = projectById(projectId);
  const group = groupById(project ? project.group_id : groupId);

  if (title) return { title, steps: [{ title, icon: icon("settings") }] };

  if (project) {
    const own = {
      title: project.name,
      address: addressIn(place),
      icon: projectMark(project.name, { isOff: !project.enabled }),
    };
    const above = group && {
      title: group.name,
      address: addressIn({ groupId: group.id }),
      icon: icon("folder"),
    };
    return {
      title: project.name,
      steps: above ? [above, own] : [own],
      note: [
        html`<span>${repositoryName(project)}</span>`,
        !project.enabled && pill("Reviews are off"),
      ],
    };
  }

  if (groupId !== undefined) {
    const name = group?.name || "No group";
    return {
      title: name,
      steps: [{ title: name, address: addressIn(place), icon: icon("folder") }],
      note: group?.description,
    };
  }

  const page = TOP_PAGES.find(({ path }) => path === place.tab) ?? TOP_PAGES[0];
  return {
    title: page.title,
    steps: [{ title: page.title, address: addressIn({}, page.path), icon: icon(page.icon) }],
  };
}

/** The last step is the page itself, so it is the heading. */
function drawStep({ title, address, icon: sign }, index, steps) {
  const isLast = index === steps.length - 1;
  if (isLast) return html`<li><h1 aria-current="page">${sign}${title}</h1></li>`;
  if (address) return html`<li><a href=${address}>${sign}${title}</a></li>`;
  return html`<li><span>${sign}${title}</span></li>`;
}

/** The tabs under the title. The pages about everything are in the sidebar instead. */
function tabsOf(place) {
  const { projectId, groupId, title, tab } = place;
  const inPlace = (page) => ({ ...page, address: addressIn(place, page.path) });
  if (title) return tab ? SERVER_PAGES.map((page) => ({ ...page, address: `#/${page.path}` })) : [];
  if (projectId) return projectPages().map(inPlace);
  if (groupId !== undefined) return groupPages(groupId).map(inPlace);
  return [];
}

const drawTabs = (tabs, current, label) => html`
  <nav class="tabs" aria-label=${label}>
    ${tabs.map(
      ({ path, title, icon: iconName, address }) => html`
        <a href=${address} aria-current=${path === current ? "page" : null}>
          ${icon(iconName)}${title}
        </a>
      `,
    )}
  </nav>
`;

/** On a phone the tabs are wider than the screen. */
function bringTabIntoView(header) {
  const row = header.querySelector(".tabs");
  const current = row?.querySelector("[aria-current]");
  if (current) row.scrollLeft = current.offsetLeft - row.offsetLeft - 60;
}

/** Such as "Wiki - Motor firmware - ai-review". */
function windowTitle(place, title, tabs) {
  const isWhole = !place.title && !place.projectId && place.groupId === undefined;
  const tab = place.tab && tabs.find(({ path }) => path === place.tab);
  const page = place.trail?.at(-1)?.title || tab?.title || title;
  return [page, !isWhole && title, "ai-review"].filter(Boolean).join(" - ");
}
