import hashlib
import json
import tempfile
import unittest
from pathlib import Path
import zipfile
import package_editions as p

class PackageTests(unittest.TestCase):
    def test_two_archives_deterministic_no_private_files(self):
        with tempfile.TemporaryDirectory() as root:
            base=Path(root).resolve()
            fixture=base/"source"; fixture.mkdir()
            for path in set(p.CONTAINER):
                f=fixture/path;f.parent.mkdir(parents=True,exist_ok=True);f.write_text(path,encoding="utf-8")
            (fixture/"secret.token").write_text("not public")
            (fixture/"config").mkdir()
            (fixture/"config"/"config.json").write_text("not public")
            a=p.build(base/"one",fixture);b=p.build(base/"two",fixture)
            self.assertEqual(a,b)
            self.assertEqual(len(a["archives"]),2)
            for name, info in a["archives"].items():
                z=base/"one"/name
                self.assertEqual(hashlib.sha256(z.read_bytes()).hexdigest(),info["sha256"])
                with zipfile.ZipFile(z) as archive:
                    paths=[x.split("/",1)[1] for x in archive.namelist()]
                    self.assertNotIn("secret.token",paths)
                    self.assertFalse(any(k.startswith("config/") for k in paths))
                    self.assertEqual(set(paths),set(p.CONTAINER if "container-source" in name else p.NATIVE))
            with self.assertRaises(ValueError):p.build(base/"one",fixture)
    def test_reject_linked_source(self):
        with tempfile.TemporaryDirectory() as root:
            base=Path(root).resolve();link=base/"x";original=base/"y";original.write_text("private")
            try:link.symlink_to(original)
            except OSError:self.skipTest("symlink unavailable")
            with self.assertRaises(ValueError):p.get_files(["x"],base)
if __name__=="__main__":unittest.main()
