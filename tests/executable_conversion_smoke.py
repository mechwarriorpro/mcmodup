"""Convert an intact published mod, then exercise the real original and generated server JARs."""

from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import os
import shlex
import subprocess
import time
from zipfile import ZipFile

from legacy_recipe_fixture import prepare, legacy_command
from recipe_conversion_smoke import notice
from updater_sample import fingerprints, run

from mcmodup.classfiles import class_entries, read_class
from mcmodup.executable_conversion import PROVENANCE
from mcmodup.runtime import file_digest


ORIGINAL = "sleepingserverstoppermod-forge-4.1.0+1.7.10.jar"
MOD_ID = "sleepingserverstoppermod"
VERSION = "1.7.10"
CONFIG = f"config/{MOD_ID}.properties"
MINECHEM = (("1.6.4", "Minechem-1.6.4-5.0.5.FINAL.jar"), ("1.7.10", "Minechem-1.7.10-5.0.5.394.jar"))


def no_unsupported_output(root: Path, target: Path) -> None:
    legacy = root / "unsupported"
    out = root / "unsupported-new-pack"
    labels = [f"mods/{version}/{name}" for version, name in MINECHEM]
    for selection in ([labels[0]], [labels[1]], labels):
        options = [part for label in selection for part in ("--mod", label)]
        code, report = run("update-pack", legacy, "--target", target, "--original-only", "--allow-executable-preview",
                           "--output-pack", out, *options)
        assert code == 1 and not report["ready"] and not out.exists() and not report["files"], report
        assert all(any(f"{label!r}: executable preview blocked:" in problem for problem in report["problems"])
                   for label in selection), report["problems"]
        for label in selection:
            assert report["legacy_archive_sha256"][label] == file_digest(legacy / label)
        notice(f"No Minechem output ({len(selection)} original(s))", " ".join(report["problems"])[:1200])


def convert(root: Path) -> tuple[Path, dict]:
    source, target, staged = root / "source", root / "target", root / "staged"
    label = f"mods/{ORIGINAL}"
    assert list((source / "mods").iterdir()) == [source / label] and not list((target / "mods").iterdir())
    args = ("update-pack", source, "--target", target, "--original-only", "--mod", label, "--output-pack", staged)
    before = fingerprints(source, target)
    code, blocked = run(*args, "--allow-recipe-preview")
    assert code == 1 and not blocked["ready"] and not staged.exists(), blocked
    code, report = run(*args, "--allow-executable-preview")
    assert code == 0 and report["staged"] and report["ready"], report
    assert report["original_only"] and report["mode"] == "automatic-executable-preview", report
    assert not (report["native_builds"] or report["connector_required"] or report["parity_verified"] or report["gameplay_verified"]), report
    artifact, = report["files"]
    assert artifact["action"] == "convert" and artifact["from"] == f"convert/{label}" and set(artifact["ids"]) == {MOD_ID}
    output = staged / artifact["file"]
    assert list((staged / "mods").iterdir()) == [output] and file_digest(output) == artifact["sha256"]
    assert artifact["conversion"]["source_sha256"] == before[source / label]
    assert not (staged / CONFIG).exists() and not (staged / "eula.txt").exists()
    with ZipFile(source / label) as old, ZipFile(output) as new:
        original_classes = class_entries(old.namelist())
        assert len(original_classes) > 1 and set(artifact["conversion"]["original_classes"]) == set(original_classes)
        assert set(original_classes) <= class_entries(new.namelist()).keys()
        assert json.loads(new.read(PROVENANCE)) == artifact["conversion"]
        for owner, entry in original_classes.items():
            before_class, after_class = read_class(old.read(entry)), read_class(new.read(entry))
            assert before_class.owner == after_class.owner == owner
            assert len(before_class.members) == len(after_class.members), owner
        assert len(artifact["conversion"]["lifecycle_handlers"]) == 3
        assert len(artifact["conversion"]["event_subscribers"]) == 2
    assert fingerprints(source, target) == before
    notice("Executable original converted", f"{len(original_classes)} original classes relinked. SHA-256 {artifact['sha256']}.")
    no_unsupported_output(root, target)
    return staged, report


def idle_shutdown(instance: Path, command: list[str], *, old: bool) -> str:
    (instance / "config").mkdir(exist_ok=True)
    # Invalid zero tests the original mod's lower clamp and its config rewrite.
    (instance / CONFIG).write_text("shutdownTimeInMinutes=0\nshutdownOnLaunch=true\n", encoding="utf-8")
    (instance / "eula.txt").write_text("eula=true\n", encoding="utf-8")
    level = "FLAT" if old else "minecraft:flat"
    (instance / "server.properties").write_text(f"server-ip=127.0.0.1\nserver-port=0\nonline-mode=false\nlevel-type={level}\n"
                                                "generate-structures=false\nview-distance=3\nsimulation-distance=3\n", encoding="utf-8")
    start = time.monotonic()
    # No test-probe mod and no external stop command: the relinked code must actually stop the server.
    result = subprocess.run(command, cwd=instance, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, errors="replace", timeout=140)
    elapsed = time.monotonic() - start
    output = result.stdout
    assert result.returncode == 0 and "Done (" in output, output[-4500:]
    expected = ("[SSS] Shutdown time: 1 minute(s), shutdown on launch: true",
                "[SSS] Server empty - Server will shutdown in 1 minute(s)!",
                "[SSS] Server empty - Server shutting down.", "Stopping server")
    positions = [output.find(marker) for marker in expected]
    assert positions == sorted(set(positions)) and positions[0] >= 0, output[-4500:]
    assert elapsed >= 59 and "shutdownTimeInMinutes=1" in (instance / CONFIG).read_text(), elapsed
    return f"Settings clamped zero to one minute, countdown armed, and the server shut down cleanly on its own ({elapsed:.0f}s from launch)."


def main(root: Path) -> None:
    modern, report = convert(root)
    legacy = root / "legacy-instance"
    prepare(legacy, root / "source", VERSION)
    with ThreadPoolExecutor(max_workers=2) as pool:
        original = pool.submit(idle_shutdown, legacy, legacy_command(VERSION, []), old=True)
        converted = pool.submit(idle_shutdown, modern, shlex.split(report["instance_runtime"]["launch"]["unix"]), old=False)
        for name, result in (("Original Forge", original), ("Generated NeoForge", converted)):
            notice(f"{name} idle shutdown matched", result.result())


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("scratch", type=Path)
    try:
        main(parser.parse_args().scratch.resolve())
    except Exception as exc:
        if os.environ.get("GITHUB_ACTIONS") == "true":
            message = f"{type(exc).__name__}: {exc}"[-3500:].replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
            print(f"::error title=Executable conversion check failed::{message}", flush=True)
        raise
