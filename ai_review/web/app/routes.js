// Every address of the dashboard and the page behind it.
import { activityPage, jobPage } from "../pages/activity/activity.js";
import { accountPage } from "../pages/account.js";
import { graphPage } from "../pages/graph.js";
import { overviewPage } from "../pages/overview/overview.js";
import { preferencesPage } from "../pages/preferences.js";
import { newProjectPage } from "../pages/projects/new-project.js";
import { projectsPage } from "../pages/projects/projects.js";
import { reviewPage } from "../pages/reviews/review.js";
import { reviewsPage } from "../pages/reviews/reviews.js";
import { certificatesPage } from "../pages/server/certificates.js";
import { languageModelPage } from "../pages/server/language-model.js";
import { peoplePage } from "../pages/server/people.js";
import { picturesPage } from "../pages/server/pictures.js";
import { settingsListPage } from "../pages/settings/settings-list.js";
import { groupSettingsPage, projectSettingsPage } from "../pages/settings/settings.js";
import { documentPage } from "../pages/wiki/document.js";
import { filesPage } from "../pages/wiki/files.js";
import { confluencePage, jiraPage } from "../pages/wiki/site.js";
import { wikiPage } from "../pages/wiki/wiki.js";
import { route } from "./router.js";

const serverSettings = (tab) => ({ title: "Server settings", tab });

export const routes = [
  // Everything
  route("/", overviewPage, { tab: "" }),
  route("/runs", reviewsPage, { tab: "runs" }),
  route("/runs/:reviewId", reviewPage, { tab: "runs" }),
  route("/activity", activityPage, { tab: "activity" }),
  route("/jobs/:jobId", jobPage, { tab: "activity" }),
  route("/projects", projectsPage, { tab: "projects" }),
  route("/projects/new", newProjectPage, { tab: "projects" }),

  // One group
  route("/groups/:groupId", overviewPage, { tab: "" }),
  route("/groups/:groupId/runs", reviewsPage, { tab: "runs" }),
  route("/groups/:groupId/activity", activityPage, { tab: "activity" }),
  route("/groups/:groupId/projects", projectsPage, { tab: "projects" }),
  route("/groups/:groupId/settings", groupSettingsPage, { tab: "settings" }),
  route("/groups/:groupId/settings/:section", groupSettingsPage, { tab: "settings" }),

  // One project
  route("/projects/:projectId", overviewPage, { tab: "" }),
  route("/projects/:projectId/runs", reviewsPage, { tab: "runs" }),
  route("/projects/:projectId/activity", activityPage, { tab: "activity" }),
  route("/projects/:projectId/wiki", wikiPage, { tab: "wiki" }),
  route("/projects/:projectId/wiki/confluence", confluencePage, { tab: "wiki" }),
  route("/projects/:projectId/wiki/jira", jiraPage, { tab: "wiki" }),
  route("/projects/:projectId/wiki/files", filesPage, { tab: "wiki" }),
  route("/projects/:projectId/wiki/doc/:documentId", documentPage, { tab: "wiki" }),
  route("/projects/:projectId/graph", graphPage, { tab: "graph" }),
  route("/projects/:projectId/preferences", preferencesPage, { tab: "preferences" }),
  route("/projects/:projectId/settings", settingsListPage, { tab: "settings" }),
  route("/projects/:projectId/settings/:section", projectSettingsPage, { tab: "settings" }),

  // The server and the person
  route("/settings", languageModelPage, serverSettings("settings")),
  route("/settings/pictures", picturesPage, serverSettings("settings/pictures")),
  route("/settings/certificates", certificatesPage, serverSettings("settings/certificates")),
  route("/users", peoplePage, serverSettings("users")),
  route("/account", accountPage, { title: "Your account" }),
];
