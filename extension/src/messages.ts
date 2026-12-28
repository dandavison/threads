// Messages between the extension's content script, side panel and service worker, and to the
// native messaging host (`threads native-host`, in src/threads/browser.py).

/**
 * Where a part of the page is, as the native host and the page's site (src/notion.ts,
 * src/github.ts) both understand it.
 */
export type Anchor = Record<string, unknown>;

/** Which content script adapter finds anchors on the page. */
export type SiteName = "notion" | "github" | "web";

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

/**
 * Sent by the side panel to the content script: the part of the page each thread is on, or a
 * scroll of the page by the wheel over the panel, answered with whether the page scrolled.
 */
export type ToContent =
  | { type: "links"; pages: PageInConversation[] }
  | {
      type: "anchors";
      site: SiteName | null;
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

/** Sent by the side panel to the service worker; the response is a link's URL or null. */
export type TakeLink = { type: "takeLink"; tabId: number };

/** Sent by the service worker to the side panel: a link to add to its conversation waits. */
export type LinkReady = { type: "linkReady"; tabId: number };

/** The id of the thread being composed. */
export const DRAFT = "draft";

/** Requests to the native host. Each is answered with the page's threads, or an error. */
export type HostRequest =
  | { type: "threads"; url: string }
  /**
   * `repo` is the repo of the conversation the side panel is in, in which a web page with no
   * threads yet gets its file.
   */
  | { type: "comment"; url: string; anchor: Anchor; body: string; repo: string | null }
  | { type: "reply"; url: string; threadId: string; body: string }
  /** Add a link to the conversation in `repo`, so that its page finds it from anywhere. */
  | { type: "attach"; url: string; repo: string | null }
  /** Every web page in a conversation: answered with `{ pages: PageInConversation[] }`. */
  | { type: "pages" }
  /** The agents listening to the conversation in `repo`: answered with `{ listeners }`. */
  | { type: "listeners"; repo: string }
  /** The page's summary, if one was made from `blocks`: answered with `{ levels }`, or null. */
  | { type: "summary"; url: string; blocks: Block[]; repo: string | null }
  /** Have an agent summarize the page, which takes minutes: answered with `{ levels }`. */
  | { type: "summarize"; url: string; blocks: Block[]; repo: string | null };

/**
 * An agent running `delta tui threads listen` in the conversation's repo, which delivers the
 * comments sent from the panel to it; with the tmux pane it runs in, if it is found.
 */
export type Listener = {
  agent: string | null;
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

/** A web page in a conversation: its URL without the fragment, its repo, and its threads. */
export type PageInConversation = { url: string; repo: string; threads: number };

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
 * it, or `silent`, having shown no sign of work for ten minutes. delta can't tell an agent that
 * stopped from one working without reporting progress.
 */
export type AgentState =
  | { state: "waiting"; since: string }
  | { state: "working"; since: string; progress: string | null }
  | { state: "silent"; since: string };

export type HostThread = {
  id: string;
  /** The line of the pulled file the thread is on, or null if delta can't find it. */
  line: number | null;
  lineText: string | null;
  /** The part of the page the line came from, or null if the line was edited since the pull. */
  anchor: Anchor | null;
  /** Null if no agent has a comment in the thread to answer. */
  agent: AgentState | null;
  comments: HostComment[];
};

/** `repos` is the repo, or repos, the page's files are in: the conversation's. */
export type HostResponse =
  { site: SiteName; files: string[]; repos: string[]; threads: HostThread[] } | { error: string };
