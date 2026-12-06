# brightness-sync

Makes an external monitor follow the MacBook's built-in screen brightness, with the same smooth fade.
The brightness keys, the Control Centre slider and auto-brightness then control both screens.

It only works with monitors whose brightness macOS can already change itself (the brightness slider
appears for them in System Settings → Displays). It uses the same private macOS call as that slider
(`DisplayServicesSetBrightness`), so it changes the real backlight. It doesn't darken the picture in
software, and it doesn't send its own DDC commands.

Tested with an SKG M27P6 over DisplayPort on an M4 Pro MacBook Pro.

## Install

```sh
./install.sh                 # monitor follows the full 0–100% range
./install.sh --min 0.2       # or limit it (here: never below 20%)
./install.sh --uninstall
```

This copies the script to `~/.local/bin/` and installs a LaunchAgent (`local.brightness-sync`) that
starts at login and restarts if it crashes. It uses the system `/usr/bin/python3` and needs no packages
or build step. Errors go to `~/Library/Logs/brightness-sync.log`.

It also installs **Toggle External Display** in `~/Applications`. Open it from Spotlight, the Apps list
or the Dock to turn the external monitors off, and again to turn them back on. The command line
equivalent is `~/.local/bin/brightness-sync.py --toggle`.

## Turning the monitor off

The toggle disables the monitor in software, much like unplugging it. Windows move to the built-in
screen and the monitor loses its signal and goes into its own standby. It uses the private
`CGSConfigureDisplayEnabled` call, which display utilities use for their "disconnect" button.

- It won't turn the monitor off if the built-in screen is off (lid closed), since that would leave
  you with no screen.
- The monitor comes back by itself when you log out or restart.
- The IDs of the displays it turned off are kept in `~/Library/Application Support/brightness-sync/`
  so it brings back exactly those.

## How it works

- Sleeps until macOS reports that the built-in screen's brightness changed
  (`DisplayServicesRegisterForBrightnessChangeNotifications`), with a safety re-check every 10 seconds,
  so it uses no CPU while nothing changes. When it changes, the script fades every
  external display macOS can dim towards the matching level, 60 steps a second, settling in about 0.4 s.
- It only acts when the built-in brightness changes. If you change the monitor with its own slider, that
  stays until the built-in brightness next changes, and the next fade starts from it.
- When the built-in screen is at its lowest setting (backlight off), the monitor fades to its minimum
  and then goes black. It does this by zeroing the monitor's colour curve, so the backlight stays on at
  minimum but windows don't move. The picture comes back as soon as the built-in brightness goes up,
  the lid closes, or the script stops.
- macOS tells it when displays are connected, disconnected or rearranged, so a monitor you plug in picks
  up the brightness straight away. If the lid is closed there's nothing to follow, so it waits.

## Tuning

`EASE` near the top of the script sets the fade speed: lower is slower and softer, higher is snappier.
After editing, re-run `./install.sh` (or edit the installed copy and run
`launchctl kickstart -k gui/$(id -u)/local.brightness-sync`).

## Check it's running

```sh
launchctl print gui/$(id -u)/local.brightness-sync | grep state
```
