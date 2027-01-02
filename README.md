<h1 align="center"><img src="launcher/logo.png" width="460" alt="ZeroDive"></h1>

<p align="center"><b>Talk to your Windows PC or Mac. It does the task, or shows you where to click.</b></p>

<p align="center">
  <img src="https://img.shields.io/badge/Windows-0078D4" alt="Windows">
  <img src="https://img.shields.io/badge/macOS-new-000000?logo=apple&logoColor=white" alt="macOS, new">
  <img src="https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white" alt="Python 3.13">
  <img src="https://img.shields.io/badge/unit_tests-1697%2F1697-2ea44f" alt="1697 of 1697 unit tests pass">
  <img src="https://img.shields.io/badge/OpenDive_tasks-56%2F56-2ea44f" alt="56 of 56 OpenDive tasks in the latest run">
</p>

<p align="center"><a href="#quick-start">Quick start</a> · <a href="#what-you-can-say">What you can say</a> · <a href="#test-results">Test results</a> · <a href="#how-it-works">How it works</a> · <a href="#safety-and-privacy">Safety</a> · <a href="docs/guide.md">Full guide</a></p>

<p align="center"><a href="docs/chimp.mp4"><img src="docs/chimp.gif" width="860" alt="ZeroDive plays the chimp test: it reads the numbers, then clicks the hidden squares in order, from 7 numbers up to 10, without a strike."></a><br><sub>It plays the <a href="https://humanbenchmark.com/tests/chimp">chimp test</a>, where the numbers hide after the first click. This is 7 to 10 numbers without a strike, at real speed. <a href="docs/chimp.mp4">Watch as video</a></sub></p>

<p align="center"><img src="docs/screenshots/guide.png" width="860" alt="Asked how to download the code of a GitHub project, ZeroDive circles the green Code button and says to choose Download ZIP."></p>

ZeroDive is an open-source alternative to [OpenAI Skydive](https://openai.com/blog/meet-skydive) for Windows and macOS. A small bar listens, clicks and types with your real mouse and keyboard, checks every step, and draws on the screen to point things out. It runs on the AI model you choose, including cheap, fast ones.

**We believe it is the closest thing to a real Skydive built as open source so far.** You talk, it acts in the apps you already have open, you can interrupt or correct it at any moment, and it does not say "done" without checking. That is our opinion, not a ranking: we have not run every project side by side. The [test results](#test-results) are there so you can judge.

## See it

| It does the task with real clicks | It asks before risky steps |
|---|---|
| <img src="docs/screenshots/calculate.png" width="430" alt="Asked for 18 percent of 2450, ZeroDive works it out in Windows Calculator and answers 441."> | <img src="docs/screenshots/permission.png" width="430" alt="ZeroDive shows the winget command that would install VLC and asks before typing it."> |

<p align="center"><img src="docs/screenshots/settings.png" width="330" alt="The settings card, with provider, model, thinking effort and transcription."><br><sub>Right-click the bar to change the model, the thinking effort or the transcription</sub></p>

<p align="center"><a href="docs/demo.mp4"><img src="docs/demo.gif" width="860" alt="ZeroDive works by voice in Calculator, Wikipedia, a calendar, a web search and Gmail, where it asks before it sends a mail."></a><br><b><a href="docs/demo.mp4">▶ Watch with sound</a></b> (39 seconds)<br><sub>Real app, real programs. Both voices are generated: your ZeroDive speaks with a natural voice you can choose, not heard in this older video. The picture is sped up to 2x in places, and the mail account is covered.</sub></p>

The screenshots show the real app working in real programs, with DeepSeek V4.1 Flash 1214 as the model.

## What it does

- **Does the task.** Opens apps, clicks, types, fills in forms, and handles windows and tabs, by voice or by typing.
- **Shows you instead.** Circles the button, draws arrows, underlines and writes on the screen, without pressing anything.
- **Looks before and after a click.** When it clicks something by sight, it checks that the thing is still there, follows it if it moved, and looks again right after. Fast games skip the second look.
- **Reacts on your PC.** Catching moving things, matching cards, sliding puzzles, snake and dragging through a maze run on your PC without asking the AI at every step.
- **Checks itself.** Each step is checked, and "done" needs a passed check or a fresh look at the screen.
- **Ignores what is not for it.** Talk to someone else or play a video, and the AI leaves it alone and goes on with its task.
- **Gives way to you.** While you move the mouse, ZeroDive can still look and answer questions. Clicks and typing wait until you stop.
- **Remembers the goal.** "Faster" or "not there, further north" continues the same task.
- **Optional screen reader support.** Press `Ctrl+Alt+Shift+G` on Windows or `Control+Option+Shift+G` on Mac to open the typing bar and hear settings and answers. [See testing limits](docs/safety.md#limits).
- **Works with your model.** DeepSeek, OpenRouter, OpenAI, Anthropic, Google Gemini, Moonshot, Fireworks, Groq, Ollama, LM Studio, or any other OpenAI-compatible address.

## Quick start

### On a Mac

You'll need macOS 14 or later on Apple silicon, or macOS 13 or later on Intel. Paste this into Terminal, then follow [the short Mac guide](docs/mac.md).

```bash
curl -fsSL https://raw.githubusercontent.com/ZeroTheGOAT/zero-dive/main/mac/install.sh | bash
```

### On Windows

You need Windows, [Python 3.13](https://www.python.org/downloads/) and an API key from one provider, or a local model.

```powershell
git clone https://github.com/ZeroTheGOAT/zero-dive.git
cd zero-dive
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env
```

1. Put one key in `.env`. DeepSeek or OpenRouter is the cheapest start. Voice works without a key: a small free model then writes down your speech on your PC (36 MB, downloaded once). A transcription service, chosen by right-clicking the bar, hears names and accents better.
2. Check everything: `.venv\Scripts\python -m zerodive doctor`
3. Only for a model set in `.env`: `.venv\Scripts\python -m zerodive calibrate`. Models chosen in the window are checked by themselves.
4. Double-click `ZeroDive.exe`. Keep it in this folder; for the desktop or taskbar, make a shortcut to it or pin it. It shows up as ZeroDive in Task Manager. `launcher\build.cmd` builds it again from [its source](launcher/ZeroDive.cs).

> [!WARNING]
> Close ZeroDive before playing Valorant or any other game with anti-cheat.

## What you can say

| Say | What happens |
|---|---|
| "What is 47 times 12?" | Works it out and tells you |
| "Which button gives me the square root?" | Circles it, and does not press it |
| "Okay, press it for me" | Presses it |
| "Play this game for me" on a wosu! or WebOsu tab | Starts watching for rings locally. Ask during the lead-in, before the first circle appears. Use the default Z and X keys in signed-out, offline practice. |
| "Draw a circle around the dog", "make it blue and thicker" | Draws on the screen, then changes the drawing |
| "Close this tab", "minimize Notepad" | Clicks the window's own button |
| "You can reset as many times as you want" | Stops asking about that step |
| "Don't reset, continue" | Skips that step and goes on |
| "Stop", or press Esc | Stops |

Toggle the microphone with `Ctrl+Alt+G` on Windows or `Control+Option+G` on Mac. See the [full guide](docs/guide.md) and [Mac shortcuts](docs/mac.md#4-talk).

## Test results

### ZeroDive vs OpenDive on Windows

**ZeroDive passed 56 of 56 tasks. OpenDive passed 49 of 56.** OpenDive finished faster on 36 of the 49 tasks both passed.

On 26 December 2026, we ran both assistants on the same Windows PC with **the same model and API provider**. Both used DeepSeek V4.1 Flash 1214 (`deepseek/deepseek-v4.1-flash-1214`) through OpenRouter, with the same API key, reasoning disabled and identical provider preferences. Fallbacks were enabled, so the backend could vary by request.

| Result | ZeroDive | OpenDive 1.11.6 |
|---|---:|---:|
| Standard tasks passed | 50/50 | 45/50 |
| Challenges passed | 6/6 | 4/6 |
| **Total passed** | **56/56 (100%)** | **49/56 (87.5%)** |
| Median time on the 49 tasks both passed | 4.725 s | 4.351 s |
| Faster on those 49 tasks | 13 | 36 |

Each assistant had one warm-up and one scored attempt per task, with a 60-second limit. A pass required the correct actions and a fresh confirmation code. All seven OpenDive misses came on the final selection.

ZeroDive used Chrome, Windows control names and real mouse and keyboard input. OpenDive used screenshots, button labels and coordinate clicks in an isolated Electron window. ZeroDive read the window once before timing began. OpenDive timed the first screenshot too. These synthetic tasks helped us tune ZeroDive, so results on new tasks may differ.

[Benchmark methods](docs/benchmarks.md#zerodive-vs-opendive-on-windows) · [Results (CSV)](docs/results/2026-12-26/windows-comparison.csv) · [Interactive report (download and open in a browser)](docs/results/2026-12-26/windows-comparison.html)

<details>
<summary>All 56 tasks and times in milliseconds</summary>

Tasks 51–56 are the challenges. Failed attempts show the time until the wrong selection and are excluded from the median above.

| ID | Task | ZeroDive (ms) | OpenDive (ms) |
|---:|---|---:|---:|
| 1 | In Inbox, select the message named Invoice Q4, then choose Move to archive | 3399 | 5909 |
| 2 | In Calendar, select the event named Design sync, then choose Join later | 5666 | 4943 |
| 3 | In Files, select the folder named Sketches, then choose Compress | 4966 | 3384 (wrong target) |
| 4 | In Music, select the album named Keys, then choose Queue | 5233 | 4557 |
| 5 | In Projects, select the ticket named Audit links, then choose Start work | 2951 | 4670 |
| 6 | In Expenses, select the expense named Taxi, then choose Add to report | 6772 | 4748 |
| 7 | In Editor, select the document named Roadmap, then choose Open preview | 4725 | 4311 |
| 8 | In Calls, select the contact named Sasha, then choose Mute notifications | 4293 | 4179 |
| 9 | In Photos, select the collection named Prague, then choose Add to library | 5755 | 4541 |
| 10 | In Browser, select the tab named Reference, then choose Bookmark | 4719 | 4405 |
| 11 | In Inbox, select the message named Team notes, then choose Mark read | 4824 | 4720 |
| 12 | In Calendar, select the event named Retrospective, then choose Set reminder | 2905 | 4137 |
| 13 | In Files, select the folder named Contracts, then choose Add to favorites | 4080 | 4563 |
| 14 | In Music, select the album named First light, then choose Play next | 5584 | 4575 |
| 15 | In Projects, select the ticket named Refresh icons, then choose Assign to me | 4658 | 4653 |
| 16 | In Expenses, select the expense named Train, then choose Mark reimbursed | 4641 | 4274 |
| 17 | In Editor, select the document named Newsletter, then choose Export PDF | 3514 | 2532 (wrong target) |
| 18 | In Calls, select the contact named Alex, then choose Favorite | 5384 | 4240 |
| 19 | In Photos, select the collection named Lisbon, then choose Sort by date | 4658 | 4685 |
| 20 | In Browser, select the tab named Maps, then choose Duplicate | 5710 | 4129 |
| 21 | In Inbox, select the message named Travel receipts, then choose Flag | 2726 | 4919 |
| 22 | In Calendar, select the event named Planning, then choose Mark tentative | 4331 | 4061 |
| 23 | In Files, select the folder named Receipts, then choose Pin | 4247 | 4075 |
| 24 | In Music, select the album named New tides, then choose Like | 5171 | 3377 (wrong target) |
| 25 | In Projects, select the ticket named Fix scrolling, then choose Move to review | 4916 | 4760 |
| 26 | In Expenses, select the expense named Hotel, then choose Attach receipt | 5218 | 4057 |
| 27 | In Editor, select the document named Campaign, then choose Save a copy | 5171 | 4270 |
| 28 | In Calls, select the contact named Luca, then choose Mark available | 3185 | 3122 (wrong target) |
| 29 | In Photos, select the collection named London, then choose Create slideshow | 3187 | 3851 |
| 30 | In Browser, select the tab named Research, then choose Pin tab | 4445 | 4030 |
| 31 | In Inbox, select the message named Budget draft, then choose Move to archive | 5291 | 4696 |
| 32 | In Calendar, select the event named Sprint review, then choose Join later | 5507 | 4511 |
| 33 | In Files, select the folder named Photos, then choose Compress | 4634 | 3855 |
| 34 | In Music, select the album named Horizon, then choose Queue | 4572 | 3791 |
| 35 | In Projects, select the ticket named Review copy, then choose Start work | 3275 | 4525 |
| 36 | In Expenses, select the expense named Parking, then choose Add to report | 4591 | 4205 |
| 37 | In Editor, select the document named Proposal, then choose Open preview | 2919 | 3738 |
| 38 | In Calls, select the contact named Sam, then choose Mute notifications | 4836 | 3149 (wrong target) |
| 39 | In Photos, select the collection named New York, then choose Add to library | 4801 | 4132 |
| 40 | In Browser, select the tab named Shopping, then choose Bookmark | 3436 | 3871 |
| 41 | In Inbox, select the message named Flight update, then choose Mark read | 5238 | 3825 |
| 42 | In Calendar, select the event named Partner call, then choose Set reminder | 5070 | 4953 |
| 43 | In Files, select the folder named Prototypes, then choose Add to favorites | 4908 | 3782 |
| 44 | In Music, select the album named Night signals, then choose Play next | 5363 | 4295 |
| 45 | In Projects, select the ticket named Test audio, then choose Assign to me | 4681 | 4486 |
| 46 | In Expenses, select the expense named Lunch, then choose Mark reimbursed | 3298 | 4194 |
| 47 | In Editor, select the document named Outline, then choose Export PDF | 5614 | 4182 |
| 48 | In Calls, select the contact named Robin, then choose Favorite | 7007 | 4351 |
| 49 | In Photos, select the collection named Berlin, then choose Sort by date | 4995 | 3576 |
| 50 | In Browser, select the tab named Bookings, then choose Duplicate | 4276 | 4625 |
| 51 | Open Receipts, enter 42 in the amount field, then review the draft | 7317 | 5812 |
| 52 | Choose a rectangle, connect it to Output and select Preview | 5640 | 4361 (wrong target) |
| 53 | Select Design sync, switch to Notes and open Agenda | 6738 | 5212 |
| 54 | Open Proposals and pin the Budget document after it loads | 6121 | 4315 (wrong target) |
| 55 | Find Release and mark it ready even if the list reorders | 4031 | 5563 |
| 56 | Open the Travel draft, enter Paris as the destination and choose Preview | 7668 | 5438 |

</details>

### SwoopDive's random test

[SwoopDive](https://github.com/faysaliteng/swoopdive) publishes a test of 30 small web pages drawn at random, and an older ZeroDive did badly on it. We ran the same pages with DeepSeek V4.1 Flash 1214, before and after our fixes.

| Version | Solved | Time on the pages | Wrong clicks | Starts |
|---|---:|---:|---:|---:|
| ZeroDive before | 22/30 | 774 s | 173 | 5 |
| **ZeroDive now, the same draw** | **30/30** | **171 s** | **3** | **1** |
| **ZeroDive now, a new draw** | **30/30** | **232 s** | **3** | **1** |
| SwoopDive, from its README | 29/30 | 476 s | 35 | 1 |

A run cost about $0.02. We used pages of this kind to find and fix mistakes, as SwoopDive's author also did, so expect less on other tasks. SwoopDive's result comes from another PC, another draw and Edge; we did not run SwoopDive. [All runs, including one that failed](docs/benchmarks.md#swoopdives-random-test)

### Other test results

We measured the desktop tasks below on one Windows PC on 24 December 2026 and reran the unit tests on 31 December. The [Mac test runs](https://github.com/ZeroTheGOAT/zero-dive/actions/workflows/mac.yml) cover installation, real apps, keyboard shortcuts and the ZeroDive bar on Apple silicon and Intel.

| Test | Result |
|---|---|
| Unit tests on Windows | 1697/1697, including [instruction handling](tests/test_instructions.py) and [live speech](tests/test_early.py) |
| Earlier runs on [OpenDive](https://github.com/elreco/opendive)'s desktop tasks | 55/56, then 56/56 with a median of 4.8 s |
| [Opensky](https://github.com/saadkamal/opensky/blob/main/docs/desktop-benchmarks.md)'s 23 everyday tasks, real model | 17/22, then after fixes 20/23 and 19/23 |
| Clicking 100 web buttons by name | 100/100 |
| Typing into 20 fields, with Hindi, Japanese and emoji | 20/20 |
| Giving way when someone takes the mouse | 14/14 |
| Closing and arranging windows and tabs with real clicks | 23/23 |
| Drawing on a picture, real model | 7/7 |
| Whole voice path, synthetic Indian voices | 86/96 sentences exact |

The OpenDive and Opensky tasks were also used to find and fix mistakes in ZeroDive, so expect a little less on new ones. ZeroDive has not been run on OSWorld, the test OpenAI uses for Skydive. [All results, how they were measured, and how to run them](docs/benchmarks.md).

## How it works

ZeroDive checks for changes on your computer. By default, it asks the operating system what's on screen first.

For time-sensitive tasks on one screen, ZeroDive can [watch several conditions locally](docs/local-plans.md). It checks the target again before a click or field entry and waits for a separate confirmation for each result. You can ask it to watch two rows and record each one as soon as it becomes ready. For several steps in a short moment, the model can write a [small restricted program](docs/local-plans.md#quick-programs) that runs on your PC.

You can also give a time limit such as “finish within 30 seconds”. For longer tasks, [optional models](docs/local-plans.md#optional-models) can handle background planning or flag new messages by meaning. Message matching is off by default.

To keep notes and progress across restarts, start a [named workflow](docs/workflows.md). Type `/remember trip destination = Kyoto`, then `/work trip Check the itinerary for my saved destination`. After an interruption, `/resume trip` checks for uncertain inputs before continuing. Named workflows are stored locally in an unencrypted database. Use `/forget trip` to remove one.

When ZeroDive needs a screenshot, it prepares a smaller copy for chat history in the background while the model works. For tasks with frequent visual changes, set `ZERODIVE_ADAPTIVE_FPS=1` in `.env` and restart ZeroDive. In this experimental mode the model chooses one desktop command per observation, except for known steps such as the keys of a calculator or the fields of a form, which run in one go while their controls stay where they are, and a way it knows through menus and settings, where each step waits for the control with that exact name. It sees a fresh frame after input, even when the app looks unchanged. Extra model calls can increase latency and cost. [How adaptive vision works](docs/vision-latency.md).

Set `ZERODIVE_IDLE_FPS=1` in `.env` to sample the foreground window locally while ZeroDive is open, including between requests. It targets 3 FPS, or 9 while a task watches or waits for the model, keeps the latest thumbnail in memory and checks for changes. It sends no idle frames to the model. Visual questions use a fresh screenshot. Closing ZeroDive stops sampling. This option requires a vision model and respects `ZERODIVE_VISION=never`.

1. ZeroDive reads the names and positions of buttons and fields through Windows UI Automation or macOS Accessibility. It sends these details to the model as text. It can also send a screenshot when the app reports nothing, steps keep failing, the model asks to look, or you repeat a request or report a mistake. The next request starts with text again. Set `ZERODIVE_VISION=always` in `.env` to send a screenshot at every step.
2. The model sees your current request separately from earlier tasks, screen text and recent action results. It can stream several commands in one reply.
3. ZeroDive checks each complete line before acting. Local checks catch common English instructions such as "just hover" and "don't press Enter". They can miss other phrasings.
4. A failed step or a correction interrupts the plan. ZeroDive checks the screen again and tells the model which actions ran and what changed.
5. Before accepting "done", ZeroDive checks for unfinished steps. When the last action alone can't confirm the outcome, the model gets a fresh look.

## Safety and privacy

- It asks before things like Send, Delete, Pay, Install or Submit, and before typing into a command window. It recognises these by words and app names, in English and for the most common buttons in several other languages, so it can miss some.
- Names and contents of controls in the front window, titles of other open windows and sometimes a screenshot of the front window go to the model provider you choose. Your speech goes to the transcription service you choose, or stays on your PC when you choose none.
- Screenshots and sound are never saved on your PC. `logs/` does keep a text record of what you said and what it did.
- Keys you add are kept in `.env` on your PC.

[The full list](docs/safety.md#safety-and-privacy)

## Limits

- ZeroDive supports Windows and macOS. The Windows benchmarks used a single display. Multi-monitor setups are unverified.
- It reacts quickly only to what it has a built-in skill for, such as catching coloured shapes. For everything else that moves, each look and decision takes 1 to 2 seconds. Aim trainers (Aim Lab, KovaaK's) have a local player for shooting and tracking coloured targets, on Windows only. It played eight trainings in Aim Lab itself, failed Lightningtrack (no hits) and is untested in KovaaK's; it shoots every target it sees, so trainings about sounds, memory or sparing some targets are not covered. It refuses every other first-person game. Rhythm games with closing rings (osu!) or falling notes (osu!mania, piano tiles) use a local player. Direct play requests on recognized web osu! standard tabs can start it before the first model reply. Ring detection was tested in [a practice game](bench/rhythm_game.py) and on recorded gameplay. Slow capture and short lead-ins can still cause misses. osu!catch and osu!taiko are unsupported. Play offline and signed out, because osu! bans bots.
- Voice is English only, and has not been tested with real people, accents or a noisy room.
- On Windows, it can open, close and minimize programs that run as administrator, but not click or type inside them. On macOS, it needs [Accessibility and Screen Recording permissions](docs/mac.md#2-allow-it-to-help-you).

[More limits](docs/safety.md#limits)

## Contributing

Bug reports and pull requests are welcome. The most useful reports say what you asked, which app and model you used, and what happened. `logs/` can help, but it holds what you said and typed, so read it before sharing.

```powershell
.venv\Scripts\python -m pytest -q tests
```

The tests in `bench/` use the real mouse and keyboard; see [how to run them](docs/benchmarks.md). [DESIGN.md](DESIGN.md) has the research behind ZeroDive.

## License

[MIT](LICENSE)

---

ZeroDive is an independent project and is not affiliated with OpenAI.
