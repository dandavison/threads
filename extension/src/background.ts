// Opens the side panel on a tab when the person alt-clicks a part of its page, and shows or hides
// it when they click the toolbar button or press its key (Alt-T, `_execute_action` in the
// manifest). Holds a new thread until the panel takes it. The panel is enabled only on the tabs it
// was opened on, so that it doesn't show on every tab.

import type { Compose, ComposeReady, FromContent, TakeCompose } from "./messages";

const pending = new Map<number, Compose>();

/** Open the panel on a tab. Must be called while handling the person's click. */
function openPanel(tabId: number): void {
  // Not awaited: Chrome lets the panel open only during the click that asked for it.
  chrome.sidePanel.setOptions({ tabId, path: "panel.html", enabled: true });
  chrome.sidePanel.open({ tabId });
}

/**
 * The tabs whose panel is open: each open panel keeps a port to this service worker, named for its
 * tab, and connects again if Chrome restarts the worker.
 */
const open = new Set<number>();

chrome.runtime.onConnect.addListener((port) => {
  const tabId = Number(port.name.replace(/^panel:/, ""));
  if (!port.name.startsWith("panel:") || Number.isNaN(tabId)) return;
  open.add(tabId);
  port.onDisconnect.addListener(() => open.delete(tabId));
});

chrome.action.onClicked.addListener((tab) => {
  if (tab.id === undefined) return;
  if (open.has(tab.id)) {
    // Chrome has no call to close a side panel: switching it off for the tab closes it.
    chrome.sidePanel.setOptions({ tabId: tab.id, enabled: false });
  } else {
    openPanel(tab.id);
  }
});

chrome.runtime.onMessage.addListener(
  (message: FromContent | TakeCompose, sender, sendResponse: (c: Compose | null) => void) => {
    if (message.type === "compose" && sender.tab?.id !== undefined) {
      const { type: _, ...compose } = message;
      pending.set(sender.tab.id, compose);
      openPanel(sender.tab.id);
      const ready: ComposeReady = { type: "composeReady", tabId: sender.tab.id };
      // Rejects when the panel was closed: it takes the thread when it opens.
      chrome.runtime.sendMessage(ready).catch(() => {});
    } else if (message.type === "takeCompose") {
      sendResponse(pending.get(message.tabId) ?? null);
      pending.delete(message.tabId);
    }
  },
);
