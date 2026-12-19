Exile Bridge for Windows (EXPERIMENTAL)
=======================================

Written entirely by an AI (Claude, by Anthropic) and not reviewed line by
line. It sends keystrokes to windows and downloads the trade tools from
GitHub. Use it at your own risk.

Run exile-bridge.exe: an icon appears in the system tray (click the ^ arrow
next to the clock if you don't see it). Keep this whole folder together;
the .exe needs the _internal folder next to it.

Windows SmartScreen may warn about an unknown program, because the .exe
isn't signed: "More info" > "Run anyway".

From a terminal you can also run commands, e.g.:

    exile-bridge.exe check
    exile-bridge.exe windows
    exile-bridge.exe paths

Settings:  %APPDATA%\exile-bridge\config.toml
Logs:      %LOCALAPPDATA%\exile-bridge\state\exile-bridge.log
Downloads: %LOCALAPPDATA%\exile-bridge\tools\

Full documentation: README.md in the GitHub repository.
