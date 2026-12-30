// The sidebar: the finder, the pages about everything, the tree of groups and projects, and the person.
import { button } from "../components/basics.js";
import { logo } from "../components/logo.js";
import { avatar, projectMark } from "../components/names.js";
import { fill, html } from "../lib/dom.js";
import { icon } from "../lib/icons.js";
import { openFinder } from "./finder.js";
import { groupAddress, projectAddress, TOP_PAGES } from "./places.js";
import { getPlace } from "./router.js";
import { openShortcuts } from "./shortcuts.js";
import { signOut } from "./sign-in.js";
import { isAdmin, projectById, projectsIn, state } from "./state.js";
import { getTheme, setTheme, THEMES } from "./theme.js";

const side = document.querySelector("#side");

/** On a phone the sidebar lies over the page and opens with the menu button. */
export function toggleMenu(isOpen = !isMenuOpen()) {
  document.body.classList.toggle("open", isOpen);
  document.querySelector("#menu")?.setAttribute("aria-expanded", isOpen);
  if (isOpen) side.querySelector("a")?.focus();
}

export const isMenuOpen = () => document.body.classList.contains("open");

export function drawSidebar(place = getPlace()) {
  const focused = side.contains(document.activeElement) && document.activeElement;
  const focusedAddress = focused && focused.getAttribute("href");
  const scrolled = side.querySelector(".tree")?.scrollTop || 0;

  side.hidden = false;
  fill(side, drawTop(), drawTopPages(place), drawTree(place), drawFoot(place));

  // The nodes are new, so the scroll position and the focus are put back.
  side.querySelector(".tree").scrollTop = scrolled;
  if (focusedAddress) {
    [...side.querySelectorAll("a")]
      .find((anchor) => anchor.getAttribute("href") === focusedAddress)
      ?.focus({ preventScroll: true });
  }
}

function drawTop() {
  const find = () => {
    toggleMenu(false);
    openFinder();
  };
  return html`
    <div class="brand">
      <a href="#/">${logo()}ai-review</a>
      ${button("", {
        icon: "keyboard",
        kind: "ghost",
        label: "Keyboard shortcuts",
        onclick: openShortcuts,
      })}
    </div>
    <button class="finder" onclick=${find}>
      ${icon("search")}<span>Find anything</span><kbd>Ctrl K</kbd>
    </button>
  `;
}

const sideLink = ({ address, sign, title, isCurrent }) => html`
  <a href=${address} aria-current=${isCurrent ? "true" : null}>${sign}<span>${title}</span></a>
`;

function drawTopPages({ projectId, groupId, title, tab }) {
  const isWhole = !title && !projectId && groupId === undefined;
  return html`
    <nav class="nav" aria-label="All projects">
      ${TOP_PAGES.map((page) =>
        sideLink({
          address: `#/${page.path}`,
          sign: icon(page.icon),
          title: page.title,
          isCurrent: isWhole && tab === page.path,
        }),
      )}
    </nav>
  `;
}

// ---- groups and projects -----------------------------------------------------------------------

function drawTree(place) {
  const { groups, projects } = state;
  const withoutGroup = projectsIn(0);
  const groupForNew = place.groupId || projectById(place.projectId)?.group_id;
  const addProject = button("", {
    icon: "plus",
    kind: "ghost",
    label: "Add project",
    href: `#/projects/new${groupForNew ? `?group=${groupForNew}` : ""}`,
  });
  return html`
    <nav class="tree" aria-label="Groups and projects">
      <div class="head"><span>Projects</span>${isAdmin() && addProject}</div>
      ${groups.length > 0 && html`<ul>${groups.map((group) => drawGroup(group, place))}</ul>`}
      ${
        withoutGroup.length > 0 && [
          groups.length > 0 && html`<p class="small nogroup">No group</p>`,
          html`<ul>${withoutGroup.map((project) => drawProject(project, place))}</ul>`,
        ]
      }
      ${!projects.length && html`<p class="small nogroup">None yet</p>`}
    </nav>
  `;
}

const CLOSED_GROUPS = "closedGroups";
const closedGroups = new Set(JSON.parse(localStorage.getItem(CLOSED_GROUPS) || "[]"));

function drawGroup(group, place) {
  const holdsCurrent = projectById(place.projectId)?.group_id === group.id;
  const isClosed = closedGroups.has(group.id) && !holdsCurrent;
  const list = html`
    <ul id="group-${group.id}" hidden=${isClosed}>
      ${projectsIn(group.id).map((project) => drawProject(project, place))}
    </ul>
  `;

  const flip = () => {
    list.hidden = !list.hidden;
    toggle.setAttribute("aria-expanded", !list.hidden);
    if (list.hidden) closedGroups.add(group.id);
    else closedGroups.delete(group.id);
    localStorage.setItem(CLOSED_GROUPS, JSON.stringify([...closedGroups]));
  };
  const toggle = html`
    <button
      class="twist"
      aria-expanded=${String(!isClosed)}
      aria-controls=${list.id}
      aria-label="Projects in ${group.name}"
      onclick=${flip}
    >${icon("chevron")}</button>
  `;

  return html`
    <li>
      <div class="branch">
        <a
          href=${groupAddress(group.id)}
          aria-current=${group.id === place.groupId ? "true" : null}
        ><span>${group.name}</span></a>
        ${toggle}
      </div>
      ${list}
    </li>
  `;
}

const drawProject = (project, place) => html`
  <li>
    <a
      href=${projectAddress(project.id)}
      class=${project.enabled ? "" : "off"}
      title=${project.enabled ? project.repo : `${project.repo}. Reviews are off.`}
      aria-current=${project.id === place.projectId ? "true" : null}
    >
      ${projectMark(project.name, { isOff: !project.enabled })}
      <span>${project.name}</span>
      ${warningDot(project)}
    </a>
  </li>
`;

/** A red dot if the last review needs a person. */
function warningDot({ enabled, last }) {
  if (!enabled || !last) return null;
  if (last.status === "failed") return html`<i class="dot" title="The last review failed"></i>`;
  if (last.verdict !== "fail") return null;
  return html`<i class="dot" title="The last review asks for changes"></i>`;
}

// ---- the person and the theme ------------------------------------------------------------------

function drawFoot({ title }) {
  const { name } = state.user;
  return html`
    <div class="foot">
      ${
        isAdmin() &&
        sideLink({
          address: "#/settings",
          sign: icon("settings"),
          title: "Server settings",
          isCurrent: title === "Server settings",
        })
      }
      ${sideLink({
        address: "#/account",
        sign: avatar(name),
        title: name,
        isCurrent: title === "Your account",
      })}
      <div class="bar row">
        <div class="segments" role="group" aria-label="Theme">${THEMES.map(themeButton)}</div>
        ${button("", { icon: "signout", kind: "ghost", label: "Sign out", onclick: signOut })}
      </div>
    </div>
  `;
}

const themeButton = ({ value, title, icon: iconName }) => html`
  <button
    type="button"
    aria-pressed=${String(value === getTheme())}
    aria-label=${title}
    title=${title}
    onclick=${() => setTheme(value)}
  >${icon(iconName)}</button>
`;
