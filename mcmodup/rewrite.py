"""Scan exact originals, ask a model for native code, and reconcile independent observations."""

from dataclasses import dataclass
import json
from pathlib import Path
import re
import shutil
import tempfile

from . import MINECRAFT_VERSION, NEOFORGE_VERSION
from .api import ApiContext
from .audit import ModMetadata
from .classfiles import CLASS_LIMIT, read_class
from .decompile import DecompileOptions, decompile_mod, decompile_original
from .inputs import InputError, open_input
from .mcp import McpConfig
from .pack import ModPack, PackMod, open_pack
from .port import MOD_ID, _build_gradle, _metadata, write_workspace
from .port_plan import exact_minecraft, plan_port, render_plan
from .rewrite_ai import ANALYZE, FEATURE_ID, IMPLEMENT, SIDES, Model, json_size, object_from_json
from .rewrite_assets import Assets, encoded, recover, resource_path, safe_path, sha
from .rewrite_verify import compare, observe, run, tail
from .source_ports import digest, require_jdk


PROVENANCE = "META-INF/mcmodup/ai-rewrite.json"
REPORT = "rewrite-report.json"
JAVA_PATH = re.compile(r"(?:[A-Za-z_][A-Za-z0-9_]*/)*[A-Za-z_$][A-Za-z0-9_$]*[.]java")
RESERVED = {"minecraft", "neoforge", "forge", "legacyconnector", "fml", "java"}
JAVA_KEYWORDS = frozenset("abstract assert boolean break byte case catch char class const continue default do double else enum "
                          "extends final finally float for goto if implements import instanceof int interface long native new "
                          "package private protected public return short static strictfp super switch synchronized this throw "
                          "throws transient try void volatile while true false null".split())
VERSION = "1.0.0-ai-preview"
MAX_FILES = 1_200
MAX_GENERATED = 4 * 1024 * 1024
MAX_GENERATION_TURNS = 24
SECTIONS = {"java", "resources", "asset_targets", "features"}


class ToolchainUnavailable(InputError):
    """A fixed build dependency failed to resolve; changing the mod cannot fix it."""


@dataclass(frozen=True)
class Options:
    output: Path
    vineflower: Path
    selection: str | None = None
    separate_mod: Path | None = None
    source_version: str | None = None
    mod_id: str | None = None
    mcp: Path | None = None
    specialsource: Path | None = None
    mcp_side: str = "client"
    oracle: Path | None = None
    allow_preview: bool = False
    context_chars: int = 120_000
    attempts: int = 3
    timeout: int = 600


def _ask(model: Model, instructions: str, data: dict, limit: int) -> dict:
    if json_size(data) + len(instructions) > limit:
        raise InputError("Rewrite context budget exceeded; raise --context-chars within your model's context limit. No source is silently skipped.")
    return model.ask(instructions, data)


def _chunks(sources: dict[str, str], budget: int) -> dict[str, dict]:
    result = {}
    width = min(26_000, budget // 12)  # Account for escaping in the model request.
    for path, source in sources.items():
        for start in range(0, len(source), width):
            result[f"{path}@{start}"] = {"path": path, "offset": start, "text": source[start:start + width]}
    return result


def _analyze(model: Model, context: dict, chunks: dict[str, dict], limit: int) -> tuple[list[str], dict[str, dict]]:
    batches, current = [], {}
    for key, chunk in chunks.items():
        bigger = current | {key: chunk}
        if current and json_size(context | {"original_code": bigger}) + len(ANALYZE) > limit:
            batches.append(current)
            current = {key: chunk}
        else:
            current = bigger
    if current:
        batches.append(current)
    if not batches or len(batches) > 128:
        raise InputError("Rewrite analysis requires 1–128 model requests at this context budget")
    summaries, features = [], {}
    for i, batch in enumerate(batches, 1):
        result = _ask(model, ANALYZE, context | {"original_code": batch}, limit)
        reviewed = result.get("reviewed")
        summary, rows = result.get("summary"), result.get("features")
        if (result.keys() != {"reviewed", "summary", "features"} or not isinstance(reviewed, list) or
                any(not isinstance(k, str) for k in reviewed) or sorted(reviewed) != sorted(batch) or
                not isinstance(summary, str) or not summary.strip() or len(summary) > 16_000 or
                not isinstance(rows, list) or len(rows) > 300):
            raise InputError(f"Invalid analysis for batch {i}; the model must account for all source chunks")
        summaries.append(summary)
        for row in rows:
            if not isinstance(row, dict) or row.keys() != {"id", "side", "behavior", "sources"}:
                raise InputError("Invalid feature inventory row")
            key, side, behavior, refs = row["id"], row["side"], row["behavior"], row["sources"]
            if (not isinstance(key, str) or not FEATURE_ID.fullmatch(key) or
                    not isinstance(side, str) or side not in SIDES or not isinstance(behavior, str) or
                    not behavior.strip() or len(behavior) > 4_000 or not isinstance(refs, list) or
                    not refs or any(not isinstance(ref, str) or ref not in batch for ref in refs) or f"b{i}.{key}" in features):
                raise InputError(f"Feature IDs must be unique within a batch and cite original code: {key!r}")
            features[f"b{i}.{key}"] = {"side": side, "behavior": behavior, "sources": refs}
    if not features or len(features) > 2_000:
        raise InputError("The model must inventory 1–2000 features with original-code evidence, not a blank port")
    return summaries, features


def _select(values: dict, keys: object, kind: str) -> dict:
    if (not isinstance(keys, list) or not 1 <= len(keys) <= 4 or
            any(not isinstance(key, str) or key not in values for key in keys) or len(set(keys)) != len(keys)):
        raise InputError(f"Model requested unknown {kind} or too many entries")
    return {key: values[key] for key in keys}


def _write_draft(draft: dict, changes: object) -> None:
    if not isinstance(changes, dict) or not changes or changes.keys() - SECTIONS or any(not isinstance(v, dict) for v in changes.values()):
        raise InputError("A draft write must contain only Java, resources, asset targets and feature entries")
    for section, rows in changes.items():
        for key, value in rows.items():
            if not safe_path(key):
                raise InputError(f"Invalid draft entry name: {key!r}")
            if value is None:
                if key not in draft[section]:
                    raise InputError(f"Draft cannot delete an unwritten entry: {key!r}")
                del draft[section][key]
            else:
                draft[section][key] = value
    if (len(draft["java"]) + len(draft["resources"]) > MAX_FILES or
            any(len(rows) > 20_000 for rows in draft.values()) or json_size(draft) > MAX_GENERATED):
        raise InputError("Draft exceeds the rewrite project limit")


def _generate(model: Model, request: dict, original: dict[str, dict], limit: int) -> dict:
    # No conversation state is assumed at the HTTP endpoint. Drafts and source
    # lookups are data kept by the updater, not model tools or executed files.
    indexed = request | {"original_code_index": list(original)}
    draft = {key: {} for key in sorted(SECTIONS)}
    latest, history, read_draft = {}, {}, {}
    for _ in range(MAX_GENERATION_TURNS):
        draft_entries = {f"{section}:{key}": value for section, rows in draft.items() for key, value in rows.items()}
        state = {"draft_index": sorted(draft_entries)} if draft_entries else {}
        if read_draft:
            state["draft_entries"] = read_draft
        full = request | state | {"original_code": original}
        if json_size(full) + len(IMPLEMENT) <= limit:
            data = full
        else:
            data = indexed | state
            if latest:
                data |= {"original_code": latest.copy()}
            # Keep earlier requested excerpts while they still fit in context.
            for key in reversed(history):
                code = data.get("original_code", {}) | {key: history[key]}
                if json_size(data | {"original_code": code}) + len(IMPLEMENT) <= limit:
                    data["original_code"] = code
        response = _ask(model, IMPLEMENT, data, limit)
        latest, read_draft = {}, {}
        if response.keys() == {"read"}:
            latest = _select(original, response["read"], "original code")
            history.update(latest)
        elif response.keys() == {"read_draft"}:
            read_draft = _select(draft_entries, response["read_draft"], "draft entries")
        elif response.keys() == {"write"}:
            _write_draft(draft, response["write"])
        elif response == {"finish": True} and response["finish"] is True:
            if not draft_entries:
                raise InputError("Cannot finish an empty rewrite draft")
            return draft
        else:
            return response
    raise InputError("The model used its generation turn budget without producing a candidate")


def _candidate(response: dict, assets: Assets, package: str, inventory: dict, baseline: dict | None):
    if response.keys() != {"java", "resources", "asset_targets", "features"}:
        raise InputError("Expected java, resources, asset_targets and features; no model-provided build commands")
    java, resources, targets, coverage = (response[key] for key in ("java", "resources", "asset_targets", "features"))
    if any(not isinstance(row, dict) for row in (java, resources, targets, coverage)) or len(java) + len(resources) > MAX_FILES:
        raise InputError("Invalid or oversized model project")
    keys = (*java, *resources)
    if len({key.casefold() for key in keys}) != len(keys):
        raise InputError("Generated source and resource names collide")
    prefix = package.replace(".", "/") + "/"
    if prefix + "PortedMod.java" not in java:
        raise InputError("The model must write the native PortedMod.java entry point")
    files = {}
    for path, text in java.items():
        if (not safe_path(path) or not path.startswith(prefix) or not JAVA_PATH.fullmatch(path) or
                not isinstance(text, str) or not text.strip()):
            raise InputError(f"Invalid generated Java file: {path!r}")
        files["src/main/java/" + path] = text
    data = {}
    for path, value in resources.items():
        if not resource_path(path, assets.mod_id) or not path.endswith(".json") or not isinstance(value, (dict, list)):
            raise InputError(f"Invalid generated JSON resource: {path!r}")
        data[path] = encoded(value).decode("utf-8")
    if sum(len(text.encode("utf-8", errors="surrogatepass")) for text in (*files.values(), *data.values())) > MAX_GENERATED:
        raise InputError("Generated text exceeds the project byte limit")
    if any(not isinstance(path, str) for path in targets.values()):
        raise InputError("Asset target paths must be strings")
    if coverage.keys() != inventory.keys():
        raise InputError("Model coverage must account for every frozen inventory feature ID; none may be omitted or added")
    case_ids = baseline["observations"].keys() if baseline else set()
    for key, row in coverage.items():
        if (not isinstance(row, dict) or row.keys() != {"status", "detail", "cases"} or
                row["status"] not in ("implemented", "missing", "differs") or
                not isinstance(row["detail"], str) or not row["detail"].strip() or len(row["detail"]) > 4_000 or
                not isinstance(row["cases"], list) or any(not isinstance(case, str) or case not in case_ids for case in row["cases"])):
            raise InputError(f"Invalid implementation status or unknown baseline cases for {key!r}")
    art, rows = assets.prepare(data, targets)
    # Reject unpaired UTF-16 surrogates in generated Java before creating a workspace.
    try:
        files = {path: value.encode("utf-8") for path, value in files.items()}
    except UnicodeError as exc:
        raise InputError("Model Java is not valid UTF-8") from exc
    files.update({"src/main/resources/" + key: value for key, value in art.items()})
    return files, rows, coverage


def _project(files: dict, mod: ModMetadata, mod_id: str, package: str, provenance: dict) -> dict:
    return files | {
        "settings.gradle": f"rootProject.name = '{mod_id}'\n",
        "gradle.properties": "org.gradle.jvmargs=-Xmx2G\n",
        "build.gradle": _build_gradle(mod_id, package, VERSION) + "\ntasks.withType(JavaCompile).configureEach { options.compilerArgs.add('-proc:none') }\n",
        "src/main/resources/META-INF/neoforge.mods.toml": _metadata(mod, mod_id, mod.name or mod_id, VERSION,
            mod.license or "Original license applies; AI-generated preview").replace(f"[{NEOFORGE_VERSION},21.2)", f"[{NEOFORGE_VERSION}]"),
        "src/main/resources/" + PROVENANCE: encoded(provenance),
    }


def _compile(work: Path, java: str, timeout: int) -> None:
    log = work.parent / "gradle.log"
    wrapper = work / "gradle/wrapper/gradle-wrapper.jar"
    if run([java, "-cp", str(wrapper), "org.gradle.wrapper.GradleWrapperMain", "--no-daemon", "--no-build-cache",
            "--console=plain", "--max-workers=2", "jar"], work, log, timeout):
        diagnostic = tail(log).replace(str(work), "<project>")
        if any(marker in diagnostic for marker in ("Could not resolve all artifacts for configuration", "Could not resolve all files for configuration",
                                                     "Could not install Gradle distribution")):
            raise ToolchainUnavailable("Fixed Gradle/NeoForge dependencies could not be resolved; retry the build after fixing the toolchain:\n" + diagnostic)
        raise InputError("Native compilation failed:\n" + diagnostic)


def _verify_artifact(artifact: Path, files: dict, package: str, mod_id: str) -> None:
    prefix = package.replace(".", "/") + "/"
    entrypoint = prefix + "PortedMod.class"
    expected = {path.removeprefix("src/main/resources/"): value for path, value in files.items()
                if path.startswith("src/main/resources/")}
    with open_input(artifact) as built:
        if built.warnings or entrypoint not in built.files:
            raise InputError("Native build did not produce a safe JAR with the compiled entry point")
        for name, supplied in expected.items():
            raw = supplied.encode("utf-8") if isinstance(supplied, str) else supplied
            if name not in built.files or sha(built.read(name, len(raw))) != sha(raw):
                raise InputError(f"Native JAR omitted or modified a required resource: {name!r}")
        for member in built.files.keys() - expected.keys() - {"META-INF/MANIFEST.MF"}:
            if not member.startswith(prefix) or not member.endswith(".class"):
                raise InputError(f"Unexpected file in native JAR: {member!r}")
            data = built.read(member, CLASS_LIMIT)
            info = read_class(data, capture_annotations=True)
            if (info.owner + ".class" != member or data[6:8] != b"\x00A" or
                    any(ref.owner.startswith(("cpw/mods/fml/", "net/minecraftforge/", "legacyconnector/", "org/kylepitcock/legacyconnector/"))
                        for ref in info.references)):
                raise InputError(f"Generated class {member!r} is not standalone Java 21 / NeoForge code")
            if member == entrypoint and not any(a.descriptor == "Lnet/neoforged/fml/common/Mod;" and a.values.get("value") == mod_id
                                                 for a in info.annotations):
                raise InputError(f"Native entry point must be annotated @Mod({mod_id!r})")


def _gaps(inventory: dict, coverage: dict, baseline: dict | None, comparison: dict | None, assets: list[dict]) -> list[str]:
    gaps = []
    cases = baseline["observations"] if baseline else {}
    matched = set(comparison["matched"]) if comparison else set()
    used = comparison["matched_assets"] if comparison else {}
    for key, feature in inventory.items():
        row = coverage[key]
        if row["status"] != "implemented":
            gaps.append(f"{key}: model reports {row['status']}")
        sides = {cases[case]["side"] for case in row["cases"] if case in matched}
        need = SIDES - {"both"} if feature["side"] == "both" else {feature["side"]}
        if missing := need - sides:
            gaps.append(f"{key}: no matching independent observation for {', '.join(sorted(missing))}")
    for row in assets:
        original, path = row["original"], row["runtime_path"]
        if row["mode"] == "notice":
            continue
        if not path:
            gaps.append(f"{original}: retained as reference bytes but not mapped to a runtime resource")
            continue
        sides = {cases[case]["side"] for case in used.get(original, ())}
        if path.startswith("assets/") and "client" not in sides:
            gaps.append(f"{original}: no matching independent client observation of asset use")
        elif not sides:
            gaps.append(f"{original}: no matching independent observation of data resource use")
    return gaps


def _dependencies(static: dict) -> tuple[dict, list[str]]:
    declared = [row | {"scope": "internal" if (row["provider"] or {}).get("archive") == static["archive"] else "external"}
                for row in static["declared_dependencies"] if row["status"] != "loader"]
    binary = static["binary_dependencies"]
    ambiguous = static["ambiguous_dependency_classes"]
    unknown = static["unknown_external_classes"]
    dependencies = {"declared": declared, "binary": binary, "ambiguous_classes": ambiguous,
                    "unknown_external_classes": unknown, "native_provider_resolution": "not-supported"}
    gaps = [f"Legacy dependency {row['id']!r} ({row['status']} in the input) has no verified native provider or integration test"
            for row in declared if row["required"] and row["scope"] == "external"]
    gaps += [f"Referenced legacy provider {row['archive']!r} is outside the standalone native build" for row in binary]
    if ambiguous:
        gaps.append(f"{len(ambiguous)} original class references have ambiguous pack providers")
    if unknown["count"]:
        gaps.append(f"{unknown['count']} original external class references were not attributed to a platform or provider")
    return dependencies, gaps


def _native_identity(mod: PackMod, override: str | None) -> tuple[list[str], str]:
    ids = sorted({row.mod_id for row in mod.audit.mods if row.mod_id})
    # Legacy Forge allowed modules such as Parent|child within one archive.
    # Keep all original IDs in the inventory, but give the new archive one namespace.
    roots = {id_.split("|", 1)[0].lower() for id_ in ids}
    native_id = override or (next(iter(roots)) if len(roots) == 1 else "")
    if not MOD_ID.fullmatch(native_id) or native_id in RESERVED:
        raise InputError(f"Supply an unambiguous native --mod-id (found original IDs: {ids!r})")
    return ids, native_id


def _rewrite(pack: ModPack, mod: PackMod, options: Options, model: Model, java: str, work: Path, out: Path,
             runner: Path | None, *, expected_sha256: str | None = None) -> dict:
    old_version = exact_minecraft(pack, mod)
    checksum = digest(mod.path)
    if expected_sha256 and checksum != expected_sha256:
        raise InputError("Original JAR changed since the pack rewrite inventory")
    ids, native_id = _native_identity(mod, options.mod_id)
    if mod.corrupt_classes or not mod.classes:
        raise InputError("The selected original has missing or unreadable class bytecode")
    with open_input(mod.path) as original:
        if set(mod.classes.values()) != {entry for entry in original.files if entry.endswith(".class")}:
            raise InputError("Not every original class can be recovered; an incomplete scan cannot drive a rewrite")
        if "META-INF/neoforge.mods.toml" in original.files or "META-INF/mods.toml" in original.files:
            raise InputError("Choose a legacy original, not an already modern mod or replacement")
        assets = recover(original, native_id)
    mapped = McpConfig.load(options.mcp, old_version, options.mcp_side) if options.mcp else None
    plan = plan_port(pack, mod, old_version, mapped, None, None)
    decomp = DecompileOptions(options.vineflower, work / "reference", java=java, max_classes=2000, timeout=options.timeout)
    if mapped:
        decompile_mod(pack, mod, mapped, options.specialsource, decomp, plan, render_plan(plan))
    else:
        decompile_original(pack, mod, decomp)
    index = object_from_json((decomp.output / "decompile-report.json").read_bytes())
    if index["classes_without_matching_output"] or digest(mod.path) != checksum:
        raise InputError("Original changed or decompilation is incomplete; no implementation request was made")
    sources = {name: (decomp.output / "sources" / name).read_text(encoding="utf-8") for name in index["source_files"]}
    chunks = _chunks(sources, options.context_chars)
    package = f"mcmodup.escaped.{native_id}_mod" if native_id in JAVA_KEYWORDS else f"mcmodup.generated.{native_id}"
    context = {"source_minecraft": old_version, "legacy_ids": ids, "original_sha256": checksum,
               "target_minecraft": MINECRAFT_VERSION, "target_neoforge": NEOFORGE_VERSION,
               "target_mod_id": native_id, "target_package": package}
    baseline = None
    oracle_hash = digest(runner) if runner else None
    if runner:
        # The runner never needs a writable path into the source installation.
        snapshot = work / "original" / mod.path.name
        snapshot.parent.mkdir()
        shutil.copyfile(mod.path, snapshot)
        if digest(snapshot) != checksum:
            raise InputError("Original changed before the baseline snapshot")
        baseline = observe(runner, "original", snapshot, old_version, options.timeout)
        if digest(runner) != oracle_hash:
            raise InputError("The independent observation runner changed during baseline collection")
    dependencies, dependency_gaps = _dependencies(plan["static"])
    # Unported dependencies cannot be fixed by retrying the same stock build.
    # Still produce a reviewable project, but never stage it by default.
    summaries, inventory = _analyze(model, context, chunks, options.context_chars)
    request = context | {"inventory": inventory, "analysis_notes": summaries, "original_assets": assets.index(),
                         "legacy_dependencies": [{key: row[key] for key in ("mod", "id", "required", "status", "scope")}
                                                 for row in dependencies["declared"]],
                         "static_port_notes": [{key: row[key] for key in ("id", "priority", "action")} for row in plan["work"]],
                         "baseline_cases": baseline["observations"] if baseline else {}}
    report = {"schema_version": 1, "mode": "ai-native-rewrite-preview", "input": plan["input"], "target": plan["target"],
              "native_id": native_id, "classes_scanned": len(mod.classes), "source_files": list(sources),
              "source_chunks": len(chunks), "feature_inventory": inventory, "baseline": baseline, "attempts": [],
              "observation_runner_sha256": oracle_hash, "workspace_attempt": None, "dependencies": dependencies,
              "original_assets": [], "unresolved": dependency_gaps.copy(), "ready": False, "comparative_checks_matched": False,
              "parity_verified": False, "artifact": None}
    meta = next((row for row in mod.audit.mods if row.mod_id in ids), ModMetadata(""))
    project = None
    chosen = None
    feedback = ""
    previous = None
    for i in range(1, options.attempts + 1):
        candidate = work / f"attempt-{i}"
        attempt = {"number": i, "compiled": False}
        report["attempts"].append(attempt)
        try:
            data = request | {"feedback": feedback, "attempt": i}
            if previous:
                # Give repair attempts their own code back when it fits. Prefer
                # retaining source-inspection headroom over echoing a huge project.
                with_previous = data | {"previous_candidate": previous}
                if json_size(with_previous) + len(IMPLEMENT) <= options.context_chars * 3 // 4:
                    data = with_previous
            generated = _generate(model, data, chunks, options.context_chars)
            files, rows, coverage = _candidate(generated, assets, package, inventory, baseline)
            previous = generated
            project = _project(files, meta, native_id, package, context | {"parity_verified": False, "preview": True})
            report.update(original_assets=rows, implementation=coverage, comparison=None, candidate_observations=None, workspace_attempt=i,
                          unresolved=dependency_gaps + _gaps(inventory, coverage, baseline, None, rows), comparative_checks_matched=False)
            write_workspace(candidate, project)
            _compile(candidate, java, options.timeout)
            artifact = candidate / "build/libs" / f"{native_id}-{VERSION}.jar"
            _verify_artifact(artifact, project, package, native_id)
            attempt["compiled"] = True
            if runner and digest(runner) != oracle_hash:
                raise InputError("The independent observation runner no longer matches the baseline runner")
            observed = observe(runner, "target", artifact, old_version, options.timeout) if runner else None
            if runner and digest(runner) != oracle_hash:
                raise InputError("The independent observation runner changed during candidate comparison")
            comparison = compare(baseline, observed, rows) if observed else None
            gaps = _gaps(inventory, coverage, baseline, comparison, rows)
            report.update(comparison=comparison, candidate_observations=observed, unresolved=dependency_gaps + gaps,
                          comparative_checks_matched=bool(comparison and comparison["equal"]))
            if comparison and not comparison["equal"]:
                diff = {key: comparison[key][:24] for key in ("missing", "unexpected", "changed", "resource_changes")}
                delta = {key: observed["observations"][key] for key in diff["changed"]}
                raise InputError(f"Independent runtime observations differed: {json.dumps(diff)}. Changed target values: {json.dumps(delta)}")
            if not options.allow_preview:
                if dependency_gaps:
                    attempt["diagnostic"] = "Unresolved original dependencies: " + "; ".join(dependency_gaps[:30])
                    break
                if gaps:
                    raise InputError("Unresolved features/evidence: " + "; ".join(gaps[:30]))
            chosen = artifact
            break
        except ToolchainUnavailable as exc:
            attempt.update(blocked_on="toolchain", diagnostic=str(exc)[:14_000])
            break
        except (InputError, OSError, UnicodeError, RecursionError) as exc:
            feedback = str(exc)[:14_000]
            attempt["diagnostic"] = feedback
    if digest(mod.path) != checksum:
        raise InputError("Original JAR changed during the AI rewrite")
    out.mkdir(parents=True, exist_ok=False)
    try:
        (out / ".gitignore").write_text("*\n!.gitignore\n", encoding="utf-8")
        if project:
            write_workspace(out / "project", project)
        if chosen:
            dest = out / "mods" / chosen.name
            dest.parent.mkdir()
            shutil.copyfile(chosen, dest)
            report.update(ready=True, artifact={"path": "mods/" + chosen.name, "sha256": digest(dest)})
        (out / REPORT).write_bytes(encoded(report))
    except BaseException:
        shutil.rmtree(out)
        raise
    return report


def _trusted_runner(path: Path | None, flag: str) -> Path | None:
    runner = path.expanduser().resolve() if path else None
    if runner and not runner.is_file():
        raise InputError(f"{flag} must be a trusted local executable, not a model-generated command")
    return runner


def _configuration(options: Options) -> tuple[Path, Path | None]:
    if not 16_000 <= options.context_chars <= 2_000_000 or not 1 <= options.attempts <= 8 or not 1 <= options.timeout <= 1800:
        raise InputError("Use 16,000–2,000,000 context characters, 1–8 attempts, and a 1–1800 second tool timeout")
    if bool(options.mcp) != bool(options.specialsource):
        raise InputError("Supply both --mcp and --specialsource for mapped decompilation, or neither")
    if options.oracle is None and not options.allow_preview:
        raise InputError("Supply --oracle for independent original/target checks, or explicitly allow an unverified preview")
    runner = _trusted_runner(options.oracle, "--oracle")
    output = options.output.expanduser()
    if output.exists() or output.is_symlink():
        raise InputError("Choose a new AI rewrite output directory")
    return output.resolve(), runner


def rewrite(input_path: Path, options: Options, model: Model) -> dict:
    out, runner = _configuration(options)
    java = require_jdk()
    with open_pack(input_path, ApiContext(profile=options.source_version), options.separate_mod) as pack:
        if out.is_relative_to(pack.root):
            raise InputError("Rewrite output must be outside the original pack")
        selection = options.selection or pack.selected_archive
        if not selection and pack.root.is_file() and pack.root.name in pack.mods:
            selection = pack.root.name
        if not selection:
            raise InputError("Use --mod to select one original archive in the pack")
        mod = pack.select(selection)
        if runner and (runner.is_relative_to(pack.root) or runner == mod.path or runner.is_relative_to(out)):
            raise InputError("Keep the trusted observation runner separate from the original and generated artifacts")
        with tempfile.TemporaryDirectory(prefix="mcmodup-ai-rewrite-") as scratch:
            return _rewrite(pack, mod, options, model, java, Path(scratch), out, runner)
