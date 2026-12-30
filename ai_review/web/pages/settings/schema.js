// Reads the JSON schema that the server sends for its settings.

export function readSchema(root) {
  /** Follows a "$ref" to the definition it names. */
  const resolve = (definition) => {
    if (!definition?.$ref) return definition;
    const name = definition.$ref.split("/").pop();
    return { ...root.$defs[name], ...definition };
  };
  const section = (name) => resolve(root.properties[name]);

  /** The definition of a field, by a path such as "review.effort" or "custom". */
  const field = (path) => {
    const [first, second] = path.split(".");
    return resolve(second ? section(first).properties[second] : root.properties[first]);
  };

  /** The names of the fields that each entry of a list has. */
  const entryFields = (definition) => Object.keys(resolve(definition.items).properties);

  return { section, field, entryFields, fieldNames: Object.keys(root.properties) };
}
