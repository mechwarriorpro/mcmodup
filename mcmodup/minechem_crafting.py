"""Native machine progression from the two pinned Forge crafting registries."""

from dataclasses import dataclass, replace
import json
import re

from .inputs import InputError
from .minechem_materials import TEMPLATES, chemical_id, observations, vanilla_ids


PARTS = {
    "atomic_manipulator": ("Atomic Manipulator", "AtomicManipulator"),
    "concave_lens": ("Concave Lens", "lens1"),
    "convex_lens": ("Convex Lens", "lens2"),
    "microscope_lens": ("Microscope Lens", "lens3"),
    "projector_lens": ("Projector Lens", "lens4"),
}
REACTOR_OUTPUTS = {"blueprint_projector", "fission_blueprint", "fusion_blueprint", "reactor_casing", "reactor_coil"}
LENSES = tuple(PARTS)[1:]
FINAL_ITEMS = {
    "citem.minechem.itemAtomicManipulator:0": "atomic_manipulator",
    "citem.minechem.itemBlueprint.item.name.blueprintFission:1": "fission_blueprint",
    "citem.minechem.itemBlueprint.item.name.blueprintFusion:0": "fusion_blueprint",
    "citem.minechem.itemChemistJournal:0": "chemist_journal",
    "ctile.container.leadedchest:0": "leaded_chest",
    "v409:0": "microscope", "v410:0": "decomposer", "v411:0": "synthesizer", "v412:0": "blueprint_projector",
    "v414:0": "reactor_casing", "v414:1": "reactor_coil", "v415:0": "chemical_storage",
    **{f"citem.minechem.itemLens:{i}": path for i, path in enumerate(LENSES)},
}
ITEMS_394 = {
    "citem.itemAtomicManipulator:0": "atomic_manipulator",
    "citem.itemBlueprint.item.name.blueprintFission:1": "fission_blueprint",
    "citem.itemBlueprint.item.name.blueprintFusion:0": "fusion_blueprint",
    "citem.itemChemistJournal:0": "chemist_journal",
    "ctile.leadChest:0": "leaded_chest", "ctile.opticalMicroscope:0": "microscope", "ctile.chemicalDecomposer:0": "decomposer",
    "ctile.chemicalSynthesizer:0": "synthesizer", "ctile.blueprintProjector:0": "blueprint_projector",
    "cminechem.FusionWall:0": "reactor_casing", "cminechem.TungstenPlating:1": "reactor_coil", "e0": "test_tube",
    **{f"citem.opticalMicroscopeLens:{i}": path for i, path in enumerate(LENSES)},
}
# The vanilla grid cannot pick between two results for the same ingredients. Keep FINAL's grid
# and substitute ONE ingredient in each collision, only when both ports are loaded.
PAIRED_394 = {
    "atomic_manipulator": ("minecraft:iron_block", "minecraft:copper_block"),
    "chemist_journal": ("minecraft:glass", "minecraft:glass_pane"),
    "concave_lens": ("minecraft:glass", "minecraft:glass_pane"),
    "convex_lens": ("minecraft:glass", "minecraft:glass_pane"),
    "fission_blueprint": ("minecraft:paper", "minecraft:map"),
    "fusion_blueprint": ("minecraft:paper", "minecraft:map"),
}


def asset_paths(namespace: str) -> dict[str, str]:
    return {f"assets/minechem/textures/items/{icon}.png": f"assets/{namespace}/textures/item/{path}.png"
            for path, (_, icon) in PARTS.items()}


@dataclass(frozen=True)
class Craft:
    name: str
    result: str
    count: int
    size: tuple[int, int] | None
    cells: tuple[str | None, ...]

    def json(self, condition: dict | None = None) -> str:
        data = {"category": "misc", "result": {"id": self.result, "count": self.count}}
        if self.size is None:
            data.update(type="minecraft:crafting_shapeless", ingredients=[{"item": item} for item in self.cells])
        else:
            symbols = {item: chr(ord("A") + i) for i, item in enumerate(dict.fromkeys(x for x in self.cells if x))}
            width, height = self.size
            grid = "".join(symbols[item] if item else " " for item in self.cells)
            data.update(type="minecraft:crafting_shaped", pattern=[grid[y * width:(y + 1) * width] for y in range(height)],
                        key={symbol: {"item": item} for item, symbol in symbols.items()})
        if condition:
            data["neoforge:conditions"] = [condition]
        return json.dumps(data, indent=2) + "\n"

    def test_row(self) -> str:
        w, h = self.size or (len(self.cells), 1)
        return f"{self.name};{self.result};{self.count};{w};{h};" + ",".join(item or "_" for item in self.cells)


def crafts(namespace: str, ids: dict[str, str], *, prepaid: bool, reactors: bool) -> tuple[Craft, ...]:
    items = ITEMS_394 if prepaid else FINAL_ITEMS
    trace = observations(f"{'release394' if prepaid else 'final'}-machine-crafting.txt")

    def ingredient(key: str) -> str | None:
        if key == "_":
            return None
        if key in items:
            return f"{namespace}:{items[key]}"
        if re.fullmatch(r"e\d+", key):
            return chemical_id(key, ids)
        vanilla = vanilla_ids().get(key, "-")
        if vanilla.startswith("minecraft:"):
            return vanilla
        raise InputError(f"Unknown Minechem crafting ingredient {key}")

    versions = set()
    distinct = {}
    for key, description in trace.items():
        output, _, ordinal = key.rpartition("/")
        match = re.fullmatch(r"([1-9]\d?);(shapeless|[1-3]x[1-3]);([^;]+)", description)
        if output not in items or not re.fullmatch(r"[1-2]", ordinal) or not match:
            raise InputError(f"Invalid Minechem machine craft: {key}={description}")
        count, shape, inputs = match.groups()
        size = None if shape == "shapeless" else (int(shape[0]), int(shape[2]))
        cells = tuple(ingredient(raw) for raw in inputs.split(","))
        if (int(count) > 64 or not any(cells) or (size and len(cells) != size[0] * size[1]) or
                (not size and (None in cells or len(cells) > 3))):
            raise InputError(f"Invalid Minechem crafting grid: {key}={description}")
        versions.add(output)
        path = items[output]
        name = "convert_chemical_storage" if path == "leaded_chest" and size is None and not prepaid else path
        row = Craft(name, f"{namespace}:{path}", int(count), size, cells)
        if name in distinct and distinct[name] != row:
            raise InputError(f"Conflicting Minechem crafting registrations for {name}")
        distinct[name] = row  # The two identical microscope registrations become one native recipe.
    if len(trace) != 17 or len(distinct) != 16 or versions != items.keys() - ({"v415:0"} if not prepaid else set()):
        raise InputError("Incomplete pinned Minechem crafting registry")
    return tuple(row for name, row in distinct.items() if reactors or name not in REACTOR_OUTPUTS)


def paired_variant(row: Craft, prepaid: bool) -> Craft | None:
    if not prepaid or row.name not in PAIRED_394:
        return None
    original, alternate = PAIRED_394[row.name]
    if original not in row.cells:
        raise InputError(f"Missing shared ingredient in .394 recipe {row.name}")
    return replace(row, name=f"{row.name}_paired", cells=tuple(alternate if item == original else item for item in row.cells))


def project(namespace: str, ids: dict[str, str], *, prepaid: bool, reactors: bool) -> tuple[dict[str, str], dict[str, str]]:
    files = {}
    locales = {}
    for path, (label, _) in PARTS.items():
        locales[f"item.{namespace}.{path}"] = label
        files[f"src/main/resources/assets/{namespace}/models/item/{path}.json"] = json.dumps({
            "parent": "minecraft:item/generated", "textures": {"layer0": f"{namespace}:item/{path}"},
        }, indent=2) + "\n"
    data = f"src/main/resources/data/{namespace}"
    final_loaded = {"type": "neoforge:mod_loaded", "modid": "minechem_chemistry"}
    for row in crafts(namespace, ids, prepaid=prepaid, reactors=reactors):
        variant = paired_variant(row, prepaid)
        condition = {"type": "neoforge:not", "value": final_loaded} if variant else None
        files[f"{data}/recipe/{row.name}.json"] = row.json(condition)
        if variant:
            files[f"{data}/recipe/{variant.name}.json"] = variant.json(final_loaded)
    trace = f"{'release394' if prepaid else 'final'}-machine-crafting.txt"
    files[f"{data}/mcmodup/{trace}"] = (TEMPLATES / trace).read_text(encoding="utf-8")
    return files, locales


def check_name(prepaid: bool) -> str:
    return "MachineCraftingChecks394" if prepaid else "MachineCraftingChecksFinal"


def checks(package: str, test_namespace: str, namespace: str, ids: dict[str, str], *, prepaid: bool, reactors: bool) -> str:
    rows = []
    for row in crafts(namespace, ids, prepaid=prepaid, reactors=reactors):
        variant = paired_variant(row, prepaid)
        rows.append(f"        new Probe({json.dumps(row.test_row())}, {json.dumps(variant.test_row()) if variant else 'null'})")
    return ((TEMPLATES / "MachineCraftingChecks.java").read_text(encoding="utf-8").replace("@PACKAGE@", package)
            .replace("@TEST_NAMESPACE@", test_namespace).replace("@NAMESPACE@", namespace).replace("@CLASS@", check_name(prepaid))
            .replace("@PREFIX@", "release394" if prepaid else "final").replace("@CASES@", ",\n".join(rows)))


def features(prepaid: bool) -> dict[str, str]:
    prefix = "release394" if prepaid else "final"
    return {f"{prefix} measured machine crafting and exclusive paired recipes": f"{prefix}machinecraftingmatchesforge"}
