import configparser
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from modpack_installer.loader import (
    LauncherType,
    create_or_update_launcher_profile,
    detect_launcher_type,
    parse_loader_spec,
)
from modpack_installer.models import ModpackInfo, PackFormat


class TestLoaderProfiles(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test_profiles_"))
        self.pack = ModpackInfo(
            archive_path=self.tmp / "pack.zip",
            pack_format=PackFormat.CURSEFORGE,
            name="RLCraft Dregora",
            version="1.1.2b",
            mc_version="1.12.2",
            mod_loaders=["forge-14.23.5.2860"],
            recommended_ram_mb=6400,
        )

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_parse_loader_spec(self) -> None:
        self.assertEqual(parse_loader_spec(["forge-14.23.5.2860"]).kind, "forge")
        self.assertEqual(parse_loader_spec(["neoforge-21.1.77"]).kind, "neoforge")
        self.assertEqual(parse_loader_spec(["fabric-loader-0.15.11"]).kind, "fabric")
        self.assertEqual(parse_loader_spec(["quilt-loader-0.25.0"]).kind, "quilt")
        self.assertIsNone(parse_loader_spec([]))

    def test_official_minecraft_launcher_profile_and_backup(self) -> None:
        mc_dir = self.tmp / ".minecraft"
        mc_dir.mkdir()
        existing = mc_dir / "launcher_profiles.json"
        existing.write_text(json.dumps({"profiles": {"old": {"name": "Old"}}, "version": 3}), encoding="utf-8")

        res = create_or_update_launcher_profile(self.pack, mc_dir, launcher=LauncherType.MINECRAFT)
        self.assertEqual(res.launcher, LauncherType.MINECRAFT)
        self.assertTrue((mc_dir / "launcher_profiles.json.bak").is_file())

        data = json.loads(existing.read_text(encoding="utf-8"))
        self.assertIn("old", data["profiles"])
        names = [p["name"] for p in data["profiles"].values()]
        self.assertIn("RLCraft Dregora (1.12.2)", names)

    def test_tlauncher_profile_auto_detect_and_write(self) -> None:
        mc_dir = self.tmp / "tlauncher" / ".minecraft"
        mc_dir.mkdir(parents=True)
        (mc_dir / "TlauncherProfiles.json").write_text(
            json.dumps({"profiles": {}, "selectedProfile": ""}), encoding="utf-8"
        )

        self.assertEqual(detect_launcher_type(mc_dir), LauncherType.TLAUNCHER)
        res = create_or_update_launcher_profile(self.pack, mc_dir, launcher=LauncherType.AUTO)
        self.assertEqual(res.launcher, LauncherType.TLAUNCHER)
        self.assertTrue((mc_dir / "launcher_profiles.json").is_file())
        self.assertTrue((mc_dir / "TlauncherProfiles.json").is_file())

        tl_data = json.loads((mc_dir / "TlauncherProfiles.json").read_text(encoding="utf-8"))
        self.assertEqual(tl_data["selectedProfile"], "RLCraft Dregora (1.12.2)")

    def test_prism_launcher_instance_files(self) -> None:
        instance_dir = self.tmp / "PrismLauncher" / "instances" / "RLCraft"
        mc_dir = instance_dir / "minecraft"
        mc_dir.mkdir(parents=True)

        self.assertEqual(detect_launcher_type(mc_dir), LauncherType.PRISM)
        res = create_or_update_launcher_profile(self.pack, mc_dir, launcher=LauncherType.AUTO)
        self.assertEqual(res.launcher, LauncherType.PRISM)

        cfg_path = instance_dir / "instance.cfg"
        mmc_path = instance_dir / "mmc-pack.json"
        self.assertTrue(cfg_path.is_file())
        self.assertTrue(mmc_path.is_file())

        cfg = configparser.RawConfigParser()
        cfg.read(cfg_path, encoding="utf-8")
        self.assertEqual(cfg.get("General", "MaxMemAlloc"), "6400")
        self.assertEqual(cfg.get("General", "name"), "RLCraft Dregora (1.12.2)")

        mmc = json.loads(mmc_path.read_text(encoding="utf-8"))
        uids = {c["uid"]: c["version"] for c in mmc["components"]}
        self.assertEqual(uids.get("net.minecraft"), "1.12.2")
        self.assertEqual(uids.get("net.minecraftforge"), "14.23.5.2860")


if __name__ == "__main__":
    unittest.main()
