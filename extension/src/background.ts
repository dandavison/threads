// Opens the side panel when the person alt-clicks a block of a page, and holds the new thread until the
// panel takes it.

import type { Compose, ComposeReady, FromContent, TakeCompose } from "./messages";

chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true });

const pending = new Map<number, Compose>();

chrome.runtime.onMessage.addListener(
  (message: FromContent | TakeCompose, sender, sendResponse: (c: Compose | null) => void) => {
    if (message.type === "compose" && sender.tab?.id !== undefined) {
      const { type: _, ...compose } = message;
      pending.set(sender.tab.id, compose);
      chrome.sidePanel.open({ windowId: sender.tab.windowId });
      const ready: ComposeReady = { type: "composeReady", tabId: sender.tab.id };
      // Rejects when the panel was closed: it takes the thread when it opens.
      chrome.runtime.sendMessage(ready).catch(() => {});
    } else if (message.type === "takeCompose") {
      sendResponse(pending.get(message.tabId) ?? null);
      pending.delete(message.tabId);
    }
  },
);
