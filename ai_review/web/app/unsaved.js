// Knows if a form holds typed text that is not saved. Forms with `data-guard` are watched.

let hasChanges = false;

export const hasUnsavedChanges = () => hasChanges;

/** Call it after saving, or when the person agreed to lose the changes. */
export const forgetChanges = () => (hasChanges = false);

export function watchForms(container) {
  container.addEventListener("input", (event) => {
    const form = event.target.closest("[data-guard]");
    if (!form) return;
    hasChanges = true;
    form.classList.add("dirty"); // shows the bar with the Save button
  });
  addEventListener("beforeunload", (event) => {
    if (hasChanges) event.preventDefault(); // the browser asks before it closes the page
  });
}
