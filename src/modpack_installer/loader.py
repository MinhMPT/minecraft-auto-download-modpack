from __future__ import annotations

import configparser
import hashlib
import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Callable, Optional

import requests

from .curseforge import USER_AGENT
from .models import ModpackInfo


class LauncherType(str, Enum):
    AUTO = "auto"
    MINECRAFT = "minecraft"   # Official Minecraft Launcher, SKLauncher, HMCL, PCL2
    TLAUNCHER = "tlauncher"   # TLauncher (TlauncherProfiles.json + launcher_profiles.json)
    PRISM = "prism"           # Prism Launcher / MultiMC (instance.cfg + mmc-pack.json)

    @property
    def label_vi(self) -> str:
        labels = {
            LauncherType.AUTO: "Tự động nhận diện",
            LauncherType.MINECRAFT: "Minecraft Launcher / SKLauncher / HMCL",
            LauncherType.TLAUNCHER: "TLauncher",
            LauncherType.PRISM: "Prism Launcher / MultiMC",
        }
        return labels[self]


@dataclass
class LoaderSpec:
    kind: str  # "forge", "neoforge", "fabric", "quilt"
    version: str
    raw_id: str


@dataclass
class ProfileResult:
    launcher: LauncherType
    profile_name: str
    version_id: str
    files_written: list[Path]


def parse_loader_spec(mod_loaders: list[str]) -> Optional[LoaderSpec]:
    """Parse the primary loader string (e.g. 'forge-14.23.5.2860', 'fabric-loader-0.15.11')."""
    for raw in mod_loaders:
        low = raw.lower().strip()
        if low.startswith("forge-"):
            return LoaderSpec("forge", raw[len("forge-") :], raw)
        if low.startswith("neoforge-"):
            return LoaderSpec("neoforge", raw[len("neoforge-") :], raw)
        if low.startswith("fabric-loader-"):
            return LoaderSpec("fabric", raw[len("fabric-loader-") :], raw)
        if low.startswith("fabric-"):
            return LoaderSpec("fabric", raw[len("fabric-") :], raw)
        if low.startswith("quilt-loader-"):
            return LoaderSpec("quilt", raw[len("quilt-loader-") :], raw)
        if low.startswith("quilt-"):
            return LoaderSpec("quilt", raw[len("quilt-") :], raw)
    return None


def resolve_loader_installer_url(mc_version: str, spec: LoaderSpec) -> tuple[str, str]:
    """Return (download_url, file_name) for the requested Mod Loader installer."""
    if spec.kind == "forge":
        full_ver = f"{mc_version}-{spec.version}"
        fname = f"forge-{full_ver}-installer.jar"
        url = f"https://maven.minecraftforge.net/net/minecraftforge/forge/{full_ver}/{fname}"
        return url, fname

    if spec.kind == "neoforge":
        fname = f"neoforge-{spec.version}-installer.jar"
        url = f"https://maven.neoforged.net/releases/net/neoforged/neoforge/{spec.version}/{fname}"
        return url, fname

    if spec.kind == "fabric":
        resp = requests.get("https://meta.fabricmc.net/v2/versions/installer", timeout=15)
        resp.raise_for_status()
        items = resp.json()
        stable = next((i for i in items if i.get("stable")), items[0] if items else None)
        if not stable or not stable.get("url"):
            raise RuntimeError("Không lấy được link tải Fabric Installer.")
        url = stable["url"]
        fname = url.rsplit("/", 1)[-1]
        return url, fname

    if spec.kind == "quilt":
        resp = requests.get("https://meta.quiltmc.org/v3/versions/installer", timeout=15)
        resp.raise_for_status()
        items = resp.json()
        if not items or not items[0].get("url"):
            raise RuntimeError("Không lấy được link tải Quilt Installer.")
        url = items[0]["url"]
        fname = url.rsplit("/", 1)[-1]
        return url, fname

    raise ValueError(f"Chưa hỗ trợ loại Mod Loader: {spec.kind}")


def download_loader_installer(
    pack: ModpackInfo,
    dest_dir: Path,
    on_log: Optional[Callable[[str], None]] = None,
) -> tuple[Path, LoaderSpec]:
    """Download the Mod Loader installer JAR into dest_dir."""
    spec = parse_loader_spec(pack.mod_loaders)
    if spec is None:
        raise ValueError("Modpack không khai báo Mod Loader (Forge/Fabric/NeoForge/Quilt).")
    if not pack.mc_version:
        raise ValueError("Modpack không khai báo phiên bản Minecraft.")

    url, fname = resolve_loader_installer_url(pack.mc_version, spec)
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / fname
    if target.is_file() and target.stat().st_size > 0:
        if on_log:
            on_log(f"Đã có sẵn bộ cài Mod Loader: {target}")
        return target, spec

    if on_log:
        on_log(f"Đang tải bộ cài {spec.kind} ({spec.version}) từ {url}...")

    part = target.with_name(target.name + ".part")
    with requests.Session() as sess:
        sess.headers["User-Agent"] = USER_AGENT
        with sess.get(url, stream=True, timeout=(15, 60), allow_redirects=True) as resp:
            if resp.status_code == 404 and spec.kind == "forge":
                alt_ver = f"{pack.mc_version}-{spec.version}-{pack.mc_version}"
                alt_fname = f"forge-{alt_ver}-installer.jar"
                alt_url = f"https://maven.minecraftforge.net/net/minecraftforge/forge/{alt_ver}/{alt_fname}"
                resp_alt = sess.get(alt_url, stream=True, timeout=(15, 60), allow_redirects=True)
                resp_alt.raise_for_status()
                target = dest_dir / alt_fname
                part = target.with_name(target.name + ".part")
                with part.open("wb") as out:
                    for chunk in resp_alt.iter_content(chunk_size=65536):
                        if chunk:
                            out.write(chunk)
            else:
                resp.raise_for_status()
                with part.open("wb") as out:
                    for chunk in resp.iter_content(chunk_size=65536):
                        if chunk:
                            out.write(chunk)

    os.replace(part, target)
    if on_log:
        on_log(f"Đã tải xong bộ cài Mod Loader: {target}")
    return target, spec


def run_loader_installer(
    installer_jar: Path,
    mc_dir: Path,
    pack: ModpackInfo,
    spec: LoaderSpec,
) -> tuple[bool, str]:
    """Launch the downloaded Mod Loader installer with Java (headless for Fabric/Quilt, GUI for Forge/NeoForge)."""
    java_exe = shutil.which("java")
    if not java_exe:
        return False, "Không tìm thấy Java trong PATH. Vui lòng mở file .jar thủ công."

    if spec.kind == "fabric":
        cmd = [
            java_exe,
            "-jar",
            str(installer_jar),
            "client",
            "-dir",
            str(mc_dir),
            "-mcversion",
            pack.mc_version,
            "-loader",
            spec.version,
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if res.returncode == 0:
            return True, f"Đã cài xong Fabric {spec.version} cho Minecraft {pack.mc_version}."
        return False, res.stderr or res.stdout or "Lỗi chạy Fabric installer."

    if spec.kind == "quilt":
        cmd = [
            java_exe,
            "-jar",
            str(installer_jar),
            "install",
            "client",
            pack.mc_version,
            spec.version,
            f"--install-dir={mc_dir}",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if res.returncode == 0:
            return True, f"Đã cài xong Quilt {spec.version} cho Minecraft {pack.mc_version}."
        return False, res.stderr or res.stdout or "Lỗi chạy Quilt installer."

    subprocess.Popen([java_exe, "-jar", str(installer_jar)], cwd=str(installer_jar.parent))
    return True, "Đã mở trình cài đặt Forge/NeoForge. Hãy chọn 'Install client' và trỏ về thư mục .minecraft của bạn."


def detect_installed_version_id(mc_dir: Path, pack: ModpackInfo) -> str:
    """Best-effort detection of the installed version folder name in .minecraft/versions/."""
    versions_dir = mc_dir / "versions"
    spec = parse_loader_spec(pack.mod_loaders)
    if versions_dir.is_dir() and spec:
        candidates = [d.name for d in versions_dir.iterdir() if d.is_dir()]
        for name in candidates:
            low = name.lower()
            if pack.mc_version in low and spec.kind in low and spec.version.lower() in low:
                return name
        for name in candidates:
            low = name.lower()
            if pack.mc_version in low and spec.kind in low:
                return name

    if spec:
        if spec.kind == "forge":
            return f"{pack.mc_version}-forge-{spec.version}"
        if spec.kind == "neoforge":
            return f"neoforge-{spec.version}"
        if spec.kind == "fabric":
            return f"fabric-loader-{spec.version}-{pack.mc_version}"
        if spec.kind == "quilt":
            return f"quilt-loader-{spec.version}-{pack.mc_version}"
    return pack.mc_version or "latest-release"


def detect_launcher_type(mc_dir: Path) -> LauncherType:
    """Infer which Minecraft launcher owns mc_dir."""
    resolved = mc_dir.resolve()
    parent = resolved.parent
    low_str = str(resolved).lower()

    if (
        (parent / "instance.cfg").is_file()
        or (parent / "mmc-pack.json").is_file()
        or (resolved / "instance.cfg").is_file()
        or (resolved / "mmc-pack.json").is_file()
        or "prismlauncher" in low_str
        or "multimc" in low_str
    ):
        return LauncherType.PRISM

    if (
        (resolved / "TlauncherProfiles.json").is_file()
        or (resolved / "tlauncher-2.0.properties").is_file()
        or "tlauncher" in low_str
    ):
        return LauncherType.TLAUNCHER

    return LauncherType.MINECRAFT


def _write_mojang_profiles_file(
    profiles_path: Path,
    pack: ModpackInfo,
    mc_dir: Path,
    version_id: str,
) -> str:
    """Create or update a Mojang/TLauncher/SKLauncher-compatible JSON profiles file."""
    if profiles_path.is_file():
        data = json.loads(profiles_path.read_text(encoding="utf-8"))
        shutil.copy2(profiles_path, profiles_path.with_name(profiles_path.name + ".bak"))
    else:
        data = {"profiles": {}, "settings": {}, "version": 3}

    profiles = data.setdefault("profiles", {})
    profile_key = hashlib.md5(f"{pack.name}:{mc_dir}".encode("utf-8")).hexdigest()[:16]
    profile_name = f"{pack.name} ({pack.mc_version})" if pack.mc_version else pack.name
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

    entry = profiles.get(profile_key, {})
    if "created" not in entry:
        entry["created"] = now_iso
    entry.update(
        {
            "name": profile_name,
            "type": "custom",
            "lastUsed": now_iso,
            "gameDir": str(mc_dir.resolve()),
            "lastVersionId": version_id,
            "icon": "Bookshelf",
        }
    )
    if pack.recommended_ram_mb and pack.recommended_ram_mb >= 1024:
        entry["javaArgs"] = (
            f"-Xmx{pack.recommended_ram_mb}M -Xms2048M "
            "-XX:+UnlockExperimentalVMOptions -XX:+UseG1GC"
        )

    profiles[profile_key] = entry
    if "selectedProfile" in data:
        data["selectedProfile"] = profile_name

    profiles_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return profile_name


def _write_prism_instance_files(pack: ModpackInfo, mc_dir: Path) -> tuple[list[Path], str, str]:
    """Write Prism Launcher / MultiMC instance.cfg and mmc-pack.json."""
    # Prism instances typically have <instance_dir>/minecraft or <instance_dir>/.minecraft
    if mc_dir.name.lower() in ("minecraft", ".minecraft"):
        instance_dir = mc_dir.parent
    else:
        instance_dir = mc_dir
    instance_dir.mkdir(parents=True, exist_ok=True)

    profile_name = f"{pack.name} ({pack.mc_version})" if pack.mc_version else pack.name
    cfg_path = instance_dir / "instance.cfg"
    mmc_path = instance_dir / "mmc-pack.json"

    if cfg_path.is_file():
        shutil.copy2(cfg_path, cfg_path.with_name("instance.cfg.bak"))
    if mmc_path.is_file():
        shutil.copy2(mmc_path, mmc_path.with_name("mmc-pack.json.bak"))

    cfg = configparser.RawConfigParser()
    cfg.optionxform = str  # preserve case for Prism keys
    if cfg_path.is_file():
        cfg.read(cfg_path, encoding="utf-8")
    if not cfg.has_section("General"):
        cfg.add_section("General")

    cfg.set("General", "InstanceType", "OneSix")
    cfg.set("General", "name", profile_name)
    if pack.recommended_ram_mb and pack.recommended_ram_mb >= 1024:
        cfg.set("General", "OverrideMemory", "true")
        cfg.set("General", "MaxMemAlloc", str(pack.recommended_ram_mb))
        cfg.set("General", "MinMemAlloc", "2048")
        cfg.set("General", "OverrideJavaArgs", "true")
        cfg.set("General", "JvmArgs", "-XX:+UnlockExperimentalVMOptions -XX:+UseG1GC")

    with cfg_path.open("w", encoding="utf-8") as f:
        cfg.write(f, space_around_delimiters=False)

    # Build mmc-pack.json components
    components = []
    if pack.mc_version:
        components.append(
            {
                "important": True,
                "uid": "net.minecraft",
                "version": pack.mc_version,
            }
        )
    spec = parse_loader_spec(pack.mod_loaders)
    loader_uid_map = {
        "forge": "net.minecraftforge",
        "neoforge": "net.neoforged",
        "fabric": "net.fabricmc.fabric-loader",
        "quilt": "org.quiltmc.quilt-loader",
    }
    if spec and spec.kind in loader_uid_map:
        components.append(
            {
                "uid": loader_uid_map[spec.kind],
                "version": spec.version,
            }
        )

    mmc_data = {"components": components, "formatVersion": 1}
    mmc_path.write_text(json.dumps(mmc_data, indent=2, ensure_ascii=False), encoding="utf-8")
    version_id = detect_installed_version_id(mc_dir, pack)
    return [cfg_path, mmc_path], profile_name, version_id


def create_or_update_launcher_profile(
    pack: ModpackInfo,
    mc_dir: Path,
    launcher: LauncherType = LauncherType.AUTO,
) -> ProfileResult:
    """Create or update profile/instance metadata for Official Launcher, TLauncher, Prism/MultiMC, etc."""
    mc_dir.mkdir(parents=True, exist_ok=True)
    effective = detect_launcher_type(mc_dir) if launcher == LauncherType.AUTO else launcher
    version_id = detect_installed_version_id(mc_dir, pack)
    written: list[Path] = []

    if effective == LauncherType.PRISM:
        written, profile_name, version_id = _write_prism_instance_files(pack, mc_dir)
        return ProfileResult(effective, profile_name, version_id, written)

    # Mojang-compatible launchers (Official, SKLauncher, HMCL, PCL2)
    main_profiles = mc_dir / "launcher_profiles.json"
    profile_name = _write_mojang_profiles_file(main_profiles, pack, mc_dir, version_id)
    written.append(main_profiles)

    ms_profiles = mc_dir / "launcher_profiles_microsoft_store.json"
    if ms_profiles.is_file():
        _write_mojang_profiles_file(ms_profiles, pack, mc_dir, version_id)
        written.append(ms_profiles)

    if effective == LauncherType.TLAUNCHER:
        tl_profiles = mc_dir / "TlauncherProfiles.json"
        _write_mojang_profiles_file(tl_profiles, pack, mc_dir, version_id)
        written.append(tl_profiles)

    return ProfileResult(effective, profile_name, version_id, written)
