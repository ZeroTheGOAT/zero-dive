# Faster screenshot preparation

ZeroDive can start a model request while a local worker makes the history copy of the screenshot. This works with existing vision providers and needs no new settings. The worker receives the same JPEG as the model, including any pointer ring. Only the agent updates the chat. It waits for an older image if a later prompt needs it, and finishes pending work when the task ends. History stays in RAM and a new chat clears it.

## Adaptive vision

Set `ZERODIVE_ADAPTIVE_FPS=1` in `.env` and restart ZeroDive to try this mode. It can send more pictures than the default controls-first mode. It sends the initial window image during a task and checks subsequent observations for changes, up to four images per second. It clears screenshot history and sends no past images, except a few small ones of what moved while it was watching (see below). `ZERODIVE_VISION=never` disables model screenshots.

ZeroDive samples the fresh window pixels after masking its own bar. It compares the sample with the last accepted one before resizing or encoding. A change across 0.4% of the samples qualifies. So do nine changed samples within one 8 × 8 tile, which can catch a small target on a large screen. Sampling can miss fine changes, and animated controls can cause extra uploads. A different window, crop, pointer ring, explicit `look`, post-input check or verification request triggers a fresh image. The model always gets a complete image when one is sent, so click coordinates keep the same meaning.

An ordinary step gets a picture of at most 1024 pixels, because the list of controls already has the words and places. A window that hides its controls, one with a large photo or map, a `look` and a step that went wrong get up to 1600 pixels. In a small test over OpenRouter with a made-up page, the first word came after about 1.3 s with the full picture, 1.1 s with the small one and 0.8 s without any.

### How decisions work

After a step that worked in the same window, up to two looks in a row send only the fresh list of controls. The next one brings a picture again, and so does a step that brought nothing clear, another window or a `look`. A button such as Send, Pay, Delete or Confirm is never pressed from the list alone: ZeroDive first sends a sharp picture and the model has to write the step again. Changes that only a picture shows can be noticed up to two steps later.

The model writes the step first and a short line about what it saw behind it. The step runs while that line is still being written, and the next look waits at most 0.8 s for it. Only before a step that orders, sends, pays, deletes or confirms something is the model asked to write the line first.

The adaptive model loop stops reading a plan after one desktop command, with two exceptions. The first: the keys of a calculator, the fields of a form and similar known steps (`click`, `type` and `set` on a listed control) run one after another without a new model call. Before each of them ZeroDive reads the controls again on this PC. It goes on only when the step before worked, the window and the control are where the model saw them, and no new control has come up. Buttons such as Send, Save, Pay or Delete, and requests with a condition ("when", "until"), always wait for a new look.

The second: a way that the model knows, such as a menu, an entry in it and a switch behind that. Asking the model again takes more than a second each time, so it may write these steps ahead by the exact name of each control, also when the control is not there yet. After each step ZeroDive reads the controls again on this PC and waits up to a second. The next step runs only when exactly one enabled control has the whole name, has stopped moving and belongs to the same program (after `open` and `focus`, to any). These always need a new look instead: buttons that send, save, pay or delete, that answer a question or move on (OK, Yes, Next, Close), a click on a switch or an open branch whose state the model has not seen, text with an Enter, and requests with a condition. Otherwise the rest of the reply is dropped and the model looks again, so a wrong guess costs a moment and does nothing.

The same button several times, such as the arrow of a calendar, a pager or a plus, is one step: `click #8 until "Page 12"` or `click #8 until #7 = "5"`. ZeroDive presses it, waits until the window stands still and reads the controls, all on this PC, and the model is asked only once. It stops at those whole words or that value, after 24 presses (at most 60) or 25 seconds. It also stops when another window or a new field comes up, the button is gone or greyed out, a press changes nothing, the screen goes round in a circle, or a number goes past the one that is wanted. Buttons that send, pay or delete, and switches, cannot be pressed this way.

The loop rejects clicks with several targets in one command. Built-in operations such as typing into a field, dragging and local game controllers still manage their own input sequences. A start click can hand control directly to a local player. Existing permission checks still apply.

After ZeroDive sends mouse or keyboard input, the next observation waits at least 100 ms to give the app time to respond. The model gets the elapsed time since input and a current image, or only the new list of controls after a step that worked. If it tries the same command again from an unchanged image taken less than one second after input, ZeroDive holds the retry for a newer observation. The model must decide again. These intervals describe local timing. The provider, network and application add their own delays, and extra calls can increase cost.

While a task waits for the model or for an event, ZeroDive looks at the window about nine times a second on this PC. While a step runs and between tasks it is three times. On a 1920 × 1080 screen that took about 7% of one processor core. When something moved or came up and went again, the model gets up to three small pictures of it, each with its age, in front of the current one. That happens only after a `wait`, in a window that hides its controls, or when the request is about a moment or a stretch of time. Of an ordinary step nothing extra is sent. These pictures stay in RAM, at most twelve, and are dropped with the next picture.

When another window comes to the front and stays there before the model has written a word, ZeroDive gives that request up and asks again with the new screen. The reply would have been about a screen that is gone.

A plain `wait` watches the window locally for up to one second and ends early on a visible change. The same applies to longer numeric waits when the request gives no delay. Explicit user delays and waits for text, downloads or progress keep their existing handlers. A failed `expect` stays open across unrelated successes. Unless a matching check succeeds, the first attempt to finish prompts a fresh look. The model still judges the final evidence and can make mistakes.

## ChatGPT through Codex

Most replies are given up after their first steps, because the next look starts then. ZeroDive cancels such a reply and keeps the Codex program running. It also asks for the next thread ahead and starts Codex when ZeroDive starts. With the real Codex program and a stand-in model on the same PC, the first word came after about 0.4 s. Starting Codex anew for each request took about 3.2 s. The model's own time comes on top of both.

## Measure the local cost

Run `python -m bench.vision_latency` from the repository root in the project environment. It generates 1920 × 1080 windows, prepares 1600 × 900 JPEGs and reports median times over 30 trials after two warmups. It uses no live desktop pixels, model calls or input events.

- The history comparison times the same resize and compression inline and in a background worker. Timing stops when the image is ready to send. The benchmark verifies that both paths produce identical current and history JPEGs and lets the worker finish before the next trial.
- The adaptive comparison times an unchanged image with the change check after encoding and before encoding.

These numbers exclude desktop capture, provider latency, model inference, screen validation and physical clicks. They measure the cost of two implementation choices. They cannot predict whole-task speed.
