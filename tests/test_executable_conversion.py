"""No JVM needed for the original-only executable eligibility and staging gates."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from mcmodup.executable_conversion import PROVENANCE, analyze
from mcmodup.inputs import InputError
from mcmodup.native_pack import inventory, plan, stage
from mcmodup.runtime import InstanceRuntime
from test_cli import run_cli
from test_native_pack import native, setup_platform
from test_pack import fixture_class, jar
from test_recipe_conversion import RecipeClass, MOD


SERVER = "net/minecraft/server/MinecraftServer"
LABEL = "mods/Original.jar"
HELPER = "fixtures/StillOriginal"


class ExecutableConversionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source, self.target, self.out = (self.root / name for name in ("legacy", "modern", "pack"))
        setup_platform(self.source, "1.7.10")
        setup_platform(self.target)

    def archive(self, *, missing_api=False, invalid_handler=False, **members):
        root = RecipeClass("MultiClass", source_version="1.7.10")
        root.call(0xb8, SERVER, "func_71276_C", f"()L{SERVER};")
        root.opcode(0x57)  # pop the example server handle
        if missing_api:
            root.call(0xb8, SERVER, "unknownHook", "()V")
        if invalid_handler:
            root.method("init", "()V", {MOD[:-1] + "$EventHandler;": {}})
        else:
            root.init("1.7.10")
        return jar(self.source / LABEL, **{f"{root.name}.class": root.bytes(),
                                           f"{HELPER}.class": fixture_class(HELPER), **members})

    def test_picks_the_entrypoint_and_all_original_classes_without_mod_specific_rules(self):
        artifact = self.archive()
        conversion = analyze(artifact, "1.7.10")
        evidence = conversion.report()
        self.assertEqual(evidence["entrypoint"], "fixtures/LiteralRecipes")
        self.assertEqual(evidence["original_classes"], ["fixtures/LiteralRecipes", HELPER])
        self.assertEqual(evidence["bridged_members"], [f"{SERVER}#func_71276_C()L{SERVER};"])
        self.assertTrue(evidence["preview"])
        self.assertFalse(evidence["parity_verified"])
        native(self.target, "mods/Native.jar", "multiclass")
        state = inventory(self.source, self.target, original_only=True, allow_executable_preview=True)
        self.assertFalse(state.providers)
        self.assertFalse(plan(state, [LABEL]).report["ready"])
        self.assertFalse(plan(state, [LABEL], output_pack=True).report["ready"], "Launcher-only target is not enough to compile")
        runtime = InstanceRuntime("neoforge-server")
        with patch("mcmodup.native_pack.instance_runtime", return_value=runtime):
            update = plan(state, [LABEL], output_pack=True)
        report = update.report
        self.assertTrue(report["ready"], report["problems"])
        self.assertEqual(report["mode"], "automatic-executable-preview")
        self.assertFalse(report["parity_verified"] or report["gameplay_verified"])
        self.assertIsNone(report["files"][0]["sha256"], "Do not predict a generated binary's checksum before linking")
        with patch("mcmodup.native_pack.executable.build", side_effect=InputError("unsupported adapter")):
            with self.assertRaisesRegex(InputError, "unsupported adapter"):
                stage(update, self.out)
        self.assertFalse(self.out.exists())

    def test_rejects_unknown_api_annotation_and_resources_without_output(self):
        for options, reason in (({"missing_api": True}, "unknownHook"), ({"invalid_handler": True}, "no executable bridge for handler"),
                                ({"META-INF/services/loader.hook": "example"}, "no executable resource mapping"),
                                ({"META-INF/MANIFEST.MF": "Manifest-Version: 1.0\nFMLAT: sample_at.cfg\n"}, "unsupported manifest hook or attribute 'FMLAT'"),
                                ({"fixtures/CON.class": fixture_class("fixtures/CON")}, "safe filesystem path")):
            with self.subTest(options=options):
                original = self.archive(**options)
                before = original.read_bytes()
                with self.assertRaisesRegex(InputError, reason):
                    analyze(original, "1.7.10")
                state = inventory(self.source, self.target, original_only=True, allow_executable_preview=True)
                report = plan(state, [LABEL], output_pack=True).report
                self.assertFalse(report["ready"] or report["files"])
                self.assertIn(reason, " ".join(report["problems"]))
                self.assertFalse(self.out.exists())
                self.assertEqual(original.read_bytes(), before)

    def test_conversion_is_never_implicit_or_a_native_fallback(self):
        self.archive()
        result = run_cli("update-pack", self.source, "--target", self.target, "--allow-executable-preview")
        self.assertEqual(result.returncode, 1)
        self.assertIn("with --original-only", result.stderr)
        state = inventory(self.source, self.target, original_only=True)
        self.assertFalse(plan(state, [LABEL], output_pack=True).report["ready"])
        with self.assertRaisesRegex(InputError, "separately from --allow-recipe-preview"):
            inventory(self.source, self.target, original_only=True, allow_recipe_preview=True, allow_executable_preview=True)

    def test_generated_executable_preview_is_not_a_replacement_provider(self):
        self.archive()
        native(self.target, "lib/Generated.jar", "multiclass", more={PROVENANCE: "{}"})
        state = inventory(self.source, self.target)
        self.assertNotIn("multiclass", state.providers)
        self.assertFalse(plan(state, [LABEL], output_pack=True).report["ready"])
