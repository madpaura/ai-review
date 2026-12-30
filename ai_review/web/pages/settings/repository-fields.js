// The clone address and the token. The server works out the host and the repository from the address.
import { field, secretField } from "../../components/form.js";
import { html } from "../../lib/dom.js";

const RIGHTS = {
  github: "GitHub: Contents read. Pull requests, Issues and Commit statuses read and write.",
  bitbucket_cloud:
    "Bitbucket Cloud: a repository access token with Repositories read and Pull requests write. For an Atlassian account token, enter email:token.",
  bitbucket_dc: "Bitbucket Data Center: an HTTP access token with repository write.",
};

/** Without a project the fields are empty, for a new one. */
export function repositoryFields({ provider, clone_url: cloneUrl = "", secrets = {} } = {}) {
  const url = html`
    <input
      value=${cloneUrl}
      required
      placeholder="https://github.com/owner/repository.git"
      autocomplete="off"
      spellcheck="false"
    />
  `;
  const token = secretField("Token", { isSaved: secrets.token });
  const usesApp = secrets.app_id && !secrets.token;
  const rights = provider ? [RIGHTS[provider]] : Object.values(RIGHTS);

  const node = html`
    <div class="fields">
      ${field(
        "Clone URL",
        url,
        "The HTTPS address from the repository's Clone button. It works for GitHub, GitHub Enterprise, Bitbucket Cloud and Bitbucket Data Center.",
      )}
      ${token.node}
      ${
        usesApp &&
        html`
          <p class="small wide">
            This project signs in with a GitHub App now. A token saved here replaces it.
          </p>
        `
      }
      <div class="small wide">
        Rights the token needs:
        <ul>${rights.map((text) => html`<li>${text}</li>`)}</ul>
      </div>
    </div>
  `;

  const read = () => {
    const typed = token.read();
    return {
      clone_url: url.value.trim(),
      secrets: typed === "" ? {} : { token: typed?.trim() ?? null },
    };
  };
  return { node, read };
}
