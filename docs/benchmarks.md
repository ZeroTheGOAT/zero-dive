# Test results

## Drawn paths and the chimp test

`bench/random_paths.py` draws ways that were never seen before (curves, spirals and mazes) and fails a drag at the first touch of a wall. ZeroDive did 54 of 54 on three draws, in 1.5 to 5 s each. The ball and the goal were given to it, so no AI model took part.

In a chimp test on humanbenchmark.com on 26 December 2026 it passed 21 numbers on its second try; the first ended at 21 after three strikes.

## Windows tests

Measured on one Windows PC on 24 December 2026 unless otherwise noted.

No real AI model was used for this first table. Clicks and typing are scored by the page or app that received them, not by ZeroDive.

| Test | Result | Typical time |
|---|---|---|
| Click 100 web buttons by name, 16 to 106 px wide | 100/100 | 332 ms, including the visible mouse movement and the check |
| Click 40 positions, within 2 px | 40/40 | 602 ms, including the same |
| Type into 20 fields, with Hindi, Japanese and emoji | 20/20 | 202 ms |
| Dead, greyed out, duplicated, missing, moving and late buttons, and a password field | 8/8 handled correctly | |
| Calculator sums, all by clicking | 5/5 | 1.0 s per sum; 2.3 to 2.5 s on 26 December, with the old and the new version |
| 569 characters into Notepad | exact | 96 ms |
| Full loop with a stand-in model | 18/18 | |
| Drawings in the right place, following a moved window (`marks_test.py`) | 19/19 | |
| Someone takes the mouse in the middle of a click, clicks elsewhere, or does so while it types (`accuracy.py jiggle`) | 14/14 | goes on after 2 to 4 s |
| The bar under a real mouse: speaker, typing, dragging, X, subtitles, permission, growing with long text (`bar_test.py`; the 3 newer stop button checks are not in this run), also during a task, with typing in the bar while ZeroDive types elsewhere | 41/41 | |
| The settings card under a real mouse: provider, key, model search, thinking effort, errors, opening it during a task or a question (also choosing the transcriber and the voice, `panel_test.py`, stand-in providers) | 56/56 | |
| The natural voices say numbers, prices, times and names so that a small speech model understands them (`speak_test.py`, 26 December) | 7 of 8 voices; it often misheard "ZeroDive" from Puck | Heart starts after 0.4 s |
| Spoken commands heard exactly (synthetic US voices, `voice_test.py`) | 17/18 | 0.84 s after you stop talking |
| The same with no key, by the earlier small model on this PC, Moonshine Tiny (`voice_test.py --pc`, 25 December) | 15/18 | 0.81 s after you stop talking |
| Closing, minimizing and maximizing windows and closing browser tabs with real clicks, and putting the mouse where it was told (`windows_test.py`) | 23/23 | |
| Spoken commands through the bar to clicks and drawings | 13/13 | |

In the full loop, the stand-in waits 0.56 s and then writes at 400 tokens per second, about the published speed of DeepSeek V4.1 Flash. At that speed the first action lands about 0.6 s after the request, and "47 times 12" in Calculator finishes in 2.1 s.


With the real services, Inworld STT 1.5 and DeepSeek V4.1 Flash 1214, and synthetic voices (Mistral's transcriber has not been measured yet):

| Test | Result |
|---|---|
| Spoken conversation: open, calculate, mark, press it, minimize, close | 9/9 checks, 0.9 to 3.4 s after speaking |
| Drawing on a picture: circle, recolour, arrow, underline, sketch, clear, point (`bench/draw_real.py`) | 7/7 |
| Real tasks: sums, a form, clicking numbered targets | 4/4, 1.2 to 7.3 s |
| The same with adaptive vision (`bench/real_model.py`, 30 December) | 4/4 in three runs, 3.5 to 7.3 s. With one step per look it was 3/4 in three runs: the longer sum failed after 16 to 23 s |
| The whole path with Inworld live at speaking speed (synthetic Indian voices made by Inworld, which may favour it; clear, echo, noise, quiet) | 86/96 exact, none cut in two, 0.86 s after you stop talking |
| Exporting from a stand-in for a Chinese WeChat dashboard, also with corrections, more tasks and questions said meanwhile (`bench/dashboard.py`). It has not been tried on the real site | 6/6 cases, 17 to 70 s |
| Waiting for an upload or a countdown and going on, also while the user writes in another window; lists and summaries in writing; a second task during an upload (`bench/waiting.py`) | 6/6 cases, goes on 3 to 5 s after the end, 9 s when the user is busy |
| DeepSeek picks the right actions on made-up screens, without thinking (`bench/choices.py`, 26 December, three runs) | 75 to 78 of 86, plan ready after 0.8 s; 80 and 81 with the shorter instructions before subtasks and written answers |

### Speech models compared

On 29 December 2026, three speech models wrote down the same 190 recordings (22 minutes). The figures are the share of words that were wrong, with the number of recordings that were exactly right.

| Recordings | TinyASR, on this PC | Moonshine Tiny, on this PC before | Inworld Realtime STT-1.5 |
|---|---|---|---|
| Short commands, synthetic US voice (20) | 2.8%, 18 exact | 23.6%, 13 exact | 0%, 20 exact |
| The same with noise (20) | 8.3%, 16 exact | 40.3%, 9 exact | 0%, 20 exact |
| Indian English, real people (50) | 12.3%, 22 exact | 22.3%, 13 exact | 5.5%, 32 exact |
| FLEURS, real people (50) | 5.9%, 15 exact | 11.7%, 9 exact | 3.2%, 30 exact |
| LibriSpeech, audiobooks (50) | 3.8%, 32 exact | 3.3%, 31 exact | 0.9%, 43 exact |
| Answer to a short command, after it ends | 0.12 s | 0.03 s | 0.31 s |

Inworld got the sound at speaking speed over the internet. The models on this PC got each recording in one piece.

Since 30 December, TinyASR also writes along while you speak. On 24 clean synthetic commands played at speaking speed, the first words typically showed about 0.5 s after speech began, with an update about every 0.3 s, and the final text was ready 0.75 to 0.95 s after the last word. That includes the 0.75 s of silence that ends a sentence. With a half-second pause in the middle of a command, the live words had 14 mistakes in 276 words and a second reading of the whole sentence had 6, so the final words come from that reading.

## Run the ZeroDive tests

These tests take over the mouse after the PC has been idle for 15 seconds. The full desktop suite takes several minutes and uses your model provider's API.

```powershell
.venv\Scripts\python bench\accuracy.py
.venv\Scripts\python bench\end_to_end.py
.venv\Scripts\python bench\marks_test.py
.venv\Scripts\python bench\bar_test.py
.venv\Scripts\python bench\early_test.py
.venv\Scripts\python bench\panel_test.py
.venv\Scripts\python bench\speak_test.py
.venv\Scripts\python bench\draw_real.py
.venv\Scripts\python bench\voice_control.py
.venv\Scripts\python bench\windows_test.py
.venv\Scripts\python bench\live_tasks.py
.venv\Scripts\python bench\random_paths.py
```

