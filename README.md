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
- "Stop."

The speaker button turns its spoken answers off or on, and ZeroDive remembers that. The speaker, mic and close buttons also work while a task is running. Subtitles appear only when you ask something, or when a command fails or needs your OK. To turn them off, right-click the bar and untick "Subtitles when I ask something"; "Show the chat" in the same menu has everything that was said. `Ctrl+Alt+G` turns the microphone on and off. It also turns itself off after 3 quiet minutes. You can type instead. One task without the window: `.venv\Scripts\python -m zerodive "open calculator"`. Choose a model with `-m openrouter:openai/gpt-6-luna`.

**When it asks for permission:** say yes or no, or what you want instead. "Don't reset, continue" refuses the reset, and the task goes on with your words. Only a clear yes is taken as a yes.

**To change the model:** right-click the bar. Choose the provider, the model and the thinking effort (only the efforts that model offers are shown). If a provider has no key yet, paste one there; it is kept in `.env` on this PC. ZeroDive asks the new model one tiny question first and keeps the old one if it does not answer; the first time, it also checks with six small pictures how well the model points at things. This choice is remembered and comes before `ZERODIVE_MODEL` in `.env`. Off is the quickest; more thinking is slower and costs more. Claude's own address does not take an effort; through OpenRouter it does.

**To stop it:** say "stop" or press Esc. You can move the mouse while it works. If you click into another program, it goes back to its own window; if you click while it is typing, it stops, so the text cannot end up in the wrong place.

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
| Click 100 web buttons by name, 16 to 106 px wide | 100/100 | 125 ms, including the check |
| Click 40 positions, within 2 px | 40/40 | 407 ms, including the check |
| Type into 20 fields, with Hindi, Japanese and emoji | 20/20 | 202 ms |
| Dead, greyed out, duplicated, missing, moving and late buttons, and a password field | 8/8 handled correctly | |
| Calculator sums, all by clicking | 5/5 | 1.0 s per sum |
| 569 characters into Notepad | exact | 96 ms |
| Full loop with a stand-in model | 15/15 | |
| Drawings in the right place, following a moved window (`marks_test.py`) | 19/19 | |
| Clicks while someone keeps moving the mouse, and clicks elsewhere (`accuracy.py jiggle`) | 43/43 | about 140 ms |
| The bar under a real mouse: speaker, typing, dragging, X, subtitles, permission (`bar_test.py`), also during a task | 32/32 | |
| The settings card under a real mouse: provider, key, model search, thinking effort, errors (`panel_test.py`, stand-in providers) | 26/26 | |
| Spoken commands heard exactly (synthetic US voices) | 14/14 | 0.62 s after you stop talking |
| Spoken commands through the bar to clicks and drawings | 13/13 | |

In the full loop, the stand-in waits 0.56 s and then writes at 400 tokens per second, about the published speed of DeepSeek V4.1 Flash. At that speed the first action lands about 0.6 s after the request, and "47 times 12" in Calculator finishes in 2.1 s.


With the real services, Inworld STT 1.5 and DeepSeek V4.1 Flash 1214, and synthetic voices:

| Test | Result |
|---|---|
| Spoken conversation: open, calculate, mark, press it, minimize, close | 9/9 checks, 0.9 to 3.4 s after speaking |
| Drawing on a picture: circle, recolour, arrow, underline, sketch, clear, point (`bench/draw_real.py`) | 7/7 |
| Real tasks: sums, a form, clicking numbered targets | 4/4, 1.2 to 7.3 s |
| Inworld: sentences heard exactly | 16/18, 0.62 s after you stop talking |
| DeepSeek picks the right actions on made-up screens (`bench/choices.py`) | 41/42 |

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
```

## Limits

- **Barely measured yet:** how often a real model picks the right action. That decides whether it feels as good as Skydive.
- It cannot react to moving things, such as games or video, as fast as Skydive.
- Apps that hide their controls fall back to screenshots, which are slower and depend on the model's eyesight.
- Tested only at 125% scaling on one screen.
- It cannot control programs running as administrator.
- Voice is English only and has not been tested with real people, accents or a noisy room. Anyone near the microphone can give it commands while it is on.
- It keeps listening while it speaks, and goes quiet when you talk over it. Loud speakers can still drown you out; headphones or the speaker button avoid that.

## Safety and privacy

- It asks before clicking things like Send, Delete, Pay, Install or Submit, before pressing Enter in chat and mail apps, and before typing into a command window. This works by recognising words and app names, so it can miss some.
- The names and contents of controls in the front window, titles of other open windows, and sometimes a screenshot, go to the model provider you choose. Fields marked as passwords are masked in the list, but not in screenshots. Set `ZERODIVE_VISION=never` to send no screenshots.
- With `ZERODIVE_STT` set in `.env`, the sound of what you say goes to that service (Inworld, through OpenRouter), together with the names of your open apps and desktop shortcuts so it spells them right. Only speech is sent, not the silence in between, but that includes anyone talking near the microphone while it is on. ZeroDive saves no sound.
- Without `ZERODIVE_STT`, or when the service cannot be reached, speech is turned into text on this PC.
- While a mark is showing, ZeroDive keeps reading that window on this PC so the mark can follow the button. That is not sent anywhere.
- `logs/` keeps a record of every action on this PC, including typed text.
- Only keys in `.env` are used, unless it says `ZERODIVE_USE_SYSTEM_KEYS=1`.
