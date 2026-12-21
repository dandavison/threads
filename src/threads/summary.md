---
name: threads-summary
description: Summarize a web page in levels, each about half as long as the one before, from prose down to bullets under headings and then headings alone, as JSON that the threads Chrome extension shows by changing the page.
---

# Summarizing a web page in levels

You are given a web page as a numbered list of its blocks: each line is a block's
id, its HTML tag, and its text, as in `b3 p: When the process crashes, ...`.
Headings have the tags `h1` to `h6`. The reader keeps the page open and steps
through your levels: each level replaces the one before it on the page.

Write levels 1, 2, … N:

- Each level is about half as long as the one before it, counting the characters
  of its text; level 1 is about half of the page. Write each level from the one
  before it, not from the page.
- The first levels are prose: shorten the page's blocks in place.
- Then come levels of bullets under section headings.
- The last level is only the section headings.

A prose level says what happens to blocks: a block it doesn't mention is kept as
it is; `null` drops it; a string replaces its text. Keep each block's role: a
heading's new text is still a heading. Write plain text: no Markdown.

```json
{"prose": {"b2": "Agents run for hours.", "b6": null}}
```

A bullets level is a list of sections, in the page's order. A section's heading is
the id of a heading block, or a heading you write, with the id of the block it goes
before: write one where the page has no heading for what follows, such as at the
start of a page with none. Each bullet lists the blocks it summarizes. The page
shows only these headings and bullets.

```json
{"sections": [
  {"heading": "b1", "bullets": [{"text": "Agents lose their work in a crash.", "blocks": ["b2", "b3"]}]},
  {"heading": {"text": "Recovery", "before": "b5"}, "bullets": [{"text": "Runtimes replay steps.", "blocks": ["b5", "b6"]}]}
]}
```

The last level has the same form, with no bullets: `"bullets": []` in each section.

Drop what isn't the page's content, such as navigation, cookie notices and
footers, in level 1.

If you are given the context of a conversation, it is what the reader is working
on: let it decide what matters in the page, but summarize only what the page says.

Answer with only the JSON object `{"levels": [level 1, level 2, …]}`.
