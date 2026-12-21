// A conversation with an agent about a web page, end to end: the page, the side panel, the native
// host (`threads native-host`, from this checkout) and delta, in a repo made for the test, with
// the native host registered in the test's Chrome profile.

import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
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
const EXTENSION_ID = "bpcaiabcecflebnbbdadomljopcbemnd";
const CHECKOUT = path.join(import.meta.dirname, "..", "..");

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "threads-test-"));
const repo = path.join(tmp, "src", "conversation");
const git = (...args: string[]) =>
  execFileSync("git", ["-c", "user.name=t", "-c", "user.email=t@t", ...args], { cwd: repo });
const delta = (args: string[], input = "") =>
  execFileSync("delta", ["tui", "threads", ...args, "--workspace"], {
    cwd: repo,
    input,
  }).toString();

// The conversation's repo, with the page's file, as the right-click menu's "Add this link" makes it.
fs.mkdirSync(path.join(repo, "pages", "example.com"), { recursive: true });
fs.writeFileSync(
  path.join(repo, "pages", "example.com", "article.md"),
  `---\npage-url: ${URL}\n---\n\n# An article\n`,
);
git("init", "-q");
git("add", "-A");
git("commit", "-qm", "Start the conversation");

// The native host, found in the test's profile, searching only the test's directory.
const profile = path.join(tmp, "profile");
const host = path.join(tmp, "native-host");
fs.writeFileSync(
  host,
  [
    "#!/bin/sh",
    `export THREADS_SEARCH_ROOT='${path.join(tmp, "src")}'`,
    `export PATH='${process.env.PATH}'`,
    `exec '${path.join(CHECKOUT, ".venv", "bin", "python")}' -m threads.cli native-host "$@"`,
  ].join("\n"),
);
fs.chmodSync(host, 0o755);
fs.mkdirSync(path.join(profile, "NativeMessagingHosts"), { recursive: true });
fs.writeFileSync(
  path.join(profile, "NativeMessagingHosts", "threads.json"),
  JSON.stringify({
    name: "threads",
    description: "threads, for the extension's tests",
    path: host,
    type: "stdio",
    allowed_origins: [`chrome-extension://${EXTENSION_ID}/`],
  }),
);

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
  await panel.waitForFunction(() =>
    document.getElementById("empty")?.textContent?.includes("Alt-click"),
  );

  await page.bringToFront();
  await page.click("#second", { modifiers: ["Alt"] });
  await page.keyboard.type("Why is it **durable**?");
  await page.keyboard.press("Enter");

  const card = ".card";
  await panel.waitForSelector(`${card} strong`, { timeout: 15000 });
  check(
    (await panel.textContent(`${card} .body`))?.includes("Why is it durable?") === true,
    "the comment written on the page is a thread in the panel, its Markdown rendered",
  );
  check(
    (await panel.textContent(card))?.includes("Waiting for an agent") === true,
    "the panel says the comment waits for an agent",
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
  await page.bringToFront();
  await page.click("#table", { modifiers: ["Alt"] });
  await page.keyboard.type("What does this table say?");
  await page.keyboard.press("Enter");
  await panel.waitForFunction(() => document.querySelectorAll(".card").length === 2, undefined, {
    timeout: 15000,
  });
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
} finally {
  await context.close();
  fs.rmSync(tmp, { recursive: true, force: true });
}
finish();
