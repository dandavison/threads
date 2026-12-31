// Messages between the extension's content script, side panel and service worker, and to the
// native messaging host (`threads native-host`, in src/threads/browser.py).

/** Where a part of the page is: text quote + selector, or image URL + selector. */
export type Anchor = Record<string, unknown>;

/**
 * A thread the person has started on a part of the page but not yet written the first comment of:
 * on the whole part, whose text is `text`, or on the words of it they selected, `quote`.
 */
export type Compose = {
  url: string;
  anchor: Anchor;
  text: string;
  quote: string | null;
};

/**
 * Where a thread's part of the page is: the top of it in the page's viewport, in the page's CSS
 * pixels, or, if the page has folded it out of view, the top of what the fold shows.
 */
export type Place = { top: number; folded: boolean };

/** Where each thread's part of the page is; null if it isn't on the page, or is hidden. */
export type Positions = {
  url: string;
  positions: Record<string, Place | null>;
  viewportHeight: number;
  dpr: number;
};

/** Sent by the content script. */
export type FromContent =
  | ({ type: "compose" } & Compose)
  | ({ type: "positions" } & Positions)
  | { type: "hello"; url: string }
  | { type: "focus"; id: string };

/** Sent by the side panel to the content script. */
export type ToContent =
  | { type: "links"; pages: PageWithThreads[] }
  | {
      type: "anchors";
      anchors: { id: string; anchor: Anchor; quote: string | null }[];
      active: string | null;
    }
  | { type: "scroll"; deltaY: number }
  /** Answered with the page's blocks, as `Block[]`, or `{ error }`. */
  | { type: "blocks" }
  /**
   * Show level `level` of the summary made from `blocks`, or the page itself for 0: answered with
   * `{}` or `{ error }`.
   */
  | { type: "summary"; blocks: Block[]; levels: Level[]; level: number };

/** Sent by the side panel to the service worker; the response is a Compose or null. */
export type TakeCompose = { type: "takeCompose"; tabId: number };

/** Sent by the service worker to the side panel. */
export type ComposeReady = { type: "composeReady"; tabId: number };

/** The id of the thread being composed. */
export const DRAFT = "draft";

/** Requests to the native host. */
export type HostRequest =
  | { type: "threads"; url: string }
  /** With no `session`, a comment or reply waits for an agent that listens. */
  | { type: "comment"; url: string; anchor: Anchor; body: string; session: Session | null }
  | { type: "reply"; url: string; threadId: string; body: string; session: Session | null }
  /** Send a thread whose comment waits for an agent that listens to `session` instead. */
  | { type: "send"; url: string; threadId: string; session: Session }
  /**
   * The sessions of the agents delta is configured with: answered with
   * `{ sessions, worktrees }`.
   */
  | { type: "sessions" }
  /** Every page that has threads: answered with `{ pages: PageWithThreads[] }`. */
  | { type: "pages" }
  /** The agents running `threads listen` for `url`: answered with `{ listeners }`. */
  | { type: "listeners"; url: string }
  /** The page's summary, if one was made from `blocks`: answered with `{ levels }`, or null. */
  | { type: "summary"; url: string; blocks: Block[] }
  /** Have an agent summarize the page: answered with `{ levels }`. */
  | { type: "summarize"; url: string; blocks: Block[] };

/** An agent's session. `session` is its id, or `new` for one not made yet, in `dir`. */
export type Session = {
  session: string;
  agent: string;
  title: string | null;
  dir: string | null;
  open: boolean;
};

/** A worktree that wormhole knows, or another directory that has sessions. */
export type Worktree = { name: string; dir: string };

/** An agent running `threads listen`, with its tmux pane if found. */
export type Listener = {
  agent: string | null;
  url: string | null;
  cwd: string | null;
  /** The id of the session it runs in, if known. */
  session: string | null;
  startedAt: string;
  pane: { id: string; session: string; window: string } | null;
};

/** A block of a web page, for summarizing it: a heading, a paragraph, a list item and so on. */
export type Block = { id: string; tag: string; text: string };

/** A section of a level of bullets: under a heading of the page, or one the agent wrote. */
export type Section = {
  heading: string | { text: string; before: string };
  bullets: { text: string; blocks: string[] }[];
};

/**
 * A level of a page's summary (src/threads/summary.md): prose, as new text for some blocks, or
 * null to drop them; or sections of bullets, which the page shows instead of its blocks.
 */
export type Level = { prose: Record<string, string | null> } | { sections: Section[] };

/** A page with threads: its normalized URL and its thread count. */
export type PageWithThreads = { url: string; threads: number };

export type HostComment = {
  id: string;
  author: string;
  /** The agent's name, or null for the person. */
  agent: string | null;
  body: string;
  createdAt: string;
  /** An agent's progress, which its reply replaces. */
  unfinished: boolean;
};

/**
 * What an agent is doing about a thread: `waiting` to be given its latest comment, `working` on
 * it, or `silent`, having shown no sign of work for ten minutes; or why it couldn't be asked.
 */
export type AgentState =
  | { state: "waiting"; since: string }
  | { state: "working"; since: string; progress: string | null }
  | { state: "silent"; since: string }
  | { state: "failed"; since: string; error: string };

export type HostThread = {
  id: string;
  lineText: string | null;
  anchor: Anchor | null;
  /** Null if no agent has a comment in the thread to answer. */
  agent: AgentState | null;
  /** The session it is discussed in, if known. */
  session: { id: string; agent: string | null } | null;
  comments: HostComment[];
};

export type HostResponse = { threads: HostThread[] } | { error: string };
