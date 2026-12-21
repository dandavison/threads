// Alt-click a part of a web page, or press Alt-i with it selected or under the pointer, to start a
// thread on it. Highlights the text of each part that has a thread, and tells the side panel where
// each is as the page scrolls.

import { github } from "./github";
import {
  type Anchor,
  DRAFT,
  type FromContent,
  type PageInConversation,
  type Place,
  type ToContent,
} from "./messages";
import { notion } from "./notion";
import { findQuote, NOTION_HOSTS, type Site, text } from "./site";
import { blocks, show } from "./summary";
import { contextOf, web } from "./web";

/** The site of the page now: GitHub moves between pages without reloading. */
function site(): Site | null {
  if (NOTION_HOSTS.includes(location.hostname)) return notion;
  if (
    location.hostname === "github.com" &&
    /^\/[^/]+\/[^/]+\/issues\/\d+\/?$/.test(location.pathname)
  ) {
    return github;
  }
  return location.protocol === "https:" || location.protocol === "http:" ? web : null;
}

let anchors: { id: string; anchor: Anchor; quote: string | null }[] = [];
let active: string | null = null;
/** Each thread's part of the page, or null if it isn't on the page. */
const parts = new Map<string, Element | null>();
let href = location.href;

function send(message: FromContent): void {
  chrome.runtime.sendMessage(message);
}

function resolveAll(): void {
  const s = site();
  parts.clear();
  for (const { id, anchor } of anchors) parts.set(id, s?.find(anchor) ?? null);
  highlight();
  report();
}

/** The text of a part of the page to highlight: the words `quote`, if found, or all of it. */
function ranges(element: Element, quote: string | null = null): Range[] {
  const nodes = site()?.ownText(element) ?? [];
  const quoted = quote ? findQuote(nodes, quote) : null;
  if (quoted) return [quoted];
  return nodes.map((n) => {
    const range = document.createRange();
    range.selectNodeContents(n);
    return range;
  });
}

function quoteOf(id: string): string | null {
  return anchors.find((a) => a.id === id)?.quote ?? null;
}

function highlight(): void {
  const others = [...parts].flatMap(([id, e]) =>
    id !== active && e ? ranges(e, quoteOf(id)) : [],
  );
  const activePart = active ? parts.get(active) : null;
  CSS.highlights.set("threads", new Highlight(...others));
  CSS.highlights.set(
    "threads-active",
    new Highlight(...(active && activePart ? ranges(activePart, quoteOf(active)) : [])),
  );
}

/**
 * The top of a part of the page in the viewport, or null if it isn't shown: hidden, or clipped out
 * of view by an element around it that hides what overflows it, as a folded comment is.
 */
/**
 * Where a part of the page is, or null if it is hidden. An element around it that hides what
 * overflows it, as chrome-etc's folding of a comment does, may fold it out of view: it is then at
 * the top of what the fold shows. An element that scrolls doesn't hide anything: a part scrolled
 * out of view is where it is, off the screen, as Notion's page, which scrolls in an element, has
 * it.
 */
function placeOf(element: Element, quote: string | null): Place | null {
  const shown = site()?.shown(element);
  if (!shown) return null;
  const rect = (
    shown === element ? (ranges(element, quote)[0] ?? element) : shown
  ).getBoundingClientRect();
  if (!rect.width && !rect.height) return null;
  let { top, bottom, left, right } = rect;
  for (let e = shown.parentElement; e && e !== document.documentElement; e = e.parentElement) {
    const style = getComputedStyle(e);
    const hides = (overflow: string) => overflow === "hidden" || overflow === "clip";
    if (!hides(style.overflowX) && !hides(style.overflowY)) continue;
    const fold = e.getBoundingClientRect();
    top = Math.max(top, fold.top);
    bottom = Math.min(bottom, fold.bottom);
    left = Math.max(left, fold.left);
    right = Math.min(right, fold.right);
    if (bottom <= top || right <= left) return { top: fold.top, folded: true };
  }
  return { top: rect.top, folded: false };
}

function report(): void {
  if (anchors.length === 0) return;
  const positions: Record<string, Place | null> = {};
  for (const { id } of anchors) {
    const part = parts.get(id);
    positions[id] = part ? placeOf(part, quoteOf(id)) : null;
  }
  send({
    type: "positions",
    url: location.href,
    positions,
    viewportHeight: innerHeight,
    dpr: devicePixelRatio,
  });
}

let frame = 0;
function scheduleReport(): void {
  if (frame) return;
  frame = requestAnimationFrame(() => {
    frame = 0;
    report();
  });
}

chrome.runtime.onMessage.addListener((message: ToContent, _sender, sendResponse) => {
  if (message.type === "links") {
    linked = new Map(message.pages.map((p) => [p.url, p]));
    markLinks();
  } else if (message.type === "anchors") {
    anchors = message.anchors;
    active = message.active;
    resolveAll();
  } else if (message.type === "blocks" || message.type === "summary") {
    if (site() !== web) {
      sendResponse({
        error: "threads summarizes web pages other than Notion pages and GitHub issues",
      });
      return;
    }
    try {
      if (message.type === "blocks") {
        sendResponse(blocks());
      } else {
        show(message.blocks, message.levels, message.level);
        sendResponse({});
      }
    } catch (e) {
      sendResponse({ error: e instanceof Error ? e.message : String(e) });
    }
  } else if (message.type === "scroll") {
    const element = scroller();
    const before = element.scrollTop;
    element.scrollTop += message.deltaY;
    sendResponse(element.scrollTop !== before);
  }
});

/** What scrolls the page: Notion scrolls an element of the page, not the window. */
function scroller(): Element {
  const middle = document.elementFromPoint(innerWidth / 2, innerHeight / 2);
  for (let e = middle; e; e = e.parentElement) {
    const { overflowY } = getComputedStyle(e);
    if ((overflowY === "auto" || overflowY === "scroll") && e.scrollHeight > e.clientHeight) {
      return e;
    }
  }
  return document.scrollingElement ?? document.documentElement;
}

document.addEventListener("scroll", scheduleReport, { capture: true, passive: true });
window.addEventListener("resize", scheduleReport);

// The page renders its parts after it loads, and again as they change, and folding a comment
// changes what is shown.
let mutationTimer = 0;
let markTimer = 0;
new MutationObserver((records) => {
  // Marking the links changes the page too.
  if (records.every(isMarking)) return;
  if (linked.size > 0) {
    clearTimeout(markTimer);
    markTimer = window.setTimeout(markLinks, 300);
  }
  if (anchors.length === 0) return;
  clearTimeout(mutationTimer);
  mutationTimer = window.setTimeout(resolveAll, 300);
}).observe(document.body, {
  childList: true,
  subtree: true,
  characterData: true,
  attributes: true,
  attributeFilter: ["style", "class", "hidden", "open"],
});

// Links to pages in a conversation are marked with their threads: a count, or a dot for a page
// added to the conversation with none yet. The panel says which pages those are.

const MARK = "threads-mark";
let linked = new Map<string, PageInConversation>();

/** A URL as the native host keys pages: without its fragment (`web.py`, `page_key`). */
function pageKey(href: string): string | null {
  try {
    const u = new URL(href);
    return `${u.protocol}//${u.host.toLowerCase()}${u.pathname || "/"}${u.search}`;
  } catch {
    return null;
  }
}

function markLinks(): void {
  for (const old of document.querySelectorAll(MARK)) old.remove();
  const here = pageKey(location.href);
  for (const a of document.querySelectorAll<HTMLAnchorElement>("a[href]")) {
    const key = pageKey(a.href);
    const page = key && key !== here ? linked.get(key) : undefined;
    if (!page) continue;
    const mark = document.createElement(MARK);
    const where = page.repo.split("/").at(-1);
    mark.textContent = page.threads > 0 ? String(page.threads) : "•";
    mark.title =
      page.threads > 0
        ? `${page.threads} thread${page.threads > 1 ? "s" : ""} in ${where}`
        : `In the conversation in ${where}`;
    mark.style.cssText = [
      "all: initial",
      "margin-left: 2px",
      "vertical-align: super",
      "font: 600 9px/1 system-ui, -apple-system, sans-serif",
      "color: rgb(202 138 4)",
      "cursor: default",
    ]
      .map((d) => `${d} !important`)
      .join(";");
    a.after(mark);
  }
}

function isMarking(record: MutationRecord): boolean {
  const nodes = [...record.addedNodes, ...record.removedNodes];
  return nodes.length > 0 && nodes.every((n) => n instanceof Element && n.localName === MARK);
}

// Notion, GitHub and many other sites move between pages without reloading.
setInterval(() => {
  if (location.href === href) return;
  href = location.href;
  anchors = [];
  parts.clear();
  highlight();
  send({ type: "hello", url: href });
}, 1000);

// While Alt is held, outline the part of the page under the pointer.

let outline: HTMLElement | null = null;

function showOutline(element: Element): void {
  if (!outline) {
    const host = document.createElement("threads-outline");
    const shadow = host.attachShadow({ mode: "closed" });
    outline = document.createElement("div");
    outline.style.cssText =
      "position: fixed; pointer-events: none; z-index: 2147483647; border-radius: 3px;" +
      "outline: 1.5px solid rgb(234 179 8); background: rgb(234 179 8 / 0.08);";
    shadow.append(outline);
    document.documentElement.append(host);
  }
  const r = element.getBoundingClientRect();
  Object.assign(outline.style, {
    display: "block",
    top: `${r.top}px`,
    left: `${r.left}px`,
    width: `${r.width}px`,
    height: `${r.height}px`,
  });
}

function hideOutline(): void {
  if (outline) outline.style.display = "none";
}

function partAt(target: EventTarget | null): { anchor: Anchor; element: Element } | null {
  if (!(target instanceof Element) || composer?.contains(target)) return null;
  return site()?.partAt(target) ?? null;
}

/** What is under the pointer, for Alt-i. */
let pointed: EventTarget | null = null;

document.addEventListener(
  "mousemove",
  (e) => {
    pointed = e.target;
    const part = e.altKey ? partAt(e.target) : null;
    if (part) showOutline(part.element);
    else hideOutline();
  },
  true,
);
document.addEventListener("keyup", (e) => e.key === "Alt" && hideOutline(), true);

// Keep the page from moving the caret or selection, or following a link, on an alt-click. The
// selection is taken here, before the click could change it.
let selection: Range | null = null;
document.addEventListener(
  "mousedown",
  (e) => {
    if (!e.altKey || !partAt(e.target)) return;
    const sel = getSelection();
    selection = sel && !sel.isCollapsed && sel.rangeCount ? sel.getRangeAt(0).cloneRange() : null;
    e.preventDefault();
  },
  true,
);

/** The words selected in a part of the page, if the selection is within it. */
function selectedIn(element: Element): string | null {
  if (!selection) return null;
  const within =
    element.contains(selection.startContainer) && element.contains(selection.endContainer);
  return within && selection.toString().trim() ? selection.toString() : null;
}

/**
 * Start a thread on a part of the page, about the words selected in it, if any: ask for its first
 * comment in a box on the page, beside `at`, since only the page has the keyboard (Chrome gives a
 * side panel no way to take it). The box is a plain text field, not in a shadow root, so that other
 * scripts on the page, such as chrome-etc's keys on GitHub, see that the person is typing.
 */
function compose(part: { anchor: Anchor; element: Element }, at: { x: number; y: number }): void {
  hideOutline();
  closeComposer();
  const s = site();
  const shown = s ? text(s, part.element) : "";
  const quote = selectedIn(part.element);
  selection = null;
  // On a web page, the agent is told what the page shows there.
  const anchor =
    s === web ? { ...part.anchor, context: contextOf(part.element, quote) } : part.anchor;
  CSS.highlights.set("threads-active", new Highlight(...ranges(part.element, quote)));

  const box = document.createElement("textarea");
  box.rows = 3;
  box.placeholder = "Comment: Enter to send, Shift-Enter for a new line, Esc to cancel";
  box.style.cssText = [
    "all: initial",
    "position: fixed",
    `left: ${Math.max(8, Math.min(at.x, innerWidth - 348))}px`,
    `top: ${Math.max(8, Math.min(at.y + 12, innerHeight - 100))}px`,
    "z-index: 2147483647",
    "box-sizing: border-box",
    "width: 340px",
    "padding: 8px 10px",
    "border: 1px solid rgb(0 0 0 / 0.15)",
    "border-radius: 8px",
    "background: Canvas",
    "color: CanvasText",
    "color-scheme: light dark",
    "box-shadow: 0 4px 16px rgb(0 0 0 / 0.15)",
    "font: 13px/1.45 system-ui, -apple-system, sans-serif",
    "resize: vertical",
  ]
    .map((d) => `${d} !important`)
    .join(";");
  // The page's own keys stay out of the box.
  for (const type of ["keydown", "keypress", "keyup"]) {
    box.addEventListener(type, (e) => e.stopPropagation());
  }
  box.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeComposer();
    } else if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      const body = box.value.trim();
      if (!body) return;
      closeComposer();
      send({ type: "compose", url: location.href, anchor, text: shown, quote, body });
    }
  });
  box.addEventListener("blur", () => {
    if (!box.value.trim()) closeComposer();
  });
  composer = box;
  document.documentElement.append(box);
  box.focus();
}

/** The box the person is writing a thread's first comment in, if open. */
let composer: HTMLTextAreaElement | null = null;

function closeComposer(): void {
  composer?.remove();
  composer = null;
  highlight();
}

// Alt-i, as `i` comments in delta tui: on the part the selection is in, or else the part under the
// pointer. `code` is the key's place: on a Mac, Alt-i types a character.
document.addEventListener(
  "keydown",
  (e) => {
    if (!e.altKey || e.metaKey || e.ctrlKey || e.code !== "KeyI") return;
    // Alt-i while writing a comment types a character in it.
    if (composer && document.activeElement === composer) return;
    const sel = getSelection();
    const selected = sel && !sel.isCollapsed && sel.rangeCount ? sel.getRangeAt(0) : null;
    const container = selected?.commonAncestorContainer;
    const target = selected
      ? container instanceof Element
        ? container
        : (container?.parentElement ?? null)
      : pointed;
    const part = partAt(target);
    if (!part) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    selection = selected?.cloneRange() ?? null;
    const r = (selected ?? part.element).getBoundingClientRect();
    compose(part, { x: r.left, y: r.bottom });
  },
  true,
);

document.addEventListener(
  "click",
  (e) => {
    const part = partAt(e.target);
    if (!part) return;
    if (e.altKey) {
      e.preventDefault();
      e.stopImmediatePropagation();
      compose(part, { x: e.clientX, y: e.clientY });
      return;
    }
    const thread = [...parts].find(([id, element]) => id !== DRAFT && element === part.element);
    if (thread) send({ type: "focus", id: thread[0] });
  },
  true,
);

send({ type: "hello", url: href });
