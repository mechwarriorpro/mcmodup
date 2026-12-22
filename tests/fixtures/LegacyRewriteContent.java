package rewritefixture;

import cpw.mods.fml.common.Mod;
import cpw.mods.fml.common.event.FMLPreInitializationEvent;
import cpw.mods.fml.common.registry.GameRegistry;

/** Synthetic original. This is not shipped or used as a rewrite recipe. */
@Mod(modid = "ai_rewrite_fixture", version = "1.0.0", acceptedMinecraftVersions = "[1.7.10]")
public final class LegacyRewriteContent {
    @Mod.EventHandler
    public void register(FMLPreInitializationEvent event) throws ReflectiveOperationException {
        // Reflection avoids requiring a redistributed compile-time Minecraft JAR in the fixture.
        Class<?> type = Class.forName("net.minecraft.item.Item");
        Object marker = type.newInstance();
        type.getMethod("func_77625_d", int.class).invoke(marker, 17);
        type.getMethod("func_77655_b", String.class).invoke(marker, "archiveMarker");
        type.getMethod("func_111206_d", String.class).invoke(marker, "ai_rewrite_fixture:marker");
        GameRegistry.class.getMethod("registerItem", type, String.class).invoke(null, marker, "marker");
    }
}
