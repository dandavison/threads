// The side panel: a column of comment threads, each beside the part of the page it is on.

import { markdown, markdownLine } from "./markdown";
import {
  type Block,
  type Compose,
  type ComposeReady,
  DRAFT,
  type FromContent,
  type HostRequest,
  type HostResponse,
  type HostThread,
  type Level,
  type LinkReady,
  type Listener,
  type PageInConversation,
  type Positions,
  type SiteName,
  type TakeCompose,
  type TakeLink,
  type ToContent,
} from "./messages";
import { withImage } from "./web";

const POLL_MS = 2000;
const GAP = 8;

const column = document.getElementById("column") as HTMLElement;
const empty = document.getElementById("empty") as HTMLElement;
const errorBar = document.getElementById("error") as HTMLElement;
const orphans = document.getElementById("orphans") as HTMLDetailsElement;
const orphanList = orphans.querySelector(".list") as HTMLElement;
const orphanSummary = orphans.querySelector("summary") as HTMLElement;

let tabId: number | null = null;
let url: string | null = null;
let pageSite: SiteName | null = null;
let threads: HostThread[] = [];
let draft: Compose | null = null;
let active: string | null = null;
let positions: Positions | null = null;
let anchorsKey = "";
/** Whether the last request for the page's threads succeeded, so that polling goes on. */
let polling = false;

/** The cards the person has folded to a line: their quote, and the start of the first comment. */
const collapsed = new Set<string>();

/** Fold or unfold a card. */
function toggleCollapsed(id: string): void {
  if (!collapsed.delete(id)) collapsed.add(id);
  render();
}

const SVG = "http://www.w3.org/2000/svg";
/** A chevron: down when a card is open, right when folded; also the icon that folds every card. */
const CHEVRON = ["M6 9l6 6 6-6"];
/** Lines of text getting shorter, and longer: the icons that step through a page's summary. */
const SHORTER = ["M4 6h16", "M4 12h10", "M4 18h4"];
const LONGER = ["M4 6h4", "M4 12h10", "M4 18h16"];
/** A point with waves around it: an agent listening. */
const LISTENING = [
  "M12 12m-2 0a2 2 0 1 0 4 0a2 2 0 1 0 -4 0",
  "M7.8 16.2a6 6 0 0 1 0-8.4",
  "M16.2 7.8a6 6 0 0 1 0 8.4",
  "M4.9 19.1a10 10 0 0 1 0-14.2",
  "M19.1 4.9a10 10 0 0 1 0 14.2",
];

function icon(paths: string[]): SVGSVGElement {
  const svg = document.createElementNS(SVG, "svg");
  for (const [k, v] of Object.entries({
    viewBox: "0 0 24 24",
    width: "14",
    height: "14",
    fill: "none",
    stroke: "currentColor",
    "stroke-width": "2",
    "stroke-linecap": "round",
    "stroke-linejoin": "round",
  })) {
    svg.setAttribute(k, v);
  }
  for (const d of paths) {
    const path = document.createElementNS(SVG, "path");
    path.setAttribute("d", d);
    svg.append(path);
  }
  return svg;
}

type Card = { el: HTMLElement; content: HTMLElement; input: HTMLTextAreaElement; key: string };
const cards = new Map<string, Card>();

// The native host, `threads native-host`, runs while the panel is open.

let port: chrome.runtime.Port | null = null;
let nextId = 0;
const waiting = new Map<number, (r: HostResponse) => void>();

function connect(): chrome.runtime.Port {
  const p = chrome.runtime.connectNative("threads");
  p.onMessage.addListener((message: HostResponse & { id: number }) => {
    waiting.get(message.id)?.(message);
    waiting.delete(message.id);
  });
  p.onDisconnect.addListener(() => {
    const error = chrome.runtime.lastError?.message ?? "The threads native host exited";
    for (const resolve of waiting.values()) resolve({ error });
    waiting.clear();
    port = null;
  });
  return p;
}

/**
 * The repo of the conversation the panel is in: the repo of the threads of the page it last showed
 * that has any, in this tab. A comment on a web page with no threads yet goes there, to the agent
 * working in it.
 */
let conversation: string | null = null;

async function call<T>(request: HostRequest): Promise<T> {
  port ??= connect();
  const id = nextId++;
  const response = await new Promise<T | { error: string }>((resolve) => {
    waiting.set(id, resolve as (r: HostResponse) => void);
    port?.postMessage({ ...request, id });
  });
  if (response && typeof response === "object" && "error" in response) {
    throw new Error(response.error);
  }
  return response as T;
}

async function host(request: HostRequest): Promise<{ site: SiteName; threads: HostThread[] }> {
  const response = await call<{ site: SiteName; repos: string[]; threads: HostThread[] }>(request);
  if (response.repos.length === 1) conversation = response.repos[0] ?? null;
  return { site: response.site, threads: response.threads };
}

/**
 * Mark the links on the page to pages in a conversation, with their threads. Finding them searches
 * `~/src`, so it is done when a page opens and when a thread starts, not as the panel polls.
 */
async function markLinks(): Promise<void> {
  if (tabId === null || url === null || !isSupported(url)) return;
  const { pages } = await call<{ pages: PageInConversation[] }>({ type: "pages" });
  const message: ToContent = { type: "links", pages };
  // Rejects on pages without the content script.
  chrome.tabs.sendMessage(tabId, message).catch(() => {});
}

/** Run an action, showing any error in the panel. */
async function attempt(action: () => Promise<void>): Promise<void> {
  try {
    await action();
    errorBar.hidden = true;
  } catch (e) {
    errorBar.textContent = e instanceof Error ? e.message : String(e);
    errorBar.hidden = false;
  }
}

/** Whether threads works on the page at `u`: any web page. */
function isSupported(u: string): boolean {
  const { protocol } = new URL(u);
  return protocol === "https:" || protocol === "http:";
}

/**
 * What the panel says when the page has no threads: what it is, with how to comment in a tooltip.
 */
function emptyText(): { text: string; title: string } {
  if (!url || !isSupported(url)) return { text: "Not a web page", title: "" };
  if (pageSite === null) return { text: "", title: "" };
  if (pageSite !== "web") return { text: "", title: "Alt-click or Alt-i the page to comment" };
  if (conversation === null) {
    return {
      text: "No conversation",
      title: "Comment on a pulled page in this tab first, to choose the agent you talk to",
    };
  }
  const name = conversation.split("/").at(-1) ?? conversation;
  return { text: name, title: `Alt-click or Alt-i the page to talk to the agent in ${name}` };
}

/**
 * Whether two URLs are of the same page. A fragment never changes the page; a pulled Notion or
 * GitHub page's query doesn't either, but web pages' queries do, as Hacker News's `item?id=`.
 */
function samePage(a: string | null, b: string | null): boolean {
  if (a === null || b === null) return a === b;
  const [x, y] = [new URL(a), new URL(b)];
  const ignoreQuery = pageSite === "notion" || pageSite === "github";
  return (
    x.origin === y.origin && x.pathname === y.pathname && (ignoreQuery || x.search === y.search)
  );
}

/** Take the tab the panel was opened on: the active tab when it opens. */
async function takeTab(): Promise<void> {
  // In the extension's tests, the panel is a page of its own, told which tab to serve: a test can't
  // open the side panel, which only the person's click or key opens.
  const forTab = new URLSearchParams(location.search).get("tab");
  const [tab] = forTab
    ? [await chrome.tabs.get(Number(forTab))]
    : await chrome.tabs.query({ active: true, currentWindow: true });
  tabId = tab?.id ?? null;
  if (tabId !== null) tellOpen(tabId);
  if (tab) await joinOpenersConversation(tab);
  setUrl(tab?.url ?? null);
  await takeCompose();
  await takeLink();
}

function setUrl(next: string | null): void {
  url = next;
  pageSite = null;
  summary = null;
  level = 0;
  renderSummaryTools();
  threads = [];
  draft = null;
  active = null;
  positions = null;
  anchorsKey = "";
  polling = false;
  render();
  void attempt(refresh);
  void attempt(markLinks);
}

async function refresh(): Promise<void> {
  polling = false;
  if (url === null || !isSupported(url)) return;
  const requested = url;
  const next = await host({ type: "threads", url });
  if (url !== requested) return;
  pageSite = next.site;
  threads = next.threads;
  polling = true;
  renderSummaryTools();
  render();
}

async function takeCompose(): Promise<void> {
  if (tabId === null) return;
  const request: TakeCompose = { type: "takeCompose", tabId };
  const compose = (await chrome.runtime.sendMessage(request)) as Compose | null;
  if (!compose) return;
  if (!samePage(compose.url, url)) setUrl(compose.url);
  draft = compose;
  setActive(DRAFT);
}

/** The words a thread is on: those its first comment starts by quoting, if it does. */
function quoteOf(thread: HostThread): string | null {
  return /^> (.+)/.exec(thread.comments[0]?.body ?? "")?.[1] ?? null;
}

function sendAnchors(): void {
  if (tabId === null) return;
  const anchors = threads.flatMap((t) =>
    t.anchor ? [{ id: t.id, anchor: t.anchor, quote: quoteOf(t) }] : [],
  );
  if (draft) anchors.push({ id: DRAFT, anchor: draft.anchor, quote: draft.quote });
  const key = JSON.stringify([pageSite, anchors, active]);
  if (key === anchorsKey) return;
  anchorsKey = key;
  const message: ToContent = { type: "anchors", site: pageSite, anchors, active };
  // Rejects on pages without the content script: their threads are listed as not on the page.
  chrome.tabs.sendMessage(tabId, message).catch(() => {});
}

function setActive(id: string | null): void {
  if (active === DRAFT && id !== DRAFT) draft = null;
  active = id;
  render();
  if (id) cards.get(id)?.input.focus();
}

async function submit(id: string, body: string): Promise<void> {
  if (url === null) return;
  if (id === DRAFT) {
    if (!draft) return;
    const before = new Set(threads.map((t) => t.id));
    const quoted = draft.quote ? `> ${draft.quote}\n\n${body}` : body;
    const next = await host({
      type: "comment",
      url,
      anchor: await withImage(draft.anchor),
      body: quoted,
      repo: conversation,
    });
    pageSite = next.site;
    threads = next.threads;
    draft = null;
    renderSummaryTools();
    setActive(threads.find((t) => !before.has(t.id))?.id ?? null);
    void attempt(markLinks);
  } else {
    const next = await host({ type: "reply", url, threadId: id, body });
    pageSite = next.site;
    threads = next.threads;
    const card = cards.get(id);
    if (card) card.input.value = "";
    render();
  }
  polling = true;
}

function render(): void {
  sendAnchors();
  const items: { id: string; thread: HostThread | null; quote: string }[] = threads.map((t) => ({
    id: t.id,
    thread: t,
    quote: t.lineText ?? "",
  }));
  if (draft) items.push({ id: DRAFT, thread: null, quote: draft.quote ?? draft.text });

  for (const [id, card] of cards) {
    if (!items.some((i) => i.id === id)) {
      card.el.remove();
      cards.delete(id);
    }
  }
  for (const item of items) {
    const card = cards.get(item.id) ?? createCard(item.id);
    const key = JSON.stringify([item.thread?.comments, item.thread?.agent, item.quote]);
    if (key !== card.key) {
      card.content.replaceChildren(...cardContent(item.thread, item.quote));
      card.key = key;
    }
    card.el.classList.toggle("active", item.id === active);
    card.el.classList.toggle("collapsed", collapsed.has(item.id));
    // From the comment until the agent replies, the card pulses, and has no reply box.
    const state = item.thread?.agent?.state;
    const awaiting = state === "waiting" || state === "working";
    card.el.classList.toggle("pulsing", awaiting);
    card.input.hidden = item.id !== active || awaiting;
  }
  ({ text: empty.textContent, title: empty.title } = emptyText());
  empty.hidden = items.length > 0;
  layout();
}

function createCard(id: string): Card {
  const el = document.createElement("article");
  el.className = "card";
  const content = document.createElement("div");
  const input = document.createElement("textarea");
  input.rows = 1;
  input.placeholder = id === DRAFT ? "Comment" : "Reply";
  input.title = "Enter to send, Shift-Enter for a new line, Esc to cancel";
  input.addEventListener("input", () => {
    input.style.height = "auto";
    input.style.height = `${input.scrollHeight}px`;
    layout();
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      setActive(null);
    } else if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      const body = input.value.trim();
      if (body) void attempt(() => submit(id, body));
    }
  });
  const chevron = document.createElement("button");
  chevron.className = "chevron";
  chevron.type = "button";
  chevron.title = "Fold or unfold";
  chevron.append(icon(CHEVRON));
  el.append(chevron, content, input);
  // The card's top, its chevron or its quote, folds or unfolds it; anywhere on a folded card
  // unfolds it.
  el.addEventListener("click", (e) => {
    const onTop = e.target instanceof Element && e.target.closest(".chevron, .quote");
    if (onTop || collapsed.has(id)) {
      toggleCollapsed(id);
      return;
    }
    if (active !== id) setActive(id);
  });
  const card = { el, content, input, key: "" };
  cards.set(id, card);
  return card;
}

function cardContent(thread: HostThread | null, quote: string): HTMLElement[] {
  const nodes: HTMLElement[] = [];
  const q = quote.replace(/\s+/g, " ").trim();
  // A thread's quote is the line of the file it is on, which is Markdown; a new thread's is the
  // text of the page.
  if (q) nodes.push(thread ? markdownLine("quote", q) : div("quote", q));
  for (const c of thread?.comments ?? []) {
    const comment = div(c.unfinished ? "comment progress" : "comment");
    const meta = div("meta");
    meta.append(
      span("author", c.agent ?? "You"),
      span("time", c.unfinished ? "working…" : formatTime(c.createdAt)),
    );
    comment.append(meta, markdown("body", c.body));
    nodes.push(comment);
  }
  const comments = thread?.comments ?? [];
  const first = comments[0];
  if (first) {
    // What a folded card shows: the start of the first comment, after the words it quotes.
    const opening = first.body.replace(/^>.*$/gm, "").trim().split("\n")[0] ?? "";
    const replies = comments.length - 1;
    nodes.push(div("summary", replies > 0 ? `${opening} · ${replies} more` : opening));
  }
  const agent = thread?.agent;
  if (agent?.state === "silent") {
    nodes.push(div("status", `No word from the agent since ${formatTime(agent.since)}`));
  }
  return nodes;
}

/**
 * Put each card beside its part of the page. The active card is exactly beside its part; other
 * cards move up or down so that none overlap. A card whose part the page has folded out of view is
 * beside the fold, and says so. Cards whose part isn't on the page, or is hidden, go in a list at
 * the bottom.
 */
function layout(): void {
  const placed: { card: Card; top: number; id: string }[] = [];
  const lost: Card[] = [];
  for (const [id, card] of cards) {
    const p = positions?.positions[id];
    card.el.classList.toggle("page-folded", p?.folded === true);
    if (positions && p) {
      // Convert from the page's viewport to the panel's, which ends at the same screen position
      // at the bottom of the window but may have a different zoom.
      const ratio = positions.dpr / devicePixelRatio;
      placed.push({
        card,
        id,
        top: p.top * ratio + innerHeight - positions.viewportHeight * ratio,
      });
    } else {
      lost.push(card);
    }
  }

  for (const { card } of placed) if (card.el.parentElement !== column) column.append(card.el);
  for (const card of lost) {
    if (card.el.parentElement !== orphanList) orphanList.append(card.el);
    card.el.style.top = "";
  }
  orphans.hidden = lost.length === 0;
  orphanSummary.textContent = `${lost.length} not shown on this page`;

  placed.sort((a, b) => a.top - b.top);
  const heights = placed.map((p) => p.card.el.offsetHeight);
  const tops = placed.map((p) => p.top);
  const pivot = Math.max(
    0,
    placed.findIndex((p) => p.id === active),
  );
  for (let i = pivot + 1; i < placed.length; i++) {
    tops[i] = Math.max(tops[i] ?? 0, (tops[i - 1] ?? 0) + (heights[i - 1] ?? 0) + GAP);
  }
  for (let i = pivot - 1; i >= 0; i--) {
    tops[i] = Math.min(tops[i] ?? 0, (tops[i + 1] ?? 0) - (heights[i] ?? 0) - GAP);
  }
  placed.forEach((p, i) => {
    p.card.el.style.top = `${tops[i] ?? 0}px`;
  });
  // Tall enough for cards stacked below the panel's bottom edge, which it scrolls to once the
  // page can scroll no further.
  const last = placed.length - 1;
  const bottom = last < 0 ? 0 : (tops[last] ?? 0) + (heights[last] ?? 0) + GAP;
  column.style.height = `${Math.max(innerHeight, bottom)}px`;
}

/**
 * The wheel over the panel scrolls the page, so that the cards move with the text they are on,
 * as the page's own scrolling moves them. Over a card that can scroll in that direction, it
 * scrolls the card. The panel itself scrolls, to show cards below its bottom edge, only once the
 * page can scroll no further, and scrolls back before the page does.
 */
document.addEventListener(
  "wheel",
  (e) => {
    if (canScroll(e.target, e.deltaY)) return;
    e.preventDefault();
    void scrollPage(e.deltaY);
  },
  { passive: false },
);

function canScroll(target: EventTarget | null, deltaY: number): boolean {
  for (
    let e = target instanceof Element ? target : null;
    e && e !== document.body;
    e = e.parentElement
  ) {
    const { overflowY } = getComputedStyle(e);
    if (overflowY !== "auto" && overflowY !== "scroll") continue;
    if (deltaY > 0 ? e.scrollTop + e.clientHeight < e.scrollHeight - 1 : e.scrollTop > 0)
      return true;
  }
  return false;
}

async function scrollPage(deltaY: number): Promise<void> {
  const panel = document.scrollingElement ?? document.documentElement;
  if (deltaY < 0 && panel.scrollTop > 0) {
    panel.scrollTop += deltaY;
    return;
  }
  const ratio = positions ? devicePixelRatio / positions.dpr : 1;
  const message: ToContent = { type: "scroll", deltaY: deltaY * ratio };
  const scrolled =
    tabId !== null &&
    ((await chrome.tabs.sendMessage(tabId, message).catch(() => false)) as boolean);
  if (!scrolled && deltaY > 0) panel.scrollTop += deltaY;
}

function div(className: string, text?: string): HTMLElement {
  const el = document.createElement("div");
  el.className = className;
  if (text !== undefined) el.textContent = text;
  return el;
}

function span(className: string, text: string): HTMLElement {
  const el = document.createElement("span");
  el.className = className;
  el.textContent = text;
  return el;
}

function formatTime(iso: string): string {
  const d = new Date(iso);
  return d.toDateString() === new Date().toDateString()
    ? d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })
    : d.toLocaleDateString([], { month: "short", day: "numeric" });
}

/** Add the link the person chose "Add this link…" for, if any, to the panel's conversation. */
async function takeLink(): Promise<void> {
  if (tabId === null) return;
  const request: TakeLink = { type: "takeLink", tabId };
  const link = (await chrome.runtime.sendMessage(request)) as string | null;
  if (!link) return;
  await host({ type: "attach", url: link, repo: conversation });
  showNotice(`Added ${link} to the conversation in ${conversation?.split("/").at(-1)}`);
  await markLinks();
}

const notice = document.getElementById("notice") as HTMLElement;
let noticeTimer = 0;

function showNotice(text: string): void {
  notice.textContent = text;
  notice.hidden = false;
  clearTimeout(noticeTimer);
  noticeTimer = window.setTimeout(() => {
    notice.hidden = true;
  }, 4000);
}

// The fold-all icon folds every card; each card's own chevron, or its quote, folds or unfolds it.
const foldButton = document.getElementById("fold") as HTMLButtonElement;
foldButton.append(icon(CHEVRON));
foldButton.addEventListener("click", () => {
  for (const id of cards.keys()) collapsed.add(id);
  render();
});

// Which agents are listening to the conversation, in the listening icon's tooltip: the panel asks
// as it polls, since an agent starts and stops listening at any time.

const listeningIcon = document.getElementById("listening") as HTMLElement;
listeningIcon.append(icon(LISTENING));

async function refreshListeners(): Promise<void> {
  const repo = conversation;
  if (repo === null) {
    listeningIcon.hidden = true;
    return;
  }
  const { listeners } = await call<{ listeners: Listener[] }>({ type: "listeners", repo });
  if (repo !== conversation) return;
  const name = repo.split("/").at(-1) ?? repo;
  listeningIcon.hidden = false;
  listeningIcon.classList.toggle("on", listeners.length > 0);
  listeningIcon.title =
    listeners.length === 0
      ? `No agent is listening in ${name}`
      : listeners
          .map((l) => {
            const pane = l.pane
              ? `, in tmux ${l.pane.session}:${l.pane.window} (${l.pane.id})`
              : "";
            return `${l.agent ?? "An agent"} is listening in ${name}${pane}, since ${formatTime(l.startedAt)}`;
          })
          .join("\n");
}

// A web page's summary: the shorter icon has an agent write one, if the page has none made from
// its blocks as they are, and shows each level in turn, each about half as long as the one before;
// the longer icon steps back to the page itself.

const shorterButton = document.getElementById("shorter") as HTMLButtonElement;
const longerButton = document.getElementById("longer") as HTMLButtonElement;
shorterButton.append(icon(SHORTER));
longerButton.append(icon(LONGER));

/** The page's summary, once it has one, and the blocks it was made from. */
let summary: { blocks: Block[]; levels: Level[] } | null = null;
/** The level the page shows: 0 for the page itself. */
let level = 0;
let summarizing = false;

function renderSummaryTools(): void {
  const on = url !== null && isSupported(url) && pageSite === "web";
  shorterButton.hidden = longerButton.hidden = !on;
  shorterButton.classList.toggle("busy", summarizing);
  shorterButton.disabled = summarizing || (summary !== null && level >= summary.levels.length);
  longerButton.disabled = summarizing || level === 0;
}

/** Ask the page's content script, which answers with `{ error }` if it can't. */
async function tell<T>(message: ToContent): Promise<T> {
  if (tabId === null) throw new Error("The panel has no tab");
  const response = (await chrome.tabs.sendMessage(tabId, message)) as T | { error: string };
  if (response && typeof response === "object" && "error" in response) {
    throw new Error(response.error);
  }
  return response as T;
}

async function summarize(): Promise<{ blocks: Block[]; levels: Level[] }> {
  const page = url;
  if (page === null) throw new Error("The panel has no page");
  const blocks = await tell<Block[]>({ type: "blocks" });
  const request = { url: page, blocks, repo: conversation };
  let { levels } = await call<{ levels: Level[] | null }>({ type: "summary", ...request });
  if (levels === null) {
    summarizing = true;
    renderSummaryTools();
    try {
      ({ levels } = await call<{ levels: Level[] }>({ type: "summarize", ...request }));
    } finally {
      summarizing = false;
    }
  }
  if (url !== page || levels === null) throw new Error("The page changed while it was summarized");
  return { blocks, levels };
}

async function showLevel(next: number): Promise<void> {
  if (!summary) return;
  await tell({ type: "summary", blocks: summary.blocks, levels: summary.levels, level: next });
  level = next;
}

shorterButton.addEventListener("click", () =>
  attempt(async () => {
    try {
      summary ??= await summarize();
      if (level < summary.levels.length) await showLevel(level + 1);
    } finally {
      renderSummaryTools();
    }
  }),
);
longerButton.addEventListener("click", () =>
  attempt(async () => {
    try {
      if (level > 0) await showLevel(level - 1);
    } finally {
      renderSummaryTools();
    }
  }),
);

chrome.runtime.onMessage.addListener((message: FromContent | ComposeReady | LinkReady, sender) => {
  if (message.type === "composeReady") {
    if (message.tabId === tabId) void attempt(takeCompose);
    return;
  }
  if (message.type === "linkReady") {
    if (message.tabId === tabId) void attempt(takeLink);
    return;
  }
  if (sender.tab?.id !== tabId) return;
  switch (message.type) {
    case "hello":
      if (!samePage(message.url, url)) {
        setUrl(message.url);
      } else {
        // The page was reloaded: its links have no marks, and it shows no summary; it may have
        // changed since it was summarized.
        summary = null;
        level = 0;
        renderSummaryTools();
        anchorsKey = "";
        void attempt(refresh);
        void attempt(markLinks);
      }
      break;
    case "positions":
      if (!samePage(message.url, url)) return;
      positions = message;
      layout();
      break;
    case "focus":
      setActive(message.id);
      break;
  }
});

chrome.tabs.onUpdated.addListener((id, change) => {
  if (id === tabId && change.url && !samePage(change.url, url)) setUrl(change.url);
});

window.addEventListener("resize", layout);

/**
 * Take the conversation of the tab that opened this one, as a link opened in a new tab is: the repo
 * of its page's threads, or, if it has none, of the tab that opened it, and so on, a few tabs back.
 * The page's own threads, if it has any, decide the conversation when they come.
 */
async function joinOpenersConversation(tab: chrome.tabs.Tab): Promise<void> {
  let opener = tab.openerTabId;
  for (let n = 0; opener !== undefined && conversation === null && n < 5; n++) {
    const t = await chrome.tabs.get(opener).catch(() => null);
    if (!t?.url) return;
    // A page threads can't show, or one with no threads, says nothing of the conversation.
    await host({ type: "threads", url: t.url }).catch(() => []);
    opener = t.openerTabId;
  }
}

/**
 * Tell the service worker that the panel is open on `tab`, for as long as it is, so that the
 * toolbar button and its key hide it. Chrome stops the worker when it is idle, which closes the
 * port: connect again.
 */
function tellOpen(tab: number): void {
  const port = chrome.runtime.connect({ name: `panel:${tab}` });
  port.onDisconnect.addListener(() => tellOpen(tab));
}

void (async () => {
  await attempt(takeTab);
  void attempt(refreshListeners);
  setInterval(() => {
    if (polling) void attempt(refresh);
    void attempt(refreshListeners);
  }, POLL_MS);
})();
