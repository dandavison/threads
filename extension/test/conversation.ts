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
</body></html>`;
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
} finally {
  await context.close();
  fs.rmSync(tmp, { recursive: true, force: true });
}
finish();
