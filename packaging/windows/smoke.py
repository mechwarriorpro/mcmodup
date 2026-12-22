"""Install on Windows, exercise the installed application, then uninstall it."""

from argparse import ArgumentParser
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import traceback
from urllib.request import urlopen

from build import REPO, version

sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tests"))
from test_native_pack import legacy, native, setup_platform


def isolated_env() -> dict[str, str]:
    # The CLI and GUI must not depend on a Python installation on PATH or on
    # modules left in the checkout, even when invoked by a Python smoke driver.
    env = {key.upper(): value for key, value in os.environ.items() if not key.upper().startswith("PYTHON")}
    windows = Path(env["SYSTEMROOT"])
    env["PATH"] = os.pathsep.join((str(windows / "System32"), str(windows)))
    return env


def run(executable: Path, root: Path, *args: str | Path) -> str:
    result = subprocess.run([str(executable), *map(str, args)], cwd=root, env=isolated_env(),
                            capture_output=True, encoding="utf-8", errors="replace", timeout=35)
    assert result.returncode == 0, result.stdout + "\n" + result.stderr
    return result.stdout


def setup_command(program: Path, log: Path, *args: str) -> None:
    result = subprocess.run([str(program), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/LOG={log}", *args],
                            cwd=log.parent, env=isolated_env(), timeout=120)
    if result.returncode:
        details = log.read_text(encoding="utf-8", errors="replace")[-2800:] if log.exists() else "No installer log"
        raise AssertionError(f"{program.name} exited {result.returncode}\n{details}")


def check_workbench(executable: Path, root: Path) -> None:
    source, target, dest = (root / name for name in ("Original pack", "NeoForge pack", "Staged pack"))
    setup_platform(source, "1.7.10")
    setup_platform(target)
    legacy(source, "mods/Example.jar", "example")
    provider = native(target, "mods/Example-1.21.1.jar", "example")
    log = root / "workbench.log"
    with log.open("wb") as output:
        process = subprocess.Popen([str(executable), "pack-ui", str(source), "--target", str(target),
                                    "--output-pack", str(dest), "--port", "0"], cwd=root,
                                   env=isolated_env(), stdout=output, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline:
                text = log.read_text(encoding="utf-8", errors="replace")
                if match := re.search(r"http://127\.0\.0\.1:\d+/", text):
                    break
                if process.poll() is not None:
                    raise AssertionError(text)
                time.sleep(0.2)
            else:
                raise AssertionError(f"Installed workbench did not start: {text}")
            url = match.group()
            with urlopen(url, timeout=5) as response:
                assert b"/app.js" in response.read()
            with urlopen(url + "app.js", timeout=5) as response:
                assert len(response.read()) > 1000
            with urlopen(url + "api/catalog", timeout=5) as response:
                catalog = json.load(response)
            assert catalog["can_stage"] and any(row["id"] == "mods/Example.jar" for row in catalog["rows"]), catalog
        finally:
            process.kill()
            process.wait(timeout=10)
    report = json.loads(run(executable, root, "update-pack", source, "--target", target, "--mod", "mods/Example.jar",
                            "--output-pack", dest, "--json"))
    assert report["ready"] and report["staged"], report
    assert (dest / "mods" / provider.name).read_bytes() == provider.read_bytes()


def check_desktop(executable: Path, root: Path) -> None:
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user.FindWindowW.restype = wintypes.HWND
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    process = subprocess.Popen([str(executable)], cwd=root, env=isolated_env())
    try:
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            window = user.FindWindowW(None, "MCModUp")
            if window:
                owner = wintypes.DWORD()
                user.GetWindowThreadProcessId(window, ctypes.byref(owner))
                if owner.value == process.pid:
                    assert user.PostMessageW(window, 0x0010, 0, 0), "Unable to close the installed MCModUp window"
                    assert process.wait(timeout=12) == 0
                    return
            if process.poll() is not None:
                raise AssertionError(f"Desktop did not open (exit {process.returncode})")
            time.sleep(0.2)
        raise AssertionError("Timed out waiting for the installed MCModUp window")
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)


def check(installer: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="mcmodup installer smoke ") as scratch:
        root = Path(scratch)
        install = root / "MCModUp Test App"
        setup_command(installer, root / "install.log", "/SP-", f"/DIR={install}")
        cli = install / "mcmodup.exe"
        desk = install / "MCModUp-Desktop.exe"
        assert (install / "Notices/Python.txt").is_file() and desk.is_file() and cli.is_file()
        group = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/MCModUp"
        shortcut = group / "MCModUp.lnk"
        assert shortcut.is_file(), shortcut
        assert run(cli, root, "--version").strip() == f"MCModUp {version()}"
        help_text = run(cli, root, "--help")
        assert "rewrite-mod" in help_text and "rewrite-pack" in help_text and "pack-ui" in help_text
        out = root / "Generated workspace"
        run(cli, root, "port", REPO / "examples" / "retro-ruby", "--plain-item", "ruby", "-o", out)
        wrapper = Path("gradle/wrapper/gradle-wrapper.jar")
        assert (out / wrapper).read_bytes() == (REPO / "mcmodup" / "templates" / wrapper).read_bytes()
        assert (out / "gradlew.bat").is_file()
        check_workbench(cli, root)
        check_desktop(desk, root)
        uninstaller, = install.glob("unins*.exe")
        setup_command(uninstaller, root / "uninstall.log")
        assert not cli.exists() and not desk.exists() and not shortcut.exists()
        assert (out / wrapper).is_file(), "Uninstall must leave generated workspaces alone"
    print("Windows x64 setup, installed CLI and desktop, local workbench, staging, and uninstall passed.", flush=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("installer", type=Path)
    try:
        check(parser.parse_args().installer.resolve())
    except Exception:
        if os.environ.get("GITHUB_ACTIONS") == "true":
            detail = traceback.format_exc()[-3500:].replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
            print(f"::error title=Windows installer smoke test::{detail}", flush=True)
        raise
