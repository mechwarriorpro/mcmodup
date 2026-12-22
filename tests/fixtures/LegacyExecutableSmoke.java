package mcmodup.executablesmoke;

import cpw.mods.fml.common.FMLCommonHandler;
import cpw.mods.fml.common.Mod;
import cpw.mods.fml.common.event.FMLServerStartedEvent;
import java.lang.reflect.Method;
import java.util.List;
import java.util.UUID;

/** Test-only player event driver. No code from the mod under test is supplied here. */
@Mod(modid = "mcmodup_exec_check", name = "Executable conversion test probe", version = "1.0.0",
     dependencies = "required-after:sleepingserverstoppermod")
public final class LegacyExecutableSmoke {
    @Mod.EventHandler
    public void check(FMLServerStartedEvent event) {
        try {
            Class<?> serverType = Class.forName("net.minecraft.server.MinecraftServer");
            Object server = serverType.getMethod("func_71276_C").invoke(null);
            Object world = serverType.getMethod("func_71218_a", int.class).invoke(server, 0);
            Object manager = serverType.getMethod("func_71203_ab").invoke(server);
            @SuppressWarnings("unchecked") List<Object> players = (List<Object>) manager.getClass().getField("field_72404_b").get(manager);
            if (!players.isEmpty()) throw new AssertionError("The probe needs an empty dedicated server");
            Object a = dummy(world, "ProbeA"), b = dummy(world, "ProbeB");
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

    private static Object dummy(Object world, String name) throws Exception {
        Class<?> profile = Class.forName("com.mojang.authlib.GameProfile");
        return Class.forName("net.minecraftforge.common.util.FakePlayerFactory")
                .getMethod("get", Class.forName("net.minecraft.world.WorldServer"), profile)
                .invoke(null, world, profile.getConstructor(UUID.class, String.class).newInstance(UUID.randomUUID(), name));
    }

    private static void dispatch(String step, boolean joined, Object player, List<Object> players) throws Exception {
        System.out.println("MCMODUP_EXEC_STEP " + step);
        if (joined) players.add(player);
        Method callback = FMLCommonHandler.class.getMethod(joined ? "firePlayerLoggedIn" : "firePlayerLoggedOut",
                                                        Class.forName("net.minecraft.entity.player.EntityPlayer"));
        callback.invoke(FMLCommonHandler.instance(), player);
        if (!joined) players.remove(player);
    }
}
