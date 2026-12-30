// The steps between a new project and its first review.
import { api } from "../../app/api.js";
import { projectAddress } from "../../app/places.js";
import { startReview } from "../../app/project-actions.js";
import { button, link } from "../../components/basics.js";
import { card } from "../../components/layout.js";
import { status } from "../../components/status.js";
import { action } from "../../lib/dialogs.js";
import { html } from "../../lib/dom.js";
import { describeConnections, TO_DO } from "../settings/connections.js";

const STEPS = [
  { name: "host", text: "Give ai-review a login for the repository" },
  { name: "model", text: "Connect the language model" },
  { name: "webhook", text: "Add the webhook to the repository" },
];

export async function setupCard(projectId) {
  const [project, model] = await Promise.all([api.get(`/projects/${projectId}`), api.get("/llm")]);
  const connections = describeConnections(project, model);
  const isLeft = ({ name }) => connections[name].level === TO_DO;

  if (!STEPS.some(isLeft)) {
    return card(
      {
        title: "Ready for the first review",
        note: "It starts when a pull request is opened. You can also start one yourself.",
        className: "setup",
      },
      button("Review a pull request", {
        icon: "play",
        kind: "main",
        onclick: action(() => startReview(projectId)),
      }),
    );
  }

  const steps = STEPS.map((step) => {
    // The model is connected once for the whole server.
    const address =
      step.name === "model" && isLeft(step)
        ? "#/settings"
        : projectAddress(projectId, `settings/${step.name}`);
    return html`
      <li>
        ${status(connections[step.name].level, isLeft(step) ? "To do" : "Done")}
        ${link(address, step.text)}
      </li>
    `;
  });
  return card(
    {
      title: "Finish setting up",
      note: "Reviews start on their own once these are done.",
      className: "setup",
    },
    html`<ol class="list steps">${steps}</ol>`,
  );
}
