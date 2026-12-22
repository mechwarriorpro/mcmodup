package mcmodup.rewriteprobe;

import com.google.gson.Gson;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.util.HexFormat;
import java.util.Map;
import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.screens.AccessibilityOnboardingScreen;
import net.minecraft.client.gui.screens.TitleScreen;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.util.RandomSource;
import net.minecraft.world.item.ItemStack;
import net.neoforged.fml.ModList;
import net.neoforged.fml.common.Mod;
import net.neoforged.neoforge.client.event.ClientTickEvent;
import net.neoforged.neoforge.client.model.data.ModelData;
import net.neoforged.neoforge.common.NeoForge;

/** Observe the installed candidate's baked item, not texture bytes directly from its archive. */
@Mod("mcmodup_rewrite_client")
public final class ModernRewriteClientProbe {
    private boolean finished;

    public ModernRewriteClientProbe() { NeoForge.EVENT_BUS.addListener(this::check); }

    private void check(ClientTickEvent.Post event) {
        var client = Minecraft.getInstance();
        if (finished || client.getOverlay() != null) return;
        if (client.screen instanceof AccessibilityOnboardingScreen screen) {
            screen.onClose();
            return;
        }
        if (!(client.screen instanceof TitleScreen)) return;
        finished = true;
        try {
            var item = ResourceLocation.parse(System.getProperty("mcmodup.rewrite.item"));
            if (!ModList.get().isLoaded(item.getNamespace()) || !BuiltInRegistries.ITEM.containsKey(item)) {
                throw new IllegalStateException("Missing candidate or item: " + item);
            }
            var stack = new ItemStack(BuiltInRegistries.ITEM.get(item));
            var model = client.getItemRenderer().getModel(stack, null, null, 0);
            var sprites = model.getQuads(null, null, RandomSource.create(0), ModelData.EMPTY, null).stream()
                .map(quad -> quad.getSprite().contents().name()).distinct().toList();
            if (model == client.getModelManager().getMissingModel() || sprites.size() != 1) {
                throw new IllegalStateException("Expected a baked model with one distinct sprite, got " + sprites);
            }
            var sprite = sprites.getFirst();
            var png = ResourceLocation.fromNamespaceAndPath(sprite.getNamespace(), "textures/" + sprite.getPath() + ".png");
            byte[] raw;
            try (var stream = client.getResourceManager().getResource(png).orElseThrow().open()) {
                raw = stream.readAllBytes();
            }
            var measured = Map.of("name", stack.getHoverName().getString(), "sprite", sprite.toString(),
                "texture_sha256", HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(raw)));
            Files.writeString(Path.of("rewrite-client-evidence.json"), new Gson().toJson(measured));
        } catch (Throwable failure) {
            System.err.println("MCMODUP_REWRITE_CLIENT_FAIL " + failure);
            failure.printStackTrace();
        } finally {
            client.stop();
        }
    }
}
