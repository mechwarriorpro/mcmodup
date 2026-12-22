package mcmodup.rewriteprobe;

import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.world.item.ItemStack;
import net.neoforged.fml.common.Mod;
import net.neoforged.neoforge.common.NeoForge;
import net.neoforged.neoforge.event.server.ServerStartedEvent;

@Mod("mcmodup_rewrite_check")
public final class ModernRewriteRegistryProbe {
    public ModernRewriteRegistryProbe() { NeoForge.EVENT_BUS.addListener(ModernRewriteRegistryProbe::check); }

    private static void check(ServerStartedEvent event) {
        try {
            var items = BuiltInRegistries.ITEM;
            var id = ResourceLocation.parse("ai_rewrite_fixture:marker");
            if (!items.containsKey(id)) throw new IllegalStateException("Modern marker was not registered");
            var limit = new ItemStack(items.get(id)).getMaxStackSize();
            var missing = !items.containsKey(ResourceLocation.parse("ai_rewrite_fixture:not_registered"));
            System.out.println("MCMODUP_REWRITE_OBS " + limit + " " + missing);
        } catch (Throwable failure) {
            System.err.println("MCMODUP_REWRITE_FAIL " + failure);
        }
    }
}
