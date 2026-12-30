// What an administrator can do to a project from several pages.
import { askFor, confirm, toast } from "../lib/dialogs.js";
import { plural } from "../lib/format.js";
import { api } from "./api.js";
import { projectAddress } from "./places.js";
import { goToOrRefresh, refresh } from "./router.js";

export const askForPullRequest = (title, button) =>
  askFor({
    title,
    label: "Pull request number",
    button,
    input: { type: "number", min: 1, step: 1 },
  });

export async function startReview(projectId) {
  const number = await askForPullRequest("Review a pull request", "Start the review");
  if (!number) return;
  await api.post(`/projects/${projectId}/review`, { number: Number(number) });
  toast("The review is queued.");
  await goToOrRefresh(projectAddress(projectId, "runs"));
}

export async function clearReviews(project) {
  const agreed = await confirm({
    question: `Clear all reviews of ${project.name}?`,
    details:
      "Its reviews, findings and statistics are deleted for good. Settings, wiki, preferences and model costs stay. Comments already on pull requests stay there, and the next review of an open pull request may repeat them.",
    button: "Clear",
    isDanger: true,
  });
  if (!agreed) return;
  const { removed } = await api.delete(`/projects/${project.id}/reviews`);
  await refresh();
  toast(`${plural(removed, "review")} cleared.`);
}

export async function deleteProject(project) {
  const agreed = await confirm({
    question: `Delete ${project.name}?`,
    details:
      "Its settings, reviews, wiki, preferences and statistics are deleted for good. The repository and the comments on its pull requests stay as they are.",
    button: "Delete",
    isDanger: true,
  });
  if (!agreed) return;
  await api.delete(`/projects/${project.id}`);
  toast(`${project.name} is deleted.`);
  await goToOrRefresh("#/projects");
}
