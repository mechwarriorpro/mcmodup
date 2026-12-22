package mcmodup.executablesmoke;

import com.mojang.authlib.GameProfile;
import java.lang.reflect.Field;
import java.util.List;
import java.util.UUID;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.damagesource.DamageSource;
import net.minecraft.world.entity.EntityType;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.animal.Cow;
import net.minecraft.world.entity.animal.Wolf;
import net.neoforged.bus.api.EventPriority;
import net.neoforged.fml.common.Mod;
import net.neoforged.neoforge.common.NeoForge;
import net.neoforged.neoforge.common.util.FakePlayerFactory;
import net.neoforged.neoforge.event.server.ServerStartedEvent;

/** The same health observations against production NeoForge damage calls. */
@Mod("mcmodup_exec_check")
public final class ModernCombatExecutableSmoke {
    public ModernCombatExecutableSmoke() {
        NeoForge.EVENT_BUS.addListener(EventPriority.LOWEST, ModernCombatExecutableSmoke::check);
    }

    private static void check(ServerStartedEvent event) {
        try {
            var world = event.getServer().overworld();
            var owner = FakePlayerFactory.get(world, new GameProfile(UUID.randomUUID(), "ProbeOwner"));
            var stranger = FakePlayerFactory.get(world, new GameProfile(UUID.randomUUID(), "ProbeStranger"));
            Field field = ServerLevel.class.getDeclaredField("players");
            field.setAccessible(true);
            @SuppressWarnings("unchecked") List<ServerPlayer> players = (List<ServerPlayer>) field.get(world);
            players.add(owner);
            players.add(stranger);
            try {
                hit("owner_pet", wolf(world, owner), owner);
                hit("stranger_pet", wolf(world, owner), stranger);
                hit("adult", cow(world, false), owner);
                hit("baby", cow(world, true), stranger);
                hit("baby_no_attacker", cow(world, true), null);
                owner.setShiftKeyDown(true);
                hit("sneaking_owner_pet", wolf(world, owner), owner);
                hit("sneaking_baby", cow(world, true), owner);
                owner.setShiftKeyDown(false);
                Wolf cooling = wolf(world, owner);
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

    private static Wolf wolf(ServerLevel level, ServerPlayer owner) {
        Wolf wolf = EntityType.WOLF.create(level);
        wolf.setTame(true, true);
        wolf.setOwnerUUID(owner.getUUID());
        if (wolf.getOwner() != owner) throw new AssertionError("NeoForge wolf owner not found");
        return wolf;
    }

    private static Cow cow(ServerLevel level, boolean baby) {
        Cow cow = EntityType.COW.create(level);
        cow.setAge(baby ? -24000 : 0);
        if (cow.isBaby() != baby) throw new AssertionError("NeoForge cow age mismatch");
        return cow;
    }

    private static void hit(String name, LivingEntity victim, ServerPlayer actor) { hit(name, victim, actor, 2F); }

    private static void hit(String name, LivingEntity victim, ServerPlayer actor, float amount) {
        DamageSource source = actor == null ? victim.damageSources().generic() : actor.damageSources().playerAttack(actor);
        float before = victim.getHealth();
        boolean accepted = victim.hurt(source, amount);
        float lost = before - victim.getHealth();
        System.out.println("MCMODUP_COMBAT_EXEC_CASE " + name + " " + lost + " " + accepted);
    }
}
