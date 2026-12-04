from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional


class PackFormat(str, Enum):
    CURSEFORGE = "curseforge"
    MODRINTH = "modrinth"


class AssetCategory(str, Enum):
    MOD = "mods"
    RESOURCE_PACK = "resourcepacks"
    SHADER_PACK = "shaderpacks"
    DATA_PACK = "datapacks"
    WORLD = "saves"
    OTHER = "other"

    @property
    def label_vi(self) -> str:
        labels = {
            AssetCategory.MOD: "Mod",
            AssetCategory.RESOURCE_PACK: "Resource Pack",
            AssetCategory.SHADER_PACK: "Shader Pack",
            AssetCategory.DATA_PACK: "Data Pack",
            AssetCategory.WORLD: "World / Save",
            AssetCategory.OTHER: "Khác",
        }
        return labels[self]

    @property
    def default_subdir(self) -> str:
        if self == AssetCategory.OTHER:
            return "mods"
        return self.value


@dataclass
class ModpackFile:
    """Represents a single remote file referenced by a modpack manifest."""

    # Relative target path inside .minecraft (e.g. "mods/jei.jar" or "resourcepacks/pack.zip")
    rel_path: str = ""
    category: AssetCategory = AssetCategory.MOD
    file_name: str = ""
    display_name: str = ""
    download_urls: list[str] = field(default_factory=list)
    manual_url: Optional[str] = None
    file_size: int = 0
    sha1: Optional[str] = None
    sha512: Optional[str] = None
    md5: Optional[str] = None
    required: bool = True
    server_supported: Optional[bool] = None
    selected: bool = True

    # CurseForge-specific identifiers
    cf_project_id: Optional[int] = None
    cf_file_id: Optional[int] = None
    cf_class_id: Optional[int] = None

    # Runtime state
    resolved: bool = False
    status: str = "Chờ xử lý"
    error: Optional[str] = None

    def target_path(self, mc_dir: Path) -> Path:
        if self.rel_path:
            return mc_dir / Path(self.rel_path)
        subdir = self.category.default_subdir
        name = self.file_name or f"cf_{self.cf_project_id}_{self.cf_file_id}.jar"
        return mc_dir / subdir / name


@dataclass
class ModpackInfo:
    """Metadata and entries parsed from a .zip (CurseForge) or .mrpack (Modrinth) archive."""

    archive_path: Path
    pack_format: PackFormat
    name: str
    version: str = ""
    author: str = ""
    mc_version: str = ""
    mod_loaders: list[str] = field(default_factory=list)
    recommended_ram_mb: Optional[int] = None
    overrides_dirs: list[str] = field(default_factory=list)
    overrides_file_count: int = 0
    overrides_summary: dict[str, int] = field(default_factory=dict)
    files: list[ModpackFile] = field(default_factory=list)


@dataclass
class InstallOptions:
    """User-selected installation options."""

    mc_dir: Path
    include_mods: bool = True
    include_resourcepacks: bool = True
    include_shaderpacks: bool = True
    include_other: bool = True
    extract_overrides: bool = True
    overwrite_overrides: bool = False
    skip_existing: bool = True
    include_optional: bool = True
    server_mode: bool = False
    max_workers: int = 6
    cf_api_key: str = ""

    def allows_category(self, category: AssetCategory) -> bool:
        if category == AssetCategory.MOD:
            return self.include_mods
        if category == AssetCategory.RESOURCE_PACK:
            return self.include_resourcepacks
        if category == AssetCategory.SHADER_PACK:
            return self.include_shaderpacks
        return self.include_other


@dataclass
class DownloadSummary:
    total_remote: int = 0
    downloaded: int = 0
    skipped: int = 0
    failed: int = 0
    manual_required: list[ModpackFile] = field(default_factory=list)
    overrides_extracted: int = 0
    overrides_skipped: int = 0
    cancelled: bool = False
