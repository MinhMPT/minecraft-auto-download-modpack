from __future__ import annotations

import csv
import html
from pathlib import Path

from .models import AssetCategory, ModpackFile, ModpackInfo

# Common client-side only mods (visuals, HUD, audio, menus, shaders) that are not needed on dedicated servers
CLIENT_ONLY_KEYWORDS = (
    "optifine",
    "oculus",
    "iris",
    "sodium",
    "rubidium",
    "embeddium",
    "fancymenu",
    "drippyloadingscreen",
    "loadingscreen",
    "soundphysics",
    "sound-physics",
    "ambientsounds",
    "dynamicsurroundings",
    "dynamic-surroundings",
    "blur",
    "appleskin",
    "toastcontrol",
    "toast-control",
    "modmenu",
    "controlling",
    "mousetweaks",
    "mouse-tweaks",
    "inventoryprofiles",
    "xaeros",
    "journeymap",
    "voxelmap",
    "neat",
    "betterfoliage",
    "chunkanimator",
    "entityculling",
    "notenoughanimations",
    "firstperson",
    "skinlayers",
    "chatheads",
    "legendarytooltips",
    "itemphysic",
)


def is_likely_client_only(entry: ModpackFile) -> tuple[bool, str]:
    """Check whether a file is client-only (cannot/should not run on a dedicated server)."""
    if entry.category in (AssetCategory.RESOURCE_PACK, AssetCategory.SHADER_PACK):
        return True, entry.category.label_vi
    if entry.server_supported is False:
        return True, "Modrinth env: server=unsupported"
    haystack = f"{entry.display_name} {entry.file_name}".lower().replace(" ", "")
    for kw in CLIENT_ONLY_KEYWORDS:
        if kw.replace("-", "") in haystack:
            return True, f"Client-side ({kw})"
    return False, ""


def apply_server_lan_filter(pack: ModpackInfo) -> list[tuple[ModpackFile, str]]:
    """Unselect client-only assets/mods on pack.files and return the list of deselected items."""
    deselected: list[tuple[ModpackFile, str]] = []
    for entry in pack.files:
        client_only, reason = is_likely_client_only(entry)
        if client_only:
            entry.selected = False
            entry.status = f"Bỏ qua (Server: {reason})"
            deselected.append((entry, reason))
        else:
            entry.selected = True
    return deselected


def export_modlist(pack: ModpackInfo, out_path: Path, only_selected: bool = False) -> Path:
    """Export the modpack file list to .txt, .csv, or .html."""
    entries = [f for f in pack.files if (f.selected or not only_selected)]
    ext = out_path.suffix.lower()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if ext == ".csv":
        with out_path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["#", "Ten", "Loai", "Duong dan dich", "Kich thuoc (bytes)", "Trang thai", "Client-only?", "Link"])
            for idx, entry in enumerate(entries, start=1):
                client_only, reason = is_likely_client_only(entry)
                url = entry.manual_url or (entry.download_urls[0] if entry.download_urls else "")
                writer.writerow([
                    idx,
                    entry.display_name,
                    entry.category.label_vi if entry.resolved else "?",
                    entry.rel_path,
                    entry.file_size,
                    entry.status,
                    reason if client_only else "Khong",
                    url,
                ])
        return out_path

    if ext == ".html":
        rows_html = []
        for idx, entry in enumerate(entries, start=1):
            client_only, reason = is_likely_client_only(entry)
            url = entry.manual_url or (entry.download_urls[0] if entry.download_urls else "")
            link_cell = f'<a href="{html.escape(url)}" target="_blank">Link</a>' if url else "-"
            rows_html.append(
                "<tr>"
                f"<td>{idx}</td>"
                f"<td>{html.escape(entry.display_name)}</td>"
                f"<td>{html.escape(entry.category.label_vi if entry.resolved else '?')}</td>"
                f"<td><code>{html.escape(entry.rel_path)}</code></td>"
                f"<td>{html.escape(reason if client_only else 'Server + Client')}</td>"
                f"<td>{link_cell}</td>"
                "</tr>"
            )
        doc = f"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8">
<title>{html.escape(pack.name)} - Danh sách Mod</title>
<style>
body {{ font-family: Segoe UI, sans-serif; margin: 24px; background: #f8fafc; color: #0f172a; }}
table {{ border-collapse: collapse; width: 100%; background: #fff; }}
th, td {{ border: 1px solid #cbd5e1; padding: 8px 10px; text-align: left; font-size: 13px; }}
th {{ background: #e2e8f0; }}
</style>
</head>
<body>
<h2>{html.escape(pack.name)} {html.escape(pack.version)}</h2>
<p>Minecraft: <b>{html.escape(pack.mc_version or '?')}</b> | Mod Loader: <b>{html.escape(', '.join(pack.mod_loaders) or '?')}</b> | Tổng số mục: <b>{len(entries)}</b></p>
<table>
<thead><tr><th>#</th><th>Tên</th><th>Loại</th><th>Đường dẫn</th><th>Phạm vi</th><th>Link</th></tr></thead>
<tbody>
{''.join(rows_html)}
</tbody>
</table>
</body>
</html>"""
        out_path.write_text(doc, encoding="utf-8")
        return out_path

    # Default: plain text (.txt)
    lines = [
        f"Modpack: {pack.name} {pack.version}",
        f"Minecraft: {pack.mc_version or '?'} | Mod Loader: {', '.join(pack.mod_loaders) or '?'}",
        f"Tong so muc: {len(entries)}",
        "-" * 72,
    ]
    for idx, entry in enumerate(entries, start=1):
        client_only, reason = is_likely_client_only(entry)
        tag = f" [Client-only: {reason}]" if client_only else ""
        url = entry.manual_url or (entry.download_urls[0] if entry.download_urls else "")
        lines.append(f"{idx:03d}. {entry.display_name} ({entry.rel_path or '?'}) {tag}")
        if url:
            lines.append(f"     {url}")
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path
