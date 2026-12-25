"""Make a zip to give to someone else. Only the files named here go in: never your history, logs, settings or backups."""

import os
import re
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = ["helper.py", "onboarding.py", "companion.py", "layered.py", "pc_mcp.py", "pointer.py", "render.py", "voice.py",
        "winput.py"]
TEXT = ["Install Freefall Helper.cmd", "Freefall Helper.cmd", "Tutorial.cmd", "START HERE.txt", "requirements.txt"]
PRIVATE = re.compile(r"[\w.+-]+@[\w-]+\.\w+|[A-Z]:\\+Users\\+\w+", re.I)  # an email address or someone's own folder


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(HERE), "Freefall-Helper.zip")
    files = {}
    for name in CODE + TEXT:
        with open(os.path.join(HERE, name), encoding="utf-8-sig") as f:
            files[name] = f.read()
        found = PRIVATE.search(files[name])
        if found:
            sys.exit(f"Stopped: {name} contains something private: {found.group()}")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():  # Windows' own tools want CRLF
            z.writestr("Freefall Helper/" + name, (text.replace("\n", "\r\n") if name in TEXT else text).encode())
    print(out, os.path.getsize(out) // 1024, "KB,", len(files), "files")


if __name__ == "__main__":
    main()
