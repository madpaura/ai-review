// What a project is connected to, for the list of settings and for the setup of a new project.
import { repositoryName } from "../../app/state.js";
import { dateAndTime, plural } from "../../lib/format.js";

export const WORKS = "pass";
export const TO_DO = "warn";
export const OFF = "";

const works = (note) => ({ level: WORKS, note });
const toDo = (note) => ({ level: TO_DO, note });
const off = (note) => ({ level: OFF, note });

/** The state of each connection by its section, as `{ level, note }`. */
export const describeConnections = (project, model) => ({
  host: hostState(project),
  webhook: project.last_event
    ? works(`Last event ${dateAndTime(project.last_event)}`)
    : toDo("No event has arrived yet. Add the webhook to the repository."),
  confluence: confluenceState(project),
  jira: jiraState(project),
  model: modelState(project, model),
});

function hostState(project) {
  const hasLogin = project.secrets.token || project.secrets.app_id;
  const name = repositoryName(project);
  return hasLogin ? works(name) : toDo(`${name}. It has no login yet.`);
}

function confluenceState({ settings, picked }) {
  if (!settings.knowledge.confluence_url) return off("Not set up. Optional.");
  return picked.confluence
    ? works(`${plural(picked.confluence, "place")} picked for the wiki`)
    : toDo("Nothing is picked yet. Do that on the Wiki page, under Confluence.");
}

function jiraState({ settings, picked }) {
  if (!settings.knowledge.jira_url) return off("Not set up. Optional.");
  return picked.jira
    ? works(`Linked tickets, and ${plural(picked.jira, "place")} picked for the wiki`)
    : works("Linked tickets");
}

function modelState({ settings: { review } }, { settings, keys, default_model: defaultModel }) {
  if (!review.ai) return off("Off. Reviews use the tools alone.");
  const canConnect = keys[settings.provider] || settings.provider === "compatible";
  return canConnect
    ? works(review.model || settings.model || defaultModel)
    : toDo("The server has no key for the model. Add it under Server settings.");
}
