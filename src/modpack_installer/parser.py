from __future__ import annotations

import json
import zipfile
from pathlib import Path, PurePosixPath

from .models import AssetCategory, ModpackFile, ModpackInfo, PackFormat


def _categorize_rel_path(rel_path: str) -> AssetCategory:
    parts = PurePosixPath(rel_path.replace("\\", "/")).parts
    if not parts:
        return AssetCategory.OTHER
    first = parts[0].lower()
    if first == "mods":
        return AssetCategory.MOD
    if first == "resourcepacks":
        return AssetCategory.RESOURCE_PACK
    if first == "shaderpacks":
        return AssetCategory.SHADER_PACK
    if first == "datapacks":
        return AssetCategory.DATA_PACK
    if first == "saves":
        return AssetCategory.WORLD
    return AssetCategory.OTHER


def is_safe_rel_path(rel_path: str) -> bool:
    """Prevent zip-slip / directory traversal outside .minecraft."""
    normalized = rel_path.replace("\\", "/").lstrip("/")
    p = PurePosixPath(normalized)
    if p.is_absolute():
        return False
    return ".." not in p.parts


def _scan_overrides(zf: zipfile.ZipFile, prefixes: list[str]) -> tuple[int, dict[str, int]]:
    total = 0
    summary: dict[str, int] = {}
    norm_prefixes = [p.strip("/") + "/" for p in prefixes if p]
    for info in zf.infolist():
        if info.is_dir():
            continue
        name = info.filename.replace("\\", "/")
        for pref in norm_prefixes:
            if name.startswith(pref):
                rel = name[len(pref) :]
                if not rel or not is_safe_rel_path(rel):
                    break
                total += 1
                top = rel.split("/", 1)[0] if "/" in rel else "(root)"
                summary[top] = summary.get(top, 0) + 1
                break
    return total, summary


def parse_modpack(archive_path: str | Path) -> ModpackInfo:
    """Parse a CurseForge (.zip) or Modrinth (.mrpack) modpack archive."""
    path = Path(archive_path)
    if not path.is_file():
        raise FileNotFoundError(f"Không tìm thấy file modpack: {path}")

    with zipfile.ZipFile(path, "r") as zf:
        names = set(zf.namelist())
        if "manifest.json" in names:
            return _parse_curseforge(path, zf)
        if "modrinth.index.json" in names:
            return _parse_modrinth(path, zf)
        raise ValueError(
            "File nén không đúng định dạng modpack Minecraft.\n"
            "Hỗ trợ: CurseForge (.zip chứa manifest.json) hoặc Modrinth (.mrpack chứa modrinth.index.json)."
        )


def _parse_curseforge(path: Path, zf: zipfile.ZipFile) -> ModpackInfo:
    manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
    mc_block = manifest.get("minecraft") or {}
    mc_version = str(mc_block.get("version") or "")
    loaders = [
        str(loader.get("id"))
        for loader in (mc_block.get("modLoaders") or [])
        if loader.get("id")
    ]
    rec_ram = mc_block.get("recommendedRam")
    overrides_dir = str(manifest.get("overrides") or "overrides").strip("/")
    overrides_dirs = [overrides_dir] if overrides_dir else []
    ov_count, ov_summary = _scan_overrides(zf, overrides_dirs)

    files: list[ModpackFile] = []
    for entry in manifest.get("files") or []:
        project_id = entry.get("projectID")
        file_id = entry.get("fileID")
        if project_id is None or file_id is None:
            continue
        files.append(
            ModpackFile(
                cf_project_id=int(project_id),
                cf_file_id=int(file_id),
                required=bool(entry.get("required", True)),
                display_name=f"Project #{project_id} (File #{file_id})",
                resolved=False,
                status="Chưa phân tích",
            )
        )

    return ModpackInfo(
        archive_path=path,
        pack_format=PackFormat.CURSEFORGE,
        name=str(manifest.get("name") or path.stem),
        version=str(manifest.get("version") or ""),
        author=str(manifest.get("author") or ""),
        mc_version=mc_version,
        mod_loaders=loaders,
        recommended_ram_mb=int(rec_ram) if isinstance(rec_ram, (int, float)) else None,
        overrides_dirs=overrides_dirs,
        overrides_file_count=ov_count,
        overrides_summary=ov_summary,
        files=files,
    )


def _parse_modrinth(path: Path, zf: zipfile.ZipFile) -> ModpackInfo:
    index = json.loads(zf.read("modrinth.index.json").decode("utf-8"))
    deps = index.get("dependencies") or {}
    mc_version = str(deps.get("minecraft") or "")
    loaders: list[str] = []
    for key in ("forge", "neoforge", "fabric-loader", "quilt-loader"):
        if key in deps:
            loaders.append(f"{key}-{deps[key]}")

    overrides_dirs = ["overrides", "client-overrides"]
    ov_count, ov_summary = _scan_overrides(zf, overrides_dirs)

    files: list[ModpackFile] = []
    for item in index.get("files") or []:
        env = item.get("env") or {}
        if env.get("client") == "unsupported":
            continue
        rel_path = str(item.get("path") or "").replace("\\", "/").lstrip("/")
        if not rel_path or not is_safe_rel_path(rel_path):
            continue
        hashes = item.get("hashes") or {}
        file_name = PurePosixPath(rel_path).name
        category = _categorize_rel_path(rel_path)
        urls = [str(u) for u in (item.get("downloads") or []) if u]
        files.append(
            ModpackFile(
                rel_path=rel_path,
                category=category,
                file_name=file_name,
                display_name=file_name,
                download_urls=urls,
                manual_url=urls[0] if urls else None,
                file_size=int(item.get("fileSize") or 0),
                sha1=hashes.get("sha1").lower() if hashes.get("sha1") else None,
                sha512=hashes.get("sha512").lower() if hashes.get("sha512") else None,
                required=(env.get("client", "required") != "optional"),
                server_supported=(env.get("server") != "unsupported") if "server" in env else None,
                resolved=True,
                status="Sẵn sàng",
            )
        )

    return ModpackInfo(
        archive_path=path,
        pack_format=PackFormat.MODRINTH,
        name=str(index.get("name") or path.stem),
        version=str(index.get("versionId") or ""),
        author="",
        mc_version=mc_version,
        mod_loaders=loaders,
        recommended_ram_mb=None,
        overrides_dirs=overrides_dirs,
        overrides_file_count=ov_count,
        overrides_summary=ov_summary,
        files=files,
    )
