// Shows the page that belongs to the address, such as #/projects/3/wiki.
//
// A page is an async function. It gets a `place` and returns what to show:
//
//   place.projectId, place.groupId   what the page is about, if it is one project or one group
//   place.params, place.query        the other values in the address
//   place.trail, place.actions       set by the page: steps after its title, and buttons beside it
import { button } from "../components/basics.js";
import { emptyState, skeleton } from "../components/layout.js";
import { confirm } from "../lib/dialogs.js";
import { fill } from "../lib/dom.js";
import { api } from "./api.js";
import { checkPlaceExists } from "./places.js";
import { state } from "./state.js";
import { forgetChanges, hasUnsavedChanges, watchForms } from "./unsaved.js";

const main = document.querySelector("#main");
const SHOW_LOADING_AFTER = 180; // milliseconds, so fast pages do not flicker

let routes = [];
let drawFrame = () => {};
let currentPlace = {};
let shownAddress = "";
let newestTurn = 0; // counts the pages asked for, so a slow old one never replaces a newer one

/** The place that is on the screen now. */
export const getPlace = () => currentPlace;

/**
 * Starts listening to the address. `drawFrame(place, { isNewPage })` draws the header and the
 * sidebar around each page.
 */
export function startRouter(options) {
  ({ routes, drawFrame } = options);
  watchForms(main);
  addEventListener("hashchange", onAddressChange);
  main.append(skeleton());
}

export const goTo = (address) => (location.hash = address);

/** Goes to the address, or reads the page again if it is already there. */
export async function goToOrRefresh(address) {
  if (location.hash === address) await refresh();
  else goTo(address);
}

/** Reads the page again and keeps the scroll position. */
export const refresh = () => show({ isNewPage: false });

/** The same, unless a person is typing. For changes that come from the server. */
export function refreshUnlessEditing() {
  if (!hasUnsavedChanges()) refresh();
}

async function show({ isNewPage }) {
  if (!state.user) return;
  const turn = ++newestTurn;
  const isNewest = () => turn === newestTurn;

  const isEmpty = !main.childNodes.length || document.body.className === "out";
  const loadingTimer =
    (isNewPage || isEmpty) &&
    setTimeout(() => {
      if (!isNewest()) return;
      forgetChanges();
      fill(main, skeleton());
    }, SHOW_LOADING_AFTER);

  let page;
  try {
    page = await loadPage(isNewest);
  } catch (error) {
    if (!state.user) return; // the sign-in page is showing
    page = failedPage(error);
  } finally {
    clearTimeout(loadingTimer);
  }
  if (!isNewest()) return;

  currentPlace = page.place;
  shownAddress = location.hash;
  forgetChanges();
  document.body.classList.remove("out");
  document.body.classList.add("app");
  drawFrame(page.place, { isNewPage });
  fill(main, page.content);
  if (isNewPage) {
    document.querySelector("#page").scrollTo(0, 0);
    main.focus({ preventScroll: true });
  }
}

async function loadPage(isNewest) {
  const [path, query] = (location.hash.slice(1) || "/").split("?");
  const [projects, groups] = await Promise.all([api.get("/projects"), api.get("/groups")]);
  if (!isNewest()) return null;
  Object.assign(state, { projects, groups });

  const found = findRoute(path);
  if (!found) return unknownPage();
  const place = { ...found.place, query: new URLSearchParams(query) };
  checkPlaceExists(place);
  return { place, content: await found.page(place) };
}

function findRoute(path) {
  for (const { match, page, place } of routes) {
    const params = match(path);
    if (!params) continue;
    const { projectId, groupId } = params;
    return { page, place: { ...place, projectId, groupId, params } };
  }
  return null;
}

const toOverview = () => button("Go to the overview", { href: "#/" });

const unknownPage = () => ({
  place: { title: "Page not found" },
  content: emptyState("search", "There is no such page", "The address may be old.", toOverview()),
});

const failedPage = (error) => ({
  place: { title: "This page could not load" },
  content: emptyState(
    "warn",
    "This page could not load",
    error.message,
    button("Try again", {
      icon: "retry",
      kind: "main",
      onclick: () => show({ isNewPage: true }),
    }),
    toOverview(),
  ),
});

async function onAddressChange() {
  if (hasUnsavedChanges()) {
    const wanted = location.hash;
    if (wanted === shownAddress) return; // we are back after "Go back" below
    history.replaceState(null, "", shownAddress || "#/");
    const leave = await confirm({
      question: "Leave this page without saving your changes?",
      button: "Leave",
      isDanger: true,
    });
    if (!leave) return;
    forgetChanges();
    history.pushState(null, "", wanted);
  }
  show({ isNewPage: true });
}

/**
 * One line of the list of routes. In the pattern, `:projectId`, `:groupId` and other names ending
 * in "Id" stand for a number, and other names for a word. `place` holds what the header shows:
 * the `tab`, or the `title` of a page outside groups and projects.
 */
export function route(pattern, page, place = {}) {
  const names = [];
  const source = pattern.replace(/:(\w+)/g, (_, name) => {
    names.push(name);
    return name.endsWith("Id") ? "(\\d+)" : "(\\w+)";
  });
  const expression = new RegExp(`^${source}$`);

  const match = (path) => {
    const values = path.match(expression)?.slice(1);
    if (!values) return null;
    return Object.fromEntries(
      values.map((value, index) => [
        names[index],
        names[index].endsWith("Id") ? Number(value) : value,
      ]),
    );
  };
  return { match, page, place };
}
