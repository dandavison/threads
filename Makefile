test:
	uv run pytest -q

lint:
	uv run ruff format --check src tests
	uv run ruff check src tests
	uv run ty check src tests
	cd extension && bun install --frozen-lockfile && bunx tsc && bunx biome check .

# Builds the Chrome extension into extension/dist; reload it at chrome://extensions after.
extension:
	cd extension && bun install --frozen-lockfile && \
		bun build src/background.ts src/content.ts src/panel.ts --outdir dist --format iife --target browser && \
		cp node_modules/highlight.js/styles/github.css dist/hljs-light.css && \
		cp node_modules/highlight.js/styles/github-dark.css dist/hljs-dark.css

icons:
	cd extension/icons && for s in 16 32 48 128; do rsvg-convert -w $$s -h $$s icon.svg -o icon$$s.png; done

# Drives the extension headlessly in Playwright's Chromium, with this checkout's native host.
test-extension: extension
	uv sync -q
	cd extension && for t in test/comment-box.ts test/conversation.ts test/session.ts test/page.ts test/worktrees.ts test/summary.ts; do \
		node --experimental-strip-types --no-warnings $$t || exit 1; \
	done

# The owner's copy of the skill.
skill:
	mkdir -p ~/.claude-personal/skills/threads ~/.agents/skills/threads ~/src/devenv/skills/threads
	uv run threads --agent-instructions | tee ~/.claude-personal/skills/threads/SKILL.md ~/.agents/skills/threads/SKILL.md > ~/src/devenv/skills/threads/SKILL.md

.PHONY: test test-extension lint extension icons skill
