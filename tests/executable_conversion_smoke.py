"""Convert an intact published mod, then exercise the real original and generated server JARs."""

from argparse import ArgumentParser
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import os
import shlex
import shutil
import subprocess
from threading import Thread
import time
from zipfile import ZipFile

from legacy_recipe_fixture import prepare, legacy_command, run_server
from recipe_conversion_smoke import FIXTURES, compile_probe, notice
from updater_sample import fingerprints, run
from test_recipe_conversion import RecipeClass

from mcmodup.audit import ModMetadata
from mcmodup.port import _metadata
from mcmodup.classfiles import class_entries, read_class
from mcmodup.executable_conversion import PROVENANCE
from mcmodup.inputs import InputError
from mcmodup.native_pack import inventory, plan, stage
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


def reject_removed_java_member(root: Path, target: Path) -> None:
    """Valid historical bytecode with a Java 8 member removed before the target JDK."""
    source, output = root / "removed-member", root / "no-removed-member-output"
    label = "mods/RemovedJvmApi.jar"
    archive = source / label
    archive.parent.mkdir(parents=True)
    fixture = RecipeClass("RemovedJvmApi", source_version=VERSION)
    fixture.opcode(0x03)  # iconst_0
    fixture.call(0xB8, "java/lang/System", "runFinalizersOnExit", "(Z)V")
    fixture.init(VERSION)
    with ZipFile(archive, "w") as jar:
        jar.writestr(f"{fixture.name}.class", fixture.bytes())
    update = plan(inventory(source, target, original_only=True, allow_executable_preview=True), [label], output_pack=True)
    assert update.report["ready"], update.report["problems"]  # declaration is allowed, actual target linkage is not
    before = fingerprints(source, target)
    try:
        stage(update, output)
    except InputError as error:
        assert "Linked bytecode ABI check" in str(error) and "member missing on target java/lang/System#runFinalizersOnExit(Z)V" in str(error), str(error)
    else:
        raise AssertionError("Staged a removed Java API")
    assert not output.exists() and fingerprints(source, target) == before
    notice("Target ABI negative", "A Java 8 member removed in Java 21 is rejected before writing any output.")


def stage_original(root: Path, name: str, mod_id: str) -> tuple[Path, dict]:
    source, target, staged = root / "source", root / "target", root / "staged"
    label = f"mods/{name}"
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
    assert artifact["action"] == "convert" and artifact["from"] == f"convert/{label}" and set(artifact["ids"]) == {mod_id}
    output = staged / artifact["file"]
    assert list((staged / "mods").iterdir()) == [output] and file_digest(output) == artifact["sha256"]
    assert artifact["conversion"]["source_sha256"] == before[source / label]
    assert artifact["conversion"]["verification"] == "offline-target-abi"
    assert not (staged / "config").exists() and not (staged / "eula.txt").exists()
    with ZipFile(source / label) as old, ZipFile(output) as new:
        original_classes = class_entries(old.namelist())
        assert len(original_classes) > 1 and set(artifact["conversion"]["original_classes"]) == set(original_classes)
        assert set(original_classes) <= class_entries(new.namelist()).keys()
        assert json.loads(new.read(PROVENANCE)) == artifact["conversion"]
        for owner, entry in original_classes.items():
            before_class, after_class = read_class(old.read(entry)), read_class(new.read(entry))
            assert before_class.owner == after_class.owner == owner
            assert len(before_class.members) == len(after_class.members), owner
    assert fingerprints(source, target) == before
    notice("Executable original converted", f"{mod_id}: {len(original_classes)} original classes relinked. SHA-256 {artifact['sha256']}.")
    return staged, report


def idle_shutdown(instance: Path, command: list[str], *, old: bool) -> str:
    (instance / "config").mkdir(exist_ok=True)
    # Invalid zero tests the original mod's lower clamp and its config rewrite.
    (instance / CONFIG).write_text("shutdownTimeInMinutes=0\nshutdownOnLaunch=true\n", encoding="utf-8")
    (instance / "eula.txt").write_text("eula=true\n", encoding="utf-8")
    level = "FLAT" if old else "minecraft:flat"
    (instance / "server.properties").write_text(f"server-ip=127.0.0.1\nserver-port=0\nonline-mode=false\nlevel-type={level}\n"
                                                "generate-structures=false\nview-distance=3\nsimulation-distance=3\n", encoding="utf-8")
    # No test-probe mod and no external stop command: the relinked code must actually stop the server.
    recent = deque(maxlen=120)
    armed, shutdown = {}, {}
    with subprocess.Popen(command, cwd=instance, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, errors="replace") as process:
        def observe() -> None:
            for line in process.stdout:
                recent.append(line)
                if "[SSS] Server empty - Server will shutdown in 1 minute(s)!" in line:
                    armed.setdefault("time", time.monotonic())
                if "[SSS] Server empty - Server shutting down." in line:
                    shutdown.setdefault("time", time.monotonic())

        reader = Thread(target=observe, daemon=True)
        reader.start()
        try:
            result = process.wait(timeout=140)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            result = -1
        reader.join(timeout=5)
    output = "".join(recent)
    assert result == 0 and "Done (" in output and "Stopping server" in output, output[-4500:]
    assert "[SSS] Shutdown time: 1 minute(s), shutdown on launch: true" in output, output[-4500:]
    assert armed and shutdown, output[-4500:]
    elapsed = shutdown["time"] - armed["time"]
    assert 58 <= elapsed <= 80 and "shutdownTimeInMinutes=1" in (instance / CONFIG).read_text(), elapsed
    return f"Zero clamped to one minute; the original logic stopped the server {elapsed:.1f}s after arming the countdown."


def player_events(instance: Path, command: list[str], scratch: Path, runtime: dict | None = None) -> str:
    old = runtime is None
    (instance / CONFIG).write_text("shutdownTimeInMinutes=1\nshutdownOnLaunch=false\n", encoding="utf-8")
    metadata = _metadata(ModMetadata(""), "mcmodup_exec_check", "Executable conversion test probe", "1.0.0", "Unlicense")
    fixture = FIXTURES / ("LegacyExecutableSmoke.java" if old else "ModernExecutableSmoke.java")
    jars = [instance / "forge.jar"] if old else [instance / row["file"] for row in runtime["files"] if row["file"].endswith(".jar")]
    jars.sort(key=lambda path: (not path.name.endswith("-server.jar"), path.name))
    probe = compile_probe(fixture, scratch, jars, legacy=old, metadata=metadata)
    installed = instance / "mods" / probe.name
    shutil.copyfile(probe, installed)
    log = []
    try:
        run_server(instance, command, legacy=old, transcript=log,
                   success_marker="MCMODUP_EXEC_EVENT_PASS", failure_marker="MCMODUP_EXEC_EVENT_FAIL")
    finally:
        installed.unlink()
    assert any("[SSS] Shutdown time: 1 minute(s), shutdown on launch: false" in row for row in log), "original did not read false config"
    observed = []
    for row in log:
        if "MCMODUP_EXEC_STEP " in row:
            observed.append(row.partition("MCMODUP_EXEC_STEP ")[2].strip())
        elif "[SSS] Server empty - Server will shutdown in 1 minute(s)!" in row:
            observed.append("armed")
        elif "[SSS] Player joined - Server shutdown cancelled." in row:
            observed.append("cancelled")
    assert observed == ["join_a", "join_b", "leave_a", "leave_last", "armed", "rejoin", "cancelled", "leave_again", "armed"], observed
    return "Launch countdown disabled; two joins and non-last logout did nothing, last logout armed, rejoin cancelled, and final logout rearmed."


def main(root: Path) -> None:
    modern, report = stage_original(root, ORIGINAL, MOD_ID)
    evidence = report["files"][0]["conversion"]
    assert len(evidence["lifecycle_handlers"]) == 3 and len(evidence["event_subscribers"]) == 2
    no_unsupported_output(root, root / "target")
    reject_removed_java_member(root, root / "target")
    legacy = root / "legacy-instance"
    prepare(legacy, root / "source", VERSION)
    legacy_launch = legacy_command(VERSION, [])
    modern_launch = shlex.split(report["instance_runtime"]["launch"]["unix"])
    with ThreadPoolExecutor(max_workers=2) as pool:
        original = pool.submit(idle_shutdown, legacy, legacy_launch, old=True)
        converted = pool.submit(idle_shutdown, modern, modern_launch, old=False)
        for name, result in (("Original Forge", original), ("Generated NeoForge", converted)):
            notice(f"{name} idle shutdown matched", result.result())
        original = pool.submit(player_events, legacy, legacy_launch, root / "legacy-player-probe")
        converted = pool.submit(player_events, modern, modern_launch, root / "modern-player-probe", report["instance_runtime"])
        for name, result in (("Original Forge", original), ("Generated NeoForge", converted)):
            notice(f"{name} player event trace matched", result.result())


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
