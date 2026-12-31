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
  type Listener,
  type PageWithThreads,
  type Positions,
  type Session,
  type TakeCompose,
  type ToContent,
  type Worktree,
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
const bottom = document.getElementById("bottom") as HTMLElement;
const pageThreads = document.getElementById("page-threads") as HTMLElement;

/** The id of the box at the bottom, where a comment on the whole page is written. */
const PAGE = "page";

function isPage(thread: HostThread | undefined): boolean {
  return thread?.anchor?.page === true;
}

let tabId: number | null = null;
let url: string | null = null;
let threads: HostThread[] = [];
let draft: Compose | null = null;
let active: string | null = null;
let positions: Positions | null = null;
let anchorsKey = "";
/** Whether the last request for the page's threads succeeded, so that polling goes on. */
let polling = false;

/** The cards the person has folded to a line: their quote, and the start of the first comment. */
const collapsed = new Set<string>();

function toggleCollapsed(id: string): void {
  if (!collapsed.delete(id)) collapsed.add(id);
  render();
}

const SVG = "http://www.w3.org/2000/svg";
const CHEVRON = ["M6 9l6 6 6-6"];
const SHORTER = ["M4 6h16", "M4 12h10", "M4 18h4"];
const LONGER = ["M4 6h4", "M4 12h10", "M4 18h16"];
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

// Tooltips, in place of the browser's, which take a second to appear.

const tip = document.getElementById("tip") as HTMLElement;
let tipOf: HTMLElement | null = null;

function setTip(el: HTMLElement, text: string): void {
  if (el.dataset.tip === text) return;
  el.dataset.tip = text;
  if (el.textContent) el.ariaDescription = text;
  else el.ariaLabel = text;
  if (el === tipOf) showTip(el);
}

/** Show the tooltip of `el` under it, or over it where there is no room, or hide it. */
function showTip(el: HTMLElement | null): void {
  tipOf = el;
  tip.hidden = !el?.dataset.tip;
  if (!el || tip.hidden) return;
  tip.textContent = el.dataset.tip ?? "";
  const at = el.getBoundingClientRect();
  const left = Math.min(at.left, document.documentElement.clientWidth - tip.offsetWidth - 4);
  const under = at.bottom + 4;
  const fits = under + tip.offsetHeight <= innerHeight;
  tip.style.left = `${Math.max(4, left)}px`;
  tip.style.top = `${fits ? under : at.top - tip.offsetHeight - 4}px`;
}

document.addEventListener("pointerover", (e) => {
  const el = e.target instanceof Element ? e.target.closest<HTMLElement>("[data-tip]") : null;
  if (el !== tipOf) showTip(el);
});
document.documentElement.addEventListener("pointerleave", () => showTip(null));
document.addEventListener("pointerdown", () => showTip(null));

type Card = {
  el: HTMLElement;
  content: HTMLElement;
  input: HTMLTextAreaElement;
  target: HTMLButtonElement;
  key: string;
};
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

async function host(request: HostRequest): Promise<HostThread[]> {
  const response = await call<{ threads: HostThread[] }>(request);
  return response.threads;
}

/** Mark the links on the page to pages that have threads, with their thread counts. */
async function markLinks(): Promise<void> {
  if (tabId === null || url === null || !isSupported(url)) return;
  const { pages } = await call<{ pages: PageWithThreads[] }>({ type: "pages" });
  const message: ToContent = { type: "links", pages };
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

function isSupported(u: string): boolean {
  const { protocol } = new URL(u);
  return protocol === "https:" || protocol === "http:";
}

function emptyText(): { text: string; title: string } {
  if (!url || !isSupported(url)) return { text: "Not a web page", title: "" };
  return { text: "", title: "Alt-click or Alt-i the page to comment" };
}

function samePage(a: string | null, b: string | null): boolean {
  if (a === null || b === null) return a === b;
  const [x, y] = [new URL(a), new URL(b)];
  return x.origin === y.origin && x.pathname === y.pathname && x.search === y.search;
}

async function takeTab(): Promise<void> {
  const forTab = new URLSearchParams(location.search).get("tab");
  const [tab] = forTab
    ? [await chrome.tabs.get(Number(forTab))]
    : await chrome.tabs.query({ active: true, currentWindow: true });
  tabId = tab?.id ?? null;
  if (tabId !== null) tellOpen(tabId);
  setUrl(tab?.url ?? null);
  await takeCompose();
}

function setUrl(next: string | null): void {
  url = next;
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
  void attempt(refreshListeners);
}

async function refresh(): Promise<void> {
  polling = false;
  if (url === null || !isSupported(url)) return;
  const requested = url;
  const next = await host({ type: "threads", url });
  if (url !== requested) return;
  threads = next;
  polling = true;
  for (const [thread, choice] of making) {
    const made = threads.find((t) => t.id === thread)?.session?.id;
    if (!made) continue;
    making.delete(thread);
    if (url && chosen.get(url) === choice)
      chosen.set(url, { ...choice, session: made, title: null });
  }
  render();
}

/**
 * The threads whose comment started a new session, with the choice of a new session it was sent
 * with: once the session is made, the page's later comments go to it, not to another new one.
 */
const making = new Map<string, Session>();

function madeIn(thread: string | null, session: Session | null): void {
  if (thread && session?.session === "new") making.set(thread, session);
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
    t.anchor && !isPage(t) ? [{ id: t.id, anchor: t.anchor, quote: quoteOf(t) }] : [],
  );
  if (draft) anchors.push({ id: DRAFT, anchor: draft.anchor, quote: draft.quote });
  const key = JSON.stringify([anchors, active]);
  if (key === anchorsKey) return;
  anchorsKey = key;
  const message: ToContent = { type: "anchors", anchors, active };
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
  if (targetOf(threads.find((t) => t.id === id) ?? null) === null) {
    openChooser(id, () => submit(id, body));
    return;
  }
  const before = new Set(threads.map((t) => t.id));
  const started = () => threads.find((t) => !before.has(t.id))?.id ?? null;
  if (id === PAGE) {
    const title = tabId === null ? "" : ((await chrome.tabs.get(tabId)).title ?? "");
    const session = sessionFor(null);
    threads = await host({
      type: "comment",
      url,
      anchor: { page: true, context: { title } },
      body,
      session,
    });
    madeIn(started(), session);
    compose.input.value = "";
    compose.input.style.height = "auto";
    render();
  } else if (id === DRAFT) {
    if (!draft) return;
    const session = sessionFor(null);
    const quoted = draft.quote ? `> ${draft.quote}\n\n${body}` : body;
    threads = await host({
      type: "comment",
      url,
      anchor: await withImage(draft.anchor),
      body: quoted,
      session,
    });
    draft = null;
    madeIn(started(), session);
    setActive(started());
    void attempt(markLinks);
  } else {
    const thread = threads.find((t) => t.id === id) ?? null;
    threads = await host({ type: "reply", url, threadId: id, body, session: sessionFor(thread) });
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
    const state = item.thread?.agent?.state;
    const awaiting = state === "waiting" || state === "working";
    // With no agent listening, nothing is being done about one that waits.
    card.el.classList.toggle("pulsing", awaiting && (state === "working" || listening.length > 0));
    card.input.hidden = item.id !== active || awaiting;
    showTarget(card, item.thread, !card.input.hidden, state === "waiting");
  }
  compose.el.hidden = url === null || !isSupported(url);
  // Where comments on the page go, if they go somewhere: if not, enter asks.
  showTarget(compose, null, true, false);
  compose.target.hidden = targetOf(null) === null;
  ({ text: empty.textContent, title: empty.title } = emptyText());
  empty.hidden = items.length > 0;
  if (tipOf && !tipOf.isConnected) showTip(null);
  layout();
}

function createCard(id: string): Card {
  const card = makeCard(id);
  cards.set(id, card);
  return card;
}

/** A card for the thread `id`, or for a comment being written in the box `id`. */
function makeCard(id: string): Card {
  const el = document.createElement("article");
  el.className = "card";
  const content = document.createElement("div");
  const input = document.createElement("textarea");
  input.rows = 1;
  if (id !== PAGE) input.placeholder = id === DRAFT ? "Comment" : "Reply";
  input.title = "Enter to send, Shift-Enter for a new line, Esc to cancel";
  input.addEventListener("input", () => {
    input.style.height = "auto";
    input.style.height = `${input.scrollHeight}px`;
    layout();
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      if (id === PAGE) input.blur();
      else setActive(null);
    } else if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      const body = input.value.trim();
      if (body) void attempt(() => submit(id, body));
    }
  });
  const chevron = document.createElement("button");
  chevron.className = "chevron";
  chevron.type = "button";
  setTip(chevron, "Fold or unfold");
  chevron.append(icon(CHEVRON));
  const target = document.createElement("button");
  target.className = "target";
  target.type = "button";
  target.addEventListener("click", (e) => {
    e.stopPropagation();
    const waits = threads.find((t) => t.id === id)?.agent?.state === "waiting";
    openChooser(id, waits ? () => sendWaiting(id) : null);
  });
  if (id === PAGE) {
    // Not a thread's card.
    el.className = "";
    el.id = "compose";
    el.append(input, target);
    return { el, content, input, target, key: "" };
  }
  el.append(chevron, content, input, target);
  el.addEventListener("click", (e) => {
    const onTop = e.target instanceof Element && e.target.closest(".chevron, .quote");
    if (onTop || collapsed.has(id)) {
      toggleCollapsed(id);
      return;
    }
    if (active !== id) setActive(id);
  });
  return { el, content, input, target, key: "" };
}

const compose = makeCard(PAGE);
bottom.append(compose.el);

function cardContent(thread: HostThread | null, quote: string): HTMLElement[] {
  const nodes: HTMLElement[] = [];
  const q = quote.replace(/\s+/g, " ").trim();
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
    const opening = first.body.replace(/^>.*$/gm, "").trim().split("\n")[0] ?? "";
    const replies = comments.length - 1;
    nodes.push(div("summary", replies > 0 ? `${opening} · ${replies} more` : opening));
  }
  const agent = thread?.agent;
  if (agent?.state === "failed") nodes.push(div("status failed", agent.error));
  if (agent?.state === "silent") {
    nodes.push(div("status", `No word from the agent since ${formatTime(agent.since)}`));
  }
  return nodes;
}

function layout(): void {
  const placed: { card: Card; top: number; id: string }[] = [];
  const lost: Card[] = [];
  for (const [id, card] of cards) {
    const p = positions?.positions[id];
    card.el.classList.toggle("page-folded", p?.folded === true);
    if (isPage(threads.find((t) => t.id === id))) {
      if (card.el.parentElement !== pageThreads) pageThreads.append(card.el);
      card.el.style.top = "";
    } else if (positions && p) {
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
  const last = placed.length - 1;
  const bottom = last < 0 ? 0 : (tops[last] ?? 0) + (heights[last] ?? 0) + GAP;
  column.style.height = `${Math.max(innerHeight, bottom)}px`;
}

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

const foldButton = document.getElementById("fold") as HTMLButtonElement;
foldButton.append(icon(CHEVRON));
foldButton.addEventListener("click", () => {
  for (const id of cards.keys()) collapsed.add(id);
  render();
});

const listeningIcon = document.getElementById("listening") as HTMLElement;
listeningIcon.append(icon(LISTENING));

async function refreshListeners(): Promise<void> {
  const page = url;
  if (page === null || !isSupported(page)) {
    listeningIcon.hidden = true;
    return;
  }
  const { listeners } = await call<{ listeners: Listener[] }>({ type: "listeners", url: page });
  if (page !== url) return;
  if (JSON.stringify(listeners) !== JSON.stringify(listening)) {
    listening = listeners;
    render();
  }
  listeningIcon.hidden = false;
  listeningIcon.classList.toggle("on", listeners.length > 0);
  const said =
    listeners.length === 0
      ? "No agent is listening"
      : listeners
          .map((l) => {
            const title = known(l.session)?.title;
            const where = `${title ? ` in ${title}` : ""}${l.cwd ? `, ${shortDir(l.cwd)}` : ""}`;
            const pane = l.pane
              ? `, in tmux ${l.pane.session}:${l.pane.window} (${l.pane.id})`
              : "";
            return `${l.agent ?? "An agent"} is listening${where}${pane}, since ${formatTime(l.startedAt)}`;
          })
          .join("\n");
  setTip(listeningIcon, said);
}

// The session a comment goes to: that of its thread, or for a new thread the one chosen, or else
// the one last used on the page. An agent that listens is given a comment that has no other.

let listening: Listener[] = [];
let sessions: Session[] = [];
let worktrees: Worktree[] = [];
/** The session chosen for each page's new threads, or for a thread. */
const chosen = new Map<string, Session>();
/** Sessions whose names have been asked for, so that one no agent has is asked for once. */
const named = new Set<string>();

async function refreshSessions(): Promise<void> {
  ({ sessions, worktrees } = await call<{ sessions: Session[]; worktrees: Worktree[] }>({
    type: "sessions",
  }));
  render();
  renderChooser();
}

function shortDir(dir: string): string {
  return dir.replace(/^\/(Users|home)\/[^/]+/, "~");
}

/** The worktree `dir` is in, or one of its own if wormhole has none. */
function worktreeOf(dir: string): Worktree {
  const within = worktrees.filter((w) => dir === w.dir || dir.startsWith(`${w.dir}/`));
  within.sort((a, b) => b.dir.length - a.dir.length);
  return within[0] ?? { name: shortDir(dir), dir };
}

function known(id: string | null | undefined): Session | null {
  if (!id) return null;
  if (!named.has(id) && !sessions.some((s) => s.session === id)) {
    named.add(id);
    void attempt(refreshSessions);
  }
  return sessions.find((s) => s.session === id) ?? null;
}

/** Whom a comment in `thread`, or a new thread, goes to. */
function targetOf(thread: HostThread | null): Session | Listener | null {
  const choice = chosen.get(thread?.id ?? url ?? "");
  if (choice) return choice;
  const last = thread ?? threads.findLast((t) => t.session !== null);
  const its = last?.session?.id ?? null;
  const [first] = listening;
  const listener = listening.find((l) => l.session !== null && l.session === its);
  if (listener) return listener;
  if (thread && its) return known(its) ?? first ?? null;
  return first ?? known(its);
}

/** The session a comment is sent to, or null if it is left for an agent that listens. */
function sessionFor(thread: HostThread | null): Session | null {
  const target = targetOf(thread);
  return target && "startedAt" in target ? null : target;
}

/**
 * Show whom a comment being written in the card goes to, or one that is waiting, either of which
 * can be changed, or else the thread's session.
 */
function showTarget(card: Card, thread: HostThread | null, writing: boolean, waits: boolean): void {
  const target = waits
    ? (listening[0] ?? null)
    : writing
      ? targetOf(thread)
      : known(thread?.session?.id);
  card.target.hidden = !writing && !waits && target === null;
  card.target.disabled = !writing && !waits;
  if (target === null) {
    card.target.textContent = "No session";
    setTip(card.target, "Choose the session this goes to");
    return;
  }
  const isListener = "startedAt" in target;
  const session = isListener
    ? known(target.session)
    : target.session === "new"
      ? target
      : (known(target.session) ?? target);
  const dir = isListener ? target.cwd : target.dir;
  const title = session ? titleOf(session) : (isListener && target.agent) || "An agent";
  card.target.textContent = dir ? `${title} · ${worktreeOf(dir).name}` : title;
  const state = isListener ? "listening" : session?.open ? "open" : "";
  const about = [session?.agent ?? (isListener ? target.agent : ""), state, dir]
    .filter(Boolean)
    .join(", ");
  setTip(card.target, about);
}

const chooser = document.getElementById("chooser") as HTMLElement;
const chooserInput = chooser.querySelector("input") as HTMLInputElement;
const chooserList = chooser.querySelector(".list") as HTMLElement;
let choosingFor: string | null = null;
/** The worktree chosen, in which a session is chosen next. */
let choosingIn: Worktree | null = null;
let chooserAt = 0;

/** What is done once a session is chosen, if anything. */
let onceChosen: (() => Promise<void>) | null = null;

function openChooser(card: string, then: (() => Promise<void>) | null): void {
  onceChosen = then;
  choosingFor = card;
  choosingIn = null;
  chooserInput.value = "";
  chooserAt = 0;
  chooser.hidden = false;
  renderChooser();
  chooserInput.focus();
  void attempt(refreshSessions);
}

function closeChooser(): void {
  const card = choosingFor;
  choosingFor = null;
  chooser.hidden = true;
  if (card) (card === PAGE ? compose : cards.get(card))?.input.focus();
}

type Row = { title: string; where: string; choose: () => void };

function titleOf(session: Session): string {
  if (session.session === "new") return `New ${session.agent} session`;
  return session.title ?? session.session.slice(0, 8);
}

/** The worktrees, the last visited first, then the other directories that have sessions. */
function worktreeRows(): Row[] {
  const all = new Map(worktrees.map((w) => [w.dir, w]));
  for (const { dir } of sessions) {
    if (dir && worktreeOf(dir).dir === dir && !all.has(dir)) all.set(dir, worktreeOf(dir));
  }
  return [...all.values()].map((w) => ({
    title: w.name,
    where: shortDir(w.dir),
    choose: () => {
      choosingIn = w;
      chooserInput.value = "";
      chooserAt = 0;
      renderChooser();
      chooserInput.focus();
    },
  }));
}

/** A new session of each agent in the worktree `tree`, then those it has. */
function sessionRows(tree: Worktree): Row[] {
  return sessions
    .filter((s) => s.session === "new" || (s.dir && worktreeOf(s.dir).dir === tree.dir))
    .map((s) => (s.session === "new" ? { ...s, dir: tree.dir } : s))
    .map((s) => ({
      title: titleOf(s),
      where: s.session === "new" ? "" : [s.agent, s.open && "open"].filter(Boolean).join(" · "),
      choose: () => choose(s),
    }));
}

/** The rows with every word typed, what was typed exactly first, then what starts with it. */
function found(): Row[] {
  const words = chooserInput.value.toLowerCase().split(/\s+/).filter(Boolean);
  const rows = choosingIn ? sessionRows(choosingIn) : worktreeRows();
  const typed = words.join(" ");
  // What was typed exactly first, then what starts with it, each in the order they were in.
  const rank = (row: Row) => {
    const title = row.title.toLowerCase();
    return title === typed ? 0 : title.startsWith(typed) ? 1 : 2;
  };
  return rows
    .filter((row) => {
      const text = `${row.title} ${row.where}`.toLowerCase();
      return words.every((word) => text.includes(word));
    })
    .map((row, i) => ({ row, i }))
    .sort((a, b) => rank(a.row) - rank(b.row) || a.i - b.i)
    .map(({ row }) => row);
}

function choose(session: Session): void {
  const key = choosingFor === DRAFT || choosingFor === PAGE ? url : choosingFor;
  if (key) chosen.set(key, session);
  closeChooser();
  render();
  if (onceChosen) void attempt(onceChosen);
}

/** Send a thread whose comment is waiting to the session chosen for it. */
async function sendWaiting(id: string): Promise<void> {
  const session = chosen.get(id);
  if (url === null || !session) return;
  threads = await host({ type: "send", url, threadId: id, session });
  render();
}

function renderChooser(): void {
  if (chooser.hidden) return;
  chooserInput.placeholder = choosingIn ? `Session in ${choosingIn.name}` : "Worktree";
  const rows = found();
  chooserAt = Math.max(0, Math.min(chooserAt, rows.length - 1));
  chooserList.replaceChildren(
    ...rows.map(({ title, where, choose }, i) => {
      const row = div(i === chooserAt ? "row selected" : "row");
      row.append(span("title", title));
      if (where) row.append(span("where", where));
      row.addEventListener("click", choose);
      return row;
    }),
  );
  chooserList.querySelector(".selected")?.scrollIntoView({ block: "nearest" });
}

/** Go back to the worktrees from the sessions of one, or close the chooser. */
function back(): void {
  if (!choosingIn) {
    closeChooser();
    return;
  }
  choosingIn = null;
  chooserInput.value = "";
  chooserAt = 0;
  renderChooser();
}

chooserInput.addEventListener("input", () => {
  chooserAt = 0;
  renderChooser();
});
chooserInput.addEventListener("keydown", (e) => {
  if (e.key === "Escape" || (e.key === "Backspace" && choosingIn && !chooserInput.value)) back();
  else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    chooserAt += e.key === "ArrowDown" ? 1 : -1;
    renderChooser();
  } else if (e.key === "Enter" && !e.isComposing) {
    found()[chooserAt]?.choose();
  }
});

// Page summary controls.

const shorterButton = document.getElementById("shorter") as HTMLButtonElement;
const longerButton = document.getElementById("longer") as HTMLButtonElement;
shorterButton.append(icon(SHORTER));
longerButton.append(icon(LONGER));

let summary: { blocks: Block[]; levels: Level[] } | null = null;
let level = 0;
let summarizing = false;

function renderSummaryTools(): void {
  const on = url !== null && isSupported(url);
  shorterButton.hidden = longerButton.hidden = !on;
  shorterButton.classList.toggle("busy", summarizing);
  shorterButton.disabled = summarizing || (summary !== null && level >= summary.levels.length);
  longerButton.disabled = summarizing || level === 0;
}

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
  const request = { url: page, blocks };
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

chrome.runtime.onMessage.addListener((message: FromContent | ComposeReady, sender) => {
  if (message.type === "composeReady") {
    if (message.tabId === tabId) void attempt(takeCompose);
    return;
  }
  if (sender.tab?.id !== tabId) return;
  switch (message.type) {
    case "hello":
      if (!samePage(message.url, url)) {
        setUrl(message.url);
      } else {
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

function tellOpen(tab: number): void {
  const port = chrome.runtime.connect({ name: `panel:${tab}` });
  port.onDisconnect.addListener(() => tellOpen(tab));
}

void (async () => {
  await attempt(takeTab);
  if (!draft) compose.input.focus();
  void attempt(refreshListeners);
  setInterval(() => {
    if (polling) void attempt(refresh);
    void attempt(refreshListeners);
  }, POLL_MS);
})();
