-- Loads the nuz bridge Lua script into mGBA 0.10.5 via UI automation (no --script flag there).
-- Usage: osascript load_bridge.applescript /abs/path/to/bridge.lua
-- Needs macOS Accessibility permission for the calling app (see README.md).

-- Menu item titles; fix here if mGBA's differ (list with:
--   osascript -e 'tell application "System Events" to get name of menu items of menu 1 of menu bar item "Tools" of menu bar 1 of process "mGBA"')
property toolsMenu : "Tools"
property scriptingItem : "Scripting…"
property fileMenu : "File"
property loadItem : "Load script…"

on run argv
	set bridgePath to item 1 of argv
	tell application "mGBA" to activate
	delay 1
	tell application "System Events"
		tell process "mGBA"
			set frontmost to true
			click menu item scriptingItem of menu 1 of menu bar item toolsMenu of menu bar 1
			delay 1
			-- the Scripting window's own File menu is in the menu bar while it is frontmost
			click menu item loadItem of menu 1 of menu bar item fileMenu of menu bar 1
			delay 1
			keystroke "g" using {command down, shift down}
			delay 0.5
			keystroke bridgePath
			delay 0.5
			key code 36 -- Return: go to path
			delay 0.7
			key code 36 -- Return: open
			delay 1
		end tell
	end tell
end run
