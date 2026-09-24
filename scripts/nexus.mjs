#!/usr/bin/env node
// Cross-platform local-dev runner (Windows, macOS, Linux) — the npm
// equivalent of `make setup` / `make migrate` / `./dev.sh`, with no
// dependencies beyond Node itself. Invoked through the root package.json:
//
//   npm run setup      create .env + config.yaml, generate secrets, install deps
//   npm run db:up      start Postgres + Redis in Docker (optional; see README)
//   npm run migrate    apply database migrations
//   npm run dev        migrate, then run backend (:8000) + frontend (:3000)
//
// Postgres 17 with pgvector is the one hard requirement; it can come from
// Docker (`npm run db:up`) or a native install. Redis is optional.

import { spawn, spawnSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import { copyFileSync, existsSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const BACKEND = join(ROOT, "backend");
const FRONTEND = join(ROOT, "frontend");
const IS_WIN = process.platform === "win32";
const VENV_PYTHON = join(BACKEND, ".venv", IS_WIN ? "Scripts/python.exe" : "bin/python");

const log = (msg) => console.log(`[nexus] ${msg}`);
const fail = (msg) => {
  console.error(`[nexus] ${msg}`);
  process.exit(1);
};

// ---------------------------------------------------------------------------
// .env handling
// ---------------------------------------------------------------------------

function readEnvFile() {
  const file = join(ROOT, ".env");
  if (!existsSync(file)) return {};
  const env = {};
  for (const line of readFileSync(file, "utf8").split(/\r?\n/)) {
    const m = line.match(/^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$/);
    if (!m) continue;
    env[m[1]] = m[2].trim().replace(/^(['"])(.*)\1$/, "$2");
  }
  return env;
}

/** Environment for the app: .env values, with variables already set in the shell taking precedence. */
function appEnv() {
  return {
    ...readEnvFile(),
    ...process.env,
    DK_CONFIG_PATH: process.env.DK_CONFIG_PATH || join(ROOT, "config.yaml"),
    PYTHONPATH: BACKEND,
  };
}

function setEnvVar(key, value) {
  const file = join(ROOT, ".env");
  let text = readFileSync(file, "utf8");
  const re = new RegExp(`^${key}=.*$`, "m");
  text = re.test(text) ? text.replace(re, `${key}=${value}`) : `${text.replace(/\s*$/, "\n")}${key}=${value}\n`;
  writeFileSync(file, text);
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/**
 * On Windows `npm` is npm.cmd, which only runs through a shell; pass it as one
 * command string (Node deprecates args + shell). Our args are fixed strings.
 */
function viaShell(cmd, args) {
  return IS_WIN && cmd === "npm" ? [[cmd, ...args].join(" "), [], true] : [cmd, args, false];
}

function run(cmd, args, opts = {}) {
  const [c, a, shell] = viaShell(cmd, args);
  const res = spawnSync(c, a, { stdio: "inherit", shell, ...opts });
  if (res.error) fail(`Could not run ${cmd}: ${res.error.message}`);
  return res.status ?? 1;
}

function findPython() {
  const candidates = IS_WIN
    ? [["py", ["-3.12"]], ["py", ["-3"]], ["python", []]]
    : [["python3.12", []], ["python3", []], ["python", []]];
  for (const [cmd, pre] of candidates) {
    const res = spawnSync(cmd, [...pre, "-c", "import sys; print(sys.version_info >= (3, 11))"], { encoding: "utf8" });
    if (res.status === 0 && res.stdout.trim() === "True") return [cmd, pre];
  }
  return null;
}

function requireVenv() {
  if (!existsSync(VENV_PYTHON)) fail("Backend virtualenv not found. Run `npm run setup` first.");
}

// ---------------------------------------------------------------------------
// Commands
// ---------------------------------------------------------------------------

function setup() {
  // 1. Config files — never overwrite existing ones.
  const freshEnv = !existsSync(join(ROOT, ".env"));
  if (freshEnv) {
    copyFileSync(join(ROOT, ".env.example"), join(ROOT, ".env"));
    log("Created .env from .env.example");
  } else {
    log(".env already exists; leaving it untouched");
  }
  if (!existsSync(join(ROOT, "config.yaml"))) {
    copyFileSync(join(ROOT, "config.example.yaml"), join(ROOT, "config.yaml"));
    log("Created config.yaml from config.example.yaml");
  } else {
    log("config.yaml already exists; leaving it untouched");
  }

  // 2. Secrets — only when missing or still the placeholder.
  const env = readEnvFile();
  if (!env.SESSION_SECRET || env.SESSION_SECRET === "changeme_session_secret") {
    setEnvVar("SESSION_SECRET", randomBytes(32).toString("hex"));
    log("Generated SESSION_SECRET");
  }
  if (!env.ENCRYPTION_KEY) {
    // Fernet key: url-safe base64 of 32 random bytes, padded.
    setEnvVar("ENCRYPTION_KEY", randomBytes(32).toString("base64url") + "=");
    log("Generated ENCRYPTION_KEY (Fernet)");
  }
  if (freshEnv && env.POSTGRES_PASSWORD === "changeme_postgres_password") {
    // Safe only on a fresh .env: an existing database was initialised with the old password.
    const pw = randomBytes(16).toString("hex");
    const text = readFileSync(join(ROOT, ".env"), "utf8").replaceAll("changeme_postgres_password", pw);
    writeFileSync(join(ROOT, ".env"), text);
    log("Generated POSTGRES_PASSWORD");
  }

  // 3. Backend virtualenv + Python dependencies.
  if (!existsSync(VENV_PYTHON)) {
    const py = findPython();
    if (!py) fail("Python 3.11+ not found. Install Python 3.12 and re-run `npm run setup`.");
    log(`Creating backend/.venv with ${[py[0], ...py[1]].join(" ")}`);
    if (run(py[0], [...py[1], "-m", "venv", join(BACKEND, ".venv")]) !== 0) fail("Creating the virtualenv failed.");
  }
  // venvs made by uv ship without pip; bootstrap it rather than fail.
  if (spawnSync(VENV_PYTHON, ["-m", "pip", "--version"], { stdio: "ignore" }).status !== 0) {
    log("Bootstrapping pip in backend/.venv");
    if (run(VENV_PYTHON, ["-m", "ensurepip", "--upgrade"]) !== 0) fail("Could not install pip into backend/.venv.");
  }
  log("Installing backend dependencies");
  if (run(VENV_PYTHON, ["-m", "pip", "install", "-r", join(BACKEND, "requirements.txt")]) !== 0) {
    fail("pip install failed.");
  }

  // 4. Frontend dependencies.
  log("Installing frontend dependencies");
  if (run("npm", ["install"], { cwd: FRONTEND }) !== 0) fail("npm install in frontend/ failed.");

  log("Setup complete. Next:");
  log("  1. Start Postgres: `npm run db:up` (Docker), or point DATABASE_URL in .env at a native Postgres 17 with pgvector");
  log("  2. `npm run dev` (applies migrations, then starts backend + frontend)");
  log("  3. Configure LLM providers in Settings → LLM Providers (or config.yaml)");
}

function migrate() {
  requireVenv();
  const env = appEnv();
  if (!env.DATABASE_URL) fail("DATABASE_URL is not set (check .env).");
  log("Applying database migrations");
  const res = spawnSync(VENV_PYTHON, ["-m", "alembic", "upgrade", "head"], { cwd: BACKEND, env, encoding: "utf8" });
  process.stdout.write(res.stdout || "");
  if (res.status === 0) {
    log("Database schema is up to date");
    return;
  }
  const err = res.stderr || "";
  process.stderr.write(err.split(/\r?\n/).slice(-6).join("\n") + "\n");
  const url = env.DATABASE_URL.replace(/:\/\/([^:]+):[^@]*@/, "://$1:***@");
  if (/refused|could not connect|Connect call failed|getaddrinfo|timed out|1225/i.test(err)) {
    fail(`Cannot reach Postgres at ${url}. Start it with \`npm run db:up\` (Docker) or start your native Postgres.`);
  }
  if (/password authentication failed/i.test(err)) {
    fail(`Postgres rejected the password in DATABASE_URL (${url}). Another Postgres may be answering on that port; set POSTGRES_PORT and DATABASE_URL to a free port.`);
  }
  if (/extension "vector"|vector\.control|type "vector" does not exist/i.test(err)) {
    fail("The pgvector extension is not installed in this Postgres. Install pgvector, or use `npm run db:up` (the Docker image includes it).");
  }
  fail("Migrations failed (see the error above).");
}

/** Terminate a child and everything it started. */
function killTree(child) {
  if (!child || child.exitCode !== null) return;
  if (IS_WIN) {
    spawnSync("taskkill", ["/F", "/T", "/PID", String(child.pid)], { stdio: "ignore" });
  } else {
    try {
      process.kill(-child.pid, "SIGTERM"); // whole process group (spawned detached)
    } catch {
      child.kill("SIGTERM");
    }
  }
}

function startService(name, cmd, args, cwd, env) {
  const [c, a, shell] = viaShell(cmd, args);
  const child = spawn(c, a, {
    cwd,
    env,
    shell,
    detached: !IS_WIN, // own process group on POSIX so the whole tree can be signalled
    stdio: ["ignore", "pipe", "pipe"],
  });
  for (const stream of [child.stdout, child.stderr]) {
    createInterface({ input: stream }).on("line", (line) => console.log(`[${name}] ${line}`));
  }
  return child;
}

function dev({ only } = {}) {
  requireVenv();
  migrate();
  const env = appEnv();
  const backendPort = env.BACKEND_PORT || "8000";
  const frontendPort = env.FRONTEND_PORT || "3000";
  const children = [];

  if (only !== "frontend") {
    log(`backend  -> http://localhost:${backendPort}`);
    children.push(startService(
      "backend", VENV_PYTHON,
      ["-m", "uvicorn", "app.main:app", "--reload", "--host", "0.0.0.0", "--port", backendPort],
      BACKEND, env,
    ));
  }
  if (only !== "backend") {
    if (!existsSync(join(FRONTEND, "node_modules"))) fail("frontend/node_modules missing. Run `npm run setup` first.");
    log(`frontend -> http://localhost:${frontendPort}`);
    children.push(startService("frontend", "npm", ["run", "dev", "--", "--port", frontendPort], FRONTEND, env));
  }
  log("press Ctrl+C to stop");

  let stopping = false;
  const stop = (code = 0) => {
    if (stopping) return;
    stopping = true;
    log("shutting down...");
    children.forEach(killTree);
    process.exit(code);
  };
  process.on("SIGINT", () => stop(0));
  process.on("SIGTERM", () => stop(0));
  // If one service dies, stop the other rather than leave a half-running stack.
  for (const child of children) child.on("exit", (code) => stop(code ?? 1));
}

function compose(args) {
  const res = spawnSync("docker", ["compose", ...args], { cwd: ROOT, stdio: "inherit" });
  if (res.error) fail("Docker is not available. Install Docker, or use a native Postgres 17 with pgvector (see README).");
  process.exit(res.status ?? 1);
}

// ---------------------------------------------------------------------------

const commands = {
  setup,
  migrate,
  dev: () => dev(),
  backend: () => dev({ only: "backend" }),
  frontend: () => dev({ only: "frontend" }),
  "db:up": () => compose(["up", "-d", "--wait", "postgres", "redis"]),
  "db:down": () => compose(["stop", "postgres", "redis"]),
};

const cmd = process.argv[2];
if (!commands[cmd]) fail(`Unknown command "${cmd}". Available: ${Object.keys(commands).join(", ")}`);
commands[cmd]();
