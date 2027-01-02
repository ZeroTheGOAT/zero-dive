# ZeroDive on Ubuntu

You need Ubuntu 24.04 or newer, or another Linux with GNOME 46 or newer, about 2 GB of free space, and an API key from one AI provider. ZeroDive was tested on Ubuntu 26.04 with GNOME 50 on Wayland. Other desktops, such as KDE, are not supported.

## 1. Install

1. Open a terminal with `Ctrl+Alt+T`.
2. Paste this line and press Enter:

   ```bash
   wget -qO- https://raw.githubusercontent.com/ZeroTheGOAT/zero-dive/main/linux/install.sh | bash
   ```

3. Ubuntu may ask for your password to install programs that ZeroDive needs.
4. **Log out and in again once.** GNOME takes up a new extension only then.
5. Press the Super key (the Windows key), type `ZeroDive` and press Enter. A small grey bar comes up at the top of the screen.

## 2. Add a key

Right-click the bar, choose **Provider**, pick yours, and paste the key. DeepSeek or OpenRouter is the cheapest start. The key stays in a file on your PC and is sent only to that provider. Simple requests such as "open Calculator" work without a key.

## 3. Talk

Say "open Calculator", "what is 47 times 12?" or "which button gives me the square root?". Say "stop" or press Esc to stop it. `Ctrl+Alt+G` turns the microphone on and off. While the microphone is on, ZeroDive uses the echo canceller of PipeWire, so that it does not hear its own voice or a video that plays. The [guide](guide.md) has everything else; where it says taskbar, Ubuntu has the dock.

## What the extension does

On Wayland, GNOME tells no program which other windows are open. The [ZeroDive extension](../linux/zerodive@zerothegoat.github.io/extension.js) does, for programs of your own account on this PC:

- It lists the open windows with their titles and places, and brings one to the front, moves or closes it.
- It tells where the pointer is and when the last key or click came. It does not tell which key, except Esc during a task.
- It gives ZeroDive its keyboard shortcuts, types characters that your keyboard does not have, and reads the clipboard after something was copied. It leaves out what a password manager marks as secret.
- It keeps ZeroDive's bar and drawings out of pictures and recordings of the screen.

While ZeroDive works, GNOME shows its orange sign for a shared screen in the top panel. That is ZeroDive looking at the screen.

## Good to know

- Names of buttons come from the accessibility support of each program. The installer switches it on; programs that were open before have to be started again.
- Programs without a Wayland version get only the characters that are on your keyboard.

## If something does not work

- **The bar says that GNOME has not loaded the extension:** log out and in again. If that does not help, open the app Extensions and switch **ZeroDive** on.
- **The bar does not come up:** look at the end of the file `logs/app.log` in the folder ZeroDive in your home folder, and [report it](https://github.com/ZeroTheGOAT/zero-dive/issues) with those lines. Read them first: they can hold something you said.
- **Check everything:** `cd ~/ZeroDive && .venv/bin/python -m zerodive doctor`
- **Update:** close ZeroDive and paste the line from step 1 again. Your key and settings stay. Log out and in once.
- **Remove:** close ZeroDive, then run

  ```bash
  gnome-extensions uninstall zerodive@zerothegoat.github.io
  rm ~/.local/share/applications/io.github.zerothegoat.ZeroDive.desktop ~/.local/share/icons/hicolor/256x256/apps/io.github.zerothegoat.ZeroDive.png
  ```

  and put the folder ZeroDive in your home folder in the trash.
