# Benchmarks

## ZeroDive vs OpenDive on Windows

On 26 December 2026, ZeroDive and OpenDive 1.11.6 ran the same 56 [OpenDive tasks](https://github.com/elreco/opendive/blob/d7f420d75bf1b73687406d8bf7558ca70d29a88b/scripts/bench-tasks.js) on one Windows PC. **Both used the same model, DeepSeek V4.1 Flash 1214 (`deepseek/deepseek-v4.1-flash-1214`), through the same API provider, OpenRouter.** Both used the same API key with reasoning disabled and the same provider order (`inworld/us`, `relace/prime`, `relace`). Fallbacks were enabled, so the serving provider could vary by request.

| Result | ZeroDive | OpenDive |
|---|---:|---:|
| Standard tasks passed | 50/50 | 45/50 |
| Challenges passed | 6/6 | 4/6 |
| **Total passed** | **56/56 (100%)** | **49/56 (87.5%)** |
| Median time on the 49 tasks both passed | 4.725 s | 4.351 s |
| Faster on those 49 tasks | 13 | 36 |

ZeroDive completed seven more tasks. OpenDive finished sooner on 36 of the 49 shared successes. All seven OpenDive misses were wrong selections on the final step.

[View the per-task results (CSV)](results/2026-12-26/windows-comparison.csv) · [Download the interactive report (HTML)](results/2026-12-26/windows-comparison.html) and open it in a browser.

### How we scored the comparison

Each assistant ran one unscored warm-up, then attempted each task once with a 60-second limit. A pass required the correct sequence of actions and a fresh confirmation code. The runs overlapped in time.

- **ZeroDive** used [its Chrome test script](../bench/skydive_tasks.py), real mouse and keyboard input, Windows control names and screenshots as needed. The script removes the instruction to click only by coordinates. It reads the window once before starting the timer.
- **OpenDive** used [its Electron benchmark](https://github.com/elreco/opendive/blob/d7f420d75bf1b73687406d8bf7558ca70d29a88b/scripts/bench.js) with button labels enabled (`OPENDIVE_BENCH_LABELS=1`), screenshots and coordinate clicks. Its timer includes the first screenshot. We set the OpenRouter request options in memory to match ZeroDive.

These synthetic tasks helped us tune ZeroDive. The results describe one Windows run with different input methods and timing boundaries. They do not measure voice control, accessibility, macOS or performance on unfamiliar tasks.

## SwoopDive's random test

[SwoopDive](https://github.com/faysaliteng/swoopdive) has 30 small web pages, drawn from a seed: forms, moving targets, memory games, puzzles, mazes. The pages judge themselves. `bench/random_pages.py` runs them unchanged, at a fixed version, with real mouse and keyboard.

Measured on 26 December 2026 with DeepSeek V4.1 Flash 1214 through OpenRouter, reasoning off, one run per row:

| Run | Solved | Time on the pages | Wrong clicks | Starts | Cost |
|---|---:|---:|---:|---:|---:|
| Before the changes, draw `base-1` | 22/30 | 774 s | 173 | 5 | $0.119 |
| New version, first full run, draw `full-1` | 30/30 | 261 s | 14 | 1 | $0.019 |
| New version, draw `base-1` | 30/30 | 171 s | 3 | 1 | $0.013 |
| New version, draw `final-2` | 10/30 | | 0 | 30 | $0.097 |
| The same with a guard against closing its window, draw `final-3` | 30/30 | 232 s | 3 | 1 | $0.016 |

In `final-2` the model gave a wrong number, which was the X of the test window, and ZeroDive closed it on page 11. It now refuses that unless you asked to close something. After `final-3` we also changed how it plays the card game, and did not repeat the full run.

We used pages of this kind to find and fix mistakes, so these numbers say little about unfamiliar tasks. SwoopDive's README reports 29/30 in 476 s with 35 wrong clicks for itself with the same model. That was another PC, another draw and Edge instead of Chrome, and we did not run SwoopDive.

`bench/random_paths.py` draws ways that were never seen before (curves, spirals and mazes) and fails a drag at the first touch of a wall. ZeroDive did 54 of 54 on three draws, in 1.5 to 5 s each. The ball and the goal were given to it, so no AI model took part.

On five new boards of the card game it took 4 to 7 s each, without a wrong click. In a chimp test on humanbenchmark.com the same day it passed 21 numbers on its second try; the first ended at 21 after three strikes.

## Other Windows benchmarks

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

### Earlier runs and published scores

The table below compares earlier ZeroDive runs with scores other projects published on their own hardware using different models. For the same-model test, see [ZeroDive vs OpenDive on Windows](#zerodive-vs-opendive-on-windows). ZeroDive used DeepSeek V4.1 Flash 1214 with reasoning off, Windows control names and automatic approval of permission prompts.

| Test | ZeroDive | Published |
|---|---|---|
| [Opensky](https://github.com/saadkamal/opensky/blob/main/docs/desktop-benchmarks.md), 23 everyday tasks | 17/22 before the fixes, then 20/23 and 19/23; median 3.4 and 5.7 s | GPT-6.3 Astra 22 and 23/23, 13.9 and 11.9 s; GPT-6.1 Terra 20/23, 9.0 s |
| [OpenDive](https://github.com/elreco/opendive), 50 desktop tasks and 6 harder ones | 55/56, then 56/56; median 4.8 s | Gemini 4 Live 48/50 |

OpenAI measures Skydive itself with [OSWorld](https://os-world.github.io), which needs virtual machines and was not run.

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
.venv\Scripts\python bench\random_pages.py
.venv\Scripts\python bench\random_paths.py
.venv\Scripts\python bench\skydive_tasks.py everyday
.venv\Scripts\python bench\skydive_tasks.py desktop
```

