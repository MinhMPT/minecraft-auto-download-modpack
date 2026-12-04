import json
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from modpack_installer.models import AssetCategory, PackFormat
from modpack_installer.parser import is_safe_rel_path, parse_modpack


class TestParser(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test_parser_"))

    def tearDown(self) -> None:
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_is_safe_rel_path(self) -> None:
        self.assertTrue(is_safe_rel_path("mods/jei.jar"))
        self.assertTrue(is_safe_rel_path("config/sub/test.cfg"))
        self.assertFalse(is_safe_rel_path("../evil.jar"))
        self.assertFalse(is_safe_rel_path("mods/../../evil.jar"))

    def test_parse_curseforge_zip(self) -> None:
        pack_path = self.tmp / "cf_pack.zip"
        manifest = {
            "minecraft": {
                "version": "1.12.2",
                "modLoaders": [{"id": "forge-14.23.5.2860", "primary": True}],
                "recommendedRam": 6400,
            },
            "name": "RLCraft Dregora",
            "version": "1.1.2b",
            "author": "Shivaxi",
            "overrides": "overrides",
            "files": [
                {"projectID": 688489, "fileID": 7144957, "required": True},
                {"projectID": 123456, "fileID": 789012, "required": False},
            ],
        }
        with zipfile.ZipFile(pack_path, "w") as zf:
            zf.writestr("manifest.json", json.dumps(manifest))
            zf.writestr("overrides/config/test.cfg", "a=1")
            zf.writestr("overrides/shaderpacks/comp.zip", "dummy")
            zf.writestr("overrides/../escape.txt", "bad")

        info = parse_modpack(pack_path)
        self.assertEqual(info.pack_format, PackFormat.CURSEFORGE)
        self.assertEqual(info.name, "RLCraft Dregora")
        self.assertEqual(info.mc_version, "1.12.2")
        self.assertEqual(info.mod_loaders, ["forge-14.23.5.2860"])
        self.assertEqual(info.recommended_ram_mb, 6400)
        self.assertEqual(len(info.files), 2)
        self.assertTrue(info.files[0].required)
        self.assertFalse(info.files[1].required)
        self.assertEqual(info.overrides_file_count, 2)  # traversal entry excluded

    def test_parse_modrinth_mrpack(self) -> None:
        pack_path = self.tmp / "mr_pack.mrpack"
        index = {
            "formatVersion": 1,
            "name": "Fabric Pack",
            "versionId": "2.0.0",
            "dependencies": {"minecraft": "1.20.1", "fabric-loader": "0.15.11"},
            "files": [
                {
                    "path": "mods/sodium.jar",
                    "hashes": {"sha1": "abc123"},
                    "env": {"client": "required", "server": "unsupported"},
                    "downloads": ["https://cdn.modrinth.com/sodium.jar"],
                    "fileSize": 1024,
                },
                {
                    "path": "resourcepacks/faithful.zip",
                    "hashes": {},
                    "env": {"client": "optional", "server": "unsupported"},
                    "downloads": ["https://cdn.modrinth.com/faithful.zip"],
                    "fileSize": 2048,
                },
                {
                    "path": "mods/server_only.jar",
                    "hashes": {},
                    "env": {"client": "unsupported", "server": "required"},
                    "downloads": ["https://cdn.modrinth.com/srv.jar"],
                    "fileSize": 512,
                },
            ],
        }
        with zipfile.ZipFile(pack_path, "w") as zf:
            zf.writestr("modrinth.index.json", json.dumps(index))
            zf.writestr("overrides/options.txt", "fov:70")
            zf.writestr("client-overrides/config/client.cfg", "x=1")

        info = parse_modpack(pack_path)
        self.assertEqual(info.pack_format, PackFormat.MODRINTH)
        self.assertEqual(info.mc_version, "1.20.1")
        self.assertEqual(info.mod_loaders, ["fabric-loader-0.15.11"])
        self.assertEqual(len(info.files), 2)  # client=unsupported filtered out
        self.assertEqual(info.files[0].category, AssetCategory.MOD)
        self.assertFalse(info.files[0].server_supported)
        self.assertEqual(info.files[1].category, AssetCategory.RESOURCE_PACK)
        self.assertFalse(info.files[1].required)
        self.assertEqual(info.overrides_file_count, 2)

    def test_invalid_archive_raises(self) -> None:
        bad_zip = self.tmp / "invalid.zip"
        with zipfile.ZipFile(bad_zip, "w") as zf:
            zf.writestr("random.txt", "hello")
        with self.assertRaises(ValueError):
            parse_modpack(bad_zip)


if __name__ == "__main__":
    unittest.main()
