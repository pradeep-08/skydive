"""Freefall Helper's MCP server (stdio): screenshot, act (several steps at once), ask_user.

Claude Code starts this process. When the floating helper is running it passes
HELPER_PORT and HELPER_TOKEN, and every action is announced to it first, so the
companion pointer flies to the spot before the click, and ask_user shows a
Yes / No question in the bubble. Without the helper the tools still work.
"""

from __future__ import annotations

import json
import os
import re
import socket
import sys
import time
import traceback

import winput

SERVER = {"name": "pc", "version": "0.2.0"}
MAX_STEPS = 12

INSTRUCTIONS = (
    "Controls the user's Windows PC (primary monitor). Coordinates are pixels in the most recent screenshot. "
    "act runs several steps and returns one screenshot at the end."
)

# apps that start at once by command; anything else goes through the Start menu search
DIRECT = {"notepad": "notepad.exe", "calculator": "calc.exe", "calc": "calc.exe", "chrome": "chrome.exe",
          "google chrome": "chrome.exe", "edge": "msedge.exe", "microsoft edge": "msedge.exe",
          "file explorer": "explorer.exe", "explorer": "explorer.exe", "paint": "mspaint.exe",
          "word": "winword.exe", "excel": "excel.exe", "powerpoint": "powerpnt.exe", "settings": "ms-settings:"}
BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe"}


class Overlay:
    """Line-delimited JSON link to the floating helper, if it is running."""

    def __init__(self) -> None:
        self.port = int(os.environ.get("HELPER_PORT", "0") or 0)
        self.token = os.environ.get("HELPER_TOKEN", "")

    def request(self, payload: dict, timeout: float = 5.0) -> dict:
        if not self.port:
            return {"ok": True}
        payload = dict(payload, token=self.token)
        try:
            with socket.create_connection(("127.0.0.1", self.port), timeout=timeout) as s:
                s.settimeout(timeout)
                s.sendall(json.dumps(payload).encode() + b"\n")
                data = b""
                while not data.endswith(b"\n"):
                    chunk = s.recv(65536)
                    if not chunk:
                        break
                    data += chunk
            return json.loads(data or b"{}")
        except (OSError, ValueError):
            return {"ok": True, "offline": True}

    def announce(self, kind: str, x: int | None = None, y: int | None = None, label: str = "") -> None:
        reply = self.request({"t": "point", "kind": kind, "x": x, "y": y, "label": label})
        if reply.get("stopped"):
            raise RuntimeError("The user stopped the task. Do not continue.")


screen = winput.Screen()
overlay = Overlay()


def shot(note: str) -> list[dict]:
    data = screen.screenshot_b64()
    if data is None:
        return [{"type": "text", "text": f"{note} The screen looks the same as in the last screenshot."}]
    return [
        {"type": "text", "text": f"{note} Screenshot is {screen.img_w}x{screen.img_h}."},
        {"type": "image", "data": data, "mimeType": "image/jpeg"},
    ]


def t_screenshot(args):
    overlay.announce("look", label="Looking")
    return shot("Current screen.")


# ---------------------------------------------------------------- steps of act

def point(step: dict, x="x", y="y") -> tuple[int, int]:
    return screen.to_screen(float(step[x]), float(step[y]))


def do_click(s):
    x, y = point(s)
    button = s.get("button", "left")
    count = 2 if s.get("double") else 1
    overlay.announce("click", x, y, "Double-click" if count == 2 else ("Right-click" if button == "right" else "Click"))
    winput.click(x, y, button, count)
    return 0.1, 1.5, False


def do_type(s):
    text = str(s["text"])
    if len(text) > 4000:
        raise ValueError("text over 4000 characters: split it")
    overlay.announce("type", label="Typing")
    winput.type_text(text)
    return (0.2, 3.0, False) if text.endswith("\n") else (0.05, 0.6, False)


def do_keys(s):
    keys = str(s["keys"])
    overlay.announce("key", label=keys)
    if "esc" in keys.lower():
        overlay.request({"t": "agentkey"})
    winput.press(keys)
    return (0.2, 2.5, False) if "enter" in keys.lower() else (0.08, 1.0, False)


def do_scroll(s):
    x, y = point(s)
    direction = s.get("direction", "down")
    if direction not in ("up", "down", "left", "right"):
        raise ValueError("direction is up, down, left or right")
    overlay.announce("scroll", x, y, f"Scroll {direction}")
    winput.scroll(x, y, direction, int(s.get("amount", 5)))
    return 0.12, 1.0, False


def do_drag(s):
    x1, y1 = point(s, "x", "y")
    x2, y2 = point(s, "x2", "y2")
    overlay.announce("click", x1, y1, "Drag")
    winput.drag(x1, y1, x2, y2)
    return 0.1, 1.0, False


def do_open(s):
    name = str(s["app"]).strip()
    if not name or len(name) > 80 or "\n" in name:
        raise ValueError("give a short app name, e.g. Notepad")
    overlay.announce("key", label=f"Open {name}")
    target = DIRECT.get(name.lower())
    if target:
        try:
            os.startfile(target)
            return 0.4, 5.0, True
        except OSError:
            pass  # not installed under that name: search for it
    before = screen._thumb()
    winput.press("win")
    screen.settle(0.2, 1.2, before)
    winput.type_text(name)
    screen.settle(0.4, 1.5)
    winput.press("enter")
    return 0.4, 5.0, True


def do_url(s):
    url = str(s["url"]).strip()
    if "://" not in url:
        url = "https://" + url
    if not re.fullmatch(r"https?://[\w.-]+(:\d+)?([/?#]\S*)?", url, re.IGNORECASE):
        raise ValueError("give a web address (http or https)")
    overlay.announce("key", label="Open page")
    if winput.foreground_exe() in BROWSERS:
        winput.press("ctrl+t" if s.get("new_tab") else "ctrl+l")
        time.sleep(0.15)
        winput.type_text(url + "\n")
    else:
        os.startfile(url)
    return 0.6, 6.0, True


def do_wait(s):
    seconds = max(0.2, min(float(s.get("seconds", 1)), 15))
    overlay.announce("wait", label="Waiting")
    time.sleep(seconds)
    return 0.0, 0.0, False


STEPS = {"click": do_click, "type": do_type, "keys": do_keys, "scroll": do_scroll, "drag": do_drag,
         "open": do_open, "url": do_url, "wait": do_wait}


def t_act(args):
    steps = args.get("steps")
    if not isinstance(steps, list) or not steps:
        raise ValueError("steps is a list of at least one step")
    if len(steps) > MAX_STEPS:
        raise ValueError(f"at most {MAX_STEPS} steps at once")
    for i, step in enumerate(steps, 1):  # check them all before doing any
        if not isinstance(step, dict) or step.get("do") not in STEPS:
            raise ValueError(f"step {i}: do is one of {', '.join(STEPS)}")
    front = winput.foreground_exe()
    for i, step in enumerate(steps, 1):
        now = winput.foreground_exe()
        if step["do"] == "type" and now != front:
            return shot(f"Step {i} (type) was not done: {now or 'another program'} is in front instead of "
                        f"{front or 'the program before'}. Look first. Steps before it were done, later ones were not.")
        big = step["do"] in ("open", "url")
        before = screen._thumb() if big else None
        try:
            least, most, change = STEPS[step["do"]](step)
        except (KeyError, ValueError, TypeError) as exc:
            why = f"missing {exc}" if isinstance(exc, KeyError) else str(exc)
            return shot(f"Step {i} ({step['do']}) failed: {why}. Steps before it were done, later ones were not.")
        if most:
            screen.settle(least, most if i == len(steps) or big else min(most, 1.2), before if change else None)
        if step["do"] in ("open", "url", "click") or (step["do"] == "keys" and re.search(r"win|alt", str(step["keys"]), re.I)):
            front = winput.foreground_exe()  # these may change the program on purpose
    return shot("Done." if len(steps) == 1 else f"All {len(steps)} steps done.")


def t_ask(args):
    q = str(args["question"]).strip()
    options = args.get("options")
    options = [str(o).strip() for o in options if str(o).strip()][:8] if isinstance(options, list) else []
    reply = overlay.request({"t": "ask", "question": q, "options": options}, timeout=600)
    if reply.get("offline") or not overlay.port:
        return [{"type": "text", "text": "No one can answer (helper not running): treat it as NO."}]
    if reply.get("stopped"):
        raise RuntimeError("The user stopped the task. Do not continue.")
    answer = str(reply.get("answer", "no"))
    if options:
        return [{"type": "text", "text": f"The user chose: {answer}"}]
    return [{"type": "text", "text": f"The user answered: {answer.upper()}"}]


TOOLS = {
    "screenshot": (t_screenshot, "Look at the screen when you have not acted yet. Never needed after act, which already returns one.", {}, []),
    "act": (t_act, "Do one or more steps in order, then get ONE screenshot (do not call screenshot as well). Put every step you can already plan into one "
            "call. The helper waits for the screen by itself after each step.", {
        "steps": {"type": "array", "minItems": 1, "maxItems": MAX_STEPS, "items": {
            "type": "object", "required": ["do"], "properties": {
                "do": {"type": "string", "enum": list(STEPS), "description":
                       "open: start an app (app). url: open a web page in the browser (url, new_tab). type: type or paste "
                       "text, a final \\n presses Enter (text). keys: e.g. ctrl+s (keys). click: at x, y (button, double). "
                       "scroll: at x, y (direction, amount in notches). drag: x, y to x2, y2. wait: only for slow loading "
                       "(seconds)."},
                "app": {"type": "string"}, "url": {"type": "string"}, "new_tab": {"type": "boolean"},
                "text": {"type": "string"}, "keys": {"type": "string"},
                "x": {"type": "number"}, "y": {"type": "number"}, "x2": {"type": "number"}, "y2": {"type": "number"},
                "button": {"type": "string", "enum": ["left", "right", "middle"]}, "double": {"type": "boolean"},
                "direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
                "amount": {"type": "integer"}, "seconds": {"type": "number"}}}}}, ["steps"]),
    "ask_user": (t_ask, "Ask the user a question and wait for the answer. Without options the user answers Yes or "
                 "No: use that form before sending, posting, deleting, buying, paying or changing security settings. "
                 "To let the user pick one of several things, give the choices in options.", {
        "question": {"type": "string"},
        "options": {"type": "array", "items": {"type": "string"},
                    "description": "2 to 8 short choices, shown as buttons; leave out for Yes / No"}}, ["question"]),
}


def handle(msg: dict) -> dict | None:
    method, mid = msg.get("method"), msg.get("id")
    if mid is None:
        return None  # notification
    if method == "initialize":
        version = (msg.get("params") or {}).get("protocolVersion", "2025-06-18")
        result = {"protocolVersion": version, "capabilities": {"tools": {}},
                  "serverInfo": SERVER, "instructions": INSTRUCTIONS}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [
            {"name": n, "description": d,
             "inputSchema": {"type": "object", "properties": props, "required": req}}
            for n, (_, d, props, req) in TOOLS.items()]}
    elif method == "tools/call":
        params = msg.get("params") or {}
        name, args = params.get("name"), params.get("arguments") or {}
        if name not in TOOLS:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"unknown tool {name}"}}
        try:
            result = {"content": TOOLS[name][0](args), "isError": False}
        except Exception as exc:  # report to the model, keep serving
            traceback.print_exc(file=sys.stderr)
            result = {"content": [{"type": "text", "text": f"Error: {exc}"}], "isError": True}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "method not found"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def main() -> None:
    stdin = sys.stdin.buffer
    out = sys.stdout.buffer
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        reply = handle(msg)
        if reply is not None:
            out.write(json.dumps(reply).encode() + b"\n")
            out.flush()


if __name__ == "__main__":
    main()
