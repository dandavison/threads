// GitHub issue pages: a part of the page is the title, or a block of a post, the issue's
// description or a comment. A post's blocks are found by the same rule, in the same order, as
// `blocks` in src/threads/github/blocks.py finds them in its Markdown, and a block's anchor is its
// post and index, with its text to check that it is the block the native host means.
//
// The owner's chrome-etc extension changes these pages: it folds comments, which clips their
// blocks out of view, and draws d2 code blocks as diagrams, hiding the code block and showing the
// diagram in its place.

import { type Site, similar, text, textNodes } from "./site";

const TITLE = '[data-testid="issue-title"]';
const BODY = '[data-testid="markdown-body"]';
const ISSUE = '[data-testid="issue-body-viewer"]';
const COMMENT = '[data-testid^="comment-viewer-outer-box-"]';
const BLOCKS = "p, h1, h2, h3, h4, h5, h6, pre, tr, li";

/** A list item is a block only if it has no paragraphs: otherwise they are its blocks. */
function isBlock(element: Element): boolean {
  return (
    element.matches(BLOCKS) && !(element.tagName === "LI" && element.querySelector(":scope > p"))
  );
}

function blocksOf(body: Element): Element[] {
  return [...body.querySelectorAll(BLOCKS)].filter(isBlock);
}

/** The block `node` is in, within `body`. */
function blockOf(node: Node, body: Element): Element | null {
  for (
    let e = node instanceof Element ? node : node.parentElement;
    e && e !== body;
    e = e.parentElement
  ) {
    if (isBlock(e)) return e;
  }
  return null;
}

/** The post a body is of: "issue", or the comment's id. */
function postOf(body: Element): string | null {
  if (body.closest(ISSUE)) return "issue";
  const header = body.closest(COMMENT)?.querySelector('[id^="issuecomment-"]');
  return header ? header.id.slice("issuecomment-".length) : null;
}

function bodyOf(post: string): Element | null {
  if (post === "issue") return document.querySelector(`${ISSUE} ${BODY}`);
  const header = document.getElementById(`issuecomment-${post}`);
  return header?.closest(COMMENT)?.querySelector(BODY) ?? null;
}

export const github: Site = {
  partAt(target) {
    const title = target.closest(TITLE);
    if (title)
      return { anchor: { post: "title", index: 0, text: text(github, title) }, element: title };
    const body = target.closest(BODY);
    const post = body && postOf(body);
    const block = body && blockOf(target, body);
    if (!body || !post || !block) return null;
    const index = blocksOf(body).indexOf(block);
    return index === -1
      ? null
      : { anchor: { post, index, text: text(github, block) }, element: block };
  },

  find(anchor) {
    const { post, index, text: expected } = anchor;
    if (typeof post !== "string" || typeof index !== "number" || typeof expected !== "string") {
      return null;
    }
    const body = post === "title" ? null : bodyOf(post);
    const element =
      post === "title" ? document.querySelector(TITLE) : body && blocksOf(body)[index];
    return element && similar(text(github, element), expected) ? element : null;
  },

  ownText(element) {
    if (element.matches(TITLE)) return textNodes(element, () => true);
    const body = element.closest(BODY);
    return body ? textNodes(element, (n) => blockOf(n, body) === element) : [];
  },

  shown(element) {
    // A d2 code block that chrome-etc has hidden is shown as the diagram in its place, in the
    // nearest element of the post that is shown.
    for (let e: Element | null = element; e; e = e.parentElement) {
      if (e.checkVisibility()) return e;
      if (e.matches(BODY)) return null;
    }
    return null;
  },
};
