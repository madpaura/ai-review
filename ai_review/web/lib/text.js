// Searching and reading typed text.

const words = (text) => text.toLowerCase().split(/\s+/).filter(Boolean);

/** True if `text` holds every word of `query`, in any order. An empty query matches everything. */
export function matches(query, text) {
  const inText = text.toLowerCase();
  return words(query).every((word) => inText.includes(word));
}

/** The lines of a text box, trimmed, without empty ones. */
export const linesOf = (text) =>
  text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);

/** Puts items under the key that `keyOf` gives, in the order the keys first appear. */
export function groupBy(items, keyOf) {
  const groups = new Map();
  for (const item of items) {
    const key = keyOf(item);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(item);
  }
  return groups;
}
