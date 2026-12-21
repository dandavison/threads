# threads: instructions for agents

`threads` pulls a Notion page or GitHub issue to a Markdown file in a git repository, and pushes
edits back. The owner reviews the files in delta tui. A Chrome extension (`extension/`) shows the
file's delta threads beside the parts of the page they came from, and starts and answers them
there, on those pages and on any other web page. Each kind of page is a backend
(`src/threads/backend.py`; `notion/`, `github/`, `ctx.py`, `web.py`). It is for
the owner alone; there are no other users and no backwards compatibility to keep.

This project is brainstorming by prototyping. Code that exists is not a reason to keep a design:
rewriting is cheap, so propose the best design, and rewrite what stands in its way.

Keep this file true and short: after each change, rewrite what it made untrue, and add only what a
new agent in this repo would need but could not learn from the code and tests. Remove anything the
code or a test now makes plain, and anything that no longer matters.

## Requirements

- The extension must work alongside the owner's own Chrome extension, chrome-etc
  (`~/src/chrome-etc`), on GitHub issue pages. It stays a separate extension; don't move its code
  here. It changes those pages, so check any change to how threads reads or marks up GitHub's page
  against what it does:
  - it folds every post to its first lines when the page loads (vertically, and wide content
    horizontally), by clipping the post: a thread on a folded part stays beside the post, marked
    folded, until the post is unfolded;
  - its full-width mode removes GitHub's sidebars;
  - it draws a d2 code block as a diagram and hides the code block: the thread is beside the
    diagram;
  - it edits comments in place: double-click, a pencil button, Shift+Enter, and rich-text mode.

  It uses Cmd+Shift+F, Cmd+Shift+W, Cmd+Shift+E and Cmd+Shift+P, and double-click and Shift+Enter
  on a comment. threads uses Alt-click; don't take chrome-etc's keys or clicks.
- A thread is placed on a part of the page only when the mapping is certain: otherwise it is listed
  as not shown, and a comment is refused with an error saying what to do. Never place on a guess.
- The side panel's look is minimal, with icons rather than words for its controls: keep it so.
- delta is one interface to the threads, not their backbone. Agents are reached through delta's
  messages for now; the owner plans a session inbox in `~/src/agent-tools` that would replace that.

## Handoff: where the work is

- The browser comments depend on delta-tui changes on its `main`, not yet in a published delta:
  `threads comment` and `threads reply` with `--message`, and `threads show --json`, whose format
  delta-tui defines in the `Shown` types (`src/threads/workspace.rs`) and its AGENTS.md allows
  programs to read. What an agent is doing about a thread is derived in delta (`agent_work`): a
  message `waiting` to be given to an agent, or an agent `working` on one, with when it last showed
  it was working. The owner's `delta` is built with `cargo build --release --config
  'patch.crates-io.delta-tui.path="/Users/dan/src/delta-tui"'` in `~/src/delta`; rebuild it after
  delta-tui changes. Land delta-tui work with the land skill.
- The owner uses the extension on Notion pages and GitHub issues. On Notion it relies on every
  block having a `data-block-id`. On GitHub, its rule for finding a post's blocks matched
  `blocks()` for every post of seven public delta issues, as GitHub serves them; check that first
  if a GitHub thread is misplaced. An element that clips what overflows it folds a part out of
  view; one that scrolls, as Notion's page does, hides nothing (`content.ts`, `placeOf`).
- Threads live only in delta, on the pulled files: the extension never stores anything. The native
  host finds a page's files by the page in the `notion-url:`, `github-url:` or (ctx's) `link:`
  frontmatter of files under `~/src` (`rg`), and keeps the result only in memory while the side
  panel is open.
- A thread is on a line of the file. Alt-click gives an anchor, which the backend maps to a line
  of the pull's snapshot, and follows through edits since the pull; a line edited since the pull
  is on no part of the page, and the panel lists its thread as not shown. A Notion anchor is a
  block id. A GitHub anchor is a post, the index of a block in it, and the block's text, which
  must be similar to the pulled block's (`github/blocks.py`); GitHub's page has no line numbers.
- A thread can be on selected words of a part: the panel starts its first comment with a quote of
  them (`> words`), and the page highlights their first occurrence in the part.
- The panel shows each thread's agent as delta says (`browser.agent_state`): waiting, working
  (the card pulses), or silent after ten minutes without a sign of work. Neither delta nor threads
  can tell an agent that stopped from one working without reporting progress.
- A GitHub issue fetched by ctx (`~/src/ctx`) into a context repo is a page too (`ctx.py`), held
  in one file per post, found by its frontmatter `link`; the file as last committed stands for
  the pull. threads never pulls or pushes ctx's files. A page both pulled with threads and fetched
  by ctx, or a post in two context repos, is refused: the native host can show one set of files.
- Any other web page (`web.py`, `extension/src/web.ts`) is not pulled: the native host keeps a
  file for it, `pages/<host>/<path>.md`, in the repo of the conversation the side panel is in (the
  repo of the last page in that tab that had threads, which the panel remembers while open, or
  else that of the tab that opened it, as a link opened in a new tab is, found again from the
  opener's page). The
  file records each part commented on: its text with the text around it and a CSS selector, which
  must pick out one place on the page, and what the page showed there, for the agent. The thread is
  on the line quoting the part. This restores what domio (`~/src/domio`, the first prototype) did
  before threads moved onto delta.
- A link's right-click menu has "Add this link to the threads conversation": it starts the linked
  page's file in the tab's conversation, so that the page finds the conversation from any tab,
  window or Chrome profile (the owner reads Hacker News in one profile and GitHub in another).
- Links on a page to web pages in a conversation are marked with their thread count, or a dot for
  a page added with none yet (`threads-mark` elements after the link). The panel asks the native
  host for those pages, which searches `~/src`, when a page opens and when a thread starts, not as
  it polls. GitHub and Notion render with React: if one misbehaves, suspect the marks first.
- Alt-i does what Alt-click does, on the selection's part or the part under the pointer, as `i`
  comments in delta tui. Both open a box on the page for the thread's first comment: Chrome gives
  a side panel no way to take the keyboard from the page, so a box in the panel can't be focused.
  The box is a plain text field in the page, not in a shadow root, so that chrome-etc's keys see the
  person is typing.
- The toolbar button and Alt-T (the manifest's `_execute_action`) show or hide the side panel for
  the tab. Chrome opens a side panel only in response to the person's click or key, so the panel
  can't open by itself when a page has threads.
- Agents answer browser comments with the delta skill: `delta tui threads listen --workspace` in
  the repo of the pulled file.

## What must never happen

- Overwriting an edit someone made in Notion or on GitHub, the owner's or anyone's.
- Detaching or deleting a comment thread, or turning a live mention into plain text.

The code refuses instead (`notion/plan.py`, `notion/sync.check_unchanged_since_planned`,
`github/backend.push`), and the tests check it. GitHub has no conditional update, so an edit made
on GitHub between push's check and its write is lost.
Never weaken a refusal to make something work; tell the owner what was refused and why.

## Working here

- `make test`: unit tests, a few seconds. `make lint`: ruff and ty, and tsc and biome for the
  extension.
- `make test-extension`: drives the extension headlessly in Playwright's bundled Chromium
  (`extension/test/`), as chrome-etc's tests do. `conversation.ts` runs a conversation end to end,
  with this checkout's native host registered in the test's Chrome profile and searching only the
  test's directory (`THREADS_SEARCH_ROOT`). A test can't reach the real side panel, so it opens the
  panel as a page for the tab (`panel.html?tab=<id>`) and stops the extension opening the real one.
  The tests need the `delta` on the PATH. Add a test here for each change to how the extension
  behaves in the browser.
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
- Every commit that changes the extension bumps the minor version in `extension/manifest.json`,
  and is followed by `make extension`, so that `extension/dist` is what the owner reloads.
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

- Adding or deleting a GitHub comment from the file; pull requests.
- After a write, checking that each block's version rose only by push's own write, to report a
  concurrent edit that was overwritten.
- Posting a reply written in delta tui to its Notion thread.
- Adding toggles, tables, images or nested blocks; editing tables, images and callouts.
- Diagrams in languages other than d2 (pull assumes a diagram's source is d2).
- A command for a page's version history (`notion-fetch-to-repo` in `~/src/devenv/tools` does it).
