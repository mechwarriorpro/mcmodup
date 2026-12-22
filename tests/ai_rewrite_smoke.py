"""Integration of real decompilation, compiler feedback, preserved assets, and two real loaders.

The HTTP model is scripted for deterministic CI. Neither the model reply nor the
registry probes are part of the updater, and the probe mods never ship in the JAR.
"""

import argparse
import base64
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
from threading import Thread
from zipfile import ZipFile

from mcmodup.audit import ModMetadata
from mcmodup.native_pack import _native
from mcmodup.port import _build_gradle, _metadata, write_workspace
from mcmodup.rewrite import PROVENANCE, REPORT
from mcmodup.runtime import discover, file_digest, instance_runtime
from legacy_recipe_fixture import legacy_command, prepare, run_server
from recipe_conversion_smoke import FIXTURES, compile_probe, notice


MOD = "ai_rewrite_fixture"
ENTRY = f"mcmodup/generated/{MOD}/PortedMod.java"
ART = f"assets/{MOD}/textures/items/marker.png"
MODERN_ART = f"assets/{MOD}/textures/item/marker.png"
LOCALE = f"assets/{MOD}/lang/en_US.lang"
PIXEL = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAAHElEQVR4nGNgGDTAdMfU/6TgUQNGDRiuBgwYAADyzWigENfBsAAAAABJRU5ErkJggg==")


def target_runtime(server: Path) -> dict:
    platform = discover(server, include_server=True)
    assert platform.neoforge == "21.1.267", platform.report()
    return instance_runtime(server, platform).report()


def prepare_modern_probe(root: Path) -> None:
    server = root / "target"
    runtime = target_runtime(server)
    paths = [server / row["file"] for row in runtime["files"] if row["file"].endswith(".jar") and not row["file"].endswith("-extra.jar")]
    paths.sort(key=lambda path: (0 if path.name.endswith("-server.jar") else 1 if path.name.endswith("-srg.jar") else 2, path.name))
    compile_probe(FIXTURES / "ModernRewriteRegistryProbe.java", root / "target-probe", paths, legacy=False,
                  metadata=_metadata(ModMetadata(""), "mcmodup_rewrite_check", "Rewrite comparison probe", "1.0.0", "Unlicense"))


def oracle(root: Path, stage: str, artifact: Path, version: str) -> None:
    before = file_digest(artifact)
    scratch = Path.cwd()
    server = scratch / "instance"
    legacy = stage == "original"
    if legacy:
        source = scratch / "source"
        (source / "mods").mkdir(parents=True)
        (source / "bin").mkdir()
        shutil.copyfile(artifact, source / "mods" / artifact.name)
        shutil.copyfile(root / "forge.jar", source / "bin/modpack.jar")
        forge = prepare(server, source, "1.7.10")
        probe = compile_probe(FIXTURES / "LegacyRewriteRegistryProbe.java", scratch / "probe", [forge], legacy=True)
        loader, release, launch = "forge", "10.13.4.1614", legacy_command("1.7.10", [])
    else:
        shutil.copytree(root / "target", server)
        (server / "mods").mkdir(exist_ok=True)
        shutil.copyfile(artifact, server / "mods" / artifact.name)
        runtime = target_runtime(server)
        probe = root / "target-probe" / "recipe-test-probe.jar"
        loader, release, launch = "neoforge", "21.1.267", shlex.split(runtime["launch"]["unix"])
    shutil.copyfile(probe, server / "mods" / ("probe-" + probe.name))
    observed = run_server(server, launch, legacy=legacy, success_marker="MCMODUP_REWRITE_OBS", failure_marker="MCMODUP_REWRITE_FAIL")
    limit, missing = observed.split()
    assert missing in ("true", "false") and file_digest(artifact) == before
    print(json.dumps({"schema_version": 1, "jar_sha256": before,
        "environment": {"minecraft": version, "loader": loader, "loader_version": release},
        "observations": {"marker.stack_limit": {"side": "server", "value": int(limit)},
                         "negative.unregistered": {"side": "server", "value": missing == "true"}}}))


def check(root: Path) -> None:
    assert file_digest(root / "forge.jar", "sha1") == "25fd97f72beca728112256938e03e8105b1b78cc"
    prepare_modern_probe(root)
    original = compile_probe(FIXTURES / "LegacyRewriteContent.java", root / "original-build", [root / "forge.jar"], legacy=True)
    with ZipFile(original, "a") as source:
        source.writestr(ART, PIXEL)
        source.writestr(LOCALE, "item.archiveMarker.name=Archive Marker\n")
    checksum = file_digest(original)
    runner = root / "oracle"
    repo = Path(__file__).resolve().parents[1]
    runner.write_text(f"""#!{sys.executable}
import sys
import os
from pathlib import Path
sys.path[:0] = [{str(repo)!r}, {str(repo / 'tests')!r}]
os.environ['JAVA_HOME_8_X64'] = {os.environ['JAVA_HOME_8_X64']!r}
from ai_rewrite_smoke import oracle
oracle(Path({str(root)!r}), sys.argv[1], Path(sys.argv[2]), sys.argv[3])
""", encoding="utf-8")
    runner.chmod(0o700)
    requests, errors = [], []

    class Chat(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            try:
                request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                data = json.loads(request["messages"][1]["content"])
                requests.append(data)
                assert self.path == "/v1/chat/completions" and data["original_sha256"] == checksum
                if len(requests) == 1:
                    assert "func_77625_d" in json.dumps(data["original_code"]) and "17" in json.dumps(data["original_code"])
                    sources = list(data["original_code"])
                    response = {"reviewed": sources, "summary": "Forge pre-init registers an item named marker; max stack 17.",
                                "features": [{"id": "registry", "side": "server", "behavior": "Observe registration and stack limit 17.",
                                              "sources": sources}]}
                else:
                    assert data["baseline_cases"]["marker.stack_limit"]["value"] == 17
                    step = len(requests)
                    if step == 3:
                        assert "unknownCompilerSymbol" in data["feedback"], data["feedback"]
                    if step == 4:
                        assert "Independent runtime observations differed" in data["feedback"], data["feedback"]
                        assert '"value": 18' in data["feedback"], data["feedback"]
                    response = {"java": {ENTRY: """package mcmodup.generated.ai_rewrite_fixture;
import net.neoforged.fml.common.Mod;
import net.neoforged.bus.api.IEventBus;
import net.neoforged.neoforge.registries.DeferredRegister;
import net.minecraft.world.item.Item;
@Mod("ai_rewrite_fixture")
public final class PortedMod {
    public PortedMod(IEventBus bus) {
        var items = DeferredRegister.createItems("ai_rewrite_fixture");
        items.registerSimpleItem("marker", new Item.Properties().stacksTo(STACK_SIZE));
        items.register(bus);
    }
}
""".replace("STACK_SIZE", {2: "unknownCompilerSymbol", 3: "18", 4: "17"}[step])},
                        "resources": {f"assets/{MOD}/models/item/marker.json": {"parent": "minecraft:item/generated",
                            "textures": {"layer0": f"{MOD}:item/marker"}},
                            f"assets/{MOD}/lang/en_us.json": {f"item.{MOD}.marker": "Archive Marker"}},
                        "asset_targets": {}, "features": {"b1.registry": {"status": "implemented", "detail": "NeoForge item registry.",
                            "cases": ["marker.stack_limit", "negative.unregistered"]}}}
            except Exception as exc:
                errors.append(str(exc))
                self.send_error(500)
                return
            body = json.dumps({"choices": [{"message": {"content": json.dumps(response)}, "finish_reason": "stop"}]}).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

    output = root / "generated"
    with ThreadingHTTPServer(("127.0.0.1", 0), Chat) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            result = subprocess.run([sys.executable, "-m", "mcmodup", "rewrite-mod", str(original),
                "--vineflower", str(root / "vineflower.jar"), "--api-base", f"http://127.0.0.1:{server.server_port}/v1",
                "--model", "scripted-ci", "--oracle", str(runner), "--attempts", "3", "--allow-unverified-preview",
                "-o", str(output), "--json"], capture_output=True, text=True, timeout=1020)
        finally:
            server.shutdown()
            thread.join()
    evidence = result.stdout
    if result.returncode:
        try:
            attempts = json.loads(evidence)["attempts"]
            evidence = "\n".join(f"Attempt {row['number']} (compiled={row['compiled']})\n{row.get('diagnostic', '')[-1800:]}"
                                 for row in attempts)
        except (ValueError, KeyError):
            evidence = evidence[-2000:]
        raise AssertionError("\n".join(filter(None, [evidence, "\n".join(errors)[:800], result.stderr[-1500:]])))
    report = json.loads(evidence)
    assert not errors and len(requests) == 4 and file_digest(original) == checksum, errors
    assert report["classes_scanned"] == 1 and report["comparative_checks_matched"] and not report["parity_verified"], report
    assert report["comparison"]["matched"] == ["marker.stack_limit", "negative.unregistered"], report
    assert [row["compiled"] for row in report["attempts"]] == [False, True, True], report
    assert "Independent runtime observations differed" in report["attempts"][1]["diagnostic"], report
    artifact = output / report["artifact"]["path"]
    assert file_digest(artifact) == report["artifact"]["sha256"]
    native = _native(artifact, artifact.name, "21.1.267")
    assert native and native.partial and not native.embedded
    with ZipFile(artifact) as built:
        assert built.read(MODERN_ART) == PIXEL
        assert json.loads(built.read(f"assets/{MOD}/lang/en_us.json"))["item.archiveMarker.name"] == "Archive Marker"
        assert json.loads(built.read(PROVENANCE))["original_sha256"] == checksum
        assert not any(path.startswith("rewritefixture/") or "Probe.class" in path or path.endswith(".jar") for path in built.namelist())
    notice("AI rewrite workflow verified with scripted inference", "Vineflower read the Forge original. Both a real javac failure and a measured difference were repaired through the model protocol. "
           "Independent stock-server probes measured stack limit 17 and an unregistered control on both loaders; original PNG bytes survived. "
           f"Candidate SHA-256 {file_digest(artifact)}. No live inference or client-parity claim.")


def check_client(root: Path) -> None:
    report = json.loads((root / "generated" / REPORT).read_bytes())
    artifact = root / "generated" / report["artifact"]["path"]
    checksum = report["artifact"]["sha256"]
    assert file_digest(artifact) == checksum
    workspace = root / "installed-client"
    namespace = "mcmodup_rewrite_client"
    fixture = FIXTURES / "ModernRewriteClientProbe.java"
    write_workspace(workspace, {
        "gradle.properties": "org.gradle.jvmargs=-Xmx2G\n",
        "settings.gradle": f"rootProject.name = '{namespace}'\n",
        "build.gradle": _build_gradle(namespace, "mcmodup.rewriteprobe", "1.0.0") + f"""
neoForge.runs.named('client') {{
    gameDirectory = project.file('run')
    jvmArgument '-Xmx3G'
    systemProperty 'mcmodup.rewrite.item', '{MOD}:marker'
}}
""",
        "src/main/resources/META-INF/neoforge.mods.toml": _metadata(ModMetadata(""), namespace, "Rewrite asset test", "1.0.0", "Unlicense"),
        f"src/main/java/mcmodup/rewriteprobe/{fixture.name}": fixture.read_bytes(),
        f"run/mods/{artifact.name}": artifact.read_bytes(),
        "run/options.txt": "lang:en_us\n",
    })
    result = subprocess.run(["./gradlew", "--no-daemon", "--console=plain", "--max-workers=2", "runClient"], cwd=workspace,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=420)
    evidence = workspace / "run/rewrite-client-evidence.json"
    if result.returncode or not evidence.is_file():
        lines = result.stdout.splitlines()
        issues = ["\n".join(lines[i:i + 4]) for i, line in enumerate(lines) if "error:" in line or "MCMODUP_REWRITE_CLIENT_FAIL" in line]
        raise AssertionError("\n".join(issues[:5]) + "\n" + result.stdout[-2200:])
    with ZipFile(artifact) as jar:
        assert jar.read(MODERN_ART) == PIXEL
    expected = sha256(PIXEL).hexdigest()
    measured = json.loads(evidence.read_bytes())
    assert measured == {"sprite": f"{MOD}:item/marker", "texture_sha256": expected, "name": "Archive Marker"}, measured
    assert file_digest(workspace / "run/mods" / artifact.name) == checksum
    notice("Native client observed original artwork", f"The staged candidate's baked item used sprite {measured['sprite']} "
           f"with original PNG SHA-256 {expected} and original label {measured['name']!r}. Not a legacy-client comparison.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scratch", type=Path)
    parser.add_argument("--client", action="store_true", help="inspect the already staged candidate on a NeoForge client")
    args = parser.parse_args()
    try:
        (check_client if args.client else check)(args.scratch.resolve())
    except Exception as error:
        notice("AI rewrite smoke failed", str(error)[-5000:])
        raise
