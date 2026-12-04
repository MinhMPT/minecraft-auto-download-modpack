from __future__ import annotations

import hashlib
import os
import shutil
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path, PurePosixPath
from typing import Callable, Optional

import requests

from .curseforge import USER_AGENT, CurseForgeClient
from .models import (
    AssetCategory,
    DownloadSummary,
    InstallOptions,
    ModpackFile,
    ModpackInfo,
    PackFormat,
)
from .parser import is_safe_rel_path

ProgressCallback = Callable[[str, int, int], None]  # (phase, done, total)
FileUpdateCallback = Callable[[int, ModpackFile], None]  # (index, file)
LogCallback = Callable[[str], None]


def default_minecraft_dir() -> Path:
    """Return the standard OS-specific .minecraft directory."""
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        if appdata:
            return Path(appdata) / ".minecraft"
    home = Path.home()
    if os.sys.platform == "darwin":
        return home / "Library" / "Application Support" / "minecraft"
    return home / ".minecraft"


def _file_hash(path: Path, algo: str) -> str:
    h = hashlib.new(algo)
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def _matches_existing(path: Path, entry: ModpackFile) -> bool:
    if not path.is_file():
        return False
    try:
        if entry.sha512:
            return _file_hash(path, "sha512") == entry.sha512
        if entry.sha1:
            return _file_hash(path, "sha1") == entry.sha1
        if entry.md5:
            return _file_hash(path, "md5") == entry.md5
        if entry.file_size > 0:
            return path.stat().st_size == entry.file_size
        return path.stat().st_size > 0
    except OSError:
        return False


def _verify_file(path: Path, entry: ModpackFile) -> bool:
    if entry.sha512 and _file_hash(path, "sha512") != entry.sha512:
        return False
    if entry.sha1 and _file_hash(path, "sha1") != entry.sha1:
        return False
    if entry.md5 and _file_hash(path, "md5") != entry.md5:
        return False
    return True


def resolve_modpack_metadata(
    pack: ModpackInfo,
    cf_api_key: str = "",
    max_workers: int = 8,
    cancel_event: Optional[threading.Event] = None,
    on_progress: Optional[ProgressCallback] = None,
    on_file_update: Optional[FileUpdateCallback] = None,
    on_log: Optional[LogCallback] = None,
) -> None:
    """Resolve metadata for all CurseForge files in the modpack."""
    if pack.pack_format != PackFormat.CURSEFORGE:
        return

    unresolved = [(idx, f) for idx, f in enumerate(pack.files) if not f.resolved]
    total = len(unresolved)
    if total == 0:
        return

    if on_log:
        mode = "CurseForge Official API" if cf_api_key.strip() else "api.curse.tools (không cần API key)"
        on_log(f"Đang phân tích {total} mục qua {mode}...")

    client = CurseForgeClient(api_key=cf_api_key)
    cancel_check = (lambda: cancel_event.is_set()) if cancel_event else (lambda: False)

    prefetched_files: dict[int, dict] = {}
    if client.api_key:
        client.prefetch_mods_batch([f.cf_project_id for _, f in unresolved if f.cf_project_id])
        prefetched_files = client.prefetch_files_batch(
            [f.cf_file_id for _, f in unresolved if f.cf_file_id]
        )

    done = 0
    if on_progress:
        on_progress("Phân tích danh sách", 0, total)

    def _worker(idx: int, entry: ModpackFile) -> tuple[int, ModpackFile, Optional[str]]:
        if cancel_check():
            return idx, entry, None
        try:
            client.resolve_entry(entry, prefetched_files=prefetched_files, cancel_check=cancel_check)
            return idx, entry, None
        except Exception as exc:
            entry.error = str(exc)
            entry.status = "Lỗi phân tích"
            if entry.cf_project_id and entry.cf_file_id and not entry.manual_url:
                entry.manual_url = (
                    f"https://www.curseforge.com/projects/{entry.cf_project_id}/files/{entry.cf_file_id}"
                )
            return idx, entry, str(exc)

    with ThreadPoolExecutor(max_workers=max(1, min(max_workers, 10))) as pool:
        futures = [pool.submit(_worker, idx, entry) for idx, entry in unresolved]
        for fut in as_completed(futures):
            idx, entry, err = fut.result()
            done += 1
            if on_file_update:
                on_file_update(idx, entry)
            if on_progress:
                on_progress("Phân tích danh sách", done, total)
            if err and on_log:
                on_log(f"[Cảnh báo] Không lấy được thông tin Project #{entry.cf_project_id}: {err}")


def _download_single(
    session_local: threading.local,
    entry: ModpackFile,
    target: Path,
    cancel_event: Optional[threading.Event],
) -> tuple[bool, Optional[str]]:
    sess: Optional[requests.Session] = getattr(session_local, "session", None)
    if sess is None:
        sess = requests.Session()
        sess.headers.update({"User-Agent": USER_AGENT})
        session_local.session = sess

    target.parent.mkdir(parents=True, exist_ok=True)
    part_path = target.with_name(target.name + ".part")
    last_err = "Không có link tải"

    for url in entry.download_urls:
        for attempt in range(3):
            if cancel_event and cancel_event.is_set():
                return False, "Đã hủy"
            try:
                with sess.get(url, stream=True, timeout=(15, 60), allow_redirects=True) as resp:
                    if resp.status_code == 429:
                        time.sleep(min(2.0 * (attempt + 1), 8.0))
                        continue
                    if resp.status_code in (403, 404):
                        last_err = f"HTTP {resp.status_code}"
                        break  # try next mirror URL
                    resp.raise_for_status()
                    with part_path.open("wb") as out:
                        for chunk in resp.iter_content(chunk_size=65536):
                            if cancel_event and cancel_event.is_set():
                                out.close()
                                part_path.unlink(missing_ok=True)
                                return False, "Đã hủy"
                            if chunk:
                                out.write(chunk)

                if not _verify_file(part_path, entry):
                    part_path.unlink(missing_ok=True)
                    last_err = "Sai mã kiểm tra (hash mismatch)"
                    continue

                os.replace(part_path, target)
                return True, None
            except Exception as exc:
                part_path.unlink(missing_ok=True)
                last_err = str(exc)
                time.sleep(0.8 * (attempt + 1))

    part_path.unlink(missing_ok=True)
    return False, last_err


def _override_category(rel_path: str) -> Optional[AssetCategory]:
    parts = PurePosixPath(rel_path.replace("\\", "/")).parts
    if not parts:
        return None
    top = parts[0].lower()
    if top == "mods":
        return AssetCategory.MOD
    if top == "resourcepacks":
        return AssetCategory.RESOURCE_PACK
    if top == "shaderpacks":
        return AssetCategory.SHADER_PACK
    if top == "datapacks":
        return AssetCategory.DATA_PACK
    if top == "saves":
        return AssetCategory.WORLD
    return None


def _safe_dest_path(mc_root: Path, rel_path: str) -> Optional[Path]:
    """Resolve a relative path safely inside mc_root without Windows resolve() race conditions."""
    if not rel_path or not is_safe_rel_path(rel_path):
        return None
    root_abs = os.path.abspath(str(mc_root))
    dest_abs = os.path.abspath(os.path.join(root_abs, *PurePosixPath(rel_path.replace("\\", "/")).parts))
    try:
        if os.path.commonpath([os.path.normcase(root_abs), os.path.normcase(dest_abs)]) != os.path.normcase(root_abs):
            return None
    except ValueError:
        return None
    return Path(dest_abs)


def extract_overrides(
    pack: ModpackInfo,
    options: InstallOptions,
    cancel_event: Optional[threading.Event] = None,
    on_progress: Optional[ProgressCallback] = None,
    on_log: Optional[LogCallback] = None,
) -> tuple[int, int]:
    """Extract overrides/ (and client-overrides/) into options.mc_dir safely."""
    if not options.extract_overrides or not pack.overrides_dirs:
        return 0, 0

    mc_root = options.mc_dir.resolve()
    mc_root.mkdir(parents=True, exist_ok=True)
    norm_prefixes = [p.strip("/") + "/" for p in pack.overrides_dirs if p]

    extracted = 0
    skipped = 0

    with zipfile.ZipFile(pack.archive_path, "r") as zf:
        entries_to_extract: list[tuple[zipfile.ZipInfo, str]] = []
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = info.filename.replace("\\", "/")
            for pref in norm_prefixes:
                if name.startswith(pref):
                    rel = name[len(pref) :]
                    if rel and is_safe_rel_path(rel):
                        cat = _override_category(rel)
                        if cat is None or options.allows_category(cat):
                            entries_to_extract.append((info, rel))
                    break

        total = len(entries_to_extract)
        if on_log:
            on_log(f"Đang giải nén {total} file overrides vào {mc_root}...")
        if on_progress:
            on_progress("Giải nén overrides", 0, total)

        for i, (info, rel) in enumerate(entries_to_extract, start=1):
            if cancel_event and cancel_event.is_set():
                break
            dest = _safe_dest_path(mc_root, rel)
            if dest is None:
                skipped += 1
                continue
            if dest.exists() and not options.overwrite_overrides:
                skipped += 1
            else:
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, dest.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
                extracted += 1
            if on_progress and (i % 25 == 0 or i == total):
                on_progress("Giải nén overrides", i, total)

    return extracted, skipped


def install_modpack(
    pack: ModpackInfo,
    options: InstallOptions,
    cancel_event: Optional[threading.Event] = None,
    on_progress: Optional[ProgressCallback] = None,
    on_file_update: Optional[FileUpdateCallback] = None,
    on_log: Optional[LogCallback] = None,
) -> DownloadSummary:
    """Resolve metadata, download selected remote assets, and extract overrides."""
    summary = DownloadSummary()
    mc_root = options.mc_dir.resolve()
    mc_root.mkdir(parents=True, exist_ok=True)

    # 1. Resolve CurseForge metadata if needed
    resolve_modpack_metadata(
        pack,
        cf_api_key=options.cf_api_key,
        max_workers=options.max_workers,
        cancel_event=cancel_event,
        on_progress=on_progress,
        on_file_update=on_file_update,
        on_log=on_log,
    )
    if cancel_event and cancel_event.is_set():
        summary.cancelled = True
        return summary

    # 2. Filter files to download
    selected: list[tuple[int, ModpackFile]] = []
    for idx, entry in enumerate(pack.files):
        if not entry.selected:
            if entry.status in ("Chưa phân tích", "Sẵn sàng", "Chờ xử lý"):
                entry.status = "Đã bỏ chọn"
            if on_file_update:
                on_file_update(idx, entry)
            continue
        if not entry.required and not options.include_optional:
            entry.status = "Bỏ qua (tùy chọn)"
            if on_file_update:
                on_file_update(idx, entry)
            continue
        if not entry.resolved:
            summary.failed += 1
            summary.manual_required.append(entry)
            continue
        if not options.allows_category(entry.category):
            entry.status = "Bỏ qua (lọc)"
            if on_file_update:
                on_file_update(idx, entry)
            continue
        selected.append((idx, entry))

    summary.total_remote = len(selected)
    if on_log:
        on_log(f"Bắt đầu tải {summary.total_remote} file vào {mc_root}...")

    # 3. Download remote files concurrently
    session_local = threading.local()
    done = 0
    if on_progress:
        on_progress("Đang tải file", 0, summary.total_remote)

    def _download_worker(idx: int, entry: ModpackFile) -> tuple[int, ModpackFile, str]:
        if cancel_event and cancel_event.is_set():
            return idx, entry, "cancelled"

        rel = entry.rel_path or f"{entry.category.default_subdir}/{entry.file_name}"
        target = _safe_dest_path(mc_root, rel)
        if target is None:
            entry.status = "Lỗi đường dẫn"
            entry.error = "Đường dẫn không hợp lệ"
            return idx, entry, "failed"

        if options.skip_existing and _matches_existing(target, entry):
            entry.status = "Đã có (bỏ qua)"
            return idx, entry, "skipped"

        entry.status = "Đang tải..."
        if on_file_update:
            on_file_update(idx, entry)

        ok, err = _download_single(session_local, entry, target, cancel_event)
        if ok:
            entry.status = "Hoàn tất"
            entry.error = None
            return idx, entry, "downloaded"
        if err == "Đã hủy":
            entry.status = "Đã hủy"
            return idx, entry, "cancelled"
        entry.status = "Cần tải thủ công"
        entry.error = err
        return idx, entry, "failed"

    with ThreadPoolExecutor(max_workers=max(1, min(options.max_workers, 12))) as pool:
        futures = [pool.submit(_download_worker, idx, entry) for idx, entry in selected]
        for fut in as_completed(futures):
            idx, entry, outcome = fut.result()
            done += 1
            if outcome == "downloaded":
                summary.downloaded += 1
            elif outcome == "skipped":
                summary.skipped += 1
            elif outcome == "failed":
                summary.failed += 1
                summary.manual_required.append(entry)
                if on_log:
                    on_log(
                        f"[Thất bại] {entry.display_name} ({entry.rel_path}): {entry.error}"
                    )
            if on_file_update:
                on_file_update(idx, entry)
            if on_progress:
                on_progress("Đang tải file", done, summary.total_remote)

    if cancel_event and cancel_event.is_set():
        summary.cancelled = True
        return summary

    # 4. Extract overrides
    if options.extract_overrides:
        ext_count, skip_count = extract_overrides(
            pack,
            options,
            cancel_event=cancel_event,
            on_progress=on_progress,
            on_log=on_log,
        )
        summary.overrides_extracted = ext_count
        summary.overrides_skipped = skip_count

    if cancel_event and cancel_event.is_set():
        summary.cancelled = True

    if on_log:
        on_log(
            f"Hoàn tất! Tải mới: {summary.downloaded}, Đã có: {summary.skipped}, "
            f"Lỗi/Thủ công: {summary.failed}, Overrides: +{summary.overrides_extracted} "
            f"(bỏ qua {summary.overrides_skipped})."
        )
    return summary
