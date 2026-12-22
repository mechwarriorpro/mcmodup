package mcmodup.executablesmoke;

import com.mojang.authlib.GameProfile;
import java.lang.reflect.Field;
import java.util.List;
import java.util.UUID;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.server.players.PlayerList;
import net.neoforged.bus.api.EventPriority;
import net.neoforged.fml.common.Mod;
import net.neoforged.neoforge.common.NeoForge;
import net.neoforged.neoforge.common.util.FakePlayerFactory;
import net.neoforged.neoforge.event.EventHooks;
import net.neoforged.neoforge.event.server.ServerStartedEvent;

/** The same controlled player counts and events as the historical server probe. */
@Mod("mcmodup_exec_check")
public final class ModernExecutableSmoke {
    public ModernExecutableSmoke() {
        NeoForge.EVENT_BUS.addListener(EventPriority.LOWEST, ModernExecutableSmoke::check);
    }

    private static void check(ServerStartedEvent event) {
        try {
            var server = event.getServer();
            Field field = PlayerList.class.getDeclaredField("players");
            field.setAccessible(true);
            @SuppressWarnings("unchecked") List<ServerPlayer> players = (List<ServerPlayer>) field.get(server.getPlayerList());
            if (!players.isEmpty()) throw new AssertionError("The probe needs an empty dedicated server");
            ServerPlayer a = FakePlayerFactory.get(server.overworld(), new GameProfile(UUID.randomUUID(), "ProbeA"));
            ServerPlayer b = FakePlayerFactory.get(server.overworld(), new GameProfile(UUID.randomUUID(), "ProbeB"));
            try {
                dispatch("join_a", true, a, players);
                dispatch("join_b", true, b, players);
                dispatch("leave_a", false, a, players);
                dispatch("leave_last", false, b, players);
                dispatch("rejoin", true, a, players);
                dispatch("leave_again", false, a, players);
            } finally {
                players.remove(a);
                players.remove(b);
            }
            System.out.println("MCMODUP_EXEC_EVENT_PASS");
        } catch (Throwable failure) {
            System.err.println("MCMODUP_EXEC_EVENT_FAIL " + failure);
            failure.printStackTrace();
        }
    }

    private static void dispatch(String step, boolean joined, ServerPlayer player, List<ServerPlayer> players) {
        System.out.println("MCMODUP_EXEC_STEP " + step);
        if (joined) {
            players.add(player);
            EventHooks.firePlayerLoggedIn(player);
        } else {
            EventHooks.firePlayerLoggedOut(player);
            players.remove(player);
        }
    }
}
