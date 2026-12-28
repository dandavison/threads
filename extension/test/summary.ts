// Summaries of a web page, shown by changing the page: each level about half as long as the one
// before, the page's own elements and styles kept. The summary here is one an agent made before,
// kept beside the page's file; the same as tests/test_summary.py's.

import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { EXTENSION_ID, testHost } from "./host.ts";
import { check, finish, launch } from "./launch.ts";

const URL = "https://example.com/article";
const PAGE = `<!doctype html><html><head><title>Durable agents</title></head><body>
<nav><p>Home</p><p>About</p></nav>
<main>
<h1 class="title">Durable agents</h1>
<p class="lede">Agents now run for hours at a time, calling tools and editing files as they go.</p>
<p>When the process running one crashes, everything it was doing is lost, and it has to start again from nothing.</p>
<h2 class="section">Durable execution</h2>
<p id="replay">A durable runtime records each step an agent takes, so that after a crash it replays the record and carries on from where it stopped.</p>
<p id="engines">This is what workflow engines have done for years, and the same machinery suits agents well, since an agent is a loop of steps.</p>
</main>
</body></html>`;

const BLOCKS = [
  ["h1", "Durable agents"],
  ["p", "Agents now run for hours at a time, calling tools and editing files as they go."],
  [
    "p",
    "When the process running one crashes, everything it was doing is lost, and it has to start again from nothing.",
  ],
  ["h2", "Durable execution"],
  [
    "p",
    "A durable runtime records each step an agent takes, so that after a crash it replays the record and carries on from where it stopped.",
  ],
  [
    "p",
    "This is what workflow engines have done for years, and the same machinery suits agents well, since an agent is a loop of steps.",
  ],
].map(([tag, text], i) => ({ id: `b${i + 1}`, tag, text }));

const LEVELS = [
  {
    prose: {
      b2: "Agents run for hours, calling tools.",
      b3: "If the process crashes, its work is lost.",
      b5: "A durable runtime records each step and replays them after a crash.",
      b6: null,
    },
  },
  {
    sections: [
      {
        heading: "b1",
        bullets: [
          { text: "Agents run for hours and lose their work in a crash.", blocks: ["b2", "b3"] },
        ],
      },
      {
        heading: { text: "Recovery", before: "b5" },
        bullets: [{ text: "Durable runtimes replay steps.", blocks: ["b5", "b6"] }],
      },
    ],
  },
  {
    sections: [
      { heading: "b1", bullets: [] },
      { heading: { text: "Recovery", before: "b5" }, bullets: [] },
    ],
  },
];

const { tmp, stateDir, profile } = testHost();
// Seed the cached summary in SQLite.
execFileSync(path.join(import.meta.dirname, "..", "..", ".venv", "bin", "python"), [
  "-c",
  "import json, sys; from pathlib import Path; from threads.store import Store; " +
    "Store(Path(sys.argv[1])).save_summary(sys.argv[2], json.loads(sys.argv[3]), json.loads(sys.argv[4]))",
  stateDir,
  URL,
  JSON.stringify(BLOCKS),
  JSON.stringify(LEVELS),
]);

const context = await launch(profile);
try {
  const page = await context.newPage();
  await page.route(URL, (route) => route.fulfill({ contentType: "text/html", body: PAGE }));
  await page.goto(URL);
  const [worker] = context.serviceWorkers();
  const tabId = await worker?.evaluate(
    async (url) => (await chrome.tabs.query({ url }))[0]?.id,
    URL,
  );
  await worker?.evaluate(() => {
    chrome.sidePanel.open = async () => {};
  });
  const panel = await context.newPage();
  await panel.goto(`chrome-extension://${EXTENSION_ID}/panel.html?tab=${tabId}`);
  await panel.waitForFunction(() => document.getElementById("empty")?.title.includes("Alt-click"));
  const original = await page.content();

  /** The text the page shows, as a reader sees it: innerText leaves out hidden text. */
  const shown = () =>
    page.evaluate(() =>
      // biome-ignore lint/performance/useDomNodeTextContent: the text shown, not all of it
      (document.querySelector("main")?.innerText ?? "")
        .split("\n")
        .map((l) => l.trim())
        .filter(Boolean)
        .join(" | "),
    );
  /** Step the summary with a panel icon, and wait for the page to show `text`. */
  const step = async (icon: "#shorter" | "#longer", text: string) => {
    await panel.click(icon);
    await page
      .waitForFunction(
        // biome-ignore lint/performance/useDomNodeTextContent: the text shown, not all of it
        (t) => document.querySelector("main")?.innerText.includes(t),
        text,
        { timeout: 15000 },
      )
      .catch(async (e) => {
        throw new Error(`${e}; the panel says: ${await panel.textContent("#error")}`);
      });
  };

  await step("#shorter", "Agents run for hours, calling tools.");
  check(
    (await shown()) ===
      [
        "Durable agents",
        "Agents run for hours, calling tools.",
        "If the process crashes, its work is lost.",
        "Durable execution",
        "A durable runtime records each step and replays them after a crash.",
      ].join(" | "),
    `level 1 shortens and drops paragraphs: ${JSON.stringify(await shown())}`,
  );
  check(
    await page.isVisible("p.lede >> text=Agents run for hours, calling tools."),
    "a shortened paragraph keeps its element's tag and class",
  );

  await step("#shorter", "Agents run for hours and lose their work in a crash.");
  check(
    (await shown()) ===
      [
        "Durable agents",
        "Agents run for hours and lose their work in a crash.",
        "Recovery",
        "Durable runtimes replay steps.",
      ].join(" | "),
    `level 2 is bullets under headings: ${JSON.stringify(await shown())}`,
  );
  check(
    (await page.locator("main ul > li:visible").count()) === 2,
    "the bullets are a list on the page",
  );
  check(
    await page.isVisible("h2.section >> text=Recovery"),
    "a heading the agent wrote looks like the page's own",
  );

  await step("#shorter", "Recovery");
  check(
    (await shown()) === ["Durable agents", "Recovery"].join(" | "),
    `level 3 is only headings: ${JSON.stringify(await shown())}`,
  );

  await panel.click("#longer");
  await panel.click("#longer");
  await step("#longer", "This is what workflow engines have done");
  check((await page.content()) === original, "stepping back up restores the page as it was");
} finally {
  await context.close();
  fs.rmSync(tmp, { recursive: true, force: true });
}
finish();
