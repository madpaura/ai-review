// "Git repo": where the code is, and the login for it.
import { repositoryFields } from "./repository-fields.js";
import { sectionForm } from "./section-form.js";

export function repositorySection(context) {
  const { node, read } = repositoryFields(context.owner);
  return sectionForm(context, {
    note: "The token is stored encrypted and never shown again. If you change to another server, enter a token for it too.",
    content: node,
    read,
    testName: "code",
  });
}
