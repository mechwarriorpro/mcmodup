"""Exercise the backend contract, comparison gates, and prompt/asset isolation without inference costs."""

from dataclasses import replace
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from mcmodup.inputs import InputError, open_input
from mcmodup.rewrite import Options, PROVENANCE, REPORT, VERSION, _analyze, _candidate, _generate, rewrite
from mcmodup.rewrite_ai import ANALYZE, Endpoint
from mcmodup.rewrite_assets import recover
from mcmodup.rewrite_verify import check_resource_hashes, compare, validate_trace
from mcmodup.source_ports import digest
from test_cli import run_cli
from test_pack import fixture_class, jar, u2


MOD = "sample_rewrite"
JAVA = "mcmodup/generated/sample_rewrite/PortedMod.java"
ICON = "assets/Sample/textures/items/Marked.png"
OUTPUT_ICON = "assets/sample_rewrite/textures/item/marked.png"
CASE = "event-fires"
KEY = "b1.lifecycle"


def observation(checksum: str, stage: str, value) -> dict:
    old = stage == "original"
    return {"schema_version": 1, "jar_sha256": checksum,
            "environment": {"minecraft": "1.7.10" if old else "1.21.1", "loader": "forge" if old else "neoforge",
                            "loader_version": "10.13.4.1614" if old else "21.1.267"},
            "observations": {CASE: {"side": "server", "value": value}}}


class ScriptedModel:
    def __init__(self, *, with_trace=True):
        self.requests = []
        self.with_trace = with_trace

    def ask(self, instructions, data):
        self.requests.append((instructions, data))
        if instructions == ANALYZE:
            code = data["original_code"]
            assert any("originalLifecycle" in row["text"] for row in code.values()), code
            return {"reviewed": list(code), "summary": "Register lifecycle behavior, including both outcomes.", "features": [
                {"id": "lifecycle", "behavior": "The original event runs once and emits a value.", "side": "server", "sources": list(code)},
            ]}
        return {"java": {JAVA: "generated code for fake compiler"}, "resources": {}, "asset_targets": {}, "features": {
            KEY: {"status": "implemented", "detail": "New lifecycle callback.", "cases": [CASE] if self.with_trace else []},
        }}


class RewriteTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = self.root = Path(temp.name)
        self.original = jar(root / "original.jar", **{
            "example/Old.class": fixture_class("example/Old", annotation={"modid": MOD, "acceptedMinecraftVersions": "[1.7.10]"}),
            ICON: b"original bytes",
            ICON + ".mcmeta": '{"animation":{}}',
            "assets/Sample/lang/en_US.lang": "item.OldGem.name=Original Gem\n",
            "LICENSE.txt": "Original licence notice",
        })
        self.out = root / "result"
        self.tool = root / "tool.jar"
        self.runner = root / "trusted-probe"
        self.runner.touch()
        self.options = Options(self.out, self.tool, oracle=self.runner, allow_preview=True)

    @staticmethod
    def fake_decomp(pack, mod, options):
        output = options.output
        dst = output / "sources/example/Old.java"
        dst.parent.mkdir(parents=True)
        dst.write_text("class Old { void originalLifecycle() {} }", encoding="utf-8")
        (output / "decompile-report.json").write_text(json.dumps({"classes_without_matching_output": [],
            "source_files": ["example/Old.java"]}), encoding="utf-8")

    @staticmethod
    def fake_compile(work, java, timeout):
        target = work / "build/libs" / f"{MOD}-{VERSION}.jar"
        cls = fixture_class(JAVA[:-5], annotation={"value": MOD})
        old, new = b"Lcpw/mods/fml/common/Mod;", b"Lnet/neoforged/fml/common/Mod;"
        cls = cls[:6] + u2(65) + cls[8:]
        cls = cls.replace(u2(len(old)) + old, u2(len(new)) + new)
        resources = work / "src/main/resources"
        jar(target, **{JAVA[:-5] + ".class": cls, **{p.relative_to(resources).as_posix(): p.read_bytes()
                                                     for p in resources.rglob("*") if p.is_file()}})

    def workflow(self, opts, model, *, mismatch=False, fail_first=False, client=False, skip_texture=False):
        compiled, calls = [], []

        def compile_once(work, java, timeout):
            compiled.append(work)
            self.assertFalse((work / "build").exists(), "Each attempt must be fresh")
            if fail_first and len(compiled) == 1:
                raise InputError("Compiler rejected bad call")
            self.fake_compile(work, java, timeout)

        def oracle(runner, stage, artifact, version, timeout):
            calls.append((runner, stage))
            if stage == "original":
                self.assertNotEqual(artifact, self.original)
                self.assertEqual(digest(artifact), digest(self.original))
            trace = observation(digest(artifact), stage, 11 if mismatch and stage == "target" else 7)
            if client:
                source_paths = (ICON, ICON + ".mcmeta", "assets/Sample/lang/en_US.lang")
                target_paths = (OUTPUT_ICON, OUTPUT_ICON + ".mcmeta", "assets/sample_rewrite/lang/en_us.json")
                paths = source_paths if stage == "original" else target_paths
                if skip_texture and stage == "target":
                    paths = paths[1:]
                with ZipFile(artifact) as archive:
                    hashes = {path: sha256(archive.read(path)).hexdigest() for path in paths}
                trace["observations"]["marker.render"] = {"side": "client", "value": {"missing_sprite": False}, "resources": hashes}
                validate_trace(trace, stage, trace["environment"]["minecraft"], digest(artifact))
                check_resource_hashes(trace, artifact)
            return trace

        with (patch("mcmodup.rewrite.require_jdk", return_value="java"),
              patch("mcmodup.rewrite.decompile_original", self.fake_decomp),
              patch("mcmodup.rewrite.observe", oracle), patch("mcmodup.rewrite._compile", compile_once)):
            report = rewrite(self.original, opts, model)
        self.assertEqual(json.loads((opts.output / REPORT).read_bytes()), report)
        return report, calls

    def test_scans_compiles_repairs_and_compares_before_staging_original_bytes(self):
        model, original = ScriptedModel(), digest(self.original)
        report, calls = self.workflow(self.options, model, fail_first=True)
        self.assertEqual(calls, [(self.runner, "original"), (self.runner, "target")])
        self.assertEqual(digest(self.original), original)
        self.assertTrue(report["ready"] and report["comparative_checks_matched"])
        self.assertFalse(report["parity_verified"])
        self.assertEqual(report["classes_scanned"], 1)
        self.assertEqual([row["compiled"] for row in report["attempts"]], [False, True])
        self.assertIn("Compiler rejected bad call", model.requests[-1][1]["feedback"])
        self.assertIn(JAVA, model.requests[-1][1]["previous_candidate"]["java"])
        self.assertIn("client observation", " ".join(report["unresolved"]))
        with ZipFile(self.out / report["artifact"]["path"]) as built:
            self.assertEqual(built.read(OUTPUT_ICON), b"original bytes")
            self.assertEqual(built.read(OUTPUT_ICON + ".mcmeta"), b'{"animation":{}}')
            self.assertEqual(json.loads(built.read("assets/sample_rewrite/lang/en_us.json")), {"item.OldGem.name": "Original Gem"})
            self.assertEqual(json.loads(built.read(PROVENANCE))["original_sha256"], original)
            self.assertNotIn("example/Old.class", built.namelist())
        self.assertNotIn(str(self.root), json.dumps(model.requests))

    def test_toolchain_outage_is_reported_without_spending_model_repairs(self):
        model = ScriptedModel(with_trace=False)

        def unavailable(_command, _work, log, _timeout):
            log.write_text("Could not resolve all artifacts for configuration 'classpath'.\nReceived status code 429", encoding="utf-8")
            return 1

        with (patch("mcmodup.rewrite.require_jdk", return_value="java"),
              patch("mcmodup.rewrite.decompile_original", self.fake_decomp),
              patch("mcmodup.rewrite.run", unavailable)):
            report = rewrite(self.original, replace(self.options, oracle=None), model)
        self.assertFalse(report["ready"])
        self.assertEqual(len(model.requests), 2, "Only inventory and initial generation should reach inference")
        attempt, = report["attempts"]
        self.assertEqual(attempt["blocked_on"], "toolchain")
        self.assertIn("429", attempt["diagnostic"])
        self.assertTrue((self.out / "project/src/main/java" / JAVA).is_file())

    def test_measured_mismatch_blocks_even_opted_in_preview(self):
        report, calls = self.workflow(replace(self.options, attempts=2), ScriptedModel(), mismatch=True)
        self.assertEqual([stage for _, stage in calls], ["original", "target", "target"])
        self.assertFalse(report["ready"] or report["comparative_checks_matched"] or report["artifact"])
        self.assertEqual(report["comparison"]["changed"], [CASE])
        self.assertFalse((self.out / "mods").exists())

    def test_missing_client_comparison_blocks_default_but_keeps_reviewable_project(self):
        report, _ = self.workflow(replace(self.options, attempts=1, allow_preview=False), ScriptedModel())
        self.assertTrue(report["comparative_checks_matched"])
        self.assertFalse(report["ready"])
        self.assertTrue((self.out / "project/src/main/java" / JAVA).is_file())
        self.assertFalse((self.out / "mods").exists())

    def test_default_stage_requires_matched_use_of_each_non_notice_asset(self):
        report, _ = self.workflow(replace(self.options, attempts=1, allow_preview=False), ScriptedModel(), client=True)
        self.assertTrue(report["ready"] and not report["parity_verified"], report["unresolved"])
        self.assertEqual(set(report["comparison"]["matched_assets"]), {ICON, ICON + ".mcmeta", "assets/Sample/lang/en_US.lang"})
        self.assertEqual(report["unresolved"], [])

    def test_same_render_value_without_observed_texture_is_not_a_match(self):
        report, _ = self.workflow(replace(self.options, attempts=1), ScriptedModel(), client=True, skip_texture=True)
        self.assertFalse(report["ready"] or report["artifact"])
        self.assertEqual(report["comparison"]["resource_changes"], ["marker.render"])
        self.assertIn(f"{ICON}: no matching independent client observation", " ".join(report["unresolved"]))

    def test_dependency_without_native_equivalent_blocks_default_stage(self):
        with ZipFile(self.original, "a") as source:
            source.writestr("mcmod.info", json.dumps([{"modid": MOD, "requiredMods": ["required_external"]}]))
        model = ScriptedModel()
        report, _ = self.workflow(replace(self.options, allow_preview=False), model, client=True)
        self.assertTrue(report["comparative_checks_matched"])
        self.assertFalse(report["ready"])
        self.assertIn("required_external", " ".join(report["unresolved"]))
        self.assertEqual(report["dependencies"]["declared"][0]["status"], "not_found")
        self.assertEqual(len(report["attempts"]), 1, "Model retries cannot add dependencies to the stock build")

    def test_hash_claims_require_exact_resource_from_tested_jar(self):
        checksum = digest(self.original)
        trace = observation(checksum, "original", 7)
        trace["observations"][CASE]["resources"] = {ICON: "0" * 64}
        validate_trace(trace, "original", "1.7.10", checksum)
        self.assertRaisesRegex(InputError, "did not match bytes", check_resource_hashes, trace, self.original)
        trace["observations"][CASE]["resources"] = {"../outside": "0" * 64}
        self.assertRaisesRegex(InputError, "resource hashes", validate_trace, trace, "original", "1.7.10", checksum)

    def test_no_oracle_requires_explicit_preview_and_never_claims_runtime_evidence(self):
        self.assertRaisesRegex(InputError, "--oracle", rewrite, self.original, replace(self.options, oracle=None, allow_preview=False), ScriptedModel())
        report, calls = self.workflow(replace(self.options, oracle=None), ScriptedModel(with_trace=False))
        self.assertEqual(calls, [])
        self.assertTrue(report["ready"])
        self.assertFalse(report["comparative_checks_matched"] or report["parity_verified"])
        self.assertIsNone(report["baseline"])

    def test_model_cannot_write_executables_build_scripts_or_overwrite_assets(self):
        with open_input(self.original) as old:
            assets = recover(old, MOD)
        model = ScriptedModel()
        default = model.ask("implementation", {})
        inventory, baseline = {KEY: {}}, observation("0" * 64, "original", 3)
        prefix = JAVA.rsplit("/", 1)[0]
        for candidate, error in (
            (default | {"build.gradle": "exec"}, "no model-provided build commands"),
            (default | {"java": default["java"] | {prefix + "/../../Bad.java": "class Bad{}"}}, "Invalid generated Java"),
            (default | {"resources": {"assets/minecraft/overrides.json": {}}}, "Invalid generated JSON"),
            (default | {"features": {}}, "every frozen inventory"),
            (default | {"resources": {OUTPUT_ICON + ".mcmeta": {}}}, "Invalid generated JSON"),
            (default | {"resources": {"assets/sample_rewrite/lang/en_us.json": {"item.OldGem.name": "Replacement"}}}, "replace original translations"),
            (default | {"asset_targets": {ICON: "assets/sample_rewrite/textures/item/another.png"}}, "stay next to its texture"),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(InputError, error):
                _candidate(candidate, assets, prefix.replace("/", "."), inventory, baseline)

    def test_reject_corrupt_or_verbally_skipped_scan(self):
        with patch("mcmodup.rewrite.require_jdk", return_value="java"):
            archive = jar(self.root / "bad.jar", **{"example/Old.class": fixture_class("example/Old"), "bad.class": b"not Java"})
            self.assertRaisesRegex(InputError, "missing or unreadable", rewrite, archive,
                replace(self.options, source_version="1.7.10", mod_id=MOD), ScriptedModel())
        model = ScriptedModel()
        with patch.object(model, "ask", return_value={"summary": "skipped sources", "reviewed": [], "features": []}):
            self.assertRaisesRegex(InputError, "account for all", _analyze, model, {}, {"file@0": {"text": "originalLifecycle"}}, 120_000)

    def test_model_can_read_only_known_excerpts_when_full_code_is_too_large(self):
        model = ScriptedModel()
        chunks = {"a@0": {"text": "first"}, "b@0": {"text": "x" * 17_000}}
        with patch.object(model, "ask", side_effect=[{"read": ["a@0"]}, {"java": {}}]) as ask:
            self.assertEqual(_generate(model, {}, chunks, 16_000), {"java": {}})
            self.assertEqual(ask.call_args.args[1]["original_code"], {"a@0": {"text": "first"}})
        with patch.object(model, "ask", return_value={"read": ["../../outside"]}):
            self.assertRaisesRegex(InputError, "unknown original code", _generate, model, {}, chunks, 16_000)

    def test_model_can_accumulate_a_multiturn_draft_without_running_it(self):
        model = ScriptedModel()
        chunks = {"a@0": {"text": "first"}, "b@0": {"text": "other"}, "c@0": {"text": "x" * 17_000}}
        helper = JAVA.replace("PortedMod.java", "Obsolete.java")
        replies = [{"read": ["a@0"]}, {"read": ["b@0"]},
                   {"write": {"java": {JAVA: "registration", helper: "before removal"}}},
                   {"read_draft": [f"java:{JAVA}"]},
                   {"write": {"java": {helper: None}, "features": {KEY: {"status": "missing", "detail": "fixture", "cases": []}}}},
                   {"finish": True}]
        with patch.object(model, "ask", side_effect=replies) as ask:
            project = _generate(model, {}, chunks, 16_000)
        self.assertEqual(project["java"], {JAVA: "registration"})
        self.assertEqual(project["features"][KEY]["status"], "missing")
        self.assertEqual(list(ask.call_args_list[2].args[1]["original_code"]), ["b@0", "a@0"])
        self.assertEqual(ask.call_args_list[4].args[1]["draft_entries"], {f"java:{JAVA}": "registration"})
        for response, diagnostic in (({"read_draft": ["java:missing.java"]}, "unknown draft"),
                                     ({"write": {"java": {"../../outside": "ignored"}}}, "Invalid draft entry"),
                                     ({"finish": True}, "empty rewrite draft")):
            with self.subTest(response=response), patch.object(model, "ask", return_value=response), self.assertRaisesRegex(InputError, diagnostic):
                _generate(model, {}, chunks, 16_000)

    def test_trace_requires_exact_hash_version_side_and_a_json_type_match(self):
        source = observation("0" * 64, "original", True)
        target = observation("1" * 64, "target", 1)
        self.assertEqual(compare(source, target)["changed"], [CASE])
        self.assertRaisesRegex(InputError, "archive SHA-256", validate_trace, source, "original", "1.7.10", "2" * 64)
        self.assertRaisesRegex(InputError, "loader version", validate_trace, target, "target", "1.7.10", "1" * 64)
        self.assertRaisesRegex(InputError, "1–2000", validate_trace, target | {"observations": {}}, "target", "1.21.1", "1" * 64)

    def test_cli_registers_an_explicit_backend_not_a_silent_fallback(self):
        cli = run_cli("rewrite-mod", self.original, "--vineflower", self.tool,
                      "--api-base", "http://localhost:11434/v1", "--model", "sample", "-o", self.out)
        self.assertEqual(cli.returncode, 1)
        self.assertIn("--oracle", cli.stderr)
        self.assertFalse(self.out.exists())


class EndpointTests(unittest.TestCase):
    def test_chat_completions_json_round_trip(self):
        received = []

        class Chat(BaseHTTPRequestHandler):
            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                received.append((self.path, data))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"choices": [{"message": {"content": '{"ok":true}'}, "finish_reason": "stop"}]}).encode())

            def log_message(self, *_):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Chat) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                self.assertEqual(Endpoint(f"http://127.0.0.1:{server.server_port}/v1", "test-model").ask("trusted", {"hint": "legacy data"}), {"ok": True})
            finally:
                server.shutdown()
                thread.join()
        (path, payload), = received
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(payload["model"], "test-model")
        self.assertEqual(payload["messages"][0], {"role": "system", "content": "trusted"})
        self.assertEqual(json.loads(payload["messages"][1]["content"]), {"hint": "legacy data"})

    def test_invalid_endpoint_urls_are_rejected_before_any_request(self):
        for url in ("http://example.org/v1", "https://key@example.org/v1", "http://localhost/v1?api_key=example", "file:///tmp/api"):
            with self.subTest(url=url):
                self.assertRaises(InputError, Endpoint, url, "test-model")
