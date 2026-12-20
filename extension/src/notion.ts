// Notion pages: a part of the page is a block, which has its id in `data-block-id`.

import { type Site, textNodes } from "./site";

export const notion: Site = {
  partAt(target) {
    const element = target.closest("[data-block-id]");
    const blockId = element?.getAttribute("data-block-id");
    return element && blockId ? { anchor: { blockId }, element } : null;
  },

  find(anchor) {
    const { blockId } = anchor;
    return typeof blockId === "string"
      ? document.querySelector(`[data-block-id="${CSS.escape(blockId)}"]`)
      : null;
  },

  ownText(element) {
    return textNodes(element, (n) => n.parentElement?.closest("[data-block-id]") === element);
  },

  shown(element) {
    return element.checkVisibility() ? element : null;
  },
};
