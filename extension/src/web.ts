// Any other web page: a part of the page is an element, found again by its text, with the text
// before and after it, which must pick out one place on the page; or an image, found again by its
// URL, which must be that of one image on the page. Its anchor also has a CSS selector, and, when
// the person comments, what the page shows there, for the agent.

import type { Anchor } from "./messages";
import { type Site, textNodes } from "./site";

const MAX_QUOTE = 500;
const CONTEXT = 32;
const MAX_HTML = 2000;
const SKIP = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE"]);

/** Marks what a summary adds to the page (src/summary.ts), which is not part of the page. */
export const ADDED = "data-threads-summary";
/** Marks a block of the page that a summary hides; content.css hides it. */
export const HIDDEN = "data-threads-hidden";
/** What a summary shows in place of each block it hides, if anything. */
export const standIns = new Map<Element, Element>();

/** Whether a text node is the page's text: not a script's or style's, nor a summary's. */
export function isPageText(n: Text): boolean {
  const parent = n.parentElement;
  return !SKIP.has(parent?.tagName ?? "") && !parent?.closest(`[${ADDED}]`);
}

/** The page's text, as the text nodes it is made of, with where each starts in it. */
type PageText = { text: string; nodes: Text[]; starts: number[] };

function pageText(): PageText {
  const nodes = textNodes(document.body, isPageText);
  const starts: number[] = [];
  let text = "";
  for (const n of nodes) {
    starts.push(text.length);
    text += n.data;
  }
  return { text, nodes, starts };
}

/** An element with text: the one at `target`, or the nearest around it. */
function textElement(target: Element): Element | null {
  for (let e: Element | null = target; e && e !== document.body; e = e.parentElement) {
    if (e.textContent?.trim()) return e;
  }
  return null;
}

/** Where in the page's text an element's text starts and ends. */
function offsets(page: PageText, element: Element): [number, number] | null {
  const inside = page.nodes.flatMap((n, i) => (element.contains(n) ? [i] : []));
  const first = inside[0];
  const last = inside.at(-1);
  if (first === undefined || last === undefined) return null;
  const start = page.starts[first] ?? 0;
  const end = (page.starts[last] ?? 0) + (page.nodes[last]?.data.length ?? 0);
  return [start, Math.min(end, start + MAX_QUOTE)];
}

function anchorOf(element: Element): Record<string, unknown> {
  const page = pageText();
  const [start, end] = offsets(page, element) ?? [0, 0];
  return {
    quote: {
      exact: page.text.slice(start, end),
      prefix: page.text.slice(Math.max(0, start - CONTEXT), start),
      suffix: page.text.slice(end, end + CONTEXT),
    },
    selector: cssPath(element),
  };
}

/**
 * Where the quote is in the page's text: its one occurrence, or the one occurrence with the text
 * before and after it. Null if there is none, or more than one: never a guess.
 */
function locate(text: string, quote: { exact: string; prefix: string; suffix: string }) {
  if (!quote.exact) return null;
  const at: number[] = [];
  for (let i = text.indexOf(quote.exact); i !== -1; i = text.indexOf(quote.exact, i + 1))
    at.push(i);
  if (at.length === 1) return at[0] as number;
  const inContext = at.filter(
    (i) =>
      text.slice(i - quote.prefix.length, i) === quote.prefix &&
      text.slice(i + quote.exact.length, i + quote.exact.length + quote.suffix.length) ===
        quote.suffix,
  );
  return inContext.length === 1 ? (inContext[0] as number) : null;
}

function rangeAt(page: PageText, start: number, end: number): Range | null {
  const range = document.createRange();
  let started = false;
  for (const [i, n] of page.nodes.entries()) {
    const s = page.starts[i] ?? 0;
    const e = s + n.data.length;
    if (!started && start < e) {
      range.setStart(n, start - s);
      started = true;
    }
    if (started && end <= e) {
      range.setEnd(n, end - s);
      return range;
    }
  }
  return null;
}

/** The images on the page at a URL. */
function imagesAt(src: string): HTMLImageElement[] {
  return [...document.images].filter((img) => img.src === src);
}

export const web: Site = {
  partAt(target) {
    // A summary's text has no place in the page's file to put a thread on.
    if (target.closest(`[${ADDED}]`)) return null;
    // An image is a part by itself: it has no text to be found by.
    if (target instanceof HTMLImageElement && target.src) {
      return { element: target, anchor: { image: target.src, selector: cssPath(target) } };
    }
    const element = textElement(target);
    if (!element) return null;
    // The anchor reads the whole page's text, so it is made only when it is needed.
    return {
      element,
      get anchor() {
        return anchorOf(element);
      },
    };
  },

  find(anchor) {
    if (typeof anchor.image === "string") {
      const found = imagesAt(anchor.image);
      return found.length === 1 ? (found[0] as HTMLImageElement) : null;
    }
    const quote = anchor.quote as { exact: string; prefix: string; suffix: string } | undefined;
    if (!quote) return null;
    const page = pageText();
    const start = locate(page.text, quote);
    if (start === null) return null;
    const range = rangeAt(page, start, start + quote.exact.length);
    const container = range?.commonAncestorContainer;
    return container instanceof Element ? container : (container?.parentElement ?? null);
  },

  ownText(element) {
    return textNodes(element, isPageText);
  },

  shown(element) {
    // A part a summary hides is beside what the summary shows in its place.
    const hidden = element.closest(`[${HIDDEN}]`);
    const shown = hidden ? standIns.get(hidden) : element;
    return shown?.checkVisibility() ? shown : null;
  },
};

/** What the page shows at a part, for the agent. */
export function contextOf(element: Element, selected: string | null): Record<string, unknown> {
  const ancestors: string[] = [];
  for (let e: Element | null = element; e && e !== document.body; e = e.parentElement) {
    ancestors.push(describe(e));
  }
  const html = element.outerHTML;
  const context: Record<string, unknown> = {
    title: document.title,
    selection: selected,
    ancestors,
    html: html.length > MAX_HTML ? `${html.slice(0, MAX_HTML)}…` : html,
  };
  // The image as the page shows it; the side panel downloads it.
  if (element instanceof HTMLImageElement) {
    context.alt = element.alt;
    context.image = { url: element.currentSrc || element.src };
  }
  return context;
}

/**
 * A comment's anchor, with the image it is on, if any, downloaded for the native host to save for
 * the agent. The side panel downloads it: as an extension page with access to every site, it can
 * fetch an image from any site, with the person's cookies.
 */
export async function withImage(anchor: Anchor): Promise<Anchor> {
  const context = anchor.context as { image?: { url: string } } | undefined;
  const url = context?.image?.url;
  if (!url) return anchor;
  let response: Response;
  try {
    response = await fetch(url);
  } catch (e) {
    throw new Error(`Couldn't download the image at ${url}: ${e}`);
  }
  if (!response.ok) throw new Error(`Couldn't download the image at ${url}: ${response.status}`);
  const bytes = new Uint8Array(await response.arrayBuffer());
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  }
  const type = (response.headers.get("content-type") ?? "").split(";")[0]?.trim();
  return { ...anchor, context: { ...context, image: { url, type, data: btoa(binary) } } };
}

/** For example div#c123.comment[data-id="1"]. */
function describe(element: Element): string {
  let s = element.tagName.toLowerCase();
  if (element.id) s += `#${element.id}`;
  for (const c of element.classList) s += `.${c}`;
  for (const { name, value } of element.attributes) {
    if (name.startsWith("data-") || name === "href" || name === "role") {
      s += `[${name}=${JSON.stringify(value.slice(0, 100))}]`;
    }
  }
  return s;
}

function cssPath(element: Element): string {
  const parts: string[] = [];
  for (let e: Element | null = element; e && e !== document.documentElement; e = e.parentElement) {
    if (e.id && document.querySelectorAll(`#${CSS.escape(e.id)}`).length === 1) {
      parts.unshift(`#${CSS.escape(e.id)}`);
      break;
    }
    const tag = e.tagName.toLowerCase();
    const same = [...(e.parentElement?.children ?? [])].filter((s) => s.tagName === e.tagName);
    parts.unshift(same.length > 1 ? `${tag}:nth-of-type(${same.indexOf(e) + 1})` : tag);
  }
  return parts.join(" > ");
}
