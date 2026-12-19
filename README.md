# Exile Bridge

<img src="exile_bridge/data/exile-bridge.svg" width="96" align="right" alt="Exile Bridge icon">

Price-check Path of Exile items while playing on **GeForce NOW**, from **Linux with Hyprland**, using
[Awakened PoE Trade](https://github.com/SnosMe/awakened-poe-trade) (PoE 1) or
[Exiled Exchange 2](https://github.com/Kvan7/Exiled-Exchange-2) (PoE 2).

It's a Linux take on [GFNPoEPriceCheck](https://github.com/Avonae/GFNPoEPriceCheck-new), a Windows-only
AutoIt tool, with more on top:

- a **tray icon** with settings, logs and a setup check
- **trade tool management**: downloads the APT / EE2 AppImages from GitHub, updates them, keeps older
  versions, and launches the one you pick
- **chat macros**: hideout, Kingsmarch, trade invite, thanks, or your own
- **editable Hyprland hotkeys**

## How it works

GeForce NOW doesn't share its clipboard with your PC, so the item text takes a detour through a
Google Doc:

1. In the game, Exile Bridge presses the copy-item key (Ctrl+Alt+C), opens the Steam overlay's web
   browser (which shows your Google Doc), pastes the item into it and closes the overlay.
2. On your PC it downloads the doc's text and puts it on your clipboard.
3. It hands the text to APT / EE2, which shows the price over the game.

### Why Hyprland needs special handling

- **Wayland apps can't see other apps' windows.** The original tool finds and renames the game window
  by title. On Wayland only the compositor knows window titles, so Exile Bridge asks **Hyprland's IPC**
  which window is focused and matches it against patterns from the config. No window names are
  hard-coded.
- **APT and EE2 only see X11 windows.** Their overlay uses X11 and finds the game by an **exact** match
  on the window title, which you set as "Window title" in their settings. Under Hyprland that only
  works if **both** GeForce NOW and the trade tool run under **XWayland**. The title is a setting in
  both tools, so nothing needs renaming.
- **Key presses** go through Hyprland's `send_shortcut` dispatcher, so you don't need `xdotool` or
  `wtype`. Clicking does need a tool (`wlrctl` or `ydotool`), but only for the default paste method.

## Files (XDG Base Directory layout)

| Path | What |
|------|------|
| `~/.config/exile-bridge/config.toml` | settings |
| `~/.local/share/exile-bridge/tools/<apt\|ee2>/<version>/` | downloaded AppImages; `current` links to the one launched |
| `~/.local/share/exile-bridge/hypr/binds.lua` | generated Hyprland hotkeys |
| `~/.local/state/exile-bridge/` | logs (`exile-bridge.log`, `apt.log`, `ee2.log`), calibration |

`$XDG_CONFIG_HOME`, `$XDG_DATA_HOME` and `$XDG_STATE_HOME` are respected. `exile-bridge paths` shows
where your files are.

## Requirements

- Hyprland with the **Lua config** (0.55 or later; tested against 0.57)
- Python 3.11 or later, **PySide6** (`pacman -S pyside6`), `wl-clipboard`
- `wlrctl` or `ydotool` for the click paste method
- `fuse2` to run AppImages. Without it, Exile Bridge falls back to unpacking them, which starts slower.
- A tray host, e.g. Waybar's `tray` module
- Path of Exile from **Steam** in GeForce NOW (the Steam overlay browser is the bridge)

## Setup

1. **Install**

   ```sh
   ./install.sh
   ```

   Then add `require("exile-bridge")` to `~/.config/hypr/hyprland.lua` and reload Hyprland.

2. **Start the tray**: run `exile-bridge`, or pick "Exile Bridge" in your app launcher. Click the icon to
   open Settings.

3. **Trade tools** tab: install Awakened PoE Trade and/or Exiled Exchange 2, then choose which one the
   tray launches. A tool you installed yourself (e.g. from the AUR) can be set as a **custom command**
   instead.

4. **Google Doc** tab
   1. Create a Google Doc and share it as **Anyone with the link: Editor**. Keep the link private.
   2. Paste its link here and press **Test**.
   3. In GeForce NOW, open Steam settings: set the **in-game overlay key to F7** and the overlay
      browser's **home page** to the doc's link.
   4. In the game, press F7, open the **Web browser** so it shows the doc, then press F7 again. Leave
      the browser open in the overlay from now on.

5. **Windows** tab: start the game, press **Pick from open windows…** and choose the GeForce NOW
   window. If its XWayland column says `no`, force it onto X11, then restart GeForce NOW:

   ```sh
   flatpak override --user --nosocket=wayland com.nvidia.geforcenow
   ```

   In APT / EE2's own settings, set **Window title** to that window's title, **exactly**.

6. **Price check** tab: press **Calibrate…** and rest the mouse on the trade tool's
   **"Price check (Ctrl + V)"** field.

7. In the tray menu, choose **Check setup…**.

## Hotkeys

The defaults, editable in Settings > Hotkeys:

| Key | Action |
|-----|--------|
| F6 | price check the item under the cursor |
| F5 | go to hideout |
| F8 | go to Kingsmarch |
| F4 | reply to the last whisper and invite that player |
| F9 | send thanks |
| F7 | Steam overlay (set inside GFN, not bound by Exile Bridge) |

Hotkeys only act when the GeForce NOW window is focused. In any other app the key works as usual.
Don't give APT / EE2 hotkeys that clash with these, and keep their overlay key the same as the one in
Settings > Price check.

## Commands

```
exile-bridge                    start the tray (same as: exile-bridge tray)
exile-bridge settings           open the settings window
exile-bridge price-check        price-check the item under the cursor
exile-bridge macro NAME         run a chat macro
exile-bridge windows            list windows (class, title, XWayland)
exile-bridge calibrate          record the trade tool's paste field position
exile-bridge check              check the setup
exile-bridge doc                print the Google Doc's text
exile-bridge apply-hotkeys      regenerate the Hyprland binds and reload Hyprland
exile-bridge paths              show where files are kept
exile-bridge tools list|check|install|update|use|remove|launch|stop
```

## Troubleshooting

Open **Logs…** from the tray: it shows Exile Bridge's log and each trade tool's output.

- **"The Google Doc has no item text"**: press F7 in the game and make sure the overlay shows the doc
  in the web browser tab, then close the overlay with F7.
- **The trade tool doesn't show up over the game**: one of the two windows isn't under XWayland, or
  the Window title setting doesn't match. Run **Check setup…**.
- **Typed chat text comes out wrong**: macros type with a US layout, which is what the GFN machine
  expects. Non-ASCII characters aren't supported.
- **Steps get skipped**: raise the delays in Settings > Price check, starting with "Steam overlay
  opening".
