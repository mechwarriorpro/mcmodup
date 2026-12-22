# Install MCModUp on Windows

1. Open the [MCModUp GitHub releases](https://github.com/mechwarriorpro/mcmodup/releases) page. Download `MCModUp-<version>-Windows-x64-Setup.exe` from the release's **Assets** section, not the source-code ZIP.
2. Run Setup on 64-bit Windows 10 or 11. It installs for the current user (normally `%LOCALAPPDATA%\Programs\MCModUp`) and adds a Start menu shortcut. It does not require admin access or a separate Python installation. This preview installer is unsigned. To verify the download, compare `Get-FileHash .\MCModUp-*-Windows-x64-Setup.exe -Algorithm SHA256` in PowerShell with `SHA256SUMS.txt` from the same release.
3. Open **MCModUp** from Start. Use **Pack Workbench** to pick installed legacy and NeoForge instances and open the local checkbox workbench. Keep the MCModUp window open while using the browser. The current target is Minecraft **1.21.1 / NeoForge 21.1.267**.

Use **Rewrite an Original (Preview)** to start a model-backed rewrite from a legacy mod archive. This requires a local **JDK 21**, a trusted **Vineflower** JAR, and an OpenAI-compatible model endpoint you are authorized to send the original's decompiled source to. Independent runtime checks use a trusted observer; unverified output requires explicit preview opt-in. Advanced options (including rewriting a whole pack) are available from the separate **MCModUp Command Prompt** shortcut:

```bat
mcmodup.exe --version
mcmodup.exe rewrite-mod --help
mcmodup.exe rewrite-pack --help
```

The installer is for the updater, not a Minecraft launcher or a finished modpack. It does not include Minecraft, original mod archives, a JDK, or an AI model. First-time builds also need network access to Gradle and NeoForge dependencies. Full one-to-one parity has not been established. See the [AI rewrite guide](https://github.com/mechwarriorpro/mcmodup/blob/v0.1.0/docs/ai-rewrites.md) for setup and what the checks do and do not verify.

To remove the application, use **Settings → Apps → Installed apps → MCModUp → Uninstall**. Output folders and input packs outside the installation directory are not removed.

## Build the installer from source (maintainers)

Use x64 CPython 3.13.17 and Inno Setup 6 on Windows. Run the install/uninstall smoke test only on a clean Windows profile or VM. From the checkout:

```powershell
python -m pip install --only-binary=:all: --require-hashes -r packaging/windows/requirements.txt
python packaging/windows/build.py
python packaging/windows/smoke.py dist/windows-release/MCModUp-0.1.0-Windows-x64-Setup.exe
```

The GitHub Windows workflow uploads the tested setup and checksum as Actions artifacts. If there is a draft GitHub release named `v<project version>` whose target is the exact build commit SHA, it also attaches those two files to the draft. The workflow never publishes a release automatically.
