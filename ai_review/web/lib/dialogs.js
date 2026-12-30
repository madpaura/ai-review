// Short messages, questions, and running an action from a button.
import { html } from "./dom.js";
import { icon } from "./icons.js";

let toastTimer;

/** A message in the corner that goes away by itself. */
export function toast(text, { isError = false } = {}) {
  const box = document.querySelector("#toast");
  box.replaceChildren(icon(isError ? "warn" : "check"), html`<span>${text}</span>`);
  box.className = isError ? "on bad" : "on";
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (box.className = ""), isError ? 7000 : 4000);
}

export const showError = (error) => toast(error.message, { isError: true });

/**
 * Makes an event handler out of `run`, for a click or a form. While it runs, its button cannot be
 * pressed again. If it fails, the person sees why.
 */
export const action = (run) => async (event) => {
  event.preventDefault();
  const isButton = event.currentTarget?.tagName === "BUTTON";
  const button = event.submitter || (isButton ? event.currentTarget : null);
  if (button?.disabled) return;
  setBusy(button, true);
  try {
    await run(event);
  } catch (error) {
    showError(error);
  } finally {
    setBusy(button, false);
  }
};

function setBusy(button, isBusy) {
  if (!button) return;
  button.disabled = isBusy;
  button.classList.toggle("busy", isBusy);
}

/** Opens `content` in a dialog. `onclose` gets the value of the button that closed it. */
export function openDialog(content, { className = "box", label, onclose = () => {} } = {}) {
  const before = document.activeElement;
  const dialog = html`<dialog class=${className} aria-label=${label}>${content}</dialog>`;
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) dialog.close(""); // a click beside the box
  });
  dialog.addEventListener("close", () => {
    dialog.remove();
    setTimeout(() => before?.isConnected && before.focus({ preventScroll: true }));
    onclose(dialog.returnValue);
  });
  document.body.append(dialog);
  dialog.showModal();
  return dialog;
}

export const isDialogOpen = () => document.querySelector("dialog[open]") !== null;

/**
 * Asks before something happens, and resolves to true or false.
 * `details` is one paragraph or a list of them. `button` names the action, such as "Delete".
 */
export function confirm({ question, details = [], button, isDanger = false }) {
  return new Promise((resolve) => {
    const yes = html`
      <button value="yes" class=${isDanger ? "main bad" : "main"}>${button}</button>
    `;
    openDialog(
      html`
        <form method="dialog">
          <h2>${question}</h2>
          ${[details].flat().map((paragraph) => paragraph && html`<p>${paragraph}</p>`)}
          <div class="bar end"><button value="">Go back</button>${yes}</div>
        </form>
      `,
      { onclose: (answer) => resolve(answer === "yes") },
    );
    yes.focus();
  });
}

/** Asks for one value, and resolves to it, or to null if the person goes back. */
export function askFor({ title, label, button, input: inputProps }) {
  return new Promise((resolve) => {
    const input = html`<input required ...${inputProps} />`;
    const dialog = openDialog(
      html`
        <form method="dialog">
          <h2>${title}</h2>
          <label class="labelled"><span>${label}</span>${input}</label>
          <div class="bar end">
            <button type="button" onclick=${() => dialog.close("")}>Go back</button>
            <button value="yes" class="main">${button}</button>
          </div>
        </form>
      `,
      { onclose: (answer) => resolve(answer === "yes" ? input.value.trim() : null) },
    );
    input.focus();
  });
}

export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    copyThroughSelection(text);
  }
  toast("Copied.");
}

// Browsers offer the clipboard only over HTTPS. Many servers inside a company do not have it.
function copyThroughSelection(text) {
  const box = html`<textarea class="off-screen" value=${text}></textarea>`;
  (document.querySelector("dialog[open]") || document.body).append(box);
  box.select();
  document.execCommand("copy");
  box.remove();
}
