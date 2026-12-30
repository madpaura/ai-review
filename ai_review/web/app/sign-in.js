// The page before anything else.
import { labelled } from "../components/basics.js";
import { logo } from "../components/logo.js";
import { action } from "../lib/dialogs.js";
import { fill, html } from "../lib/dom.js";
import { api } from "./api.js";
import { refresh } from "./router.js";
import { state } from "./state.js";

export function showSignIn() {
  state.user = null;
  document.querySelector("#top").hidden = true;
  document.querySelector("#side").hidden = true;
  document.body.className = "out";
  document.title = "Sign in - ai-review";

  const name = html`<input autocomplete="username" required />`;
  const password = html`<input type="password" autocomplete="current-password" required />`;
  const problem = html`<p class="wrong" role="alert"></p>`;

  const signIn = action(async () => {
    problem.textContent = "";
    try {
      state.user = await api.post("/login", { name: name.value, password: password.value });
    } catch (error) {
      problem.textContent = error.message;
      password.select();
      return;
    }
    await refresh();
  });

  fill(
    document.querySelector("#main"),
    html`
      <div class="login">
        ${logo()}
        <h1>Sign in to ai-review</h1>
        <form onsubmit=${signIn}>
          ${labelled("Name", name)}
          ${labelled("Password", password)}
          ${problem}
          <button class="main big">Sign in</button>
        </form>
      </div>
    `,
  );
  name.focus();
}

export const signOut = action(async () => {
  await api.post("/logout");
  showSignIn();
});
