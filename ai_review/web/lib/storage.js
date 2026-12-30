// Small choices this browser remembers, such as the theme.
const PREFIX = "ai-review:";

export const recall = (name) => localStorage.getItem(PREFIX + name);
export const remember = (name, value) => localStorage.setItem(PREFIX + name, value);
