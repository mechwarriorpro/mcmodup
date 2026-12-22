# Let the updater write a native port

`mcmodup rewrite-mod` is the model-backed backend for original Forge archives. It targets **Minecraft 1.21.1 / NeoForge 21.1.267**. It does not look up a replacement mod, use a hand-written per-mod port recipe, or require that the old Java or bytecode survive. It asks the model to reproduce the original features with modern APIs and keeps the original assets separate from generated code.

## Run it

Use Python 3.11+, JDK 21, a trusted local Vineflower release JAR and a model served by an OpenAI-compatible `/chat/completions` endpoint. The generated project uses the pinned Gradle wrapper and downloads the normal NeoForge build dependencies. For example, with a **locally running** model server:

```sh
python -m mcmodup rewrite-mod Original.jar \
  --source-version 1.7.10 --vineflower /tools/vineflower.jar \
  --api-base http://127.0.0.1:11434/v1 --model YOUR_MODEL \
  --allow-unverified-preview -o ./rewrite-result
```

Replace `YOUR_MODEL` with an installed model name. The updater sends decompiled code, asset names/hashes, simple translations, and, if used, behavioral observations to the endpoint you specify. Use a local endpoint for private code, or send code only to a provider you are authorized to use. HTTPS endpoints can use an API key selected by `--api-key-env VARIABLE`; don't put a key in the URL or command line. No credentials are written into the project or given to Gradle or the observation runner.

- `rewrite-mod OLD_PACK --mod mods/1.7.10/Original.jar …` selects one exact archive from a pack. The supported source profiles are 1.5.2, 1.6.4, and 1.7.10. A `--source-version` choice cannot override a conflicting exact declaration.
- Supply `--mcp EXACT_CONFIG --specialsource /tools/SpecialSource.jar` to recover that release's MCP names before inference. Otherwise the model sees the names Vineflower recovered from the original bytecode, which may be SRG or obfuscated.
- Use `--mod-id` to give two different releases separate namespaces when rewriting them individually. This does **not** resolve their interactions in a combined pack. If the archive doesn't establish one valid ID, supply an explicit native ID; the tool still scans the entire selected archive.
- `--attempts` bounds fresh generation/build attempts (default 3). `--context-chars` controls the JSON request budget rather than the provider's token limit. For larger archives the analysis is batched and the model can request exact source chunks by ID and produce a draft in up to 24 generation turns per attempt. No draft files run or compile until the complete project passes validation. If the feature inventory or model response cannot fit, the command stops or reports the blocker; it doesn't silently discard source classes.

The result directory contains `rewrite-report.json`, the last schema-valid `project/` for review, and, only if the gates pass, `mods/<id>-1.0.0-ai-preview.jar`. The JAR is native and should go in `mods/` on the pinned NeoForge target, but review generated Java before installing it. The updater itself does not launch it unless you explicitly supply a trusted observation runner. Both the JAR and its report mark it as a preview; compiling successfully does not imply that any gameplay has been checked.

## What the tool does

1. **Read the original**: fingerprint the archive, inventory its JVM classes, and decompile a class-only copy without loading or compiling the old mod. Stop on an incomplete class scan.
2. **Inventory features**: ask the model to inspect every source chunk and cite the source chunks for the features it found. The inventory is frozen before code generation. Model coverage is a claim, not test evidence.
3. **Generate and build**: ask for Java and JSON resources in the native namespace. MCModUp supplies the Gradle build and loader metadata; the model cannot provide shell commands, build scripts, loader hooks or embedded JARs. Each build starts in a clean workspace with annotation processing disabled. Native compilation errors or measured behavior differences are passed back for another implementation attempt. If fixed Gradle or NeoForge dependencies cannot be downloaded, the updater reports a toolchain blocker rather than asking the model to change otherwise unrelated Java.
4. **Keep original assets**: copy textures, sounds and other recognized resources from the original, not the model. Relocate paths and convert simple `.lang` entries losslessly to JSON while retaining the original `.lang` bytes. The report records each original hash, retained path and runtime path/hash. Unmappable art is kept as reference bytes and reported as a gap, not replaced. Asset byte checks alone don't establish that the art renders or is used correctly.
5. **Compare**: if you supply an independent observer, freeze its exact-original observations and compare each candidate against them. Missing, changed and unexpected observations block the JAR even with preview opt-in. Without preview opt-in, missing feature evidence, declared differences, unresolved dependencies, and original assets without matching use evidence also block it. A general client boot or gameplay check doesn't cover every resource. The tool does not set `parity_verified: true`: tests only establish the cases they actually cover.

## Independent original vs. target checks

For comparison, use `--oracle /path/to/trusted-observer`. With no oracle, the command requires `--allow-unverified-preview`. The observer is an executable you trust; it must run the supplied JAR in a **disposable, isolated instance**. Both legacy originals and generated Java are untrusted. Don't use an everyday game instance, mount credentials or existing saves, or run the observer with elevated permissions.

MCModUp invokes the observer with three arguments: `original|target`, the absolute JAR path, and the corresponding Minecraft version. It uses a fresh working directory. The executable installs that JAR with any required reference dependencies, launches the appropriate runtime, runs the same independent scenarios, and emits only JSON to stdout. Put diagnostic logs on stderr. Example target observation:

```json
{
  "schema_version": 1,
  "jar_sha256": "<SHA-256 of the JAR passed to the observer>",
  "environment": {"minecraft": "1.21.1", "loader": "neoforge", "loader_version": "21.1.267"},
  "observations": {
    "catalyst.max_stack": {"side": "server", "value": 16},
    "catalyst.item_render": {"side": "client", "value": {"visible": true, "frames": 1}}
  }
}
```

The original reports `"loader": "forge"` and its exact Forge version. Use stable, semantic values: e.g. input accepted/rejected, output amount, side effects, and saved state after reload. Don't emit timestamps or raw runtime IDs that change between versions. The executable must use the same case IDs/sides on both sides. It runs a byte-identical snapshot of the original once, before any model request, and independently runs each candidate after compilation. The same runner executable is fingerprinted for the comparison. The model cannot change the observer or the expected values; it can only change the candidate. One baked model, one successful boot, or one registry query cannot verify a large mod.

For each case that actually exercises original resources, add `"resources": {"<observed path within the tested archive>": "<SHA-256 of bytes resolved at runtime>"}` alongside `side` and `value`. On the original side, list the original archive paths used; on the target side, list the corresponding native paths actually used. The updater corroborates hashes against each exact archive and compares the declared relocation (including converted locale JSON). For example, an item-render case can record the resolved sprite path and source bytes alongside its measured appearance. Do not list a file merely because it was found in the ZIP or mention a generated model JSON if it has no counterpart in the original. Missing a resource that the original used is a measured difference, even if the case's other values happen to match. In the report, `comparison.matched_assets` links observed original resources to the matching cases. The trusted runner must establish use; matching member hashes cannot establish it on their own.

## Rewrite a selection from a pack

Use `rewrite-pack` if you need multiple originals updated together. It accepts an installed pack directory or a ZIP that contains the actual mod archives. By default it selects every archive (up to 32); repeat `--mod` to select a subset. It reads exact version declarations or versioned folders for each input. For archives without this evidence, supply a verified `--source-version` for a same-version selection rather than guessing based on filenames.

```sh
python -m mcmodup rewrite-pack OldPack --mod mods/First.jar --mod mods/Second.jar \
  --vineflower /tools/vineflower.jar --api-base http://127.0.0.1:11434/v1 \
  --model YOUR_MODEL --oracle /tools/observe-mod --pack-oracle /tools/observe-pack \
  -o ./pack-rewrite-result
```

The same rewrite pipeline runs for each selected original. Distinct originals with the same legacy ID receive unique, reproducible native IDs based on source version and SHA-256; the same bytes selected twice are rejected. `rewrite-pack-report.json` records the IDs, hashes, individual reports and combined checks. JARs are staged together in `mods/`, never as a partial pack. If an original is blocked, the other candidates' reviewable projects remain in `candidates/` but no JARs are published.

By default, the group also needs an independent combined client/dedicated-server check. `--pack-oracle` receives the absolute path to the scratch `mods/` directory and `1.21.1`. Copy only those JARs into disposable target runtimes, run the combined scenarios, and return JSON with `schema_version`, `minecraft`, `neoforge`, and `instances`. Each of `instances.client` and `instances.server` must contain `loaded` (exact generated mod IDs mapped to the SHA-256 of the JARs that actually loaded) and `checks` (named checks that passed). For example:

```json
{
  "schema_version": 1, "minecraft": "1.21.1", "neoforge": "21.1.267",
  "instances": {
    "client": {"loaded": {"example": "<sha256>"}, "checks": {"world-entry": true}},
    "server": {"loaded": {"example": "<sha256>"}, "checks": {"world-start": true}}
  }
}
```

Use `--allow-unverified-preview` only to try the group without complete evidence. It never skips a failed check from a supplied observer. Combined checks establish that the exact new JARs were exercised together; they don't replace the per-mod checks against the originals or prove that integrations match.

## Run the same eight-original benchmark with your model

Use the original archive pins and layout from the [mixed-pack workflow](../.github/workflows/mixed-legacy-pack.yml). The benchmark takes a private fixture directory containing `voltz.zip` and the downloaded files under `legacy/mods/`. It verifies the eight input hashes and calls `rewrite-pack` without native controls or reviewed source ports:

```sh
PYTHONPATH=.:tests python -m ai_mixed_pack_benchmark ./mixed-pack-fixture \
  --vineflower /tools/vineflower.jar --api-base http://127.0.0.1:11434/v1 \
  --model YOUR_MODEL --oracle /tools/observe-mod --pack-oracle /tools/observe-pack \
  -o ./mixed-pack-rewrite
```

It reports how many originals passed the configured individual gates and how many were staged together. Neither count is a full-parity score. The [deterministic `update-pack` modes](native-pack-updates.md) still have their own separate benchmark.

## Current limits

A rewrite still builds against stock NeoForge, not other generated providers. The tool reports dependencies it can't port and doesn't automatically discover or implement every necessary runtime probe, migrate legacy saves, or verify every behavior. The integration workflow uses a scripted endpoint for repeatable build and runtime checks on a small synthetic original, not evidence that a live model can fully port either Minechem release or the mixed pack. Its client probe checks the candidate's baked sprite and original bytes, not a side-by-side comparison against a legacy client.
