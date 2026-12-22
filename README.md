# Exile Bridge

<img src="exile_bridge/data/exile-bridge.svg" width="96" align="right" alt="Exile Bridge icon">

Price-check Path of Exile items while playing on **GeForce NOW**, from **Linux with Hyprland**, using
[Awakened PoE Trade](https://github.com/SnosMe/awakened-poe-trade) (PoE 1) or
[Exiled Exchange 2](https://github.com/Kvan7/Exiled-Exchange-2) (PoE 2).

It's a Linux take on [GFNPoEPriceCheck](https://github.com/Avonae/GFNPoEPriceCheck-new), a Windows-only
AutoIt tool, with more on top:

- **price checks from a hotkey**: F6 over an item in the game shows its price in the trade tool
- a **tray icon** with a settings window, a live log viewer and a setup check
- **trade tool management**: downloads the APT / EE2 AppImages from GitHub, checks and installs
  updates, keeps older versions, and launches the one you pick
- **a cleaner overlay**: the trade tool is kept off the screen until you need it, so the game keeps
  direct scanout and tearing
- **chat macros**: hideout, Kingsmarch, trade invite, thanks, or your own

---

> [!WARNING]
> **This project was written 100% by an AI (Claude, by Anthropic)**, in a conversation with its owner.
> Every line of code, this README and the icon were generated. A human tested it on one machine (Arch
> Linux, Hyprland 0.57, the GeForce NOW Flatpak, Exiled Exchange 2) and reported bugs, but nobody has
> reviewed the code line by line. **Read it before you run it, and use it at your own risk.**
>
> Things to know before running it:
>
> - **It sends keystrokes and mouse input** to windows on your desktop, through Hyprland's IPC and X11.
>   A bug could type into the wrong window.
> - **It changes other programs' windows**: it renames the GeForce NOW window and moves the trade tool's
>   window between workspaces.
> - **It downloads and runs executables**: the APT / EE2 AppImages from their official GitHub releases.
>   Each download is checked against the checksum the release publishes, but you're trusting those
>   projects and GitHub.
> - **Your Google Doc must be editable by anyone with the link.** Anyone who gets the link can read and
>   change it. Keep it private, and don't put anything else in that doc.
> - **Game rules**: Path of Exile's terms allow one server action per key press. A price check only sends
>   keys to your own client and the Steam overlay, but some **chat macros** (e.g. `invite`: a whisper
>   followed by a party invite) do several things from one key press. Decide for yourself whether to use
>   them; you can delete or rebind them.
> - It isn't affiliated with Grinding Gear Games, NVIDIA, Valve, Google or the trade tools' authors.

---

## Contents

- [How it works](#how-it-works)
- [Requirements](#requirements)
- [Install](#install)
- [Windows (experimental)](#windows-experimental)
- [Setup](#setup)
- [Using it](#using-it)
- [Configuration](#configuration)
- [Project structure](#project-structure)
- [Troubleshooting](#troubleshooting)
- [Uninstall](#uninstall)

## How it works

### The problem

GeForce NOW runs the game on a remote PC and streams it to you. The trade tools read item text from
**your** clipboard, but GeForce NOW doesn't share clipboards: copying an item in the game puts it on the
remote PC's clipboard. On top of that, Hyprland is a Wayland compositor, where apps can't see or control
each other's windows the way they can on Windows.

### A price check, step by step

```
 You press F6 over an item
        │
        ▼
 Hyprland bind ──► exile-bridge price-check
        │
        │  1. in the game (remote PC):
        │     Ctrl+Alt+C        copy the item (remote clipboard)
        │     F7                open the Steam overlay; its browser shows your Google Doc
        │     Ctrl+A, Ctrl+V    replace the doc's text with the item
        │     F7                close the overlay
        │
        │  2. on your PC:
        │     download the doc as plain text until it holds a new item
        │
        │  3. hand it to the trade tool:
        │     bring the tool's window back over the game
        │     press the tool's own price-check hotkey (Ctrl+Alt+D)
        │     the tool clears the clipboard and waits for item text
        │     exile-bridge sees that and puts the item on the clipboard
        ▼
 The trade tool shows the price. It stays until you click back into the game.
```

Notes on each step:

1. **Copying in the game.** The Steam overlay's built-in browser is the only place on the remote PC
   that can reach the internet, which is why the doc is the bridge. The keys go to the GFN window.
2. **Reading the doc.** It's downloaded through Google's plain-text export link, which needs no login
   because the doc is shared by link. The doc is downloaded once before step 1, so a new item can be
   told from the previous one. If the doc still holds the previous item after a few seconds, you're
   probably checking the same item again, and that's used. Text that merely adds something to the end
   of the previous item, such as stray keys, isn't mistaken for a new item.
3. **Handing it over.** When their price-check hotkey fires, APT and EE2 write a placeholder
   (`__EE2_FORCE_EMPTY_<time>`) to the clipboard, then check it every 48 ms for half a second for item
   text. Exile Bridge waits for that placeholder, typically 100–200 ms, and puts the item there
   immediately. That's more reliable than a fixed delay. Each reaction time is logged.

An older **click method** is still available: open the tool's overlay, click its "Price check
(Ctrl + V)" field and paste, like the original Windows tool.

### What's special about Hyprland (and how it's handled)

| Problem | What Exile Bridge does |
|---------|------------------------|
| Wayland apps can't see other apps' windows. | It asks **Hyprland's IPC socket** which window is focused, and matches it against patterns from the config. No window names are hard-coded. |
| APT / EE2 only attach to a window titled **exactly** `Path of Exile` / `Path of Exile 2`. Their "Window title" setting is in their overlay, which only opens once they've attached. GFN names its window `Path of Exile 2 on GeForce NOW`. | The tray **renames the GFN window** to what the tool expects. GFN runs under XWayland, so its title is an X11 property that `xprop` can set. The tray re-applies it every second, because GFN can change it. The trade tools aren't modified. |
| The trade tool's overlay is a full-screen transparent window that sits on top of the game all the time and takes focus. That stops direct scanout (no tearing) and adds input latency. | **Hide when idle**: a window rule parks the tool's window on a hidden special workspace whenever it appears. It comes back over the game for a price check or Shift+Space, and the tray parks it again once it loses focus. |
| Hyprland's `send_shortcut` only marks Ctrl/Shift as held alongside the key and never sends the Ctrl/Shift press itself. GFN forwards real key presses, so the game saw `a` instead of Ctrl+A. | Keys are sent as **real key presses** (`send_key_state`): each modifier goes down, then the key, then everything comes up in reverse order. The key is held briefly so the remote game registers the combination. |
| `send_key_state` ignores its window argument and types into the focused window. | The **target window is focused first**. |
| The trade tool (Electron) takes X11 keyboard focus behind Hyprland's back. Hyprland still reports GFN as focused, but XWayland delivers the keys to the tool. | Before each key, Exile Bridge checks XWayland's keyboard focus (with python-xlib) and **gives it back to the target window** if needed. |
| Hyprland binds are global: binding F6 would take F6 away from every other app. | When the game (or the trade tool) isn't focused, the key is **sent on unchanged** to the focused app. |

### The tray

The tray (`exile-bridge tray`) runs in the background and:

- launches, stops and restarts the selected trade tool, and installs updates
- keeps the GFN window renamed
- hides the trade tool when it's idle: it listens to Hyprland's focus events and also checks every
  second
- opens the settings window, the log viewer and the setup check

Price checks and macros don't go through the tray. Each hotkey runs `exile-bridge` as a short-lived
command, so they still work if the tray isn't running. Renaming and hiding, though, need the tray.

## Requirements

On Arch Linux (other distributions have the same packages under similar names):

| Package | Why |
|---------|-----|
| `hyprland` **0.55 or later**, with the **Lua config** | binds, window rules, IPC (tested on 0.57) |
| `python` **3.11 or later** | the program itself (uses only the standard library, plus the two below) |
| `pyside6` | the tray, settings window and log viewer |
| `python-xlib` | gives X11 keyboard focus back to the game (see above) |
| `xorg-xprop` | renames the GFN window |
| `wl-clipboard` | the clipboard |
| `fuse2` | runs AppImages; without it they're unpacked on each start, which is slower |
| `wlrctl` or `ydotool` | only for the optional click method |
| a tray host | e.g. Waybar's `tray` module |
| `libnotify` (optional) | error notifications (`notify-send`) |

```sh
sudo pacman -S --needed pyside6 python-xlib xorg-xprop wl-clipboard fuse2
```

You also need:

- **Path of Exile from Steam** in GeForce NOW. The Steam overlay's browser is the bridge,
  so the standalone (GGG) version doesn't work.
- **The cloud gaming app under XWayland.** The GeForce NOW Flatpak and the Boosteroid app both do this by
  default; `exile-bridge windows` shows it.

**Boosteroid** is partly supported. Its window is matched by the default window patterns, but it's
just called "Boosteroid", so nothing tells which game is running: the window gets renamed for the
**active trade tool** (EE2 → "Path of Exile 2", APT → "Path of Exile").

**Price check doesn't work on Boosteroid**: copying text doesn't work inside a Boosteroid cloud PC (not
even in the game), so the item can't reach the Google Doc. The price-check hotkey shows a notice there
instead. The trade tool still attaches, so its other features and the macros can be used (if a macro pastes
nothing, set Settings > Macros > "Enter text by" to **Type**).

## Install

```sh
git clone https://github.com/kensad-ops/GFN-PoE-PriceCheck.git
cd GFN-PoE-PriceCheck
./install.sh
```

`install.sh` installs for **your user only**. It refuses to run as root and refuses to write outside
`$HOME`. It never replaces a file it didn't create, and running it again is safe. It:

1. links `exile-bridge` into `~/.local/bin`
2. installs the icon and an "Exile Bridge" entry in your app launcher
3. creates `~/.config/exile-bridge/config.toml` from the commented example
4. links `hypr/exile-bridge.lua` into your Hyprland config folder and generates the binds file
5. lists missing dependencies

The links point into the cloned folder, so **keep the folder where it is**. If you move it, run
`./install.sh` again. To update, run `git pull` (and restart the tray).

Then add this line to `~/.config/hypr/hyprland.lua` and reload Hyprland:

```lua
require("exile-bridge")
```

Make sure `~/.local/bin` is on your `PATH` if you want to type `exile-bridge` in a terminal. The binds
work either way.

## Windows (experimental)

> [!CAUTION]
> The Windows version is new and **untested on a real game so far**. It's on the `cross-platform`
> branch only.

It's a packaged program: **no Python needed**.

1. Get `exile-bridge-windows.zip`: on GitHub, **Actions** > **Windows build** > the latest run >
   **Artifacts**. (Or build it yourself, see below.)
2. Unzip it anywhere and run `exile-bridge.exe` from the `exile-bridge` folder. Keep the folder
   together: the `.exe` needs the `_internal` folder next to it. SmartScreen may warn because the
   `.exe` isn't signed: **More info** > **Run anyway**.
3. Set it up as in [Setup](#setup). The tray icon may be hidden behind the **^** arrow next to the
   clock.

Differences from Linux:

- **Hotkeys belong to the tray**: they work only while it runs, and the tray runs the price check
  itself (no new process per key press). When the game isn't focused, the key is passed on to the
  app you're using.
- **No Shift+Space hotkey** by default: the trade tool registers Shift+Space itself, and Windows
  gives a hotkey to one program only.
- **The trade tool isn't hidden** when idle by default (that's for Linux compositors).
- The trade tools are the official **portable .exe** files, downloaded and updated like the AppImages
  on Linux.
- Files: settings in `%APPDATA%\exile-bridge`, downloads and logs in `%LOCALAPPDATA%\exile-bridge`.
  "Start on login" adds an entry under `HKCU\...\CurrentVersion\Run`.

To build the `.exe` yourself (Python 3.12 on Windows):

```bat
py -3.12 -m venv .venv
.venv\Scripts\pip install -r packaging\windows\requirements.txt
.venv\Scripts\python packaging\windows\build.py
```

The result is `dist\exile-bridge\` and `dist\exile-bridge-windows.zip`. GitHub Actions
(`.github/workflows/windows.yml`) builds it and tests the Windows backend on every push to the
`cross-platform` branch.

## Setup

1. **Start the tray**: "Exile Bridge" in your app launcher, or `exile-bridge`. Click the icon for
   Settings.
2. **Trade tools** tab: install Exiled Exchange 2 and/or Awakened PoE Trade, and choose which one the
   tray launches. A tool you installed yourself, e.g. from the AUR, can be set as a custom command.
   Only run one at a time: both use Shift+Space.
3. **Google Doc** tab:
   1. Create a Google Doc and share it as **Anyone with the link: Editor**.
   2. Paste its link and press **Test**.
   3. In GeForce NOW, open Steam settings: set the **in-game overlay key to F7** and the overlay
      browser's **home page** to the doc's link.
   4. In the game, press F7, open the **Web browser** so it shows the doc, then press F7 again. Leave the
      browser open in the overlay from now on.
4. **Windows** tab: with the game running, use **Pick from open windows…** to choose the GFN / Boosteroid window.
   Leave "Window title" on **Rename** and "Hide the trade tool when not in use" on.
5. **Price check** tab: "Price check (locked)" must match the trade tool's locked price-check hotkey,
   **Ctrl+Alt+D** by default.
6. In the tray menu, choose **Check setup…** and fix anything marked `!!`.

## Using it

### Hotkeys

The defaults, editable in Settings > Hotkeys:

| Key | Action |
|-----|--------|
| F6 | price check the item under the cursor |
| Shift+Space | open/close the trade tool, e.g. for its settings or to browse |
| F5 | `/hideout` |
| F8 | `/kingsmarch` |
| F4 | reply to the last whisper, then invite that player |
| F9 | send "thanks and good luck" |
| F7 | Steam overlay. This is set inside GFN, not by Exile Bridge. |

Hotkeys act when the GFN window or the trade tool is focused; in other apps the key works as usual.
The price check stays on screen, and you can move the mouse freely. It goes away when you click back
into the game.

### Commands

```
exile-bridge                    start the tray (same as: exile-bridge tray)
exile-bridge settings           open the settings window
exile-bridge price-check        price-check the item under the cursor
exile-bridge show-tool          open/close the trade tool's overlay
exile-bridge macro NAME         run a chat macro
exile-bridge windows            list windows: class, title, XWayland
exile-bridge attach [--watch]   rename the GFN window so the trade tool attaches
exile-bridge check              check the setup
exile-bridge doc                print the Google Doc's text
exile-bridge calibrate          record the paste field position (click method)
exile-bridge apply-hotkeys      regenerate the Hyprland binds and reload Hyprland
exile-bridge paths              show where files are kept
exile-bridge tools list|check|install|update|use|remove|launch|stop
```

## Configuration

Everything is in `~/.config/exile-bridge/config.toml` and can be edited in the settings window. Saving
from the window drops the comments; the fully commented reference is
[exile_bridge/data/config.example.toml](exile_bridge/data/config.example.toml).

| Section | What's in it |
|---------|--------------|
| `[general]` | notifications; what the tray does when it starts and quits |
| `[game]` | regexes for the GFN / Boosteroid window's class and title |
| `[attach]` | window renaming: on/off, and an optional fixed title |
| `[trade_tool]` | the tool's window class, its overlay and price-check hotkeys, hide when idle |
| `[gfn]` | the copy-item and Steam overlay keys |
| `[google_doc]` | doc link, read method, timeouts |
| `[paste]` | `hotkey` (default) or `click`, click tool, paste field |
| `[timing]` | delays; each one is explained in the settings window (hover over it) |
| `[tools]` | which tool to launch, versions to keep, per tool: managed AppImage or custom command, arguments |
| `[hotkeys]` | key (Hyprland bind format) → `price-check`, `show-tool` or `macro NAME` |
| `[chat]` | how macros enter text: `paste` (default) or `type`, and the clipboard sync wait |
| `[macros]` | chat macros made of `key:MODS, KEY`, `text:…` and `sleep:MS` steps |

The setting most worth knowing is **"Wait for the tool"** (`timing.hotkey_wait_ms`, 450 ms). It's the
longest Exile Bridge waits for the trade tool to react to its hotkey. It's a limit, not a fixed delay,
so raising it never slows anything down. The log shows each reaction time.

Macros **paste** their text by default, like the trade tools' own chat commands: the text goes on your
clipboard and Ctrl+V is pressed in the game. GeForce NOW copies your clipboard to the game (one way
only), so any character works. If the game pastes old text, raise "Clipboard sync wait" in Settings >
Macros. The alternative, typing each key, uses a US keyboard layout (ASCII only).

### Files (XDG Base Directory layout)

| Path | What |
|------|------|
| `~/.config/exile-bridge/config.toml` | settings |
| `~/.local/share/exile-bridge/tools/<apt\|ee2>/<version>/` | downloaded AppImages; `current` links to the one launched |
| `~/.local/share/exile-bridge/hypr/binds.lua` | generated Hyprland hotkeys and window-rule data |
| `~/.local/state/exile-bridge/exile-bridge.log` | Exile Bridge's log |
| `~/.local/state/exile-bridge/apt.log`, `ee2.log` | the trade tools' output |
| `~/.local/state/exile-bridge/` | also: calibration, lock files |
| `~/.config/autostart/exile-bridge.desktop` | only if "Start on login" is on |

`$XDG_CONFIG_HOME`, `$XDG_DATA_HOME` and `$XDG_STATE_HOME` are respected. `exile-bridge paths` shows
the actual locations.

## Project structure

```
exile-bridge                 launcher script (works through a symlink)
install.sh                   per-user installer (Linux)
packaging/windows/           Windows .exe build (PyInstaller), smoke test
.github/workflows/           GitHub Actions: Windows build and test
hypr/exile-bridge.lua        Hyprland module: binds + window rules, loaded with require()
exile_bridge/
├── __init__.py              name and version
├── cli.py                   command line; what hotkeys call
├── config.py                config defaults, loading, saving (small TOML writer)
├── paths.py                 file locations (XDG on Linux, AppData on Windows)
├── logs.py                  logging to the state folder
├── keys.py                  key specs ("CTRL ALT, C"), US-layout typing
├── bridge.py                price check, chat macros, Google Doc, setup check
├── attach.py                decides the GFN window's title so the trade tool attaches
├── visibility.py            when to hide / show the trade tool's window
├── tools.py                 trade tool downloads, versions, launching, stopping
├── desktop.py               hotkeys and autostart (through the backend)
├── backends/                everything that depends on the desktop or OS
│   ├── base.py              the Platform interface and Window type
│   ├── linux.py             shared Linux parts: processes, notifications, autostart, clipboard
│   ├── x11.py               X11/XWayland: renaming windows (xprop), focus repair (python-xlib)
│   ├── hyprland/            the Hyprland backend: IPC, keys, binds file, focus events
│   └── windows.py           the Windows backend: Win32 through ctypes
├── data/
│   ├── config.example.toml  commented config reference
│   └── exile-bridge.svg     icon
└── gui/                     PySide6
    ├── app.py               tray icon, menu, setup check window
    ├── settings.py          settings window (7 tabs)
    ├── logviewer.py         live log viewer
    └── workers.py           background tasks for network and downloads
```

How the pieces connect:

- **Backends:** everything that touches the desktop (windows, keys, clipboard, renaming, hiding,
  hotkeys, notifications, autostart, processes) goes through `backends.current()`, a `Platform`
  object. It's picked automatically: Hyprland inside Hyprland, Windows on Windows, otherwise a plain
  Linux backend that runs the tray and tool manager but can't control windows.
  `EXILE_BRIDGE_BACKEND=<name>` forces one. To support a new desktop, subclass `Platform` (or
  `LinuxPlatform`) in `backends/` and register it in `backends/__init__.py`.
- **Hotkeys (Hyprland):** `hypr/exile-bridge.lua` loads `~/.local/share/exile-bridge/hypr/binds.lua`,
  which the Hyprland backend writes from `[hotkeys]`. Each bind runs
  `exile-bridge --passthrough KEY ACTION`.
- **A price check** (`bridge.price_check`) sends keys through the backend, downloads the doc, then
  hands the item over. `visibility.py` brings the tool back first.
- **The tray** (`gui/app.py`) runs `attach.sync` and `visibility.idle_check` every second, listens
  for focus changes through the backend, and manages tools through `tools.py`.

## Troubleshooting

Start with **Check setup…** and **Logs…** in the tray menu. The log records every step of a price
check, including the trade tool's reaction time.

| Symptom | Likely cause |
|---------|--------------|
| "The Google Doc has no item text" | The Steam overlay isn't showing the doc in its browser, or its key isn't F7. Press F7 in the game, open the browser tab, press F7 again. |
| The doc ends with stray letters like `av` | Modifier keys aren't reaching the game. Raise "Hold each key" in Settings > Price check. |
| "The trade tool didn't react" | The tool isn't running, "Price check (locked)" doesn't match its hotkey, or "Wait for the tool" is too low. |
| The trade tool never appears over the game | The GFN window isn't renamed (is the tray running?), or GFN / the tool isn't under XWayland. Run `exile-bridge windows`. |
| The trade tool stays on top of the game | The tray isn't running, or "Hide the trade tool when not in use" is off. |
| Steps get skipped | The stream is slow: raise the delays in Settings > Price check, starting with "Steam overlay opening". |
| A macro pastes old or empty text | GeForce NOW hadn't copied the clipboard yet: raise "Clipboard sync wait" (Settings > Macros). |
| Macro text comes out wrong when typing | Typing uses a US layout, ASCII only. Pasting has no such limit. |

## Uninstall

```sh
exile-bridge tools stop ee2; exile-bridge tools stop apt   # if running
rm ~/.local/bin/exile-bridge ~/.local/share/applications/exile-bridge.desktop \
   ~/.local/share/icons/hicolor/scalable/apps/exile-bridge.svg \
   ~/.config/hypr/config/exile-bridge.lua ~/.config/autostart/exile-bridge.desktop
rm -r ~/.config/exile-bridge ~/.local/share/exile-bridge ~/.local/state/exile-bridge
```

Then remove `require("exile-bridge")` from `hyprland.lua`. If you used the Flatpak override, undo it
with `flatpak override --user --reset com.nvidia.geforcenow`.

## Credits

- [GFNPoEPriceCheck](https://github.com/Avonae/GFNPoEPriceCheck-new) (KloppstockBw, Avonae): the
  Google Doc bridge idea.
- [Awakened PoE Trade](https://github.com/SnosMe/awakened-poe-trade) (SnosMe) and
  [Exiled Exchange 2](https://github.com/Kvan7/Exiled-Exchange-2) (Kvan7): the trade tools this works
  with.
