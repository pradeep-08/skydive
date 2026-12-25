"""Voice through Windows' own voice typing (Win+H).

Windows listens and types the words into the helper's text box; the helper itself never opens
the microphone and starts no speech program. Needs internet: Windows sends the audio to Microsoft.
"""

from __future__ import annotations

import re
import time
import winreg

import winput

MIC = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"
WINDOWS_VOICE = re.compile(r"MicrosoftWindows\.|TextInput|InputApp|Speech", re.I)
QUIET = 2.0       # seconds without new words before the request is sent
GIVE_UP = 20.0    # seconds without any words before the box closes


def mic_users() -> set[str]:
    """The apps Windows reports as using the microphone right now."""
    found = set()
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for path in (MIC, MIC + r"\NonPackaged"):
            try:
                with winreg.OpenKey(root, path) as key:
                    names = [winreg.EnumKey(key, i) for i in range(winreg.QueryInfoKey(key)[0])]
                    for name in names:
                        try:
                            with winreg.OpenKey(key, name) as sub:
                                if (winreg.QueryValueEx(sub, "LastUsedTimeStart")[0]
                                        and not winreg.QueryValueEx(sub, "LastUsedTimeStop")[0]):
                                    found.add(name)
                        except OSError:
                            pass
            except OSError:
                pass
    return found


class VoiceTyping:
    """One dictation into the top bar's text box, driven by Tk timers.

    `bar` needs: entry, in_front(), voice_hint(text), voice_done(text or None)."""

    def __init__(self, root, bar, log, auto_send):
        self.root, self.bar, self.log, self.auto_send = root, bar, log, auto_send
        self.state = "off"  # off, starting, on, stopping
        self.host = None    # the Windows app seen using the microphone for this dictation
        self.run = 0
        self.edited = self.send = False

    @property
    def active(self) -> bool:
        return self.state != "off"

    def start(self):
        if self.active:
            return
        self.run += 1
        self.state, self.host, self.edited = "starting", None, False
        self.before, self.t0 = mic_users(), time.time()
        self.bar.voice_hint("Starting voice…")
        self._press(self.run)

    def _press(self, run):
        """Win+H once the shortcut's own keys are up and the text box really has the keyboard."""
        if run != self.run or self.state != "starting":
            return
        held = any(winput.user32.GetAsyncKeyState(k) & 0x8000 for k in (0x10, 0x11, 0x12, 0x20, 0x5B, 0x5C))
        if held or not self.bar.in_front():
            if time.time() - self.t0 > 2.5:
                self.log("voice: the text box did not get the keyboard")
                self.state = "off"
                self.bar.voice_hint("Click, then Win+H")
                return
            self.root.after(40, self._press, run)
            return
        winput.press("win+h")
        self.state, self.t0 = "on", time.time()
        self.last, self.changed = self.bar.entry.get(), time.time()
        self.root.after(150, self._watch, run)

    def _listening(self) -> bool:
        return self.host is not None and self.host in mic_users()

    def _watch(self, run):
        if run != self.run or self.state != "on":
            return
        now, text = time.time(), self.bar.entry.get()
        if self.host is None:
            new = mic_users() - self.before
            self.host = next((n for n in sorted(new) if WINDOWS_VOICE.search(n)), None)
            if self.host:
                self.log("voice: Windows is listening after %.1f s (%s)" % (now - self.t0, self.host))
        if text != self.last:
            self.last, self.changed = text, now
        if text.strip():
            self.bar.voice_hint("")
            if self.auto_send() and not self.edited and now - self.changed >= QUIET:
                return self.finish()
        elif self.host or now - self.t0 < 4:
            self.bar.voice_hint("Speak now…" if self.host or now - self.t0 > 1 else "Starting voice…")
        else:
            self.bar.voice_hint("No voice? Try Win+H")
        if not text.strip() and now - max(self.t0, self.changed) > GIVE_UP:
            self.log("voice: nothing heard; microphone seen in use:", self.host or "no")
            return self.bar.end_typing()
        self.root.after(150, self._watch, run)

    def finish(self):
        """Stop listening, take the last words, then hand the text over."""
        self._stop(True)

    def cancel(self):
        self.send = False  # also when it was just about to be sent
        self._stop(False)

    def _stop(self, send):
        if self.state not in ("starting", "on"):
            return
        self.run += 1
        self.send = send
        listening = self.state == "on" and self._listening()
        self.state = "stopping"
        if listening:  # otherwise Win+H would switch it on again
            winput.press("win+h")
        self._wait(self.run, time.time())

    def _wait(self, run, since):
        if run != self.run:
            return
        if self._listening() and time.time() - since < 1.5:
            self.root.after(60, self._wait, run, since)
            return
        if self._listening():
            self.log("voice: Windows is still listening")
        self.state = "off"
        self.bar.voice_done(self.bar.entry.get().strip() if self.send else None)
