// What the team taught the reviewer.
import { api } from "../app/api.js";
import { refresh } from "../app/router.js";
import { isAdmin } from "../app/state.js";
import { labelled, textButton } from "../components/basics.js";
import { calmLine, card } from "../components/layout.js";
import { table } from "../components/table.js";
import { action, toast } from "../lib/dialogs.js";
import { html } from "../lib/dom.js";
import { capitalize } from "../lib/format.js";
import { inlineMarkdown } from "../lib/markdown.js";

export async function preferencesPage({ projectId }) {
  const [preferences, noise] = await Promise.all([
    api.get(`/projects/${projectId}/learnings`),
    api.get(`/projects/${projectId}/noise`),
  ]);
  const isAgreed = ({ kind }) => kind === "agreed";
  return [
    html`<p class="intro">What the team taught the reviewer, in comments or here.</p>`,
    noise.rules.length > 0 && noisyRulesCard(projectId, noise.rules),
    isAdmin() && teachForm(projectId),
    card(
      { title: "Preferences", isFlush: true },
      preferenceTable(preferences.filter((one) => !isAgreed(one))),
    ),
    card(
      {
        title: "Comments the team agreed with",
        note: 'Filled when a team member replies "agreed" or likes a comment. Later reviews look for the same kinds of problems. The newest 40 are used.',
        isFlush: true,
      },
      preferenceTable(preferences.filter(isAgreed)),
    ),
  ];
}

function preferenceTable(preferences) {
  if (!preferences.length) return calmLine("None yet.");
  return table(["Preference", "Silences", "By", ""], preferences.map(preferenceRow));
}

function preferenceRow({ id, text, rule, path_glob: paths, author }) {
  const remove = action(async () => {
    await api.delete(`/learnings/${id}`);
    await refresh();
  });
  return html`
    <tr>
      <td class="wrap">${text}</td>
      <td class="wrap">${rule && html`<code>${rule}</code>`}${paths && ` in ${paths}`}</td>
      <td>${author}</td>
      <td>${isAdmin() && textButton("Remove", remove)}</td>
    </tr>
  `;
}

// ---- rules the team mostly dismisses -----------------------------------------------------------

const noisyRulesCard = (projectId, rules) =>
  card(
    {
      title: "Rules to silence?",
      note: "The team dismissed at least four in five findings of these rules in the last 90 days. If you keep one, only later dismissals count again.",
      isFlush: true,
    },
    table(
      ["Rule", "Dismissed", "Latest one", ""],
      rules.map(
        (rule) => html`
          <tr>
            <td class="wrap">
              <code>${rule.rule}</code>
              <div class="small">${capitalize(rule.severity)}</div>
            </td>
            <td class="nowrap">${rule.dismissed} of ${rule.decided}</td>
            <td class="wrap">
              ${inlineMarkdown(rule.example)}
              ${rule.where && html`<div class="small">${rule.where}</div>`}
            </td>
            <td>${isAdmin() && silenceOrKeep(projectId, rule.rule)}</td>
          </tr>
        `,
      ),
    ),
  );

function silenceOrKeep(projectId, rule) {
  const decide = (silence) =>
    action(async () => {
      await api.post(`/projects/${projectId}/noise`, { rule, silence });
      await refresh();
      toast(silence ? "Silenced." : "Kept.");
    });
  return html`
    <div class="bar row">
      ${textButton("Silence", decide(true), { label: `Silence ${rule}` })}
      ${textButton("Keep", decide(false), { label: `Keep ${rule}` })}
    </div>
  `;
}

function teachForm(projectId) {
  const text = html`<input required />`;
  const rule = html`<input placeholder="cppcheck/variableScope" />`;
  const paths = html`<input placeholder="drivers/*" />`;
  const add = action(async () => {
    await api.post(`/projects/${projectId}/learnings`, {
      text: text.value,
      rule: rule.value,
      path_glob: paths.value,
    });
    await refresh();
  });
  return html`
    <form class="card stack" onsubmit=${add}>
      <h2>Teach the reviewer</h2>
      <div class="cols three">
        ${labelled("Preference, in plain words", text)}
        ${labelled("Rule to silence (optional, tool/rule)", rule)}
        ${labelled("Only for these paths (optional)", paths)}
      </div>
      <p><button class="main">Add</button></p>
    </form>
  `;
}
