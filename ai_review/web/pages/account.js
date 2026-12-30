// The person's own account.
import { api } from "../app/api.js";
import { isAdmin, state } from "../app/state.js";
import { labelled } from "../components/basics.js";
import { action, toast } from "../lib/dialogs.js";
import { html } from "../lib/dom.js";

export async function accountPage() {
  const current = html`<input type="password" autocomplete="current-password" required />`;
  const wanted = html`
    <input type="password" autocomplete="new-password" minlength="10" required />
  `;
  const change = action(async (event) => {
    const form = event.target;
    await api.post("/password", { old: current.value, new: wanted.value });
    toast("Password changed. Other sessions are signed out.");
    form.reset();
  });
  const role = isAdmin() ? "administrator" : "viewer";
  return html`
    <p class="intro">Signed in as ${state.user.name}, ${role}.</p>
    <form class="card stack" onsubmit=${change}>
      <h2>Change your password</h2>
      <div class="cols">
        ${labelled("Current password", current)}
        ${labelled("New password, 10 characters or more", wanted)}
      </div>
      <p><button>Change password</button></p>
    </form>
  `;
}
