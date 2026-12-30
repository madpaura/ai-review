// A drop-down list for one convention: follow what was found, one of the usual values, a value of
// one's own, or do not check it.
import { select } from "../../../components/basics.js";
import { html } from "../../../lib/dom.js";

const FOLLOW = "";
const OWN = "own";
const DO_NOT_CHECK = "off";

/**
 * `own` is `{ text, node, focus, read }` for a value of one's own, if there can be one.
 * Gives `{ node, isOff, isOwn, read }`, where `read` gives "" unless a value is chosen.
 */
export function styleChoice({ label, value, isOff, options, own, hasLearned }) {
  const list = select(
    [
      { value: FOLLOW, text: hasLearned ? "Follow what was found" : "Not set" },
      ...options,
      ...(own ? [{ value: OWN, text: own.text }] : []),
      { value: DO_NOT_CHECK, text: "Do not check" },
    ],
    startValue({ value, isOff, options }),
    { "aria-label": label },
  );
  const isOwn = () => list.value === OWN;

  const showOwn = () => own?.node && (own.node.hidden = !isOwn());
  showOwn();
  list.addEventListener("change", () => {
    showOwn();
    if (isOwn()) own.focus();
  });

  return {
    node: html`<div class="choose">${list}${own?.node}</div>`,
    isOwn,
    isOff: () => list.value === DO_NOT_CHECK,
    read: () => {
      if (isOwn()) return own.read();
      return list.value === DO_NOT_CHECK ? "" : list.value;
    },
  };
}

function startValue({ value, isOff, options }) {
  if (isOff) return DO_NOT_CHECK;
  if (!value) return FOLLOW;
  const isUsual = options.some((option) => option.value === String(value));
  return isUsual ? value : OWN;
}
