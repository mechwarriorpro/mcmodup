package mcmodup.minechemoracle;

import java.io.PrintWriter;
import java.lang.reflect.Constructor;
import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Map;

/** Observe .394 configuration gates on sided item access and chemical-fluid recipes. */
final class LegacyMinechemMachineRules394 {
    private static final Class<?> STACK = type("net.minecraft.item.ItemStack");
    private static final Class<?> ITEM = type("net.minecraft.item.Item");
    private static final Class<?> ITEMS = type("minechem.MinechemItemsRegistration");

    static Class<?> type(String name) {
        try { return Class.forName(name); }
        catch (ClassNotFoundException error) { throw new AssertionError(error); }
    }

    static Object vanilla(String name) throws Exception {
        Object item = type("cpw.mods.fml.common.registry.GameRegistry").getMethod("findItem", String.class, String.class)
            .invoke(null, "minecraft", name);
        return STACK.getConstructor(ITEM, int.class, int.class).newInstance(item, 1, 0);
    }

    static Object local(String field, int meta) throws Exception {
        return STACK.getConstructor(ITEM, int.class, int.class).newInstance(ITEMS.getField(field).get(null), 1, meta);
    }

    static void sides(String label, Object machine, Object offered, Object result, Map<String, String> rows) throws Exception {
        if (machine == null) throw new AssertionError("Missing original machine for " + label);
        Class<?> tile = machine.getClass();
        Method accessible = tile.getMethod("func_94128_d", int.class);
        Method insert = tile.getMethod("func_102007_a", int.class, STACK, int.class);
        Method extract = tile.getMethod("func_102008_b", int.class, STACK, int.class);
        for (int side = 0; side < 6; side++) {
            int[] visible = (int[]) accessible.invoke(machine, side);
            List<Integer> input = new ArrayList<Integer>(), output = new ArrayList<Integer>();
            for (int slot : visible) {
                if ((Boolean) insert.invoke(machine, slot, offered, side)) input.add(slot);
                if ((Boolean) extract.invoke(machine, slot, result, side)) output.add(slot);
            }
            rows.put(label + "_" + side, Arrays.toString(visible) + "/" + input + "/" + output);
        }
    }

    static void chemicalFluids(Object world, int x, int y, int z, Map<String, String> rows) throws Exception {
        Class<?> worldType = type("net.minecraft.world.World"), block = type("net.minecraft.block.Block");
        Object decomposer = type("minechem.MinechemBlocksGeneration").getField("decomposer").get(null);
        Class<?> fluid = type("net.minecraftforge.fluids.Fluid"), stack = type("net.minecraftforge.fluids.FluidStack");
        Constructor<?> make = stack.getConstructor(fluid, int.class);
        Method lookup = type("net.minecraftforge.fluids.FluidRegistry").getMethod("getFluid", String.class);
        Class<?> directions = type("net.minecraftforge.common.util.ForgeDirection");
        Object up = directions.getField("UP").get(null);
        Class<?> rule = type("minechem.tileentity.decomposer.DecomposerRecipe");
        Method fluidRecipe = rule.getMethod("get", stack);
        String[] names = {"fe", "water", "lava"};
        int[] volumes = {125, 1000, 250};
        for (int i = 0; i < names.length; ++i) {
            Object value = lookup.invoke(null, names[i]);
            if (value == null) throw new AssertionError("Turning off decomposition removed fluid " + names[i]);
            Object sample = make.newInstance(value, volumes[i]);
            worldType.getMethod("func_147449_b", int.class, int.class, int.class, block).invoke(world, x + i, y, z, decomposer);
            Object tile = worldType.getMethod("func_147438_o", int.class, int.class, int.class).invoke(world, x + i, y, z);
            Class<?> machine = tile.getClass();
            Method fill = machine.getMethod("fill", directions, stack, boolean.class);
            int simulated = (Integer) fill.invoke(tile, up, sample, false), accepted = (Integer) fill.invoke(tile, up, sample, true);
            LegacyMinechemPower394.charge(tile, 375);
            machine.getMethod("func_145845_h").invoke(tile);
            Object tank = machine.getField("tank").get(tile);
            int remaining = tank == null ? 0 : stack.getField("amount").getInt(tank);
            rows.put("disabled_fluid_" + names[i], (fluidRecipe.invoke(null, sample) != null) + "/" + simulated + "/" + accepted + "/"
                + remaining + "/" + LegacyMinechemPower394.energy(tile));
        }
        Class<?> chemical = type("minechem.item.MinechemChemicalType"), bucket = type("minechem.item.bucket.MinechemBucketHandler");
        Class<?> elements = type("minechem.item.element.ElementEnum");
        Object iron = elements.getField("Fe").get(null);
        Object contents = bucket.getMethod("getBucket", chemical).invoke(bucket.getMethod("getInstance").invoke(null), iron);
        Object filled = STACK.getConstructor(ITEM, int.class, int.class).newInstance(contents, 1, 0);
        rows.put("disabled_iron_bucket", String.valueOf(rule.getMethod("get", STACK).invoke(null, filled) != null));
    }

    static void write(Map<String, String> rows) throws Exception {
        try (PrintWriter out = new PrintWriter("minechem-machine-settings.txt", "UTF-8")) {
            for (Map.Entry<String, String> row : rows.entrySet()) out.println(row.getKey() + "=" + row.getValue());
            if (out.checkError()) throw new AssertionError("Could not save .394 machine settings");
        }
    }
}
