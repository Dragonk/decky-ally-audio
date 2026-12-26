# Changelog

## 1.3.2 - 2026-12-26

- Fix audio being pulled back to the internal speakers after switching the
  output to HDMI/TV or another external device. The 3-minute timer no longer
  forces the default sink to the internal speaker, and stream routing only
  sends streams through the Ally DSP chain while the internal speaker is the
  active default output. Streams already routed into the chain are released
  to the selected external output.

## 1.3.1 - 2026-12-06

- Install the Plasma applet only when Plasma is actually present. On GNOME,
  headless and other desktops the panel installs the audio stack and skips the
  applet, so it does not put KDE files into another environment.
- `install.sh` uses the same Plasma detection.

## 1.3.0 - 2026-12-06

- The Decky panel can install and repair the complete audio stack from the
  release ZIP: presets, LSP LV2 bundle, user units, DSP chain and the Plasma
  applet. A clean Decky install no longer needs a terminal.
- The units use `%h` instead of `/home/deck`, so the stack works for any
  username on SteamOS, Bazzite and CachyOS.
- The panel shows a Setup section with install/repair progress and a log.
- The panel handles the Bazzite/CachyOS system filter-chain conflict with
  `pkexec` and leaves a clear message if it cannot.
- `install.sh` remains available for CLI-only setups.

## 1.2.0

- Distro-aware fixes, leveler toggle, CachyOS/Bazzite support.
