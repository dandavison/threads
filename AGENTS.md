# threads: instructions for agents

`threads` pulls a Notion page to a Markdown file in a git repository, and pushes edits back as
changes to just the blocks edited. The owner reviews the files in delta tui. A Chrome extension
(`extension/`) shows the file's delta threads beside the Notion page's blocks, and starts and
answers them there. It is for the owner alone; there are no other users and no backwards
compatibility to keep.

Keep this file true and short: after each change, rewrite what it made untrue, and add only what a
new agent in this repo would need but could not learn from the code and tests. Remove anything the
code or a test now makes plain, and anything that no longer matters.

## What must never happen

- Overwriting an edit someone made in Notion, the owner's or anyone's.
- Detaching or deleting a comment thread, or turning a live mention into plain text.

The code refuses instead (`plan.py`, `sync.check_unchanged_since_planned`), and the tests check it.
Never weaken a refusal to make something work; tell the owner what was refused and why.

## Working here

- `make test`: unit tests, under a second. `make lint`: ruff and ty.
- `make test-notion`: creates and edits pages in Notion, about 15 minutes. Run it in the background
  and watch its output; piping it through `tail` shows nothing until it ends. Its pages go under
  "notion tests" in the owner's private page "Imported"; a test's page is archived if it passes.
- Never push to a real shared page to test something. Use `threads push --dry-run`, or a page under
  "notion tests". A pull only reads Notion, but it overwrites the file.
- `threads --agent-instructions` prints the skill, generated from `src/threads/skill.md` and the
  commands' help. After changing either, run `make skill` and commit the owner's copy in
  `~/src/devenv/skills/threads/SKILL.md` (that repo has other uncommitted work of the owner's; commit
  only that file).
- The command is installed with `uv tool install --editable .`, so edits take effect at once.
- The extension: `make extension` builds it into `extension/dist`; the owner loads `extension/`
  unpacked in Chrome, and reloads it there after a build. `threads install-browser` registers
  `threads native-host` with Chrome, which starts it while the extension's side panel is open
  (`src/threads/browser.py`).
- The extension and `make test` need a delta with `delta tui threads show --json` and
  `--message` on `threads comment` and `threads reply`.

## Notion's private API, as found by experiment

- Authentication is the `token_v2` cookie of a Chrome profile (`api.Session.from_chrome`).
- Every block's text is held as a CRDT (`crdt_data`), but a plain `set` of
  `properties.title` works: Notion updates the CRDT, and the block keeps its id.
- A comment thread is a `discussion` record listed in its block's `discussions`. A thread on some
  text also marks that text with `["m", discussion_id]` in the block's title, and keeps the text in
  `context`. Editing the title without the mark detaches the thread.
- Decorations can have several arguments, e.g. a page mention is `["p", page_id, space_id]`; keep
  every one (`richtext.JSON`).
- A block's `version` rises with every change to it; a page's also rises when a block is added
  under it. No conditional write is known, so a write at the same moment as push's last check can
  still be lost.
- `format.toggleable` on a paragraph is ignored by Notion; only headings toggle.
- A database page's parent is a `collection`; its properties are keyed by ids in the
  collection's `schema`.
- `loadPageChunk` leaves out the blocks of collapsed toggles, so pages are loaded with
  `syncRecordValues`, level by level.
- Notion's own Markdown export (the owner's `notion-fetch` in `~/src/devenv/tools`) is a useful
  independent check of what a page holds.

## The owner's setup

- delta tui runs `threads sync --pause {file}` in a tmux popup on ctrl+p, set in
  `~/src/devenv/dotfiles/delta/delta.gitconfig` and `delta-recommended.gitconfig`. In a git config
  value, unescaped `"` is removed and an unquoted `;` starts a comment, so keep shell syntax out of
  bindings; add an option to `threads` instead, as `--pause` was.
- Pull imports the page's comment threads into delta tui's workspace threads with
  `delta tui threads import`; delta tui never writes to Notion, and nothing posts a local reply
  back to Notion.
- delta tui's `I` draws a code block as an image when its fence's language has an
  `image-command`; that is why pull writes a diagram's source as a `d2` block.

## Not built

- GitHub issues, as a second kind of page to pull, push and comment on.
- After a write, checking that each block's version rose only by push's own write, to report a
  concurrent edit that was overwritten.
- Posting a reply written in delta tui to its Notion thread.
- Adding toggles, tables, images or nested blocks; editing tables, images and callouts.
- Diagrams in languages other than d2 (pull assumes a diagram's source is d2).
- A command for a page's version history (`notion-fetch-to-repo` in `~/src/devenv/tools` does it).
