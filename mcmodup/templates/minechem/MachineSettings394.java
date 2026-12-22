package @PACKAGE@;

import net.neoforged.fml.ModContainer;
import net.neoforged.fml.config.ModConfig;
import net.neoforged.neoforge.common.ModConfigSpec;

/** The .394 item automation and chemical fluid-recipe gates are independent of FE payment. */
final class MachineSettings394 {
    private static final ModConfigSpec SPEC;
    private static final ModConfigSpec.BooleanValue AUTOMATION, CHEMICAL_FLUIDS;

    static {
        var builder = new ModConfigSpec.Builder();
        AUTOMATION = builder.comment("Allow sided item transfers on synthesizers and linked reactor walls. Does not gate decomposers or FE.")
            .worldRestart().define("allowAutomation", true);
        CHEMICAL_FLUIDS = builder.comment("Decompose fluids from this release. When off, they can still be stored and drained. Water, lava and item recipes remain enabled.")
            .worldRestart().define("decomposeFluidChemicals", true);
        SPEC = builder.build();
    }

    private MachineSettings394() {}
    static void register(ModContainer mod) { mod.registerConfig(ModConfig.Type.SERVER, SPEC, CatalogPort.MOD_ID + "-machines.toml"); }
    static boolean automation() { return AUTOMATION.get(); }
    static boolean chemicalFluids() { return CHEMICAL_FLUIDS.get(); }
}
