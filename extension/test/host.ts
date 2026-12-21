// A conversation's repo, holding a page's file, and this checkout's native host registered in a
// Chrome profile made for the test, searching only the test's directory.

import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

export const EXTENSION_ID = "bpcaiabcecflebnbbdadomljopcbemnd";
const CHECKOUT = path.join(import.meta.dirname, "..", "..");

export type Conversation = {
  tmp: string;
  repo: string;
  profile: string;
  delta: (args: string[], input?: string) => string;
};

/** `files` maps paths in the repo to their contents. */
export function conversation(files: Record<string, string>): Conversation {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "threads-test-"));
  const repo = path.join(tmp, "src", "conversation");
  const git = (...args: string[]) =>
    execFileSync("git", ["-c", "user.name=t", "-c", "user.email=t@t", ...args], { cwd: repo });
  for (const [file, content] of Object.entries(files)) {
    fs.mkdirSync(path.dirname(path.join(repo, file)), { recursive: true });
    fs.writeFileSync(path.join(repo, file), content);
  }
  git("init", "-q");
  git("add", "-A");
  git("commit", "-qm", "Start the conversation");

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
  const delta = (args: string[], input = "") =>
    execFileSync("delta", ["tui", "threads", ...args, "--workspace"], {
      cwd: repo,
      input,
    }).toString();
  return { tmp, repo, profile, delta };
}
