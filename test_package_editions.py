import hashlib
import json
import os
import re
import shutil
import subprocess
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
    def test_native_install_manifests_match_shipped_source_allowlist(self):
        sh=(p.ROOT/"install.sh").read_text(encoding="utf-8")
        native=set(re.search(r"^files='(.*)'$",sh,re.M).group(1).split())
        native.update(re.search(r"^assets='(.*)'$",sh,re.M).group(1).split())
        powershell=(p.ROOT/"install.ps1").read_text(encoding="utf-8")
        win=set(re.findall(r"'([^']+)'",re.search(r"^\$files=@\((.*)\)$",powershell,re.M).group(1)))
        win.update(re.findall(r"'([^']+)'",re.search(r"^\$assets=@\((.*)\)$",powershell,re.M).group(1)))
        self.assertEqual(native,set(p.NATIVE))
        self.assertEqual(win,set(p.NATIVE))

    def test_actual_native_stage_ignores_unlisted_checkout_artifacts(self):
        with tempfile.TemporaryDirectory() as root:
            base=Path(root).resolve()
            src=base/"source";src.mkdir()
            for name in p.NATIVE:
                target=src/name;target.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(p.ROOT/name,target)
            (src/"examples"/"private.token").write_text("synthetic secret")
            (src/"web"/"private-export.json").write_text("synthetic private export")
            dst=base/"staged"
            if os.name=="nt":
                shell=shutil.which("powershell.exe") or shutil.which("pwsh.exe")
                if not shell:self.skipTest("PowerShell unavailable")
                cmd=[shell,"-NoProfile","-NonInteractive","-ExecutionPolicy","Bypass","-File",str(src/"install.ps1"),"-Prefix",str(dst),"-CodeOnly","-Apply"]
            else:
                cmd=["sh",str(src/"install.sh"),"--prefix",str(dst),"--code-only","--apply"]
            proc=subprocess.run(cmd,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=60,env=dict(os.environ,PYTHONUTF8="1",PYTHONDONTWRITEBYTECODE="1"))
            self.assertEqual(proc.returncode,0,proc.stderr)
            actual={q.relative_to(dst).as_posix() for q in dst.rglob("*") if q.is_file()}
            self.assertEqual(actual,set(p.NATIVE))
            self.assertNotIn("synthetic secret",proc.stdout)
            self.assertNotIn("synthetic private export",proc.stdout)
            def rerun(args):
                return subprocess.run(args,capture_output=True,encoding="utf-8",errors="replace",timeout=30)
            self.assertNotEqual(rerun(cmd).returncode,0)  # existing destination never overwritten
            missing=src/"examples"/"ha.json"
            missing.unlink()
            other=base/"missing-source"
            second=[str(other) if a==str(dst) else a for a in cmd]
            self.assertNotEqual(rerun(second).returncode,0)
            self.assertFalse(other.exists())
            if os.name!="nt":
                missing.symlink_to(src/"examples"/"private.token")
                self.assertNotEqual(rerun(second).returncode,0)
                self.assertFalse(other.exists())

    def test_reject_linked_source(self):
        with tempfile.TemporaryDirectory() as root:
            base=Path(root).resolve();link=base/"x";original=base/"y";original.write_text("private")
            try:link.symlink_to(original)
            except OSError:self.skipTest("symlink unavailable")
            with self.assertRaises(ValueError):p.get_files(["x"],base)
if __name__=="__main__":unittest.main()
