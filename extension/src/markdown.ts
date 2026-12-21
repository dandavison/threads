// Comments are Markdown, rendered as GitHub renders a comment, with code highlighted. A comment can
// contain any HTML, an agent's included, so what Markdown makes of it is sanitized.

import DOMPurify from "dompurify";
import hljs from "highlight.js/lib/common";
import { marked } from "marked";

/** As in a GitHub comment, a line break in a paragraph is shown. */
marked.use({ gfm: true, breaks: true });

export function markdown(className: string, text: string): HTMLElement {
  const el = document.createElement("div");
  el.className = className;
  el.innerHTML = DOMPurify.sanitize(marked.parse(text, { async: false }));
  return finish(el);
}

/**
 * A line of Markdown, such as the line of a file a thread is on, as one line of text: without the
 * marker of the list item, heading or quote it starts, and with its emphasis, code and links.
 */
export function markdownLine(className: string, line: string): HTMLElement {
  const el = document.createElement("div");
  el.className = className;
  const text = line.replace(/^\s*(?:(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?|#{1,6}\s+|>\s?)+/, "");
  el.innerHTML = DOMPurify.sanitize(marked.parseInline(text, { async: false }));
  return finish(el);
}

function finish(el: HTMLElement): HTMLElement {
  for (const code of el.querySelectorAll<HTMLElement>("pre code")) {
    // A code block in a language highlight.js doesn't know, such as d2, is left as it is.
    const language = /\blanguage-(\S+)/.exec(code.className)?.[1];
    if (language === undefined || hljs.getLanguage(language)) hljs.highlightElement(code);
  }
  // In the side panel, a link would open in the panel.
  for (const a of el.querySelectorAll("a")) {
    a.target = "_blank";
    a.rel = "noopener noreferrer";
  }
  return el;
}
