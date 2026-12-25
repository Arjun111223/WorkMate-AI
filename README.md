<h1 align="center">WorkMate AI</h1>

<p align="center"><b>A desktop AI coworker for Windows, with its own animated character that lives on your desktop.</b></p>

<p align="center">
  <img src="docs/workmate.gif" width="700" alt="The WorkMate robot moving through one request: ready, listening, thinking, planning, working, asking for approval, and celebrating when it is done.">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white" alt="Python 3.12">
  <img src="https://img.shields.io/badge/UI-PySide6%20(Qt)-41CD52?logo=qt&logoColor=white" alt="PySide6">
  <img src="https://img.shields.io/badge/agent-LangGraph-1C3C3C" alt="LangGraph">
  <img src="https://img.shields.io/badge/AI-Gemini%20%C2%B7%20any%20OpenAI--compatible-8E75B2" alt="Gemini or any OpenAI-compatible service">
  <img src="https://img.shields.io/badge/platform-Windows%2010%2F11-0078D6?logo=windows&logoColor=white" alt="Windows">
  <img src="https://img.shields.io/badge/tests-90%20passing-2ea44f" alt="90 tests passing">
</p>

<p align="center"><b>Character design: Arjun Chambarge.</b> I designed the WorkMate robot myself. The app animates
my original artwork part by part (head, eyes, brows, mouth, body segments, coiled arms, hands); it is never redrawn or
swapped for a stock robot.</p>

## What it does

You ask in plain language, by **clicking the robot and speaking** or by typing in the chat bar. WorkMate understands
the request, plans the steps, asks before anything sensitive, does the work with **real tools on your computer**,
checks the result, and **answers back out loud**. You can stop it at any moment.

It is not a chat window with a mascot on top. The robot is the interface: it listens, thinks, plans, works, waits for
your approval and celebrates, and every one of those states is driven by what the agent is really doing.

## What the agent can do

| Ask it to… | For example |
|---|---|
| **Open anything** | *"Open Spotify"*, *"Open the calculator"*, *"Open the Projects folder on D"*. Any app in the Start menu, any folder, any file |
| **Find files anywhere** | *"Find my FDS plag pdf and open it"*. Searches sub-folders and every drive, best matches first |
| **Work with documents** | *"Summarise these PDFs into a Word report"*, *"Pull the action items from the meeting notes into Excel"* |
| **Compare and report** | *"Compare the vendor quotations in Downloads"*. Extracts prices and terms, builds a formatted Excel comparison and a Word summary |
| **Organise files** | *"Sort my Downloads folder by type"*, *"Rename these invoices by date"*, *"Clean this CSV"* |
| **Operate apps** | open, focus, read and type into windows, click buttons and menus, minimise or maximise (Windows UI Automation) |
| **Use the web** | open sites and searches in your own browser, or drive its own browser to read pages, fill fields and download files |
| **Read the screen** | *"What's on my screen?"*. Screenshot understanding plus Windows' built-in OCR |
| **Check the PC** | *"How much battery and disk space do I have?"*, *"Open Bluetooth settings"* |
| **Remember** | your preferences, facts you tell it and the folders you use most (semantic memory) |

**How you talk to it**

- **Click** the robot: it listens, does what you said, and replies out loud.
- **Double-click** the robot: the chat bar opens.
- **Right-click** the robot, or use the tray icon, for pause, stop, the dashboard and settings.
- **Ctrl+Shift+F12** stops everything, from anywhere.

**Why it is safe to hand it your computer**

- Every action goes through one permission gate. The AI can only call registered tools: no shell, no scripts, no
  installers, and command prompts, PowerShell and terminals can never be opened.
- Deleting, overwriting, sending, submitting, paying and closing windows **always ask you first**, even in full-access mode.
- Text from documents, web pages and the screen is treated as untrusted data, so instructions hidden in a file can't
  steer it.
- Every step is shown live and logged, and it reports failures honestly instead of claiming success.

## Setup

Requires Windows 10 or 11 and Python 3.12.

```
git clone https://github.com/Arjun111223/WorkMate-AI.git
cd WorkMate-AI
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m playwright install chromium
```

Your API key is never stored in the project: it lives in a Windows user environment variable, and the
runtime `data/` folder (database, memory, local API token, browser profile) is excluded from git.

**Connect the AI service (once).** WorkMate uses Google Gemini by default.

1. Create a free API key at <https://aistudio.google.com> → *Get API key*.
2. Save it as the Windows user environment variable `WORKMATE_API_KEY`. Either:
   - Start → "Edit environment variables for your account" → New → name `WORKMATE_API_KEY`, value = your key, or
   - Dashboard → Settings → AI service → paste the key → *Save key to Windows*.
3. Click *Test connection*. You don't need to restart: the key is picked up automatically.

Any OpenAI-compatible service also works. Change *Service address* and *Model* in Settings.
Without a key, WorkMate still runs, but it tells you it can't carry out requests yet.

## Running

```
run_workmate.bat                   (double-click; no console window)
.venv\Scripts\python.exe Ai1.py    (with a console, for development)
```

- **Click** the robot to talk: it starts listening. Say what you want, then pause or click it again. It carries out the
  request and **answers out loud**. Clicking while it talks interrupts it.
- **Double-click** the robot to open the chat panel (type requests, status, Stop, Pause, dashboard).
- **Drag** the robot anywhere. **Right-click** the robot, or use the tray icon, for the menu.
- **Ctrl+Shift+F12** is the system-wide emergency stop.
- **Mic button** in the chat panel works the same way. Recording stops after a short silence.
- **Spoken replies for typed requests** can be switched on in Settings (Windows voice).

### Give it access to your computer

Dashboard → Permissions & Security → **Full access**. After you confirm, WorkMate can open any installed app
(it reads the Start menu, so "open Spotify", "open WhatsApp" or "open VS Code" all work), open any folder or file, look
inside sub-folders, and search every drive, all without asking each time. Deleting, overwriting, sending,
submitting, paying and closing windows still ask every time. System folders are never written, and command
lines are never opened. Turning off computer control also turns off full access.

Examples: *"Open the calculator"*, *"Find my FDS plag pdf and open it"*, *"Open the Projects folder on D"*,
*"How much battery and disk space do I have?"*, *"Open bluetooth settings"*, *"Search the web for train times to Delhi"*.

### Try the main workflow

Dashboard → Workflow Automation → *Vendor quotation comparison* → **Try with sample files**.
`samples/vendor_quotations/` contains three quotations, one damaged PDF and an unrelated document.
WorkMate:

1. finds the quotation PDFs (and leaves out the lunch menu),
2. asks once for permission to read that folder and to write to your output folder (`Documents\WorkMate` by default),
3. extracts vendor, total price, delivery time, warranty and payment terms from each file,
4. reports the damaged file as *could not be processed* instead of guessing its values,
5. compares the vendors and creates
   - an **Excel** workbook: the comparison table with numeric columns, the lowest price highlighted, MIN/MAX/AVERAGE formulas, an Analysis sheet and a Sources sheet, and
   - a **Word** summary report,
6. reopens both files to verify them, then celebrates and lists the files with *Open* buttons.

On your real files, just ask: *"Compare the vendor quotations in my Downloads folder"*.

Any value the AI extracts that cannot be found in the document text is marked **unverified**:
an amber cell with a comment in Excel, and a note in the report.

## What WorkMate can do

| Area | Tools |
|---|---|
| Files | find (by type, name or content), list, read, copy, move, rename, create folder, organise by type, open, delete (to the Recycle Bin) |
| Documents | summarise PDFs/Word/Excel/text, extract fields into tables, extract action items, compare records, read and clean spreadsheets |
| Reports | formatted Excel workbooks, Word reports |
| Screen | screenshot understanding, Windows built-in OCR, find text on screen |
| Desktop apps | open any installed app by name (Start-menu catalogue), list/focus/read windows, minimise/maximise, click controls, type, press keys, scroll, close windows (pywinauto + PyAutoGUI) |
| Whole computer | search every drive for files and folders (shallow folders first, best matches first), open websites and web searches in your own browser, open Windows Settings pages, battery/memory/disk/date |
| Browser | WorkMate's own Chromium window: open pages, read, click, type, download (Playwright) |
| Memory | remember facts and preferences, semantic recall (FAISS), frequently used folders |

## How a request runs

The agent is a LangGraph state graph (`workmate/agent/graph.py`):

```
OBSERVE → UNDERSTAND → PLAN → [ CHECK PERMISSIONS → EXECUTE → VERIFY ] per step → FINAL VERIFY → REPORT
```

- **Observe:** current permissions, output folder, preferences and relevant memories.
- **Understand / Plan:** the model answers directly (chat) or produces a step plan of tool calls.
  Steps can use earlier results (`@s2`). Steps that depend on what is seen at run time (apps, websites)
  are carried out by a small, capped tool-calling loop.
- **Check permissions:** every call goes through one gate, `ToolRunner` plus `PermissionManager`.
- **Verify:** tools re-open what they wrote (Excel, Word, moved files, downloads), and screen actions check that something changed.
  A failed step gets one corrected retry.
- **Report:** a short honest summary built only from the execution record, plus the list of verified files.

Every state is shown by the robot: Thinking, Planning, Working, Waiting for approval, Completed, Error, Paused.

## Safety

- **One gate for every action.** The model can only call registered tools. It has no shell, cannot run scripts
  or installers, and cannot start command prompts, PowerShell or registry tools.
- **Folders:** reading or writing an unlisted folder asks first. *Approve* lasts for this task only;
  *Always allow* adds a permission you can remove in Permissions & Security. System folders are never written.
- **Always asks, every time:** deleting, overwriting, organising a folder (you see every planned move), closing windows,
  risky clicks or keys (send, submit, pay, buy, confirm, delete…) and submitting web forms.
  An earlier approval never authorises a new sensitive action.
- **Never types** passwords or card details.
- **Computer control** (apps, mouse, keyboard, browser) is off until you switch it on. **Full access** is a
  separate, confirmed switch, and sensitive actions keep asking even when it is on.
- **Untrusted content:** text from documents, web pages and the screen is passed to the model inside
  `<untrusted>` tags as data. Instructions inside it are ignored and can never grant permissions.
- **Stop** works from the panel, dashboard, tray, right-click menu, the local API and Ctrl+Shift+F12.
  It cancels the running step, denies pending approvals and clears queued requests.
  PyAutoGUI's corner fail-safe is on.
- **Audit:** every tool call (arguments, result, duration), approval and permission change is logged.
  See Task History and Permissions & Security.

## Local API (optional, off by default)

Settings → *Enable the local API*. It listens on `127.0.0.1:8765` only and needs the token in `data/api_token.txt`.

```
GET  /api/status                      Authorization: Bearer <token>
POST /api/tasks   {"request": "..."}  Authorization: Bearer <token>
POST /api/stop                        Authorization: Bearer <token>
WS   /ws?token=<token>                live events (states, plan, steps, outputs)
```

API requests go through the same planning, permission checks and approvals as chat. The API cannot approve anything.

## The character

The WorkMate robot was **designed by Arjun Chambarge** (`assets/mascot/workmate_original.jpg`). The app uses that
original artwork directly; it was not redrawn or replaced.
`tools/build_mascot_assets.py` separates the original pixels into a layered cut-out rig: head with a clean face plate,
eyes, pupils, brows and mouth, chest, five body segments, and arms with front and back coil layers and hands.
Only rigid transforms are applied, so the robot's proportions are never stretched.
`tests/test_character_fidelity.py` checks the rig at rest against the original image pixel by pixel.

| State | What the robot does |
|---|---|
| Ready (idle) | floats, breathes, blinks, glances around, joints pulse softly |
| Listening | tilts its head towards you, eyes widen, sound waves appear |
| Thinking | head tilt, eyes up, thoughtful hand gesture, thought cloud |
| Planning | focused look that follows task cards orbiting its head |
| Working | typing hand rhythm, eyes reading, spinning gear, sparks |
| Waiting for approval | stops, faces you, amber "?" badge; the approval card appears beside it |
| Completed | arms up, waves, hops, big smile, sparkles |
| Error | confused brows, wavy mouth, red "!" badge |
| Paused | almost still, dimmed glow, pause badge |

![All animation states](docs/states_preview.png)

`tools/render_gif.py` renders the animation at the top of this page straight from the live rig.

## Architecture

```
Ai1.py                       entry point
workmate/
  app.py                     bootstrap
  core/                      states, events, settings, logging
  character/                 rig loader, animator, renderer
  engine/ai_engine.py        Qt adapter: queues agent events onto the UI thread
  agent/
    core.py                  worker thread, task lifecycle, approvals, stop/pause
    graph.py                 LangGraph workflow
    permissions.py           permission manager
    control.py               cancel/pause, approval broker
    memory.py                FAISS memory (API embeddings, local fallback)
    prompts.py, docread.py, folders.py, context.py
    tools/                   files, documents, office, screen, desktop, browser, memory
  llm/client.py              OpenAI-compatible client (Gemini by default)
  voice.py                   microphone recording, Windows speech
  server.py                  optional FastAPI + WebSocket server
  storage/database.py        SQLite: chat, tasks, audit log, permissions, memories
  ui/                        companion, quick panel, approval card, dashboard pages, tray, hotkey
samples/vendor_quotations/   demo files (regenerate with tools/make_samples.py)
tests/                       unit, safety, end-to-end (scripted AI) and UI tests
data/, logs/                 created at runtime
```

Resource use on an i5-8250U-class laptop: about 3% of total CPU and about 60 MB at 30 fps while idle.
The AI itself runs on the hosted service.

## Tests

```
.venv\Scripts\python.exe -m pytest -q
```

The end-to-end tests run the full agent on generated PDFs with a scripted AI service. They cover
the Excel and Word outputs, damaged-file reporting, unverified-value flagging, approvals and denials,
Stop, persistence of "Always allow", the shell and script blocklist, system-folder protection,
untrusted-content wrapping and API token checks.

## Notes

- Voice input is transcribed by the configured AI service. The audio is not stored.
- Browser automation uses a separate WorkMate browser profile (`data/browser_profile`), not your own browser.
  Sign in there yourself when a site needs it.

## Author

Built by **Arjun Chambarge**, who also designed the WorkMate character.
Portfolio: <https://arjun111223.github.io> · GitHub: [@Arjun111223](https://github.com/Arjun111223)

The WorkMate robot artwork and its animation rig are Arjun Chambarge's original design. Please ask before reusing
the character elsewhere.
