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
  /** Run threads, in the agent session whose id is `session` if given. */
  spawnThreads: (args: string[], session?: string) => ReturnType<typeof spawn>;
  /** Have the person reply in a thread, leaving it for an agent that listens. */
  reply: (thread: string, body: string) => void;
};

/** `wormhole`, the port of a stand-in for wormhole's server, if there is one. */
export function testHost(wormhole = 1): TestHost {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "threads-test-"));
  const stateDir = path.join(tmp, "state");
  fs.mkdirSync(stateDir, { recursive: true });

  // A stand-in for delta, so that the tests never see the owner's sessions.
  const bin = path.join(tmp, "bin");
  fs.mkdirSync(bin);
  const sessions = [
    { session: "new", agent: "bot" },
    { session: "abc", agent: "bot", title: "Fix the parser", dir: "/work/parser", open: true },
  ];
  const delta = path.join(CHECKOUT, "tests", "fake_delta.py");
  fs.writeFileSync(path.join(bin, "delta"), `#!/bin/sh\nexec '${PYTHON}' '${delta}' "$@"\n`, {
    mode: 0o755,
  });
  const env = {
    ...process.env,
    THREADS_STATE_DIR: stateDir,
    PATH: `${bin}:${process.env.PATH}`,
    FAKE_SESSIONS: sessions.map((s) => JSON.stringify(s)).join("\n"),
    // Nothing listens on port 1: no wormhole.
    WORMHOLE_PORT: String(wormhole),
    FAKE_LOG: path.join(tmp, "agent-log"),
  };

  const profile = path.join(tmp, "profile");
  const host = path.join(tmp, "native-host");
  fs.writeFileSync(
    host,
    [
      "#!/bin/sh",
      ...(["THREADS_STATE_DIR", "PATH", "FAKE_SESSIONS", "FAKE_LOG", "WORMHOLE_PORT"] as const).map(
        (name) => `export ${name}='${env[name]}'`,
      ),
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

  const threads = (args: string[], input = "") =>
    execFileSync(PYTHON, ["-m", "threads.cli", ...args], { env, input }).toString();
  const spawnThreads = (args: string[], session?: string) =>
    spawn(PYTHON, ["-m", "threads.cli", ...args], {
      env: session ? { ...env, FAKE_CURRENT: session } : env,
      stdio: ["ignore", "pipe", "ignore"],
    });
  const reply = (thread: string, body: string) => {
    const python = "import sys; from threads.store import Store; Store().user_reply(*sys.argv[1:])";
    execFileSync(PYTHON, ["-c", python, thread, body], { env });
  };
  return { tmp, stateDir, profile, threads, spawnThreads, reply };
}
