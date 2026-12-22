"""Compare real combat calls with a published original and its automatically relinked JAR."""

from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import shlex
import shutil

from executable_conversion_smoke import VERSION, stage_original
from legacy_recipe_fixture import prepare, legacy_command, run_server
from recipe_conversion_smoke import FIXTURES, compile_probe, notice

from mcmodup.audit import ModMetadata
from mcmodup.port import _metadata
from mcmodup.runtime import file_digest


ARTIFACT = "FriendlyFire-1.7.10-1.0.0.jar"
SHA256 = "a96a0040c72450bad239618f9cb5308742b803816498273c52722cd4a5274199"
MOD_ID = "friendlyfire"
CONFIG = Path("config/friendlyfire.cfg")
CASES = {"owner_pet", "stranger_pet", "adult", "baby", "baby_no_attacker", "sneaking_owner_pet", "sneaking_baby",
         "cooldown_first", "cooldown_same_strength", "cooldown_extra_damage"}


def install_probe(instance: Path, scratch: Path, runtime: dict | None = None) -> None:
    old = runtime is None
    metadata = _metadata(ModMetadata(""), "mcmodup_exec_check", "Executable combat probe", "1.0.0", "Unlicense")
    source = FIXTURES / ("LegacyCombatExecutableSmoke.java" if old else "ModernCombatExecutableSmoke.java")
    jars = [instance / "forge.jar"] if old else [instance / row["file"] for row in runtime["files"] if row["file"].endswith(".jar")]
    jars.sort(key=lambda path: (not path.name.endswith("-server.jar"), path.name))
    shutil.copyfile(compile_probe(source, scratch, jars, legacy=old, metadata=metadata), instance / "mods/mcmodup-combat-check.jar")


def play(instance: Path, command: list[str], *, old: bool, pets: bool, babies: bool, default: bool) -> dict[str, tuple[float, str]]:
    cfg = instance / CONFIG
    cfg.parent.mkdir(exist_ok=True)
    if default:
        assert not cfg.exists()
    else:
        cfg.write_text(f"general {{\n    B:pets={str(pets).lower()}\n    B:babies={str(babies).lower()}\n}}\n", encoding="utf-8")
    transcript = []
    run_server(instance, command, legacy=old, transcript=transcript,
               success_marker="MCMODUP_COMBAT_EXEC_PASS", failure_marker="MCMODUP_COMBAT_EXEC_FAIL")
    observed = {}
    for line in transcript:
        if "MCMODUP_COMBAT_EXEC_CASE " in line:
            key, damage, accepted = line.partition("MCMODUP_COMBAT_EXEC_CASE ")[2].split()
            assert key not in observed
            observed[key] = (float(damage), accepted)
    assert observed.keys() == CASES, observed
    properties = dict(re.findall(r"^\s*B:(pets|babies)=(true|false)\s*$", cfg.read_text(encoding="utf-8"), flags=re.M))
    assert properties == {"pets": str(pets).lower(), "babies": str(babies).lower()}, properties
    return observed


def main(root: Path) -> None:
    assert file_digest(root / "source/mods" / ARTIFACT) == SHA256
    modern, report = stage_original(root, ARTIFACT, MOD_ID)
    evidence = report["files"][0]["conversion"]
    assert len(evidence["original_classes"]) == 2 and len(evidence["event_subscribers"]) == 1
    [client] = evidence["inactive_client_handlers"]
    assert "OnConfigChangedEvent" in client
    modern_jar = modern / report["files"][0]["file"]
    legacy = root / "legacy-instance"
    prepare(legacy, root / "source", VERSION)
    runtime = report["instance_runtime"]
    install_probe(legacy, root / "legacy-combat-probe")
    install_probe(modern, root / "modern-combat-probe", runtime)
    legacy_launch = legacy_command(VERSION, [])
    modern_launch = shlex.split(runtime["launch"]["unix"])
    matches = 0
    with ThreadPoolExecutor(max_workers=2) as pool:
        for label, pets, babies in (("default", True, False), ("both-enabled", True, True), ("pets-disabled", False, True)):
            original = pool.submit(play, legacy, legacy_launch, old=True, pets=pets, babies=babies, default=label == "default")
            converted = pool.submit(play, modern, modern_launch, old=False, pets=pets, babies=babies, default=label == "default")
            expected = dict.fromkeys(CASES, (2.0, "true"))
            expected["cooldown_same_strength"] = (0.0, "false")
            if pets:
                expected["owner_pet"] = expected["cooldown_first"] = (0.0, "true")
                if babies:
                    expected["baby"] = (0.0, "true")
            old, new = original.result(), converted.result()
            assert old == expected, (label, "Forge", old, expected)
            assert new == expected, (label, "NeoForge", new, expected)
            matches += len(expected)
    assert file_digest(modern_jar) == report["files"][0]["sha256"]
    notice("Combat health, hit acceptance and config outcomes matched",
           f"{matches} real damage calls per runtime including cooldown, under default, both-enabled and pets-disabled configurations.")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("scratch", type=Path)
    try:
        main(parser.parse_args().scratch.resolve())
    except Exception as exc:
        if os.environ.get("GITHUB_ACTIONS") == "true":
            message = f"{type(exc).__name__}: {exc}"[-3500:].replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
            print(f"::error title=Executable combat check failed::{message}", flush=True)
        raise
