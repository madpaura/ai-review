// The fields of one settings page, each with a note where its value comes from.
import { textButton } from "../../components/basics.js";
import { html } from "../../lib/dom.js";
import { schemaField } from "./schema-field.js";

/** Reads the value at a path such as "review.effort". */
const valueAt = (settings, path) => path.split(".").reduce((value, name) => value[name], settings);

/**
 * Gives `{ nodes, read }` for these paths. `read` gives the settings as the server stores them,
 * such as `{ review: { effort: "high" } }`.
 */
export function schemaFields(context, paths) {
  const { owner } = context;
  const fields = new Map(
    paths
      .filter((path) => !owner.not_here?.includes(path))
      .map((path) => [path, makeField(context, path, valueAt(owner.settings, path))]),
  );

  for (const [path, field] of fields) {
    const useGroupValue = () => {
      const replacement = makeField(context, path, context.groupValues[path]);
      replacement.node.append(originNote(`From ${context.groupName}, once you save.`));
      fields.get(path).node.replaceWith(replacement.node);
      fields.set(path, replacement);
    };
    field.node.append(...describeOrigin(context, path, useGroupValue));
  }

  const read = () => {
    const settings = {};
    for (const [path, field] of fields) {
      const [section, name] = path.split(".");
      if (name) (settings[section] ??= {})[name] = field.read();
      else settings[section] = field.read();
    }
    return settings;
  };
  return { nodes: [...fields.values()].map(({ node }) => node), read };
}

const makeField = ({ schema }, path, value) =>
  schemaField(path.split(".").at(-1), schema.field(path), value, schema);

const originNote = (...content) => html`<p class="small origin">${content}</p>`;

/** Says if a value is the owner's own or the group's, where that can differ. */
function describeOrigin({ owner, isGroup, groupValues, groupName }, path, useGroupValue) {
  const isOwn = owner.own.includes(path);
  if (isGroup) return isOwn ? [originNote("Set for this group.")] : [];
  if (!(path in groupValues)) return [];
  if (!isOwn) {
    return [originNote(`From ${groupName}. Change it to set it for this project alone.`)];
  }
  return [
    originNote(
      `Set for this project. ${groupName} has another value. `,
      textButton("Use the group's value", useGroupValue, { isSmall: true }),
    ),
  ];
}
