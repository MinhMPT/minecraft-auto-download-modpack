# Minecraft Modpack Downloader & Installer

Tiện ích gọn nhẹ bằng Python (GUI `tkinter` + CLI) giúp phân tích, tải và cài đặt **Mods**, **Resource Packs**, **Shader Packs**, **Data Packs**, và giải nén **Overrides** từ file modpack Minecraft nén (`.zip` CurseForge & `.mrpack` Modrinth) vào đúng cấu trúc thư mục `.minecraft` — tương tự cách **Prism Launcher** xử lý modpack.

---

## Tính năng nổi bật

- **Hỗ trợ chuẩn Modpack phổ biến**:
  - **CurseForge** (`.zip` chứa `manifest.json` + `overrides/`).
  - **Modrinth** (`.mrpack` chứa `modrinth.index.json` + `overrides/` / `client-overrides/`).
- **Tự động phân loại đúng chuẩn `.minecraft`**:
  - Mods → `.minecraft/mods/`
  - Resource Packs → `.minecraft/resourcepacks/`
  - Shader Packs → `.minecraft/shaderpacks/`
  - Data Packs → `.minecraft/datapacks/`
  - Worlds → `.minecraft/saves/`
  - Overrides → giải nén an toàn (chống zip-slip) vào `.minecraft/` (`config/`, `scripts/`, `resources/`, `options.txt`, ...).
- **Không cần CurseForge API Key**: Mặc định tra cứu qua `api.curse.tools` và CDN `edge.forgecdn.net` / `mediafilez.forgecdn.net` (vẫn hỗ trợ nhập CurseForge API Key chính thức).
- **Tải đa luồng, kiểm tra Hash & Resume**: Xác thực SHA512 / SHA1 / MD5, tự động bỏ qua file đã tải hợp lệ, hỗ trợ mở link tải thủ công với các mod bị tác giả chặn tải tự động.
- **Tải Mod Loader & Tạo Profile đa Launcher**:
  - Tự động tải bộ cài **Forge**, **NeoForge**, **Fabric**, **Quilt** đúng phiên bản.
  - Tạo/cập nhật profile (kèm mức RAM khuyến nghị `recommendedRam`) tương thích với:
    - **Minecraft Launcher chính thức / SKLauncher / HMCL / PCL2** (`launcher_profiles.json` & `launcher_profiles_microsoft_store.json`)
    - **TLauncher** (`TlauncherProfiles.json` + `launcher_profiles.json`)
    - **Prism Launcher / MultiMC** (`instance.cfg` + `mmc-pack.json`)
- **Tìm kiếm, chọn lọc từng file & Chế độ Server/LAN**:
  - Tìm kiếm theo tên/đường dẫn, lọc theo loại và trạng thái, bật/tắt chọn từng mod/shader riêng lẻ.
  - **Chế độ Server/LAN**: Tự động lọc bỏ resource packs, shader packs và các mod thuần client-side.
  - **Xuất danh sách Mod**: Xuất ra `.html`, `.txt`, hoặc `.csv` để chia sẻ cho bạn bè.

---

## Cài đặt & Sử dụng

### Cách 1: Tải file `.exe` sẵn có (Windows — không cần cài Python)
1. Tải file `MinecraftModpackInstaller.exe` tại mục **Releases** trên GitHub (hoặc tự build theo Cách 3).
2. Nhấp đúp `MinecraftModpackInstaller.exe` để mở giao diện.
3. Chọn file modpack (`.zip` hoặc `.mrpack`) và thư mục `.minecraft` đích.
4. Nhấn **Phân tích danh sách** (tùy chọn) → chọn/bỏ chọn các file mong muốn → nhấn **Tải & Cài đặt**.
5. *(Tùy chọn)* Nhấn **Tải Mod Loader** để tải Forge/Fabric/NeoForge/Quilt và **Tạo Profile** cho launcher bạn đang dùng.

### Cách 2: Cài đặt & chạy từ mã nguồn (Python 3.10+)

#### 1. Clone repository & cài thư viện
```bash
git clone <URL_REPO_CUA_BAN>
cd minecraft-auto-download-modpack
pip install -r requirements.txt
```
*(Tùy chọn)* Cài đặt dưới dạng package để dùng lệnh `modpack-installer` toàn hệ thống:
```bash
pip install -e .
```

#### 2. Chạy giao diện đồ họa (GUI)
```bash
python main.py
```
Hoặc mở sẵn một file modpack:
```bash
python main.py --pack "C:\Users\minht\Downloads\RLCraft Dregora v1.1.2b.zip"
```

#### 3. Chạy bằng dòng lệnh (CLI)
- **Phân tích danh sách & xuất file HTML**:
  ```bash
  python main.py --pack "path/to/modpack.zip" --inspect-only --export modlist.html
  ```
- **Tải & cài đặt đầy đủ, tải Mod Loader và tạo Profile**:
  ```bash
  python main.py --cli --pack "path/to/modpack.zip" --mc-dir "%APPDATA%\.minecraft" --download-loader --create-profile --launcher auto
  ```
  Giá trị `--launcher` hỗ trợ: `auto`, `minecraft`, `tlauncher`, `prism`.
- **Chế độ chuẩn bị cho Server / LAN**:
  ```bash
  python main.py --cli --pack "path/to/modpack.zip" --mc-dir "D:\MCServer" --server-mode
  ```

### Cách 3: Tự đóng gói thành file `.exe` vào thư mục `build/`
```bash
pip install pyinstaller
python -m PyInstaller --noconfirm --clean --onefile --windowed --name MinecraftModpackInstaller --paths src --distpath build --workpath build\work --specpath build main.py
```
File `.exe` đầu ra nằm tại `build\MinecraftModpackInstaller.exe` (thư mục `build/` đã được cấu hình trong `.gitignore` để không đẩy file nhị phân lên Git).

---

## Cấu trúc thư mục

```text
minecraft-auto-download-modpack/
├── main.py                        # Điểm khởi chạy nhanh (GUI / CLI)
├── pyproject.toml                 # Cấu hình đóng gói Python (src layout)
├── requirements.txt               # Thư viện phụ thuộc
├── README.md
├── .gitignore
├── src/
│   └── modpack_installer/
│       ├── __init__.py
│       ├── cli.py                 # Giao diện dòng lệnh (argparse)
│       ├── curseforge.py          # Tra cứu metadata CurseForge & CDN fallback
│       ├── downloader.py          # Tải đa luồng, verify hash & giải nén overrides
│       ├── exporter.py            # Lọc Server/LAN & xuất danh sách mod
│       ├── gui.py                 # Giao diện đồ họa desktop (tkinter/ttk)
│       ├── loader.py              # Tải Mod Loader & tạo profile đa Launcher
│       ├── models.py              # Data models
│       └── parser.py              # Đọc file .zip (CurseForge) & .mrpack (Modrinth)
└── tests/
    ├── test_downloader.py
    ├── test_exporter.py
    ├── test_loader_profiles.py
    └── test_parser.py
```

---

## Chạy kiểm thử (Unit Tests)

```bash
python -m unittest discover -s tests -v
```
