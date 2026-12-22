"""Build a group of exact-original rewrites without publishing a partial pack."""

from collections import Counter
from dataclasses import replace
from pathlib import Path
import shutil
import tempfile

from . import MINECRAFT_VERSION, NEOFORGE_VERSION
from .api import ApiContext
from .inputs import InputError
from .pack import ModPack, open_pack
from .port_plan import exact_minecraft
from .rewrite import Options, REPORT, VERSION, _configuration, _native_identity, _rewrite, _trusted_runner
from .rewrite_ai import FEATURE_ID, Model, object_from_json
from .rewrite_assets import encoded
from .rewrite_verify import TRACE_LIMIT, run, tail
from .source_ports import digest, require_jdk


PACK_REPORT = "rewrite-pack-report.json"
MAX_SELECTION = 32


def _inventory(pack: ModPack, selections: list[str]) -> list[dict]:
    errors = {row["archive"]: row["error"] for row in pack.errors}
    names = [item if item in errors else pack.select(item).archive for item in selections] if selections else sorted(pack.mods.keys() | errors.keys())
    if not 1 <= len(names) <= MAX_SELECTION or len(names) != len(set(names)):
        raise InputError(f"Select 1–{MAX_SELECTION} distinct original archives for a pack rewrite")
    rows = []
    for name in names:
        row = {"archive": name, "sha256": None, "source_minecraft": None, "native_id": None, "status": "blocked", "project": None}
        rows.append(row)
        if name in errors:
            row["problem"] = errors[name]
            continue
        mod = pack.mods[name]
        try:
            row["sha256"] = digest(mod.path)
            row["source_minecraft"] = exact_minecraft(pack, mod)
            _, row["native_id"] = _native_identity(mod, None)
        except (InputError, OSError) as exc:
            row["problem"] = str(exc)
            continue
        row["status"] = "planned"
    counts = Counter(row["native_id"] for row in rows if row["status"] == "planned")
    digests = Counter(row["sha256"] for row in rows if row["sha256"])
    for row in rows:
        if row["sha256"] and digests[row["sha256"]] > 1:
            row.update(status="blocked", problem="The same original bytes were selected more than once")
        if row["status"] == "planned" and counts[row["native_id"]] > 1:
            profile = row["source_minecraft"].replace(".", "_")
            suffix = f"_mc{profile}_{row['sha256'][:10]}"
            row["native_id"] = row["native_id"][:63 - len(suffix)] + suffix
    collisions = Counter(row["native_id"] for row in rows if row["status"] == "planned")
    for row in rows:
        if row["status"] == "planned" and collisions[row["native_id"]] > 1:
            row.update(status="blocked", problem="Selected originals still collide after assigning native namespaces")
    return rows


def _check_files(mods: Path, files: dict[str, str]) -> None:
    if mods.resolve() != mods or {entry.name for entry in mods.iterdir()} != files.keys():
        raise InputError("Pack candidate directory does not contain exactly the approved output JARs")
    for filename, checksum in files.items():
        jar = mods / filename
        if jar.resolve() != jar or not jar.is_file() or digest(jar) != checksum:
            raise InputError(f"Pack candidate {filename!r} has changed")


def _validate_combined(data: dict, expected: dict[str, str]) -> dict:
    if (data.keys() != {"schema_version", "minecraft", "neoforge", "instances"} or
            type(data["schema_version"]) is not int or data["schema_version"] != 1 or
            data["minecraft"] != MINECRAFT_VERSION or data["neoforge"] != NEOFORGE_VERSION):
        raise InputError("Pack observer must report schema 1 and the exact Minecraft/NeoForge target")
    instances = data["instances"]
    if not isinstance(instances, dict) or instances.keys() != {"client", "server"}:
        raise InputError("Pack observer must check the client and dedicated server separately")
    for side, record in instances.items():
        if not isinstance(record, dict) or record.keys() != {"loaded", "checks"} or record["loaded"] != expected:
            raise InputError(f"Combined {side} must load exactly the generated mod IDs and SHA-256 hashes")
        checks = record["checks"]
        if (not isinstance(checks, dict) or not 1 <= len(checks) <= 200 or
                any(not FEATURE_ID.fullmatch(name) or value is not True for name, value in checks.items())):
            raise InputError(f"Combined {side} checks are missing or did not all pass")
    return data


def _combine(runner: Path, mods: Path, expected: dict[str, str], work: Path, timeout: int) -> dict:
    scratch = work / "pack-observer"
    scratch.mkdir()
    stdout, stderr = scratch / "observations.json", scratch / "observer.log"
    if run([str(runner), str(mods), MINECRAFT_VERSION], scratch, stderr, timeout, stdout=stdout):
        raise InputError("Combined pack observation failed:\n" + tail(stderr, 2200))
    if stdout.stat().st_size > TRACE_LIMIT:
        raise InputError("Combined pack observer output exceeded the 1 MiB JSON limit")
    return _validate_combined(object_from_json(stdout.read_bytes()), expected)


def rewrite_pack(input_path: Path, options: Options, model: Model, selections: list[str], pack_oracle: Path | None = None) -> dict:
    if options.selection or options.separate_mod or options.mod_id:
        raise InputError("Select pack archives with the pack --mod option; native IDs are assigned from exact originals")
    out, runner = _configuration(options)
    combined = _trusted_runner(pack_oracle, "--pack-oracle")
    if not combined and not options.allow_preview:
        raise InputError("Supply --pack-oracle for combined client/server checks, or explicitly allow an unverified preview")
    with open_pack(input_path, ApiContext(profile=options.source_version)) as pack:
        if out.is_relative_to(pack.root):
            raise InputError("Rewrite output must be outside the original pack")
        if any(tool and (tool.is_relative_to(pack.root) or tool.is_relative_to(out)) for tool in (runner, combined)):
            raise InputError("Keep trusted runners separate from the original and generated archives")
        if pack.root.is_file() and pack.archive_warnings:
            raise InputError("Pack archive contains skipped paths and cannot be fully inventoried")
        rows = _inventory(pack, selections)
        java = require_jdk() if any(row["status"] == "planned" for row in rows) else ""
        runner_hash = digest(runner) if runner else None
        combined_hash = digest(combined) if combined else None
        with tempfile.TemporaryDirectory(prefix="mcmodup-ai-pack-") as scratch:
            work = Path(scratch)
            mods = work / "bundle" / "mods"
            mods.mkdir(parents=True)
            files, expected, details = {}, {}, []
            for index, row in enumerate(rows, 1):
                if row["status"] != "planned":
                    continue
                native_id = row["native_id"]
                case = work / f"mod-{index:02d}"
                case.mkdir()
                result = case / "result"
                try:
                    if runner and digest(runner) != runner_hash:
                        raise InputError("The independent observation runner changed since the pack rewrite inventory")
                    report = _rewrite(pack, pack.mods[row["archive"]], replace(options, mod_id=native_id), model, java,
                                      case, result, runner, expected_sha256=row["sha256"])
                    report_dir = f"candidates/{index:02d}-{native_id}"
                    row.update(report=f"{report_dir}/{REPORT}", unresolved_count=len(report["unresolved"]),
                               comparative_checks_matched=report["comparative_checks_matched"])
                    if (result / "project").is_dir():
                        row["project"] = f"{report_dir}/project"
                    details.append((row, result, report))
                    if not report["ready"]:
                        raise InputError("Candidate did not pass its individual rewrite checks")
                    name = f"{native_id}-{VERSION}.jar"
                    artifact = result / "mods" / name
                    checksum = digest(artifact)
                    if report["artifact"] != {"path": f"mods/{name}", "sha256": checksum}:
                        raise InputError("Candidate JAR changed before pack assembly")
                    shutil.copyfile(artifact, mods / name)
                    files[name] = expected[native_id] = checksum
                    row.update(status="candidate", candidate_sha256=checksum)
                except (InputError, OSError) as exc:
                    row.update(status="blocked", problem=str(exc))
            problems = [f"{row['archive']}: {row['problem']}" for row in rows if row["status"] == "blocked"]
            for row in rows:
                if row["sha256"]:
                    try:
                        if digest(pack.mods[row["archive"]].path) != row["sha256"]:
                            raise InputError("Original changed during the pack rewrite")
                    except (InputError, OSError) as exc:
                        problems.append(f"{row['archive']}: {exc}")
            combined_checks = None
            if not problems:
                try:
                    _check_files(mods, files)
                    if combined:
                        if digest(combined) != combined_hash:
                            raise InputError("Combined pack observation runner changed before verification")
                        trace = _combine(combined, mods, expected, work, options.timeout)
                        _check_files(mods, files)
                        if digest(combined) != combined_hash:
                            raise InputError("Combined pack observation runner changed during verification")
                        combined_checks = trace
                except (InputError, OSError) as exc:
                    problems.append(str(exc))
            ready = not problems
            report = {"schema_version": 1, "mode": "ai-native-rewrite-pack-preview", "input": str(pack.root),
                      "target": {"minecraft": MINECRAFT_VERSION, "neoforge": NEOFORGE_VERSION}, "originals": rows,
                      "candidate_count": len(expected), "staged_count": len(expected) if ready else 0,
                      "oracle_sha256": runner_hash, "pack_oracle_sha256": combined_hash, "combined_checks": combined_checks,
                      "ready": ready, "parity_verified": False, "problems": problems,
                      "unresolved": [] if combined_checks else ["No successful combined client/dedicated-server check"]}
            out.mkdir(parents=True, exist_ok=False)
            try:
                (out / ".gitignore").write_text("*\n!.gitignore\n", encoding="utf-8")
                if ready:
                    shutil.copytree(mods, out / "mods")
                    _check_files(out / "mods", files)
                for row, result, individual in details:
                    target = out / row["report"]
                    target.parent.mkdir(parents=True)
                    if row["project"]:
                        shutil.copytree(result / "project", out / row["project"])
                    if ready and row["status"] == "candidate":
                        row.update(status="staged", staged_path=individual["artifact"]["path"])
                    detail = individual | {"ready": False, "artifact": None, "individual_candidate_passed": individual["ready"],
                                           "pack_artifact": individual["artifact"] if ready else None}
                    target.write_bytes(encoded(detail))
                (out / PACK_REPORT).write_bytes(encoded(report))
            except BaseException:
                shutil.rmtree(out)
                raise
            return report
