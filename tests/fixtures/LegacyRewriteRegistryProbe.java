package mcmodup.rewriteprobe;

import cpw.mods.fml.common.Mod;
import cpw.mods.fml.common.event.FMLServerStartedEvent;
import cpw.mods.fml.common.registry.GameRegistry;

@Mod(modid = "mcmodup_rewrite_check", version = "1.0.0", dependencies = "required-after:ai_rewrite_fixture")
public final class LegacyRewriteRegistryProbe {
    @Mod.EventHandler
    public void check(FMLServerStartedEvent event) {
        try {
            varCheck();
        } catch (ReflectiveOperationException ex) {
            System.err.println("MCMODUP_REWRITE_FAIL " + ex);
        }
    }

    private void varCheck() throws ReflectiveOperationException {
        java.lang.reflect.Method find = GameRegistry.class.getMethod("findItem", String.class, String.class);
        Object marker = find.invoke(null, "ai_rewrite_fixture", "marker");
        if (marker == null) throw new IllegalStateException("Legacy marker was not registered");
        int limit = (Integer) marker.getClass().getMethod("func_77639_j").invoke(marker);
        boolean missing = find.invoke(null, "ai_rewrite_fixture", "not_registered") == null;
        System.out.println("MCMODUP_REWRITE_OBS " + limit + " " + missing);
    }
}
