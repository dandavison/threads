// Alt-click or Alt-i on a web page opens a box on the page for a thread's first comment, with the
// keyboard in it: Chrome gives the side panel no way to take the keyboard from the page.

import { check, finish, launch } from "./launch.ts";

const URL = "https://example.com/article";
const PAGE = `<!doctype html><html><head><title>An article</title></head><body>
<h1>An article</h1>
<p id="first">Durable execution is overrated.</p>
<p id="second">Agents need durable execution more than anything.</p>
<input id="search" placeholder="Search">
</body></html>`;

const context = await launch();
try {
  const page = await context.newPage();
  await page.route(URL, (route) => route.fulfill({ contentType: "text/html", body: PAGE }));
  await page.goto(URL);
  // Keys the page itself hears while the person writes in the box.
  await page.evaluate(() => {
    (window as unknown as { heard: number }).heard = 0;
    document.addEventListener("keydown", () => {
      (window as unknown as { heard: number }).heard++;
    });
  });
  const box = 'textarea[placeholder^="Comment"]';
  const focused = () =>
    page.evaluate((s) => document.activeElement === document.querySelector(s), box);

  await page.click("#second", { modifiers: ["Alt"] });
  check(await page.isVisible(box), "alt-click opens a comment box");
  check(await focused(), "the comment box has the keyboard");
  // Pressing Alt for the click was a key the page heard, before the box opened.
  await page.evaluate(() => {
    (window as unknown as { heard: number }).heard = 0;
  });
  await page.keyboard.type("Really?");
  check((await page.inputValue(box)) === "Really?", "typing goes into the box");
  check(
    (await page.evaluate(() => (window as unknown as { heard: number }).heard)) === 0,
    "the page doesn't hear the keys typed in the box",
  );
  await page.keyboard.press("Escape");
  check((await page.$(box)) === null, "Esc closes the box");

  // Select some words, then move the pointer away: Alt-i comments on the selection.
  await page.evaluate(() => {
    const text = document.querySelector("#first")?.firstChild as Text;
    const range = document.createRange();
    range.setStart(text, 0);
    range.setEnd(text, 7);
    getSelection()?.removeAllRanges();
    getSelection()?.addRange(range);
  });
  await page.mouse.move(5, 700);
  await page.keyboard.press("Alt+KeyI");
  check(await page.isVisible(box), "Alt-i opens a comment box for the selection");
  check(await focused(), "the comment box from Alt-i has the keyboard");
  await page.keyboard.press("Escape");

  // Alt-i with the pointer over a part, and nothing selected.
  await page.evaluate(() => getSelection()?.removeAllRanges());
  await page.hover("#second");
  await page.keyboard.press("Alt+KeyI");
  check(await page.isVisible(box), "Alt-i opens a comment box for the part under the pointer");
} finally {
  await context.close();
}
finish();
