#!/usr/bin/env python3
"""One-command development environment.

    python scripts/dev.py

Starts (in this order, with health checks):
  1. Backend  — FastAPI on :8000  (creates tables + seeds synthetic demo data)
  2. Worker   — pipeline.worker   (optional; uploads also process inline)
  3. Frontend — Vite on :5180     (proxies /api -> :8000)

Both dev servers bind 0.0.0.0 so sandbox/preview hosts can reach them.
Press Ctrl+C once to stop everything.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"

BACKEND_PORT = int(os.environ.get("BACKEND_PORT", "8000"))
FRONTEND_PORT = int(os.environ.get("FRONTEND_PORT", "5180"))
BACKEND_URL = f"http://127.0.0.1:{BACKEND_PORT}"


def log(msg: str) -> None:
    print(f"\033[36m[dev]\033[0m {msg}", flush=True)


def venv_python() -> str:
    for candidate in (BACKEND / ".venv" / "bin" / "python", BACKEND / ".venv" / "Scripts" / "python.exe"):
        if candidate.exists():
            return str(candidate)
    return sys.executable


def backend_deps_ok(python: str) -> bool:
    return (
        subprocess.run(
            [python, "-c", "import fastapi, sqlalchemy, jwt, argon2, cryptography, pymupdf"],
            capture_output=True,
        ).returncode
        == 0
    )


def ensure_env_file() -> None:
    env = ROOT / ".env"
    example = ROOT / ".env.example"
    if not env.exists() and example.exists():
        shutil.copyfile(example, env)
        log("created .env from .env.example")


def wait_for(url: str, timeout: float = 90) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status < 500:
                    return True
        except Exception:
            time.sleep(0.8)
    return False


def main() -> int:
    ensure_env_file()
    python = venv_python()

    if not backend_deps_ok(python):
        log("Backend dependencies missing. Create the venv first:")
        print("\n  cd backend && python3 -m venv .venv && . .venv/bin/activate")
        print('  pip install -e ".[dev]"\n')
        return 1
    if not (FRONTEND / "node_modules").exists():
        log("Frontend dependencies missing. Run: cd frontend && npm install")
        return 1

    env = os.environ.copy()
    env.setdefault("PYTHONUNBUFFERED", "1")
    procs: list[subprocess.Popen] = []

    try:
        log(f"starting backend on 0.0.0.0:{BACKEND_PORT}")
        procs.append(
            subprocess.Popen(
                [python, "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", str(BACKEND_PORT), "--reload"],
                cwd=BACKEND,
                env=env,
            )
        )

        if os.environ.get("WITH_WORKER", "0") == "1":
            log("starting pipeline worker")
            procs.append(subprocess.Popen([python, "-m", "app.pipeline.worker"], cwd=BACKEND, env=env))

        if not wait_for(f"{BACKEND_URL}/api/v1/healthz"):
            log("backend did not become healthy — see the logs above")
            return 1
        log("backend is healthy")

        log(f"starting frontend on 0.0.0.0:{FRONTEND_PORT}")
        procs.append(
            subprocess.Popen(
                ["npm", "run", "dev", "--", "--port", str(FRONTEND_PORT)],
                cwd=FRONTEND,
                env={**env, "VITE_PROXY_TARGET": BACKEND_URL, "BROWSER": "none"},
            )
        )

        if wait_for(f"http://127.0.0.1:{FRONTEND_PORT}/", timeout=60):
            log(f"frontend ready  →  http://localhost:{FRONTEND_PORT}")
        log(f"API docs        →  {BACKEND_URL}/docs")
        log("demo logins are listed on the sign-in page (development only)")
        log("press Ctrl+C to stop")

        while True:
            for proc in procs:
                if proc.poll() is not None:
                    log(f"a process exited with code {proc.returncode}; shutting down")
                    return proc.returncode or 1
            time.sleep(1)

    except KeyboardInterrupt:
        log("stopping…")
        return 0
    finally:
        for proc in procs:
            if proc.poll() is None:
                try:
                    proc.send_signal(signal.SIGTERM)
                except Exception:
                    pass
        for proc in procs:
            try:
                proc.wait(timeout=8)
            except Exception:
                proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
