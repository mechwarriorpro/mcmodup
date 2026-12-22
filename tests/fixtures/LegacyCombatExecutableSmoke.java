package mcmodup.executablesmoke;

import cpw.mods.fml.common.Mod;
import cpw.mods.fml.common.event.FMLServerStartedEvent;
import java.util.List;
import java.util.UUID;

/** Drive actual Forge 1.7.10 entity damage with the untouched original installed. */
@Mod(modid = "mcmodup_exec_check", name = "Executable combat test probe", version = "1.0.0", dependencies = "required-after:friendlyfire")
public final class LegacyCombatExecutableSmoke {
    private static Class<?> mc(String path) throws ClassNotFoundException { return Class.forName("net.minecraft." + path); }

    @Mod.EventHandler
    public void check(FMLServerStartedEvent event) {
        try {
            Class<?> server = mc("server.MinecraftServer"), worldType = mc("world.World");
            Object instance = server.getMethod("func_71276_C").invoke(null);
            Object world = server.getMethod("func_71218_a", int.class).invoke(instance, 0);
            Object owner = dummy(world, "ProbeOwner"), stranger = dummy(world, "ProbeStranger");
            @SuppressWarnings("unchecked") List<Object> players = (List<Object>) worldType.getField("field_73010_i").get(world);
            players.add(owner);
            players.add(stranger);
            try {
                hit("owner_pet", wolf(world, owner), owner);
                hit("stranger_pet", wolf(world, owner), stranger);
                hit("adult", cow(world, false), owner);
                hit("baby", cow(world, true), stranger);
                hit("baby_no_attacker", cow(world, true), null);
                mc("entity.Entity").getMethod("func_70095_a", boolean.class).invoke(owner, true);
                hit("sneaking_owner_pet", wolf(world, owner), owner);
                hit("sneaking_baby", cow(world, true), owner);
                mc("entity.Entity").getMethod("func_70095_a", boolean.class).invoke(owner, false);
                Object cooling = wolf(world, owner);
                hit("cooldown_first", cooling, owner);
                hit("cooldown_same_strength", cooling, stranger);
                hit("cooldown_extra_damage", cooling, stranger, 4F);
            } finally {
                players.remove(owner);
                players.remove(stranger);
            }
            System.out.println("MCMODUP_COMBAT_EXEC_PASS");
        } catch (Throwable failure) {
            System.err.println("MCMODUP_COMBAT_EXEC_FAIL " + failure);
            failure.printStackTrace();
        }
    }

    private static Object dummy(Object world, String name) throws Exception {
        Class<?> profile = Class.forName("com.mojang.authlib.GameProfile");
        return Class.forName("net.minecraftforge.common.util.FakePlayerFactory").getMethod("get", mc("world.WorldServer"), profile)
                .invoke(null, world, profile.getConstructor(UUID.class, String.class).newInstance(UUID.randomUUID(), name));
    }

    private static Object wolf(Object world, Object owner) throws Exception {
        Class<?> type = mc("entity.passive.EntityWolf");
        Object wolf = type.getConstructor(mc("world.World")).newInstance(world);
        type.getMethod("func_70903_f", boolean.class).invoke(wolf, true);
        type.getMethod("func_152115_b", String.class).invoke(wolf, mc("entity.Entity").getMethod("func_110124_au").invoke(owner).toString());
        if (type.getMethod("func_70902_q").invoke(wolf) != owner) throw new AssertionError("Forge wolf owner not found");
        return wolf;
    }

    private static Object cow(Object world, boolean baby) throws Exception {
        Class<?> type = mc("entity.passive.EntityCow");
        Object cow = type.getConstructor(mc("world.World")).newInstance(world);
        type.getMethod("func_70873_a", int.class).invoke(cow, baby ? -24000 : 0);
        if (!Boolean.valueOf(baby).equals(type.getMethod("func_70631_g_").invoke(cow))) throw new AssertionError("Forge cow age mismatch");
        return cow;
    }

    private static void hit(String name, Object victim, Object actor) throws Exception { hit(name, victim, actor, 2F); }

    private static void hit(String name, Object victim, Object actor, float amount) throws Exception {
        Class<?> damage = mc("util.DamageSource"), living = mc("entity.EntityLivingBase");
        Object source = actor == null ? damage.getField("field_76377_j").get(null)
                : damage.getMethod("func_76365_a", mc("entity.player.EntityPlayer")).invoke(null, actor);
        java.lang.reflect.Method health = living.getMethod("func_110143_aJ");
        float before = (Float) health.invoke(victim);
        Object accepted = living.getMethod("func_70097_a", damage, float.class).invoke(victim, source, amount);
        float lost = before - (Float) health.invoke(victim);
        System.out.println("MCMODUP_COMBAT_EXEC_CASE " + name + " " + lost + " " + accepted);
    }
}
