// Summaries of a web page, shown by changing the page. The page is a list of blocks, the innermost
// headings, paragraphs, list items and so on that have text, in its `main` or `article` if it has
// one. A level of a summary hides blocks and adds elements copied from the page's own, without
// their children, so that its styles apply: a shortened block is a copy of it with the new text,
// and bullets are a copy of the page's list. Nothing of the page is removed, since a page that
// renders with React can break when its nodes go; showing the page again removes only what was
// added. A summary is shown only on the blocks it was made from, found again exactly.

import type { Block, Level, Section } from "./messages";
import { textNodes } from "./site";
import { ADDED, HIDDEN, isPageText, standIns } from "./web";

const BLOCK = "h1, h2, h3, h4, h5, h6, p, li, blockquote, pre, td, th, dt, dd, figcaption";

/** The part of the page that holds its content: its one `main` or `article`, or else its body. */
function root(): Element {
  for (const tag of ["main", "article"]) {
    const found = document.querySelectorAll(tag);
    if (found.length === 1 && found[0]) return found[0];
  }
  return document.body;
}

function textOf(element: Element): string {
  return textNodes(element, (n) => isPageText(n) && !n.parentElement?.closest("threads-mark"))
    .map((n) => n.data)
    .join(" ")
    .replace(/\s+/g, " ")
    .trim();
}

/** The page's blocks, with their elements, as the page is without a summary. */
function blockElements(): { block: Block; element: Element }[] {
  const found = [...root().querySelectorAll(BLOCK)].filter(
    (e) =>
      e.checkVisibility() &&
      textOf(e) &&
      ![...e.querySelectorAll(BLOCK)].some((inner) => textOf(inner)),
  );
  return found.map((element, i) => ({
    element,
    block: { id: `b${i + 1}`, tag: element.localName, text: textOf(element) },
  }));
}

/** The page's blocks, for an agent to summarize. */
export function blocks(): Block[] {
  restore();
  return blockElements().map((b) => b.block);
}

/** Show level `level` of a summary made from `made`, or, for 0, the page itself. */
export function show(made: Block[], levels: Level[], level: number): void {
  restore();
  if (level === 0) return;
  const now = blockElements();
  if (JSON.stringify(now.map((b) => b.block)) !== JSON.stringify(made)) {
    throw new Error(
      "The page has changed since it was summarized: reload it to summarize it again",
    );
  }
  const byId = new Map(now.map((b) => [b.block.id, b.element]));
  const element = (id: string) => byId.get(id) as Element;
  const shown = levels[level - 1];
  if (!shown) throw new Error(`The summary has no level ${level}`);
  if ("prose" in shown) {
    for (const [id, text] of Object.entries(shown.prose)) {
      const original = element(id);
      original.setAttribute(HIDDEN, "");
      if (text === null) continue;
      const copy = copyOf(original);
      copy.textContent = text;
      original.after(copy);
      standIns.set(original, copy);
    }
  } else {
    for (const e of byId.values()) e.setAttribute(HIDDEN, "");
    for (const section of shown.sections) showSection(section, element);
  }
}

function showSection(section: Section, element: (id: string) => Element): void {
  let heading: Element;
  if (typeof section.heading === "string") {
    heading = element(section.heading);
    heading.removeAttribute(HIDDEN);
  } else {
    // A heading the agent wrote looks like the page's own section headings.
    const like = root().querySelector(`h2:not([${ADDED}])`);
    heading = like ? copyOf(like) : added("h2");
    heading.textContent = section.heading.text;
    element(section.heading.before).before(heading);
  }
  if (section.bullets.length === 0) return;
  const pageList = root().querySelector(`ul:not([${ADDED}])`);
  const pageItem = pageList?.querySelector("li");
  const list = pageList ? copyOf(pageList) : added("ul");
  for (const bullet of section.bullets) {
    const item = pageItem ? copyOf(pageItem) : added("li");
    item.textContent = bullet.text;
    list.append(item);
    for (const id of bullet.blocks) standIns.set(element(id), item);
  }
  heading.after(list);
}

/** The page as it is without a summary. */
export function restore(): void {
  for (const e of document.querySelectorAll(`[${ADDED}]`)) e.remove();
  for (const e of document.querySelectorAll(`[${HIDDEN}]`)) e.removeAttribute(HIDDEN);
  standIns.clear();
}

/** A copy of an element without its children or id, marked as the summary's. */
function copyOf(element: Element): Element {
  const copy = element.cloneNode(false) as Element;
  copy.removeAttribute("id");
  copy.removeAttribute(HIDDEN);
  copy.setAttribute(ADDED, "");
  return copy;
}

function added(tag: string): Element {
  const e = document.createElement(tag);
  e.setAttribute(ADDED, "");
  return e;
}
