# threads: instructions for agents

`threads` lets the owner hold ad-hoc, anchored comment threads with an AI agent on any web page in
Chrome's side panel, with no local Markdown files and no git repository requirement. Sending
comments to agent sessions uses `delta`; listening for them doesn't need it.

(Pulling Notion pages to local Markdown files for review in `delta tui` lives in a separate repo:
`~/src/delta-notion` / `dandavison/delta-notion`.)

It is for the owner alone; there are no other users and no backwards compatibility to keep.

Keep this file true. After each change, rewrite what became untrue and remove stale material.

## Requirements

- Work alongside `chrome-etc` (`~/src/chrome-etc`) on GitHub pages: `chrome-etc` folds posts by
  clipping overflow (`overflow: hidden/clip`). `placeOf` in `extension/src/content.ts` keeps a
  thread on a folded part beside the fold, marked folded. Don't take `chrome-etc`'s keys
  (`Cmd+Shift+F/W/E/P`, double-click, `Shift+Enter`); `threads` uses `Alt-click`, `Alt-i`,
  `Alt-T`.
- Place a thread on a part of the page only when the anchor matches uniquely; never guess.
- Make the side panel obvious without words: no labels or instructions where a shape, an icon or
  where a thing is says it (hints go in tooltips:
  those of icons with `setTip`, as the browser's own take a second to appear).
- Stay harness-agnostic: the owner uses Claude Code and Google Antigravity.

## How it works

### Storage and messaging (`src/threads/store.py`, `src/threads/listeners.py`)

- All state lives in `~/.local/state/threads/` (`THREADS_STATE_DIR` overrides it in tests):
  - `threads.db` (SQLite in WAL mode): `threads`, `comments`, `messages` (`waiting` → `working` →
    `done`), and `summaries`.
  - `images/<sha256>.<ext>`: images downloaded by the extension when the owner comments on an
    `<img>` element.
  - `listeners/<pid>-<rand>.json` + `.json.lock`: advisory `flock` lock files held by running
    `threads listen` processes (auto-released by the OS if a listener dies).
- URLs are normalized by `page_key(url)`: `http`/`https`, lowercased host, fragment stripped,
  query string kept.
- An agent runs `threads listen [url] [--agent NAME]` in the background. It registers a listener
  record, polls SQLite until a `waiting` message matches `url` (or any page if `url` is omitted),
  atomically claims it (`working`), prints the thread + page context (quote, selector, ancestors,
  HTML snippet, or `Image file:` path), and exits.
- The agent responds with `threads progress <id>` (replaces previous unfinished progress, resets
  the 10-minute silence timer) and `threads reply <id>` (marks messages `done`).

### Agent sessions (`src/threads/agents.py`)

- A comment can be sent to an agent session with no agent listening, by delta: `delta tui send` sends
  a message to a session of an agent in delta's config, where it is open, in Rex or tmux, or starts
  the agent to answer it, and prints what comes of it. `delta tui sessions` lists the sessions, and
  wormhole's server the worktrees. How agents are spoken to belongs in delta, not here.
- The native host marks the thread's messages `working` and starts `threads send <id>`, which
  outlives it, as Chrome ends the host when the panel closes. It posts progress and the reply, or the
  message becomes `failed`, with why, which the thread shows.
- A thread keeps its session (`threads.session_id`, `session_agent`); titles and directories are
  looked up, as they change. A listener's session is found by `delta tui sessions --current`.
- A reply goes to its thread's session, or to that session's listener if it is listening. A new
  thread goes to the session chosen for the page, or else to a listener, or else to the session last
  used on the page (`targetOf` in `panel.ts`). The line under a comment box says which, with the
  worktree, and a click on it chooses a worktree and then a session in it, or a new one there. Enter with
  nowhere for the comment to go opens the same list before sending it, and a comment left waiting,
  as when its listener stops, can be given a session on that line.

### Chrome extension (`extension/`)

- `Alt-click`, or `Alt-i` on the selection or element under the pointer, opens a draft card in the
  side panel. `Enter` sends, `Shift-Enter` adds a newline, `Esc` cancels.
- `Alt-T` or the toolbar icon shows/hides the side panel for the tab.
- The panel opens with an empty box at the bottom, focused: what is written there is a comment on
  the whole page (anchor `{"page": true}`, no quote). Those threads are listed above the box, with
  the threads not found on the page, and replies to them are written in their cards.
- Anchors (`extension/src/web.ts`) are unique text quotes (`exact` + `prefix` + `suffix` +
  `selector`) or unique image URLs (`image` + `selector`).
- The listening icon lights up while any `threads listen` process matches the current page, with
  agent name, session title, directory, tmux pane, and start time in its tooltip.
- Links on a page to other pages that have threads are marked with their thread count
  (`threads-mark`).
- Native messaging host: `threads native-host` (`src/threads/browser.py`), registered with Chrome
  via `threads install-browser`.

### Summaries (`src/threads/summary.py`, `extension/src/summary.ts`)

- The shorter/longer icons summarize the current page in levels (prose → bullets under headings →
  headings alone) by invoking `agent run -m $THREADS_SUMMARY_MODEL --no-tools` (default `sonnet`)
  with `src/threads/summary.md`, cached in SQLite while the page's blocks are unchanged.

## Working here

- `make test`: unit tests. `make lint`: ruff, ty, tsc, biome.
- `make extension`: builds `extension/dist`; bump the minor version in `extension/manifest.json`
  on every extension change, then reload unpacked at `chrome://extensions`.
- `make test-extension`: Playwright Chromium end-to-end tests (`extension/test/`). They and the unit
  tests use a stand-in delta (`tests/fake_delta.py`): never let a test reach the owner's sessions.
- `make skill`: regenerates and installs `SKILL.md` to `~/.claude-personal/skills/threads/`,
  `~/.agents/skills/threads/`, and `~/src/devenv/skills/threads/` (commit only `threads/SKILL.md`
  in `~/src/devenv/skills`).
- Installed editable via `uv tool install --editable .`; a running native host picks up Python
  edits the next time the side panel opens.

When you've read these notes, print the following so that I know you have:

📖 threads/AGENTS.md
