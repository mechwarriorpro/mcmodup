package @PACKAGE@;

import java.io.File;
import java.lang.annotation.Retention;
import java.lang.annotation.RetentionPolicy;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.List;
import net.minecraft.server.MinecraftServer;
import net.minecraft.world.damagesource.DamageSource;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.OwnableEntity;
import net.minecraft.world.entity.player.Player;
import net.neoforged.bus.api.IEventBus;
import net.neoforged.fml.event.lifecycle.FMLCommonSetupEvent;
import net.neoforged.fml.loading.FMLPaths;
import net.neoforged.neoforge.common.NeoForge;
import net.neoforged.neoforge.common.damagesource.DamageContainer;
import net.neoforged.neoforge.event.entity.living.LivingIncomingDamageEvent;
import net.neoforged.neoforge.event.entity.player.PlayerEvent;
import net.neoforged.neoforge.event.server.ServerStartedEvent;
import net.neoforged.neoforge.event.server.ServerStoppedEvent;
import net.neoforged.neoforge.event.server.ServerStoppingEvent;
import net.neoforged.neoforge.server.ServerLifecycleHooks;

/** Generic 1.7.10 FML server ABI. Each generated mod owns its own listener bus. */
public final class Bridge {
    private Bridge() {}

    @Retention(RetentionPolicy.RUNTIME)
    public @interface LegacyMod {
        String modid();
        String name() default "";
        String version() default "";
        String acceptedMinecraftVersions() default "";
        String acceptableRemoteVersions() default "";
        String dependencies() default "";
    }
    @Retention(RetentionPolicy.RUNTIME) public @interface Lifecycle {}
    @Retention(RetentionPolicy.RUNTIME) public @interface Subscribe {}

    public static final class PreInit {
        private final String legacyId;
        private PreInit(String legacyId) { this.legacyId = legacyId; }
        public File getModConfigurationDirectory() { return FMLPaths.CONFIGDIR.get().toFile(); }
        public File getSuggestedConfigurationFile() { return new File(getModConfigurationDirectory(), legacyId + ".cfg"); }
    }
    public static final class Init {}
    public static final class PostInit {}
    public static final class Started {}
    public static final class Stopping {}

    public static class LegacyPlayerEvent {
        public final Player player;
        private LegacyPlayerEvent(Player player) { this.player = player; }
        public static final class Login extends LegacyPlayerEvent {
            private Login(Player player) { super(player); }
        }
        public static final class Logout extends LegacyPlayerEvent {
            private Logout(Player player) { super(player); }
        }
    }

    public static final class Forge {
        public static final Bus EVENT_BUS = new Bus();
        private Forge() {}
    }

    public static final class LegacyLivingHurt {
        public final LivingEntity entityLiving;
        public final DamageSource source;
        private boolean canceled;
        private LegacyLivingHurt(LivingEntity entity, DamageSource source) {
            entityLiving = entity;
            this.source = source;
        }
        public void setCanceled(boolean canceled) { this.canceled = canceled; }
    }

    // Keep the original method declarations linkable on a dedicated runtime.
    // These GUI events have no producer in the dedicated profile, just as legacy
    // GuiConfig is not run on a dedicated server. No constructor or post API is exposed.
    public static class ClientConfigEvent {
        private ClientConfigEvent() {}
        public static final class Changed extends ClientConfigEvent {
            public final String modID;
            private Changed(String modID) { this.modID = modID; }
        }
    }

    public static Entity owner(OwnableEntity ownable) { return ownable.getOwner(); }

    public static final class Fml {
        private static final Fml INSTANCE = new Fml();
        private final Bus bus = new Bus();
        public static Fml instance() { return INSTANCE; }
        public Bus bus() { return bus; }
    }

    public static final class Bus {
        private final List<Object> listeners = new ArrayList<>();
        public synchronized void register(Object listener) {
            if (listeners.stream().noneMatch(existing -> existing == listener)) listeners.add(listener);
        }
        public synchronized void unregister(Object listener) {
            listeners.removeIf(existing -> existing == listener);
        }
        private synchronized boolean isEmpty() { return listeners.isEmpty(); }
        private void post(Object event) {
            final List<Object> snapshot;
            synchronized (this) { snapshot = List.copyOf(listeners); }
            for (Object listener : snapshot) {
                for (Method method : listener.getClass().getMethods()) {
                    // The only admitted subscription options are NORMAL and receiveCanceled=false.
                    if (event instanceof LegacyLivingHurt hurt && hurt.canceled) return;
                    if (method.isAnnotationPresent(Subscribe.class) && takes(method, event)) invoke(listener, method, event);
                }
            }
        }
    }

    public static final class Server {
        private static Server current;
        private final MinecraftServer modern;
        private Server(MinecraftServer modern) { this.modern = modern; }
        public static synchronized Server getServer() {
            final MinecraftServer server = ServerLifecycleHooks.getCurrentServer();
            if (server == null) return null;
            if (current == null || current.modern != server) current = new Server(server);
            return current;
        }
        private static synchronized void afterStop(MinecraftServer server) {
            if (current != null && current.modern == server) current = null;
        }
        public int getCurrentPlayerCount() { return modern.getPlayerCount(); }
        public boolean isDedicatedServer() { return modern.isDedicatedServer(); }
        public void initiateShutdown() { modern.halt(false); }
        public Players getConfigurationManager() { return new Players(modern.getPlayerList().getPlayers()); }
    }

    public static final class Players {
        // Read-only snapshot; references inside it retain the event player's identity.
        public final List<? extends Player> playerEntityList;
        private Players(List<? extends Player> players) { playerEntityList = List.copyOf(players); }
    }

    static void install(IEventBus bus, String entry, String legacyId) {
        final Object mod;
        try {
            mod = Class.forName(entry, true, Bridge.class.getClassLoader()).getConstructor().newInstance();
        } catch (ReflectiveOperationException failure) {
            throw new IllegalStateException("Could not construct original mod " + entry, failure);
        }
        bus.addListener((FMLCommonSetupEvent event) -> event.enqueueWork(() -> {
            phase(mod, new PreInit(legacyId));
            phase(mod, new Init());
            phase(mod, new PostInit());
        }));
        NeoForge.EVENT_BUS.addListener((ServerStartedEvent event) -> phase(mod, new Started()));
        NeoForge.EVENT_BUS.addListener((ServerStoppingEvent event) -> phase(mod, new Stopping()));
        NeoForge.EVENT_BUS.addListener((ServerStoppedEvent event) -> Server.afterStop(event.getServer()));
        NeoForge.EVENT_BUS.addListener(Bridge::armHurtCallback);
        NeoForge.EVENT_BUS.addListener((PlayerEvent.PlayerLoggedInEvent event) ->
                Fml.instance().bus().post(new LegacyPlayerEvent.Login(event.getEntity())));
        NeoForge.EVENT_BUS.addListener((PlayerEvent.PlayerLoggedOutEvent event) ->
                Fml.instance().bus().post(new LegacyPlayerEvent.Logout(event.getEntity())));
    }

    private static void armHurtCallback(LivingIncomingDamageEvent event) {
        if (Forge.EVENT_BUS.isEmpty()) return;
        // The legacy hook is in damageEntity, *after* the cooldown/attack has
        // been accepted. Cancelling the incoming event would instead reject
        // the attack itself. Use the damage reduction callback once mitigation
        // is reached. The target computes armor reduction before this callback.
        event.addReductionModifier(DamageContainer.Reduction.ARMOR, (container, reduction) -> {
            final var legacy = new LegacyLivingHurt(event.getEntity(), container.getSource());
            Forge.EVENT_BUS.post(legacy);
            return legacy.canceled ? container.getNewDamage() : reduction;
        });
    }

    private static boolean takes(Method method, Object event) {
        return method.getParameterCount() == 1 && method.getParameterTypes()[0] == event.getClass();
    }

    private static void phase(Object target, Object event) {
        for (Method method : target.getClass().getDeclaredMethods()) {
            if (method.isAnnotationPresent(Lifecycle.class) && takes(method, event)) invoke(target, method, event);
        }
    }

    private static void invoke(Object target, Method method, Object event) {
        try {
            method.setAccessible(true);
            method.invoke(target, event);
        } catch (InvocationTargetException failure) {
            throw new IllegalStateException("Original handler failed: " + method, failure.getCause());
        } catch (ReflectiveOperationException failure) {
            throw new IllegalStateException("Could not invoke original handler: " + method, failure);
        }
    }
}
