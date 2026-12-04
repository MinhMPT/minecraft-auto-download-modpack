from __future__ import annotations

import os
import queue
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Optional

from .downloader import (
    default_minecraft_dir,
    install_modpack,
    resolve_modpack_metadata,
)
from .exporter import apply_server_lan_filter, export_modlist
from .loader import (
    LauncherType,
    create_or_update_launcher_profile,
    download_loader_installer,
    parse_loader_spec,
    run_loader_installer,
)
from .models import DownloadSummary, InstallOptions, ModpackFile, ModpackInfo, PackFormat
from .parser import parse_modpack


def _format_size(size_bytes: int) -> str:
    if size_bytes <= 0:
        return "-"
    for unit in ("B", "KB", "MB", "GB"):
        if size_bytes < 1024.0:
            return f"{size_bytes:.1f} {unit}" if unit != "B" else f"{int(size_bytes)} B"
        size_bytes /= 1024.0
    return f"{size_bytes:.1f} TB"


class ModpackInstallerApp:
    def __init__(self, root: tk.Tk, initial_pack: Optional[str] = None, initial_mc_dir: Optional[str] = None):
        self.root = root
        self.root.title("Minecraft Modpack Downloader & Installer")
        self.root.geometry("1080x790")
        self.root.minsize(920, 660)

        self.pack: Optional[ModpackInfo] = None
        self.manual_files: list[ModpackFile] = []
        self.cancel_event = threading.Event()
        self.worker_thread: Optional[threading.Thread] = None
        self.ui_queue: queue.Queue = queue.Queue()
        self.tree_item_ids: dict[int, str] = {}

        # Tk variables
        self.pack_path_var = tk.StringVar(value=initial_pack or "")
        self.mc_dir_var = tk.StringVar(value=initial_mc_dir or str(default_minecraft_dir()))
        self.cf_api_key_var = tk.StringVar(value=os.environ.get("CURSEFORGE_API_KEY", ""))

        self.opt_mods = tk.BooleanVar(value=True)
        self.opt_resourcepacks = tk.BooleanVar(value=True)
        self.opt_shaderpacks = tk.BooleanVar(value=True)
        self.opt_other = tk.BooleanVar(value=True)
        self.opt_overrides = tk.BooleanVar(value=True)
        self.opt_overwrite_overrides = tk.BooleanVar(value=False)
        self.opt_skip_existing = tk.BooleanVar(value=True)
        self.opt_workers = tk.IntVar(value=6)
        self.launcher_var = tk.StringVar(value=LauncherType.AUTO.label_vi)

        self.search_var = tk.StringVar(value="")
        self.filter_cat_var = tk.StringVar(value="Tất cả")
        self.filter_status_var = tk.StringVar(value="Tất cả")

        self.info_title_var = tk.StringVar(value="Chưa chọn file modpack (.zip CurseForge hoặc .mrpack Modrinth)")
        self.info_meta_var = tk.StringVar(value="")
        self.info_overrides_var = tk.StringVar(value="")
        self.progress_text_var = tk.StringVar(value="Sẵn sàng")

        self._setup_style()
        self._build_ui()
        self._poll_queue()

        if initial_pack and Path(initial_pack).is_file():
            self._load_pack(initial_pack)

    def _setup_style(self) -> None:
        style = ttk.Style(self.root)
        available = style.theme_names()
        if "vista" in available:
            style.theme_use("vista")
        elif "clam" in available:
            style.theme_use("clam")
        style.configure("Title.TLabel", font=("Segoe UI", 11, "bold"))
        style.configure("Sub.TLabel", font=("Segoe UI", 9))
        style.configure("Primary.TButton", font=("Segoe UI", 9, "bold"))

    def _build_ui(self) -> None:
        main = ttk.Frame(self.root, padding=12)
        main.pack(fill=tk.BOTH, expand=True)

        # --- 1. File & Folder Selection ---
        path_frame = ttk.LabelFrame(main, text="1. Chọn Modpack & Thư mục .minecraft", padding=10)
        path_frame.pack(fill=tk.X, pady=(0, 8))
        path_frame.columnconfigure(1, weight=1)

        ttk.Label(path_frame, text="File Modpack:").grid(row=0, column=0, sticky=tk.W, padx=(0, 8), pady=3)
        ttk.Entry(path_frame, textvariable=self.pack_path_var).grid(row=0, column=1, sticky=tk.EW, pady=3)
        ttk.Button(path_frame, text="Chọn file...", command=self._browse_pack, width=14).grid(
            row=0, column=2, padx=(8, 0), pady=3
        )

        ttk.Label(path_frame, text="Thư mục .minecraft:").grid(row=1, column=0, sticky=tk.W, padx=(0, 8), pady=3)
        ttk.Entry(path_frame, textvariable=self.mc_dir_var).grid(row=1, column=1, sticky=tk.EW, pady=3)
        btn_mc_box = ttk.Frame(path_frame)
        btn_mc_box.grid(row=1, column=2, padx=(8, 0), pady=3, sticky=tk.E)
        ttk.Button(btn_mc_box, text="Chọn thư mục...", command=self._browse_mc_dir, width=14).pack(side=tk.LEFT)
        ttk.Button(btn_mc_box, text="Mở", command=self._open_mc_dir, width=5).pack(side=tk.LEFT, padx=(4, 0))

        # --- 2. Modpack Info Card ---
        info_frame = ttk.LabelFrame(main, text="2. Thông tin Modpack", padding=10)
        info_frame.pack(fill=tk.X, pady=(0, 8))

        ttk.Label(info_frame, textvariable=self.info_title_var, style="Title.TLabel").pack(anchor=tk.W)
        ttk.Label(info_frame, textvariable=self.info_meta_var, style="Sub.TLabel").pack(anchor=tk.W, pady=(2, 0))
        ttk.Label(info_frame, textvariable=self.info_overrides_var, style="Sub.TLabel").pack(anchor=tk.W, pady=(2, 0))

        # --- 3. Download & Extract Options ---
        opt_frame = ttk.LabelFrame(main, text="3. Tùy chọn tải & cài đặt (theo chuẩn .minecraft)", padding=10)
        opt_frame.pack(fill=tk.X, pady=(0, 8))

        row1 = ttk.Frame(opt_frame)
        row1.pack(fill=tk.X)
        ttk.Checkbutton(row1, text="Mods (mods/)", variable=self.opt_mods).pack(side=tk.LEFT, padx=(0, 14))
        ttk.Checkbutton(row1, text="Resource Packs (resourcepacks/)", variable=self.opt_resourcepacks).pack(
            side=tk.LEFT, padx=(0, 14)
        )
        ttk.Checkbutton(row1, text="Shader Packs (shaderpacks/)", variable=self.opt_shaderpacks).pack(
            side=tk.LEFT, padx=(0, 14)
        )
        ttk.Checkbutton(row1, text="Data Packs / Khác", variable=self.opt_other).pack(side=tk.LEFT)

        row2 = ttk.Frame(opt_frame)
        row2.pack(fill=tk.X, pady=(6, 0))
        ttk.Checkbutton(
            row2, text="Giải nén Overrides (config, scripts, options, mod/shader đi kèm)", variable=self.opt_overrides
        ).pack(side=tk.LEFT, padx=(0, 14))
        ttk.Checkbutton(row2, text="Ghi đè overrides đã có", variable=self.opt_overwrite_overrides).pack(
            side=tk.LEFT, padx=(0, 14)
        )
        ttk.Checkbutton(row2, text="Bỏ qua file đã tải", variable=self.opt_skip_existing).pack(side=tk.LEFT)

        row3 = ttk.Frame(opt_frame)
        row3.pack(fill=tk.X, pady=(6, 0))
        ttk.Label(row3, text="Số luồng tải:").pack(side=tk.LEFT)
        ttk.Spinbox(row3, from_=1, to=12, textvariable=self.opt_workers, width=4).pack(side=tk.LEFT, padx=(4, 18))
        ttk.Label(row3, text="CurseForge API Key (tùy chọn):").pack(side=tk.LEFT)
        ttk.Entry(row3, textvariable=self.cf_api_key_var, show="*", width=22).pack(side=tk.LEFT, padx=(6, 12))
        ttk.Label(row3, text="Launcher:").pack(side=tk.LEFT)
        launcher_cb = ttk.Combobox(
            row3,
            textvariable=self.launcher_var,
            values=[lt.label_vi for lt in LauncherType],
            state="readonly",
            width=26,
        )
        launcher_cb.pack(side=tk.LEFT, padx=(4, 10))
        self.btn_loader = ttk.Button(row3, text="Tải Mod Loader", command=self._download_and_run_loader)
        self.btn_loader.pack(side=tk.LEFT, padx=(0, 6))
        self.btn_profile = ttk.Button(row3, text="Tạo Profile", command=self._create_profile)
        self.btn_profile.pack(side=tk.LEFT)

        # --- 4. File Table + Search/Filter ---
        table_frame = ttk.LabelFrame(
            main,
            text="4. Danh sách Mods / Resource Packs / Shaders (nhấp cột Chọn hoặc phím Space để bật/tắt; nhấp đúp mở link)",
            padding=8,
        )
        table_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 8))

        filter_bar = ttk.Frame(table_frame)
        filter_bar.pack(fill=tk.X, pady=(0, 6))

        ttk.Label(filter_bar, text="Tìm:").pack(side=tk.LEFT)
        search_entry = ttk.Entry(filter_bar, textvariable=self.search_var, width=22)
        search_entry.pack(side=tk.LEFT, padx=(4, 10))
        self.search_var.trace_add("write", lambda *_: self._refresh_tree())

        ttk.Label(filter_bar, text="Loại:").pack(side=tk.LEFT)
        cat_cb = ttk.Combobox(
            filter_bar,
            textvariable=self.filter_cat_var,
            values=("Tất cả", "Mod", "Resource Pack", "Shader Pack", "Data Pack", "World / Save", "Khác"),
            state="readonly",
            width=14,
        )
        cat_cb.pack(side=tk.LEFT, padx=(4, 10))
        cat_cb.bind("<<ComboboxSelected>>", lambda _e: self._refresh_tree())

        ttk.Label(filter_bar, text="Trạng thái:").pack(side=tk.LEFT)
        st_cb = ttk.Combobox(
            filter_bar,
            textvariable=self.filter_status_var,
            values=("Tất cả", "Đã chọn", "Bỏ chọn", "Hoàn tất", "Cần tải thủ công"),
            state="readonly",
            width=15,
        )
        st_cb.pack(side=tk.LEFT, padx=(4, 10))
        st_cb.bind("<<ComboboxSelected>>", lambda _e: self._refresh_tree())

        ttk.Button(filter_bar, text="Chọn tất cả", command=lambda: self._set_visible_selected(True)).pack(
            side=tk.LEFT, padx=(0, 4)
        )
        ttk.Button(filter_bar, text="Bỏ chọn tất cả", command=lambda: self._set_visible_selected(False)).pack(
            side=tk.LEFT, padx=(0, 4)
        )
        ttk.Button(filter_bar, text="Chế độ Server/LAN", command=self._apply_server_mode).pack(
            side=tk.LEFT, padx=(0, 4)
        )
        ttk.Button(filter_bar, text="Xuất danh sách", command=self._export_list).pack(side=tk.RIGHT)

        tree_box = ttk.Frame(table_frame)
        tree_box.pack(fill=tk.BOTH, expand=True)

        cols = ("sel", "idx", "name", "category", "rel_path", "size", "status")
        self.tree = ttk.Treeview(tree_box, columns=cols, show="headings", selectmode="browse")
        self.tree.heading("sel", text="Chọn")
        self.tree.heading("idx", text="#")
        self.tree.heading("name", text="Tên")
        self.tree.heading("category", text="Loại")
        self.tree.heading("rel_path", text="Thư mục đích (.minecraft/...)")
        self.tree.heading("size", text="Kích thước")
        self.tree.heading("status", text="Trạng thái")

        self.tree.column("sel", width=46, anchor=tk.CENTER, stretch=False)
        self.tree.column("idx", width=42, anchor=tk.CENTER, stretch=False)
        self.tree.column("name", width=250, anchor=tk.W)
        self.tree.column("category", width=110, anchor=tk.CENTER, stretch=False)
        self.tree.column("rel_path", width=290, anchor=tk.W)
        self.tree.column("size", width=85, anchor=tk.E, stretch=False)
        self.tree.column("status", width=140, anchor=tk.CENTER, stretch=False)

        vsb = ttk.Scrollbar(tree_box, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vsb.pack(side=tk.RIGHT, fill=tk.Y)

        self.tree.bind("<Button-1>", self._on_tree_click)
        self.tree.bind("<space>", self._on_tree_space)
        self.tree.bind("<Double-1>", self._on_tree_double_click)

        # --- 5. Progress & Controls ---
        ctrl_frame = ttk.Frame(main)
        ctrl_frame.pack(fill=tk.X, pady=(0, 6))

        self.progress_bar = ttk.Progressbar(ctrl_frame, mode="determinate")
        self.progress_bar.pack(fill=tk.X, pady=(0, 4))

        bar_row = ttk.Frame(ctrl_frame)
        bar_row.pack(fill=tk.X)
        ttk.Label(bar_row, textvariable=self.progress_text_var).pack(side=tk.LEFT)

        btn_right = ttk.Frame(bar_row)
        btn_right.pack(side=tk.RIGHT)
        self.btn_manual = ttk.Button(
            btn_right, text="Mở link tải thủ công (0)", command=self._open_manual_links, state=tk.DISABLED
        )
        self.btn_manual.pack(side=tk.LEFT, padx=(0, 6))
        self.btn_inspect = ttk.Button(btn_right, text="Phân tích danh sách", command=self._start_inspect)
        self.btn_inspect.pack(side=tk.LEFT, padx=(0, 6))
        self.btn_install = ttk.Button(
            btn_right, text="Tải & Cài đặt", style="Primary.TButton", command=self._start_install
        )
        self.btn_install.pack(side=tk.LEFT, padx=(0, 6))
        self.btn_cancel = ttk.Button(btn_right, text="Dừng", command=self._cancel_task, state=tk.DISABLED)
        self.btn_cancel.pack(side=tk.LEFT)

        # --- 6. Log Output ---
        log_frame = ttk.LabelFrame(main, text="Nhật ký hoạt động", padding=6)
        log_frame.pack(fill=tk.X)
        self.log_text = tk.Text(log_frame, height=5, wrap=tk.WORD, state=tk.DISABLED, font=("Consolas", 9))
        log_sb = ttk.Scrollbar(log_frame, orient=tk.VERTICAL, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=log_sb.set)
        self.log_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        log_sb.pack(side=tk.RIGHT, fill=tk.Y)

    # --- Actions ---
    def _browse_pack(self) -> None:
        path = filedialog.askopenfilename(
            title="Chọn file modpack Minecraft",
            filetypes=[
                ("Minecraft Modpack", "*.zip *.mrpack"),
                ("CurseForge Modpack (*.zip)", "*.zip"),
                ("Modrinth Modpack (*.mrpack)", "*.mrpack"),
                ("Tất cả file", "*.*"),
            ],
        )
        if path:
            self.pack_path_var.set(path)
            self._load_pack(path)

    def _browse_mc_dir(self) -> None:
        current = self.mc_dir_var.get().strip() or str(default_minecraft_dir())
        initial = current if Path(current).exists() else str(Path.home())
        selected = filedialog.askdirectory(title="Chọn thư mục .minecraft (hoặc thư mục instance)", initialdir=initial)
        if selected:
            self.mc_dir_var.set(selected)

    def _open_mc_dir(self) -> None:
        target = Path(self.mc_dir_var.get().strip())
        if not target.exists():
            messagebox.showinfo("Thông báo", f"Thư mục chưa tồn tại:\n{target}")
            return
        if os.name == "nt":
            os.startfile(str(target))
        else:
            webbrowser.open(target.as_uri())

    def _load_pack(self, path: str) -> None:
        try:
            pack = parse_modpack(path)
        except Exception as exc:
            messagebox.showerror("Không thể đọc modpack", str(exc))
            return

        self.pack = pack
        self.manual_files = []
        self._update_manual_button()

        fmt_label = "CurseForge (.zip)" if pack.pack_format == PackFormat.CURSEFORGE else "Modrinth (.mrpack)"
        ver_str = f" v{pack.version}" if pack.version else ""
        author_str = f" — Tác giả: {pack.author}" if pack.author else ""
        self.info_title_var.set(f"{pack.name}{ver_str}{author_str}")

        loaders = ", ".join(pack.mod_loaders) if pack.mod_loaders else "Không rõ"
        ram = f" | RAM khuyến nghị: {pack.recommended_ram_mb} MB" if pack.recommended_ram_mb else ""
        self.info_meta_var.set(
            f"Định dạng: {fmt_label} | Minecraft: {pack.mc_version or '?'} | Mod Loader: {loaders}{ram}"
        )

        top_ov = ", ".join(f"{k} ({v})" for k, v in sorted(pack.overrides_summary.items())[:8])
        if len(pack.overrides_summary) > 8:
            top_ov += ", ..."
        self.info_overrides_var.set(
            f"File cần tải: {len(pack.files)} | File overrides đi kèm: {pack.overrides_file_count}"
            + (f" [{top_ov}]" if top_ov else "")
        )

        self._refresh_tree()
        self._append_log(f"Đã mở modpack: {pack.name} ({len(pack.files)} file remote, {pack.overrides_file_count} overrides).")

    def _matches_filter(self, entry: ModpackFile) -> bool:
        q = self.search_var.get().strip().lower()
        if q:
            haystack = f"{entry.display_name} {entry.file_name} {entry.rel_path}".lower()
            if q not in haystack:
                return False

        cat_filter = self.filter_cat_var.get()
        if cat_filter != "Tất cả":
            cat_label = entry.category.label_vi if entry.resolved else "?"
            if cat_label != cat_filter:
                return False

        st_filter = self.filter_status_var.get()
        if st_filter == "Đã chọn" and not entry.selected:
            return False
        if st_filter == "Bỏ chọn" and entry.selected:
            return False
        if st_filter == "Hoàn tất" and entry.status != "Hoàn tất":
            return False
        if st_filter == "Cần tải thủ công" and entry.status != "Cần tải thủ công":
            return False

        return True

    def _refresh_tree(self) -> None:
        self.tree.delete(*self.tree.get_children())
        self.tree_item_ids.clear()
        if not self.pack:
            return
        for idx, entry in enumerate(self.pack.files):
            if self._matches_filter(entry):
                item_id = self.tree.insert("", tk.END, values=self._row_values(idx, entry))
                self.tree_item_ids[idx] = item_id

    def _row_values(self, idx: int, entry: ModpackFile) -> tuple:
        sel_mark = "☑" if entry.selected else "☐"
        cat_label = entry.category.label_vi if entry.resolved else "?"
        rel = entry.rel_path if entry.resolved else "(Nhấn Phân tích hoặc Tải)"
        return (sel_mark, idx + 1, entry.display_name, cat_label, rel, _format_size(entry.file_size), entry.status)

    def _toggle_index(self, idx: int) -> None:
        if not self.pack or not (0 <= idx < len(self.pack.files)):
            return
        entry = self.pack.files[idx]
        entry.selected = not entry.selected
        item_id = self.tree_item_ids.get(idx)
        if item_id:
            self.tree.item(item_id, values=self._row_values(idx, entry))

    def _on_tree_click(self, event) -> None:
        if not self.pack:
            return
        region = self.tree.identify_region(event.x, event.y)
        col = self.tree.identify_column(event.x)
        row_id = self.tree.identify_row(event.y)
        if region == "cell" and col == "#1" and row_id:
            values = self.tree.item(row_id, "values")
            if values:
                self._toggle_index(int(values[1]) - 1)

    def _on_tree_space(self, _event) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        values = self.tree.item(sel[0], "values")
        if values:
            self._toggle_index(int(values[1]) - 1)

    def _on_tree_double_click(self, event) -> None:
        if not self.pack:
            return
        if self.tree.identify_column(event.x) == "#1":
            return
        sel = self.tree.selection()
        if not sel:
            return
        values = self.tree.item(sel[0], "values")
        if not values:
            return
        idx = int(values[1]) - 1
        if 0 <= idx < len(self.pack.files):
            entry = self.pack.files[idx]
            url = entry.manual_url or (entry.download_urls[0] if entry.download_urls else None)
            if url:
                webbrowser.open(url)

    def _set_visible_selected(self, selected: bool) -> None:
        if not self.pack:
            return
        for idx in list(self.tree_item_ids.keys()):
            entry = self.pack.files[idx]
            entry.selected = selected
        self._refresh_tree()

    def _apply_server_mode(self) -> None:
        if not self._ensure_pack_loaded():
            return
        assert self.pack is not None
        deselected = apply_server_lan_filter(self.pack)
        self.opt_resourcepacks.set(False)
        self.opt_shaderpacks.set(False)
        self._refresh_tree()
        self._append_log(
            f"[Chế độ Server/LAN] Đã bỏ chọn {len(deselected)} mục thuần client "
            "(resource packs, shader packs, mod client-side)."
        )
        messagebox.showinfo(
            "Chế độ Server / LAN",
            f"Đã tự động bỏ chọn {len(deselected)} mục thuần client.\n"
            "Mẹo: Bạn nên chạy 'Phân tích danh sách' trước khi bật chế độ này để nhận diện chính xác tên tất cả các mod.",
        )

    def _export_list(self) -> None:
        if not self._ensure_pack_loaded():
            return
        assert self.pack is not None
        out = filedialog.asksaveasfilename(
            title="Xuất danh sách Mod",
            initialfile=f"{self.pack.name}_modlist.html",
            defaultextension=".html",
            filetypes=[("HTML (.html)", "*.html"), ("Văn bản (.txt)", "*.txt"), ("CSV (.csv)", "*.csv")],
        )
        if not out:
            return
        saved = export_modlist(self.pack, Path(out))
        self._append_log(f"Đã xuất danh sách mod ra: {saved}")
        messagebox.showinfo("Xuất danh sách", f"Đã lưu danh sách mod tại:\n{saved}")

    def _download_and_run_loader(self) -> None:
        if not self._ensure_pack_loaded():
            return
        assert self.pack is not None
        spec = parse_loader_spec(self.pack.mod_loaders)
        if not spec:
            messagebox.showwarning("Không có Mod Loader", "Modpack này không khai báo Forge/Fabric/NeoForge/Quilt.")
            return

        mc_dir = Path(self.mc_dir_var.get().strip() or str(default_minecraft_dir()))
        dest_dir = mc_dir / "installers"
        pack = self.pack

        def _task() -> None:
            try:
                jar_path, resolved_spec = download_loader_installer(
                    pack, dest_dir, on_log=lambda msg: self.ui_queue.put(("log", msg))
                )
                self.ui_queue.put(("loader_downloaded", jar_path, mc_dir, pack, resolved_spec))
            except Exception as exc:
                self.ui_queue.put(("error", str(exc)))

        self._append_log(f"Bắt đầu tải bộ cài {spec.kind} ({spec.version})...")
        threading.Thread(target=_task, daemon=True).start()

    def _selected_launcher(self) -> LauncherType:
        label = self.launcher_var.get()
        for lt in LauncherType:
            if lt.label_vi == label:
                return lt
        return LauncherType.AUTO

    def _create_profile(self) -> None:
        if not self._ensure_pack_loaded():
            return
        assert self.pack is not None
        mc_dir = Path(self.mc_dir_var.get().strip() or str(default_minecraft_dir()))
        try:
            result = create_or_update_launcher_profile(
                self.pack, mc_dir, launcher=self._selected_launcher()
            )
            files_str = "\n".join(str(p) for p in result.files_written)
            ram_info = f"\n- RAM khuyến nghị: {self.pack.recommended_ram_mb} MB" if self.pack.recommended_ram_mb else ""
            self._append_log(
                f"Đã tạo/cập nhật profile [{result.launcher.label_vi}] '{result.profile_name}' "
                f"({result.version_id}) -> {', '.join(p.name for p in result.files_written)}"
            )
            messagebox.showinfo(
                "Tạo Profile thành công",
                f"Launcher: {result.launcher.label_vi}\n"
                f"- Tên profile: {result.profile_name}\n"
                f"- Phiên bản: {result.version_id}{ram_info}\n\n"
                f"Đã ghi các file:\n{files_str}",
            )
        except Exception as exc:
            messagebox.showerror("Lỗi tạo Profile", str(exc))

    def _build_options(self) -> Optional[InstallOptions]:
        mc_dir_str = self.mc_dir_var.get().strip()
        if not mc_dir_str:
            messagebox.showwarning("Thiếu thư mục", "Vui lòng chọn thư mục .minecraft đích.")
            return None
        return InstallOptions(
            mc_dir=Path(mc_dir_str),
            include_mods=self.opt_mods.get(),
            include_resourcepacks=self.opt_resourcepacks.get(),
            include_shaderpacks=self.opt_shaderpacks.get(),
            include_other=self.opt_other.get(),
            extract_overrides=self.opt_overrides.get(),
            overwrite_overrides=self.opt_overwrite_overrides.get(),
            skip_existing=self.opt_skip_existing.get(),
            max_workers=max(1, min(12, self.opt_workers.get())),
            cf_api_key=self.cf_api_key_var.get().strip(),
        )

    def _set_running(self, running: bool) -> None:
        state = tk.DISABLED if running else tk.NORMAL
        self.btn_inspect.configure(state=state)
        self.btn_install.configure(state=state)
        self.btn_loader.configure(state=state)
        self.btn_profile.configure(state=state)
        self.btn_cancel.configure(state=tk.NORMAL if running else tk.DISABLED)

    def _update_manual_button(self) -> None:
        count = len(self.manual_files)
        self.btn_manual.configure(
            text=f"Mở link tải thủ công ({count})",
            state=tk.NORMAL if count > 0 else tk.DISABLED,
        )

    def _start_inspect(self) -> None:
        if not self._ensure_pack_loaded():
            return
        assert self.pack is not None
        if self.pack.pack_format == PackFormat.MODRINTH:
            self._append_log("Modpack Modrinth đã có sẵn đầy đủ thông tin, không cần phân tích thêm.")
            return

        self.cancel_event.clear()
        self._set_running(True)

        api_key = self.cf_api_key_var.get().strip()
        workers = max(1, min(12, self.opt_workers.get()))
        pack = self.pack

        def _task() -> None:
            try:
                resolve_modpack_metadata(
                    pack,
                    cf_api_key=api_key,
                    max_workers=workers,
                    cancel_event=self.cancel_event,
                    on_progress=lambda phase, d, t: self.ui_queue.put(("progress", phase, d, t)),
                    on_file_update=lambda idx, entry: self.ui_queue.put(("file", idx, entry)),
                    on_log=lambda msg: self.ui_queue.put(("log", msg)),
                )
                self.ui_queue.put(("inspect_done",))
            except Exception as exc:
                self.ui_queue.put(("error", str(exc)))

        self.worker_thread = threading.Thread(target=_task, daemon=True)
        self.worker_thread.start()

    def _start_install(self) -> None:
        if not self._ensure_pack_loaded():
            return
        options = self._build_options()
        if options is None:
            return
        assert self.pack is not None

        self.cancel_event.clear()
        self.manual_files = []
        self._update_manual_button()
        self._set_running(True)
        pack = self.pack

        def _task() -> None:
            try:
                summary = install_modpack(
                    pack,
                    options,
                    cancel_event=self.cancel_event,
                    on_progress=lambda phase, d, t: self.ui_queue.put(("progress", phase, d, t)),
                    on_file_update=lambda idx, entry: self.ui_queue.put(("file", idx, entry)),
                    on_log=lambda msg: self.ui_queue.put(("log", msg)),
                )
                self.ui_queue.put(("install_done", summary, options.mc_dir))
            except Exception as exc:
                self.ui_queue.put(("error", str(exc)))

        self.worker_thread = threading.Thread(target=_task, daemon=True)
        self.worker_thread.start()

    def _ensure_pack_loaded(self) -> bool:
        path = self.pack_path_var.get().strip()
        if not path:
            messagebox.showwarning("Chưa chọn file", "Vui lòng chọn file modpack (.zip hoặc .mrpack).")
            return False
        if self.pack is None or str(self.pack.archive_path) != path:
            self._load_pack(path)
        return self.pack is not None

    def _cancel_task(self) -> None:
        self.cancel_event.set()
        self._append_log("Đang dừng tác vụ...")
        self.btn_cancel.configure(state=tk.DISABLED)

    def _open_manual_links(self) -> None:
        if not self.manual_files:
            return
        mc_dir = Path(self.mc_dir_var.get().strip())
        lines = []
        for entry in self.manual_files:
            dest_dir = entry.target_path(mc_dir).parent
            lines.append(f"- {entry.display_name} -> đặt vào: {dest_dir}")
        msg = (
            f"Có {len(self.manual_files)} file cần tải thủ công (do tác giả CurseForge chặn tải tự động hoặc lỗi mạng).\n\n"
            + "\n".join(lines[:15])
            + ("\n..." if len(lines) > 15 else "")
            + "\n\nBạn có muốn mở các trang tải trong trình duyệt không?"
        )
        if messagebox.askyesno("Tải thủ công", msg):
            for entry in self.manual_files:
                if entry.manual_url:
                    webbrowser.open(entry.manual_url)

    def _append_log(self, msg: str) -> None:
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.insert(tk.END, msg + "\n")
        self.log_text.see(tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def _poll_queue(self) -> None:
        try:
            while True:
                item = self.ui_queue.get_nowait()
                kind = item[0]
                if kind == "progress":
                    _, phase, done, total = item
                    pct = int((done / total) * 100) if total > 0 else 100
                    self.progress_bar["maximum"] = max(total, 1)
                    self.progress_bar["value"] = done
                    self.progress_text_var.set(f"{phase}: {done}/{total} ({pct}%)")
                elif kind == "file":
                    _, idx, entry = item
                    item_id = self.tree_item_ids.get(idx)
                    if item_id:
                        self.tree.item(item_id, values=self._row_values(idx, entry))
                elif kind == "log":
                    self._append_log(item[1])
                elif kind == "loader_downloaded":
                    _, jar_path, mc_dir, pack, resolved_spec = item
                    if messagebox.askyesno(
                        "Đã tải Mod Loader",
                        f"Đã tải xong bộ cài:\n{jar_path}\n\nBạn có muốn chạy trình cài đặt ngay bây giờ không?",
                    ):
                        ok, msg = run_loader_installer(jar_path, mc_dir, pack, resolved_spec)
                        self._append_log(msg)
                        if ok:
                            messagebox.showinfo("Mod Loader", msg)
                        else:
                            messagebox.showwarning("Chạy Mod Loader", msg)
                elif kind == "inspect_done":
                    self._set_running(False)
                    self.progress_text_var.set("Đã phân tích xong danh sách!")
                    self._append_log("Phân tích hoàn tất. Bạn có thể lọc/chọn file và nhấn 'Tải & Cài đặt'.")
                elif kind == "install_done":
                    summary: DownloadSummary = item[1]
                    mc_dir: Path = item[2]
                    self._set_running(False)
                    self.manual_files = summary.manual_required
                    self._update_manual_button()
                    if summary.cancelled:
                        self.progress_text_var.set("Đã dừng theo yêu cầu")
                    else:
                        self.progress_text_var.set("Hoàn tất cài đặt modpack!")
                        loader_note = ""
                        if self.pack and (self.pack.mc_version or self.pack.mod_loaders):
                            loader_note = (
                                f"\n\nLưu ý: Hãy đảm bảo Launcher của bạn đang chạy đúng phiên bản "
                                f"Minecraft {self.pack.mc_version} ({', '.join(self.pack.mod_loaders)})."
                            )
                        manual_note = (
                            f"\n- Cần tải thủ công: {len(summary.manual_required)} file (nhấn nút 'Mở link tải thủ công')"
                            if summary.manual_required
                            else ""
                        )
                        messagebox.showinfo(
                            "Hoàn tất",
                            f"Đã cài đặt modpack vào:\n{mc_dir}\n\n"
                            f"- Tải mới thành công: {summary.downloaded}\n"
                            f"- Đã có sẵn (bỏ qua): {summary.skipped}\n"
                            f"- Overrides đã giải nén: {summary.overrides_extracted} (bỏ qua {summary.overrides_skipped})"
                            f"{manual_note}{loader_note}",
                        )
                elif kind == "error":
                    self._set_running(False)
                    self.progress_text_var.set("Có lỗi xảy ra")
                    self._append_log(f"[LỖI] {item[1]}")
                    messagebox.showerror("Lỗi", item[1])
        except queue.Empty:
            pass
        self.root.after(80, self._poll_queue)


def launch_gui(initial_pack: Optional[str] = None, initial_mc_dir: Optional[str] = None) -> None:
    if os.name == "nt":
        try:
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    root = tk.Tk()
    ModpackInstallerApp(root, initial_pack=initial_pack, initial_mc_dir=initial_mc_dir)
    root.mainloop()
