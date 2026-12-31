<h1 align="center"><img src="launcher/logo.png" width="460" alt="ZeroDive"></h1>

<p align="center"><b>Talk to your Windows PC or Mac. It does the task, or shows you where to click.</b></p>

<p align="center">
  <img src="https://img.shields.io/badge/Windows-0078D4" alt="Windows">
  <img src="https://img.shields.io/badge/macOS-new-000000?logo=apple&logoColor=white" alt="macOS, new">
  <img src="https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white" alt="Python 3.13">
  <img src="https://img.shields.io/badge/unit_tests-2280%2F2280-2ea44f" alt="2280 of 2280 unit tests pass">
  <img src="https://img.shields.io/badge/OpenDive_tasks-56%2F56-2ea44f" alt="56 of 56 OpenDive tasks in the latest run">
</p>

<p align="center"><a href="#quick-start">Quick start</a> · <a href="#what-you-can-say">What you can say</a> · <a href="#test-results">Test results</a> · <a href="#how-it-works">How it works</a> · <a href="#safety-and-privacy">Safety</a> · <a href="docs/guide.md">Full guide</a></p>

<p align="center"><a href="docs/chimp.mp4"><img src="docs/chimp.gif" width="860" alt="ZeroDive plays the chimp test: it reads the numbers, then clicks the hidden squares in order, from 7 numbers up to 10, without a strike."></a><br><sub>It plays the <a href="https://humanbenchmark.com/tests/chimp">chimp test</a>, where the numbers hide after the first click. This is 7 to 10 numbers without a strike, at real speed. <a href="docs/chimp.mp4">Watch as video</a></sub></p>

<p align="center"><img src="docs/screenshots/guide.png" width="860" alt="Asked how to download the code of a GitHub project, ZeroDive circles the green Code button and says to choose Download ZIP."></p>

ZeroDive is an open-source alternative to [OpenAI Skydive](https://openai.com/blog/meet-skydive) for Windows and macOS. A small bar listens, clicks and types with your real mouse and keyboard, checks every step, and draws on the screen to point things out. It runs on the AI model you choose, including cheap, fast ones.

**We believe it is the closest thing to a real Skydive built as open source so far.** You talk, it acts in the apps you already have open, you can interrupt or correct it at any moment, and it does not say "done" without checking. That is our opinion, not a ranking: we have not run every project side by side. The [test results](#test-results) are there so you can judge.

## Fork additions

### 1. OpenCode Go provider (keyless local bridge)

- New provider `opencodego` in `zerodive/models.py`. It talks to the local OpenCode Go bridge at
  `http://127.0.0.1:8791/v1` (override with `ZERODIVE_OPENCODEGO_URL`), which already holds the OpenCode login,
  so there is **no API key to paste**.
- Its default model is `deepseek-v4.1-flash-fast` — DeepSeek V4.1 Flash 1214 **Fast** — with
  `reasoning_effort: none`: the quickest, non-thinking configuration for computer use. This is what
  `.env` selects on this fork (`ZERODIVE_MODEL=opencodego:deepseek-v4.1-flash-fast`), and with no key configured
  anywhere ZeroDive falls back to the bridge automatically when it is answering.
- The model picker lists the bridge's `/models` plus the known fast OpenCode Go models (Fast and base Flash,
  GPT-6 Luna, GLM-5.4, GLM-5.3 Fast, Kimi K3.1 Pro Fast, Kimi K3.2 Flash, MiniMax M4). Thinking efforts for
  DeepSeek V4.1 Flash are `none`, `low`, `high`, `max`; as upstream, ZeroDive acts at once with no thinking and
  only uses the chosen effort after two failures in a row.
- Other providers from upstream (DeepSeek, OpenRouter, OpenAI, Anthropic, Gemini, …) are unchanged and still win
  over the bridge when one of their keys is set.

### 2. Generalist bridge (opt-in, off by default)

Right-click the bar → **Generalist bridge** (the row sits right below the two plates in the settings, showing
`Off · Hermes` or `On · Codex` at a glance). Its page holds everything for this feature:

- **Delegate bigger tasks** — `On` / `Off`. Off by default. With it off ZeroDive behaves exactly like upstream:
  it only controls this computer.
- **Hermes** and **Codex** — each shows whether it is installed on this PC; clicking one makes it the agent,
  marked with a tick.

How requests are routed (`zerodive/generalist.py`):

| Request | Bridge off | Bridge on |
| --- | --- | --- |
| "open Notepad", "click Save", "type hello", "scroll down", "close this tab" | ZeroDive | ZeroDive |
| "what's on my screen?", "which button gives me the square root?", "is Notepad open?" | ZeroDive | ZeroDive |
| "write a cover letter…", "explain…", "summarise…", "compare…", "fix this function…", "what is…?" | ZeroDive | chosen generalist agent |
| "ask Hermes to …" / "ask Codex to …" | ZeroDive says the bridge is off | that named agent |

- Anything that looks like clicking, typing, opening, drawing, searching the web or asking about the screen always
  stays with ZeroDive, so the computer-use path never loses work to a generalist. When unsure, ZeroDive handles it.
- **Hermes** runs as `hermes chat -Q --format stream-json --query-file <tmp>`; **Codex** runs as
  `codex exec --skip-git-repo-check --json --ephemeral --sandbox read-only -C <tmp> -` (prompt on stdin). Both run in
  a throw-away folder, not in your documents. Locations are found automatically; override with `ZERODIVE_HERMES` or
  `ZERODIVE_CODEX`.
- While a delegate works the bar shows `Hermes is answering… Esc to stop` (or `Codex …`), streams its answer when
  subtitles are on, and speaks a shortened, markdown-free version. The full answer stays in the chat card.
  **Esc**, "stop", new words and "new chat" end the delegate's process tree cleanly.
- A delegated turn is added to ZeroDive's chat memory so the computer-use agent still has context afterwards.
  Each delegate call starts fresh (no Hermes/Codex session is resumed).
- Timeouts: 240 s for Hermes, 300 s for Codex. A missing agent, timeout or non-zero exit is shown as ZeroDive's
  usual red failure notice.
- Privacy: with the bridge on, the request text goes to Hermes/Codex and whichever model provider they use. With the
  bridge off (the default), nothing is sent to either.

### 3. Shortcuts: the global summon shortcut (changeable)

- **Default: `Ctrl + Alt + Space`.** Press it from any program to bring ZeroDive up: the bar returns to the top
  centre, takes the keyboard (its typing field is focused, so you can type at once) and the microphone turns on if it
  was off. During a task or a pending question it only brings the bar and keyboard up — it never turns the microphone
  off (that is still `Ctrl + Alt + G`), and never cancels work.
- **Change it:** right-click the bar → **Shortcuts** (first row in the settings) → **click the big shortcut box**,
  then press the new combination. The box itself is the button (hand cursor and hover highlight); there is no
  separate "change" row. While the box says `Press the keys…` the global shortcuts are paused, so the old shortcut
  does not close the settings and `Ctrl + Alt + G` does not toggle the mic. `Escape` cancels.
- **Reset:** once the shortcut differs from the default, a small round **reset arrow** appears to the right of the
  box; clicking it puts `Ctrl + Alt + Space` back and the arrow disappears again.
- **Second press of the shortcut** (while ZeroDive is already in front): the toggle **Stop listening on second
  press** on the Shortcuts page chooses what happens. **On** (default): the second press stops listening and leaves
  the bar up; the next press starts listening again. **Off**: the second press minimizes ZeroDive into its compact
  pill (the keyboard goes back to the window you were in; the microphone keeps its state, and the pill says
  `Listening` in blue if it is on); the next press opens the bar again. The toggle row shows `On` in green or `Off`
  in grey, with a line underneath saying what a second press will do, and is saved as `"shortcut_again"` in
  `window.json`. `App._summoned_already` checks the foreground window, so the shortcut only counts as "again" when
  ZeroDive itself is in front; coming from another program always summons the bar.
- Allowed: Ctrl, Alt, Shift or Win with a letter, digit, `F1`–`F24`, Space, Tab, Enter, arrows or punctuation; a
  function key also works on its own. The fixed shortcuts (`Ctrl+Alt+G` microphone, `Ctrl+Alt+Shift+G` keyboard bar)
  and combinations Windows reserves (`Win+L`, `Alt+Tab`, …) are refused with the reason.
- A combination that another program already owns cannot be registered; the page says so and the previous shortcut
  stays active. A successful change is saved as `"hotkey"` in `window.json` and applies immediately, no restart.
- Code: `zerodive/shortcuts.py` (new: parsing, checks, keysym mapping, held modifiers), the `hotkey` listener in
  `zerodive/win32.py` (RegisterHotKey, stoppable and restartable) and `zerodive/mac.py` (Quartz polling),
  `App._summon` / `set_hotkey` in `zerodive/app.py`, and the shortcuts page in `zerodive/panel.py`.
- The settings main page was tidied at the same time: the generalist plate became one row, the thinking-effort note is
  one line, and the whole main page now fits without scrolling (660 px view cap, no scrollbar on the default layout).
  The painted rounded backdrop behind the card (`ink.Canvas` in `zerodive/app.py`) was made tall enough for any page
  (710 units plus margins), so a fully expanded main page stays inside its rounded box and shadow.

### 4. First-action benchmark (triggered from the settings)

- **What it measures:** "work → first action": from the moment a task starts to the moment the first acting line of the
  model's reply is complete and understood (`open`, `click`, `type`, `scroll`, `press`, …). Lines that only steer the
  loop or talk to the user (`look`, `say`, `ask`, `goal`, `ignore`, `done`) do not count; a `press escape` before the
  work does count, exactly as in a real task.
- **Protocol `first-action-v1`:** 4 standard tasks on fixed synthetic Windows screens — open Notepad, click Save,
  type "hello world" into a Name field, scroll a message list — 3 rounds, plus 1 uncounted warm-up request that fills
  the connection and the provider's prompt cache.
- **Each request is the real first turn:** the same system prompt as the agent (`agent.system_prompt`), the screen as
  text built by `agent.describe(...)` and the same user message as `agent.prompt_for`; `think=False` like the agent's
  quick first step. No mouse or keyboard input is sent and nothing is opened, so it is safe on every PC and repeatable
  after a change.
- **Two screen profiles** (the pill beside *Benchmark*, `Screen: Built-in` / `Screen: This desktop`): **Built-in**
  reads `agent.describe(..., others=False)` on the fixed synthetic scenes (a pure model+provider measurement, fully
  repeatable). **This desktop** reads the real front window through UI Automation before every task, exactly like the
  real agent (control-list text of whatever window is in front, no screenshot), and counts that read in the result:
  the summary then shows `screen 0.25 s · TTFT 0.66 s · …`. The four task names stay the same, so on a real window
  that lacks, say, a Name field those rows honestly show `no action`.
- **In the GUI:** right-click the bar → **Benchmark** row (shows `Not run`, `Running… 4/13`, or the last median and
  round count) → the Benchmark page shows the median first action in large type with p90, median time-to-first-token,
  cached prompt share and how many runs produced an action. One blue button runs it (`Run 3 rounds` / `Run again`).
  Every round and task appears live as it finishes; the run continues in the background if you go back to the main
  page, the last finished run is saved to `logs/benchmark.json` and restored at startup. While a real task is running
  the button waits until it is finished.
- **Measured on the development PC (26 Dec 2026, OpenCode Go, thinking Off, 3 rounds):**

  | Model | Median first action | Per round | p90 | TTFT | Valid | Prompt cached |
  | --- | --- | --- | --- | --- | --- | --- |
  | DeepSeek V4.1 Flash (saved choice) | 1.52 s | 1.63 / 1.33 / 1.52 s | 2.44 s | 1.42 s | 12/12 | 95% (46.8k of 49.1k) |
  | DeepSeek V4.1 Flash Fast | 0.67 s | 0.67 / 0.73 / 0.58 s | 0.75 s | 0.67 s | 12/12 | 97% (47.9k of 49.2k) |

  Three live GUI runs of the saved base model gave medians of 1.27 s, 1.35 s and 1.52 s (the last is in the
  screenshots); the Fast run was one live run through the same protocol. Run-to-run spread on one PC is a few
  tenths of a second, so compare medians of whole runs, not single tasks.

- **Desktop profile, measured on the same PC (Fast, 3 rounds, this desktop's front window in Firefox):** scene read
  median **0.25 s**, TTFT **0.66 s**, model part **0.67 s**, total first action median **0.91 s** (p90 0.98 s, 9/12
  actions — the three misses are the "Type in a field" task: the real window has no Name field), prompt cached 76%.
- **Code:** `zerodive/first_action.py` (new: protocol, profiles, scenes, timing, summary, save/load; imported as `benchmark` in `app.py` and `panel.py` so it does not collide with upstream's `zerodive/benchmark.py` for Human Benchmark games),
  `App.start_benchmark(rounds, profile)` in `zerodive/app.py`, the Benchmark row, profile pill and page in
  `zerodive/panel.py`, `tests/test_first_action.py` (17 tests).

### 5. Provider handling and system-prompt caching

- **One system prompt, built in one place.** `agent.system_prompt(model, screen_reader)` is the single source used by
  the agent loop, the cache warmer and the benchmark. Its text depends only on the calibrated coordinate scale,
  swapped axes and screen-reader mode, and it is always the first message; nothing volatile (clock, session, task,
  screen) is put into it. The user message with the task and the screen follows, so the system prompt stays the same
  bytes request after request and remains a cacheable prefix.
- **Cache breakpoints only where they are needed.** `Model._system_message` adds OpenRouter's explicit
  `cache_control: {"type": "ephemeral"}` breakpoint to the system message for `anthropic/*` and `google/gemini*`
  models. OpenAI, DeepSeek, OpenCode Go, Groq and local servers get the plain string (they cache a repeated prefix by
  themselves). If an endpoint refuses the content-part form (HTTP 400/422 mentioning cache/content/system/text),
  `_drop_unsupported` retries once with the plain text, so a picky gateway cannot break a task.
- **Cache warming before the first request.** `Model.prime(system, ttl=240 s)` sends one tiny non-streaming request
  (32 tokens, user message `ok`) whose first message is that exact system prompt, on a background thread: at startup
  after the connection warm-up, after switching the model in the settings, and when the microphone starts while no
  task is running. It is skipped when the same prompt was primed or used within `CACHE_TTL`; a real `stream()` request
  also marks the prompt as warm; a cold cache after the TTL is refilled by the next `prime()`. Network failures are
  swallowed and the agent's timing/thinking state is never touched. Effect: the provider writes the prompt prefix
  into its cache before the first task, and a warm cache that would expire is kept alive.
- **Cached tokens are read from every provider's field.** `prompt_tokens_details.cached_tokens` (OpenRouter, OpenAI),
  `prompt_cache_hit_tokens` (DeepSeek) and `cache_read_input_tokens` (Anthropic-style gateways); the count shows in the
  Benchmark page and in the run logs (`"cached"`).
- **Provider handling on every PC.** The model comes from the saved settings (`window.json` → `brain`), else `.env`,
  else the first configured key, else the keyless local OpenCode Go bridge (short-timeout health check, clean
  fallback when it is down). Saved model capabilities (title, thinking levels, vision, token room) are passed into
  `Model` so switching and startup work without a lookup; a model that rejects the thinking switch or another
  optional field has just that field dropped and is retried (`_drop_unsupported`). The benchmark builds its own
  `Model` from the same captured spec/capabilities, so it runs with the current provider and model without sharing
  the agent's request state.

### 6. Codex bridge through a local OpenAI-compatible server (Quick bridge)

- **What it is:** the fork's own **Codex bridge** provider (`codexbridge`), a second way to use the **Codex CLI's ChatGPT login** as ZeroDive's model. A local OpenAI-compatible bridge bundled with this fork (`zerodive/codex_bridge.py`, stdlib
  only) listens on `http://127.0.0.1:8792/v1`; it keeps one `codex app-server` child alive and runs each chat
  completion as a fresh ephemeral, read-only, tool-free Codex thread (`isolatedDynamicTools`, no shell, no files, no
  inherited tools), streaming its text back as ordinary OpenAI SSE chunks. Upstream now also ships its own native **ChatGPT (via Codex)** provider (`codex`, in `zerodive/codex.py`) that talks to the Codex CLI directly. Both appear in the provider list: **ChatGPT (via Codex)** is upstream's direct integration, while **Codex bridge** is this fork's local bridge (also usable by any other OpenAI-compatible client). Both are separate from the Generalist bridge: that one hands non-desktop requests to Hermes or the Codex CLI; these let Codex be ZeroDive's own model.
- **First install is one button:** right-click the bar → **Provider** → **Codex bridge** → the bridge page
  shows *Not connected yet* and a blue **Quick bridge** button. Clicking it checks that the Codex CLI is installed
  (`npm install -g @openai/codex`) and signed in (`codex login`), starts the bridge if it is not running, loads the
  models your subscription offers (9 on this PC: GPT-6.1 Terra, GPT-6.2 Sol, GPT-6.3 Astra, …) and turns into
  **Choose a Codex model**. The page names the exact command to run when something is missing. Once a Codex model is
  chosen it is saved like any other model (`window.json` → `brain`), the bridge starts automatically at the next
  launch, and the effort buttons come from the model's own levels (low … max; there is no "none", so Codex models
  always think a little and quick mode is not used).
- **What was verified live:** Quick bridge → ready → models list → choose GPT-6.1 Terra → answer + vision
  calibration (12 synthetic pictures, data-URL JPEGs) → saved model. Through the same bridge, `Model.stream` works
  unchanged (SSE, usage, cached-token fields), and a 1-round synthetic benchmark gave 4/4 valid actions, median
  1.44 s (GPT-6.1 Terra, low effort); the desktop profile gave 10/12 valid, median 1.80 s.
- **Limits:** Codex via app-server is slower than the Fast DeepSeek variant (about 1.3–1.8 s to the first token,
  warm-up ~3 s) and bursts of requests can make the Codex backend reconnect (the app-server retries by itself;
  "Reconnecting… 1/5" notices are ignored by the bridge, and a long burst showed rare ~53 s outliers in the
  benchmark). It is a good quality/subscription option, not the fastest brain for rapid automation. Remote image URLs
  and non-chat roles are rejected with a clear 400.
- **Run it as a general local bridge** (for any OpenAI-compatible client): `.venv\Scripts\python -m zerodive.codex_bridge`
  prints the URL and serves `/health`, `/v1/models`, `/v1/chat/completions` until Ctrl+C. Port/address overrides:
  `ZERODIVE_CODEX_BRIDGE_PORT`, `ZERODIVE_CODEX_URL`, `ZERODIVE_CODEX` (CLI path). Code: `zerodive/codex_bridge.py`,
  the `"codexbridge"` provider row and model list in `zerodive/models.py`, the bridge page and Quick bridge check in
  `zerodive/panel.py`, startup auto-start and shutdown in `zerodive/app.py`, `tests/test_codex_bridge.py` (16 tests),
  `tests/test_codex_provider.py` (10 tests). Upstream's separate native provider `"codex"` (`zerodive/codex.py`, `tests/test_codex.py`) stays unchanged beside it.

### 7. Faster first actions without a live model (observer, proof reuse, prompt)

This is the "Skydive-style harness" step that works with ordinary stateless chat models; a realtime model session
would be the next step. Everything here is safe by construction: the observer never sends input, and the runner's
own checks stay in charge.

- **Live screen observer (`zerodive/scene_stream.py`, `SceneStream`).** (Upstream's `zerodive/live.py` is a separate feature, `LiveVision`; both run alongside each other.) While a task runs, a background reader reads the
  front window's controls at a few hertz on its own control-only reader (no screen capture), independent of the
  agent's reader. Every snapshot records when its read began and ended. The loop calls `invalidate()` whenever an
  action starts or ends (and after settling), and `latest()` hands out a snapshot only if its read *began after* that
  point and ended recently (`MAX_AGE` 0.9 s); otherwise the loop falls back to its normal fresh read, so the observer
  can only save time, never feed a stale or mid-input screen. It pauses between tasks and resumes with a fresh
  epoch. Enabled by default in the app (`ZERODIVE_LIVE=0` in `.env` turns it off); direct `Agent(...)` constructions
  in tests keep it off unless `live=True`.
- **Proof-scene reuse in the runner.** The runner already reads the screen to prove an action (reaction polling,
  waits, typing read-back). It now remembers that read (`Runner.proof`) and `Runner.look(prefetched=…)` reuses it
  (or the observer's newer snapshot) for the next model turn when it is fresh (≤ 1.2 s), readable, still the window
  in front, not a never-warmed browser tree, and the user did not touch mouse or keyboard (`hands.meddled`). In the
  common "action was just proven" case this removes a second, identical UI Automation read (about **0.35 s** per
  turn measured on Firefox here, 57 controls; some windows read in ~0.25 s or take up to the 1 s timeout).
- **No extra read for `expect` proof.** `Runner.is_news(action, scene)` uses the scene that proved the expectation
  instead of reading the screen a second time, and `Result.scene` carries it.
- **Prompt: start with the action, plan by name.** `SYSTEM` now says: begin with the first action the task needs;
  never open with `press escape` or `look` unless a dialog/menu/window is in the way, the user asks, or pixels are
  needed; put every step you are sure of in the same reply when names and keys are enough; use `expect` to prove a
  known outcome. A refused `look` ("look brings nothing new" / no vision) now also clears the image intent, so it
  cannot trigger a pixel settle or another screenshot by itself.
- **Measured here (Fast, this PC):** observer cycle on a 57-control Firefox window ≈ 0.45 s (read 0.35 s + 0.10 s
  pause), first snapshot ~0.55 s after a task starts; after an invalidation the next valid snapshot is ready in
  ~0.45 s, and when it is not ready the loop reads directly. Desktop-profile benchmark: 0.25 s scene + 0.66 s TTFT =
  **0.91 s median** first action (synthetic profile: 0.67 s). The remaining lower bound with stateless chat models
  is one inference per new screen state: a state Skydive-class 0.2–0.4 s reaction needs a live/realtime model session
  that is fed the screen continuously; `SceneStream` is the piece a later `LiveBrain` would plug into.
- **Tests:** `tests/test_scene_stream.py` (18 tests: observer staleness/pause/error isolation/own-reader cleanup, proof and
  stream reuse rules, refusal handling, prompt rules, agent wiring). Code: `zerodive/scene_stream.py`, `zerodive/runner.py`
  (`_noted`, `look(prefetched)`, `is_news`), `zerodive/agent.py` (`_start_live`, `_do`, `_loop`, `system_prompt`),
  `zerodive/eyes.py` (`Eyes(screen=False)`), `zerodive/app.py` (passes `live=` to the agent).

- **Upstream integration (merged `upstream/main` `1dd514e`, 31 Dec 2026):** upstream's full 27-31 Dec work now sits
  under these fork features: streaming voice steps, dictation, TinyASR local speech, live/adaptive vision, whole-chat
  memory, form checks, quick programs, local plans, named workflows, the native ChatGPT (via Codex) provider, and the
  larger test suite (1697 upstream tests). The fork's scene observer, proof-scene reuse, prompt-cache warming, OpenCode Go
  provider, Codex bridge, generalist bridge, microphone fixes, shortcuts, UI polish and first-action benchmark are kept
  on top of them.

### 8. Headset microphone priority and the floating close button

- **A plugged-in headset microphone wins, also when it is plugged in mid-listen.** Every time the microphone is
  opened, `zerodive/microphone.py` refreshes PortAudio's device list and ranks the inputs: a name given in
  `ZERODIVE_MIC` (e.g. `ZERODIVE_MIC=Jabra`), then the Windows default *communications* microphone (Windows makes a
  plugged-in headset the call microphone; read through Core Audio, tolerant of MME cutting names at 31 characters),
  then headset-like devices (`headset`, `headphone`, `earbuds`, `airpods`, `buds`, `hands-free`, `bluetooth`,
  `wireless`, Jabra/Logitech/HyperX/…, `usb audio`, `usb pnp`), then the default input, then other microphones;
  stereo mixes and loopbacks come last. For the same microphone MME is tried before DirectSound, WASAPI and
  WDM-KS. Each ranked device is tried at 16 kHz and, if it refuses that rate (WASAPI refuses 16 kHz on devices
  running at 48 kHz, measured on this PC), at its own rate through `Resampler`, which feeds exact 16 kHz/512-sample
  blocks to the speech detector. A failed device is closed before the next is tried; if none opens, the system
  default is tried, and only then does opening fail with the message shown in the bar. Speech clips pause the
  device-list refresh so PortAudio is never re-initialized while ZeroDive is talking.
- **Hot-plug is noticed while listening.** `Ear.watch()` (called about once a second from `App._poll`) asks Windows
  Core Audio for the active capture endpoints and the default communications microphone — a cheap check that does
  not touch PortAudio. When the set changes (headset plugged in or removed), the stream is closed, the device list
  refreshed and the best microphone opened again; the bar then listens to the new device without toggling.
- **A microphone Windows holds muted is turned back on — this was why the headset "did not work".** A muted Windows
  capture endpoint opens fine and delivers buffers of pure zeros. On this PC the wired headset's `Microphone
  (Realtek(R) Audio)` endpoint was the default and muted while `Microphone Array` (built-in) was live, so speech
  from the headset could never be heard. `open()` now calls `microphone.unmute(device)`, which asks
  `IAudioEndpointVolume` on the matching Core Audio endpoint (or the default when the name is unknown) to unmute,
  and turns a level of zero back up; `watch()` repeats the check while listening (headset mute switch, Sound
  settings). When that happens the bar shows a short step note ("… was muted in Windows; ZeroDive turned it back
  on."). Verified live on this PC with the headset plugged in: muting its endpoint produced digital silence,
  `Ear.open()` chose it, unmuted it (`ear.unmuted = True`) and real audio blocks arrived; muting it again while
  listening made `watch()` unmute it without reopening the stream. Code: `zerodive/microphone.py` (new),
  `Ear.open` / `Ear.watch` in `zerodive/voice.py`, `_poll` / `toggle_mic` in `zerodive/app.py`,
  `tests/test_microphone.py` (25 tests).
- **The close button sits quietly inside the bar's right end.** After the fused top-right lobe read as a second
  window control, the close button moved into the bar's own silhouette (following a Codex design critique of the
  screenshots): the rightmost 34 units are reserved for it, so the speaker and microphone never shift when it
  appears, and it is centred at the same height as the other icons. On bar hover it appears as a plain grey X
  (`#d2d2d2`, matching the other icons); pointing at it shows a borderless 24×24 rounded hover plate (`#6b6b6b`) with
  the X in soft red (`#ffb4b4`). The hint still reads "Close ZeroDive". Verified with real mouse input: grey X on
  bar hover, red X on the plate when pointed at, and a real click closes the app.

### 9. Ongoing-task card, a bar that folds when idle, and settings polish

- **Ongoing-task card (a grey companion to the bar, not simulated glass).** While a task runs (`busy`, waiting for an
  answer, or a generalist answering), `zerodive/taskbubble.py` paints a 300-unit card at the bottom centre of the
  bar's monitor, rebuilt after a Codex design critique replaced the translucent charcoal/shimmering glass with the
  bar's own material: near-opaque `#585858` (alpha 250), radius 16, no sheen, no coloured body, a 1-unit white rim
  at alpha 18 and a soft two-step shadow. The top row is a small blue dot with the live status (`Working…`,
  `Thinking…`, `Waiting for your permission`, `Paused …`, the wait timer, `Hermes is answering`, plus `· N waiting`)
  and the elapsed time on the right (`+N more  ·  0:12` when subtasks are hidden). Below it the request in white
  13-unit type, then up to three relevant subtasks (`visible_todos` keeps the active first-open step in view, e.g.
  items 2–4 of 5): done items get a small unboxed mint tick (`#8EDBA5`) and a dim label, the active step a blue dot
  and white text, upcoming steps a muted dot and muted text. It is painted on its own click-through ink canvas
  (never takes a click or focus), hidden when no task runs, and masked out of ZeroDive's own screen reads via
  `_covered()`. Verified in a GUI scene: five subtasks showed three with the active one centred, `+2 more · 0:12`,
  on both dark and light backgrounds.
- **A smooth completion transition.** `App._finish` gives the outcome (`TaskBubble.finished(status)`) and
  `App._animate` drives `TaskBubble.tick`: for a successful task the outgoing content fades in the first ~90 ms
  while the grey card folds in 0.28 s (cubic ease-out) from 300 units plus subtask rows into a compact 158×36 grey
  pill of the same height as the bar, centred on the same bottom anchor; over the final ~140 ms a mint unboxed tick
  and white "Task completed" appear, vertically centred. The pill holds 1.35 s, then fades while sliding down 6
  units over 0.20 s and hides. No green body or rim is used: green is only the tick, matching the sparse green in
  the settings. Stopped, denied, failed or replaced tasks only fade and slide away without claiming completion, and
  a new task takes the card back at once. Verified in GUI scenes (captures during the fold at 0.13 s, the settled
  pill at 0.55 s and the fade at 1.74 s, plus the real `_finish` path for done, replaced and failed outcomes);
  in the real mainloop the morph ran at ~60 fps (17 frames over 0.28 s) and the fade at ~60 fps (13 frames over
  0.20 s).
- **The bar folds into a compact pill after a quiet minute — and says whether it is still listening.** With
  `App.IDLE_SHRINK = 60 s`: when the mouse is not over the bar, no task or question runs, no settings or chat card
  is open, nothing is typed and no button hint is shown, the bar folds in about 0.22 s with a cubic ease-out
  (time-based, so a slow or fast frame never changes its duration, and a mid-fold hover reverses it smoothly from
  where it was) around its centre into a `SHRINK_UNITS = 132` pill. While the microphone is off it shows
  `ZeroDive` in grey with the outlined grey mic icon; while listening it shows **`Listening` in blue
  (`#92c7f9`)**, five blue bars that stay at least 3 units tall even in silence and move with the voice, and a
  small down chevron (`6×4` units) as a click/keyboard affordance to open it. Hovering anywhere on the pill or
  clicking it unfolds the full bar at once. Stale partial transcript words from the speech recognizer no longer
  block the fold (fresh partials refresh the minute via `_partial`), so the bar collapses after one quiet minute
  even while listening; any use (hover, task, waiting, settings/card, typing/draft, button hint) keeps it open and
  restarts the minute. The saved `place` in `window.json` remains the full-width bar's corner, so dragging, home
  and multi-monitor clamping are unchanged. Verified live in GUI scenes: idle pill (297 px wide on this display,
  `_compact_now = True`), listening pill (`Listening` in blue, bars visible in silence), and hover restoring the
  full 676 px bar in ~0.22 s (19–20 smooth in-between widths over the fold, gaps 12–15 ms).
- **~60 fps animation loop.** The window's `_animate` tick drives the microphone wave, hover checks, the bar fold
  and the task card's morph/fade. While anything moves it asks Tk for an 8 ms timer: Tk rounds waits up to the
  Windows tick (~15.6 ms), so 8 ms after a ~4–5 ms frame still lands on the very next tick (asking for 16 ms slips
  a whole tick and halves the frame rate; asking for 1 ms spins the loop at ~800 fps). When nothing moves it idles
  at 45 ms, and the static mic icon is not redrawn. Measured in the real mainloop: collapse 19 frames / 229 ms,
  unfold 20 frames / 229 ms, completion morph 17 frames, fade 13 frames; listening ran at 62 fps using 0.5% of
  UI-thread wall time.
- **Settings polish.** The "Close ZeroDive" row is gone from the expanded settings page; the main page fits without
  scrolling. Row values that are `On` (including `On · Hermes` / `On · Codex`) are soft green (`#8fe3a0`); `Off`
  and every other value stay grey. The Shortcuts page gained the **Stop listening on second press** toggle row
  (`On` green / `Off` grey) with a consequence line underneath, styled like the main-page rows. Verified live from
  the Tk canvas items and screenshots. Code: `zerodive/taskbubble.py`, `zerodive/app.py`, `zerodive/panel.py`,
  `zerodive/shortcuts.py`, `zerodive/ink.py` + `zerodive/mac_ink.py`, `tests/test_ui_polish.py` (40 tests),
  `tests/test_shortcuts.py` (81 tests), `tests/test_microphone.py` (25 tests).

### Fork layout

- `git remote -v`: `upstream` is `https://github.com/ZeroTheGOAT/zero-dive.git`. This working copy is a local fork;
  add your own GitHub repository as `origin` when you want to push it.
- Added/changed files: `zerodive/generalist.py`, `zerodive/shortcuts.py`, `zerodive/first_action.py`, `zerodive/scene_stream.py`,
  `zerodive/codex_bridge.py`, `zerodive/microphone.py`, `zerodive/taskbubble.py` (new), `zerodive/models.py` (OpenCode Go + `codexbridge` providers,
  `_system_message`, `prime`, cached-token parsing, `_drop_unsupported` fallback; upstream's native `codex` provider beside them), `zerodive/agent.py`
  (`system_prompt`, `describe(..., others=)`, scene observer session, prompt speed rules), `zerodive/runner.py`
  (proof-scene reuse, `is_news` scene), `zerodive/eyes.py` (`Eyes(screen=False)`), `zerodive/panel.py` (single-row
  bridge entry + bridge page, shortcut page with the second-press toggle, Benchmark row + page + profile pill, Codex
  bridge page + Quick bridge, keyless provider rows, green "On" status values, no "Close ZeroDive" row),
  `zerodive/app.py` (routing/hand-off, summon shortcut with stop-listening / minimize second press, hotkey
  re-registration, `start_benchmark`, `_prime_prompt`, Codex bridge auto-start/stop, `live=` agent flag, close button
  inside the bar's right end, quiet-minute fold, compact pill with Listening state, task card), `zerodive/ink.py` +
  `zerodive/mac_ink.py` (`Canvas.move`), `zerodive/win32.py` + `zerodive/mac.py` (configurable, stoppable hotkey
  listener), `tests/test_generalist.py` (64 tests), `tests/test_shortcuts.py` (81 tests), `tests/test_first_action.py`
  (17 tests), `tests/test_prompt_cache.py` (14 tests), `tests/test_scene_stream.py` (18 tests), `tests/test_codex_bridge.py`
  (16 tests), `tests/test_codex_provider.py` (10 tests), `tests/test_microphone.py` (25 tests), `tests/test_ui_polish.py`
  (40 tests), `.env.example`, `README.md`, `docs/guide.md`. From upstream's main line (merged):
  `zerodive/instructions.py`, `reflex.py`, `result.py`, `shapes.py`, `rhythm.py`, `timer.py`, `files.py`, the updated
  launcher (`ZeroDive.exe`) and all upstream tests and docs (benchmarks, games, safety).
- Tests: `.venv\Scripts\python -m pytest -q tests` (2280 tests: upstream's 1697 plus the fork's tests for the first-action benchmark, prompt cache, scene observer, Codex bridge/provider, generalist bridge, shortcuts, microphone/close button and UI polish).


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
| Unit tests on Windows | 2280/2280: upstream's 1697 tests merged with the fork's tests for the first-action benchmark, prompt cache, scene observer, Codex bridge, OpenCode Go / generalist bridge, microphone, shortcuts and UI polish (including [instruction handling](tests/test_instructions.py) and [live speech](tests/test_early.py)) |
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

When ZeroDive needs a screenshot, it prepares a smaller copy for chat history in the background while the model works. For tasks with frequent visual changes, set `ZERODIVE_ADAPTIVE_FPS=1` in `.env` and restart ZeroDive. In this experimental mode the model chooses one desktop command per observation, except for known steps such as the keys of a calculator or the fields of a form, which run in one go while their controls stay where they are. It sees a fresh frame after input, even when the app looks unchanged. Extra model calls can increase latency and cost. [How adaptive vision works](docs/vision-latency.md).

Set `ZERODIVE_IDLE_FPS=1` in `.env` to sample the foreground window locally while ZeroDive is open, including between requests. It targets 3 FPS and keeps the latest thumbnail in memory and checks for changes. It sends no idle frames to the model. Visual questions use a fresh screenshot. Closing ZeroDive stops sampling. This option requires a vision model and respects `ZERODIVE_VISION=never`.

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
