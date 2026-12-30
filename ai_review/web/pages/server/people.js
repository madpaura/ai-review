// Who can sign in, and what they changed.
import { api } from "../../app/api.js";
import { refresh } from "../../app/router.js";
import { state } from "../../app/state.js";
import { labelled, select, textButton } from "../../components/basics.js";
import { card, foldedCard } from "../../components/layout.js";
import { avatar } from "../../components/names.js";
import { table } from "../../components/table.js";
import { action, confirm } from "../../lib/dialogs.js";
import { html } from "../../lib/dom.js";
import { capitalize, dateAndTime } from "../../lib/format.js";

const ROLES = [
  { value: "viewer", text: "Viewer" },
  { value: "admin", text: "Administrator" },
];

export async function peoplePage() {
  const [people, log] = await Promise.all([api.get("/users"), api.get("/audit")]);
  return [
    card({ title: "People", isFlush: true }, table(["Name", "Role", ""], people.map(personRow))),
    addPersonForm(),
    foldedCard("Audit log", table(["When", "Who", "What", "Where"], log.map(logRow))),
  ];
}

function personRow(person) {
  const isMe = person.name === state.user.name;
  const remove = action(async () => {
    const agreed = await confirm({
      question: `Remove ${person.name}?`,
      button: "Remove",
      isDanger: true,
    });
    if (!agreed) return;
    await api.delete(`/users/${person.id}`);
    await refresh();
  });
  return html`
    <tr>
      <td><span class="who">${avatar(person.name)}${person.name}</span></td>
      <td>${ROLES.find(({ value }) => value === person.role).text}</td>
      <td>${!isMe && textButton("Remove", remove)}</td>
    </tr>
  `;
}

function addPersonForm() {
  const name = html`<input required autocomplete="off" />`;
  const password = html`
    <input type="password" required minlength="10" autocomplete="new-password" />
  `;
  const role = select(ROLES, "viewer");
  const add = action(async () => {
    await api.post("/users", { name: name.value, password: password.value, role: role.value });
    await refresh();
  });
  return html`
    <form class="card stack" onsubmit=${add}>
      <h2>Add a person</h2>
      <div class="cols three">
        ${labelled("Name", name)}
        ${labelled("Password, 10 characters or more", password)}
        ${labelled("Role", role)}
      </div>
      <p><button class="main">Add person</button></p>
    </form>
  `;
}

const logRow = ({ at, actor, action: what, target }) => html`
  <tr>
    <td class="nowrap">${dateAndTime(at)}</td>
    <td>${actor}</td>
    <td>${capitalize(what)}</td>
    <td class="wrap">${target}</td>
  </tr>
`;
