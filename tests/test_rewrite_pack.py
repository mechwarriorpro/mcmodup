"""Original-only pack assembly and all-or-none publication for AI rewrites."""

from contextlib import ExitStack
from dataclasses import replace
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from mcmodup.inputs import InputError
from mcmodup.rewrite import Options, PROVENANCE, VERSION
from mcmodup.rewrite_ai import ANALYZE
from mcmodup.rewrite_pack import PACK_REPORT, rewrite_pack
from mcmodup.source_ports import digest
from test_cli import run_cli
from test_pack import fixture_class, jar, u2


class Model:
    def __init__(self):
        self.analyses = []

    def ask(self, instructions, data):
        if instructions == ANALYZE:
            self.analyses.append(data["original_sha256"])
            ids = list(data["original_code"])
            return {"reviewed": ids, "summary": "Forge lifecycle", "features": [
                {"id": "init", "side": "server", "behavior": "Starts a server", "sources": ids}]}
        path = data["target_package"].replace(".", "/") + "/PortedMod.java"
        return {"java": {path: "schema-checked source for fake compiler"}, "resources": {}, "asset_targets": {}, "features": {
            "b1.init": {"status": "implemented", "detail": "Native lifecycle", "cases": list(data["baseline_cases"])}}}


def decompile(pack, mod, options):
    path = options.output / "sources/example/Legacy.java"
    path.parent.mkdir(parents=True)
    path.write_text("class Legacy {}", encoding="utf-8")
    (options.output / "decompile-report.json").write_text(json.dumps({"classes_without_matching_output": [],
                                                                        "source_files": ["example/Legacy.java"]}), encoding="utf-8")


def compile_candidate(work, java, timeout):
    resources = work / "src/main/resources"
    provenance = json.loads((resources / PROVENANCE).read_bytes())
    mod_id = provenance["target_mod_id"]
    main = provenance["target_package"].replace(".", "/") + "/PortedMod"
    content = fixture_class(main, annotation={"value": mod_id})
    old, new = b"Lcpw/mods/fml/common/Mod;", b"Lnet/neoforged/fml/common/Mod;"
    cls = (content[:6] + u2(65) + content[8:]).replace(u2(len(old)) + old, u2(len(new)) + new)
    jar(work / "build/libs" / f"{mod_id}-{VERSION}.jar", **{main + ".class": cls,
        **{path.relative_to(resources).as_posix(): path.read_bytes() for path in resources.rglob("*") if path.is_file()}})


def observe(runner, stage, artifact, version, timeout):
    legacy = stage == "original"
    return {"schema_version": 1, "jar_sha256": digest(artifact),
            "environment": {"minecraft": version if legacy else "1.21.1", "loader": "forge" if legacy else "neoforge",
                            "loader_version": "stock-test-forge" if legacy else "21.1.267"},
            "observations": {"boot": {"side": "server", "value": True}}}


class PackRewriteTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.pack, self.output, self.runner = root / "original-pack", root / "native-pack", root / "single-probe"
        self.runner.touch()
        (self.pack / "mods").mkdir(parents=True)
        self.versions = {f"mods/original-{version}.jar": version for version in ("1.6.4", "1.7.10")}
        for path, version in self.versions.items():
            jar(self.pack / path, **{"example/Legacy.class": fixture_class("example/Legacy", annotation={
                "modid": "shared_id", "acceptedMinecraftVersions": f"[{version}]"})})
        self.hashes = {path: digest(self.pack / path) for path in self.versions}
        self.options = Options(self.output, root / "vineflower.jar", oracle=self.runner, attempts=1)
        self.combined = root / "combined-probe"
        self.model = Model()

    def fake_combined(self, *, missing_client_mod=False, mutate=False):
        self.combined.write_text(f"#!{sys.executable}\n" + f"""import hashlib
import json
from pathlib import Path
import sys
import tomllib
from zipfile import ZipFile
mods = Path(sys.argv[1])
assert sys.argv[2] == '1.21.1' and mods.name == 'mods'
loaded = {{}}
for jar in sorted(mods.iterdir()):
    with ZipFile(jar) as archive:
        meta = tomllib.loads(archive.read('META-INF/neoforge.mods.toml').decode())
    loaded[meta['mods'][0]['modId']] = hashlib.sha256(jar.read_bytes()).hexdigest()
client = loaded.copy()
if {missing_client_mod!r}:
    client.pop(next(iter(client)))
if {mutate!r}:
    next(mods.iterdir()).write_bytes(b'modified after observation')
print(json.dumps({{'schema_version': 1, 'minecraft': '1.21.1', 'neoforge': '21.1.267', 'instances': {{
    'client': {{'loaded': client, 'checks': {{'fixture': True}}}},
    'server': {{'loaded': loaded, 'checks': {{'fixture': True}}}}
}}}}))
""", encoding="utf-8")
        self.combined.chmod(0o700)
        return self.combined

    def convert(self, *, opts=None, selections=None, combined=None, source=None):
        with ExitStack() as patches:
            patches.enter_context(patch("mcmodup.rewrite_pack.require_jdk", return_value="java"))
            patches.enter_context(patch("mcmodup.rewrite.decompile_original", decompile))
            patches.enter_context(patch("mcmodup.rewrite._compile", compile_candidate))
            patches.enter_context(patch("mcmodup.rewrite.observe", observe))
            report = rewrite_pack(source or self.pack, opts or self.options, self.model, selections or [], combined)
        self.assertEqual(report, json.loads((self.output / PACK_REPORT).read_bytes()))
        self.assertEqual(self.hashes, {path: digest(self.pack / path) for path in self.versions})
        return report

    def test_selects_every_original_and_keeps_duplicate_legacy_ids_apart(self):
        source = self.pack.parent / "original-pack.zip"
        with ZipFile(source, "w") as fixture:
            for name in self.versions:
                fixture.write(self.pack / name, name)
        report = self.convert(combined=self.fake_combined(), source=source)
        self.assertTrue(report["ready"])
        self.assertFalse(report["parity_verified"])
        self.assertEqual(self.model.analyses, list(self.hashes.values()))
        self.assertEqual(report["candidate_count"], report["staged_count"])
        mods = sorted((self.output / "mods").iterdir())
        self.assertEqual(len(mods), 2)
        for row in report["originals"]:
            self.assertIn("_mc" + row["source_minecraft"].replace(".", "_"), row["native_id"])
            self.assertEqual(row["status"], "staged")
            self.assertIn(self.output / row["staged_path"], mods)
            with ZipFile(self.output / row["staged_path"]) as artifact:
                self.assertEqual(json.loads(artifact.read(PROVENANCE))["original_sha256"], self.hashes[row["archive"]])
            self.assertTrue((self.output / row["project"]).is_dir())

    def test_unreadable_original_does_not_stage_a_partial_pack_even_in_preview(self):
        (self.pack / "mods/broken.jar").write_bytes(b"not a jar")
        report = self.convert(opts=replace(self.options, allow_preview=True, oracle=None))
        self.assertFalse(report["ready"])
        self.assertEqual((report["candidate_count"], report["staged_count"]), (2, 0))
        self.assertIn("broken.jar", report["problems"][0])
        self.assertFalse((self.output / "mods").exists())
        self.assertEqual(list(self.output.rglob("*-ai-preview.jar")), [])

    def test_one_original_with_legacy_submodules_gets_one_native_namespace(self):
        name = "mods/multi-module.jar"
        self.versions[name] = "1.7.10"
        fixture = jar(self.pack / name, **{
            "example/Legacy.class": fixture_class("example/Legacy", annotation={"modid": "Example", "acceptedMinecraftVersions": "[1.7.10]"}),
            "example/Child.class": fixture_class("example/Child", annotation={"modid": "Example|part", "acceptedMinecraftVersions": "[1.7.10]",
                                                                            "dependencies": "required-after:Example"}),
        })
        self.hashes[name] = digest(fixture)
        report = self.convert(selections=[name], combined=self.fake_combined())
        row, = report["originals"]
        self.assertEqual((row["native_id"], row["status"]), ("example", "staged"))
        details = json.loads((self.output / row["report"]).read_bytes())
        self.assertEqual(details["dependencies"]["declared"][0]["scope"], "internal")
        self.assertEqual(details["unresolved"], [])
        with ZipFile(self.output / row["staged_path"]) as output:
            self.assertEqual(json.loads(output.read(PROVENANCE))["legacy_ids"], ["Example", "Example|part"])

    def test_combined_runtime_mismatch_blocks_even_with_preview_opt_in(self):
        report = self.convert(combined=self.fake_combined(missing_client_mod=True), opts=replace(self.options, allow_preview=True))
        self.assertFalse(report["ready"])
        self.assertIsNone(report["combined_checks"])
        self.assertIn("Combined client must load exactly", report["problems"][0])
        self.assertFalse((self.output / "mods").exists())

    def test_observer_cannot_change_candidate_after_reporting_success(self):
        report = self.convert(combined=self.fake_combined(mutate=True))
        self.assertFalse(report["ready"])
        self.assertIn("changed", report["problems"][0])
        self.assertFalse((self.output / "mods").exists())

    def test_preview_without_combined_observation_requires_opt_in(self):
        with self.assertRaisesRegex(InputError, "--pack-oracle"):
            rewrite_pack(self.pack, self.options, self.model, [])
        selection = list(self.versions)[:1]
        report = self.convert(opts=replace(self.options, allow_preview=True, oracle=None), selections=selection)
        row, = report["originals"]
        self.assertTrue(report["ready"])
        self.assertEqual(report["staged_count"], 1)
        self.assertEqual(row["native_id"], "shared_id")
        self.assertIsNone(report["combined_checks"])
        self.assertEqual(self.model.analyses, [self.hashes[selection[0]]])

    def test_cli_does_not_assume_pack_verification(self):
        result = run_cli("rewrite-pack", self.pack, "--oracle", self.runner, "--vineflower", self.options.vineflower,
                         "--api-base", "http://127.0.0.1:9999/v1", "--model", "fake", "-o", self.output)
        self.assertEqual(result.returncode, 1)
        self.assertIn("--pack-oracle", result.stderr)
        self.assertFalse(self.output.exists())
