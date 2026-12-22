package mcmodup.testbedcheck;

import java.util.Map;
import net.minecraft.core.BlockPos;
import net.minecraft.core.Direction;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.gametest.framework.GameTest;
import net.minecraft.gametest.framework.GameTestHelper;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.world.MenuProvider;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.inventory.AbstractContainerMenu;
import net.minecraft.world.inventory.ClickType;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.Items;
import net.minecraft.world.level.GameType;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.EntityBlock;
import net.minecraft.world.level.block.entity.BlockEntity;
import net.minecraft.world.level.block.entity.BlockEntityType;
import net.minecraft.world.level.block.state.properties.BlockStateProperties;
import net.minecraft.world.level.material.Fluid;
import net.minecraft.world.level.material.Fluids;
import net.neoforged.neoforge.capabilities.Capabilities;
import net.neoforged.neoforge.energy.IEnergyStorage;
import net.neoforged.neoforge.fluids.FluidStack;
import net.neoforged.neoforge.fluids.capability.IFluidHandler.FluidAction;
import net.neoforged.neoforge.items.IItemHandler;
import net.neoforged.neoforge.gametest.GameTestHolder;
import net.neoforged.neoforge.gametest.PrefixGameTestTemplate;

@GameTestHolder("mcmodup_testbed_settings")
@PrefixGameTestTemplate(false)
public final class MinechemPowerConfigSmoke {
    private static final boolean PAID = Boolean.getBoolean("mcmodup.testbed.paid");
    private static final boolean MACHINES_OFF = Boolean.getBoolean("mcmodup.testbed.machinesOff");
    private static final String PROFILE = PAID ? "paid" : "free";
    private static final String NEWER = "minechem_chemistry_394";
    private static final Map<String, String> ROWS = Map.ofEntries(
@ROWS@
    );
    private static final Map<String, String> MACHINE_ROWS = Map.ofEntries(
@MACHINE_ROWS@
    );
    private static final Grid FISSION = new Grid(@FISSION_SIZE@, @FISSION_CORE@, "@FISSION_GRID@");
    private static final Grid FUSION = new Grid(@FUSION_SIZE@, @FUSION_CORE@, "@FUSION_GRID@");

    @GameTest(template = "empty", timeoutTicks = 80)
    public static void configuredDecomposer(GameTestHelper test) {
        var pos = test.absolutePos(new BlockPos(2, 1, 2));
        place(test, pos, "decomposer");
        var power = power(test, pos, "decomposer");
        var level = test.getLevel();
        var input = level.getCapability(Capabilities.ItemHandler.BLOCK, pos, Direction.UP);
        test.assertTrue(input.insertItem(0, new ItemStack(Items.IRON_INGOT), false).isEmpty(), "Could not insert the original RF sample");
        int cost = value("costDecomposition");
        charge(test, power, PAID ? cost - 1 : 17);
        test.runAfterDelay(3, () -> {
            var below = !input.getStackInSlot(0).isEmpty() + "/" + power.getEnergyStored();
            if (PAID) charge(test, power, 1);
            test.runAfterDelay(2, () -> {
                var started = input.getStackInSlot(0).isEmpty() + "/" + power.getEnergyStored();
                // Reload the already-paid (or free) queue with an independent block entity.
                var saved = level.getBlockEntity(pos).saveWithFullMetadata(level.registryAccess());
                level.removeBlockEntity(pos);
                level.setBlockAndUpdate(pos, Blocks.AIR.defaultBlockState());
                place(test, pos, "decomposer");
                level.getBlockEntity(pos).loadWithComponents(saved, level.registryAccess());
                test.runAfterDelay(20, () -> {
                    var output = level.getCapability(Capabilities.ItemHandler.BLOCK, pos, Direction.DOWN);
                    var result = output.getStackInSlot(0);
                    int number = result.is(item("element_fe", 1).getItem()) ? 26 : 0;
                    int stored = level.getCapability(Capabilities.EnergyStorage.BLOCK, pos, Direction.UP).getEnergyStored();
                    verify(test, PROFILE + "_decomposer_run", below + "/" + started + "/" + number + "/" + result.getCount() + "/" + stored);
                    test.succeed();
                });
            });
        });
    }

    @GameTest(template = "empty")
    public static void configuredSynthesis(GameTestHelper test) {
        var pos = test.absolutePos(new BlockPos(1, 1, 1));
        var body = stone(test, pos, 1);
        var power = power(test, pos, "synthesizer");
        var output = test.getLevel().getCapability(Capabilities.ItemHandler.BLOCK, pos, Direction.DOWN);
        int cost = Integer.parseInt(ROWS.get("paid_synthesizer_run").split("/")[0]);
        if (PAID) {
            charge(test, power, cost - 1);
            body.menu.clicked(9, 0, ClickType.PICKUP, body.player);
            test.assertTrue(body.menu.getCarried().isEmpty() && output.extractItem(0, 64, true).isEmpty() && power.getEnergyStored() == cost - 1,
                "Paid .394 synthesis ran below the configured multiplier's threshold");
            charge(test, power, 1);
            int simulated = output.extractItem(0, 64, true).getCount();
            test.assertTrue(simulated == (MACHINES_OFF ? 0 : 16) && power.getEnergyStored() == cost,
                "Paid sided extraction ignored the automation gate or changed FE on simulation");
            body.menu.clicked(9, 0, ClickType.PICKUP, body.player);
            test.assertTrue(body.menu.getCarried().is(Items.STONE) && body.menu.getCarried().getCount() == 16 && power.getEnergyStored() == 0,
                "A paid .394 batch did not spend the exact configured amount");
        } else {
            body.menu.clicked(9, 0, ClickType.PICKUP, body.player);
            verify(test, "free_synthesis_click", body.menu.getCarried().getCount() + "/" + power.getEnergyStored());
            test.assertTrue(body.menu.getCarried().is(Items.STONE), "A free .394 batch produced the wrong item");
            var bulkPos = pos.east();
            var bulk = stone(test, bulkPos, 3);
            bulk.menu.clicked(9, 0, ClickType.QUICK_MOVE, bulk.player);
            int stored = test.getLevel().getCapability(Capabilities.EnergyStorage.BLOCK, bulkPos, Direction.UP).getEnergyStored();
            int count = bulk.player.getInventory().countItem(Items.STONE);
            verify(test, "free_synthesis_shift_click", count + "/" + stored);
            var sidedPos = pos.south();
            stone(test, sidedPos, 1);
            var face = test.getLevel().getCapability(Capabilities.ItemHandler.BLOCK, sidedPos, Direction.DOWN);
            var result = face.extractItem(0, 16, false);
            test.assertTrue(result.is(Items.STONE) && !face.extractItem(0, 16, false).is(Items.STONE), "Disabled power duplicated the sided result");
            stored = test.getLevel().getCapability(Capabilities.EnergyStorage.BLOCK, sidedPos, Direction.UP).getEnergyStored();
            verify(test, "free_synthesis_sided", true + "/" + result.getCount() + "/" + stored);
        }
        test.succeed();
    }

    @GameTest(template = "reactor_room")
    public static void configuredFission(GameTestHelper test) {
        var core = FISSION.build(test, "fission_core");
        test.runAfterDelay(3, () -> {
            var machine = menu(test, core);
            var power = power(test, core, "fission");
            int cost = value("fissionMultiplier") * 9;
            machine.menu.getSlot(0).set(item("element_f", 1));
            if (PAID) charge(test, power, cost - 1);
            test.runAfterDelay(3, () -> {
                boolean below = !machine.menu.getSlot(1).getItem().isEmpty();
                if (PAID) charge(test, power, 1);
                test.runAfterDelay(3, () -> {
                    var result = machine.menu.getSlot(1).getItem();
                    boolean batch = result.is(item("element_be", 1).getItem()) && result.getCount() == 2;
                    verify(test, PROFILE + "_fission_run", cost + "/" + below + "/" + batch + "/" + power.getEnergyStored());
                    reactorItems(test, "fission", core, FISSION.position(test, 0, 0, 0), item("element_f", 1), result);
                    test.succeed();
                });
            });
        });
    }

    @GameTest(template = "reactor_room")
    public static void configuredFusion(GameTestHelper test) {
        var core = FUSION.build(test, "fusion_core");
        test.runAfterDelay(3, () -> {
            var machine = menu(test, core);
            var power = power(test, core, "fusion");
            int cost = value("fusionMultiplier") * 2;
            machine.menu.getSlot(0).set(item("element_h", 1));
            machine.menu.getSlot(1).set(item("element_h", 1));
            test.runAfterDelay(3, () -> {
                boolean zero = !machine.menu.getSlot(2).getItem().isEmpty();
                charge(test, power, cost);
                test.runAfterDelay(3, () -> {
                    boolean equal = !machine.menu.getSlot(2).getItem().isEmpty();
                    charge(test, power, 1);
                    test.runAfterDelay(3, () -> {
                        var result = machine.menu.getSlot(2).getItem();
                        boolean batch = result.is(item("element_he", 1).getItem()) && result.getCount() == 1;
                        verify(test, PROFILE + "_fusion_run", cost + "/" + zero + "/" + equal + "/" + batch + "/" + power.getEnergyStored());
                        reactorItems(test, "fusion", core, FUSION.position(test, 0, 0, 4), item("element_h", 1), result);
                        test.succeed();
                    });
                });
            });
        });
    }

    @GameTest(template = "reactor_room")
    public static void configuredReactorWalls(GameTestHelper test) {
        var orphan = test.absolutePos(new BlockPos(1, 1, 3));
        place(test, orphan, "reactor_casing");
        var fresh = power(test, orphan, "wall");
        int packet = value("energyPacketSize");
        int detachedIntake = fresh.receiveEnergy(packet, false);
        tickWall(test, orphan);
        var level = test.getLevel();
        var saved = level.getBlockEntity(orphan).saveWithFullMetadata(level.registryAccess());
        level.removeBlockEntity(orphan);
        level.setBlockAndUpdate(orphan, Blocks.AIR.defaultBlockState());
        place(test, orphan, "reactor_casing");
        level.getBlockEntity(orphan).loadWithComponents(saved, level.registryAccess());
        var reloaded = level.getCapability(Capabilities.EnergyStorage.BLOCK, orphan, Direction.SOUTH);
        verify(test, PROFILE + "_wall_unlinked", detachedIntake + "/" + reloaded.getEnergyStored() + "/" + reloaded.receiveEnergy(packet, true));
        for (var direction : Direction.values()) {
            var handler = face(test, orphan, direction);
            test.assertTrue(handler.getSlots() == 0 && handler.getStackInSlot(0).isEmpty()
                && handler.insertItem(0, item("element_f", 1), false).getCount() == 1,
                "Detached reactor wall exposed an inventory after reload");
        }

        var fission = FISSION.build(test, "fission_core");
        var shell = FISSION.position(test, 0, 0, 0);
        test.runAfterDelay(3, () -> {
            var core = power(test, fission, "fission");
            var wall = power(test, shell, "wall");
            int intake = wall.receiveEnergy(packet, false);
            tickWall(test, shell);
            String first = wall.getEnergyStored() + "/" + core.getEnergyStored();
            tickWall(test, shell);
            verify(test, PROFILE + "_wall_forward", intake + "/" + first + "/" + wall.getEnergyStored() + "/" + core.getEnergyStored());
            charge(test, core, core.getMaxEnergyStored() - 5 - core.getEnergyStored());
            int secondIntake = wall.receiveEnergy(packet, false);
            tickWall(test, shell);
            String partly = wall.getEnergyStored() + "/" + core.getEnergyStored();
            tickWall(test, shell);
            verify(test, PROFILE + "_wall_partial", secondIntake + "/" + partly + "/" + wall.getEnergyStored() + "/" + core.getEnergyStored());
            test.succeed();
        });
    }

    @GameTest(template = "empty", timeoutTicks = 80)
    public static void configuredFluidRecipes(GameTestHelper test) {
        var level = test.getLevel();
        Fluid iron = BuiltInRegistries.FLUID.get(id("fluid_element_fe"));
        test.assertTrue(iron != Fluids.EMPTY, "The configured switch removed the iron fluid registration");
        var fluids = new Fluid[]{iron, Fluids.WATER, Fluids.LAVA};
        var names = new String[]{"fe", "water", "lava"};
        int cost = value("costDecomposition");
        for (int i = 0; i < fluids.length; ++i) {
            var pos = test.absolutePos(new BlockPos(i + 1, 1, 1));
            place(test, pos, "decomposer");
            var tank = level.getCapability(Capabilities.FluidHandler.BLOCK, pos, Direction.UP);
            var power = power(test, pos, "decomposer");
            var fluid = fluids[i];
            var row = MACHINE_ROWS.get("disabled_fluid_" + names[i]).split("/");
            var offered = new FluidStack(fluid, Integer.parseInt(row[1]));
            test.assertTrue(tank.fill(offered, FluidAction.SIMULATE) == offered.getAmount() && tank.getFluidInTank(0).isEmpty(),
                "Expected nondestructive fill preview for " + offered);
            test.assertTrue(tank.fill(offered, FluidAction.EXECUTE) == Integer.parseInt(row[2]), "Unexpected fill for " + offered);
            charge(test, power, cost);
            test.runAfterDelay(6, () -> {
                boolean retained = MACHINES_OFF && !Boolean.parseBoolean(row[0]);
                int left = retained ? Integer.parseInt(row[3]) : 0;
                int charge = MACHINES_OFF ? Integer.parseInt(row[4]) : PAID ? 0 : cost;
                test.assertTrue(tank.getFluidInTank(0).getAmount() == left && power.getEnergyStored() == charge,
                    "Wrong tank/payment boundary for " + offered);
                if (retained) {
                    test.assertTrue(face(test, pos, Direction.DOWN).getStackInSlot(0).isEmpty(), "Disabled fluid emitted a product");
                    var saved = level.getBlockEntity(pos).saveWithFullMetadata(level.registryAccess());
                    level.setBlockAndUpdate(pos, Blocks.AIR.defaultBlockState());
                    place(test, pos, "decomposer");
                    level.getBlockEntity(pos).loadWithComponents(saved, level.registryAccess());
                    var restored = level.getCapability(Capabilities.FluidHandler.BLOCK, pos, Direction.DOWN);
                    var drained = restored.drain(left, FluidAction.EXECUTE);
                    test.assertTrue(drained.is(fluid) && drained.getAmount() == left && restored.getFluidInTank(0).isEmpty(),
                        "The disabled chemical fluid must survive reload and be drainable");
                }
            });
        }
        // A filled chemical bucket is an item recipe; disabling fluid recipes does not blacklist it.
        var bucketPos = test.absolutePos(new BlockPos(2, 1, 3));
        place(test, bucketPos, "decomposer");
        var bucket = item("bucket_element_fe", 1);
        var input = face(test, bucketPos, Direction.UP);
        test.assertTrue(!bucket.isEmpty() && input.insertItem(0, bucket, false).isEmpty(), "The iron bucket item recipe is missing");
        charge(test, power(test, bucketPos, "decomposer"), cost);
        test.runAfterDelay(9, () -> {
            var output = face(test, bucketPos, Direction.DOWN);
            test.assertTrue(input.getStackInSlot(0).isEmpty() && !output.getStackInSlot(0).isEmpty(),
                "The fluid gate interfered with the iron bucket item recipe");
            test.succeed();
        });
    }

    @GameTest(template = "empty")
    public static void configuredSynthesisItemFaces(GameTestHelper test) {
        var pos = test.absolutePos(new BlockPos(2, 1, 2));
        var machine = stone(test, pos, 1);
        var power = power(test, pos, "synthesizer");
        if (PAID) charge(test, power, Integer.parseInt(ROWS.get("paid_synthesizer_run").split("/")[0]));
        var journal = item("chemist_journal", 1);
        var tube = item("element_si", 1);
        for (var direction : Direction.values()) {
            var items = face(test, pos, direction);
            var row = machineRow("synthesizer_journal", direction);
            int journalSlot = direction == Direction.UP ? 18 : 1;
            boolean allow = !row[1].equals("[]");
            test.assertTrue(items.getSlots() == journalSlot + 1 && items.isItemValid(journalSlot, journal) == allow
                && items.insertItem(journalSlot, journal, true).isEmpty() == allow && items.getStackInSlot(journalSlot).isEmpty(),
                "Wrong ready journal insertion on " + direction);
            // The original could advise that a chemical was allowed into slot 28; it is not a storage slot here.
            test.assertTrue(!items.isItemValid(journalSlot, tube) && !items.insertItem(journalSlot, tube, true).isEmpty(),
                "A chemical entered the journal slot on " + direction);
            var tubes = machineRow("synthesizer_tube", direction);
            boolean takes = tubes[2].equals("[0]");
            test.assertTrue(items.extractItem(0, 16, true).is(Items.STONE) == takes, "Wrong result access on " + direction);
        }
        machine.menu.getSlot(28).set(journal);
        for (var direction : Direction.values()) {
            var items = face(test, pos, direction);
            // A blank journal cleared the template, so now every face shows storage plus the journal.
            test.assertTrue(items.getSlots() == 19 && items.getStackInSlot(18).is(journal.getItem()), "Manual journal insert was gated");
            boolean allow = machineRow("synthesizer_journal", direction)[2].contains("28");
            test.assertTrue(items.extractItem(18, 1, true).is(journal.getItem()) == allow, "Wrong journal extraction on " + direction);
        }
        var top = face(test, pos, Direction.UP);
        test.assertTrue(top.extractItem(18, 1, false).is(journal.getItem()) != MACHINES_OFF, "Wrong committed journal extraction");
        test.succeed();
    }

    private static void reactorItems(GameTestHelper test, String kind, BlockPos core, BlockPos wall, ItemStack offered, ItemStack result) {
        var level = test.getLevel();
        for (var direction : Direction.values()) {
            test.assertTrue(level.getCapability(Capabilities.ItemHandler.BLOCK, core, direction) == null,
                "The .394 reactor core must not be an automation port");
            var items = face(test, wall, direction);
            var row = machineRow(kind + "_wall", direction);
            boolean insert = !row[1].equals("[]"), extract = !row[2].equals("[]");
            test.assertTrue(items.getSlots() == 1 && items.isItemValid(0, offered) == insert
                && items.insertItem(0, offered, true).isEmpty() == insert,
                "Wrong " + kind + " wall insertion on " + direction);
            test.assertTrue(items.insertItem(0, new ItemStack(Items.DIAMOND), true).is(Items.DIAMOND), "Wall accepted a nonchemical item");
            test.assertTrue(items.extractItem(0, result.getCount(), true).is(result.getItem()) == extract,
                "Wrong " + kind + " wall extraction on " + direction);
        }
        var bottom = face(test, wall, Direction.DOWN);
        test.assertTrue(ItemStack.matches(bottom.getStackInSlot(0), result), "Wall simulation changed the core output");
        var left = face(test, wall, Direction.NORTH);
        test.assertTrue(left.insertItem(0, offered, false).isEmpty() != MACHINES_OFF, "Wrong committed wall insertion");
        if (kind.equals("fusion")) {
            var right = face(test, wall, Direction.EAST);
            test.assertTrue(right.getStackInSlot(0).isEmpty() && right.insertItem(0, offered, false).isEmpty() != MACHINES_OFF,
                "Fusion wall left and right inputs are not separate");
        }
        var taken = bottom.extractItem(0, result.getCount(), false);
        test.assertTrue(MACHINES_OFF ? taken.isEmpty() : ItemStack.matches(taken, result) && bottom.extractItem(0, 64, false).isEmpty(),
            "Wrong committed wall extraction");
        level.setBlockAndUpdate(core, Blocks.AIR.defaultBlockState());
        test.assertTrue(bottom.getSlots() == 0 && bottom.getStackInSlot(0).isEmpty(), "Cached wall face still sees a removed core");
    }

    private static String[] machineRow(String kind, Direction direction) {
        return MACHINE_ROWS.get((MACHINES_OFF ? "off_" : "on_") + kind + "_" + direction.get3DDataValue()).split("/", -1);
    }

    private static IItemHandler face(GameTestHelper test, BlockPos pos, Direction direction) {
        var items = test.getLevel().getCapability(Capabilities.ItemHandler.BLOCK, pos, direction);
        test.assertTrue(items != null, "Missing item face on " + pos + " " + direction);
        return items;
    }

    @SuppressWarnings("unchecked")
    private static void tickWall(GameTestHelper test, BlockPos pos) {
        var level = test.getLevel();
        var state = level.getBlockState(pos);
        var tile = level.getBlockEntity(pos);
        var ticker = ((EntityBlock) state.getBlock()).getTicker(level, state, (BlockEntityType<BlockEntity>) tile.getType());
        test.assertTrue(ticker != null, "Missing server ticker for configured reactor wall");
        ticker.tick(level, pos, state, tile);
    }

    private static PowerMenu stone(GameTestHelper test, BlockPos pos, int batches) {
        place(test, pos, "synthesizer");
        var machine = menu(test, pos);
        var input = test.getLevel().getCapability(Capabilities.ItemHandler.BLOCK, pos, Direction.UP);
        for (int i = 0; i < 400 && !machine.menu.getSlot(9).getItem().is(Items.STONE); ++i)
            machine.menu.clickMenuButton(machine.player, 0);
        test.assertTrue(machine.menu.getSlot(9).getItem().is(Items.STONE), "Missing measured stone template");
        var reagents = new ItemStack[]{item("element_si", batches), item("element_o", 5 * batches), item("element_al", 2 * batches)};
        for (int slot = 0; slot < reagents.length; ++slot) {
            if (MACHINES_OFF) machine.menu.getSlot(10 + slot).set(reagents[slot]);
            else test.assertTrue(input.insertItem(slot, reagents[slot], false).isEmpty(), "Missing local ingredients");
        }
        return machine;
    }

    private record PowerMenu(AbstractContainerMenu menu, Player player) {}
    private static PowerMenu menu(GameTestHelper test, BlockPos pos) {
        var player = test.makeMockPlayer(GameType.SURVIVAL);
        player.setPos(pos.getX() + .5, pos.getY(), pos.getZ() + .5);
        var provider = (MenuProvider) test.getLevel().getBlockEntity(pos);
        var menu = provider.createMenu(0, player.getInventory(), player);
        test.assertTrue(menu.stillValid(player), "Missing menu for configured machine at " + pos);
        return new PowerMenu(menu, player);
    }

    private record Grid(int width, int height, int depth, int cx, int cy, int cz, String contents) {
        BlockPos position(GameTestHelper test, int x, int y, int z) {
            return test.absolutePos(new BlockPos(2, 1, 8)).offset(width + 1 - x, y, z - depth / 2);
        }
        BlockPos build(GameTestHelper test, String core) {
            for (int y = 0; y < height; ++y) for (int x = 0; x < width; ++x) for (int z = 0; z < depth; ++z) {
                char c = contents.charAt((y * width + x) * depth + z);
                if (c == 'A' || c == 'C') place(test, position(test, x, y, z), c == 'A' ? "reactor_casing" : "reactor_coil");
            }
            var at = position(test, cx, cy, cz);
            place(test, at, core);
            return at;
        }
    }

    private static void place(GameTestHelper test, BlockPos pos, String block) {
        var state = BuiltInRegistries.BLOCK.get(id(block)).defaultBlockState();
        if (state.hasProperty(BlockStateProperties.HORIZONTAL_FACING)) state = state.setValue(BlockStateProperties.HORIZONTAL_FACING, Direction.EAST);
        test.getLevel().setBlockAndUpdate(pos, state);
    }

    private static IEnergyStorage power(GameTestHelper test, BlockPos pos, String machine) {
        var storage = test.getLevel().getCapability(Capabilities.EnergyStorage.BLOCK, pos, Direction.NORTH);
        test.assertTrue(storage != null, "Missing native FE capability for " + machine);
        verify(test, PROFILE + "_" + machine + "_storage", storage.getMaxEnergyStored() + "/" +
            storage.receiveEnergy(Integer.MAX_VALUE, true) + "/" + storage.getEnergyStored());
        return storage;
    }

    private static void charge(GameTestHelper test, IEnergyStorage power, int amount) {
        while (amount > 0) {
            int got = power.receiveEnergy(amount, false);
            test.assertTrue(got == Math.min(amount, value("energyPacketSize")), "Configured FE packet limit changed");
            amount -= got;
        }
    }

    private static void verify(GameTestHelper test, String key, String got) {
        test.assertTrue(got.equals(ROWS.get(key)), "Power config " + key + " expected " + ROWS.get(key) + ", got " + got);
    }
    private static int value(String key) { return Integer.parseInt(ROWS.get(key)); }
    private static ResourceLocation id(String path) { return ResourceLocation.fromNamespaceAndPath(NEWER, path); }
    private static ItemStack item(String key, int count) { return new ItemStack(BuiltInRegistries.ITEM.get(id(key)), count); }
}
