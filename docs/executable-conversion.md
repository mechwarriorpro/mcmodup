# Automatic conversion that keeps the original code

`update-pack` has a Forge **1.7.10** executable backend for isolated mods that use its implemented server lifecycle and player event API. It takes an original archive, relinks **all** of its classes, and generates a NeoForge entrypoint. The original methods still run, including branches, multiple classes, Java 8 lambdas, configuration I/O, and timers. The shared bridge supplies lifecycle events, the FML player bus, and a small set of server and player-list operations. There is no source manifest, matching modern mod, mod-specific Java rewrite, or Legacy Connector in the output.

```sh
python -m mcmodup update-pack LegacyPack --target NeoForgeServer \
  --mod 'mods/sleepingserverstoppermod-forge-4.1.0+1.7.10.jar' \
  --original-only --allow-executable-preview --output-pack .mcmodup/ExecutablePreview --json
```

Use an actual NeoForge **21.1.267** dedicated server install for Minecraft **1.21.1**, with JDK 21 available. The updater uses the target's installed ASM and compiler classpath. It reads the original as data while converting; it does not launch the legacy mod or start a server. The generated JAR runs the original mod's code when you launch it, so use trusted inputs and a disposable new world. Keep the JAR local unless you have redistribution rights.

The output report distinguishes `automatic-executable-preview` from the classless recipe preview and from a reviewed-source build. The generated JAR includes `META-INF/mcmodup/executable-conversion.json` with the original SHA-256, entrypoint, original classes, callbacks, and mapped game API calls. Unsupported references, resources, or loader hooks block the *whole* archive. The linker does not insert empty substitutes. A staged JAR still reports `parity_verified: false`.

## What has been tested

The [executable workflow](../.github/workflows/executable-conversion.yml) downloads the exact published [Sleeping Server Stopper 4.1.0](https://github.com/MadaHaz/SleepingServerStopper/releases/tag/v4.1.0) Forge 1.7.10 JAR. The [first successful run](https://github.com/mechwarriorpro/mcmodup/actions/runs/51041040824) relinked all eight original classes and compared the unmodified original on Forge with the generated JAR on stock NeoForge. Both read a zero-minute setting, rewrote it to one minute, and shut down cleanly on their own after the idle countdown. Neither runtime had a test probe or a modern replacement during that check.

The [follow-up run](https://github.com/mechwarriorpro/mcmodup/actions/runs/51041770607) measured 60.0 seconds from countdown to shutdown on both. With startup shutdown disabled, test-only Forge and NeoForge probes dispatched matched player events: two joins and a non-last logout did not start a timer, the last logout armed it, a rejoin cancelled it, and another last logout rearmed it. This tests the event path with controlled player lists, not a networked client. The generated JAR was not modified between the runs.

In the same follow-up run, both exact Minechem originals were declined with no output, individually and together. FINAL targets Forge 1.6.4, outside this profile; .394 declares a legacy `FMLAT` access transformer, which is not translated. Combining both also requires distinct mod, class and registry namespaces.

## What is still needed for full parity

The linker is infrastructure for preserving behavior, not a complete legacy runtime. In this profile, registries, modded blocks and items, block entity ticks and persistence, client rendering, GUIs, custom networking, dependencies and coremods are not implemented. The old mutable player list is exposed as a read-only snapshot; legacy setup phases execute during NeoForge common setup. These choices are not verified equivalents for arbitrary mods. Minechem does not convert with this profile.

A full update needs both **complete API coverage for the exact dependency set** and **matching behavior in the game**. Adding an adapter should mean implementing a shared API with original-versus-converted checks, not dropping unknown calls or recreating each mod's logic. For complex mods, first cover registries and world/block-entity lifecycle, then persistence, client interaction and networking, and cross-mod integrations. Replay the same scenarios on the exact original and the converted pack, including save/reload, configuration variants, and server/client when applicable. Old save import is a separate migration to verify. Booting, static linkage, and a passing subset of tests are not a proof of full parity.
