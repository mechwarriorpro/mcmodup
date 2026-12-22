"""Build the Windows x64 setup executable and its release checksum."""

from argparse import ArgumentParser
import hashlib
from importlib.metadata import distribution
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tomllib


WINDOWS = Path(__file__).resolve().parent
REPO = WINDOWS.parents[1]


def version() -> str:
    with (REPO / "pyproject.toml").open("rb") as stream:
        value = tomllib.load(stream)["project"]["version"]
    if not re.fullmatch(r"\d+\.\d+\.\d+", value):
        raise ValueError("Expected major.minor.patch in pyproject.toml")
    return value


def inno_compiler() -> Path:
    paths = [shutil.which("ISCC.exe"), Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Inno Setup 6" / "ISCC.exe"]
    for path in paths:
        if path and Path(path).is_file():
            return Path(path).resolve()
    raise ValueError("Install Inno Setup 6 to build the installer")


def notices(bundle: Path) -> None:
    target = bundle / "Notices"
    shutil.copytree(WINDOWS / "notices", target)
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", target / "Python.txt")
    freeze = distribution("pyinstaller")
    [license_path] = [path for path in freeze.files or () if path.name == "COPYING.txt" and "licenses" in path.parts]
    shutil.copyfile(freeze.locate_file(license_path), target / "PyInstaller.txt")
    shutil.copyfile(REPO / "docs" / "windows-install.md", bundle / "Windows Guide.md")


def build() -> Path:
    if sys.platform != "win32" or platform.machine().casefold() not in {"amd64", "x86_64"} or sys.maxsize < 2**32:
        raise ValueError("Use a 64-bit Windows Python to build the Windows x64 release")
    release = REPO / "dist" / "windows-release"
    frozen = REPO / "dist" / "windows-app"
    compiler = inno_compiler()
    number = version()
    subprocess.run([sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm", "--distpath", str(frozen),
                    "--workpath", str(REPO / "build" / "pyinstaller"), str(WINDOWS / "MCModUp.spec")], cwd=REPO, check=True)
    bundle = frozen / "MCModUp"
    notices(bundle)
    release.mkdir(parents=True, exist_ok=True)
    subprocess.run([str(compiler), f"/DAppVersion={number}", f"/DBundleDir={bundle}", f"/DReleaseDir={release}",
                    str(WINDOWS / "installer.iss")], cwd=WINDOWS, check=True)
    setup = release / f"MCModUp-{number}-Windows-x64-Setup.exe"
    with setup.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    (release / "SHA256SUMS.txt").write_bytes(f"{checksum}  {setup.name}\n".encode("ascii"))
    return setup


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="store_true", help="print the release version without building")
    print(version() if parser.parse_args().version else build())
