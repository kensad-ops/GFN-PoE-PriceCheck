#!/usr/bin/env bash
# Install exile-bridge for the current user. Re-running it is safe.
#  - links the launcher to ~/.local/bin/exile-bridge
#  - installs the icon and an app-menu entry
#  - creates ~/.config/exile-bridge/config.toml (if there is none yet)
#  - links the Hyprland Lua module into your Hyprland config folder and
#    generates its binds file
# It does not edit hyprland.lua: add the require() line yourself.
set -euo pipefail

die() {
	echo "install.sh: $*" >&2
	exit 1
}

# Per-user install only: never as root, and never outside $HOME.
((EUID != 0)) || die "don't run this as root or with sudo: it installs for your user only."
[[ -n "${HOME:-}" && -d "$HOME" ]] || die "\$HOME isn't set to a folder."
home="$(realpath "$HOME")"

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
config_home="${XDG_CONFIG_HOME:-$HOME/.config}"
data_home="${XDG_DATA_HOME:-$HOME/.local/share}"
state_home="${XDG_STATE_HOME:-$HOME/.local/state}"
bin_dir="$HOME/.local/bin"
hypr_dir="$config_home/hypr"

for dir in "$config_home" "$data_home" "$state_home" "$bin_dir"; do
	resolved="$(realpath -m "$dir")"
	[[ "$resolved" == "$home"/* ]] || die "$dir is outside your home folder ($home); refusing to write there."
done
# The Python step below must use the same folders.
export XDG_CONFIG_HOME="$config_home" XDG_DATA_HOME="$data_home" XDG_STATE_HOME="$state_home"

# Make a symlink, but never replace a real file the user put there.
link() {
	local target="$1" name="$2"
	if [[ -e "$name" && ! -L "$name" ]]; then
		die "$name exists and isn't a link from a previous install; move it away first."
	fi
	ln -sfn "$target" "$name"
	echo "linked   $name"
}

mkdir -p "$bin_dir"
link "$repo/exile-bridge" "$bin_dir/exile-bridge"

icon_dir="$data_home/icons/hicolor/scalable/apps"
mkdir -p "$icon_dir" "$data_home/applications"
link "$repo/exile_bridge/data/exile-bridge.svg" "$icon_dir/exile-bridge.svg"
cat >"$data_home/applications/exile-bridge.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Exile Bridge
Comment=Path of Exile trade tools on GeForce NOW
Exec=$bin_dir/exile-bridge tray
Icon=exile-bridge
Terminal=false
Categories=Game;Utility;
EOF
echo "created  $data_home/applications/exile-bridge.desktop"

# Put the Lua module where require() finds it: config/ if you use that layout.
lua_dir="$hypr_dir"
[[ -d "$hypr_dir/config" ]] && lua_dir="$hypr_dir/config"
mkdir -p "$lua_dir"
link "$repo/hypr/exile-bridge.lua" "$lua_dir/exile-bridge.lua"

# Creates the config from the example if needed, then writes the binds file.
"$bin_dir/exile-bridge" apply-hotkeys --no-reload

missing=()
command -v wl-copy >/dev/null || missing+=("wl-clipboard")
python3 -c 'import PySide6' 2>/dev/null || missing+=("pyside6 (for the tray and settings window)")
python3 -c 'import Xlib' 2>/dev/null || missing+=("python-xlib (keeps keys going to the game while the trade tool is open)")
command -v wlrctl >/dev/null || command -v ydotool >/dev/null ||
	missing+=("wlrctl or ydotool (only for the click paste method)")

cat <<EOF

Next steps:
  1. Add this line to $hypr_dir/hyprland.lua, then reload Hyprland:
       require("exile-bridge")
  2. Start the tray: exile-bridge   (or "Exile Bridge" in your app launcher)
  3. Fill in Settings, install a trade tool from Settings > Trade tools, then
     run Check setup from the tray menu.
EOF
if ((${#missing[@]})); then
	printf '\nMissing: %s\n' "${missing[@]}"
fi
