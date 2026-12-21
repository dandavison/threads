# threads: instructions for agents

`threads` lets the owner work on shared documents and web pages with an agent:

- It pulls a Notion page or GitHub issue to a Markdown file in a git repository, and pushes edits
  back without overwriting anyone else's. The owner reviews the files in delta tui.
- A Chrome extension (`extension/`) shows comment threads in a side panel beside the parts of a web
  page they are on, and lets the owner start and answer them there, on any web page. An agent
  answers.
- Each kind of page is a backend (`src/threads/backend.py`): a pulled Notion page
  (`notion/`), a pulled GitHub issue (`github/`), a GitHub issue that ctx fetched into a context
  repo (`ctx.py`), and any other web page (`web.py`).

It is for the owner alone; there are no other users and no backwards compatibility to keep.

This project is brainstorming by prototyping. Code that exists is not a reason to keep a design:
rewriting is cheap, so propose the best design, and rewrite what stands in its way.

Keep this file true. It may be long, but after each change rewrite what the change made untrue,
and remove what the code or a test now makes plain, or what no longer matters.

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
  on a comment. threads uses Alt-click, Alt-i and Alt-T; don't take chrome-etc's keys or clicks.
- A thread is placed on a part of the page only when the mapping is certain: otherwise it is listed
  as not shown, and a comment is refused with an error saying what to do. Never place on a guess.
- The side panel's look is minimal, with icons rather than words for its controls: keep it so.
- Nothing here may depend on one agent harness: the owner uses Claude Code and Google Antigravity.
- delta is one interface to the threads, not their backbone (see "Where this is going").
- A delta user must be able to talk to an agent with nothing but delta tui and the agent: no other
  process, not even one delta starts for them.
- Be cautious about stored state (indexes, caches, registries): derive what can be derived, and
  ask the owner before adding state to save time.

## How it works now

### Threads, files and anchors

- Threads are delta's workspace threads, on lines of the files a page is held in. The extension
  stores nothing. Each file is in a git repo under `~/src`; the native host finds a page's files
  by the page's URL in their frontmatter (`notion-url:`, `github-url:`, ctx's `link:`, or
  `page-url:`), with `rg`, and keeps what it finds only in memory while the side panel is open.
- A thread is on a line of a file. Alt-click gives an anchor, which the page's backend maps to a
  line; the line, in turn, maps back to an anchor that the page finds. A line edited since the
  pull is on no part of the page, and its thread is listed as not shown.
  - Notion: an anchor is a block id (`data-block-id`). The pull's snapshot (`.git/notion/…`)
    records which lines each block wrote, and the line is followed through edits since the pull
    (`lines.py`).
  - GitHub, pulled by threads: the issue's title, description and comments are one file, each
    post after a line such as `<!-- comment 101 by @dan -->`. An anchor is a post, the index of a
    block in it, and the block's text, which must be similar to the pulled block's
    (`github/blocks.py`, `extension/src/github.ts`): GitHub's page has no line numbers. That rule
    matched every post of seven public delta issues as GitHub serves them; check it first if a
    GitHub thread is misplaced.
  - GitHub, fetched by ctx (`~/src/ctx`): one file per post, found by its `link`; the file as last
    committed stands for the pull. threads never pulls or pushes ctx's files. A page both pulled
    and fetched, or a post in two context repos, is refused.
  - Any other web page: nothing is pulled. The native host keeps a file for the page,
    `pages/<host>/<path>.md`, in the repo of the conversation (below). The file records each part
    commented on: its text with the text around it and a CSS selector, which must pick out one
    place on the page, and what the page showed there, for the agent: its parent elements, HTML
    and the selected words. The thread is on the line quoting the part.
    An image is a part by itself, found by its `src`, which must be that of one image on the
    page: the side panel downloads it, with the extension's access to every site and the
    person's cookies, and the native host saves it in a directory beside the file, named after
    it, so that the agent can read it.
- A thread can be on selected words of a part: its first comment starts with a quote of them
  (`> words`), and the page highlights their first occurrence in the part.
- chrome-etc's folding clips a post: an element that clips what overflows it folds a part out of
  view, and the card stays beside the post, marked folded. An element that scrolls, as Notion's
  page does, hides nothing: a part scrolled out of view keeps its place off the screen
  (`content.ts`, `placeOf`).

### The conversation

- Agents are reached through delta's messages today: each comment and reply from the extension is
  a delta comment with `--message`, and an agent answers with the delta skill, running
  `delta tui threads listen` (in the background) in the repo of the page's file, then
  `threads progress` and `threads reply`. This only delivers between the agent's turns, cannot stop
  or redirect a turn, and reaches agents by repo, not by session (see "Where this is going").
- The repo a web page's comments go to is the conversation's: the repo of the threads of the last
  page in that tab that had any, which the panel remembers while open; or else that of the tab
  that opened it, as a link opened in a new tab is, found again from the opener's page, a few tabs
  back. A page's own file, once it has one, decides.
- A link's right-click menu has "Add this link to the threads conversation": it starts the linked
  page's file in the tab's conversation, so that the page finds the conversation from any tab,
  window or Chrome profile. The owner reads Hacker News in one Chrome profile and GitHub in
  another, and an extension can't open a tab in another profile.
- The panel shows what an agent is doing about each thread, as delta derives it
  (`browser.agent_state`): from the comment until the agent replies (waiting for an agent to be
  given it, then working) the card pulses and has no reply box; after ten minutes without a sign
  of work it says the agent is silent. Nothing can tell an agent that
  stopped from one working without reporting progress.
- The panel's listening icon is lit while an agent listens in the conversation's repo, and its
  tooltip says which agent, in which tmux session, window and pane, since when (`listeners.py`).
  It reads delta's listener records (`.git/delta/review/listeners/*.json`), which delta doesn't
  publish as an interface: a record counts only while its listener holds its lock file, and only
  on the repo's current branch. The pane is the one whose process is an ancestor of the listener's;
  the record's own `session` field is often missing.

### The extension

- Alt-click, or Alt-i on the selection's part or the part under the pointer (as `i` comments in
  delta tui), starts a thread with a card in the side panel, with a box for its first comment.
  Enter sends, Shift-Enter is a new line, Esc cancels. The person clicks the box to type: Chrome
  gives a side panel no way to take the keyboard from the page (focusing the box, even after
  `window.focus()`, leaves typing going to the page). The owner wants the box in the panel, not on
  the page, though the page has the keyboard. Forwarding the page's
  keys to the panel's box is possible, but fragile with IME and dead keys and next to chrome-etc's
  keys.
- The panel's visible text says what things are, never how to use them: hints go in tooltips
  (the owner's rule).
- The toolbar button and Alt-T (the manifest's `_execute_action`) show or hide the side panel for
  the tab. Chrome opens a side panel only in response to the person's click or key, so the panel
  can't open by itself when a page has threads; the owner thinks that would be annoying anyway.
  Chrome has no call to close a side panel: hiding switches the panel off for the tab.
- The panel is enabled only on the tabs it was opened on. Its cards are beside their parts of the
  page, scrolling with it (the wheel over the panel scrolls the page). Comments are rendered as
  Markdown with code highlighted, and sanitized (`markdown.ts`); a card's quote line is rendered
  as one line of Markdown.
- A card's chevron, or its quote, folds it to a line and back; the fold-all icon folds every card.
- Links on a page to web pages in a conversation are marked with their thread count, or a dot for
  a page added with none yet (`threads-mark` elements after the link). The panel asks the native
  host for those pages, which searches `~/src`, when a page opens and when a thread starts, not as
  it polls. GitHub and Notion render with React: if one misbehaves, suspect the marks first.
- The native host is `threads native-host` (`src/threads/browser.py`), which Chrome starts while
  the panel is open, over native messaging.

### Summaries of a web page

- On a web page (not a pulled Notion page or GitHub issue), the panel's shorter icon shows a
  summary of the page in levels, each about half as long as the one before: prose, then bullets
  under section headings, then the headings alone. The longer icon steps back to the page.
- The content script lists the page's blocks: the innermost headings, paragraphs, list items and
  so on that have text, in the page's one `main` or `article`, or else its body (`summary.ts`).
- The native host starts an agent for the request alone, without tools: the owner's
  `agent run`, with model `THREADS_SUMMARY_MODEL` (default `sonnet`), in the conversation's repo.
  The prompt is the skill `src/threads/summary.md` and the blocks, without the conversation's
  context: agents-on-temporal's `ctx render` is 1.4 MB, too much for each summary, and more than
  `agent run` can pass, since it gives the prompt to the harness as an argument. `summary.py` checks the answer (known blocks, each level 30–70% of
  the one before, the last only headings) and tells the agent what was wrong, up to three times.
  It took 14 s for a short page with `sonnet`. delta is not involved.
- The summary is kept beside the page's file (`<page>.summary.json`) with the blocks it was made
  from, and is shown only while the page has exactly those blocks.
- A level hides blocks (`data-threads-hidden`) and adds shallow copies of the page's own elements
  (`data-threads-summary`), so that the page's styles apply; nothing of the page is removed, and
  showing the page again removes only what was added. A thread on a hidden block is beside what
  stands in for it. A summary's text can't be commented on.
- If the panel closes while an agent writes a summary, the summary is lost.

## Where this is going

The owner's vision: use an agent to build a session with valuable context (with ctx, which renders
a context repo into a session), then talk to that session from any interface: the browser panel on
any page, delta tui, or anything else. You talk to a session, not to a repo, and from any harness.

Delivering through delta's `listen` is a workaround for an interactive harness having one input,
its terminal. It is why messages arrive only between turns, why nothing can stop or redirect a
turn, why agents are reached by repo, and why "working" is inferred from timestamps. delta should
become one interface; the inbox belongs with sessions (the owner's `~/src/agent-tools` has a
session index, `agent sessions`).

Research on how to reach a running session (December 2026, with sources):

- Claude Code
  - Channels: an MCP server pushes `notifications/claude/channel` into a running interactive
    session; notifications that arrive while it is busy are delivered together on its next turn.
    Research preview; custom channels need `--dangerously-load-development-channels`.
    https://code.claude.com/docs/en/channels-reference.md
  - Cross-session messaging (`SendMessage`, `ListAgents`): the receiving session reads a message
    between tool calls during a turn, or starts a turn if idle. The inbox socket is exposed to
    scripts (`CLAUDE_CODE_MESSAGING_SOCKET`), but its wire format is undocumented.
    https://code.claude.com/docs/en/cross-session-messaging.md
  - Agent SDK: streaming input takes new user messages during a turn (read after the current tool
    calls), and `interrupt()` ends a turn. https://code.claude.com/docs/en/agent-sdk/streaming-input.md
  - No documented way to interrupt an interactive session from outside, other than its keys.
  - No native ACP; Zed's adapter, `claude-agent-acp`, drives it over ACP.
- Google Antigravity
  - `agy acp` is an official ACP server: load, resume, list, fork, close, cancel and set_mode. It
    can't open conversations saved by the Antigravity app or IDE, and nothing documents attaching
    to a running conversation. https://antigravity.google/docs/cli/acp.md
  - MCP is supported, but server-initiated messages to the agent are not documented.
  - Unofficial: a bundled `agentapi send-message` reportedly delivers into a live session.
- ACP, the Agent Client Protocol (https://agentclientprotocol.com): a client starts or resumes a
  session, sends prompts, cancels a turn, and receives streamed updates. In v2 (preview since
  2026-11-20), a prompt sent while work is running is taken up or queued, not rejected;
  `claude-agent-acp` implements that (https://agentclientprotocol.com/rfds/v2/prompt.md). Whether
  `agy acp` does is unknown. Supported by Claude Code and Codex through adapters, and by Gemini CLI,
  OpenCode, OpenHands, Goose and Antigravity natively. A session has one client: several
  interfaces can't attach to one session started elsewhere.
- Patterns for several interfaces on one session: Microsoft's Agent Host Protocol is a host that
  owns the session (ACP to the agent) and shares it with any number of clients
  (https://microsoft.github.io/agent-host-protocol/guide/ahp-and-acp); OpenCode's `opencode
  serve` is an HTTP server shared by its TUI, web and IDE clients.
- A2A is for agents calling remote agents, not a person's inbox; no coding agent serves it.

An option, not decided by the owner: a small host process as the session inbox. It starts or
resumes an agent session over ACP (`claude-agent-acp` or `agy acp`, perhaps seeded with
`ctx render`), takes prompts and cancels from the browser panel and other interfaces, with what a
comment is about (the page, its part, a file's line), and streams the agent's progress back to all
of them. The agent would then be hosted by that process, not by the owner's interactive `claude`
or `agy` terminal. delta can't depend on it (see Requirements): delta tui must still reach an agent
by itself, through delta's messages as now or as an ACP client itself. How delta and such a host
would share one session is not worked out. Next step if the owner wants the host: prototype it
with both adapters, to check that a prompt sent mid-turn, and cancel, work in each.

Ideas discussed and not built, short of that:

- Choosing the session for a page from the panel: the running sessions from `agent sessions`, with
  delta's listener records in each session's repo to show which are listening. Searching all of
  `~/src` for listener records costs about 4 s of CPU.
- `threads attach <url>`, for an agent to put a page into its conversation.
- Stopping or redirecting an agent cooperatively: `threads progress` would print the person's new
  comments in the thread, and the skill would tell the agent to act on them. Sending Esc to the
  agent's tmux pane was rejected as hacky.
- One GitHub format for threads and ctx: threads' pull would write ctx's per-post files and
  frontmatter, and ctx would get Notion content from threads' renderer, which records which block
  wrote each line (ctx uses `notion-fetch`, Notion's own export, which doesn't).
- A count of threads on the toolbar icon: it needs a search of `~/src` on every page load, or an
  index; not wanted for now.

## delta-tui

The extension needs delta-tui changes that are on its `main` (`~/src/delta-tui`), not yet in a
published delta. The owner's `delta` (`~/bin/delta`) is built in `~/src/delta` with
`cargo build --release --config 'patch.crates-io.delta-tui.path="/Users/dan/src/delta-tui"'`;
rebuild it after delta-tui changes. Land delta-tui work with the land skill.

- `threads comment` and `threads reply` take `--message`, on every kind of thread: the comment,
  then a message asking an agent to respond, as saving with a message does in the TUI.
- `threads show --json` prints workspace threads in the format the `Shown` types define
  (`src/threads/workspace.rs`), the one JSON form of threads programs may read. delta-tui's
  AGENTS.md says so; it is gitignored there, so edit it in `~/src/delta-tui` without committing.
- What an agent is doing about a thread is derived in one function (`agent_work`), used by the
  TUI's pulse and the JSON: a message `waiting` to be given to an agent, or an agent `working` on
  one, with when it last showed it was working; the pulse times out from that. An agent's reply
  marks done the messages addressed to it, or to any agent, about the thread.
- `threads listen` in a repo with no remote, on its only branch, listens to workspace threads
  instead of failing.
- In delta-tui's full `make test`, two difftastic tests that time opening a diff under 450 ms can
  fail under load; they pass alone.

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
- Several agents often work here at once, each in a worktree of a `main__<name>` branch: use the
  land skill to create one and to land it on `main` as one squashed commit. Land each piece of
  work as soon as it is done and its tests pass, without asking the owner.
- Every commit that changes the extension bumps the minor version in `extension/manifest.json`,
  and is followed by `make extension`, so that `extension/dist` is what the owner reloads. When
  two branches bump to the same version, the one landing second takes the next.
- `make icons` renders `extension/icons/icon.svg` to the PNGs the manifest uses.
- `threads --agent-instructions` prints the skill, generated from `src/threads/skill.md` and the
  commands' help. After changing either, run `make skill` and commit the owner's copy in
  `~/src/devenv/skills/threads/SKILL.md` (that repo has other uncommitted work of the owner's; commit
  only that file).
- The command is installed with `uv tool install --editable .`, so edits take effect at once; after
  adding a dependency, reinstall it with `--reinstall`. A running native host keeps the old code
  until the side panel is opened again.
- `threads install-browser` registers `threads native-host` with Chrome, for every profile, through
  a wrapper that has the PATH `install-browser` ran with (Chrome starts hosts with a minimal one).
- The owner loads `extension/` unpacked in Chrome, in each profile that uses it, and reloads it
  there after a build.

## The owner's setup

- Two Chrome profiles: dandavison7 (personal), where the owner reads Hacker News, and
  dan.davison@temporal.io (work), where they read GitHub, including their log repo
  temporalio/dandavison-log.
- Context repos are under `~/src/temporalio-etc/contexts/`, such as `agents-on-temporal`, which
  holds issues of the log repo as ctx files (`issues/temporalio/dandavison-log/<n>/`).
- delta tui runs `threads sync --pause {file}` in a tmux popup on ctrl+p, set in
  `~/src/devenv/dotfiles/delta/delta.gitconfig` and `delta-recommended.gitconfig`; the latter also
  runs `threads open {file}:{line}` on ctrl+o. In a git config value, unescaped `"` is removed and an unquoted
  `;` starts a comment, so keep shell syntax out of bindings; add an option to `threads` instead,
  as `--pause` was.
- Pull imports a Notion page's comment threads into delta tui's workspace threads with
  `delta tui threads import`; delta tui never writes to Notion, and nothing posts a local reply
  back to Notion.
- delta tui's `I` draws a code block as an image when its fence's language has an
  `image-command`; that is why pull writes a diagram's source as a `d2` block.
- `~/src/domio` is the first prototype of the browser side, before it moved here onto delta; it is
  retired.

## Notion's private API, as found by experiment

- Authentication is the `token_v2` cookie of a Chrome profile (`api.Session.from_chrome`). The API
  is at `www.notion.so`; Notion's pages are also served at `app.notion.com`, with the same cookie.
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

## Not built

- Adding or deleting a GitHub comment from the file; pull requests.
- Comments in the browser on a Notion page or GitHub issue that hasn't been pulled or fetched:
  the content script anchors by block there, so those pages are not treated as web pages.
- After a write, checking that each block's version rose only by push's own write, to report a
  concurrent edit that was overwritten.
- Posting a reply written in delta tui to its Notion thread.
- Adding toggles, tables, images or nested blocks; editing tables, images and callouts.
- Diagrams in languages other than d2 (pull assumes a diagram's source is d2).
- A command for a page's version history (`notion-fetch-to-repo` in `~/src/devenv/tools` does it).

When you've read these notes, print the following so that I know you have:

📖 threads/AGENTS.md
