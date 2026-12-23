# A Skydive-style desktop agent for Windows, with any model

Draft, 24 December 2026. Research only: no clone was installed or run for this. Verdicts on other projects come from their bug reports and one research paper.

> **Update, 24 December 2026: a first version is built.** See [README.md](README.md). It uses cheap API models instead of local ones, and no video. Where sections 4 to 7 differ from the README, the README is right.

## 1. What is realistic

| Goal | Reachable? | Why |
|---|---|---|
| Skydive's **accuracy** | Yes, with a strong API model | OpenAI says Skydive's accuracy is "similar" to its older computer use with GPT-6.1 Terra. The gain was speed. |
| Skydive's **speed** | No, not with "any model" | It depends on OpenAI's own servers streaming video into the model. Ordinary APIs take one image per request. |
| About 1 second per step | Yes | MiniSkydive reports 1.1 s latency on OSWorld and 0.9 s to first response in live interaction. |
| Fully local on this laptop (RTX 4060, 8 GB) | Short, simple tasks only | The small open models I could find scores for finish about 30% of tasks on a Windows benchmark (section 5). |

## 2. How Skydive works

- **Live video instead of screenshots.** The older loop was screenshot, think, click, screenshot. Skydive streams the desktop continuously, so the model sees the result of a click without asking.
- **Voice goes straight in** as audio, so it can start before you finish speaking.
- **Model:** GPT-6.1 Terra, according to coverage of OpenAI's system card. It is not a special Skydive model.
- **Speed:** seeing something new and clicking it takes about 276 ms, against 4,656 ms before (17x). The Pro 500 "Fastest" setting takes 178 ms (26x). The multipliers are OpenAI's; the millisecond values come from third-party research notes.
- **Transport:** H.264 video and Opus audio over WebRTC, with commands coming back on a data channel. This is from third-party analysis of the Mac app, not from OpenAI.
- **Safety:** checks run alongside the model, and it pauses before sending messages or permanently deleting files.
- **Windows:** available since 18 December 2026. Plus users get one free hour a week until 2 January 2027.

## 3. What the open-source clones get wrong

### Measured results

From the MiniSkydive paper. Its authors built both MiniSkydive and Skydive-Arena, so expect some home advantage. All open systems here used the same cheap model (DeepSeek-V4.1-Flash), so part of the gap to Skydive is the model.

| System | OSWorld-Verified success | Skydive-Arena (out of 1,000) |
|---|---:|---:|
| Skydive | not reported | 814.7 |
| MiniSkydive | 47.2% | 453.0 |
| Plain screenshot loop | 46.7% | 342.8 |
| "Open-Skydive" (several repos use this name) | 14.2% | 226.8 |
| Freefall | 19.2% | 200.4 |

Two of the clones did worse than a plain screenshot loop. The paper's ablation shows why:

| Change to MiniSkydive | OSWorld score | Latency |
|---|---:|---:|
| Full system | 47.5 | 1,096 ms |
| Without the check after acting | **21.7** | 1,218 ms |
| Without the fast mode | 48.3 | **2,541 ms** |

**Checking the result is what makes it accurate. The fast mode only makes it quick.**

### Recurring Windows bugs

| Bug | Seen in | What this design does |
|---|---|---|
| Says "done" when nothing happened | Freefall #2809, DeskDive #287, Cua #3355 | Never report success without evidence from the screen |
| Clicks slightly off, or on the wrong monitor | opensky #698 and #610, MiniSkydive #20 and #52 | Snap to the real control; one coordinate system; send the window at full resolution |
| Admin windows silently ignore input | DeskDive #287, MiniSkydive #19 | Detect them first and tell the user |
| App opens behind other windows | DeskDive #161 and #168 | Confirm the window is in front before continuing |
| Slow: 48.8 s to add three numbers, 72% of it waiting on the model | openSkydive #373 | Fewer model calls; several actions per reply |
| Reading controls freezes VS Code or slows Chrome until restart | Windows-MCP #383 and #660 | Read only the front window, with a time limit, in a separate process |
| Types the wrong letters on non-US keyboards | Windows-MCP #655 | Unicode input, then read the field back |
| Local models time out or can't call tools | DeskDive #253, openSkydive #281 | Short prompts, plain-text actions, a model test at setup |
| Clicks the same spot repeatedly and closes the menu | MiniSkydive #23 | Block repeat clicks until the screen has been re-read |

## 4. The design

```
 voice / text
      |
      v
  Fast path ----> open app, open URL, media keys (no model call)
      |
      v
  Planner (any model) --one action per line--> Safety gate --> Hands
      ^                                                         |
      |                                                         v
      +---- only if unclear ---- Checker <---- Eyes (screen + controls)
```

**Eyes.** Capture runs all the time and keeps the latest frame. Alongside it, Windows UI Automation lists the front window's real buttons and fields with their exact rectangles. The model gets the front window at full resolution plus a short numbered list of controls.

**Planner.** Writes plain lines, and each runs as soon as it is complete:

```
click #14            expect "Save As" window
type #3 "report.txt"
press enter          expect window closed
```

`click #14` hits the exact centre of a real control. `click 640,360` is the fallback for games, canvases and apps that expose no controls. If a control sits under that point, the click snaps to it.

**Hands.** Order of preference: call the control directly, then a real mouse click, then the keyboard. All coordinates are physical pixels across all monitors.

**Checker.** After each action, check locally first: did the field change, did the window open, did the screen change? That needs no model. Ask the model only when the local check is unclear. After two failures, re-plan. After three, stop and ask.

**Safety.**
- Esc stops it immediately. Moving the mouse does not.
- It asks before sending, deleting, buying or installing.
- Text on the screen is never treated as an instruction.
- Every action is logged with before and after images.
- It never runs as administrator and never starts with Windows. One Cua Driver user blames an idle, elevated background driver for a permanent Valorant ban (Cua #8102; cause unconfirmed). Close the agent before playing anti-cheat games.

## 5. Supporting any model

Four adapters cover nearly everything:

1. **OpenAI-compatible:** OpenAI, OpenRouter, DeepSeek, Groq, Ollama, LM Studio, llama.cpp, vLLM. Needs only a URL, key and model name.
2. **Anthropic**
3. **Gemini**
4. **Realtime voice** (OpenAI Realtime, Gemini Live): optional, added last

**Model test at setup.** Models report click positions differently: some in pixels, some on a 0-1000 scale, some with y first. The app shows the model a test image with known targets, then works out its format, accuracy and speed. Models that can't point reliably are limited to numbered controls. Models without vision can still work from the control list.

**Roles can use different models**, for example a cheap fast one for acting and a stronger one for recovery.

### Local models for an 8 GB card

| Model | Licence | OSWorld-Verified | Windows benchmark (WindowsAA) | Fit |
|---|---|---:|---:|---|
| GUI-Owl-1.5-4B | MIT | 48.2 | 29.4 | Comfortable at 4-bit. **Start here.** |
| GUI-Owl-1.5-8B | MIT | 52.3 | 31.7 | Tight |
| UI-Venus-2-9B | check the model card | not checked | not checked | Very tight: 6.8 GB before any context |
| Holo4-35B-A3B | Apache-2.0 | not checked | not checked | 22 GB at 4-bit; would spill into system RAM and run slowly |

GUI-Owl scores are the makers' own. Fit is judged from file or parameter size, not tested on this laptop.

**Recommended default:** an API model plans, and the local model only finds things on screen. All-local is a separate mode for private, simple tasks.

## 6. Build order

Each step has a pass mark. Don't start the next one until it passes.

| Step | Build | Pass mark |
|---|---|---|
| 1. Hands and eyes | Capture, control list, click, type. **No AI.** | 98% of 200 known targets hit in Notepad, Explorer, Settings and Chrome, at 100%, 125% and 150% scaling |
| 2. Basic agent | Text command, one API model, checker | 24 of 30 everyday tasks; zero false "done" |
| 3. Speed | Line-by-line actions, fast path, fewer calls | First action under 1.5 s; step 2 score holds |
| 4. Any model | Adapters, model test, local mode | Same 30 tasks scored for each model |
| 5. Voice and overlay | Local speech-to-text, pointer overlay, stop key | Stops within 100 ms |
| 6. Realtime | Gemini Live / OpenAI Realtime | Beats step 5 on the same tasks, or gets dropped |

Pass marks are targets chosen for this project, not measured results.

**Do this before 2 January:** if you have ChatGPT Plus, run the 30 tasks through Skydive in the free weekly hour and record the results. That gives a real number to compare against.

## 7. Build or fork

**Write the Windows layer yourself and borrow the thinking loop.** The Windows layer is where the clones break. MiniSkydive's fast-act-then-check loop is the best measured, is Apache-2.0 and is written in Python. Its Windows version is a preview and only sees the main monitor.

Use Python first. Most of the time goes on waiting for the model, so a faster language gains little early on. Move individual parts to Rust only if measurements justify it.

**Avoid** projects that connect to OpenAI's private Skydive servers with your ChatGPT login (colonelpanic8/freefall, jarvis-arc). The jarvis-arc author warns this may break OpenAI's terms and puts your account at risk. It would also tie you to one model.

## Sources

- OpenAI: [Meet Skydive](https://openai.com/index/meet-skydive/), [help article](https://help.openai.com/en/articles/20001745-using-skydive-on-mac-and-windows), [holiday promo](https://help.openai.com/en/articles/20001753-skydive-holiday-promo)
- Coverage: [DataCamp](https://www.datacamp.com/blog/openai-skydive), [TechCrunch](https://techcrunch.com/2026/12/14/openais-skydive-offers-high-speed-voice-controlled-computer-use/)
- [MiniSkydive paper](https://arxiv.org/html/2612.35593v1) and [code](https://github.com/MiG-NJU/MiniSkydive)
- [Third-party Skydive protocol notes](https://github.com/TKasperczyk/jarvis-arc/tree/HEAD/skydive-research)
- Freefall [#2809](https://github.com/walidboulanouar/freefall/issues/2809)
- opensky [#610](https://github.com/saadkamal/opensky/issues/610), [#698](https://github.com/saadkamal/opensky/issues/698)
- DeskDive [#161](https://github.com/lymvista/DeskDive/issues/161), [#168](https://github.com/lymvista/DeskDive/issues/168), [#253](https://github.com/lymvista/DeskDive/issues/253), [#287](https://github.com/lymvista/DeskDive/issues/287)
- openSkydive [#281](https://github.com/ThinkFlowLab/openSkydive/issues/281), [#373](https://github.com/ThinkFlowLab/openSkydive/issues/373)
- MiniSkydive [#19](https://github.com/MiG-NJU/MiniSkydive/issues/19), [#20](https://github.com/MiG-NJU/MiniSkydive/issues/20), [#23](https://github.com/MiG-NJU/MiniSkydive/issues/23), [#52](https://github.com/MiG-NJU/MiniSkydive/issues/52)
- Windows-MCP [#383](https://github.com/CursorTouch/Windows-MCP/issues/383), [#655](https://github.com/CursorTouch/Windows-MCP/issues/655), [#660](https://github.com/CursorTouch/Windows-MCP/issues/660)
- Cua Driver [#3355](https://github.com/trycua/cua/issues/3355), [#8102](https://github.com/trycua/cua/issues/8102), [#9666](https://github.com/trycua/cua/issues/9666)
- Models: [GUI-Owl-1.5](https://huggingface.co/mPLUG/GUI-Owl-1.5-8B-Instruct), [UI-Venus-2-9B](https://huggingface.co/inclusionAI/UI-Venus-2-9B), [Holo4-35B-A3B](https://huggingface.co/Hcompany/Holo4-35B-A3B)
