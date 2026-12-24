![ZeroDive](launcher/logo.png)

# ZeroDive

Talk to your Windows PC: it does the task, or points at the button for you. Works with cheap, fast API models from any provider, or a local one.

## Start

Needs Windows and Python 3.13. After downloading, run these once in this folder: `python -m venv .venv`, then `.venv\Scripts\pip install -r requirements.txt`.

1. Copy `.env.example` to `.env` and put in one key (DeepSeek or OpenRouter is the cheapest start).
2. Check everything: `.venv\Scripts\python -m zerodive doctor`
3. Only for a model set in `.env`: `.venv\Scripts\python -m zerodive calibrate`. Models chosen in the window are checked by themselves.
4. Double-click `ZeroDive.exe`. Keep it in this folder; for the desktop or taskbar, make a shortcut to it or pin it. (`launcher\build.cmd` builds it again.)

A small bar opens at the top of the screen with the microphone on. Drag it anywhere; the X appears when the mouse is on it. Say what you want, for example:

- "Open calculator." "What is 47 times 12?"
- "Which button gives me the square root?" It circles the button by hand, with an arrow and a label, and does not press it. The drawing goes away when you click the button, press Esc, ask for something else, or after 2 minutes.
- "Draw a circle around the dog", "make it blue and thicker", "underline that title", "draw an arrow from this to that", "write hello on the screen", "clear the drawings". It can point at things that are only part of a picture.
- "Okay, press it for me." It remembers the chat until you say "new chat" (or right-click the bar) or close it.
- "Play this game with me", then "faster", "not there, further north". It keeps a goal until all of it is finished, and your next words go on with it. It looks at the pictures, turns and zooms a map or globe with the mouse, and decides by itself instead of asking you.
- "Place the mouse on the taskbar", "on the minimize button of Notepad", "in the top right corner", "a bit to the left". It moves the mouse there and does not click. A taskbar that hides itself comes up.
- "Minimize this", "close Notepad", "close this tab". It clicks the window's own button with the mouse, and asks Windows directly only when that does not work.
- "Stop."

The speaker button turns its spoken answers off or on, and ZeroDive remembers that. The speaker, mic and close buttons also work while a task is running. Subtitles appear only when you ask something, or when a command fails or needs your OK. To turn them off, right-click the bar and untick "Subtitles when I ask something"; "Show the chat" in the same menu has everything that was said. `Ctrl+Alt+G` turns the microphone on and off. It also turns itself off after 3 quiet minutes. You can type instead. One task without the window: `.venv\Scripts\python -m zerodive "open calculator"`. Choose a model with `-m openrouter:openai/gpt-6-luna`.

**When it asks for permission:** say yes or no, or what you want instead. "Don't reset, continue" refuses the reset, and the task goes on with your words. Only a clear yes is taken as a yes.

**To give permission once for a whole task:** name what it may do, in the request or as the answer: "you have my permission to reset", "you can reset as many times as you want", "yes, and don't ask again". Or press "Allow for this task" on the card. It counts for what you named, in the program where it is first used, and until the task is over (Reset: until a new chat). "Don't ask again" without saying for what makes each kind of step ask only once. "Ask me first" takes it back. Paying, transferring money, formatting, and resetting a password, an account or a PC are asked every time. Only your own words count, never text on the screen.

**To change the model:** right-click the bar. Choose the provider, the model and the thinking effort (only the efforts that model offers are shown). If a provider has no key yet, paste one there; it is kept in `.env` on this PC. ZeroDive asks the new model one tiny question first and keeps the old one if it does not answer; the first time, it also checks with six small pictures how well the model points at things. This choice is remembered and comes before `ZERODIVE_MODEL` in `.env`. ZeroDive acts without thinking, where the model allows that, and uses this effort only after two failures in a row. Claude's own address does not take an effort; through OpenRouter it does.

**To change who writes down your speech:** right-click the bar and choose the transcription provider (OpenRouter, Mistral, OpenAI or Groq) and its model. The list shows only models your key may use. ZeroDive lets the new one hear one second of near silence first, and keeps the old one if it does not answer. Only the chosen one ever gets sound. Most models write the words down when you finish speaking; only Inworld's live model shows them while you speak.

**To stop it:** say "stop" or press Esc.

**When you take the mouse:** ZeroDive lets go at once and waits; the bar says "Paused, the mouse is yours". It goes on when the mouse has been still for 2 seconds, or 4 seconds after a click or a key of yours. If you clicked or typed, it looks at the screen again before it does anything. A tiny bump does not count. It cannot notice you during the few milliseconds of its own click, during a drag (under a second), or your keys while it is typing itself. (OpenAI [says](https://help.openai.com/articles/20001745) Skydive pauses too and may take the pointer again when you stop; it gives no time.)

**Close ZeroDive before playing Valorant** or any game with anti-cheat. ZeroDive refuses to start while it sees one running, but its list of games is short.

## Why there is no video

Skydive streams video so the model notices changes. ZeroDive lets the PC notice them instead:

1. Windows tells ZeroDive the name and exact position of each button and field. That goes to the model as text; a screenshot is added only when the list is poor, something failed, or the model asks.
2. The model writes the whole plan in one reply, using names, even for buttons that are not on screen yet.
3. Each line runs as soon as it is written. ZeroDive waits for the button, acts, and checks the result itself.
4. The first failed line stops the plan, and the model gets the new screen and the reason.
5. "Done" is accepted only after a passed check or a fresh look at the screen.

## Measured on this PC, 24 December 2026

No real AI model was used for this first table. Clicks and typing are scored by the page or app that received them, not by ZeroDive.

| Test | Result | Typical time |
|---|---|---|
| Click 100 web buttons by name, 16 to 106 px wide | 100/100 | 332 ms, including the visible mouse movement and the check |
| Click 40 positions, within 2 px | 40/40 | 602 ms, including the same |
| Type into 20 fields, with Hindi, Japanese and emoji | 20/20 | 202 ms |
| Dead, greyed out, duplicated, missing, moving and late buttons, and a password field | 8/8 handled correctly | |
| Calculator sums, all by clicking | 5/5 | 1.0 s per sum |
| 569 characters into Notepad | exact | 96 ms |
| Full loop with a stand-in model | 18/18 | |
| Drawings in the right place, following a moved window (`marks_test.py`) | 19/19 | |
| Someone takes the mouse in the middle of a click, clicks elsewhere, or does so while it types (`accuracy.py jiggle`) | 14/14 | goes on after 2 to 4 s |
| The bar under a real mouse: speaker, typing, dragging, X, subtitles, permission (`bar_test.py`), also during a task | 35/35 | |
| The settings card under a real mouse: provider, key, model search, thinking effort, errors (also choosing the transcriber, `panel_test.py`, stand-in providers) | 35/35 | |
| Spoken commands heard exactly (synthetic US voices, `voice_test.py`) | 17/18 | 0.84 s after you stop talking |
| Closing, minimizing and maximizing windows and closing browser tabs with real clicks, and putting the mouse where it was told (`windows_test.py`) | 23/23 | |
| Spoken commands through the bar to clicks and drawings | 13/13 | |

In the full loop, the stand-in waits 0.56 s and then writes at 400 tokens per second, about the published speed of DeepSeek V4.1 Flash. At that speed the first action lands about 0.6 s after the request, and "47 times 12" in Calculator finishes in 2.1 s.


With the real services, Inworld STT 1.5 and DeepSeek V4.1 Flash 1214, and synthetic voices (Mistral's transcriber has not been measured yet):

| Test | Result |
|---|---|
| Spoken conversation: open, calculate, mark, press it, minimize, close | 9/9 checks, 0.9 to 3.4 s after speaking |
| Drawing on a picture: circle, recolour, arrow, underline, sketch, clear, point (`bench/draw_real.py`) | 7/7 |
| Real tasks: sums, a form, clicking numbered targets | 4/4, 1.2 to 7.3 s |
| The whole path with Inworld live at speaking speed (synthetic Indian voices made by Inworld, which may favour it; clear, echo, noise, quiet) | 86/96 exact, none cut in two, 0.86 s after you stop talking |
| DeepSeek picks the right actions on made-up screens, without thinking (`bench/choices.py`) | 58/60, plan ready after 1.2 s |

Tests that similar projects publish, with DeepSeek V4.1 Flash 1214 and no thinking (`bench/skydive_tasks.py`). ZeroDive gets the names of buttons from Windows and says yes to every permission question; the tasks were also used to find and fix mistakes in ZeroDive, so expect a little less on new ones. The other scores come from those projects and other computers.

| Test | ZeroDive | Published |
|---|---|---|
| [Opensky](https://github.com/saadkamal/opensky/blob/main/docs/desktop-benchmarks.md), 23 everyday tasks | 17/22 before the fixes, then 20/23 and 19/23; median 3.4 and 5.7 s | GPT-6.3 Astra 22 and 23/23, 13.9 and 11.9 s; GPT-6.1 Terra 20/23, 9.0 s |
| [OpenDive](https://github.com/elreco/opendive), 50 desktop tasks and 6 harder ones | 55/56, then 56/56; median 4.8 s | Gemini 4 Live 48/50 |

OpenAI measures Skydive itself with [OSWorld](https://os-world.github.io), which needs virtual machines and was not run.

Run them again (they take over the mouse for about a minute, after the PC has been idle for 15 seconds):

```powershell
.venv\Scripts\python bench\accuracy.py
.venv\Scripts\python bench\end_to_end.py
.venv\Scripts\python bench\marks_test.py
.venv\Scripts\python bench\bar_test.py
.venv\Scripts\python bench\panel_test.py
.venv\Scripts\python bench\draw_real.py
.venv\Scripts\python bench\voice_test.py
.venv\Scripts\python bench\voice_control.py
.venv\Scripts\python bench\windows_test.py
.venv\Scripts\python bench\skydive_tasks.py everyday
.venv\Scripts\python bench\skydive_tasks.py desktop
```

## Limits

- **Barely measured yet:** how often a real model picks the right action. That decides whether it feels as good as Skydive.
- It cannot react to moving things, such as games or video, as fast as Skydive: each look and decision takes about 2 seconds. It plays a guessing game such as Cam Guesser by itself, but how good the guesses are depends on the model.
- Apps that hide their controls fall back to screenshots, which are slower and depend on the model's eyesight.
- Tested only at 125% scaling on one screen.
- It cannot control programs running as administrator.
- Voice is English only and has not been tested with real people, accents or a noisy room. Anyone near the microphone can give it commands while it is on.
- It keeps listening while it speaks, and goes quiet when you talk over it. Loud speakers can still drown you out; headphones or the speaker button avoid that.

## Safety and privacy

- It asks before clicking things like Send, Delete, Pay, Install or Submit, before pressing Enter in chat and mail apps, and before typing into a command window. This works by recognising words and app names, so it can miss some.
- The names and contents of controls in the front window, titles of other open windows, and sometimes a screenshot, go to the model provider you choose. Fields marked as passwords are masked in the list, but not in screenshots. Set `ZERODIVE_VISION=never` to send no screenshots.
- Screenshots are never saved on this PC. The last 8 of a chat stay in memory, so that it remembers what it saw. The latest 3 are sent along with each new one, and all 8 when it is stuck. A new chat (also in the middle of a task) or closing ZeroDive forgets them, on this PC; what the model provider keeps is up to the provider.
- The sound of what you say goes to the transcription service you chose, together with the names of your open apps and desktop shortcuts so it spells them right (names only through OpenRouter). Without a choice in the window, `ZERODIVE_STT`, `ZERODIVE_STT_BACKUP` and `ZERODIVE_STT_FINAL` in `.env` decide. Only speech is sent, not the silence in between, but that includes anyone talking near the microphone while it is on. ZeroDive saves no sound.
- Speech is never turned into text on this PC. When the service cannot be reached or refuses because the credit is low (OpenRouter wants at least $0.50 left on the key for most of them), ZeroDive tells you so.
- While a mark is showing, ZeroDive keeps reading that window on this PC so the mark can follow the button. That is not sent anywhere.
- `logs/` keeps a record of every action on this PC as text, including what you said, typed text and its questions; `logs/speech.jsonl` also says which service wrote down each sentence. A new chat does not delete it.
- Only keys in `.env` are used, unless it says `ZERODIVE_USE_SYSTEM_KEYS=1`.
