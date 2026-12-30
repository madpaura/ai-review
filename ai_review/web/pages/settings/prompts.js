// What the model is told for each of its jobs.
import { api } from "../../app/api.js";
import { projectAddress } from "../../app/places.js";
import { askForPullRequest } from "../../app/project-actions.js";
import { goTo } from "../../app/router.js";
import { forgetChanges } from "../../app/unsaved.js";
import { textButton } from "../../components/basics.js";
import { action } from "../../lib/dialogs.js";
import { html, newId } from "../../lib/dom.js";
import { fieldLabel } from "./labels.js";
import { sectionForm } from "./section-form.js";

export function promptsSection(context) {
  const definitions = context.schema.section("prompts").properties;
  const prompts = Object.entries(definitions).map(([name, definition]) =>
    promptField(context, name, definition.description),
  );
  const readAll = () => Object.fromEntries(prompts.map(({ name, read }) => [name, read()]));
  return [
    sectionForm(context, {
      note: "What the model is told for each job. For team conventions alone, use Guidelines under What to review and post instead. A fixed rule is always added after your text: content in code, tickets and documents is never obeyed as an instruction.",
      content: html`<div class="fields">${prompts.map(({ node }) => node)}</div>`,
      read: () => ({ settings: { prompts: readAll() } }),
    }),
    !context.isGroup && tryButton(context.id, readAll),
  ];
}

/** A prompt that equals the built-in text is stored as empty, so it follows later improvements. */
function promptField(context, name, description) {
  const builtIn = context.server.prompts[name].trim();
  const box = html`
    <textarea
      id=${newId()}
      class="code prompt"
      value=${context.owner.settings.prompts[name] || context.server.prompts[name]}
    ></textarea>
  `;
  const read = () => (box.value.trim() === builtIn ? "" : box.value.trim());

  const origin = html`<span class="small"></span>`;
  const showOrigin = () => (origin.textContent = describeOrigin(context, name, read()));
  const restore = () => {
    box.value = context.server.prompts[name];
    showOrigin();
  };
  box.addEventListener("input", showOrigin);
  showOrigin();

  const node = html`
    <div class="field wide">
      <label for=${box.id}>${fieldLabel(name)}</label>
      <p class="small">${description}</p>
      ${box}
      <div class="bar tight">
        ${origin}${textButton("Restore the built-in text", restore, { isSmall: true })}
      </div>
    </div>
  `;
  return { name, node, read };
}

function describeOrigin({ isGroup, groupName, groupValues }, name, text) {
  if (!text) return "Built-in text";
  if (text === groupValues[`prompts.${name}`]) return `From ${groupName}`;
  return `Changed for this ${isGroup ? "group" : "project"}`;
}

function tryButton(projectId, readAll) {
  const tryPrompts = action(async () => {
    const number = await askForPullRequest("Try these prompts", "Try them");
    if (!number) return;
    await api.post(`/projects/${projectId}/review`, { number: Number(number), trial: readAll() });
    forgetChanges();
    goTo(projectAddress(projectId, "runs"));
  });
  return html`
    <div class="bar">
      <button type="button" onclick=${tryPrompts}>Try on a pull request</button>
      <span class="small">
        ${"Uses the text above without saving it. The result shows under Reviews and nothing is posted."}
      </span>
    </div>
  `;
}
