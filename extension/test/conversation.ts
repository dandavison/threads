// A conversation with an agent about a web page, end to end: the page, the side panel, the native
// host (`threads native-host`, from this checkout) and delta, in a repo made for the test, with
// the native host registered in the test's Chrome profile.

import { execFileSync, spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { conversation, EXTENSION_ID } from "./host.ts";
import { check, finish, launch } from "./launch.ts";

const URL = "https://example.com/article";
const PAGE = `<!doctype html><html><head><title>An article</title></head><body>
<h1>An article</h1>
<p id="first">Durable execution is overrated.</p>
<p id="second">Agents need durable execution more than anything.</p>
<figure><img id="table" src="https://example.com/table.png" alt="A table" width="100" height="100"></figure>
</body></html>`;
// A 1x1 PNG.
const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==",
  "base64",
);

// The conversation's repo, with the page's file, as the right-click menu's "Add this link" makes it.
const { tmp, repo, profile, delta } = conversation({
  "pages/example.com/article.md": `---\npage-url: ${URL}\n---\n\n# An article\n`,
});

const context = await launch(profile);
try {
  const page = await context.newPage();
  await page.route(URL, (route) => route.fulfill({ contentType: "text/html", body: PAGE }));
  // The page and the side panel both fetch the image.
  await context.route("https://example.com/table.png", (route) =>
    route.fulfill({ contentType: "image/png", body: PNG }),
  );
  await page.goto(URL);
  const [worker] = context.serviceWorkers();
  const tabId = await worker?.evaluate(
    async (url) => (await chrome.tabs.query({ url }))[0]?.id,
    URL,
  );
  // The real side panel would serve the tab too: a test can't reach it, so only this page does.
  await worker?.evaluate(() => {
    chrome.sidePanel.open = async () => {};
  });
  const panel = await context.newPage();
  await panel.goto(`chrome-extension://${EXTENSION_ID}/panel.html?tab=${tabId}`);
  await panel.waitForFunction(() => document.getElementById("empty")?.title.includes("Alt-click"));

  await page.bringToFront();
  check(
    !(await panel.textContent("#empty"))?.includes("Alt-click"),
    "the panel says how to comment in a tooltip, not in its text",
  );

  // Which agent is listening to the conversation: the listening icon's tooltip says.
  const listening = () => panel.getAttribute("#listening", "title");
  await panel.waitForFunction(
    () => document.getElementById("listening")?.title.startsWith("No agent is listening"),
    undefined,
    { timeout: 15000 },
  );
  check(true, "the listening icon says no agent is listening");
  const listener = spawn(
    "delta",
    ["tui", "threads", "listen", "--workspace", "--agent", "watcher"],
    {
      cwd: repo,
      stdio: "ignore",
    },
  );
  await panel
    .waitForFunction(
      () => document.getElementById("listening")?.title.includes("watcher is listening"),
      undefined,
      { timeout: 15000 },
    )
    .catch(() => {});
  check(
    (await listening())?.includes("watcher is listening in conversation") === true &&
      (await panel.$("#listening.on")) !== null,
    `the listening icon says which agent is listening: ${await listening()}`,
  );
  listener.kill();
  await new Promise((resolve) => listener.once("exit", resolve));
  /** Alt-click a part of the page, and write the thread's first comment in the panel. */
  const comment = async (part: string, body: string) => {
    await page.bringToFront();
    await page.click(part, { modifiers: ["Alt"] });
    await panel.click('.card textarea[placeholder="Comment"]');
    await panel.keyboard.type(body);
    await panel.keyboard.press("Enter");
  };
  await comment("#second", "Why is it **durable**?");

  const card = ".card";
  await panel.waitForSelector(`${card} strong`, { timeout: 15000 });
  check(
    (await panel.textContent(`${card} .body`))?.includes("Why is it durable?") === true,
    "the comment written on the page is a thread in the panel, its Markdown rendered",
  );
  check(
    (await panel.$(`${card}.pulsing`)) !== null &&
      !(await panel.isVisible(`${card} textarea`)) &&
      !(await panel.textContent(card))?.includes("Waiting"),
    "while the comment waits for an agent, the card pulses with no reply box, and says nothing",
  );
  const [shown] = JSON.parse(delta(["show", "--json"])).threads;
  check(shown?.path === "pages/example.com/article.md", "the thread is in the page's file");

  await page.waitForFunction(() => (CSS.highlights.get("threads-active")?.size ?? 0) > 0);
  const cardTop = await panel.$eval(card, (e) => e.getBoundingClientRect().top);
  const partTop = await page.$eval("#second", (e) => e.getBoundingClientRect().top);
  check(Math.abs(cardTop - partTop) < 40, `the card is beside its part (${cardTop}, ${partTop})`);

  // An agent picks the message up: the card pulses until it replies.
  execFileSync("delta", ["tui", "threads", "listen", "--workspace", "--agent", "bot"], {
    cwd: repo,
  });
  await panel.waitForSelector(`${card}.pulsing`, { timeout: 15000 });
  check(true, "the card pulses while an agent works on the comment");
  delta(["reply", shown.id, "--agent", "bot"], "It **persists** its progress.");
  await panel.waitForFunction(
    () => document.querySelector(".card")?.textContent?.includes("persists its progress"),
    undefined,
    { timeout: 15000 },
  );
  check(
    (await panel.$(`${card}.pulsing`)) === null && (await panel.$(`${card} strong`)) !== null,
    "the agent's reply is shown, and the card stops pulsing",
  );
  check(
    await panel.isVisible(`${card} textarea`),
    "once the agent has replied, the card has a reply box",
  );

  await page.reload();
  await panel.waitForFunction(
    () => document.querySelector(".card")?.textContent?.includes("persists its progress"),
    undefined,
    { timeout: 15000 },
  );
  check(true, "the thread is still there after the page reloads");

  // Folding: a card's chevron folds it to a line and back; the fold-all icon folds every card, and
  // a click anywhere on a folded card unfolds it.
  const shows = (selector: string) => panel.isVisible(selector);
  await panel.click(`${card} .chevron`);
  check(
    (await panel.$(`${card}.collapsed`)) !== null &&
      !(await shows(`${card} .body`)) &&
      (await shows(`${card} .summary`)),
    "a card's chevron folds it to its quote and the start of its first comment",
  );
  await panel.click(`${card} .chevron`);
  check(
    (await panel.$(`${card}.collapsed`)) === null && (await shows(`${card} .body`)),
    "the chevron unfolds it again",
  );
  await panel.click("#fold");
  check((await panel.$(`${card}.collapsed`)) !== null, "the fold-all icon folds every card");
  await panel.click(`${card} .summary`);
  check((await panel.$(`${card}.collapsed`)) === null, "a click on a folded card unfolds it");

  // A comment on an image: the image is saved beside the page's file, for the agent to look at.
  await comment("#table", "What does this table say?");
  // The new thread's card replaces its draft's once the comment is sent.
  await panel.waitForFunction(
    () =>
      document.querySelectorAll(".card").length === 2 &&
      !document.querySelector('.card textarea[placeholder="Comment"]:not([hidden])'),
    undefined,
    { timeout: 15000 },
  );
  const file = fs.readFileSync(path.join(repo, "pages", "example.com", "article.md"), "utf8");
  const saved = /^!\[A table\]\((article\/[0-9a-f]+\.png)\)$/m.exec(file)?.[1];
  check(
    saved !== undefined &&
      fs.readFileSync(path.join(repo, "pages", "example.com", saved)).equals(PNG),
    "a comment on an image saves the image beside the page's file",
  );
  const imageThread = JSON.parse(delta(["show", "--json"])).threads.find(
    (t: { comments: { body: string }[] }) => t.comments[0]?.body.includes("this table"),
  );
  check(
    file.split("\n")[imageThread?.line - 1] === "> Image: A table",
    "the image's thread is on the line quoting it",
  );
  const imageTop = await page.$eval("#table", (e) => e.getBoundingClientRect().top);
  const imageCard = panel.locator(".card", { hasText: "this table" });
  let imageCardTop = Number.NaN;
  for (let i = 0; i < 50 && !(Math.abs(imageCardTop - imageTop) < 40); i++) {
    imageCardTop = await imageCard.evaluate((e) => e.getBoundingClientRect().top);
    await panel.waitForTimeout(100);
  }
  check(
    Math.abs(imageCardTop - imageTop) < 40,
    `the image's card is beside it (${imageCardTop}, ${imageTop})`,
  );

  // An unpulled GitHub issue is commented on the same as any other web page.
  const issueUrl = "https://github.com/dandavison/delta-maintenance/issues/26";
  const issueHtml = `<!doctype html><html><head><title>Issue 26</title></head><body>
  <h1 data-testid="issue-title">Issue 26</h1>
  <div data-testid="issue-body-viewer"><div data-testid="markdown-body">
    <p id="issue-p">Unpulled issue paragraph.</p>
  </div></div></body></html>`;
  await page.route(issueUrl, (route) =>
    route.fulfill({ contentType: "text/html", body: issueHtml }),
  );
  await page.goto(issueUrl);
  await panel.waitForFunction(
    () => document.getElementById("empty")?.textContent === "conversation",
    undefined,
    { timeout: 15000 },
  );
  await comment("#issue-p", "Discuss this issue");
  await panel.waitForFunction(
    () => document.querySelector(".card")?.textContent?.includes("Discuss this issue"),
    undefined,
    { timeout: 15000 },
  );
  const issueFile = path.join(
    repo,
    "pages",
    "github.com",
    "dandavison-delta-maintenance-issues-26.md",
  );
  check(
    fs.existsSync(issueFile) &&
      fs.readFileSync(issueFile, "utf8").includes("> Unpulled issue paragraph."),
    "an unpulled GitHub issue is recorded as a web page in the conversation's repo",
  );
} finally {
  await context.close();
  fs.rmSync(tmp, { recursive: true, force: true });
}
finish();
