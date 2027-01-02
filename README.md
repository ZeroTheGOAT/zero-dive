<h1 align="center"><img src="launcher/logo.png" width="460" alt="ZeroDive"></h1>

<p align="center"><b>Talk to your Windows PC, Mac or Ubuntu PC. It does the task, or shows you where to click.</b></p>

<p align="center">
  <img src="https://img.shields.io/badge/Windows-0078D4" alt="Windows">
  <img src="https://img.shields.io/badge/macOS-new-000000?logo=apple&logoColor=white" alt="macOS, new">
  <img src="https://img.shields.io/badge/Ubuntu-new-E95420?logo=ubuntu&logoColor=white" alt="Ubuntu, new">
  <img src="https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white" alt="Python 3.13">
  <img src="https://img.shields.io/badge/unit_tests-1697%2F1697-2ea44f" alt="1697 of 1697 unit tests pass">
</p>

<p align="center"><a href="#quick-start">Quick start</a> · <a href="#what-you-can-say">What you can say</a> · <a href="#test-results">Test results</a> · <a href="#how-it-works">How it works</a> · <a href="#safety-and-privacy">Safety</a> · <a href="docs/guide.md">Full guide</a></p>

<p align="center"><a href="docs/chimp.mp4"><img src="docs/chimp.gif" width="860" alt="ZeroDive plays the chimp test: it reads the numbers, then clicks the hidden squares in order, from 7 numbers up to 10, without a strike."></a><br><sub>It plays the <a href="https://humanbenchmark.com/tests/chimp">chimp test</a>, where the numbers hide after the first click. This is 7 to 10 numbers without a strike, at real speed. <a href="docs/chimp.mp4">Watch as video</a></sub></p>

<p align="center"><img src="docs/screenshots/guide.png" width="860" alt="Asked how to download the code of a GitHub project, ZeroDive circles the green Code button and says to choose Download ZIP."></p>

ZeroDive is an open-source alternative to [OpenAI Skydive](https://openai.com/blog/meet-skydive) for Windows, macOS and Ubuntu. A small bar listens, clicks and types with your real mouse and keyboard, checks every step, and draws on the screen to point things out. It runs on the AI model you choose, including cheap, fast ones.

You talk, it acts in the apps you already have open, and you can interrupt or correct it at any moment. It checks the result before it says "done".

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

### On Ubuntu

You'll need Ubuntu 24.04 or later with its GNOME desktop. Paste this into a terminal, log out and in once, then follow [the short Ubuntu guide](docs/linux.md).

```bash
wget -qO- https://raw.githubusercontent.com/ZeroTheGOAT/zero-dive/main/linux/install.sh | bash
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

Toggle the microphone with `Ctrl+Alt+G` on Windows and Ubuntu or `Control+Option+G` on Mac. See the [full guide](docs/guide.md) and [Mac shortcuts](docs/mac.md#4-talk).

## Test results

We measured the desktop tasks below on one Windows PC on 24 December 2026 and reran the unit tests on 31 December. The [Mac test runs](https://github.com/ZeroTheGOAT/zero-dive/actions/workflows/mac.yml) cover installation, real apps, keyboard shortcuts and the ZeroDive bar on Apple silicon and Intel.

| Test | Result |
|---|---|
| Unit tests on Windows | 1697/1697, including [instruction handling](tests/test_instructions.py) and [live speech](tests/test_early.py) |
| Clicking 100 web buttons by name | 100/100 |
| Typing into 20 fields, with Hindi, Japanese and emoji | 20/20 |
| Giving way when someone takes the mouse | 14/14 |
| Closing and arranging windows and tabs with real clicks | 23/23 |
| Drawing on a picture, real model | 7/7 |
| Whole voice path, synthetic Indian voices | 86/96 sentences exact |

[All results, how they were measured, and how to run them](docs/benchmarks.md).

## How it works

ZeroDive checks for changes on your computer. By default, it asks the operating system what's on screen first.

For time-sensitive tasks on one screen, ZeroDive can [watch several conditions locally](docs/local-plans.md). It checks the target again before a click or field entry and waits for a separate confirmation for each result. You can ask it to watch two rows and record each one as soon as it becomes ready. For several steps in a short moment, the model can write a [small restricted program](docs/local-plans.md#quick-programs) that runs on your PC.

You can also give a time limit such as “finish within 30 seconds”. For longer tasks, [optional models](docs/local-plans.md#optional-models) can handle background planning or flag new messages by meaning. Message matching is off by default.

To keep notes and progress across restarts, start a [named workflow](docs/workflows.md). Type `/remember trip destination = Kyoto`, then `/work trip Check the itinerary for my saved destination`. After an interruption, `/resume trip` checks for uncertain inputs before continuing. Named workflows are stored locally in an unencrypted database. Use `/forget trip` to remove one.

When ZeroDive needs a screenshot, it prepares a smaller copy for chat history in the background while the model works. For tasks with frequent visual changes, set `ZERODIVE_ADAPTIVE_FPS=1` in `.env` and restart ZeroDive. In this experimental mode the model chooses one desktop command per observation, except for known steps such as the keys of a calculator or the fields of a form, which run in one go while their controls stay where they are, and a way it knows through menus and settings, where each step waits for the control with that exact name. It sees a fresh frame after input, even when the app looks unchanged. Extra model calls can increase latency and cost. [How adaptive vision works](docs/vision-latency.md).

Set `ZERODIVE_IDLE_FPS=1` in `.env` to sample the foreground window locally while ZeroDive is open, including between requests. It targets 3 FPS, or 9 while a task watches or waits for the model, keeps the latest thumbnail in memory and checks for changes. It sends no idle frames to the model. Visual questions use a fresh screenshot. Closing ZeroDive stops sampling. This option requires a vision model and respects `ZERODIVE_VISION=never`.

1. ZeroDive reads the names and positions of buttons and fields through Windows UI Automation, macOS Accessibility or AT-SPI on Linux. It sends these details to the model as text. It can also send a screenshot when the app reports nothing, steps keep failing, the model asks to look, or you repeat a request or report a mistake. The next request starts with text again. Set `ZERODIVE_VISION=always` in `.env` to send a screenshot at every step.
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

- ZeroDive supports Windows, macOS and, newest and least tested, Ubuntu with GNOME. The Windows tests used a single display. Multi-monitor setups are unverified.
- It reacts quickly only to what it has a built-in skill for, such as catching coloured shapes. For everything else that moves, each look and decision takes 1 to 2 seconds. Aim trainers (Aim Lab, KovaaK's) have a local player for shooting and tracking coloured targets, on Windows only. It played eight trainings in Aim Lab itself, failed Lightningtrack (no hits) and is untested in KovaaK's; it shoots every target it sees, so trainings about sounds, memory or sparing some targets are not covered. It refuses every other first-person game. Rhythm games with closing rings (osu!) or falling notes (osu!mania, piano tiles) use a local player. Direct play requests on recognized web osu! standard tabs can start it before the first model reply. Ring detection was tested in [a practice game](bench/rhythm_game.py) and on recorded gameplay. Slow capture and short lead-ins can still cause misses. osu!catch and osu!taiko are unsupported. Play offline and signed out, because osu! bans bots.
- Voice is English only, and has not been tested with real people, accents or a noisy room.
- On Windows, it can open, close and minimize programs that run as administrator, but not click or type inside them. On macOS, it needs [Accessibility and Screen Recording permissions](docs/mac.md#2-allow-it-to-help-you).

[More limits](docs/safety.md#limits)

## Contributing

Bug reports and pull requests are welcome. The most useful reports say what you asked, which app and model you used, and what happened. `logs/` can help, but it holds what you said and typed, so read it before sharing.

```powershell
.venv\Scripts\python -m pytest -q tests
```

The tests in `bench/` use the real mouse and keyboard; see [how to run them](docs/benchmarks.md).

## License

[MIT](LICENSE)

---

ZeroDive is an independent project and is not affiliated with OpenAI.
