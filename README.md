# Minecraft Modpack Downloader & Installer

![Python](https://img.shields.io/badge/Python-3.10%2B-blue?logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows%20(EXE%20%26%20Source)%20%7C%20macOS%20%2F%20Linux%20(Source)-lightgrey)
![Formats](https://img.shields.io/badge/Modpacks-CurseForge%20(.zip)%20%7C%20Modrinth%20(.mrpack)-green)

A lightweight desktop (GUI) and command-line (CLI) utility that parses, downloads, and installs **Mods**, **Resource Packs**, **Shader Packs**, **Data Packs**, and **Overrides** from compressed Minecraft modpacks into any `.minecraft` directory — bringing Prism Launcher-style modpack installation to any launcher.

---

## Why Use This Tool?

Most CurseForge (`.zip`) and Modrinth (`.mrpack`) modpack archives **do not bundle the actual `.jar` mod files**. Instead, they only contain a manifest (`manifest.json` or `modrinth.index.json`) with project/file IDs and an `overrides/` folder.

- If you use the **Official Minecraft Launcher**, **TLauncher**, **SKLauncher**, **HMCL**, or manage a **custom `.minecraft` / Server folder**, you normally cannot import a `.zip` or `.mrpack` modpack directly.
- Manually looking up 200+ mod IDs, sorting files into `mods/`, `resourcepacks/`, `shaderpacks/`, extracting `overrides/`, and configuring RAM/loader profiles is slow and error-prone.

**Minecraft Modpack Downloader & Installer** automates the entire workflow in one place — **no CurseForge API key required**.

---

## What It Can Do

- **Dual Modpack Format Support**
  - **CurseForge (`.zip`)**: Parses `manifest.json` and `overrides/`.
  - **Modrinth (`.mrpack`)**: Parses `modrinth.index.json`, `overrides/`, and `client-overrides/`.
- **Standard `.minecraft` Directory Mapping**
  - Automatically routes downloaded assets by category/path into `mods/`, `resourcepacks/`, `shaderpacks/`, `datapacks/`, and `saves/`.
  - Safely extracts `overrides/` (`config/`, `scripts/`, `options.txt`, etc.) with **zip-slip protection** and optional overwrite control.
- **No CurseForge API Key Required**
  - Resolves CurseForge metadata via `api.curse.tools` with automatic CDN fallbacks (`edge.forgecdn.net` / `mediafilez.forgecdn.net`), while still supporting an optional official CurseForge API key.
- **Multi-Threaded Downloads, Verification & Resume**
  - Concurrent downloads with SHA512 / SHA1 / MD5 hash verification, `.part` atomic writes, and automatic skipping of already-installed files.
  - Detects mods restricted by authors from third-party downloads and lets you open their manual download pages in one click.
- **Mod Loader Downloader & Multi-Launcher Profile Manager**
  - Downloads **Forge**, **NeoForge**, **Fabric**, and **Quilt** installers matching the modpack's Minecraft version and loader spec.
  - Creates or updates launcher profiles (including `recommendedRam` JVM arguments and automatic `.bak` backups) for:
    - **Minecraft Launcher / SKLauncher / HMCL / PCL2** (`launcher_profiles.json` & `launcher_profiles_microsoft_store.json`)
    - **TLauncher** (`TlauncherProfiles.json` + `launcher_profiles.json`)
    - **Prism Launcher / MultiMC** (`instance.cfg` + `mmc-pack.json`)
- **Interactive Filtering, Server/LAN Mode & Modlist Export**
  - Live search, category/status filters, and per-item checkboxes to include or exclude specific mods or heavy shaders.
  - **Server/LAN Mode**: Automatically unchecks resource packs, shader packs, and known client-only mods.
  - **Export Modlist**: Exports the modpack's file list (with links and client/server scope) to `.html`, `.txt`, or `.csv`.

---

## Supported Platforms & Launchers

| Platform | Support | Notes |
| :--- | :--- | :--- |
| **Windows 10 / 11** | Full (Standalone `.exe` + Python Source) | Default `.minecraft` path: `%APPDATA%\.minecraft` |
| **macOS / Linux** | Python Source (GUI & CLI) | Standard `~/Library/Application Support/minecraft` or `~/.minecraft` |

| Launcher | Profile / Instance Config | Auto-Detected |
| :--- | :--- | :--- |
| **Official Minecraft Launcher** | `launcher_profiles.json` / `launcher_profiles_microsoft_store.json` | Yes |
| **TLauncher** | `TlauncherProfiles.json` + `launcher_profiles.json` | Yes |
| **Prism Launcher / MultiMC** | `instance.cfg` + `mmc-pack.json` | Yes |
| **SKLauncher / HMCL / PCL2** | `launcher_profiles.json` | Yes |

---

## Installation & Usage

### Option 1: Standalone Windows `.exe` (No Python Required)
1. Download `MinecraftModpackInstaller.exe` from the **Releases** page.
2. Double-click `MinecraftModpackInstaller.exe` to launch the GUI.
3. Select your modpack file (`.zip` or `.mrpack`) and target `.minecraft` folder.
4. Click **Phân tích danh sách** (optional) to preview/filter items, then click **Tải & Cài đặt**.
5. *(Optional)* Click **Tải Mod Loader** to download Forge/Fabric/NeoForge/Quilt and **Tạo Profile** for your launcher.

### Option 2: Run from Source (Python 3.10+)

#### 1. Clone and install dependencies
```bash
git clone https://github.com/<your-username>/minecraft-auto-download-modpack.git
cd minecraft-auto-download-modpack
pip install -r requirements.txt
```
*(Optional)* Install as an editable package to expose the `modpack-installer` command:
```bash
pip install -e .
```

#### 2. Launch the GUI
```bash
python main.py
```
Pre-load a modpack file on startup:
```bash
python main.py --pack "C:\Users\minht\Downloads\RLCraft Dregora v1.1.2b.zip"
```

#### 3. Use the CLI
- **Inspect a modpack and export its modlist to HTML:**
  ```bash
  python main.py --pack "path/to/modpack.zip" --inspect-only --export modlist.html
  ```
- **Install modpack, download Mod Loader, and create a Launcher profile:**
  ```bash
  python main.py --cli --pack "path/to/modpack.zip" --mc-dir "%APPDATA%\.minecraft" --download-loader --create-profile --launcher auto
  ```
  Supported `--launcher` values: `auto`, `minecraft`, `tlauncher`, `prism`.
- **Prepare a Server / LAN mod folder (filters out client-only mods, shaders, and resource packs):**
  ```bash
  python main.py --cli --pack "path/to/modpack.zip" --mc-dir "D:\MCServer" --server-mode
  ```

### Option 3: Build Standalone `.exe` Locally
```bash
pip install pyinstaller
python -m PyInstaller --noconfirm --clean --onefile --windowed --name MinecraftModpackInstaller --paths src --distpath build --workpath build\work --specpath build main.py
```
The compiled executable will be generated at `build\MinecraftModpackInstaller.exe`.

---

## Project Structure

```text
minecraft-auto-download-modpack/
├── main.py                        # Convenience entry point (GUI / CLI)
├── pyproject.toml                 # Package metadata & src-layout config
├── requirements.txt               # Runtime dependencies
├── README.md
├── .gitignore
├── src/
│   └── modpack_installer/
│       ├── __init__.py
│       ├── cli.py                 # CLI argument parser & runner
│       ├── curseforge.py          # CurseForge API proxy & CDN resolver
│       ├── downloader.py          # Multi-threaded downloader & overrides extractor
│       ├── exporter.py            # Server/LAN filter & HTML/TXT/CSV exporter
│       ├── gui.py                 # Desktop GUI (tkinter / ttk)
│       ├── loader.py              # Mod Loader downloader & multi-launcher profiles
│       ├── models.py              # Core data models
│       └── parser.py              # CurseForge (.zip) & Modrinth (.mrpack) parser
└── tests/
    ├── test_downloader.py
    ├── test_exporter.py
    ├── test_loader_profiles.py
    └── test_parser.py
```

---

## Running Tests

```bash
python -m unittest discover -s tests -v
```
