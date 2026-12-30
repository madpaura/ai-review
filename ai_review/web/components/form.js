// The parts of a settings form.
//
// Several parts come as `{ node, read }`: the node to show, and a function that gives the value
// a person entered.
import { state } from "../app/state.js";
import { action } from "../lib/dialogs.js";
import { html, newId } from "../lib/dom.js";
import { select, textButton } from "./basics.js";
import { card } from "./layout.js";
import { status } from "./status.js";
import { table } from "./table.js";

/** One setting: its name and explanation at the left, its input at the right. */
export function field(label, input, note, { className = "" } = {}) {
  input.id ||= newId();
  return html`
    <div class="field ${className}">
      <label for=${input.id}>${label}</label>
      ${input}
      ${note && html`<p class="small">${note}</p>`}
    </div>
  `;
}

/** A checkbox that looks like a switch. */
export const switchField = (label, checkbox, note) =>
  field(label, checkbox, note, { className: "check" });

export const groupPicker = (groupId) =>
  select(
    [
      { value: "", text: "No group" },
      ...state.groups.map(({ id, name }) => ({ value: id, text: name })),
    ],
    groupId,
  );

/** A password box that no browser fills in with the login of the dashboard. */
export const passwordInput = () => html`<input type="password" autocomplete="new-password" />`;

const SAVED = "Saved. Type to replace it.";

/**
 * A box for a secret, which the server stores but never sends back. `read` gives "" if nothing
 * was typed, and null if the saved one should go.
 */
export function secretField(label, { isSaved, canRemove = true, input = passwordInput() }) {
  let isRemoved = false;
  input.id = newId();
  if (isSaved) input.placeholder = SAVED;

  const removeButton = textButton("Remove", flipRemoved, { isSmall: true });
  function flipRemoved() {
    isRemoved = !isRemoved;
    input.value = "";
    input.disabled = isRemoved;
    input.placeholder = isRemoved ? "Removed when you save." : SAVED;
    removeButton.textContent = isRemoved ? "Keep it" : "Remove";
  }

  const node = html`
    <div class="field">
      <label for=${input.id}>${label}</label>
      <div class="control">${input}${isSaved && canRemove && removeButton}</div>
    </div>
  `;
  return { node, read: () => (isRemoved ? null : input.value) };
}

/** The bar with the Save button. It stays in view while there are unsaved changes. */
export const saveBar = (...moreButtons) => html`
  <div class="savebar">
    <span class="small">You have unsaved changes</span>
    ${moreButtons}
    <button class="main">Save</button>
  </div>
`;

/** What deletes something, apart from the rest of the settings. */
export const dangerZone = (...entries) => html`
  <section class="card danger">
    ${entries.map(
      ({ title, note, button, run }) => html`
        <div class="field">
          <strong>${title}</strong>
          <p class="small">${note}</p>
          <div class="control">
            <button type="button" class="bad" onclick=${action(run)}>${button}</button>
          </div>
        </div>
      `,
    )}
  </section>
`;

/** What a test of the connections found. */
export const connectionResults = (results) => html`
  <div role="status">
    ${card(
      { title: "Connections", isFlush: true },
      table(
        ["Service", "Result", "Details"],
        results.map(
          (result) => html`
            <tr>
              <td>${result.name}</td>
              <td>${connectionStatus(result.ok)}</td>
              <td class="wrap">${result.message}</td>
            </tr>
          `,
        ),
      ),
    )}
  </div>
`;

function connectionStatus(ok) {
  if (ok === null) return status("", "Off");
  return ok ? status("pass", "Works") : status("fail", "Failed");
}

/** Where the results of a test go. It stays findable after the page was read again. */
export const testOutput = () => html`<div id="checks"></div>`;
export const getTestOutput = () => document.querySelector("#checks");
