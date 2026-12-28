// Shared helpers for anchoring and highlighting parts of a web page.

import type { Anchor } from "./messages";

export interface Site {
  /** The part of the page at `target` that threads can be on, if any, and its element. */
  partAt(target: Element): { anchor: Anchor; element: Element } | null;
  /** The element of the part of the page at `anchor`, or null if it isn't on the page. */
  find(anchor: Anchor): Element | null;
  /** The text nodes of a part of the page, without those of the parts inside it. */
  ownText(element: Element): Text[];
  /**
   * The element to place a part's thread beside: the part, or, if the page hides it but shows
   * something in its place, that. Null if the part isn't shown.
   */
  shown(element: Element): Element | null;
}

export function textNodes(root: Element, keep: (node: Text) => boolean): Text[] {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const nodes: Text[] = [];
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    if ((n as Text).data.trim() && keep(n as Text)) nodes.push(n as Text);
  }
  return nodes;
}

export function text(site: Site, element: Element): string {
  return site
    .ownText(element)
    .map((n) => n.data)
    .join(" ")
    .replace(/\s+/g, " ")
    .trim();
}

/** The range of the first occurrence of `quote` in the text of `nodes`, if any. */
export function findQuote(nodes: Text[], quote: string): Range | null {
  const text = nodes.map((n) => n.data).join("");
  const start = text.indexOf(quote);
  if (start === -1) return null;
  const range = document.createRange();
  let offset = 0;
  for (const node of nodes) {
    const end = offset + node.data.length;
    if (offset <= start && start < end) range.setStart(node, start - offset);
    if (offset < start + quote.length && start + quote.length <= end) {
      range.setEnd(node, start + quote.length - offset);
    }
    offset = end;
  }
  return range;
}
