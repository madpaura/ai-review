// The places of the dashboard and the pages each has. A place is everything, one group, or one project.
import { groupById, isAdmin, projectById } from "./state.js";

const OVERVIEW = { path: "", title: "Overview", icon: "home" };
const REVIEWS = { path: "runs", title: "Reviews", icon: "reviews" };
const ACTIVITY = { path: "activity", title: "Activity", icon: "activity" };
const PROJECTS = { path: "projects", title: "Projects", icon: "projects" };
const WIKI = { path: "wiki", title: "Wiki", icon: "wiki" };
const GRAPH = { path: "graph", title: "Code graph", icon: "graph" };
const PREFERENCES = { path: "preferences", title: "Team preferences", icon: "preferences" };
const SETTINGS = { path: "settings", title: "Settings", icon: "settings" };

export const TOP_PAGES = [OVERVIEW, REVIEWS, ACTIVITY, PROJECTS];

export const SERVER_PAGES = [
  { path: "settings", title: "Language model", icon: "spark" },
  { path: "settings/pictures", title: "Pictures", icon: "image" },
  { path: "settings/certificates", title: "Certificates", icon: "shield" },
  { path: "users", title: "People", icon: "users" },
];

export const projectPages = () => [
  ...[OVERVIEW, REVIEWS, WIKI, GRAPH, ACTIVITY, PREFERENCES],
  ...(isAdmin() ? [SETTINGS] : []),
];

/** Group 0 stands for the projects without a group. It has no settings. */
export const groupPages = (groupId) => [
  ...TOP_PAGES,
  ...(groupId > 0 && isAdmin() ? [SETTINGS] : []),
];

export const projectAddress = (projectId, page = "") =>
  `#/projects/${projectId}${page && "/" + page}`;

export const groupAddress = (groupId, page = "") => `#/groups/${groupId}${page && "/" + page}`;

/** The address of a page in the same place, such as the reviews of the group a person looks at. */
export function addressIn({ projectId, groupId }, page = "") {
  if (projectId) return projectAddress(projectId, page);
  if (groupId !== undefined) return groupAddress(groupId, page);
  return `#/${page}`;
}

/** The part of an API address that asks for this place only. */
export function scopeQuery({ projectId, groupId }) {
  if (projectId) return `project=${projectId}`;
  if (groupId !== undefined) return `group=${groupId}`;
  return "";
}

/** Throws if the address names a project or a group that is not there. */
export function checkPlaceExists({ projectId, groupId }) {
  const missing =
    (projectId !== undefined && !projectById(projectId) && "project") ||
    (groupId > 0 && !groupById(groupId) && "group");
  if (missing) throw new Error(`There is no such ${missing}. It may have been deleted.`);
}
