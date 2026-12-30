// What the whole dashboard knows: who is signed in, and every group and project.
// The router reads groups and projects again before each page.

export const state = {
  user: null, // { name, role }, or null while nobody is signed in
  projects: [],
  groups: [],
};

export const isAdmin = () => state.user.role === "admin";

const NO_GROUP = 0;

export const projectById = (id) => state.projects.find((project) => project.id === id);
export const groupById = (id) => state.groups.find((group) => group.id === id);

/** The projects of one group. Group 0 holds those without a group. */
export const projectsIn = (groupId) =>
  state.projects.filter((project) => (project.group_id || NO_GROUP) === groupId);

export const HOST_NAMES = {
  github: "GitHub",
  bitbucket_cloud: "Bitbucket Cloud",
  bitbucket_dc: "Bitbucket Data Center",
};

/** "acme/firmware on GitHub" */
export const repositoryName = (project) => `${project.repo} on ${HOST_NAMES[project.provider]}`;
