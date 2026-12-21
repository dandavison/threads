test:
	uv run pytest -q

# Prints each test as it finishes; the whole run takes several minutes.
test-notion:
	uv run pytest -v -m notion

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

# Drives the extension headlessly in Playwright's Chromium, with this checkout's native host; about
# half a minute.
test-extension: extension
	uv sync -q
	cd extension && for t in test/comment-box.ts test/conversation.ts test/summary.ts; do \
		node --experimental-strip-types --no-warnings $$t || exit 1; \
	done

.PHONY: test test-notion test-extension lint extension icons

# The owner's copy of the skill.
skill:
	mkdir -p ~/.claude-personal/skills/threads
	uv run threads --agent-instructions > ~/.claude-personal/skills/threads/SKILL.md

.PHONY: skill
