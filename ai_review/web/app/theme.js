// Light, dark, or what the computer uses.
import { recall, remember } from "../lib/storage.js";

export const THEMES = [
  { value: "", title: "Same as the computer", icon: "screen" },
  { value: "light", title: "Light", icon: "sun" },
  { value: "dark", title: "Dark", icon: "moon" },
];

let onChange = () => {};

/** Sets what to draw again after a change of the theme. */
export const whenThemeChanges = (callback) => (onChange = callback);

export const getTheme = () => recall("theme") || "";

export function setTheme(theme) {
  remember("theme", theme);
  applyTheme();
  onChange();
}

/** The colours are in styles/tokens.css, which looks at this attribute. */
export function applyTheme() {
  const theme = getTheme();
  if (theme) document.documentElement.dataset.theme = theme;
  else delete document.documentElement.dataset.theme;
}
