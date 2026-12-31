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
  /** Have the person reply in a thread, leaving it for an agent that listens. */
  reply: (thread: string, body: string) => void;
};

export function testHost(): TestHost {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "threads-test-"));
  const stateDir = path.join(tmp, "state");
  fs.mkdirSync(stateDir, { recursive: true });

  // Stand-ins for delta and git's config, so that the tests never see the owner's sessions.
  const bin = path.join(tmp, "bin");
  fs.mkdirSync(bin);
  const sessions = [
    { session: "new", agent: "bot" },
    { session: "abc", agent: "bot", title: "Fix the parser", dir: "/work/parser", open: true },
  ];
  fs.writeFileSync(
    path.join(bin, "delta"),
    `#!/bin/sh\n[ "$3" != --current ] || exit 1\ncat <<'EOF'\n${sessions.map((s) => JSON.stringify(s)).join("\n")}\nEOF\n`,
    { mode: 0o755 },
  );
  const gitconfig = path.join(tmp, "gitconfig");
  const agent = path.join(CHECKOUT, "tests", "fake_agent.py");
  fs.writeFileSync(gitconfig, `[delta]\n\tagent = bot '${PYTHON}' '${agent}'\n`);
  const env = {
    ...process.env,
    THREADS_STATE_DIR: stateDir,
    PATH: `${bin}:${process.env.PATH}`,
    GIT_CONFIG_GLOBAL: gitconfig,
    // Nothing listens there: no wormhole.
    WORMHOLE_PORT: "1",
    FAKE_LOG: path.join(tmp, "agent-log"),
  };

  const profile = path.join(tmp, "profile");
  const host = path.join(tmp, "native-host");
  fs.writeFileSync(
    host,
    [
      "#!/bin/sh",
      ...(
        ["THREADS_STATE_DIR", "PATH", "GIT_CONFIG_GLOBAL", "FAKE_LOG", "WORMHOLE_PORT"] as const
      ).map((name) => `export ${name}='${env[name]}'`),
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
  const spawnThreads = (args: string[]) =>
    spawn(PYTHON, ["-m", "threads.cli", ...args], { env, stdio: ["ignore", "pipe", "ignore"] });
  const reply = (thread: string, body: string) => {
    const python = "import sys; from threads.store import Store; Store().user_reply(*sys.argv[1:])";
    execFileSync(PYTHON, ["-c", python, thread, body], { env });
  };
  return { tmp, stateDir, profile, threads, spawnThreads, reply };
}
