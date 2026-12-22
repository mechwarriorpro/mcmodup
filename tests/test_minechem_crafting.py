import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from mcmodup import minechem_crafting as crafting, minechem_materials as materials
from mcmodup.inputs import InputError


FINAL = "minechem_chemistry"
RELEASE_394 = "minechem_chemistry_394"


def ids(namespace):
    return {f"e{i}": f"{namespace}:element_{i}" for i in range(114)}


def signature(craft):
    return craft.size, craft.cells if craft.size else tuple(sorted(craft.cells))


class MinechemCraftingTests(unittest.TestCase):
    def test_original_progression_and_local_ingredients(self):
        for prepaid, ns in ((False, FINAL), (True, RELEASE_394)):
            with self.subTest(prepaid=prepaid):
                trace = materials.observations(f"{'release394' if prepaid else 'final'}-machine-crafting.txt")
                self.assertEqual(len(trace), 17)
                rows = {r.name: r for r in crafting.crafts(ns, ids(ns), prepaid=prepaid, reactors=True)}
                self.assertEqual(len(rows), 16)
                self.assertEqual(rows["atomic_manipulator"].cells, ("minecraft:piston",) * 4 + ("minecraft:iron_block",) + ("minecraft:piston",) * 4)
                for machine in ("synthesizer", "decomposer"):
                    self.assertEqual(rows[machine].cells[4], f"{ns}:atomic_manipulator")
                    self.assertIn("minecraft:iron_ingot", rows[machine].cells)
                self.assertEqual(rows["microscope"].cells[1], f"{ns}:microscope_lens")
                self.assertEqual(rows["microscope_lens"].size, (1, 3))
                self.assertEqual(rows["projector_lens"].size, (3, 1))
                self.assertEqual(rows["reactor_casing"].count, 16)
                self.assertEqual(rows["reactor_casing"].cells[1], f"{ns}:element_{82 if prepaid else 81}")
                self.assertEqual(rows["reactor_coil"].count, 16)
                self.assertEqual(rows["chemist_journal"].cells, ("minecraft:book", "minecraft:glass"))
                self.assertEqual(rows["fission_blueprint"].cells, ("minecraft:paper", "minecraft:diamond"))
                if prepaid:
                    self.assertEqual(rows["test_tube"].cells[3:6], ("minecraft:glass_pane", None, "minecraft:glass_pane"))
                    self.assertNotIn("convert_chemical_storage", rows)
                else:
                    self.assertEqual(rows["convert_chemical_storage"].cells, (f"{ns}:chemical_storage",))
                    self.assertNotIn("test_tube", rows)
                alone = crafting.crafts(ns, ids(ns), prepaid=prepaid, reactors=False)
                self.assertEqual({r.name for r in alone}, rows.keys() - crafting.REACTOR_OUTPUTS)

    def test_every_colliding_grid_has_only_one_active_result(self):
        final = {signature(row) for row in crafting.crafts(FINAL, ids(FINAL), prepaid=False, reactors=True)}
        later = crafting.crafts(RELEASE_394, ids(RELEASE_394), prepaid=True, reactors=True)
        self.assertEqual({row.name for row in later if signature(row) in final}, crafting.PAIRED_394.keys())
        self.assertTrue(final.isdisjoint(signature(crafting.paired_variant(row, True) or row) for row in later))
        files, strings = crafting.project(RELEASE_394, ids(RELEASE_394), prepaid=True, reactors=True)
        recipes = f"src/main/resources/data/{RELEASE_394}/recipe"
        original = json.loads(files[f"{recipes}/atomic_manipulator.json"])
        coexist = json.loads(files[f"{recipes}/atomic_manipulator_paired.json"])
        self.assertEqual(original["neoforge:conditions"][0]["value"], coexist["neoforge:conditions"][0])
        self.assertEqual(original["pattern"], coexist["pattern"])
        self.assertIn({"item": "minecraft:copper_block"}, coexist["key"].values())
        self.assertEqual(strings[f"item.{RELEASE_394}.atomic_manipulator"], "Atomic Manipulator")

    def test_rejects_bad_shapes_and_conflicting_duplicates(self):
        trace = materials.TEMPLATES / "final-machine-crafting.txt"
        text = trace.read_text(encoding="utf-8")
        vanilla = (materials.TEMPLATES / "vanilla-material-ids.txt").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as temp, patch.object(materials, "TEMPLATES", Path(temp)):
            (Path(temp) / "vanilla-material-ids.txt").write_text(vanilla, encoding="utf-8")
            for bad in (text.replace("1;3x3;v33", "1;2x3;v33", 1), text.replace("v409:0/2=1;", "v409:0/2=2;"),
                        text.replace("v339:0", "cUnregisteredMaterial:0", 1)):
                (Path(temp) / trace.name).write_text(bad, encoding="utf-8")
                with self.assertRaises(InputError):
                    crafting.crafts(FINAL, ids(FINAL), prepaid=False, reactors=True)

    def test_final_numeric_ids_are_not_modern_monster_drops(self):
        self.assertEqual(materials.item_id("v409:0", FINAL, {}, prepaid=False), f"{FINAL}:microscope")
        self.assertEqual(materials.item_id("v414:0", FINAL, {}, paired=True, prepaid=False), f"{FINAL}:reactor_casing")
        self.assertIsNone(materials.item_id("v414:0", FINAL, {}, prepaid=False))
        self.assertEqual(materials.item_id("v409:0", RELEASE_394, {}), "minecraft:prismarine_shard")
        self.assertEqual(materials.item_id("v414:0", RELEASE_394, {}), "minecraft:rabbit_foot")
