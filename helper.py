"""Freefall Helper for Windows: a floating, Skydive-style screen helper.

Press Ctrl+Space and speak (or open the panel and type). Claude, through the
Claude Code CLI signed in with your Claude plan (no API key), sees the screen
and acts with the tools in pc_mcp.py. A blue flower shows the task and its state;
the mouse pointer turns into a black arrow and glides to each spot before the click. Esc twice stops a task.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as w
import glob
import hmac
import json
import os
import queue
import re
import secrets
import socketserver
import subprocess
import sys
import math
import threading
import time
import traceback
import winsound
from datetime import datetime

import winput  # first: sets per-monitor DPI awareness
import tkinter as tk
from PIL import Image, ImageTk

import render as R
from companion import HOME_Y, PILL_DY, Companion
from layered import Sprite, exclude_from_capture
from voice import VoiceTyping

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(HERE, "workspace")
os.makedirs(WORK, exist_ok=True)
LOG = os.path.join(WORK, "helper.log")
CREATE_NO_WINDOW = 0x08000000

DEFAULTS = {
    "model": "sonnet",         # sonnet: good and quick; opus: strongest; haiku: fastest
    "voice": True,             # Ctrl+Space starts listening
    "voice_engine": "windows", # windows: Windows voice typing (Win+H); offline: speech.ps1 (antivirus may block it)
    "auto_send_voice": True,   # send what you said right away
    "continue_minutes": 15,    # a new request within this time is told about the ones before it
    "claude_path": "",         # optional: full path to claude.exe
    "size": 0.8,               # size of everything the helper draws: 1.0 is large, 0.7 small
    "onboarded": False,        # the first-run tutorial has been finished
    "effort": "low",           # low = quickest replies; medium / high think longer on hard tasks
}

SYSTEM = """You are Freefall Helper, a fast screen agent controlling the user's Windows PC through the `pc` tools.
Speed matters: the user is waiting. Every call costs seconds, so use as few calls as possible.
- Do the request on their screen with the pc tools; you have no other tools.
- `act` runs many steps in one call and already returns a screenshot of the result: never call screenshot after it. Plan ahead and put every step you are
  already sure of into one call, e.g. open Calculator + type "12*7=" ; or open Notepad + keys ctrl+n + type the text.
- Only click things you can see in the latest screenshot, and end the call where you must look before deciding.
- Take a screenshot first only when you must see the screen (to find something, or to answer a question about it).
- Prefer the quickest reliable route: `url` straight to the page or its search results (youtube.com/results?search_query=...,
  google.com/search?q=..., en.wikipedia.org/wiki/...), `open` for apps, keyboard shortcuts, then clicks.
- The helper already waits for apps and pages; add `wait` only if a screenshot shows something still loading.
- Coordinates are pixels in the latest screenshot. Click the centre of the target.
- Do not explain between calls. Do sums yourself unless the user asks for the Calculator.
- Before anything irreversible or outward-facing (sending a message or email, posting, submitting a form,
  deleting files, buying or paying, installing software, changing security or account settings) call
  ask_user first and continue only on YES. Never put such a step into an `act` call before you have that YES.
- Never type passwords, card numbers or one-time codes; ask the user to do that part. Never move money.
- When the user must pick one of several things (an account, a profile, a file), call ask_user with the choices in
  `options`; never ask that as a yes/no question.
- Never use PowerShell, Command Prompt, a terminal or the Run box as a way around a problem; only when the user asked for
  it. If an app does not work after two tries, stop and say so.
- In Calculator type the sum ending in = and no Enter: Enter would repeat the last operation.
- If the request is only a question about what is on screen, answer it without acting.
- Voice requests come from speech recognition and may contain misheard words: use the likely meaning.
- When finished, reply in one or two short plain sentences: what you did, or what is left for the user.
"""

user32 = ctypes.WinDLL("user32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
winmm = ctypes.WinDLL("winmm")
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32.GetForegroundWindow.restype = w.HWND
user32.GetAncestor.restype = w.HWND
user32.GetAncestor.argtypes = (w.HWND, w.UINT)
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.GetWindowLongPtrW.argtypes = (w.HWND, ctypes.c_int)
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = (w.HWND, ctypes.c_int, ctypes.c_ssize_t)


def log(*parts) -> None:
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%H:%M:%S ") + " ".join(str(p) for p in parts) + "\n")
    except OSError:
        pass


def load_config() -> dict:
    path = os.path.join(HERE, "config.json")
    cfg = dict(DEFAULTS)
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                cfg.update(json.load(f))
        except (OSError, ValueError) as exc:
            log("config.json ignored:", exc)
    else:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(DEFAULTS, f, indent=2)
    return cfg


def save_config(cfg: dict) -> None:
    try:
        with open(os.path.join(HERE, "config.json"), "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except OSError as exc:
        log("config save failed:", exc)


HISTORY = os.path.join(WORK, "history.json")


def load_history() -> dict:
    try:
        with open(HISTORY, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data.get("sessions"), list):
            return data
    except (OSError, ValueError):
        pass
    return {"sessions": []}


def save_history(data: dict) -> None:
    data["sessions"] = data["sessions"][-40:]
    tmp = HISTORY + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1)
        os.replace(tmp, HISTORY)
    except OSError as exc:
        log("history save failed:", exc)


def usage_of(ev: dict) -> dict:
    """Token counts from a stream-json result event (summed over every model it used)."""
    mu = ev.get("modelUsage") or {}
    if mu:
        tin = sum(m.get("inputTokens", 0) + m.get("cacheReadInputTokens", 0) + m.get("cacheCreationInputTokens", 0)
                  for m in mu.values())
        tout = sum(m.get("outputTokens", 0) for m in mu.values())
        cached = sum(m.get("cacheReadInputTokens", 0) for m in mu.values())
    else:
        u = ev.get("usage") or {}
        cached = u.get("cache_read_input_tokens", 0)
        tin = u.get("input_tokens", 0) + cached + u.get("cache_creation_input_tokens", 0)
        tout = u.get("output_tokens", 0)
    return {"in": tin, "out": tout, "cached": cached, "cost": float(ev.get("total_cost_usd") or 0)}


def usage_since(now: dict, before: dict | None) -> dict:
    """Claude Code counts from the start of its process, which serves many tasks: keep only this task's part."""
    return {k: max(0, v - (before or {}).get(k, 0)) for k, v in now.items()}


def usage_live(messages: dict) -> dict:
    """Tokens so far in a running task, from the usage of each reply (by message id)."""
    out = {"in": 0, "out": 0, "cached": 0}
    for u in messages.values():
        cached = u.get("cache_read_input_tokens") or 0
        out["in"] += (u.get("input_tokens") or 0) + cached + (u.get("cache_creation_input_tokens") or 0)
        out["out"] += u.get("output_tokens") or 0
        out["cached"] += cached
    return out


def _version_key(path: str):
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", path)
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)


def find_claude(cfg: dict) -> str | None:
    if cfg.get("claude_path") and os.path.isfile(cfg["claude_path"]):
        return cfg["claude_path"]
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if d and os.path.isabs(d):
            for name in ("claude.exe", "claude.cmd"):
                p = os.path.join(d, name)
                if os.path.isfile(p):
                    return p
    home, appdata = os.path.expanduser("~"), os.environ.get("APPDATA", "")
    found = glob.glob(os.path.join(home, ".local", "bin", "claude.exe"))
    found += glob.glob(os.path.join(appdata, "Claude", "claude-code", "*", "*", "claude.exe"))
    local = os.environ.get("LOCALAPPDATA", "")  # winget; a PATH from before the install does not have it yet
    found += glob.glob(os.path.join(local, "Microsoft", "WinGet", "Links", "claude.exe"))
    found += glob.glob(os.path.join(local, "Microsoft", "WinGet", "Packages", "Anthropic.ClaudeCode*", "claude.exe"))
    found += glob.glob(os.path.join(home, ".vscode", "extensions", "anthropic.claude-code-*",
                                    "resources", "native-binary", "claude.exe"))
    return max(found, key=_version_key) if found else None


def hwnd_of(widget: tk.Misc) -> int:
    return user32.GetAncestor(widget.winfo_id(), 2) or widget.winfo_id()


def window_pid(hwnd) -> int:
    pid = w.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def force_foreground(hwnd) -> None:
    if not hwnd or not user32.IsWindow(hwnd):
        return
    if user32.SetForegroundWindow(hwnd):
        return
    fg = user32.GetForegroundWindow()
    a = user32.GetWindowThreadProcessId(fg, None)
    b = kernel32.GetCurrentThreadId()
    user32.AttachThreadInput(b, a, True)
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        user32.AttachThreadInput(b, a, False)


def work_area() -> tuple[int, int, int, int]:
    r = w.RECT()
    user32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0)
    return r.left, r.top, r.right, r.bottom


def cursor() -> tuple[int, int]:
    return winput.cursor()


def fmt_dur(sec: float) -> str:
    return f"{sec:.1f} s" if sec < 60 else f"{int(sec // 60)}:{int(sec % 60):02d}"


def short(text: str, n: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1] + "…"


# ---------------------------------------------------------------- background threads

class Hotkey(threading.Thread):
    """Ctrl+Space (or Ctrl+Alt+Space if taken) posted to the UI queue."""

    def __init__(self, q: queue.Queue):
        super().__init__(daemon=True)
        self.q, self.label = q, ""
        self.ready = threading.Event()

    def run(self):
        MOD_ALT, MOD_CONTROL, MOD_NOREPEAT, VK_SPACE = 0x1, 0x2, 0x4000, 0x20
        for mods, label in ((MOD_CONTROL, "Ctrl Space"), (MOD_CONTROL | MOD_ALT, "Ctrl Alt Space")):
            if user32.RegisterHotKey(None, 1, mods | MOD_NOREPEAT, VK_SPACE):
                self.label = label
                break
        self.ready.set()
        if not self.label:
            log("no hotkey could be registered")
            return
        msg = w.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312:  # WM_HOTKEY
                self.q.put(("hotkey",))


class EscWatch(threading.Thread):
    """Esc pressed twice within 0.7 s stops the running task."""

    def __init__(self, q: queue.Queue, app: "App"):
        super().__init__(daemon=True)
        self.q, self.app = q, app

    def run(self):
        was_down, last = False, 0.0
        while True:
            time.sleep(0.03)
            down = bool(user32.GetAsyncKeyState(0x1B) & 0x8000)
            if down and not was_down and self.app.running and time.time() - self.app.agent_esc > 1.5:
                now = time.time()
                if now - last < 0.7:
                    self.q.put(("stop", "Esc twice"))
                    last = 0.0
                else:
                    last = now
            was_down = down


class Speech:
    """Persistent offline recognizer (speech.ps1): partial words, audio level, final text."""

    def __init__(self, q: queue.Queue):
        self.q, self.proc, self.ok, self.busy = q, None, False, False
        threading.Thread(target=self._start, daemon=True).start()

    def _start(self):
        try:
            self.proc = subprocess.Popen(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                 os.path.join(HERE, "speech.ps1")],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, encoding="utf-8", errors="replace", creationflags=CREATE_NO_WINDOW)
            first = self.proc.stdout.readline().strip()
            self.ok = first == "READY"
            if not self.ok:
                self.q.put(("speech_err", first[4:] if first.startswith("ERR ") else "speech worker did not start"))
                return
            for line in self.proc.stdout:
                line = line.rstrip("\n")
                if line.startswith("LEVEL "):
                    self.q.put(("level", line[6:]))
                elif line.startswith("PART "):
                    self.q.put(("partial", line[5:]))
                elif line.startswith("TEXT "):
                    self.busy = False
                    self.q.put(("heard", line[5:]))
                elif line == "NONE":
                    self.busy = False
                    self.q.put(("heard", ""))
                elif line.startswith("ERR "):
                    self.busy = False
                    self.q.put(("speech_err", line[4:]))
            self.ok = False
            self.q.put(("speech_err", "speech worker stopped (is a microphone connected?)"))
        except Exception as exc:
            self.q.put(("speech_err", str(exc)))

    def listen(self) -> bool:
        if not self.ok or self.busy or not self.proc or self.proc.poll() is not None:
            return False
        self.busy = True
        self.proc.stdin.write("listen\n")
        self.proc.stdin.flush()
        return True

    def close(self):
        if self.proc and self.proc.poll() is None:
            self.proc.kill()


class Bridge(socketserver.ThreadingTCPServer):
    """Loopback link that pc_mcp.py uses to announce actions and ask questions."""

    daemon_threads = True

    def __init__(self, app: "App"):
        self.app, self.token = app, secrets.token_hex(24)
        super().__init__(("127.0.0.1", 0), BridgeHandler)
        threading.Thread(target=self.serve_forever, daemon=True).start()


class BridgeHandler(socketserver.StreamRequestHandler):
    def handle(self):
        app: App = self.server.app
        try:
            req = json.loads(self.rfile.readline())
        except ValueError:
            return
        if not hmac.compare_digest(str(req.get("token", "")), self.server.token):
            return self._reply({"error": "unauthorized"})
        if app.stopped:
            return self._reply({"stopped": True})
        kind = req.get("t")
        if kind == "agentkey":
            app.agent_esc = time.time()
            return self._reply({"ok": True})
        done, box = threading.Event(), {}
        if kind == "point":
            app.q.put(("point", req, done))
            done.wait(2.0)
            return self._reply({"stopped": True} if app.stopped else {"ok": True})
        if kind == "ask":
            options = [str(o) for o in req.get("options") or []][:8]
            app.q.put(("ask", str(req.get("question", "")), done, box, options))
            while not done.wait(0.2):
                if app.stopped:
                    return self._reply({"stopped": True})
            if app.stopped:  # stopping also closes the question; that is not an answer
                return self._reply({"stopped": True})
            return self._reply({"answer": box.get("answer", "no")})
        self._reply({"error": "unknown"})

    def _reply(self, obj):
        try:
            self.wfile.write(json.dumps(obj).encode() + b"\n")
        except OSError:
            pass


class ClaudeSession:
    """One warm Claude Code process (stream-json in and out), started ahead of time.

    Starting `claude -p` takes most of the wait (about 20 s of a 23 s request in the benchmark),
    so the helper keeps one process running and sends each request as a line on its stdin;
    the model then answers in about 2-4 s. Each request ends with a `result` event. The
    process (and its pc MCP server) stays up between requests and keeps the chat's context.
    """

    def __init__(self, app: "App", resume: str | None = None):
        self.app, self.resume, self.proc = app, resume, None
        self.model, self.effort = app.cfg["model"], app.cfg.get("effort", "low")
        self.totals: dict = {}  # usage already counted for earlier tasks of this process
        self.used = False  # one task per process, so old screenshots are never sent again
        self.started = threading.Event()
        self.lock = threading.Lock()
        self.dead = False
        threading.Thread(target=self._run, daemon=True).start()

    def _cmd(self) -> list[str]:
        app = self.app
        mcp_cfg = os.path.join(WORK, "mcp.json")
        with open(mcp_cfg, "w", encoding="utf-8") as f:
            json.dump({"mcpServers": {"pc": {
                "command": sys.executable.replace("pythonw.exe", "python.exe"),
                "args": [os.path.join(HERE, "pc_mcp.py")],
                "env": {"HELPER_PORT": str(app.bridge.server_address[1]), "HELPER_TOKEN": app.bridge.token,
                        "PYTHONIOENCODING": "utf-8"},
            }}}, f)
        cmd = [app.claude, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
               "--mcp-config", mcp_cfg, "--strict-mcp-config", "--setting-sources", "",
               "--tools", "", "--allowedTools", "mcp__pc",
               "--system-prompt", SYSTEM, "--model", self.model, "--effort", self.effort]
        if self.resume:
            cmd += ["--resume", self.resume]
        return cmd

    def _run(self):
        app = self.app
        env = {k: v for k, v in os.environ.items()
               if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDECODE")
               and not k.startswith("CLAUDE_CODE_")}
        err_tail: list[str] = []
        code = -1
        try:
            self.proc = subprocess.Popen(self._cmd(), cwd=WORK, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                         errors="replace", creationflags=CREATE_NO_WINDOW)
            log("session up:", self.model, self.effort, "resume" if self.resume else "new", "pid", self.proc.pid)
            self.started.set()
            threading.Thread(target=lambda: err_tail.extend(self.proc.stderr.readlines()[-20:]),
                             daemon=True).start()
            for line in self.proc.stdout:
                try:
                    app.q.put(("event", json.loads(line), self))
                except ValueError:
                    log("non-json:", line[:200])
            code = self.proc.wait()
            time.sleep(0.1)
        except Exception:
            log(traceback.format_exc())
            err_tail.append("Could not start Claude Code.")
        finally:
            self.dead = True
            self.started.set()
            app.q.put(("session_end", self, code, "".join(err_tail)[-600:]))

    def send(self, text: str) -> bool:
        """Queue one request. Waits (briefly, off the UI thread) for the process if it is still starting."""
        self.used = True

        def write():
            self.started.wait(30)
            with self.lock:
                if self.dead or not self.proc or self.proc.poll() is not None:
                    self.app.q.put(("session_end", self, -1, "Claude Code stopped before the request."))
                    return
                try:
                    msg = {"type": "user", "message": {"role": "user", "content": text}}
                    self.proc.stdin.write(json.dumps(msg) + "\n")
                    self.proc.stdin.flush()
                except OSError as exc:
                    self.app.q.put(("session_end", self, -1, str(exc)))

        threading.Thread(target=write, daemon=True).start()
        return True

    def ask_limits(self):
        """Ask Claude Code how much of the plan is used. It answers with a control_response; no tokens are spent."""
        def write():
            self.started.wait(30)
            with self.lock:
                if not self.dead and self.proc and self.proc.poll() is None:
                    try:
                        self.proc.stdin.write(json.dumps({"type": "control_request", "request_id": "limits", "request": {
                            "subtype": "get_usage", "skip_behaviors": True}}) + "\n")
                        self.proc.stdin.flush()
                    except OSError:
                        pass

        threading.Thread(target=write, daemon=True).start()

    def kill(self):
        self.dead = True
        if self.proc and self.proc.poll() is None:
            subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"],
                           capture_output=True, creationflags=CREATE_NO_WINDOW)

# ---------------------------------------------------------------- top bar

class TopBar:
    """The minimal glass bar at the top centre of the screen: "Control computer" + mic.
    While the helper listens or works the companion (flower and pill) takes its place, and a question or an
    answer is a card under the same flower: only one thing is ever on screen."""

    GLASS_HEX = "#%02x%02x%02x" % R.GLASS

    def __init__(self, app: "App"):
        self.app, self.s = app, app.s
        self.sprite = Sprite(app.root, clickthrough=False)
        self.sig = None
        self.hits: dict = {}
        self.box = (0, 0, 0, 0)
        self.press = None
        self.levels = [0.0] * 5   # drawn heights
        self.heard = [0.0] * 5    # latest loudness
        self.animating, self.clock = False, time.perf_counter()
        self.partial = ""
        self.flash_text, self.flash_until = "", 0.0
        self.hidden_until = 0.0
        self.typing = False
        self.card_text, self.card_until = "", 0.0
        self.was_down = False
        self.had_card = False
        self.menu_until = 0.0  # the model menu is open until then
        tw = self.tw = tk.Toplevel(app.root)
        tw.overrideredirect(True)
        tw.attributes("-topmost", True)
        tw.configure(bg=self.GLASS_HEX)
        self.entry = tk.Entry(tw, bg=self.GLASS_HEX, fg="#ffffff", insertbackground="#ffffff", relief="flat", bd=0,
                              highlightthickness=0, font=("Segoe UI Semibold", -round(14.7 * self.s)))
        self.entry.pack(fill="both", expand=True)
        self.entry.bind("<Return>", lambda e: self._send())
        self.entry.bind("<Escape>", lambda e: self.end_typing())
        self.entry.bind("<KeyPress>", self._edit_key, add="+")
        self.entry.bind("<Button-1>", lambda e: self._edited("click"), add="+")
        self.voice = VoiceTyping(app.root, self, log, lambda: app.cfg["auto_send_voice"])
        self.hint = tk.Label(tw, bg=self.GLASS_HEX, fg="#989ba4", bd=0, padx=0, pady=0,
                             font=("Segoe UI Semibold", -round(14.7 * self.s)))
        self.hint.bind("<Button-1>", lambda e: self.entry.focus_force())
        self.entry.bind("<FocusOut>", lambda e: app.root.after(150, self._blur))
        tw.update_idletasks()
        h = hwnd_of(tw)
        user32.SetWindowLongPtrW(h, -20, user32.GetWindowLongPtrW(h, -20) | 0x80)
        exclude_from_capture(h)
        tw.withdraw()

    # -- state
    def flash(self, text: str, secs: float):
        self.flash_text, self.flash_until = " ".join(text.split()), time.time() + secs

    def show_card(self, text: str, secs: float):
        """The full answer, shown in the bar itself (click it to open the panel)."""
        self.card_text, self.card_until = text.strip(), time.time() + secs

    def _card(self):
        """The arguments for R.top_card while the bar should be a card, else None."""
        a, now = self.app, time.time()
        if self.typing or a.listening:
            return None
        task = a.task
        if task and task.get("question"):
            return task["question"], tuple(task.get("options") or R.YES_NO)
        if a.running:
            return None
        if self.menu_open():
            ids = [m[0] for m in R.MODELS]
            cur = ids.index(a.cfg["model"]) if a.cfg["model"] in ids else -1
            return "Choose the model for your next task", tuple(m[1] for m in R.MODELS), "", "", cur
        if now < self.card_until and self.card_text:
            footer = ""
            if task and task.get("tokens"):
                footer = R.usage_line(task["tokens"], fmt_dur((task["end"] or now) - task["start"]))
                if a.limit_used():
                    footer += f"  ·  5h limit {a.limit_used()}"
            return self.card_text, None, footer, a.cfg["model"]
        return None

    def menu_open(self) -> bool:
        return time.time() < self.menu_until and not self.app.running

    def _state(self):
        a = self.app
        if self.typing:
            return "", "mic", False
        if a.listening:
            return (self.partial or "Listening…"), "wave", not self.partial
        task = a.task
        if a.running and task and task.get("running"):
            label = a.companion.label or "Working"
            return f"{label}…", "stop", True
        if time.time() < self.flash_until:
            return self.flash_text, "mic", False
        used = a.limit_used()
        return "Control computer" + (f"  ·  5h {used}" if used else ""), "mic", False

    def _place(self, img, card=False):
        l, t, r, b = work_area()
        # the image has a 12 px margin for its shadow
        return (l + r - img.width) // 2, t + int((HOME_Y + PILL_DY - 12 if card else 4) * self.s)

    def tick(self):
        now = time.time()
        if now < self.hidden_until:
            if self.sprite.visible:
                self.sprite.hide()
            return
        clock = time.perf_counter()
        dt, self.clock = min(0.1, clock - self.clock), clock
        card, comp = self._card(), self.app.companion
        if self.had_card and not card and comp.state in ("done", "error"):
            comp.set("hidden")  # the flower leaves together with its answer
        self.had_card = comp.card = bool(card)
        if not card and comp.showing and not self.typing:
            self._fast_timer(False)
            if self.sprite.visible:
                self.sprite.hide()
            self.was_down, self.press = True, None  # a click that began elsewhere is not for the bar
            return
        if card:
            self._fast_timer(False)
            if card != self.sig or not self.sprite.visible:
                self.sig = card
                img, self.hits = R.top_card(self.s, *card)
                self.cur_w = float(R.CARD_W)  # afterwards the bar shrinks back from here
                self.sprite.show(img, *self._place(img, card=not self.menu_open()))
                comp.raise_flower = True
            self._poll_mouse()
            return
        text, right, dim = self._state()
        if right == "wave":
            # bars glide towards the latest loudness, at the same speed on any machine
            fall, ease = math.exp(-3.2 * dt), 1 - math.exp(-22 * dt)
            self.heard = [v * fall for v in self.heard]
            self.levels = [v + (g - v) * ease for v, g in zip(self.levels, self.heard)]
        lv = tuple(round(v, 2) for v in self.levels) if right == "wave" else None
        # the bar eases to the width its content needs ("Control computer" -> "Thinking…")
        model = self.app.cfg["model"] if right == "mic" and not self.typing else ""
        target = 260.0 if self.typing else R.bar_width(text, right, model)
        cur = getattr(self, "cur_w", target)
        cur = target if abs(target - cur) < 1 else cur + (target - cur) * (1 - math.exp(-16 * dt))
        self.cur_w = cur
        self._fast_timer(cur != target or right == "wave")
        sig = (text, right, dim, lv, round(cur), model)
        if sig != self.sig or not self.sprite.visible:
            self.sig = sig
            img, self.hits, self.box = R.bar_frame(self.s, text, right, dim, lv, target, cur, model)
            if self.typing:  # solid, so the text box on top has exactly the same colour
                img = img.copy()
                img.putalpha(img.getchannel("A").point(lambda v: 255 if v > 200 else v))
            x, y = self._place(img)
            self.sprite.show(img, x, y)
        self._poll_mouse()

    def level(self, v: float):
        self.heard = (self.heard + [min(1.0, v / 40.0)])[-5:]

    def _fast_timer(self, on: bool):
        """Windows timers tick every 15.6 ms by default; ask for 1 ms only while something moves."""
        if on != self.animating:
            self.animating = on
            (winmm.timeBeginPeriod if on else winmm.timeEndPeriod)(1)

    # -- mouse (polled: the bar is a layered window outside Tk's widgets)
    def _hit(self, x, y):
        rx, ry = x - self.sprite.pos[0], y - self.sprite.pos[1]
        for name, (hx, hy, hw, hh) in self.hits.items():
            if hx <= rx < hx + hw and hy <= ry < hy + hh:
                return name
        return None

    def _poll_mouse(self):
        left = bool(user32.GetAsyncKeyState(0x01) & 0x8000)
        rightb = bool(user32.GetAsyncKeyState(0x02) & 0x8000)
        x, y = cursor()
        down = left or rightb
        pressed, self.was_down = down and not self.was_down, down  # only a press that starts here counts
        inside = self.sprite.contains(x, y)
        if pressed and inside:
            self.press = ("right" if rightb else "left", self._hit(x, y))
        elif not down and self.press:
            button, name = self.press
            self.press = None
            if not inside:
                return
            if button == "right":
                self.app.toggle_panel()
            elif name:
                self.app.topbar_action(name)

    # -- typing
    def begin_typing(self):
        if self.app.running or self.app.listening:
            return
        self.voice_hint("")
        self.typing = True
        self.sig = None
        self.cur_w = 260.0  # jump straight to the typing width so the box lines up
        self.tick()
        bx, by, bw, bh = self.box
        x, y = self.sprite.pos[0] + bx, self.sprite.pos[1] + by
        self.tw.geometry(f"{bw}x{bh}+{x}+{y}")
        self.tw.deiconify()
        self.tw.lift()
        self.tw.attributes("-topmost", True)
        force_foreground(hwnd_of(self.tw))
        self.entry.focus_force()

    def end_typing(self):
        if not self.typing:
            return
        self.voice.cancel()
        self.typing = False
        self.voice_hint("")
        self.entry.delete(0, "end")
        self.tw.withdraw()
        self.sig = None

    def _blur(self):
        if self.typing and self.app.root.focus_get() is not self.entry:
            if self.voice.active and winput.foreground_exe() == "textinputhost.exe":
                self.app.root.after(300, self._blur)  # Windows' own voice window is in front, not another app
                return
            self.end_typing()

    # -- voice typing: Windows types what it hears into the box
    def begin_voice(self):
        """The mic or Ctrl+Space: start listening; pressed again, send what was heard."""
        if self.voice.active:
            self._send() if self.entry.get().strip() else self.end_typing()
            return
        if not self.typing:
            self.begin_typing()
        if self.typing:
            self.entry.focus_force()
            self.voice.start()

    def in_front(self) -> bool:
        return user32.GetForegroundWindow() == hwnd_of(self.tw)

    def voice_hint(self, text: str):
        """Grey words shown while the box is empty."""
        if text and not self.entry.get():
            self.hint.configure(text=text)
            self.hint.place(x=round(6 * self.s), rely=0.5, anchor="w")
        else:
            self.hint.place_forget()

    def _edited(self, how: str):
        if self.voice.active and not self.voice.edited:
            self.voice.edited = True  # you are correcting the words: Enter sends them
            log("voice: edited by", how)

    def _edit_key(self, e):
        self.hint.place_forget()
        if e.keysym in ("BackSpace", "Delete", "Left", "Right", "Home", "End"):
            self._edited(e.keysym)
        elif 0x30 <= e.keycode <= 0x5A and user32.GetAsyncKeyState(e.keycode) & 0x8000:
            self._edited("typing")  # a real key is down; dictated words arrive without one

    def voice_done(self, text):
        if text is not None and self.typing:
            self._send()

    def _send(self):
        if self.voice.active:
            self.voice.finish()  # comes back here once Windows has stopped listening
            return
        text = self.entry.get().strip()
        self.end_typing()
        if text:
            force_foreground(self.app.last_external)
            self.app.submit(text)


# ---------------------------------------------------------------- the app

TOOL_ACTIVE = {"screenshot": "Looking", "act": "Working", "ask_user": "Needs your OK"}


def step_label(name: str, args: dict) -> str:
    if name == "screenshot":
        return "Looked at the screen"
    if name == "ask_user":
        return "Asked you"
    if name != "act":
        return name
    parts = []
    for s in args.get("steps") or []:
        if not isinstance(s, dict):
            continue
        do = s.get("do")
        if do == "click":
            parts.append("double-clicked" if s.get("double") else "right-clicked" if s.get("button") == "right" else "clicked")
        elif do == "type":
            parts.append(f'typed "{short(str(s.get("text", "")).strip(), 22)}"')
        elif do == "keys":
            parts.append(f"pressed {s.get('keys', '')}")
        elif do == "open":
            parts.append(f"opened {short(str(s.get('app', '')), 22)}")
        elif do == "url":
            parts.append(f"went to {short(str(s.get('url', '')).split('://')[-1], 26)}")
        elif do in ("scroll", "drag", "wait"):
            parts.append({"scroll": "scrolled", "drag": "dragged", "wait": "waited"}[do])
    text = ", ".join(parts) or "worked"
    return text[0].upper() + text[1:]


class App:
    def __init__(self, collapsed: bool):
        self.cfg = load_config()
        self.q: queue.Queue = queue.Queue()
        self.claude = find_claude(self.cfg)
        self.running = self.stopped = False
        self.session: ClaudeSession | None = None
        self.session_fails: list[float] = []
        self.session_id: str | None = None
        self.last_done = 0.0
        self.agent_esc = 0.0
        self.last_external = 0
        self.answer_box = None
        self.task: dict | None = None
        self.listening = False
        self.listen_t0 = 0.0
        self.hint = ""
        self.collapsed = collapsed
        self.pid = os.getpid()
        self.view = "now"
        self.chat_offset = 0
        self.history = load_history()
        if not self.history["sessions"]:
            self._new_history_session()
        last = self.history["sessions"][-1]
        if last.get("id") and last.get("turns"):
            self.session_id = last["id"]
            self.last_done = last["turns"][-1].get("at", 0)

        self.root = tk.Tk()
        try:
            size = max(0.6, min(1.5, float(self.cfg["size"])))
        except (TypeError, ValueError):
            size = DEFAULTS["size"]
        self.s = self.root.winfo_fpixels("1i") / 96.0 * size
        self.logo = R.droplet(self.s * 0.62, glow=False)[0]
        self._build_panel()
        self.companion = Companion(self.s, lambda: self.q.put(("pill_stop",)), log)
        self.limit = None  # (percent of the 5-hour limit used, when it resets)
        self.limit_next, self.limit_tries = 0.0, 0
        self.topbar = TopBar(self)
        self.ignore_heard = False

        self.bridge = Bridge(self)
        self.hotkey = Hotkey(self.q)
        self.hotkey.start()
        self.hotkey.ready.wait(2)
        EscWatch(self.q, self).start()
        offline = self.cfg["voice"] and self.cfg["voice_engine"] == "offline"
        self.speech = Speech(self.q) if offline else None

        if not self.claude:
            self.hint = "Claude Code was not found. Install Claude Desktop and sign in, or set claude_path."
        self._place_corner()
        self.collapse()  # the top bar is the main UI; right-click it to open the panel
        if self.claude:
            self._warm(None)
        if self.hint:
            self.topbar.flash(self.hint, 10)
        self.root.after(30, self._pump)
        self.root.after(33, self._tick)
        self.root.after(300, self._track_foreground)
        self.root.after(1000, self._poll_limit)
        self.root.after(1500, R.top_card, self.s, "warm up\n" * 6)  # so the first answer appears without a hitch
        if os.environ.get("FREEFALL_HELPER_SELFTEST_FLY"):
            l, t, r, b = work_area()
            self.root.after(800, lambda: self.companion.fly_to((l + r) // 2, (t + b) // 2, "Clicking",
                                                                 threading.Event()))
        self.selftest = [p for p in os.environ.get("FREEFALL_HELPER_SELFTEST_PROMPT", "").split("||") if p.strip()]
        if self.selftest:
            delay = int(float(os.environ.get("FREEFALL_HELPER_SELFTEST_DELAY", "1.2")) * 1000)
            self.root.after(delay, self.submit, self.selftest.pop(0))

    # -- panel
    def px(self, v: float) -> int:
        return int(round(v * self.s))

    def _build_panel(self):
        r = self.root
        r.title("Freefall Helper")
        r.overrideredirect(True)
        r.attributes("-topmost", True)
        r.configure(bg="#17181c")
        self.cv = tk.Canvas(r, bg="#17181c", highlightthickness=0, bd=0)
        self.cv.pack(fill="both", expand=True)
        self.bg_item = self.cv.create_image(0, 0, anchor="nw")
        self.placeholder = "Ask Freefall to do something"
        self.entry = tk.Entry(self.cv, bg="#202126", fg="#989ba4", insertbackground="#ee7648", relief="flat",
                              font=("Segoe UI", -round(16 * self.s)), bd=0, highlightthickness=0)
        self.entry.insert(0, self.placeholder)
        self.entry_item = self.cv.create_window(0, 0, window=self.entry, anchor="nw")
        self.entry.bind("<FocusIn>", self._entry_focus)
        self.entry.bind("<FocusOut>", self._entry_blur)
        self.entry.bind("<Return>", lambda e: self.submit())
        self.entry.bind("<Escape>", lambda e: self.collapse())
        self.panel_tl = (0, 0)  # top-left corner of the panel, physical px
        self.cv.bind("<Button-1>", self._click)
        self.cv.bind("<B1-Motion>", self._drag)
        self.cv.bind("<Motion>", self._hover)
        self.cv.bind("<MouseWheel>", self._wheel)
        self.hits: dict = {}
        self.photo = None
        self.drag_from = None
        r.update_idletasks()
        self.panel_hwnd = hwnd_of(r)
        user32.SetWindowLongPtrW(self.panel_hwnd, -20, user32.GetWindowLongPtrW(self.panel_hwnd, -20) | 0x80)
        exclude_from_capture(self.panel_hwnd)
        for attr, val in ((33, 2), (34, 0x00393230)):  # rounded corners, border colour (BGR)
            v = ctypes.c_int(val)
            dwmapi.DwmSetWindowAttribute(self.panel_hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))
        self.panel_anchor = None  # bottom-right corner of the panel, physical px

    def _entry_focus(self, _e):
        if self.entry.get() == self.placeholder:
            self.entry.delete(0, "end")
            self.entry.config(fg="#f2f3f5")

    def _entry_blur(self, _e):
        if not self.entry.get().strip():
            self.entry.delete(0, "end")
            self.entry.insert(0, self.placeholder)
            self.entry.config(fg="#989ba4")

    def _place_corner(self):
        """The panel opens under the top bar, centred."""
        l, t, r, b = work_area()
        self.panel_tl = ((l + r) // 2 - self.px(R.PANEL_W) // 2, t + self.px(62))

    def refresh(self):
        if self.collapsed:
            return
        st = {"hotkey": self.hotkey.label or "no hotkey", "listening": self.listening}
        if self.listening:
            st["status"], st["status_color"] = "Listening", R.ORANGE
        elif self.task and self.task.get("question"):
            st["status"], st["status_color"] = "Waiting for you", R.AMBER
        elif self.running and self.task and self.task.get("running"):
            st["status"], st["status_color"] = "Working", R.ORANGE
        elif self.task and self.task.get("answer_color") == R.PINK:
            st["status"], st["status_color"] = "Error", R.PINK
        elif self.task and not self.task.get("running"):
            st["status"], st["status_color"] = "Done", R.GREEN
        else:
            st["status"], st["status_color"] = "Ready", R.GREEN if self.claude else R.PINK
        key = (self.hotkey.label or "Ctrl Space").replace(" ", "+")
        st["hint"] = self.hint or (f"Press {key} and talk, or type above." if not self.task else "")
        st["model"] = self.cfg["model"]
        if self.task and self.task.get("running") and self.task.get("model") != self.cfg["model"]:
            st["model_note"] = "The new model is used from your next request."
        st["view"] = self.view
        sess = self.history["sessions"][-1]
        turns = sess.get("turns", [])
        st["chat"] = {
            "turns": turns, "offset": self.chat_offset,
            "started": time.strftime("%I:%M %p", time.localtime(sess.get("started", time.time()))).lstrip("0"),
            "totals": {k: sum(t.get(k, 0) for t in turns) for k in ("in", "out", "cost")} if turns else {},
        }
        if self.task:
            t = dict(self.task)
            end = t.get("end") or time.time()
            el = end - t["start"]
            t["elapsed"] = f"{int(el // 60)}:{int(el % 60):02d}"
            steps = []
            for label, state, t0, t1 in t["steps"]:
                dur = fmt_dur((t1 or time.time()) - t0) if state != "current" else "…"
                steps.append((label, state, dur))
            t["steps"] = steps
            st["task"] = t
        img, self.hits, entry = R.panel(self.s, st, self.logo)
        self.photo = ImageTk.PhotoImage(img)
        self.cv.itemconfig(self.bg_item, image=self.photo)
        self.cv.config(width=img.width, height=img.height)
        self.cv.coords(self.entry_item, entry[0], entry[1])
        self.cv.itemconfig(self.entry_item, width=entry[2], height=entry[3])
        x, y = self.panel_tl
        self.root.geometry(f"{img.width}x{img.height}+{x}+{y}")

    def _hit(self, x, y):
        for name, (hx, hy, hw, hh) in self.hits.items():
            if name != "head" and hx <= x < hx + hw and hy <= y < hy + hh:
                return name
        hx, hy, hw, hh = self.hits.get("head", (0, 0, 0, 0))
        return "head" if hx <= x < hx + hw and hy <= y < hy + hh else None

    def _hover(self, e):
        name = self._hit(e.x, e.y)
        self.cv.config(cursor="hand2" if name and name != "head" else ("fleur" if name == "head" else ""))

    def _click(self, e):
        name = self._hit(e.x, e.y)
        self.drag_from = None
        if name == "head":
            self.drag_from = (e.x_root, e.y_root, *self.panel_tl)
        elif name == "quit":
            self.quit()
        elif name == "min":
            self.collapse()
        elif name == "new":
            if self.running:
                self.hint = "Wait for the task to finish (or stop it) before starting a new chat."
            else:
                self.session_id = None
                self.task = None
                self.chat_offset = 0
                if self.history["sessions"][-1].get("turns"):
                    self._new_history_session()
                self._warm(None)
                self.hint = "New chat: the next request starts fresh."
            self.refresh()
        elif name and name.startswith("model:"):
            self.set_model(name.split(":", 1)[1])
        elif name and name.startswith("view:"):
            self.view = name.split(":", 1)[1]
            self.chat_offset = 0
            self.refresh()
        elif name == "mic":
            self.listen()
        elif name == "stop":
            self.stop("Stop button")
        elif name and name.startswith("opt:"):
            self._choose(int(name[4:]))

    def _wheel(self, e):
        if self.view != "chat":
            return
        turns = len(self.history["sessions"][-1].get("turns", []))
        step = 1 if e.delta > 0 else -1
        self.chat_offset = max(0, min(turns - 1, self.chat_offset + step))
        self.refresh()

    def _warm(self, resume: str | None):
        """Start a Claude process now, so the next request does not wait for it to boot."""
        self.limit_next, self.limit_tries = time.time() + 1, 0
        if self.session:
            self.session.kill()
        self.session = ClaudeSession(self, resume) if self.claude else None

    def _new_history_session(self):
        self.history["sessions"].append({"id": None, "started": time.time(), "turns": []})
        save_history(self.history)

    def _record_turn(self, status: str, usage: dict | None = None):
        task = self.task
        if not task or task.get("recorded"):
            return
        task["recorded"] = True
        u = usage or {}
        sess = self.history["sessions"][-1]
        if self.session_id:
            sess["id"] = self.session_id
        sess["turns"].append({
            "q": task["title"], "a": task.get("answer", ""), "model": task.get("model", ""),
            "time": time.strftime("%I:%M %p").lstrip("0"), "at": time.time(),
            "secs": round((task.get("end") or time.time()) - task["start"], 1),
            "steps": sum(1 for s in task["steps"] if not s[0].startswith("Heard")),
            "in": u.get("in", 0), "out": u.get("out", 0), "cached": u.get("cached", 0),
            "cost": round(u.get("cost", 0.0), 5), "status": status,
        })
        save_history(self.history)

    def _drag(self, e):
        if self.drag_from:
            x0, y0, ax, ay = self.drag_from
            self.panel_tl = (ax + e.x_root - x0, ay + e.y_root - y0)
            self.root.geometry(f"+{self.panel_tl[0]}+{self.panel_tl[1]}")

    def expand(self, focus=True):
        self.collapsed = False
        self.root.deiconify()
        self.root.attributes("-topmost", True)
        self.refresh()
        if focus:
            force_foreground(self.panel_hwnd)
            self.entry.focus_force()

    def collapse(self):
        self.collapsed = True
        self.root.withdraw()

    def toggle_panel(self):
        if self.collapsed:
            self.expand(focus=False)
        else:
            self.collapse()

    def topbar_action(self, name: str):
        if name == "mic":
            self.listen()
        elif name == "wave":
            self.cancel_listen()
        elif name == "stop":
            self.stop("Stop button")
        elif name == "model":
            self.topbar.card_until = 0
            self.companion.set("hidden")  # the menu opens in the bar's place
            self.topbar.menu_until = time.time() + 15
        elif name == "cancel":
            self.topbar.menu_until = 0
        elif name and name.startswith("opt:"):
            i = int(name[4:])
            if self.topbar.menu_open():
                self.topbar.menu_until = 0
                if R.MODELS[i][0] != self.cfg["model"]:
                    self.set_model(R.MODELS[i][0])
            else:
                self._choose(i)
        elif name == "close":
            if self.topbar.typing:
                self.topbar.end_typing()
            else:
                self.root.after(1, self.quit)  # not from inside the bar's own tick
        elif name == "details":
            self.topbar.card_until = 0
            self.view = "now"
            self.expand(focus=False)
        elif name == "text":
            self.topbar.begin_typing()

    def suggest(self, task: str):
        """Put the tutorial's first task in the bar; it runs only when you press Enter."""
        self.topbar.begin_typing()
        self.topbar.entry.insert(0, task)

    def cancel_listen(self):
        """Clicking the waveform ends listening; whatever the recognizer still returns is dropped."""
        if self.listening:
            self.listening = False
            self.ignore_heard = True
            self.topbar.partial = ""
            self.companion.set("hidden")
            self.refresh()

    def quit(self):
        self.topbar.end_typing()
        self.stop("quit")
        if self.session:
            self.session.kill()
        if self.speech:
            self.speech.close()
        self.companion.close()
        self.root.destroy()

    # -- actions
    def _track_foreground(self):
        fg = user32.GetForegroundWindow()
        if fg and fg != self.last_external and window_pid(fg) != self.pid and winput.foreground_exe() != "textinputhost.exe":
            self.last_external = fg
        self.root.after(300, self._track_foreground)

    def listen(self):
        if self.running or self.listening:
            return
        if self.cfg["voice"] and self.cfg["voice_engine"] != "offline":
            self.topbar.begin_voice()
            return
        if self.speech and self.speech.busy and self.ignore_heard:
            return  # the recognizer is still finishing a cancelled listen
        if not self.speech or not self.speech.listen():
            self.topbar.begin_typing()
            self.topbar.flash("Voice isn't ready. Type instead.", 3)
            return
        self.listening, self.listen_t0 = True, time.time()
        self.topbar.partial, self.topbar.levels, self.topbar.heard = "", [0.0] * 5, [0.0] * 5
        self.companion.set("listening")
        self.refresh()

    def submit(self, text: str | None = None, heard: float | None = None):
        if self.running:
            return
        if text is None:
            text = self.entry.get()
            if text == self.placeholder:
                text = ""
        text = text.strip()
        if not text:
            return
        if not self.claude:
            self.hint = "Claude Code was not found (set claude_path in config.json)."
            self.expand(focus=False)
            return
        self.entry.delete(0, "end")
        if self.root.focus_get() is not self.entry:
            self._entry_blur(None)
        fresh = time.time() - self.last_done >= self.cfg["continue_minutes"] * 60
        self.session_id = None  # set again when this task's own chat starts
        if fresh:
            if self.history["sessions"][-1].get("turns"):
                self._new_history_session()
        s = self.session
        if (s is None or s.dead or s.used or (fresh and s.resume)
                or s.model != self.cfg["model"] or s.effort != self.cfg.get("effort", "low")):
            self._warm(None)
        # a stopped task keeps its whole chat ("continue"); any other new task only gets a short summary
        context = "" if self.session.resume else self._context()
        self.running, self.stopped, self.hint = True, False, ""
        self.view, self.chat_offset = "now", 0
        self.topbar.card_until = self.topbar.menu_until = 0
        self.topbar.flash_until = 0
        now = time.time()
        self.task = {"title": text, "start": now, "end": None, "running": True, "steps": [], "answer": "",
                     "ids": {}, "usage": {}, "model": self.cfg["model"]}
        if heard is not None:
            self.task["steps"].append([f'Heard "{short(text, 36)}"', "done", now - heard, now])
        self.companion.begin(text)
        self._show_usage()
        self.companion.set("thinking", "Thinking")
        if user32.GetForegroundWindow() == self.panel_hwnd:
            force_foreground(self.last_external)  # give the keyboard back to the app you were in
        self.refresh()
        log("run:", text[:200], "continue" if not fresh else "new", self.cfg["model"])
        self.session.send(context + text)

    def stop(self, why: str):
        if not self.running:
            return
        self.stopped = True
        log("stop:", why)
        if self.session:
            self.session.kill()
            self.session = None
        if self.answer_box:
            self._answer("no")
        if self.task:
            self._close_steps("failed")
            self.task["answer"], self.task["answer_color"] = f"Stopped ({why}).", R.AMBER
            self.task["end"] = time.time()
            self.task["tokens"] = usage_live(self.task["usage"])
            self._record_turn("stopped", self.task["tokens"])
        self.companion.set("paused", "Stopped", hold=1.5)
        self._finish(0, "")
        if why != "quit":
            self._warm(self.session_id)  # a fresh warm process that still remembers this chat

    def _close_steps(self, state="done"):
        for s in self.task["steps"]:
            if s[1] == "current":
                s[1], s[3] = state, time.time()

    def _finish(self, code: int, err: str):
        self.running = False
        self.last_done = time.time()
        if self.task:
            self.task["running"] = False
            self.task["end"] = self.task["end"] or time.time()
            self.task.pop("question", None)
            self.task.pop("options", None)
        if not self.stopped and code != 0 and self.companion.state != "done":
            msg = err.strip().splitlines()[-1] if err.strip() else f"Claude exited with code {code}"
            if "login" in err.lower() or "auth" in err.lower():
                msg = "Claude Code is not signed in. Open Claude Desktop and sign in, then try again."
            if self.task:
                self._close_steps("failed")
                self.task["answer"], self.task["answer_color"] = msg, R.PINK
                self._record_turn("error")
            self.topbar.show_card(msg, 10)
            self.companion.card = True
            self.companion.set("error", msg, hold=11)
            log("finished", code, err)
        self.refresh()

    def _session_end(self, sess: "ClaudeSession", code: int, err: str):
        """The Claude process exited. Ignore old ones; for the current one, fail the task and start another."""
        if sess is not self.session:
            return
        log("session ended", code, err.strip()[-300:])
        self.session = None
        if self.running:
            self._finish(code or 1, err or "Claude Code stopped unexpectedly.")
        now = time.time()
        self.session_fails = [t for t in self.session_fails if now - t < 60] + [now]
        if len(self.session_fails) <= 3:
            self._warm(None)
        else:
            msg = "Claude Code keeps stopping. See workspace/helper.log."
            self.topbar.flash(msg, 10)
            log(msg)

    def _context(self) -> str:
        """The last few requests and answers as text: enough for "open the second one" or "do it again"."""
        turns = self.history["sessions"][-1].get("turns", [])[-3:]
        if not turns:
            return ""
        lines = [f"- They asked: {short(' '.join(x['q'].split()), 300)}\n  You answered: "
                 f"{short(' '.join((x.get('a') or x.get('status', '')).split()), 400)}" for x in turns]
        return "Earlier in this chat, for reference only (already finished):\n" + "\n".join(lines) + "\n\nNew request: "

    def _show_usage(self):
        """Model and tokens so far, as the small line in the flower's pill."""
        u = usage_live(self.task["usage"])
        name, n = R.model_name(self.task["model"]), u["in"] + u["out"]
        parts = [name] + ([f"{R.ktok(n)} tokens"] if n else [])
        if self.limit_used():
            parts.append(f"5h {self.limit_used()}")
        self.companion.sub = "  ·  ".join(parts)

    # -- the plan's 5-hour limit
    def limit_used(self) -> str:
        """e.g. "15%", or "" while it is unknown or the 5 hours have started again."""
        return f"{self.limit[0]}%" if self.limit and time.time() < self.limit[1] else ""

    def _poll_limit(self):
        if self.session and not self.session.dead and time.time() >= self.limit_next:
            self.session.ask_limits()
            self.limit_tries += 1
            # a new process answers "not known yet" at first, so ask again soon; then every minute or five
            self.limit_next = time.time() + (3 if self.limit_tries < 3 else 60 if self.running else 300)
        self.root.after(1000, self._poll_limit)

    def _on_limits(self, ev: dict):
        reply = ev.get("response") or {}
        five = (((reply.get("response") or {}).get("rate_limits") or {}).get("five_hour")) or {}
        try:
            self.limit = round(float(five["utilization"])), datetime.fromisoformat(five["resets_at"]).timestamp()
        except (KeyError, TypeError, ValueError):
            return  # not known yet, or this plan has no such limit
        self.limit_tries = max(self.limit_tries, 3)
        self.limit_next = time.time() + (60 if self.running else 300)
        if self.running and self.task:
            self._show_usage()

    def set_model(self, model: str):
        self.cfg["model"] = model
        save_config(self.cfg)
        log("model:", model)
        if not self.running and self.claude:
            self._warm(None)  # boot the new model now
        self.refresh()

    def _choose(self, i: int):
        """A button of the question was pressed, in the bar or in the panel."""
        options = (self.task or {}).get("options")
        if options and i < len(options):
            self._answer(options[i])
        elif not options and i < 2:
            self._answer(("yes", "no")[i])

    def _answer(self, value: str):
        if self.answer_box is not None:
            box, done = self.answer_box
            box["answer"] = value
            done.set()
            self.answer_box = None
        if self.task:
            self.task.pop("question", None)
            self.task.pop("options", None)
        self.topbar.card_until = 0
        if self.running and not self.stopped:
            self.companion.set("working", "Working")
            force_foreground(self.last_external)
        self.refresh()

    def _on_event(self, ev: dict):
        kind = ev.get("type")
        task = self.task
        if kind == "system" and ev.get("session_id"):
            self.session_id = ev["session_id"]
        elif kind == "control_response":
            self._on_limits(ev)
        elif kind == "assistant" and task:
            m = ev.get("message") or {}
            if m.get("usage"):
                task["usage"][m.get("id")] = m["usage"]
                self._show_usage()
            for block in (ev.get("message") or {}).get("content", []):
                if block.get("type") == "text" and block.get("text", "").strip():
                    task["answer"], task["answer_color"] = block["text"].strip(), R.DIM
                elif block.get("type") == "tool_use":
                    name = block.get("name", "").split("__")[-1]
                    self._close_steps()
                    task["steps"].append([step_label(name, block.get("input") or {}), "current", time.time(), None])
                    task["ids"][block.get("id")] = len(task["steps"]) - 1
                    if self.companion.state not in ("paused",):
                        self.companion.state = "working" if name != "screenshot" else "thinking"
                        self.companion.label = TOOL_ACTIVE.get(name, "Working")
            self.refresh()
        elif kind == "user" and task:
            for block in (ev.get("message") or {}).get("content", []) or []:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    i = task["ids"].get(block.get("tool_use_id"))
                    if i is not None and task["steps"][i][1] == "current":
                        task["steps"][i][1] = "failed" if block.get("is_error") else "done"
                        task["steps"][i][3] = time.time()
            if self.running and self.companion.state == "working":
                self.companion.state, self.companion.label = "thinking", "Thinking"
            self.refresh()
        elif kind == "result":
            self.session_id = ev.get("session_id") or self.session_id
            text = (ev.get("result") or "").strip()
            if task:
                self._close_steps()
                task["end"] = time.time()
                task["running"] = False
            total = usage_of(ev)
            usage = usage_since(total, getattr(self.session, "totals", None))
            if self.session:
                self.session.totals = total
            if task:
                task["tokens"] = usage
            if ev.get("is_error"):
                if task:
                    task["answer"], task["answer_color"] = text or "Claude reported an error.", R.PINK
                    self._record_turn("error", usage)
                self.topbar.show_card(text or "Something went wrong.", 10)
                self.companion.card = True
                self.companion.set("error", text or "Error", hold=11)
            else:
                if task:
                    task["answer"], task["answer_color"] = text, R.TEXT
                    self._record_turn("done", usage)
                secs = 6 + min(14, len(text) / 18)
                self.companion.card = bool(text)
                self.companion.set("done", hold=secs + 1 if text else 2.2)
                if text:
                    # long answers or questions back to you need room: a card under the flower
                    self.topbar.show_card(text, secs)
                winsound.MessageBeep(0x40)
            log("result:", ev.get("subtype"), ev.get("num_turns"), ev.get("duration_ms"), text[:200])
            self._finish(0, "")
            self._warm(None)  # a clean process, started now so the next task does not wait for it
            if getattr(self, "selftest", None):
                self.root.after(2500, self.submit, self.selftest.pop(0))

    def _dodge(self, x, y):
        m = self.px(24)
        if not self.collapsed:
            rx, ry, rw, rh = self.root.winfo_x(), self.root.winfo_y(), self.root.winfo_width(), self.root.winfo_height()
            if rx - m <= x <= rx + rw + m and ry - m <= y <= ry + rh + m:
                self.collapse()
        sp = self.topbar.sprite
        if sp.visible:
            bx, by = sp.pos
            bw, bh = sp.size
            if bx - m <= x <= bx + bw + m and by - m <= y <= by + bh + m:
                # the target is under the bar: step aside while the helper clicks there
                self.topbar.hidden_until = time.time() + 2.5
                sp.hide()

    def _pump(self):
        try:
            while True:
                item = self.q.get_nowait()
                kind = item[0]
                try:
                    if kind == "hotkey":
                        if self.running or self.listening:
                            pass
                        elif self.cfg["voice"]:
                            self.listen()
                        else:
                            self.topbar.begin_typing()
                    elif kind == "level":
                        if self.listening:
                            self.topbar.level(float(item[1] or 0))
                    elif kind == "partial":
                        if self.listening:
                            self.topbar.partial = item[1]
                            words = " ".join(item[1].split())
                            self.companion.label = words if len(words) <= 30 else "…" + words[-29:]
                    elif kind == "heard":
                        if self.ignore_heard:
                            self.ignore_heard = False
                            continue
                        self.listening = False
                        text = item[1].strip()
                        self.topbar.partial = ""
                        if text:
                            if self.cfg["auto_send_voice"]:
                                self.submit(text, heard=self.listen_t0)
                            else:
                                self.topbar.begin_typing()
                                self.topbar.entry.insert(0, text)
                        else:
                            self.topbar.flash("I didn't catch that. Try again.", 2.5)
                            self.companion.set("hidden")
                            self.refresh()
                    elif kind == "speech_err":
                        log("speech:", item[1])
                        self.ignore_heard = False
                        if self.listening:
                            self.listening = False
                            self.companion.set("hidden")
                        self.topbar.flash(f"Voice problem: {short(item[1], 50)}", 5)
                        self.hint = f"Voice problem: {short(item[1], 70)} You can type instead."
                        self.refresh()
                    elif kind == "event":
                        if item[2] is self.session:
                            self._on_event(item[1])
                    elif kind == "session_end":
                        self._session_end(item[1], item[2], item[3])
                    elif kind == "point":
                        req, done = item[1], item[2]
                        label = req.get("label", "") or "Working"
                        if self.stopped:
                            done.set()
                        elif req.get("x") is not None:
                            self._dodge(req["x"], req["y"])
                            self.companion.fly_to(req["x"], req["y"], label, done)
                        else:
                            self.companion.state = "thinking" if req.get("kind") == "look" else "working"
                            self.companion.label = label
                            done.set()
                    elif kind == "ask":
                        q, done, box, options = item[1:5]
                        self.answer_box = (box, done)
                        if self.task:
                            self.task["question"], self.task["options"] = q, options
                        self.companion.card = True
                        self.companion.set("paused", "Needs your answer" if options else "Needs your OK")
                        self.topbar.hidden_until = 0
                        self.refresh()
                        winsound.MessageBeep(0x30)
                    elif kind == "pill_stop":
                        self.cancel_listen() if self.listening else self.stop("Stop button")
                    elif kind == "stop":
                        self.stop(item[1])
                except Exception:
                    log(traceback.format_exc())
        except queue.Empty:
            pass
        self.root.after(12, self._pump)

    def _tick(self):
        try:
            self.topbar.tick()
            if self.running and not self.collapsed and int(time.time() * 2) % 2 == 0:
                now = int(time.time())
                if now != getattr(self, "_last_sec", None):
                    self._last_sec = now
                    self.refresh()
        except Exception:
            log(traceback.format_exc())
        self.root.after(7 if self.topbar.animating else 30, self._tick)


def single_instance() -> bool:
    kernel32.CreateMutexW(None, False, "Local\\FreefallHelperMutex")
    return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS


def tutorial(running: bool) -> tuple[bool, str]:
    """Show the first-run tutorial. Returns (finished, the task to try)."""
    from onboarding import Tutorial
    done, task = Tutorial(lambda: find_claude(load_config()), log, running).run()
    if done:
        save_config({**load_config(), "onboarded": True})
    return done, task


def main():
    first, again, task = single_instance(), "--tutorial" in sys.argv, ""
    if again and not first:
        tutorial(True)
        return
    if not first:
        ctypes.windll.user32.MessageBoxW(None, "Freefall Helper is already running. Press Ctrl+Space.",
                                         "Freefall Helper", 0x40)
        return
    known = load_config()["onboarded"] or any(s.get("turns") for s in load_history()["sessions"])
    if again or not known:
        done, task = tutorial(False)
        if not done and not known:
            return  # closed before the end: nothing starts until it has been read
    app = App(collapsed="--collapsed" in sys.argv)
    if task:
        app.root.after(1500, app.suggest, task)
    try:
        app.root.mainloop()
    finally:
        if app.speech:
            app.speech.close()
        if app.session:
            app.session.kill()


if __name__ == "__main__":
    main()
