# One-JAR legacy gameplay testbed

This is an **incomplete native preview for Minecraft 1.21.1 and NeoForge 21.1.267**, not a replacement for the original mods. It combines the two Minechem previews, the ICBM and Atomic Science previews, and the GeoStrata preview into one ordinary mod JAR. The two Minechem releases keep separate items, blocks, recipes and saved inventories. No Connector, old Forge, Universal Electricity, DragonAPI, or additional mod JAR is needed to try these scenarios.

## Build and install

From the repository root, with **Python 3.11+ and a full JDK 21** on `PATH` or configured in `JAVA_HOME`:

```sh
python -m mcmodup build-legacy-testbed --fetch-originals --allow-preview-ports -o ports/legacy-testbed
```

Use a new output directory. The command downloads the four checksum-pinned originals into temporary storage, builds and runs the component GameTests, and writes:

- `mcmodup-legacy-testbed-1.21.1.jar` — the only file to put in the `mods` folder of a **fresh NeoForge 21.1.267 instance**.
- `testbed-report.json` — component coverage, limitations, original class inventory, and the output SHA-256. Not a mod file.

If you already have the original files, you can supply them instead of downloading them:

```sh
python -m mcmodup build-legacy-testbed \
  'Minechem-1.6.4-5.0.5.FINAL.jar' \
  'Minechem-1.7.10-5.0.5.394.jar' \
  'Voltz_Server_v3.0.0c.zip' \
  'GeoStrata 1.6 v23b.zip' \
  --allow-preview-ports -o ports/legacy-testbed
```

Use the full Voltz server ZIP, not a directory containing extracted JARs. A first Gradle build still needs network access for the wrapper, NeoForge and Minecraft dependencies. The original files are not modified. The CI workflow builds the same private-use JAR from the pinned inputs, boots it alone in a dedicated server, and runs staged tests against that JAR. No private-use GeoStrata assets or packaged derivative archive are published by CI.

Do not install the old mods or the separate native previews alongside this JAR. Start a fresh 1.21.1 world. Pre-1.21.1 save migration is outside this preview’s scope. Review the notices inside the JAR and keep the output private unless you have permission to redistribute the original assets and adaptations.

## Try the gameplay in a fresh creative world

- **Minechem:** Place `minechem_chemistry:decomposer` and `minechem_chemistry_394:decomposer` apart and put an iron ingot in each. Place a Creative FE Supply (`atomic_thermometer:creative_fe_supply`) next to each one. Compare the separately namespaced iron tubes and the input/energy behavior. Both Synthesizers select templates in a ghost grid and charge only when output is taken. The [FINAL workflow below](#minechem-final-synthesizer) and [.394 workflow](usage-examples.md#minechem-505394-machine-preview) differ in slot layout, charge, and batch behavior. Each release has its own microscope, journal and [upgradeable Polytool](#minechem-polytool).
- **ICBM:** Place a Launcher Base, a matching Launcher Screen beside it, and a matching Launcher Frame on another side of the base. Keep the block directly above the base open. Mark a block at least ten blocks away with a Target Designator, use the designator on the screen, and insert a Training Missile into the base. Charge the screen with the Creative FE Supply (or right-click the screen with a lightning rod in creative). Apply a redstone pulse to the screen, or sneak-use the screen with an empty hand. Use a nearby target in loaded chunks. Training missiles do not destroy blocks. A nearby powered Anti-Air Turret loaded with iron nuggets can intercept a missile; the Gun and Laser Turrets instead look for hostile mobs. Gun Turrets use iron nuggets and FE, while lasers need FE only.
- **Atomic Science and AutoBuilder:** Place a Creative Builder (`atomic_thermometer:creative_builder`) in a clear loaded area. Use it with an empty hand in creative to build an accelerator ring two blocks above it. Sneak-use builds the larger ring. Rotation follows the builder's facing. Leave at least 15×15 blocks clear for the larger blueprint and keep all three ring layers unobstructed. Insert a stack of cobblestone and one or more Empty Cells into the Particle Accelerator by using each item on it. Supply redstone power from the side. A Creative FE Supply can power it normally; for a shorter creative test, use a lightning rod on the accelerator to enable the fast creative beam feed. Let the beam accumulate 125 mg, then sneak-use the accelerator with an empty hand to collect the cell. An empty-hand use without sneaking shows status, stored FE and collected mass. The fast mode must be enabled again after reload.
- **GeoStrata:** Search for Cave Crystals in the GeoStrata creative tab or explore newly generated caves. Cave Crystals drop matching shards. Four shards and three stone slabs make a Crystal Lamp. A matching lamp, redstone block, glowstone, two obsidian and a gold block make the corresponding Potion Crystal. For example, a light-blue Potion Crystal applies Speed nearby, while a white Cave Crystal clears effects. The decorative lamps don't apply auras.

The Creative FE Supply has no survival recipe and is for testing. In creative, use a compatible chargeable item on it to charge that item. Ordinary FE suppliers from other NeoForge mods can feed supported machines; legacy RF/UE integrations are not provided.

## Minechem survival crafting

Both releases' Decomposer and Synthesizer use **iron ingots** and their own **Atomic Manipulator**. Craft the Decomposer as `III / IAI / IRI` and the Synthesizer as `IRI / IAI / IDI` (`I` iron ingot, `A` local manipulator, `R` redstone dust, `D` diamond). Craft the microscope lens by stacking convex, concave, convex; craft the microscope as `_LI / _PI / III` (`_` empty, `L` local microscope lens, `P` glass pane). For a concave lens, use `G_G / GGG / G_G`; for a convex lens, use `_G_ / GGG / _G_`.

| Ingredient in a shared grid | FINAL or .394 installed alone | .394 with FINAL installed (including this JAR) |
| --- | --- | --- |
| Atomic Manipulator center, surrounded by eight pistons | Iron block | Copper block |
| `G` in the basic lenses and the second ingredient with a book for a Chemist's Journal | Glass block | Glass pane |
| Blank ingredient in a blueprint, with a diamond or diamond block | Paper | Empty Map |

The blueprints and reactors require a linked or one-JAR build. FINAL always uses its original inputs. The six .394 alternatives let the same crafting table reach both releases without either recipe taking the other's result. The two machines use the original iron recipes even when both releases are present. The recipes and their limits are [measured separately](legacy-parity.md#machine-crafting-and-progression).

## Minechem FINAL synthesizer

1. Make an **Atomic Manipulator** from eight pistons around an iron block. For the Synthesizer, use `IRI / IAI / IDI`, with iron ingots (`I`), redstone dust (`R`), the manipulator (`A`), and a diamond (`D`). This recipe belongs to `minechem_chemistry`, not .394.
2. Copy chemicals from the cursor into the upper 3×3 ghost grid: left-click adds the held count, right-click adds one, and an empty cursor clears the cell. For iron, copy a stack of exactly **16 iron tubes** into any one ghost slot. Or inspect an iron ingot with a FINAL Chemist's Journal in the microscope, select the discovery in the held journal, then put the book into the Synthesizer's left slot. Taking the journal back clears the template, not the stored ingredients.
3. Add the **real** tubes in the nine storage slots below the grid. Connect an FE supply; FINAL holds up to **1,022,220 FE** and receives up to **200 FE per transfer**. With at least **10,000 FE** and 16 real tubes (split among storage slots if needed), take the iron ingot. There's no timed job, redstone-dust fuel slot, or cost for previewing the item.
4. For multi-item recipes, **shift-click** to make complete batches. For example, a stone batch is seven stone for 500 FE, one silicon tube, and two oxygen tubes (silicon in the top-left ghost slot, oxygen directly below). Like the original, a regular click pays those inputs and charge per stone withdrawn. Shift-click won't spend resources on results that can't fit.

Sided item insertion can reach storage while idle; once ready, non-top faces show the result and the top still shows storage. Withdrawal automation defaults to off. To allow it, set `allowAutomation = true` in the configuration file `minechem_chemistry-synthesis.toml` for the world, then reload the world. This option is independent of .394. The journal and ghosts are never automation slots. Keep a backup and empty any earlier preview Synthesizers before upgrading; the timed-preview block entity data is not migrated.

### .394 power and machine settings

With the world stopped, edit the `.394` server config under the instance's `config` directory, or put a world-specific copy in `<world>/serverconfig`.

- `minechem_chemistry_394-power.toml`: `enable = false` makes .394 decomposition, synthesis and fission free. Fusion still requires **more than** its configured cost in storage, but doesn't spend it. The file also sets the FE receive packet, four storage limits and the process costs. The original key `costSythesisMultiplier` retains its spelling. A .394 wall holds one packet, sends it to a linked core when it has room, and spends only the accepted amount in paid mode.
- `minechem_chemistry_394-machines.toml`: `allowAutomation = false` stops item insertion and extraction through .394 Synthesizer faces and linked reactor walls. Their menus, the Decomposer's ports, and FE are unchanged. With automation on, a fission wall accepts input on all faces except the bottom, which supplies output. A fusion wall takes the left input from north or south and the right input from east or west; only its bottom supplies output. A detached wall or the .394 core itself cannot transfer items by pipe.
- `decomposeFluidChemicals = false` in the same machine file leaves .394's chemical fluids registered, fillable and drainable, but prevents the Decomposer from processing them. Vanilla water and lava still decompose from the tank, and chemical-filled buckets still use their item recipes.

Both machine switches default to `true`. None of these settings changes FINAL. See the [Forge configuration replay](legacy-parity.md#394-power-and-machine-settings) for trigger and payment boundaries.

## Minechem chemical gameplay

| | 5.0.5 FINAL · `minechem_chemistry` | 5.0.5.394 · `minechem_chemistry_394` |
|---|---|---|
| Recovered tubes | 113 elements, 147 molecules | 113 elements, 173 molecules |
| Decomposer | 347 mapped rules. Includes per-item chance rolls and the original buffered emission. Plain water conversion retains the strict 144 mB boundary. | 1,147 mapped rules. Includes chance, alternatives and weighted recursion. Pays 1,000 FE on intake; the saved 5,000 mB tank accepts one local chemical fluid, water, or lava. |
| Synthesizer | 301 ordered registrations, including a recipe above the original capacity. Regular and bulk withdrawal have distinct costs. | 399 recipes, including both sides of the leucine/isoleucine tie. A regular click takes one batch; bulk only pays for batches that fit. |
| In-game effects | 147 original drink outcomes; 36 coating and 23 food-matching profiles. A new food dose replaces the old one. | 52 effect profiles, also eligible to coat and spike with settings enabled. A new food dose appends. |

- **Drink:** Hold a molecule tube and use it to drink. Sucrose gives Speed II for 50 seconds in FINAL and 20 seconds in .394. The molecule named Asprin in the original clears eligible effects and adds Regeneration. These are effects from the game, not real-world chemical properties.
- **Coat a sword:** Craft a sword with one eligible tube. The resulting sword preserves its damage and existing components; its tooltip lists the coating. Direct melee hits apply the same release's effects to the target. Throwing a projectile while holding a coated sword does not apply the coating.
- **Spike food:** Craft a piece of food with one eligible tube. The item keeps its normal food properties. Eating it applies the saved dose or doses when the eating animation finishes. Extra crafting ingredients and mixing treatments across releases are rejected. Coatings and .394 food store up to 16 doses per item.
- **Settings:** For .394, `minechem_chemistry_394-effects.toml` in the server config has `swordEffects`, `foodSpiking` and `recreationalChemicalEffects`. They default to `true` and don't change FINAL. Edit with the world stopped and reload it.
- **Stochastic materials:** Try gravel in FINAL or white stained glass in .394. The microscope's example yield is not a promise. In .394, 1,000 mB water yields two hydrogen and one oxygen, while 250 mB lava can produce different pairs or no output. Chance misses consume their input; .394 also pays its normal charge.

## Minechem fluids and storage

- **.394 tank:** Use an iron vial on the .394 Decomposer in survival. It returns an empty tube and puts **125 mB** into the tank. Open it with an empty hand to see the volume and fluid name. With 1,000 FE, it consumes that volume and emits one iron tube. Buckets and compatible NeoForge fluid handlers also work. The tank holds **5,000 mB of one fluid**, which survives reloading the world. The fluid can't come from FINAL's namespace.
- **.394 sources:** Craft an empty test tube with three glass panes in a `P P /  P ` pattern. Use eight identical filled tubes on a block face with free space next to it to place one chemical source. Use eight empty tubes on a source to recover it, or fill a bucket. Eight identical tubes and an empty bucket make a chemical bucket in a crafting table; the reverse craft returns eight tubes and the bucket. Vanilla water is the exception: a water bucket crafts into tubes, but the forward craft doesn't work. Radioactive fluid can affect entities on contact.
- **.394 dispensers:** Face a vanilla dispenser into empty space. Load either a chemical bucket or **eight matching filled .394 tubes** (they can be split across slots) and give it a redstone pulse. It places one source and returns the empty containers. Pulse it again with an empty bucket or eight empty tubes to recover a source; collection cannot turn flowing chemical into a full bucket. Empty buckets still collect vanilla water normally. Tubes and filled chemical buckets are not spent against a blocked target or from a short tube payment.
- **.394 fluid reactions and fuel:** Gases rise, liquids fall and solid chemical sources stay in place. Matching fluids can react on contact; a dropped chemical bucket also reacts if it touches vanilla water and the fluid at its center matches a reaction pair. For example, the lithium-fluid and water pair produces hydrogen above and lithium hydroxide below when both are sources. The settings `reactionFluidMeetFluid` and `reactionItemMeetFluid` in `minechem_chemistry_394-fluid-reactions.toml` under the world's `serverconfig` directory default to `true`. In-game TNT fluid ignition near fire or lava is independent. Carbon tubes burn for **200 ticks** in a furnace; the other measured tube fuels are listed in the [parity notes](legacy-parity.md#394-fluid-automation-and-reactions). Filled chemical buckets are not furnace fuels.
- **FINAL tank:** Only vanilla water enters the decomposition path. Its registered chemical fluids are not placeable and have no local buckets; separate unconverted chemical fills are transient and cannot be drained.
- **Shielding:** Put eight **same-release lead tubes** around a vanilla chest to make a nine-slot Leaded Chest. FINAL also accepts a Chemical Storage cabinet as a conversion ingredient. Keep radioactive tubes in shielded storage to pause their clocks. The .394 server config `minechem_chemistry_394-matter.toml` controls lifetime percentage, decay in safe machine menus, and on-contact fluid effects.
- **Radiation warnings:** When overdue uranium becomes protactinium in an exposed slot, chat reports the change. FINAL uses a one-second scan; .394 checks on each server tick and reports elapsed time. The held cursor defers the scan but isn't safe storage: placing the stack in your hotbar can make it decay immediately. Use the leaded chest to pause the clock. Synthesis and fission menus reduce the dose; fusion prevents it without suppressing the warning. In the .394 matter config, `decaySafeMachines=true` ages the decomposer's slots while its menu is open; switch it to `false` to shield those slots.

- **.394 flow:** A denser fluid can replace a lighter one; a falling liquid can also displace flowers, snow layers and cobwebs and leave their drops. Containers, waterlogged blocks and unknown third-party fluids are protected. An overdue radioactive source keeps its stored clock until you collect it.

[Original measurements and remaining differences](legacy-parity.md#minechem-feature-slice-fluids-decay-and-storage) cover bucket collisions, [menu shielding and decay](legacy-parity.md#decay-in-player-and-machine-inventories), and the original behavior still missing from the preview.


## Minechem uranium in new worlds

In a **fresh Overworld**, look for each release's Uranium Ore among ordinary stone, starting around Y0–49. That's the range of the attempt origins, not a guarantee of ore at every height. The preview does not replace granite, deepslate, air or other ores. Use an iron-tier pickaxe in the preview, then process the block in the matching release’s Decomposer for **48 local uranium tubes**.

With the world stopped, edit `minechem_chemistry-worldgen.toml` (FINAL) or `minechem_chemistry_394-worldgen.toml` (.394) under the instance's `config` directory. To override the setting for one world, copy the file into that world's `serverconfig` directory and edit it there. Each file defaults to:

```toml
generateOre = true
uraniumOreDensity = 5
uraniumOreClusterSize = 3
```

`generateOre = false` disables only that release. `uraniumOreDensity` is attempts minus one (allowed range **−1 to 64**). Each attempt rolls size **0 through `uraniumOreClusterSize + 9`** (allowed setting range **−9 to 32**). The cluster-size cap keeps veins within the chunk and its neighbours. Changes affect newly generated chunks only. With both releases loaded, .394 uses a separate deterministic stream so both ores can generate. See the [original Forge replays and native differences](legacy-parity.md#minechem-uranium-generation).

**Ore interop:** FINAL can craft one tagged `c:ores/uranium` item into one FINAL ore, except the .394 ore. Set `uraniumOreCraftable = false` in `config/minechem_chemistry-crafting.toml` and restart to remove that recipe without affecting either ore block. The .394 Decomposer instead supports compatible tagged uranium forms and selected other ores; for example, a tagged uranium ore in netherrack gives 96 local uranium tubes. [See the measured forms and priorities](legacy-parity.md#uranium-crafting-and-ore-tags).

## Minechem Polytool

1. Take the **Polytool** from the corresponding creative tab, or synthesize it. The shaped template is four stacks of **64 diamond molecule tubes** (`m69`, not vanilla diamonds), in the north, south, east and west cells of the 3×3 grid. Add four real stacks in storage and pay **600,000 FE in FINAL** or **60,000 FE in .394** for one tool.
2. Hold the tool in your main hand and right-click in the air. Pick up **64 tubes of one eligible element from that same release**, then left-click the infusion slot. A successful infusion consumes the stack and adds one saved rank. **.394** can also shift-click a full stack from its inventory; **FINAL** can't. The tool stays locked in the opening hotbar slot. Partial stacks, wrong-release tubes and alloys that would take a stat to zero or below don't spend anything.
3. Try **Aluminium**: a base tool has speed 8; one stack changes log/axe speed to 16 and ore and shovel speed to 4. A second stack would take two stats to zero and is rejected. **Vanadium** can go to rank 3 on a fresh tool, raising log speed to 32. There are 15 alloy types in each release. FINAL's measured cobweb-based sword stat stays 8; .394's displayed sword stat and melee modifier respond to blade alloys. Both retain iron-tier harvesting and don't wear during ordinary mining or melee.
4. In **survival**, try **Iron** for one adjacent matching ore per rank. In **.394**, add **Carbon** before using Iron on coal or diamond deposits: without Carbon, the extra blocks break but yield no items. One Carbon rank restores their drops, and higher ranks can yield extra coal or diamonds. **Bromine** converts gold ore into ingots and **Chromium** can recolor wool. These drop effects don't apply to newer deepslate or Nether ore variants.
5. Try **Sodium** for a chance to place a torch at your feet when mining (only below brightness 12 in .394), **Fluorine** to restore hunger, **Nickel** to pull nearby drops toward you, and **Mercury** for a chat warning about lava below the mined block. **Oxygen** restores air, and **Sulfur** ignites a melee target. Hover over the infusion slot with an eligible stack to see what its module does. Ranks are capped at 64 per element.
6. **FINAL only:** Infuse Lithium for a receive-only NeoForge FE item capability. In the one-JAR testbed, use the Lithium-infused tool on a **Creative FE Supply** while in creative mode to transfer up to 20,000,000 FE per click. An ordinary NeoForge charger that supports the item capability works with the standalone tool. Each unit received stores one charge per Lithium rank, capped at 2,147,483,647. Above 10,000,000 stored charge, it adds the logarithmic melee bonus shown in the tooltip. **.394 rejects Lithium for infusion and never accepts item FE.**

7. **Combat and carried modules:** Try **Boron** against spiders, **Silver** against Endermen, **Neon** for brief night vision, or **Helium** to lift the last target while carrying the tool. **Gold** has a rare lightning roll while carried. When it fires, it can charge compatible carried FE items, but will not charge the Lithium Polytool.

Both infusers animate the installed elements around the tool. .394's **?** button opens the help text. The port uses the original item and screen textures but modern menus, block tags and combat. FINAL's old Lithium code could crash on a charge read; the FE adapter deliberately doesn't reproduce that bug. Ranks and charge are saved on these new items, not imported from old worlds. See the [original measurements and native differences](legacy-parity.md#verified-minechem-feature-slice-polytool).

## Minechem blueprint projectors and reactors

Use a projector, blueprint and reactor blocks from the **same release**. Follow the [survival recipes above](#minechem-survival-crafting) for the lenses and the blank blueprint ingredient. A diamond selects a Fission Blueprint; a diamond block selects a Fusion Blueprint.

1. Place the Blueprint Projector while looking toward a clear site, then insert a blueprint. The first unfinished vertical slice appears as replaceable ghost blocks. Fill the ghosts with matching Reactor Casings and Coils one slice at a time. The **5×5×5 fission** shell uses 98 coils; the **13×5×13 fusion** structure uses 181 casings and 241 coils. Leave required air cells and the core location empty. Retrieving the blueprint clears its ghosts, not placed blocks. When the structure is ready, the projector forms the core. Use the core or a linked wall to open it.
2. **FINAL:** For fission, put fluorine in the input and a uranium tube in the fuel slot. On an eligible tick it consumes one of each and yields two beryllium tubes. For fusion, place hydrogen in both input slots and a Nether Star in the fuel slot. The first successful batch yields helium and changes the fuel into a Fusion Star; repeat use adds wear. Neither core takes FE in this release.
3. **.394:** Supply FE to a core or linked reactor wall. By default, a core holds 100,000 FE and a wall holds 100 FE; both accept up to 100 FE per receive call. Fluorine fission costs 900 FE, payable at exactly 900. Hydrogen plus hydrogen fusion costs 200 FE but starts only **above** 200. With an open output, lithium yields two hydrogen tubes in .394; FINAL consumes the lithium and uranium without producing a tube.

[Exact-runtime comparison](https://github.com/mechwarriorpro/mcmodup/actions/runs/44486851624): the Forge probes matched both full blueprint grids, measured the fission ghost slices (25 then 16), removed the blueprint, built a core, and exercised each release’s distinct reaction and cost rules. The native build uses these shapes and rules but deliberately doesn't overwrite an occupied core location, load remote chunks, or overflow a native item stack. It imports original menu textures and sound, not the original animated projector renderer or menu tabs.

## Verified build

The [pinned Forge jobs](https://github.com/mechwarriorpro/mcmodup/actions/runs/51027254523) re-observed both crafting registries (17 rows per release), 466 .394 ore-dictionary rows, and 37 custom .394 power controls, including wall buffering. The [later .394 run](https://github.com/mechwarriorpro/mcmodup/actions/runs/51029955585/job/157551123962) also matched 102 automation and fluid-setting observations. The original replays exercised the two releases' distinct synthesis and extraction behavior. In .394, either regular click took 16 stone for 300 RF; shift-click took 48 for 900 RF. With room for only 16 stone, the old menu still spent 900 RF. The native menu fixes that loss.

The [standalone NeoForge boots](https://github.com/mechwarriorpro/mcmodup/actions/runs/51029955393/job/157551123550) passed all 11 original progression grids per release. The [linked pack run](https://github.com/mechwarriorpro/mcmodup/actions/runs/51029955405/job/157551123258) checked the original and paired recipes, plus continued mod isolation alongside unmodified Multipart and CodeChickenLib.

The [one-JAR run](https://github.com/mechwarriorpro/mcmodup/actions/runs/51029955404/job/157551123264) for `0815502` passed **100 component GameTests, 87 staged tests, and 24 tests across three config boots** on NeoForge 21.1.267. The JAR booted by itself on a stock server. The settings boots disabled FINAL's uranium conversion without removing either ore. Paid and free .394 profiles checked FE costs, packets, capacities and wall transfer. With item automation and chemical-fluid decomposition disabled, the tests checked all Synthesizer and reactor faces, confirmed that manual synthesis and item decomposition still worked, and saved, reloaded and drained unprocessed iron fluid.

The connected client rendered both Polytool orbits, opened .394's help tab, synced Neon applied by an actual survival hit in each release, and synced a 125 mB iron fill. It also moved an overdue stack from a leaded chest to its cursor and then its hotbar, receiving three protactinium tubes and the localized warning. That JAR's SHA-256 was `a0776a3d7b6cc820bc0088ff60757a94707050fba9425a402a9423ccb9de7c74` (linked FINAL `1.3.17-partial`, .394 `1.4.20-partial`). Use the report beside your own build for its hash. These runs do not establish full parity or an original-client visual match.

## What is still missing

| System | Current boundary |
|---|---|
| Minechem FINAL and .394 | Mapped materials and molecules, release-local treatments and decay, leaded storage, uranium veins and ore tags, synthesis, Polytool infusion/mining/combat, journals, projectors and reactors. .394 adds dispenser exchanges, contact reactions, displacement and tube fuels. **Not all Minechem features.** More ore forms, optional fluids and integrations, original rendering, other world behavior, machines and progression are incomplete. |
| ICBM | Three tier capacities and range limits, two missile types, and AA/gun/laser turrets. No modular missile assembler, full payload catalog, mounted railgun, legacy networking/GUI, or original flight physics. Recipes, models, loaded-area flight and Sentry combat are adapted. |
| Atomic Science | Planar electromagnet loop, redstone/FE gates, visible beam and saved antimatter output; also the earlier heat, thermometer, funnel and turbine preview. No particle collisions, dark matter, legacy antimatter weapons, or reactors. |
| GeoStrata | Sixteen colors of cave crystals, shards, lamps and potion crystals, plus the rock preview. Recreated models and cave placement, partial Nether effects; no brewery, blooms, pendants, crystal clusters or guardian. |
| Old AutoBuilder | Based on the scanned CalclaviaCore Creative Builder; two rotatable accelerator-ring blueprints. No original blueprint picker, arbitrary sizes, other Voltz schematics or automatic replacement of an occupied site. |

The class inventory under `META-INF/mcmodup/` records the originals used for reference; it does not mean every scanned class was ported. `parity_verified` remains false. See the [full-parity acceptance checklist](legacy-parity.md) and [the one-JAR verification runs](https://github.com/mechwarriorpro/mcmodup/actions/workflows/legacy-testbed.yml) for the reports that refer to a tested production JAR by its SHA-256.
