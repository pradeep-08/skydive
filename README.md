# Freefall Helper for Windows

A floating helper that sees your screen and does what you say. Claude is the
brain, through the Claude Code CLI signed in with your Claude plan: no API key.

## Use
- A slim glass bar sits at the top centre of the screen: **Control computer** with the model, a mic and a **✕** that closes the helper.
- Click the model name (**Haiku ⌄**) to switch between Haiku, Sonnet and Opus for the next task.
- Tokens: the pill counts them while a task runs; the answer shows the task's total, how much came from cache, and the time.
- **5h 15%** is how much of your Claude plan's 5-hour limit is used, by everything on your account, not only the helper.
  It comes from Claude Code, costs no tokens, and is refreshed every minute during a task and every 5 minutes otherwise.
- **Ctrl+Space** or click the **mic**, then speak. Windows voice typing (the same as **Win+H**) writes your words in the bar;
  two seconds after you stop, they are sent. **Enter** or the mic sends at once, **Esc** cancels. If you correct the
  words with the keyboard or mouse, press **Enter** to send. Set `auto_send_voice` to false to always press Enter.
- Or click the words **Control computer**, type, and press **Enter** (Esc cancels).
- While it works, the flower's pill shows the task name and a stop button, and the mouse pointer becomes a black
  arrow that glides to each spot (your own pointer returns when the task ends). **Esc twice** also stops. The **✕**
  that appears when you point at the flower swaps it for the small bar.
- When it needs you, the whole question appears under the flower with buttons: **Yes / No**, or one for each choice.
- The answer appears in the same place for a few seconds; click it for details.
- **Right-click the bar** to open the panel: model picker (Haiku / Sonnet / Opus), **Now** and **Chat**
  tabs with steps and token usage, ↺ new chat, ✕ quit.

## Give it to someone else
- Run `.venv\Scripts\python.exe make_share.py`: it makes `Freefall-Helper.zip` next to this folder, without your history,
  logs, settings or backups. They extract it and run **Install Freefall Helper**; the tutorial opens and they sign in to **their own** Claude.
- **Tutorial** (`Tutorial.cmd`) opens the tutorial again.

## Files
| File | What it does |
|---|---|
| `render.py` | Pillow drawing: flower states, pills, top bar, panel |
| `companion.py` | The flower: its own thread, in step with the display's refresh rate |
| `layered.py` | Per-pixel-alpha topmost windows for the flower, top bar and cards |
| `helper.py` | The panel, top bar, hotkey, voice and Claude runner |
| `pc_mcp.py` | MCP server Claude uses: screenshot, act (click, type, keys, scroll, drag, open app, open page, wait), ask |
| `pointer.py` | Swaps the Windows pointer for the black arrow during a task, and back |
| `winput.py` | Windows capture (primary monitor) and input (SendInput), DPI-aware |
| `onboarding.py` | The first-run tutorial |
| `Install Freefall Helper.cmd`, `START HERE.txt`, `make_share.py` | Setup on another PC, its instructions, and the zip for it |
| `voice.py` | Voice through Windows voice typing (Win+H) |
| `speech.ps1` | Offline speech recognition (Windows System.Speech, English); only used with `voice_engine` = offline |
| `config.json` | `size` (0.8 by default; 1.0 is larger, 0.7 smaller), `model` (sonnet / opus / haiku), `voice`, `voice_engine` (windows / offline), `auto_send_voice`, `continue_minutes`, `claude_path` |
| `workspace/frames` | Ready-made animation frames; safe to delete, they are drawn again |
| `workspace/helper.log` | Log for troubleshooting |

## Limits
- Primary monitor only. Apps running as administrator can't receive its clicks.
- Each step sends a screenshot to Anthropic (your Claude plan's terms) and uses your plan's limits.
- The helper's own windows are hidden from its screenshots.
- Voice typing needs internet, and Windows sends your speech to Microsoft to turn it into text. Windows may ask you to
  turn on online speech recognition the first time.
- `voice_engine` = offline keeps speech on the PC, but some antivirus programs stop it; on a work PC, ask IT to allow `speech.ps1` first.

## Requirements
Python 3.10+ venv in `.venv` with `pillow` and `mss`, and Claude Code (bundled with Claude Desktop
or the VS Code extension), signed in once.




## Speed

- Claude sends several steps at once (open, type, press keys...) and gets one screenshot at the end, not one per step.
- The helper waits only until the screen stops changing, and sends no picture when nothing changed.
- Each task starts in a clean chat, so old screenshots are not paid for again. It gets a short text summary of your last
  three requests (within `continue_minutes`). "Continue" after stopping a task still has the whole chat.
- A Claude process is always warm in the background, so a task starts without the start-up wait.
- Long text is pasted; your own clipboard text is put back. If the clipboard holds a picture, files or formatted text,
  the text is typed instead.
- `config.json` → `"model": "haiku"` is fastest. `"effort": "low"` is the default. Use `"medium"` or `"high"` for harder tasks; they are slower.
- When a task finishes, the answer shows under the flower for a few seconds, then the bar comes back.