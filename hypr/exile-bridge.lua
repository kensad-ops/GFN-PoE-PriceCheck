-- exile-bridge: Hyprland binds and window rules (Lua config, Hyprland 0.55+)
--
-- install.sh links this file to ~/.config/hypr/config/exile-bridge.lua.
-- Load it from hyprland.lua with:   require("exile-bridge")
--
-- The hotkeys and window patterns come from a file that exile-bridge generates
-- from its config (Settings > Hotkeys > Apply). Edit them there, not here.

local data_home = os.getenv("XDG_DATA_HOME")
if not data_home or data_home == "" then
	data_home = os.getenv("HOME") .. "/.local/share"
end
local generated = data_home .. "/exile-bridge/hypr/binds.lua"

local ok, data = pcall(dofile, generated)
if not ok or type(data) ~= "table" then
	-- Not generated yet: run `exile-bridge apply-hotkeys` (install.sh does).
	return
end

-- Binds -------------------------------------------------------------------------
-- Hyprland binds are global. When the game isn't focused, exile-bridge sends
-- the key on to the focused app (--passthrough), so F6 etc. still work elsewhere.
for _, b in ipairs(data.binds or {}) do
	hl.bind(b.key, hl.dsp.exec_cmd(b.cmd), { description = "exile-bridge: " .. b.desc })
end

-- Window rules ------------------------------------------------------------------
-- APT / EE2 overlay: a full-screen transparent window drawn over the game.
-- It must float, with no border, shadow, blur, dimming or animation, or it
-- shows up as a dark box.
if data.tool_class and data.tool_class ~= "" then
	local rule = {
		name = "exile-bridge-trade-tool",
		match = { initial_class = data.tool_class },
		float = true,
		border_size = 0,
		no_shadow = true,
		no_blur = true,
		no_dim = true,
		no_anim = true,
	}
	if data.hide_tool then
		-- "Hide when idle": every time the overlay maps, park it on a hidden
		-- workspace without focus, so the game stays alone in fullscreen
		-- (direct scanout, tearing). exile-bridge brings it back for a price
		-- check or show-tool, and the tray parks it again when focus leaves it.
		rule.workspace = "special:exile-bridge silent"
		rule.no_initial_focus = true
	end
	hl.window_rule(rule)
end

-- GeForce NOW: keep drawing the stream while the trade tool overlay has focus.
if data.game_class and data.game_class ~= "" then
	hl.window_rule({
		name = "exile-bridge-gfn",
		match = { initial_class = data.game_class },
		render_unfocused = true,
	})
end
