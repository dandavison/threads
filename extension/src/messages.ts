// Messages between the extension's content script, side panel and service worker, and to the
// native messaging host (`threads native-host`, in src/threads/browser.py).

/** A thread the person has started on a block but not yet written the first comment of. */
export type Compose = { url: string; blockId: string; text: string };

/** Where each thread's block is in the page's viewport, in the page's CSS pixels. */
export type Positions = {
  url: string;
  positions: Record<string, number | null>;
  viewportHeight: number;
  dpr: number;
};

/** Sent by the content script. */
export type FromContent =
  | ({ type: "compose" } & Compose)
  | ({ type: "positions" } & Positions)
  | { type: "hello"; url: string }
  | { type: "focus"; id: string };

/** Sent by the side panel to the content script: the block each thread is on. */
export type ToContent = {
  type: "anchors";
  anchors: { id: string; blockId: string }[];
  active: string | null;
};

/** Sent by the side panel to the service worker; the response is a Compose or null. */
export type TakeCompose = { type: "takeCompose"; tabId: number };

/** Sent by the service worker to the side panel. */
export type ComposeReady = { type: "composeReady"; tabId: number };

/** The id of the thread being composed. */
export const DRAFT = "draft";

/** Requests to the native host. Each is answered with the page's threads, or an error. */
export type HostRequest =
  | { type: "threads"; url: string }
  | { type: "comment"; url: string; blockId: string; body: string }
  | { type: "reply"; url: string; threadId: string; body: string };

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

export type HostThread = {
  id: string;
  /** The line of the pulled file the thread is on, or null if delta can't find it. */
  line: number | null;
  lineText: string | null;
  /** The block that wrote the line, or null if the line was edited since the pull. */
  blockId: string | null;
  comments: HostComment[];
};

export type HostResponse = { file: string; threads: HostThread[] } | { error: string };
