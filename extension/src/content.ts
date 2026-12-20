// On a Notion page: alt-click a block to start a thread on it. Highlights the text of each block
// that has a thread, and tells the side panel where each is as the page scrolls.

import { DRAFT, type FromContent, type ToContent } from "./messages";

let anchors: ToContent["anchors"] = [];
let active: string | null = null;
/** Each thread's block's own text, as ranges, or null if the block isn't on the page. */
const ranges = new Map<string, Range[] | null>();
let href = location.href;

function send(message: FromContent): void {
  chrome.runtime.sendMessage(message);
}

function blockElement(blockId: string): Element | null {
  return document.querySelector(`[data-block-id="${CSS.escape(blockId)}"]`);
}

/** The text nodes of a block, without those of the blocks inside it. */
function ownTextNodes(block: Element): Text[] {
  const walker = document.createTreeWalker(block, NodeFilter.SHOW_TEXT);
  const nodes: Text[] = [];
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    if (n.parentElement?.closest("[data-block-id]") === block && (n as Text).data.trim()) {
      nodes.push(n as Text);
    }
  }
  return nodes;
}

function ownText(block: Element): string {
  return ownTextNodes(block)
    .map((n) => n.data)
    .join("")
    .replace(/\s+/g, " ")
    .trim();
}

function resolveAll(): void {
  ranges.clear();
  for (const { id, blockId } of anchors) {
    const block = blockElement(blockId);
    ranges.set(
      id,
      block
        ? ownTextNodes(block).map((n) => {
            const range = document.createRange();
            range.selectNodeContents(n);
            return range;
          })
        : null,
    );
  }
  highlight();
  report();
}

function highlight(): void {
  const others = [...ranges].filter(([id]) => id !== active).flatMap(([, r]) => r ?? []);
  const activeRanges = active ? (ranges.get(active) ?? []) : [];
  CSS.highlights.set("threads", new Highlight(...others));
  CSS.highlights.set("threads-active", new Highlight(...activeRanges));
}

function report(): void {
  if (anchors.length === 0) return;
  const positions: Record<string, number | null> = {};
  for (const { id, blockId } of anchors) {
    const first = ranges.get(id)?.[0];
    const rect = (first ?? blockElement(blockId))?.getBoundingClientRect();
    positions[id] = rect && (rect.width || rect.height) ? rect.top : null;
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

chrome.runtime.onMessage.addListener((message: ToContent) => {
  if (message.type === "anchors") {
    anchors = message.anchors;
    active = message.active;
    resolveAll();
  }
});

document.addEventListener("scroll", scheduleReport, { capture: true, passive: true });
window.addEventListener("resize", scheduleReport);

// Notion renders blocks after the page loads, and again as they change.
let mutationTimer = 0;
new MutationObserver(() => {
  if (anchors.length === 0) return;
  clearTimeout(mutationTimer);
  mutationTimer = window.setTimeout(resolveAll, 300);
}).observe(document.body, { childList: true, subtree: true, characterData: true });

// Notion moves between pages without reloading.
setInterval(() => {
  if (location.href === href) return;
  href = location.href;
  anchors = [];
  ranges.clear();
  highlight();
  send({ type: "hello", url: href });
}, 1000);

// While Alt is held, outline the block under the pointer.

let outline: HTMLElement | null = null;

function showOutline(block: Element): void {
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
  const r = block.getBoundingClientRect();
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

function blockAt(target: EventTarget | null): Element | null {
  return target instanceof Element ? target.closest("[data-block-id]") : null;
}

document.addEventListener(
  "mousemove",
  (e) => {
    const block = e.altKey ? blockAt(e.target) : null;
    if (block) showOutline(block);
    else hideOutline();
  },
  true,
);
document.addEventListener("keyup", (e) => e.key === "Alt" && hideOutline(), true);

// Keep Notion from moving the caret or selection on an alt-click on a block.
document.addEventListener(
  "mousedown",
  (e) => {
    if (e.altKey && blockAt(e.target)) e.preventDefault();
  },
  true,
);

document.addEventListener(
  "click",
  (e) => {
    const block = blockAt(e.target);
    if (e.altKey && block) {
      e.preventDefault();
      e.stopImmediatePropagation();
      hideOutline();
      const blockId = block.getAttribute("data-block-id") as string;
      send({ type: "compose", url: location.href, blockId, text: ownText(block) });
      return;
    }
    if (!block) return;
    const thread = anchors.find(
      (a) => a.id !== DRAFT && a.blockId === block.getAttribute("data-block-id"),
    );
    if (thread) send({ type: "focus", id: thread.id });
  },
  true,
);

send({ type: "hello", url: href });
