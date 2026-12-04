import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from modpack_installer.exporter import apply_server_lan_filter, export_modlist, is_likely_client_only
from modpack_installer.models import AssetCategory, ModpackFile, ModpackInfo, PackFormat


class TestExporter(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test_exporter_"))
        self.pack = ModpackInfo(
            archive_path=self.tmp / "p.zip",
            pack_format=PackFormat.CURSEFORGE,
            name="TestPack",
            version="1.0",
            mc_version="1.20.1",
            mod_loaders=["fabric-loader-0.15.11"],
            files=[
                ModpackFile(
                    rel_path="mods/lithium.jar",
                    category=AssetCategory.MOD,
                    file_name="lithium.jar",
                    display_name="Lithium",
                    manual_url="https://modrinth.com/mod/lithium",
                    resolved=True,
                ),
                ModpackFile(
                    rel_path="mods/iris.jar",
                    category=AssetCategory.MOD,
                    file_name="iris.jar",
                    display_name="Iris Shaders",
                    server_supported=False,
                    resolved=True,
                ),
                ModpackFile(
                    rel_path="shaderpacks/bsl.zip",
                    category=AssetCategory.SHADER_PACK,
                    file_name="bsl.zip",
                    display_name="BSL Shaders",
                    resolved=True,
                ),
            ],
        )

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_client_only_detection_and_server_filter(self) -> None:
        self.assertFalse(is_likely_client_only(self.pack.files[0])[0])
        self.assertTrue(is_likely_client_only(self.pack.files[1])[0])
        self.assertTrue(is_likely_client_only(self.pack.files[2])[0])

        deselected = apply_server_lan_filter(self.pack)
        self.assertEqual(len(deselected), 2)
        self.assertTrue(self.pack.files[0].selected)
        self.assertFalse(self.pack.files[1].selected)
        self.assertFalse(self.pack.files[2].selected)

    def test_export_formats(self) -> None:
        html_path = export_modlist(self.pack, self.tmp / "out.html")
        txt_path = export_modlist(self.pack, self.tmp / "out.txt")
        csv_path = export_modlist(self.pack, self.tmp / "out.csv")

        self.assertIn("Lithium", html_path.read_text(encoding="utf-8"))
        self.assertIn("https://modrinth.com/mod/lithium", txt_path.read_text(encoding="utf-8"))
        self.assertIn("BSL Shaders", csv_path.read_text(encoding="utf-8-sig"))


if __name__ == "__main__":
    unittest.main()
