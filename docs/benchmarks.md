# Benchmarks

Measured on one Windows PC, 24 December 2026.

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
| The settings card under a real mouse: provider, key, model search, thinking effort, errors, opening it during a task or a question (also choosing the transcriber and the voice, `panel_test.py`, stand-in providers) | 56/56 | |
| The natural voices say numbers, prices, times and names so that a small speech model understands them (`speak_test.py`, 26 December) | 7 of 8 voices; it often misheard "ZeroDive" from Puck | Heart starts after 0.4 s |
| Spoken commands heard exactly (synthetic US voices, `voice_test.py`) | 17/18 | 0.84 s after you stop talking |
| The same with no key, by the small model on this PC (`voice_test.py --pc`, 25 December) | 15/18 | 0.81 s after you stop talking |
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
.venv\Scripts\python bench\speak_test.py
.venv\Scripts\python bench\draw_real.py
.venv\Scripts\python bench\voice_test.py
.venv\Scripts\python bench\voice_control.py
.venv\Scripts\python bench\windows_test.py
.venv\Scripts\python bench\skydive_tasks.py everyday
.venv\Scripts\python bench\skydive_tasks.py desktop
```

