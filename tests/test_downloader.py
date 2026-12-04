import hashlib
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from modpack_installer.downloader import _matches_existing, extract_overrides, install_modpack
from modpack_installer.models import AssetCategory, InstallOptions, ModpackFile, ModpackInfo, PackFormat


class TestDownloader(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test_downloader_"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_matches_existing_sha1(self) -> None:
        f = self.tmp / "mod.jar"
        content = b"minecraft-mod-binary"
        f.write_bytes(content)
        sha1 = hashlib.sha1(content).hexdigest()

        entry = ModpackFile(rel_path="mods/mod.jar", sha1=sha1, file_size=len(content), resolved=True)
        self.assertTrue(_matches_existing(f, entry))

        bad_entry = ModpackFile(rel_path="mods/mod.jar", sha1="0" * 40, file_size=len(content), resolved=True)
        self.assertFalse(_matches_existing(f, bad_entry))

    def test_extract_overrides_and_skip_existing(self) -> None:
        pack_path = self.tmp / "pack.zip"
        with zipfile.ZipFile(pack_path, "w") as zf:
            zf.writestr("overrides/config/test.cfg", "new=1")
            zf.writestr("overrides/shaderpacks/s.zip", "shader")

        mc_dir = self.tmp / ".minecraft"
        (mc_dir / "config").mkdir(parents=True)
        (mc_dir / "config" / "test.cfg").write_text("old=1", encoding="utf-8")

        pack = ModpackInfo(
            archive_path=pack_path,
            pack_format=PackFormat.CURSEFORGE,
            name="Test",
            overrides_dirs=["overrides"],
        )

        # Without overwrite, existing config/test.cfg is skipped, shaderpacks/s.zip extracted
        opts = InstallOptions(mc_dir=mc_dir, overwrite_overrides=False)
        ext, skip = extract_overrides(pack, opts)
        self.assertEqual((ext, skip), (1, 1))
        self.assertEqual((mc_dir / "config" / "test.cfg").read_text(encoding="utf-8"), "old=1")

        # With overwrite=True and include_shaderpacks=False
        opts2 = InstallOptions(mc_dir=mc_dir, overwrite_overrides=True, include_shaderpacks=False)
        ext2, skip2 = extract_overrides(pack, opts2)
        self.assertEqual((ext2, skip2), (1, 0))
        self.assertEqual((mc_dir / "config" / "test.cfg").read_text(encoding="utf-8"), "new=1")

    def test_install_modpack_skips_unselected(self) -> None:
        pack_path = self.tmp / "empty.zip"
        with zipfile.ZipFile(pack_path, "w") as zf:
            zf.writestr("overrides/options.txt", "fov:80")

        mc_dir = self.tmp / ".minecraft"
        pack = ModpackInfo(
            archive_path=pack_path,
            pack_format=PackFormat.MODRINTH,
            name="Test",
            overrides_dirs=["overrides"],
            files=[
                ModpackFile(
                    rel_path="mods/skipped.jar",
                    category=AssetCategory.MOD,
                    file_name="skipped.jar",
                    display_name="Skipped",
                    selected=False,
                    resolved=True,
                )
            ],
        )
        summary = install_modpack(pack, InstallOptions(mc_dir=mc_dir))
        self.assertEqual(summary.total_remote, 0)
        self.assertEqual(summary.overrides_extracted, 1)
        self.assertEqual(pack.files[0].status, "Đã bỏ chọn")


if __name__ == "__main__":
    unittest.main()
