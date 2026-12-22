"""Independent differential observations for an AI-generated candidate, not self-authored tests."""

from collections import defaultdict
from collections.abc import Sequence
from contextlib import nullcontext
import os
from pathlib import Path
import signal
import subprocess
import tempfile

from . import MINECRAFT_VERSION, NEOFORGE_VERSION
from .decompile import _env
from .inputs import InputError, open_input
from .rewrite_ai import FEATURE_ID, object_from_json
from .rewrite_assets import MAX_ASSET, encoded, safe_path, sha
from .source_ports import SHA256, digest


TRACE_LIMIT = 1024 * 1024


def run(args: list[str], cwd: Path, log: Path, timeout: int, *, stdout: Path | None = None) -> int:
    """Run a fixed build command or a user-selected, trusted runner. Never pass model credentials."""
    with log.open("wb") as errors, (stdout.open("wb") if stdout else nullcontext(errors)) as out:
        with subprocess.Popen(args, cwd=cwd, env=_env(), stdin=subprocess.DEVNULL, stdout=out,
                              stderr=errors if stdout else subprocess.STDOUT, start_new_session=os.name != "nt") as child:
            try:
                return child.wait(timeout)
            except BaseException as exc:
                if os.name == "nt":
                    child.kill()
                else:
                    try:
                        os.killpg(child.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                child.wait()
                if isinstance(exc, subprocess.TimeoutExpired):
                    raise InputError(f"Local build or observation runner timed out after {timeout} seconds") from exc
                raise


def tail(path: Path, limit: int = 14_000) -> str:
    with path.open("rb") as stream:
        stream.seek(max(0, path.stat().st_size - limit))
        return stream.read().decode("utf-8", errors="replace").strip()


def validate_trace(data: dict, stage: str, version: str, checksum: str) -> dict:
    if data.keys() != {"schema_version", "jar_sha256", "environment", "observations"} or type(data["schema_version"]) is not int or data["schema_version"] != 1:
        raise InputError("Expected a version-1 rewrite observation object")
    env, cases = data["environment"], data["observations"]
    if data["jar_sha256"] != checksum:
        raise InputError(f"{stage} observations are not tied to the requested archive SHA-256")
    loader = "forge" if stage == "original" else "neoforge"
    if (not isinstance(env, dict) or env.keys() != {"minecraft", "loader", "loader_version"} or
            env["minecraft"] != version or env["loader"] != loader or not isinstance(env["loader_version"], str) or
            not env["loader_version"].strip() or len(env["loader_version"]) > 80 or
            (stage == "target" and env["loader_version"] != NEOFORGE_VERSION)):
        raise InputError(f"{stage} runner did not report the requested Minecraft/loader version")
    if not isinstance(cases, dict) or not 1 <= len(cases) <= 2_000:
        raise InputError("An observation runner must measure 1–2000 named cases")
    claimed_resources = {}
    for name, row in cases.items():
        if (not FEATURE_ID.fullmatch(name) or not isinstance(row, dict) or
                row.keys() not in ({"side", "value"}, {"side", "value", "resources"}) or row["side"] not in ("server", "client")):
            raise InputError(f"Invalid observation {name!r}; specify side and one stable JSON value")
        try:
            valid = len(encoded(row["value"])) <= 32 * 1024
        except (ValueError, RecursionError) as exc:
            raise InputError(f"Invalid observation value for {name!r}") from exc
        if not valid:
            raise InputError(f"Observation value for {name!r} is too large")
        paths = row.get("resources", {})
        if (not isinstance(paths, dict) or len(paths) > 256 or
                any(not safe_path(path) or not isinstance(hash_, str) or not SHA256.fullmatch(hash_) for path, hash_ in paths.items()) or
                any(claimed_resources.get(path, hash_) != hash_ for path, hash_ in paths.items())):
            raise InputError(f"Invalid or inconsistent resource hashes in observation {name!r}")
        claimed_resources.update(paths)
    return data


def check_resource_hashes(trace: dict, artifact: Path) -> None:
    # The trusted observer establishes *use*. Here we only corroborate that
    # the bytes it resolved came from a member of the exact tested archive.
    paths = {path: hash_ for row in trace["observations"].values() for path, hash_ in row.get("resources", {}).items()}
    if not paths:
        return
    with open_input(artifact) as archive:
        if archive.warnings:
            raise InputError("Cannot corroborate resource observations against an unsafe archive")
        for path, hash_ in paths.items():
            if path not in archive.files or sha(archive.read(path, MAX_ASSET)) != hash_:
                raise InputError(f"Observed resource {path!r} did not match bytes in the tested archive")


def observe(runner: Path, stage: str, artifact: Path, source_version: str, timeout: int) -> dict:
    checksum = digest(artifact)
    version = source_version if stage == "original" else MINECRAFT_VERSION
    # The operator's trusted runner is responsible for launching untrusted jars in isolated test environments.
    with tempfile.TemporaryDirectory(prefix="mcmodup-oracle-") as scratch:
        directory = Path(scratch)
        out, log = directory / "observations.json", directory / "runner.log"
        code = run([str(runner), stage, str(artifact), version], directory, log, timeout, stdout=out)
        if code:
            raise InputError(f"{stage} observation runner failed (exit {code}):\n{tail(log, 2400)}")
        if out.stat().st_size > TRACE_LIMIT:
            raise InputError("Observation runner exceeded the 1 MiB JSON size limit")
        trace = validate_trace(object_from_json(out.read_bytes()), stage, version, checksum)
    if digest(artifact) != checksum:
        raise InputError(f"{stage} runner modified its input JAR")
    check_resource_hashes(trace, artifact)
    return trace


def compare(baseline: dict, actual: dict, assets: Sequence[dict] = ()) -> dict:
    source, target = baseline["observations"], actual["observations"]
    missing, unexpected = sorted(source.keys() - target.keys()), sorted(target.keys() - source.keys())
    matched, changed, resource_changes = [], [], []
    asset_matches = defaultdict(list)
    originals = {row["original"]: row for row in assets if row["mode"] != "notice"}
    for key in sorted(source.keys() & target.keys()):
        old, new = source[key], target[key]
        old_resources = old.get("resources", {})
        expected = {}
        for path, hash_ in old_resources.items():
            asset = originals.get(path)
            if asset and asset["runtime_path"] and asset["sha256"] == hash_:
                expected[asset["runtime_path"]] = asset["runtime_sha256"]
        resources_equal = len(expected) == len(old_resources) and expected == new.get("resources", {})
        # Python equates True and 1; JSON observations must not.
        if resources_equal and old["side"] == new["side"] and encoded(old["value"]) == encoded(new["value"]):
            matched.append(key)
            for path in old_resources:
                asset_matches[path].append(key)
        else:
            changed.append(key)
            if not resources_equal:
                resource_changes.append(key)
    return {"matched": matched, "missing": missing, "unexpected": unexpected, "changed": changed,
            "equal": not (missing or unexpected or changed), "resource_changes": resource_changes,
            "matched_assets": dict(sorted(asset_matches.items())), "matched_sides": sorted({source[id_]["side"] for id_ in matched})}
