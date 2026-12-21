// Opens the side panel on a tab when the person alt-clicks a part of its page, and shows or hides
// it when they click the toolbar button or press its key (Alt-T, `_execute_action` in the
// manifest). Holds a new thread until the panel takes it. The panel is enabled only on the tabs it
// was opened on, so that it doesn't show on every tab.

import type {
  Compose,
  ComposeReady,
  FromContent,
  LinkReady,
  TakeCompose,
  TakeLink,
} from "./messages";

const pending = new Map<number, Compose>();
/** Links to add to a tab's conversation, until its panel takes them. */
const links = new Map<number, string>();

const ADD_LINK = "add-link";

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({
    id: ADD_LINK,
    title: "Add this link to the threads conversation",
    contexts: ["link"],
  });
});

// The menu item is a click, so the panel can open: it adds the link to its conversation.
chrome.contextMenus.onClicked.addListener((info, tab) => {
  if (info.menuItemId !== ADD_LINK || tab?.id === undefined || !info.linkUrl) return;
  links.set(tab.id, info.linkUrl);
  openPanel(tab.id);
  const ready: LinkReady = { type: "linkReady", tabId: tab.id };
  // Rejects when the panel was closed: it takes the link when it opens.
  chrome.runtime.sendMessage(ready).catch(() => {});
});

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
  (
    message: FromContent | TakeCompose | TakeLink,
    sender,
    sendResponse: (c: Compose | string | null) => void,
  ) => {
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
    } else if (message.type === "takeLink") {
      sendResponse(links.get(message.tabId) ?? null);
      links.delete(message.tabId);
    }
  },
);
