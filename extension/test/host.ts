// This checkout's native host registered in a Chrome profile made for the test, storing state in
// a temporary directory (`THREADS_STATE_DIR`).

import { execFileSync, spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

export const EXTENSION_ID = "bpcaiabcecflebnbbdadomljopcbemnd";
const CHECKOUT = path.join(import.meta.dirname, "..", "..");
const PYTHON = path.join(CHECKOUT, ".venv", "bin", "python");

export type TestHost = {
  tmp: string;
  stateDir: string;
  profile: string;
  threads: (args: string[], input?: string) => string;
  spawnThreads: (args: string[]) => ReturnType<typeof spawn>;
};

export function testHost(): TestHost {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "threads-test-"));
  const stateDir = path.join(tmp, "state");
  fs.mkdirSync(stateDir, { recursive: true });

  const profile = path.join(tmp, "profile");
  const host = path.join(tmp, "native-host");
  fs.writeFileSync(
    host,
    [
      "#!/bin/sh",
      `export THREADS_STATE_DIR='${stateDir}'`,
      `export PATH='${process.env.PATH}'`,
      `exec '${PYTHON}' -m threads.cli native-host "$@"`,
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

  const env = { ...process.env, THREADS_STATE_DIR: stateDir };
  const threads = (args: string[], input = "") =>
    execFileSync(PYTHON, ["-m", "threads.cli", ...args], { env, input }).toString();
  const spawnThreads = (args: string[]) =>
    spawn(PYTHON, ["-m", "threads.cli", ...args], { env, stdio: "ignore" });
  return { tmp, stateDir, profile, threads, spawnThreads };
}
