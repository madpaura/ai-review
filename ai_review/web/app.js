// Starts the dashboard. README.md in this folder says where everything is.
import { api, whenSignedOut } from "./app/api.js";
import { drawHeader } from "./app/header.js";
import { refresh, startRouter } from "./app/router.js";
import { routes } from "./app/routes.js";
import { listenToKeys } from "./app/shortcuts.js";
import { drawSidebar, isMenuOpen, toggleMenu } from "./app/sidebar.js";
import { showSignIn } from "./app/sign-in.js";
import { state } from "./app/state.js";
import { applyTheme, whenThemeChanges } from "./app/theme.js";
import { hideTip } from "./lib/charts.js";
import { showError } from "./lib/dialogs.js";

function drawFrame(place, { isNewPage }) {
  if (isNewPage) toggleMenu(false);
  drawHeader(place);
  drawSidebar(place);
  hideTip();
}

function closeMenu() {
  if (!isMenuOpen()) return;
  toggleMenu(false);
  document.querySelector("#menu").focus();
}

applyTheme();
whenThemeChanges(() => drawSidebar());
whenSignedOut(showSignIn);
listenToKeys({ closeMenu });
document.querySelector("#shade").addEventListener("click", () => toggleMenu(false));
startRouter({ routes, drawFrame });

try {
  state.user = await api.get("/me");
} catch (error) {
  // If nobody is signed in, the sign-in page is showing already.
  if (!document.body.classList.contains("out")) {
    showError(error);
    showSignIn();
  }
}
if (state.user) await refresh();
