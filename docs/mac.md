# ZeroDive on a Mac

You need macOS 14 or newer (macOS 13 on a Mac with an Intel chip), about 2 GB of free space, and an API key from one AI provider. You do not need to install Python or anything else first. If using the mouse and keyboard is hard for you, a helper can do steps 1 to 3 once; after that you can work by voice.

## 1. Install

1. Open **Terminal**: press `Command+Space`, type `terminal`, press Return.
2. Paste this line and press Return:

   ```bash
   curl -fsSL https://raw.githubusercontent.com/ZeroTheGOAT/zero-dive/main/mac/install.sh | bash
   ```

3. Wait until it says **ZeroDive is ready**. That takes a few minutes. It never asks for your password.

ZeroDive opens by itself: a small grey bar at the top of the screen. Later you find it in your Applications folder.

## 2. Allow it to help you

macOS lets no app see the screen or click unless you say so. ZeroDive opens the right page of System Settings for you:

1. **Accessibility:** switch on **ZeroDive**. This lets it click, type and read the names of buttons.
2. **Screen Recording** (called Screen & System Audio Recording on newer Macs): switch on **ZeroDive**. This lets it look at pictures. If macOS offers **Quit & Reopen**, choose that.
3. When it asks for the **microphone**, choose **Allow**.

## 3. Add a key

Right-click the bar (or click it with two fingers, or hold Control and click). Choose **Provider**, pick yours, and paste the key. DeepSeek or OpenRouter is the cheapest start. The key stays in a file on your Mac and is sent only to that provider. Simple requests such as "open Calculator" work without a key.

## 4. Talk

Say "open Calculator", "what is 47 times 12?" or "which button gives me the square root?". Say "stop" or press Esc to stop it. `Control+Option+G` turns the microphone on and off. The [guide](guide.md) has everything else; where it says taskbar, a Mac has the Dock, and where it says Ctrl, a Mac has Command.

## Good to know

- **Voice Control and Switch Control:** if you use Apple's Voice Control, it and ZeroDive both hear you, and both may act. Turn the microphone of one of them off while you use the other.
- "Close" closes a window, as the red button does. Say "quit Safari" to end the whole app; ZeroDive asks you first when it uses `Command+Q`.
- "Maximize" fills the screen but keeps the menu bar and the Dock.

## If something does not work

- **The bar says it needs permission, but the switch is on:** switch ZeroDive off and on again in that list. If that does not help, select it, remove it with the minus button, then open ZeroDive again.
- **The bar does not come up:** look at the end of the file `logs/app.log` in the folder ZeroDive in your home folder, and [report it](https://github.com/ZeroTheGOAT/zero-dive/issues) with those lines. Read them first: they can hold something you said.
- **Update:** close ZeroDive and paste the line from step 1 again. Your key, settings and permissions stay.
- **Remove:** close ZeroDive, then put the folder ZeroDive in your home folder and the app in Applications in the Trash.
