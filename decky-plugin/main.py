"""Backend for the Ally Audio Decky plugin.

The panel can install and repair the whole PipeWire stack from the bundled
``stack/`` directory, so a clean Decky install needs no terminal. The runtime
itself stays in ``~/ally-dsp-fix``; the panel only controls it.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import stat
import subprocess
import time
from pathlib import Path
from typing import Any

import decky

HOME = Path(os.environ.get("DECKY_USER_HOME") or os.path.expanduser("~"))
FIX = HOME / "ally-dsp-fix"
DSP = FIX / "dsp.sh"
MIC = FIX / "mic.sh"
PLUGIN_DIR = Path(__file__).resolve().parent
STACK = PLUGIN_DIR / "stack"
if not (STACK / "bin" / "dsp.sh").is_file():
    # Development checkout: the stack lives one level above decky-plugin/.
    STACK = PLUGIN_DIR.parent
USER_UNITS = HOME / ".config/systemd/user"
PLASMOIDS = HOME / ".local/share/plasma/plasmoids"
CONFLICT = Path("/etc/pipewire/pipewire.conf.d/filter-chain.conf")

UNITS = (
    "ally-dsp.service",
    "ally-dsp-apply.service",
    "ally-dsp-apply.path",
    "ally-dsp-apply.timer",
    "ally-dsp-mic.service",
    "ally-dsp-streams.service",
)


def _run(cmd: list[str | Path], timeout: int = 90) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    env.setdefault("HOME", str(HOME))
    argv = [str(part) for part in cmd]
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env)
    except Exception as exc:  # noqa: BLE001
        return subprocess.CompletedProcess(argv, 1, "", str(exc))


def _kde_present() -> bool:
    """Whether Plasma is installed or running for this user."""
    if Path("/usr/bin/plasmashell").exists() or Path("/usr/bin/startplasma-wayland").exists():
        return True
    return _run(["pgrep", "-u", str(os.getuid()), "-x", "plasmashell"], timeout=5).returncode == 0


def _copy_tree(src: Path, dst: Path) -> None:
    if src.is_dir():
        shutil.copytree(src, dst, dirs_exist_ok=True)


def _copy_file(src: Path, dst: Path, executable: bool = False) -> None:
    if not src.is_file():
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    if executable:
        dst.chmod(dst.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


class Plugin:
    def __init__(self) -> None:
        self._setup_task: asyncio.Task[Any] | None = None
        self._setup_step = ""
        self._setup_log: list[str] = []
        self._setup_error = ""

    # ---- setup ---------------------------------------------------------

    def _log(self, message: str) -> None:
        self._setup_log.append(message)
        self._setup_log = self._setup_log[-12:]
        decky.logger.info("Ally Audio setup: %s", message)

    def _setup_snapshot(self, **extra: Any) -> dict[str, Any]:
        installed = DSP.is_file() and (FIX / "apply.sh").is_file()
        units_installed = all((USER_UNITS / unit).is_file() for unit in UNITS)
        active = _run(["systemctl", "--user", "is-active", "--quiet", "ally-dsp.service"]).returncode == 0
        return {
            "installed": installed,
            "units_installed": units_installed,
            "service_active": active,
            "stack_present": (STACK / "bin" / "dsp.sh").is_file(),
            "conflict": CONFLICT.exists(),
            "running": bool(self._setup_task and not self._setup_task.done()),
            "step": self._setup_step,
            "log": "\n".join(self._setup_log[-8:]),
            "error": self._setup_error,
            **extra,
        }

    async def get_setup_state(self) -> dict[str, Any]:
        return await asyncio.to_thread(self._setup_snapshot)

    async def install_stack(self) -> dict[str, Any]:
        if self._setup_task and not self._setup_task.done():
            return await self.get_setup_state()
        self._setup_step = "start"
        self._setup_log = []
        self._setup_error = ""
        self._setup_task = asyncio.create_task(self._install_stack_task())
        return await self.get_setup_state()

    async def _install_stack_task(self) -> None:
        try:
            await asyncio.to_thread(self._install_stack_sync)
            self._setup_step = "done"
        except Exception as exc:  # noqa: BLE001
            self._setup_error = str(exc)
            self._setup_step = "error"
            decky.logger.exception("Ally Audio stack install failed")

    def _install_stack_sync(self) -> None:
        if not (STACK / "bin" / "dsp.sh").is_file():
            raise RuntimeError("bundled audio stack is missing from the plugin ZIP")
        self._setup_step = "copy"
        self._log("copying the audio stack")
        FIX.mkdir(parents=True, exist_ok=True)
        for name in ("presets", "lv2"):
            _copy_tree(STACK / name, FIX / name)
        for path in sorted((STACK / "bin").iterdir()):
            if path.is_file():
                _copy_file(path, FIX / path.name, executable=True)
        _copy_file(STACK / "fix-distro.sh", FIX / "fix-distro.sh", executable=True)
        for name in ("preset.state", "leveler.state"):
            target = FIX / name
            if not target.exists():
                target.write_text("movie/balanced\n" if name == "preset.state" else "on\n", encoding="utf-8")

        self._setup_step = "units"
        self._log("installing the user units")
        USER_UNITS.mkdir(parents=True, exist_ok=True)
        for unit in UNITS:
            _copy_file(STACK / "units" / unit, USER_UNITS / unit)
        _run(["systemctl", "--user", "daemon-reload"], timeout=30)
        result = _run(["systemctl", "--user", "enable", "--now", *UNITS], timeout=120)
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "systemctl --user enable failed")

        self._setup_step = "apply"
        self._log("starting the DSP chain")
        _run([FIX / "apply.sh"], timeout=180)

        applet = STACK / "plasma" / "org.deck.allydsp"
        if applet.is_dir() and _kde_present():
            self._setup_step = "applet"
            self._log("installing the Plasma applet")
            _copy_tree(applet, PLASMOIDS / "org.deck.allydsp")
        elif applet.is_dir():
            self._log("KDE Plasma not detected; skipping the Plasma applet")

        if CONFLICT.exists():
            self._setup_step = "conflict"
            self._log("disabling the distro filter-chain")
            backup = Path(str(CONFLICT) + ".disabled-by-ally-audio")
            result = _run(["pkexec", "mv", CONFLICT, backup], timeout=120)
            if result.returncode == 0:
                _run(
                    ["systemctl", "--user", "restart", "pipewire.service", "wireplumber.service", "pipewire-pulse.service"],
                    timeout=60,
                )
            else:
                self._setup_log.append(
                    "The system filter-chain could not be disabled automatically; "
                    "on Bazzite/CachyOS run fix-distro.sh with root once."
                )
        self._setup_step = "done"
        self._log("setup finished")

    # ---- runtime controls ---------------------------------------------

    async def get_state(self) -> dict[str, Any]:
        if not DSP.is_file():
            return {"enabled": False, "active": 0, "preset": "", "mic": "off", "leveler": "on", "lang": "en"}
        out = await asyncio.to_thread(_run, [DSP, "json"])
        try:
            return json.loads(out.stdout.strip())
        except Exception:  # noqa: BLE001
            return {"enabled": False, "active": 0, "preset": "", "mic": "off", "leveler": "on", "lang": "en"}

    async def set_enabled(self, enabled: bool) -> dict[str, Any]:
        if DSP.is_file():
            await asyncio.to_thread(_run, [DSP, "on" if enabled else "off"])
        return await self.get_state()

    async def set_preset(self, profile: str, voicing: str) -> dict[str, Any]:
        if DSP.is_file():
            await asyncio.to_thread(_run, [DSP, "preset", str(profile), str(voicing)])
        return await self.get_state()

    async def set_mic(self, enabled: bool) -> dict[str, Any]:
        if MIC.is_file():
            await asyncio.to_thread(_run, [MIC, "on" if enabled else "off"])
        return await self.get_state()

    async def set_leveler(self, enabled: bool) -> dict[str, Any]:
        if DSP.is_file():
            await asyncio.to_thread(_run, [DSP, "leveler", "on" if enabled else "off"])
        return await self.get_state()

    async def _main(self) -> None:
        decky.logger.info("Ally Audio backend started")

    async def _unload(self) -> None:
        if self._setup_task and not self._setup_task.done():
            self._setup_task.cancel()

    async def _unmount(self) -> None:
        pass
