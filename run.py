"""One-click launcher: python run.py (or double-click start.bat / start.sh).

First run: creates .venv, installs requirements, creates .env from .env.example and asks for an API key.
Every run: checks the key for the chosen model, picks a free port, starts the app, opens the browser.
Standard library only, so it works before anything is installed.
"""
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
VENV_PY = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
ENV_FILE = ROOT / ".env"
KEY_FOR = {"gemini-": "GEMINI_API_KEY", "claude-": "ANTHROPIC_API_KEY", "gpt-": "OPENAI_API_KEY"}


def say(msg: str) -> None:
    print(f"\n>>> {msg}", flush=True)


def read_env(path: Path) -> dict:
    env = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def missing_key(env: dict) -> str | None:
    """Name of the API key the chosen model needs but .env lacks, else None."""
    model = env.get("EXTRACTOR_MODEL", "gemini-3.5-flash-lite")
    for prefix, key in KEY_FOR.items():
        if model.startswith(prefix) and not env.get(key):
            return key
    return None


def free_port(start: int = 8001, tries: int = 50) -> int:
    for port in range(start, start + tries):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise SystemExit("Δεν βρέθηκε ελεύθερο port.")


def ensure_venv() -> None:
    if VENV_PY.exists():
        return
    say("Πρώτη εκτέλεση: εγκατάσταση (1-2 λεπτά, μόνο αυτή τη φορά)...")
    subprocess.check_call([sys.executable, "-m", "venv", str(VENV)])
    subprocess.check_call([str(VENV_PY), "-m", "pip", "install", "-q", "--disable-pip-version-check",
                           "-r", str(ROOT / "requirements.txt")])


def ensure_env() -> dict:
    if not ENV_FILE.exists():
        shutil.copy(ROOT / ".env.example", ENV_FILE)
    env = read_env(ENV_FILE)
    while (key := missing_key(env)):
        say(f"Λείπει το κλειδί {key} στο αρχείο .env.\n"
            f"    Ανοίγει τώρα το .env: γράψτε το κλειδί μετά το '{key}=', αποθηκεύστε και κλείστε το.\n"
            f"    (Με κλειδί μόνο της άλλης εταιρείας: αλλάξτε το EXTRACTOR_MODEL, π.χ. claude-haiku-5-5.)")
        if os.name == "nt":
            subprocess.call(["notepad.exe", str(ENV_FILE)])  # waits until Notepad closes
        else:
            input(f"    Επεξεργαστείτε το {ENV_FILE} και πατήστε Enter...")
        env = read_env(ENV_FILE)
    return env


def main() -> None:
    if sys.version_info < (3, 11):
        raise SystemExit("Χρειάζεται Python 3.11 ή νεότερη: https://www.python.org/downloads/")
    os.chdir(ROOT)
    ensure_venv()
    env = ensure_env()
    port = free_port()
    url = f"http://127.0.0.1:{port}"
    say(f"Η εφαρμογή ανοίγει στο {url}  (μοντέλο: {env.get('EXTRACTOR_MODEL')}). Κλείσιμο: Ctrl+C ή κλείστε το παράθυρο.")
    if not os.getenv("NO_BROWSER"):
        threading.Thread(target=lambda: (time.sleep(2.5), webbrowser.open(url)), daemon=True).start()
    try:
        subprocess.call([str(VENV_PY), "-m", "uvicorn", "app.main:app", "--port", str(port), "--log-level", "warning"])
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
