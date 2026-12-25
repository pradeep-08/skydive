"""The first-run tutorial: connect your own Claude account, know what the helper sees, learn the controls, try a task.

`helper.py` opens it on the first start; `helper.py --tutorial` opens it again at any time.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import tkinter as tk
import webbrowser

from PIL import Image, ImageDraw, ImageTk

import render as R

SETUP_PAGE = "https://code.claude.com/docs/en/setup"
CREATE_NEW_CONSOLE, CREATE_NO_WINDOW = 0x10, 0x08000000
W, H = 580, 520
SAMPLES = (
    ("Say hello in Notepad", "Open Notepad, start a new empty tab and type: Hello from Freefall Helper!"),
    ("Look something up", "Open en.wikipedia.org, find the height of Mount Everest in metres, and tell me."),
    ("Do a sum", "Open Calculator, work out 1250 * 18 and tell me the answer."),
)


def hexc(c) -> str:
    return "#%02x%02x%02x" % tuple(c[:3])


def clean_env() -> dict:
    """The same sign-in the helper itself uses: your Claude account, never an API key."""
    return {k: v for k, v in os.environ.items()
            if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDECODE") and not k.startswith("CLAUDE_CODE_")}


def account(claude: str | None) -> dict:
    """What Claude Code says about the sign-in: {"state": missing | out | other | in, "who", "plan"}."""
    if not claude:
        return {"state": "missing"}
    try:
        out = subprocess.run([claude, "auth", "status"], capture_output=True, text=True, encoding="utf-8", timeout=30,
                             env=clean_env(), stdin=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW).stdout
        d = json.loads(out[out.index("{"):])
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"state": "out"}
    if not d.get("loggedIn"):
        return {"state": "out"}
    if d.get("authMethod") != "claude.ai":
        return {"state": "other"}
    return {"state": "in", "who": d.get("email") or "your account", "plan": (d.get("subscriptionType") or "").lower()}


class Tutorial:
    PAGES = ("welcome", "connect", "safety", "controls", "first")

    def __init__(self, find_claude, log, helper_running: bool = False):
        self.find_claude, self.log, self.helper_running = find_claude, log, helper_running
        self.finished, self.task = False, ""
        self.page, self.agreed, self.pick = 0, False, 0
        self.acc: dict = {"state": "checking"}
        self.shown_acc: dict = {}
        self.checking = self.closed = False
        r = self.root = tk.Tk()
        self.s = min(r.winfo_fpixels("1i") / 96.0, r.winfo_screenheight() / (H + 120))
        self.bg, self.card = hexc(R.PANEL), hexc(R.CARD)
        r.title("Welcome to Freefall Helper")
        r.configure(bg=self.bg)
        r.resizable(False, False)
        w, h = self.px(W), self.px(H)
        x, y = (r.winfo_screenwidth() - w) // 2, max(0, (r.winfo_screenheight() - h) // 2 - self.px(20))
        r.geometry(f"{w}x{h}+{x}+{y}")
        self.icon = ImageTk.PhotoImage(R.flower(1.0, "idle", 0.0))
        r.iconphoto(True, self.icon)
        r.protocol("WM_DELETE_WINDOW", self.close)
        self.foot = tk.Frame(r, bg=self.bg)
        self.foot.pack(fill="x", side="bottom", padx=self.px(34), pady=self.px(20))
        self.body = tk.Frame(r, bg=self.bg)
        self.body.pack(fill="both", expand=True, padx=self.px(34), pady=(self.px(22), 0))
        self.images: list = []
        self.show()
        r.after(200, self._poll)
        r.lift()
        r.focus_force()

    # -- building blocks
    def px(self, v: float) -> int:
        return int(round(v * self.s))

    def text(self, parent, words, size=14, color=R.TEXT, bold=False, pady=(0, 0), width=W - 68):
        lb = tk.Label(parent, text=words, bg=parent["bg"], fg=hexc(color), justify="left", anchor="w", bd=0,
                      wraplength=self.px(width), font=("Segoe UI Semibold" if bold else "Segoe UI", -self.px(size)))
        lb.pack(fill="x", pady=(self.px(pady[0]), self.px(pady[1])))

    def picture(self, img, pady=(0, 0)):
        back = Image.new("RGBA", img.size, R.PANEL + (255,))
        back.alpha_composite(img.convert("RGBA"))
        ph = ImageTk.PhotoImage(back)
        self.images.append(ph)
        tk.Label(self.body, image=ph, bg=self.bg, bd=0).pack(pady=(self.px(pady[0]), self.px(pady[1])))

    def button(self, parent, words, action, main=True, enabled=True):
        """A rounded button that also works with Tab, Space and Enter."""
        f = self.s * 3
        face = R.font(14 * f, "semibold")
        img = Image.new("RGB", (int(face.getlength(words) + 40 * f), int(38 * f)), parent["bg"])
        g = ImageDraw.Draw(img)
        fill = (R.ORANGE if main else (62, 64, 72)) if enabled else (44, 45, 51)
        g.rounded_rectangle((0, 0, img.width - 1, img.height - 1), radius=19 * f, fill=fill)
        g.text((img.width / 2, img.height / 2), words, font=face, anchor="mm", fill=R.WHITE if enabled else R.FAINT)
        ph = ImageTk.PhotoImage(img.reduce(3))
        self.images.append(ph)
        b = tk.Button(parent, image=ph, text=words, command=action, bd=0, relief="flat", bg=parent["bg"],
                      activebackground=parent["bg"], highlightthickness=self.px(1), highlightbackground=parent["bg"],
                      highlightcolor=hexc(R.WHITE), cursor="hand2" if enabled else "arrow",
                      state="normal" if enabled else "disabled")
        b.bind("<Return>", lambda e: b.invoke())
        return b

    def marks(self, parent, round_: bool) -> dict:
        """Tick box or round button at the right size (Windows' own stay tiny on sharp screens), as widget options."""
        f, out = self.s * 3, []
        for on in (False, True):
            img = Image.new("RGB", (int(30 * f), int(22 * f)), parent["bg"])
            g = ImageDraw.Draw(img)
            g.rounded_rectangle((f, 2 * f, 19 * f, 20 * f), radius=(9 if round_ else 5) * f, width=int(1.6 * f),
                                fill=R.ORANGE if on else R.PANEL, outline=R.ORANGE if on else R.DIM)
            if on and round_:
                g.ellipse((6.5 * f, 7.5 * f, 13.5 * f, 14.5 * f), fill=R.WHITE)
            elif on:
                g.line([(5.5 * f, 11 * f), (9 * f, 14.5 * f), (14.8 * f, 7.5 * f)], fill=R.WHITE, width=int(2 * f), joint="curve")
            out.append(ImageTk.PhotoImage(img.reduce(3)))
        self.images += out
        return {"image": out[0], "selectimage": out[1], "indicatoron": False, "compound": "left", "relief": "flat",
                "offrelief": "flat", "overrelief": "flat", "selectcolor": parent["bg"], "bg": parent["bg"],
                "activebackground": parent["bg"], "bd": 0, "cursor": "hand2", "highlightthickness": self.px(1),
                "highlightbackground": parent["bg"], "highlightcolor": hexc(R.WHITE)}

    def box(self):
        f = tk.Frame(self.body, bg=self.card, padx=self.px(16), pady=self.px(12))
        f.pack(fill="x", pady=(0, self.px(10)))
        return f

    # -- pages: each returns (text of the next button, whether it can be pressed)
    def show(self):
        for frame in (self.body, self.foot):
            for child in frame.winfo_children():
                child.destroy()
        self.images.clear()
        self.shown_acc = self.acc
        name = self.PAGES[self.page]
        words, ready = getattr(self, "p_" + name)()
        dots = "  ".join("●" if i == self.page else "○" for i in range(len(self.PAGES)))
        tk.Label(self.foot, text=dots, bg=self.bg, fg=hexc(R.DIM), font=("Segoe UI", -self.px(12))).pack(side="left")
        self.next = self.button(self.foot, words, self.forward, enabled=ready)
        self.next.pack(side="right")
        if self.page:
            self.button(self.foot, "Back", self.back, main=False).pack(side="right", padx=self.px(10))
        if ready:
            self.next.focus_set()

    def p_welcome(self):
        self.picture(R.flower(self.s * 1.5, "idle", 0.0), (8, 6))
        self.text(self.body, "Welcome to Freefall Helper", 26, bold=True, pady=(0, 6))
        self.text(self.body, "Type or say what you want, and Claude does it on your PC with the mouse and keyboard.",
                  15, R.DIM, pady=(0, 18))
        for n, words in enumerate(("Connect your own Claude account", "Know what it can see and do",
                                   "Learn the bar and the shortcuts", "Try your first task"), 1):
            self.text(self.body, f"{n}.   {words}", 15, pady=(0, 7))
        return "Start", True

    def p_connect(self):
        state, inner = self.acc["state"], W - 110
        have, signed = state in ("out", "other", "in"), state == "in"
        self.text(self.body, "Connect your Claude account", 24, bold=True, pady=(0, 6))
        self.text(self.body, "The helper works through Claude Code, signed in as you. Use your own account with a paid "
                             "Claude plan. Never share a login, and never type a password into this app.",
                  14, R.DIM, pady=(0, 14))
        b = self.box()
        self.text(b, "✓  Claude Code is installed" if have else "1.  Claude Code", 16, R.GREEN if have else R.TEXT, True)
        if state == "checking":
            self.text(b, "Checking…", 13, R.DIM)
        elif state == "missing":
            self.text(b, "A window opens and installs it. Answer any question it asks, then come back here.", 13, R.DIM,
                      pady=(2, 10), width=inner)
            row = tk.Frame(b, bg=self.card)
            row.pack(fill="x")
            if shutil.which("winget"):
                self.button(row, "Install Claude Code", self.install).pack(side="left", padx=(0, self.px(10)))
            self.button(row, "Open the guide", lambda: webbrowser.open(SETUP_PAGE), main=False).pack(side="left")
        b = self.box()
        self.text(b, f"✓  Signed in as {self.acc['who']}" if signed else "2.  Sign in", 16,
                  R.GREEN if signed else R.TEXT, True, width=inner)
        if signed:
            plan = self.acc["plan"]
            if plan in ("", "free"):
                self.text(b, "No paid plan was reported for this account, so tasks may be refused.", 13, R.AMBER,
                          pady=(2, 8), width=inner)
            else:
                self.text(b, f"Claude {plan.title()} plan. Not you? Sign in with your own account.", 13, R.DIM,
                          pady=(2, 8), width=inner)
            self.button(b, "Use another account", self.sign_in, main=False).pack(anchor="w")
        elif have:
            self.text(b, "This PC uses an API key or another sign-in. Sign in with your Claude account instead."
                      if state == "other" else "Your browser opens. Sign in to Claude, choose Authorize, then come back. "
                      "This page turns green by itself.", 13, R.DIM, pady=(2, 10), width=inner)
            self.button(b, "Sign in to Claude", self.sign_in).pack(anchor="w")
        else:
            self.text(b, "Available after step 1.", 13, R.DIM)
        return "Next", signed

    def p_safety(self):
        self.text(self.body, "What it can see and do", 24, bold=True, pady=(0, 10))
        for head, words in (
                ("It sees your main screen",
                 "Pictures of it go to Claude (Anthropic) while a task runs. Close anything private first."),
                ("It uses your mouse and keyboard", "Leave them alone while it works."),
                ("You can always stop it", "Press Esc twice, or click the stop button."),
                ("It can make mistakes",
                 "It is told to ask before sending, buying or deleting. Still, watch it and check important results."),
                ("Voice goes to Microsoft", "Windows voice typing turns your speech into text online.")):
            self.text(self.body, head, 15, bold=True)
            self.text(self.body, words, 13, R.DIM, pady=(0, 8))
        self.var = tk.BooleanVar(self.root, self.agreed)
        tk.Checkbutton(self.body, text="I understand, and I'm allowed to use it on this PC", variable=self.var,
                       command=self.agree, fg=hexc(R.TEXT), activeforeground=hexc(R.TEXT), **self.marks(self.body, False),
                       font=("Segoe UI Semibold", -self.px(14))).pack(anchor="w", pady=(self.px(6), 0))
        return "Next", self.agreed

    def p_controls(self):
        self.text(self.body, "How to use it", 24, bold=True, pady=(0, 4))
        self.text(self.body, "This bar sits at the top of your screen:", 14, R.DIM)
        words = "Control computer  ·  5h 15%"
        self.picture(R.top_pill(self.s, words, "mic", width=R.bar_width(words, "mic", "sonnet"), model="sonnet")[0])
        for key, what in (("Control computer", "click it, type a task, press Enter"),
                          ("Ctrl + Space", "speak a task (or click the microphone)"),
                          ("Sonnet", "choose the model: Haiku is fastest, Opus strongest"),
                          ("5h 15%", "how much of your plan's 5-hour limit is used"),
                          ("Esc, Esc", "stop the task now"),
                          ("Right-click", "open the history and details"),
                          ("✕", "close the helper")):
            row = tk.Frame(self.body, bg=self.bg)
            row.pack(fill="x", pady=self.px(4))
            tk.Label(row, text=key, bg=self.bg, fg=hexc(R.ORANGE_LIGHT), width=16, anchor="w",
                     font=("Segoe UI Semibold", -self.px(14))).pack(side="left")
            tk.Label(row, text=what, bg=self.bg, fg=hexc(R.TEXT), anchor="w",
                     font=("Segoe UI", -self.px(14))).pack(side="left")
        self.text(self.body, "While it works, a blue flower shows each step. If it needs you, it asks there with buttons.",
                  13, R.DIM, pady=(8, 0))
        return "Next", True

    def p_first(self):
        self.text(self.body, "Try your first task", 24, bold=True, pady=(0, 6))
        self.text(self.body, "Pick one and copy it. Then click Control computer in the bar, paste it and press Enter."
                  if self.helper_running else
                  "Pick one and start the helper. The task is already typed in the bar: press Enter to run it.",
                  14, R.DIM, pady=(0, 14))
        self.which = tk.IntVar(self.root, self.pick)
        for i, (name, words) in enumerate(SAMPLES):
            b = self.box()
            tk.Radiobutton(b, text=name, variable=self.which, value=i, command=self.choose,
                           fg=hexc(R.TEXT), **self.marks(b, True), activeforeground=hexc(R.TEXT), font=("Segoe UI Semibold", -self.px(15))).pack(anchor="w")
            self.text(b, words, 13, R.DIM, width=W - 110)
        self.text(self.body, "Keep your hands off the mouse and keyboard until the answer appears.", 13, R.DIM)
        return ("Copy and close" if self.helper_running else "Start the helper"), True

    # -- actions
    def agree(self):
        self.agreed = self.var.get()
        self.show()

    def choose(self):
        self.pick = self.which.get()

    def back(self):
        self.page -= 1
        self.show()

    def forward(self):
        if self.page < len(self.PAGES) - 1:
            self.page += 1
            self.show()
            return
        self.finished, self.task = True, SAMPLES[self.pick][1]
        if self.helper_running:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.task)
            self.root.update()
        self.close()

    def close(self):
        self.closed = True
        self.root.destroy()

    def _console(self, cmd: list[str]):
        """A normal visible window, so you can read what the installer or the sign-in says."""
        try:
            subprocess.Popen(cmd, env=clean_env(), creationflags=CREATE_NEW_CONSOLE)
        except OSError as exc:
            self.log("tutorial:", exc)
            webbrowser.open(SETUP_PAGE)

    def install(self):
        self._console(["winget", "install", "--exact", "--id", "Anthropic.ClaudeCode"])

    def sign_in(self):
        claude = self.find_claude()
        if claude:
            self._console([claude, "auth", "login", "--claudeai"])

    def _look(self):
        try:
            self.acc = account(self.find_claude())
        except Exception as exc:
            self.log("tutorial:", exc)
        finally:
            self.checking = False

    def _poll(self):
        """Keep the connect page up to date; Claude Code is asked away from the window's own thread."""
        if self.closed:
            return
        if self.PAGES[self.page] == "connect":
            if self.acc != self.shown_acc:
                self.show()
            if not self.checking:
                self.checking = True
                threading.Thread(target=self._look, daemon=True).start()
        self.root.after(1500, self._poll)

    def run(self) -> tuple[bool, str]:
        self.root.mainloop()
        return self.finished, self.task
