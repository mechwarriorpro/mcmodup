"""Relink complete Forge archives to a bounded, implemented server API bridge.

The updater does not execute the original, decompile it, synthesize missing
members, or select mod-specific rewrites. A whole archive either links against
this profile or is declined. Successful linking is *not* parity verification.
"""

from dataclasses import dataclass, replace
import json
import os
from pathlib import Path
import re
import subprocess
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from . import MINECRAFT_VERSION, NEOFORGE_VERSION
from .audit import ModMetadata, _read_metadata
from .classfiles import CLASS_LIMIT, DESCRIPTOR_CLASSES, LEGACY_MOD_ANNOTATION, Symbol, class_entries, read_class
from .inputs import InputError, open_input
from .port import _metadata
from .runtime import InstanceRuntime, file_digest
from .source_ports import MOD_ID, RESERVED, VERSION, _java_bin, require_jdk, safe_component


PROVENANCE = "META-INF/mcmodup/executable-conversion.json"
PROFILE = "forge1710-dedicated-events-v2"
SOURCE_VERSION = "1.7.10"
TEMPLATES = Path(__file__).with_name("templates") / "executable"
MAX_TOTAL = 16 * 1024 * 1024
MAX_CLASSES = 1024
_FML = "cpw/mods/fml/common/"
_EVENT = _FML + "event/"
_PLAYER_EVENT = _FML + "gameevent/PlayerEvent"
_SERVER = "net/minecraft/server/MinecraftServer"
_MANAGER = "net/minecraft/server/management/ServerConfigurationManager"
_PLAYER = "net/minecraft/entity/player/EntityPlayer"
_ENTITY = "net/minecraft/entity/Entity"
_LIVING = _ENTITY + "LivingBase"
_AGEABLE = _ENTITY + "Ageable"
_OWNABLE = "net/minecraft/entity/IEntityOwnable"
_DAMAGE = "net/minecraft/util/DamageSource"
_FORGE = "net/minecraftforge/common/MinecraftForge"
_HURT = "net/minecraftforge/event/entity/living/LivingHurtEvent"
_CONFIG = "net/minecraftforge/common/config/Configuration"
_CONFIG_GUI = "cpw/mods/fml/client/event/ConfigChangedEvent"
_CONFIG_CHANGED = _CONFIG_GUI + "$OnConfigChangedEvent"
_BUS = _FML + "eventhandler/EventBus"
_FML_HANDLER = _FML + "FMLCommonHandler"
_PHASE = "L" + _FML + "Mod$EventHandler;"
_SUBSCRIBE = "L" + _FML + "eventhandler/SubscribeEvent;"
_PHASE_TYPES = {f"{_EVENT}FML{old}Event": new for old, new in (
    ("PreInitialization", "PreInit"), ("Initialization", "Init"), ("PostInitialization", "PostInit"),
    ("ServerStarted", "Started"), ("ServerStopping", "Stopping"),
)}
_PLAYER_TYPES = {_PLAYER_EVENT + "$PlayerLoggedInEvent": "Login", _PLAYER_EVENT + "$PlayerLoggedOutEvent": "Logout"}
_TYPES = {
    **{owner: f"@Bridge${name}" for owner, name in _PHASE_TYPES.items()},
    **{owner: f"@Bridge$LegacyPlayerEvent${name}" for owner, name in _PLAYER_TYPES.items()},
    _PLAYER_EVENT: "@Bridge$LegacyPlayerEvent",
    _FML + "Mod": "@Bridge$LegacyMod",
    _FML + "Mod$EventHandler": "@Bridge$Lifecycle",
    _FML + "eventhandler/SubscribeEvent": "@Bridge$Subscribe",
    _FML_HANDLER: "@Bridge$Fml",
    _BUS: "@Bridge$Bus",
    _FORGE: "@Bridge$Forge",
    _HURT: "@Bridge$LegacyLivingHurt",
    _CONFIG: "@ForgeConfig",
    _CONFIG_GUI: "@Bridge$ClientConfigEvent",
    _CONFIG_CHANGED: "@Bridge$ClientConfigEvent$Changed",
    _ENTITY: "net/minecraft/world/entity/Entity",
    _LIVING: "net/minecraft/world/entity/LivingEntity",
    _OWNABLE: "net/minecraft/world/entity/OwnableEntity",
    _AGEABLE: "net/minecraft/world/entity/AgeableMob",
    _DAMAGE: "net/minecraft/world/damagesource/DamageSource",
    _SERVER: "@Bridge$Server",
    _MANAGER: "@Bridge$Players",
    _PLAYER: "net/minecraft/world/entity/player/Player",
    _PLAYER + "MP": "net/minecraft/server/level/ServerPlayer",
}
_MEMBERS = {
    **{Symbol(_EVENT + "FMLPreInitializationEvent", name, "()Ljava/io/File;"): name
       for name in ("getModConfigurationDirectory", "getSuggestedConfigurationFile")},
    Symbol(_FORGE, "EVENT_BUS", f"L{_BUS};"): "EVENT_BUS",
    Symbol(_HURT, "entityLiving", f"L{_LIVING};"): "entityLiving",
    Symbol(_HURT, "source", f"L{_DAMAGE};"): "source",
    Symbol(_HURT, "setCanceled", "(Z)V"): "setCanceled",
    Symbol(_CONFIG_CHANGED, "modID", "Ljava/lang/String;"): "modID",
    Symbol(_CONFIG, "<init>", "(Ljava/io/File;)V"): "<init>",
    Symbol(_CONFIG, "getBoolean", "(Ljava/lang/String;Ljava/lang/String;ZLjava/lang/String;)Z"): "getBoolean",
    Symbol(_CONFIG, "save", "()V"): "save",
    **{Symbol(owner, name, desc): modern for owner, srg, mcp, modern, desc in (
        (_ENTITY, "func_110124_au", "getUniqueID", "getUUID", "()Ljava/util/UUID;"),
        (_ENTITY, "func_70093_af", "isSneaking", "isShiftKeyDown", "()Z"),
        (_AGEABLE, "func_70631_g_", "isChild", "isBaby", "()Z"),
        (_DAMAGE, "func_76346_g", "getEntity", "getEntity", f"()L{_ENTITY};"),
    ) for name in (srg, mcp)},
    Symbol(_FML_HANDLER, "instance", f"()L{_FML_HANDLER};"): "instance",
    Symbol(_FML_HANDLER, "bus", f"()L{_BUS};"): "bus",
    **{Symbol(_BUS, name, "(Ljava/lang/Object;)V"): name for name in ("register", "unregister")},
    **{Symbol(owner, "player", f"L{_PLAYER};"): "player" for owner in (_PLAYER_EVENT, *_PLAYER_TYPES)},
    **{Symbol(_MANAGER, name, "Ljava/util/List;"): "playerEntityList" for name in ("field_72404_b", "playerEntityList")},
    **{Symbol(_SERVER, name, desc): mcp for srg, mcp, desc in (
        ("func_71276_C", "getServer", f"()L{_SERVER};"),
        ("func_71233_x", "getCurrentPlayerCount", "()I"),
        ("func_71262_S", "isDedicatedServer", "()Z"),
        ("func_71263_m", "initiateShutdown", "()V"),
        ("func_71203_ab", "getConfigurationManager", f"()L{_MANAGER};"),
    ) for name in (srg, mcp)},
}
# Related signatures can differ by more than the method name. This delegate keeps
# the original stack contract by making the old interface receiver an explicit argument.
_DELEGATES = {Symbol(_OWNABLE, name, f"()L{_ENTITY};"):
              ("@Bridge", "owner", f"(L{_TYPES[_OWNABLE]};)L{_TYPES[_ENTITY]};")
              for name in ("func_70902_q", "getOwner")}

_PLATFORM = ("java/lang/", "java/util/", "java/io/", "java/nio/charset/", "org/apache/logging/log4j/")
_RESERVED = ("java/", "javax/", "jdk/", "sun/", "com/sun/", "net/minecraft/", "net/minecraftforge/", "net/neoforged/",
             "cpw/mods/", "mcmodup_linked/", "org/objectweb/asm/", "org/apache/logging/")
_DOCUMENT = re.compile(r"(?:META-INF/)?(?:license|readme|copying|notice)(?:[.][a-z0-9]+)?", re.I)
_MANIFEST_KEYS = {"manifest-version", "implementation-title", "implementation-version", "implementation-vendor",
                  "specification-title", "specification-version", "specification-vendor", "created-by", "built-by", "build-jdk",
                  "build-jdk-spec"}


@dataclass(frozen=True)
class ExecutableConversion:
    source_sha256: str
    entrypoint: str
    legacy_id: str
    mod_id: str
    version: str
    name: str
    description: str
    authors: str
    license: str
    classes: tuple[str, ...]
    platform: tuple[str, ...]
    bindings: tuple[str, ...]
    lifecycle: tuple[str, ...]
    subscribers: tuple[str, ...]
    documents: tuple[str, ...]
    inactive_client_handlers: tuple[str, ...] = ()
    unbound_metadata_ids: tuple[str, ...] = ()
    target_abi_checked: bool = False

    @property
    def filename(self) -> str:
        return f"{self.mod_id}-{self.version}-executable-preview-{MINECRAFT_VERSION}.jar"

    @property
    def package(self) -> str:
        return f"mcmodup_linked.m_{self.mod_id}"

    def report(self) -> dict:
        limitations = ["Only the listed Forge 1.7.10 dedicated-server ABI is implemented, not the general Forge API.",
                       "NeoForge common setup supplies the three FML setup phases; ordering with other mods is not verified.",
                       "The legacy server player list is a read-only snapshot. Staging does not verify gameplay or saves."]
        if self.inactive_client_handlers:
            limitations.append("Client GUI notification handlers are retained but inactive on a dedicated server. Clients are unsupported.")
        if any(binding.startswith(_HURT + "#") for binding in self.bindings):
            limitations.append("LivingHurtEvent cancellation is applied during target armor reduction, after accepting the hit. "
                               "Armor effects and event order are not equivalent to the legacy pre-armor hook.")
        if any(binding.startswith(_CONFIG + "#") for binding in self.bindings):
            limitations.append("Only flat boolean Forge .cfg categories are implemented. Other config syntax is rejected.")
        return {"profile": PROFILE, "side": "dedicated-server", "source_minecraft": SOURCE_VERSION, "source_mod_id": self.legacy_id,
                "source_sha256": self.source_sha256, "entrypoint": self.entrypoint, "original_classes": list(self.classes),
                "lifecycle_handlers": list(self.lifecycle), "event_subscribers": list(self.subscribers),
                "inactive_client_handlers": list(self.inactive_client_handlers),
                "bridged_members": list(self.bindings), "unbound_metadata_ids": list(self.unbound_metadata_ids),
                "verification": "offline-target-abi" if self.target_abi_checked else "closed-archive-api-allowlist",
                "preview": True, "parity_verified": False, "limitations": limitations}


def _platform_reference(ref: Symbol) -> bool:
    owner, name = ref.owner, ref.name
    if (not owner.startswith(_PLATFORM) or owner.startswith(("java/lang/reflect/", "java/lang/foreign/")) or
            owner in {"java/lang/ClassLoader", "java/lang/SecurityManager", "java/util/ServiceLoader"}):
        return False
    if owner == "java/lang/Class" and name not in {"", "desiredAssertionStatus"}:
        return False
    if owner.startswith("java/lang/invoke/") and name and (
            owner != "java/lang/invoke/LambdaMetafactory" or name not in {"metafactory", "altMetafactory"}):
        return False
    return not (owner in {"java/lang/System", "java/lang/Runtime"} and name in {"load", "loadLibrary"})


def _handler(class_name, name, desc, flags, annotations, root) -> tuple[str, str] | None:
    annotations = [row for row in annotations if row.descriptor != "Ljava/lang/Deprecated;"]
    if not annotations:
        return None
    label = f"{class_name}#{name}{desc}"
    if len(annotations) != 1 or annotations[0].values or flags & (0x100 | 0x400):
        raise InputError(f"unsupported executable annotation options at {label}")
    kind = annotations[0].descriptor
    if kind == _PHASE and class_name == root and desc in {f"(L{owner};)V" for owner in _PHASE_TYPES}:
        return "lifecycle", label
    if kind == _SUBSCRIBE and flags & 0x1 and not flags & 0x8:
        if desc in {f"(L{owner};)V" for owner in (*_PLAYER_TYPES, _HURT)}:
            return "subscribe", label
        if desc == f"(L{_CONFIG_CHANGED};)V":
            return "inactive_client", label
    raise InputError(f"no executable bridge for handler {label} ({kind})")


def analyze(path: Path, version: str) -> ExecutableConversion:
    if version != SOURCE_VERSION:
        raise InputError(f"executable conversion currently needs exact Forge {SOURCE_VERSION} input")
    if not path.is_file() or path.stat().st_size > MAX_TOTAL:
        raise InputError("expected an original archive of at most 16 MiB")
    before = file_digest(path)
    with open_input(path) as original:
        files = original.files
        classes = class_entries(files)
        if (original.warnings or sum(not entry.is_dir() for entry in original.archive.infolist()) != len(files) or
                len({name.casefold() for name in files}) != len(files)):
            raise InputError("executable conversion requires a complete archive with no skipped, duplicate or unsafe entries")
        if not 1 <= len(classes) <= MAX_CLASSES:
            raise InputError(f"executable conversion supports 1–{MAX_CLASSES} class files (found {len(classes)})")
        size = sum(entry.file_size for entry in files.values())
        if size > MAX_TOTAL or len(files) > MAX_CLASSES + 32:
            raise InputError(f"executable archive exceeds the profile's input bound: {size:,} expanded bytes and {len(files):,} entries; "
                             f"limit {MAX_TOTAL:,} bytes and {MAX_CLASSES + 32:,} entries")
        if any(owner.startswith(_RESERVED) or "/" not in owner for owner in classes):
            raise InputError("the archive owns a reserved or unnamed Java package")
        if any(not safe_component(part) for member in classes.values() for part in member.split("/")):
            raise InputError("an original class cannot be materialized at a safe filesystem path")
        documents = []
        resources = set(files) - set(classes.values())
        if "META-INF/MANIFEST.MF" in resources:
            for line in original.text("META-INF/MANIFEST.MF").splitlines():
                if line.strip() and line.partition(": ")[0].casefold() not in _MANIFEST_KEYS:
                    raise InputError(f"unsupported manifest hook or attribute {line.partition(':')[0]!r}")
            resources.remove("META-INF/MANIFEST.MF")
        unmapped = []
        for member in sorted(resources - {"mcmod.info"}):
            if not _DOCUMENT.fullmatch(member):
                unmapped.append(member)
            else:
                original.read(member, 128 * 1024)
                documents.append(member)
        infos = []
        for owner, member in classes.items():
            data = original.read(member, CLASS_LIMIT)
            if len(data) < 8 or data[4:6] != b"\0\0" or not 49 <= int.from_bytes(data[6:8], "big") <= 52:
                raise InputError(f"{owner}: executable profile supports ordinary Java 5 through 8 class files")
            info = read_class(data, capture_annotations=True)
            if info.owner != owner or any(flag & 0x100 for flag in info.members.values()):
                raise InputError(f"{owner}: class/path mismatch or native JVM method")
            infos.append(info)
        roots = [(info, ann.values) for info in infos for ann in info.annotations if ann.descriptor == LEGACY_MOD_ANNOTATION]
        if len(roots) != 1:
            raise InputError("executable conversion requires exactly one FML @Mod entrypoint")
        root, values = roots[0]
        if (not root.access & 0x1 or root.access & (0x200 | 0x400) or
                not root.members.get(("<init>", "()V"), 0) & 0x1):
            raise InputError("original entrypoint must expose a public no-argument constructor")
        if (values.keys() - {"modid", "name", "version", "acceptedMinecraftVersions", "acceptableRemoteVersions", "dependencies"} or
                any(not isinstance(value, str) for value in values.values()) or values.get("dependencies", "").strip() or
                values.get("acceptedMinecraftVersions", "") not in {"", SOURCE_VERSION, f"[{SOURCE_VERSION}]"} or
                values.get("acceptableRemoteVersions", "") not in {"", "*"}):
            raise InputError("unmapped Forge dependency, version range, networking or loader option")
        legacy_id, release = values.get("modid", ""), values.get("version", "")
        mod_id = legacy_id.lower()
        if not MOD_ID.fullmatch(mod_id) or mod_id in RESERVED or not VERSION.fullmatch(release):
            raise InputError("legacy ID or version cannot be represented in NeoForge metadata")
        meta, unbound = ModMetadata(""), ()
        if "mcmod.info" in files:
            text = original.text("mcmod.info")
            rows = _read_metadata(text, "mcmod.info")
            raw = json.loads(text)
            raw = raw.get("modList", [raw]) if isinstance(raw, dict) else raw
            bound = [(a, b) for a, b in zip(raw, rows) if b.mod_id == legacy_id]
            if len(bound) > 1:
                raise InputError("ambiguous FML metadata binding")
            if bound:
                props, meta = bound[0]
                if (props.get("parent") or str(props.get("useDependencyInformation", "")).casefold() not in {"", "false"} or
                        meta.minecraft not in {"", SOURCE_VERSION}):
                    raise InputError("unsupported effective FML metadata dependencies or Minecraft declaration")
            unbound = tuple(sorted({row.mod_id for row in rows if row.mod_id != legacy_id}))
        platform, bindings, missing = set(), set(), set()
        handlers = {"lifecycle": [], "subscribe": [], "inactive_client": []}
        for info in infos:
            if any(ann.descriptor not in {LEGACY_MOD_ANNOTATION, "Ljava/lang/Deprecated;"} for ann in info.annotations):
                raise InputError(f"no executable binding for a class annotation on {info.owner}")
            if any(parent in _TYPES for parent in info.parents):
                raise InputError(f"legacy platform subclassing is not supported: {info.owner}")
            for (name, desc), annotations in sorted(info.member_annotations.items()):
                if match := _handler(info.owner, name, desc, info.members[name, desc], annotations, root.owner):
                    kind, label = match
                    handlers[kind].append(label)
            refs = info.references | {Symbol(owner) for _, desc in info.members for owner in DESCRIPTOR_CLASSES.findall(desc)}
            for ref in refs:
                if ref.owner in classes:
                    continue
                if ref.owner in _TYPES and (not ref.name or ref in _MEMBERS or ref in _DELEGATES):
                    if ref.name:
                        bindings.add(ref.key)
                elif _platform_reference(ref):
                    platform.add(ref.owner)
                else:
                    missing.add(ref.key)
        if missing:
            detail = ", ".join(sorted(missing)[:10])
            raise InputError(f"{len(missing)} unsupported JVM reference(s); no stubs generated: {detail}")
        if unmapped:
            raise InputError(f"no executable resource mapping for {unmapped[0]!r} ({len(unmapped)} unsupported entries)")
        lifecycle = tuple(handlers["lifecycle"])
        if not lifecycle or len(lifecycle) != len({label.partition("(")[2] for label in lifecycle}):
            raise InputError("expected unambiguous legacy lifecycle handlers")
    if before != file_digest(path):
        raise InputError("original archive changed during executable analysis")
    return ExecutableConversion(before, root.owner, legacy_id, mod_id, release, meta.name or values.get("name") or mod_id,
                                meta.description, meta.authors, meta.license or "Original mod license applies (local conversion)",
                                tuple(sorted(classes)), tuple(sorted(platform)), tuple(sorted(bindings)), lifecycle,
                                tuple(sorted(handlers["subscribe"])), tuple(documents),
                                tuple(sorted(handlers["inactive_client"])), unbound)


def _tool(command: list[str], cwd: Path, description: str) -> None:
    try:
        env = os.environ.copy()
        for option in ("JAVA_TOOL_OPTIONS", "JDK_JAVA_OPTIONS", "_JAVA_OPTIONS", "JDK_JAVAC_OPTIONS", "CLASSPATH"):
            env.pop(option, None)
        result = subprocess.run(command, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
                                text=True, errors="replace", timeout=90, env=env)
    except (OSError, subprocess.SubprocessError) as exc:
        raise InputError(f"{description} failed: {exc}") from exc
    if result.returncode:
        raise InputError(f"{description} failed: {(result.stderr or result.stdout).strip()[:3500]}")


def _check_bridge(classes: Path, namespace: str) -> None:
    def mapped(owner: str) -> str:
        return _TYPES.get(owner, owner).replace("@", namespace)

    compiled = {info.owner: info for path in (classes / namespace).glob("*.class") if (info := read_class(path.read_bytes()))}
    if any(name.startswith("@") and mapped(owner) not in compiled for owner, name in _TYPES.items()):
        raise InputError("compiled bridge is missing an advertised adapter type")
    for source, name in _MEMBERS.items():
        desc = DESCRIPTOR_CLASSES.sub(lambda match: "L" + mapped(match[1]), source.descriptor)
        declaring = mapped(source.owner)
        if declaring not in compiled:
            continue  # Native bindings are checked against the installed classes after relinking.
        flags = 0
        seen = set()
        while declaring in compiled and declaring not in seen:
            seen.add(declaring)
            info = compiled[declaring]
            if (name, desc) in info.members:
                flags = info.members[name, desc]
                break
            declaring = info.parents[0] if info.parents else ""
        static = name in {"instance", "getServer", "EVENT_BUS"}
        if not flags & 1 or bool(flags & 8) != static:
            raise InputError(f"compiled bridge does not implement the advertised ABI for {source.key}")
    for source, (owner, name, desc) in _DELEGATES.items():
        flags = compiled[owner.replace("@", namespace)].members.get((name, desc), 0)
        if flags & (1 | 8) != (1 | 8):
            raise InputError(f"compiled bridge does not implement the instance-to-static delegate for {source.key}")


def build(conversion: ExecutableConversion, original: Path, target: Path, runtime: InstanceRuntime, scratch: Path) -> Path:
    if runtime.layout != "neoforge-server":
        raise InputError("executable previews use the libraries of a stock NeoForge dedicated server installation")
    if os.pathsep in str(target) or os.pathsep in str(scratch):
        raise InputError("Executable conversion paths cannot contain the Java classpath separator")
    java = require_jdk()
    if file_digest(original) != conversion.source_sha256:
        raise InputError("original archive changed before relinking")
    # The stock server overlays NeoForge's sparse patched classes over the renamed
    # vanilla class JAR; the extra JAR contributes only resources to that module.
    paths = [target / path for path in runtime.files if path.endswith(".jar")]
    vanilla_dir = target / "libraries/net/minecraft/server"
    vanilla = [path for path in paths if path.is_relative_to(vanilla_dir) and path.name.endswith("-srg.jar")]
    patched = target / f"libraries/net/neoforged/neoforge/{NEOFORGE_VERSION}/neoforge-{NEOFORGE_VERSION}-server.jar"
    if len(vanilla) != 1 or patched not in paths:
        raise InputError("Executable conversion needs one stock game JAR and its exact NeoForge server overlay")
    other = sorted(path for path in paths if not path.is_relative_to(vanilla_dir) and path != patched)
    library_paths = [patched, vanilla[0], *other]
    asm_paths = [path for path in library_paths if path.is_relative_to(target / "libraries/org/ow2/asm")]
    if not any(path.name.startswith("asm-commons-") for path in asm_paths):
        raise InputError("stock target's ASM commons library is missing from the server installation")
    for path in library_paths:
        if path.resolve() != path or file_digest(path) != runtime.files[path.relative_to(target).as_posix()]:
            raise InputError(f"target library changed before executable conversion: {path.name}")
    source_dir, classes_dir = scratch / "original-classes", scratch / "linked-classes"
    resources = {}
    with open_input(original) as archive:
        for owner in conversion.classes:
            path = source_dir / f"{owner}.class"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(archive.read(f"{owner}.class", CLASS_LIMIT))
        resources = {name: archive.read(name, 128 * 1024) for name in conversion.documents}
    if file_digest(original) != conversion.source_sha256:
        raise InputError("original archive changed while reading classes")
    mapping = scratch / "bindings.tsv"
    bridge_path = conversion.package.replace(".", "/") + "/"
    rows = [*(f"original\t{owner}" for owner in conversion.classes), *(f"platform\t{owner}" for owner in conversion.platform),
            *(f"type\t{owner}\t{target.replace('@', bridge_path)}" for owner, target in sorted(_TYPES.items())),
            *(f"member\t{ref.key}\t{name}" for ref, name in sorted(_MEMBERS.items())),
            *(f"delegate\t{ref.key}\t{owner.replace('@', bridge_path)}\t{name}\t{desc}"
              for ref, (owner, name, desc) in sorted(_DELEGATES.items()))]
    mapping.write_text("\n".join(rows) + "\n", encoding="utf-8")
    relinker = scratch / "Relink.java"
    relinker.write_bytes((TEMPLATES / "Relink.java").read_bytes())
    _tool([java, "-Xmx256m", "-cp", os.pathsep.join(map(str, asm_paths)), str(relinker),
           str(source_dir), str(classes_dir), str(mapping)], scratch, "Original class relinking")
    if {p.relative_to(classes_dir).as_posix() for p in classes_dir.rglob("*.class")} != {f"{owner}.class" for owner in conversion.classes}:
        raise InputError("executable relinker did not preserve the complete original class set")

    bridge, config, entry = (scratch / name for name in ("Bridge.java", "ForgeConfig.java", "Entrypoint.java"))
    for template in (bridge, config):
        template.write_text((TEMPLATES / template.name).read_text(encoding="utf-8").replace("@PACKAGE@", conversion.package), encoding="utf-8")
    entry.write_text(f'''package {conversion.package};
import net.neoforged.api.distmarker.Dist;
import net.neoforged.bus.api.IEventBus;
import net.neoforged.fml.common.Mod;
@Mod(value = "{conversion.mod_id}", dist = Dist.DEDICATED_SERVER)
public final class Entrypoint {{
    public Entrypoint(IEventBus bus) {{ Bridge.install(bus, "{conversion.entrypoint.replace('/', '.')}", {json.dumps(conversion.legacy_id)}); }}
}}
''', encoding="utf-8")
    _tool([_java_bin("javac"), "--release", "21", "-proc:none", "-encoding", "UTF-8", "-cp", os.pathsep.join(map(str, library_paths)),
           "-d", str(classes_dir), str(bridge), str(config), str(entry)], scratch, "NeoForge bridge compilation")
    _check_bridge(classes_dir, bridge_path)
    verifier = scratch / "Verify.java"
    verifier.write_bytes((TEMPLATES / "Verify.java").read_bytes())
    _tool([java, "-Xmx256m", "-cp", os.pathsep.join(map(str, asm_paths)), str(verifier), str(classes_dir), bridge_path,
           *map(str, library_paths)], scratch, "Linked bytecode ABI check")
    meta = ModMetadata("", description=conversion.description, authors=conversion.authors)
    metadata = _metadata(meta, conversion.mod_id, conversion.name, conversion.version, conversion.license)
    resources["META-INF/neoforge.mods.toml"] = metadata.replace(f"[{NEOFORGE_VERSION},21.2)", f"[{NEOFORGE_VERSION}]").encode("utf-8")
    linked = replace(conversion, target_abi_checked=True)
    resources[PROVENANCE] = (json.dumps(linked.report(), indent=2, sort_keys=True) + "\n").encode("utf-8")
    resources.update({path.relative_to(classes_dir).as_posix(): path.read_bytes() for path in classes_dir.rglob("*.class")})
    out = scratch / conversion.filename
    with ZipFile(out, "w") as jar:
        for path, data in sorted(resources.items()):
            jar.writestr(ZipInfo(path), data, compress_type=ZIP_DEFLATED)
    return out
