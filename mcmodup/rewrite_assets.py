"""Preserve original artwork independently from model-authored Java and JSON."""

from dataclasses import dataclass
import hashlib
import json
from pathlib import PurePosixPath
import re

from .assets import LOCALE_FILENAME, _read_lang
from .inputs import InputError, ModInput
from .source_ports import is_legacy_asset, safe_component


MAX_ASSET = 32 * 1024 * 1024
MAX_EXPANDED = 256 * 1024 * 1024
MAX_ENTRIES = 20_000
RAW_PREFIX = "META-INF/mcmodup/original-assets/"
RESOURCE = re.compile(r"[a-z0-9_.-]+(?:/[a-z0-9_.-]+)+")
INACTIVE_SUFFIXES = {".class", ".java", ".jar", ".zip", ".exe", ".dll", ".so", ".dylib", ".sh", ".bat", ".js"}


def encoded(data: object) -> bytes:
    return (json.dumps(data, indent=2, sort_keys=True, ensure_ascii=True, allow_nan=False) + "\n").encode("utf-8")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_path(path: str) -> bool:
    return isinstance(path, str) and len(path) <= 512 and all(safe_component(p) for p in path.split("/"))


def resource_path(path: str, mod_id: str) -> bool:
    return safe_path(path) and bool(RESOURCE.fullmatch(path)) and path.startswith((f"assets/{mod_id}/", f"data/{mod_id}/"))


def _default(path: str, mod_id: str) -> str | None:
    parts = path.lower().split("/")
    if len(parts) < 3 or parts[0] not in {"assets", "mods", "data"}:
        return None  # The generator may map nonstandard paths explicitly.
    parts[:2] = ["data" if parts[0] == "data" else "assets", mod_id]
    if parts[2:4] in (["textures", "items"], ["textures", "blocks"]):
        parts[3] = parts[3][:-1]
    result = "/".join(parts)
    return result if resource_path(result, mod_id) else None


def _translations(path: str, raw: bytes) -> dict[str, str] | None:
    if not LOCALE_FILENAME.fullmatch(PurePosixPath(path).name):
        return None
    try:
        pairs, skipped = _read_lang(raw.decode("utf-8-sig"))
    except UnicodeError:
        return None
    return dict(pairs) if not skipped and len(dict(pairs)) == len(pairs) else None


@dataclass(frozen=True)
class Asset:
    raw: bytes
    original_sha256: str
    proposed: str | None
    translations: dict[str, str] | None
    notice: bool


@dataclass(frozen=True)
class Assets:
    originals: dict[str, Asset]
    mod_id: str

    def index(self) -> list[dict]:
        return [{"source": path, "suggested_target": asset.proposed, "sha256": asset.original_sha256,
                 **({"translations": asset.translations} if asset.translations is not None else {})}
                for path, asset in self.originals.items()]

    def prepare(self, generated: dict[str, str], relocations: dict[str, str]) -> tuple[dict[str, bytes], list[dict]]:
        outputs: dict[str, bytes] = {}
        rows = []
        if unknown := relocations.keys() - self.originals.keys():
            raise InputError(f"Asset relocation names a file not in the original: {min(unknown)!r}")
        target_paths = {name: relocations.get(name, asset.proposed) for name, asset in self.originals.items()}
        for original, asset in self.originals.items():
            path = target_paths[original]
            if path is not None and (not resource_path(path, self.mod_id) or PurePosixPath(path).suffix in INACTIVE_SUFFIXES or
                                     PurePosixPath(path).suffix != PurePosixPath(original).suffix.lower()):
                raise InputError(f"Invalid native asset path {path!r} for {original!r}; relocate without changing its format")
            if original.endswith(".mcmeta") and original[:-7] in target_paths:
                texture = target_paths[original[:-7]]
                if path != (texture + ".mcmeta" if texture else None):
                    raise InputError(f"Animation sidecar {original!r} must stay next to its texture")
            mode = "native" if path else "notice" if asset.notice else "preserved-only"
            raw_path = path or RAW_PREFIX + original
            if path and path.endswith(".lang"):
                raw_path = RAW_PREFIX + original
                if asset.translations is None or "/lang/" not in path:
                    mode, path = "preserved-only", None
                else:
                    mode, path = "locale-json", path[:-5] + ".json"
            if raw_path in outputs:
                raise InputError(f"Original assets collide at {raw_path!r}; provide distinct asset_targets")
            outputs[raw_path] = asset.raw
            if mode == "locale-json":
                if path in outputs:
                    raise InputError(f"Original locales collide at {path!r}; provide distinct asset_targets")
                values = asset.translations
                if path in generated:
                    aliases = json.loads(generated[path])
                    if (not isinstance(aliases, dict) or any(not isinstance(s, str) for s in aliases.values()) or
                            any(k in values and values[k] != v for k, v in aliases.items())):
                        raise InputError(f"Generated locale {path!r} would replace original translations")
                    values = aliases | values
                outputs[path] = encoded(values)
            rows.append({"original": original, "retained_path": raw_path, "runtime_path": path,
                         "mode": mode, "sha256": asset.original_sha256})
        locale_targets = {row["runtime_path"] for row in rows if row["mode"] == "locale-json"}
        for path, content in generated.items():
            if path in locale_targets:
                continue
            if path in outputs:
                raise InputError(f"Generated resource {path!r} would replace an original asset")
            outputs[path] = content.encode("utf-8")
        for row in rows:
            if path := row["runtime_path"]:
                row["runtime_sha256"] = sha(outputs[path])
        return outputs, rows


def recover(source: ModInput, mod_id: str) -> Assets:
    if source.archive is None:
        raise InputError("AI rewriting needs the actual original .jar or .zip")
    entries = source.archive.infolist()
    if len(entries) > MAX_ENTRIES or sum(row.file_size for row in entries) > MAX_EXPANDED:
        raise InputError("Original archive exceeds the rewrite size or entry limit")
    if (source.warnings or sum(not row.is_dir() for row in entries) != len(source.files) or
            len({key.casefold() for key in source.files}) != len(source.files) or not all(map(safe_path, source.files))):
        raise InputError("The original contains unsafe, duplicate or skipped archive paths; cannot inventory every entry")
    out = {}
    for path in sorted(source.files):
        old_style = path.startswith("mods/") and len(path.split("/")) >= 4 and "/".join(path.split("/")[2:]) == "sounds.json"
        notice = bool(re.fullmatch(r"(?i)(?:meta-inf/)?(?:license|notice|copying|credits)(?:[._-][a-z0-9_.-]+)?", path))
        sidecar = path.endswith(".mcmeta") and path[:-7] in source.files and is_legacy_asset(path[:-7])
        if not (is_legacy_asset(path) or path.startswith("data/") or old_style or notice or sidecar):
            continue
        if PurePosixPath(path).suffix.lower() in INACTIVE_SUFFIXES:
            raise InputError(f"Archive member {path!r} is executable or embedded code, not an asset")
        raw = source.read(path, MAX_ASSET)
        out[path] = Asset(raw, sha(raw), _default(path, mod_id), _translations(path, raw), notice)
    return Assets(out, mod_id)
