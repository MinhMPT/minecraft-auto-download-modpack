from __future__ import annotations

import threading
import time
from typing import Callable, Optional
from urllib.parse import quote

import requests

from .models import AssetCategory, ModpackFile

# Official CurseForge Minecraft (gameId=432) class IDs
CF_CLASS_TO_CATEGORY: dict[int, AssetCategory] = {
    6: AssetCategory.MOD,            # Mods
    12: AssetCategory.RESOURCE_PACK, # Resource Packs
    6552: AssetCategory.SHADER_PACK, # Shaders
    6945: AssetCategory.DATA_PACK,   # Data Packs
    17: AssetCategory.WORLD,         # Worlds
}

DEFAULT_PROXY_BASE = "https://api.curse.tools/v1/cf"
OFFICIAL_API_BASE = "https://api.curseforge.com/v1"
USER_AGENT = "MinecraftModpackInstaller/1.0 (https://github.com/minecraft-auto-download-modpack)"


def build_cdn_urls(file_id: int, file_name: str) -> list[str]:
    """Construct CurseForge CDN fallback URLs from fileID and fileName."""
    part1 = file_id // 1000
    part2 = file_id % 1000
    encoded = quote(file_name)
    return [
        f"https://edge.forgecdn.net/files/{part1}/{part2}/{encoded}",
        f"https://mediafilez.forgecdn.net/files/{part1}/{part2}/{encoded}",
    ]


def infer_category(class_id: Optional[int], file_name: str) -> AssetCategory:
    if class_id in CF_CLASS_TO_CATEGORY:
        return CF_CLASS_TO_CATEGORY[class_id]
    lower = file_name.lower()
    if lower.endswith(".jar"):
        return AssetCategory.MOD
    if "shader" in lower:
        return AssetCategory.SHADER_PACK
    if lower.endswith(".zip"):
        return AssetCategory.RESOURCE_PACK
    return AssetCategory.MOD


class CurseForgeClient:
    """Resolves CurseForge projectID/fileID metadata via api.curse.tools or official API."""

    def __init__(self, api_key: str = "", timeout: int = 20):
        self.api_key = api_key.strip()
        self.timeout = timeout
        self.base_url = OFFICIAL_API_BASE if self.api_key else DEFAULT_PROXY_BASE
        self._local = threading.local()
        self._mod_cache: dict[int, dict] = {}
        self._cache_lock = threading.Lock()

    def _session(self) -> requests.Session:
        sess = getattr(self._local, "session", None)
        if sess is None:
            sess = requests.Session()
            sess.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
            if self.api_key:
                sess.headers["x-api-key"] = self.api_key
            self._local.session = sess
        return sess

    def _request_json(self, method: str, path: str, **kwargs) -> dict:
        url = f"{self.base_url}{path}"
        last_err: Optional[Exception] = None
        for attempt in range(4):
            try:
                resp = self._session().request(method, url, timeout=self.timeout, **kwargs)
                if resp.status_code == 429:
                    retry_after = float(resp.headers.get("Retry-After", 1.5 * (attempt + 1)))
                    time.sleep(min(retry_after, 10.0))
                    continue
                if resp.status_code >= 500:
                    time.sleep(1.0 * (attempt + 1))
                    continue
                resp.raise_for_status()
                return resp.json()
            except Exception as exc:
                last_err = exc
                time.sleep(0.8 * (attempt + 1))
        raise RuntimeError(f"CurseForge API error for {path}: {last_err}")

    def prefetch_mods_batch(self, project_ids: list[int]) -> None:
        """If using an official API key, batch-fetch mod metadata in chunks of 100."""
        if not self.api_key or not project_ids:
            return
        unique_ids = sorted(set(project_ids))
        for i in range(0, len(unique_ids), 100):
            chunk = unique_ids[i : i + 100]
            try:
                payload = self._request_json("POST", "/mods", json={"modIds": chunk})
                with self._cache_lock:
                    for item in payload.get("data", []):
                        self._mod_cache[item["id"]] = item
            except Exception:
                # Fall back to per-item GET if batch fails
                break

    def prefetch_files_batch(self, file_ids: list[int]) -> dict[int, dict]:
        """If using an official API key, batch-fetch file metadata in chunks of 100."""
        results: dict[int, dict] = {}
        if not self.api_key or not file_ids:
            return results
        unique_ids = sorted(set(file_ids))
        for i in range(0, len(unique_ids), 100):
            chunk = unique_ids[i : i + 100]
            try:
                payload = self._request_json("POST", "/mods/files", json={"fileIds": chunk})
                for item in payload.get("data", []):
                    results[item["id"]] = item
            except Exception:
                break
        return results

    def get_mod(self, project_id: int) -> dict:
        with self._cache_lock:
            cached = self._mod_cache.get(project_id)
        if cached is not None:
            return cached
        payload = self._request_json("GET", f"/mods/{project_id}")
        data = payload.get("data", {})
        with self._cache_lock:
            self._mod_cache[project_id] = data
        return data

    def get_file(self, project_id: int, file_id: int) -> dict:
        payload = self._request_json("GET", f"/mods/{project_id}/files/{file_id}")
        return payload.get("data", {})

    def resolve_entry(
        self,
        entry: ModpackFile,
        prefetched_files: Optional[dict[int, dict]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> ModpackFile:
        """Populate file_name, category, rel_path, hashes, and download_urls for a CF entry."""
        if entry.resolved or entry.cf_project_id is None or entry.cf_file_id is None:
            return entry
        if cancel_check and cancel_check():
            return entry

        mod_data = self.get_mod(entry.cf_project_id)
        file_data = (
            prefetched_files.get(entry.cf_file_id)
            if prefetched_files and entry.cf_file_id in prefetched_files
            else self.get_file(entry.cf_project_id, entry.cf_file_id)
        )

        class_id = mod_data.get("classId")
        file_name = file_data.get("fileName") or f"cf_{entry.cf_project_id}_{entry.cf_file_id}.jar"
        category = infer_category(class_id, file_name)

        entry.cf_class_id = class_id
        entry.category = category
        entry.file_name = file_name
        entry.display_name = mod_data.get("name") or file_name
        entry.rel_path = f"{category.default_subdir}/{file_name}"
        entry.file_size = int(file_data.get("fileLength") or 0)

        for h in file_data.get("hashes", []):
            algo = h.get("algo")
            val = h.get("value")
            if algo == 1 and val:
                entry.sha1 = val.lower()
            elif algo == 2 and val:
                entry.md5 = val.lower()

        urls: list[str] = []
        dl_url = file_data.get("downloadUrl")
        if dl_url:
            urls.append(dl_url)
        for fallback in build_cdn_urls(entry.cf_file_id, file_name):
            if fallback not in urls:
                urls.append(fallback)
        entry.download_urls = urls

        website_url = (mod_data.get("links") or {}).get("websiteUrl")
        if website_url:
            entry.manual_url = f"{website_url.rstrip('/')}/download/{entry.cf_file_id}"
        else:
            entry.manual_url = f"https://www.curseforge.com/projects/{entry.cf_project_id}/files/{entry.cf_file_id}"

        entry.resolved = True
        entry.status = "Sẵn sàng"
        return entry
