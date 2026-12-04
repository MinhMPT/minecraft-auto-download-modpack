from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .downloader import default_minecraft_dir, install_modpack, resolve_modpack_metadata
from .exporter import apply_server_lan_filter, export_modlist
from .gui import launch_gui
from .loader import LauncherType, create_or_update_launcher_profile, download_loader_installer
from .models import InstallOptions
from .parser import parse_modpack


def run_cli(args: argparse.Namespace) -> int:
    pack = parse_modpack(args.pack)
    print(f"Modpack : {pack.name} {pack.version} ({pack.pack_format.value})")
    print(f"MC      : {pack.mc_version} | Loaders: {', '.join(pack.mod_loaders) or 'N/A'}")
    print(f"Files   : {len(pack.files)} remote, {pack.overrides_file_count} overrides")

    if args.inspect_only:
        resolve_modpack_metadata(
            pack,
            cf_api_key=args.cf_api_key,
            max_workers=args.workers,
            on_log=print,
        )
        if args.server_mode:
            deselected = apply_server_lan_filter(pack)
            print(f"Server/LAN mode: đã bỏ chọn {len(deselected)} mục client-only.")
        if args.export:
            saved = export_modlist(pack, Path(args.export))
            print(f"Đã xuất danh sách mod: {saved}")
        counts: dict[str, int] = {}
        for f in pack.files:
            key = f.category.value if f.resolved else "unresolved"
            counts[key] = counts.get(key, 0) + 1
        print("Category breakdown:", counts)
        return 0

    if args.download_loader:
        jar_path, spec = download_loader_installer(pack, Path(args.mc_dir) / "installers", on_log=print)
        print(f"Mod Loader installer ({spec.kind} {spec.version}): {jar_path}")

    options = InstallOptions(
        mc_dir=Path(args.mc_dir),
        include_mods=not args.no_mods,
        include_resourcepacks=not args.no_resourcepacks and not args.server_mode,
        include_shaderpacks=not args.no_shaderpacks and not args.server_mode,
        include_other=not args.no_other,
        extract_overrides=not args.no_overrides,
        overwrite_overrides=args.overwrite_overrides,
        skip_existing=not args.no_skip_existing,
        server_mode=args.server_mode,
        max_workers=args.workers,
        cf_api_key=args.cf_api_key,
    )
    if args.server_mode:
        resolve_modpack_metadata(pack, cf_api_key=args.cf_api_key, max_workers=args.workers, on_log=print)
        deselected = apply_server_lan_filter(pack)
        print(f"Server/LAN mode: đã bỏ chọn {len(deselected)} mục client-only.")

    def _progress(phase: str, done: int, total: int) -> None:
        if total > 0 and (done == total or done % 10 == 0):
            print(f"[{phase}] {done}/{total}")

    summary = install_modpack(pack, options, on_progress=_progress, on_log=print)
    if args.create_profile:
        result = create_or_update_launcher_profile(
            pack, options.mc_dir, launcher=LauncherType(args.launcher)
        )
        print(
            f"Đã tạo profile [{result.launcher.value}] '{result.profile_name}' ({result.version_id}) -> "
            f"{', '.join(str(p) for p in result.files_written)}"
        )
    if args.export:
        saved = export_modlist(pack, Path(args.export))
        print(f"Đã xuất danh sách mod: {saved}")

    if summary.manual_required:
        print("\nCác file cần tải thủ công:")
        for entry in summary.manual_required:
            print(f"  - {entry.display_name} -> {entry.target_path(options.mc_dir).parent}")
            if entry.manual_url:
                print(f"    Link: {entry.manual_url}")
    return 0 if not summary.cancelled else 1


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Tiện ích tải và cài đặt Modpack Minecraft (CurseForge .zip & Modrinth .mrpack)."
    )
    parser.add_argument("--pack", help="Đường dẫn tới file modpack (.zip hoặc .mrpack)")
    parser.add_argument(
        "--mc-dir",
        default=str(default_minecraft_dir()),
        help="Đường dẫn thư mục .minecraft đích (mặc định: %%APPDATA%%\\.minecraft)",
    )
    parser.add_argument("--cli", action="store_true", help="Chạy chế độ dòng lệnh thay vì giao diện GUI")
    parser.add_argument("--inspect-only", action="store_true", help="(CLI) Chỉ phân tích danh sách, không tải")
    parser.add_argument("--no-mods", action="store_true", help="Không tải mods")
    parser.add_argument("--no-resourcepacks", action="store_true", help="Không tải resource packs")
    parser.add_argument("--no-shaderpacks", action="store_true", help="Không tải shader packs")
    parser.add_argument("--no-other", action="store_true", help="Không tải data packs / worlds")
    parser.add_argument("--no-overrides", action="store_true", help="Không giải nén thư mục overrides")
    parser.add_argument("--overwrite-overrides", action="store_true", help="Ghi đè các file overrides đã tồn tại")
    parser.add_argument("--no-skip-existing", action="store_true", help="Tải lại kể cả file đã tồn tại")
    parser.add_argument("--workers", type=int, default=6, help="Số luồng tải đồng thời (1-12)")
    parser.add_argument("--cf-api-key", default="", help="CurseForge API Key (tùy chọn)")
    parser.add_argument("--download-loader", action="store_true", help="(CLI) Tải bộ cài Mod Loader (Forge/Fabric/NeoForge)")
    parser.add_argument("--create-profile", action="store_true", help="(CLI) Tạo/cập nhật profile cho Launcher")
    parser.add_argument(
        "--launcher",
        choices=[lt.value for lt in LauncherType],
        default=LauncherType.AUTO.value,
        help="(CLI) Loại launcher đích (auto, minecraft, tlauncher, prism)",
    )
    parser.add_argument("--server-mode", action="store_true", help="(CLI) Lọc bỏ các mục client-only để chuẩn bị cho Server/LAN")
    parser.add_argument("--export", help="(CLI) Xuất danh sách mod ra file (.html, .txt, hoặc .csv)")

    args = parser.parse_args()
    if args.cli or args.inspect_only:
        if not args.pack:
            parser.error("Cần truyền --pack khi chạy ở chế độ --cli hoặc --inspect-only.")
        return run_cli(args)

    launch_gui(initial_pack=args.pack, initial_mc_dir=args.mc_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
