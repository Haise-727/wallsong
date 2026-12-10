import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr

from wallsong.cli import main
from wallsong.fingerprint import fingerprint
from wallsong.store import Store

WALLFX = os.path.expanduser("~/Coding/Projects/ashura/dots/.config/quickshell/ashura/scripts/ashura/wallfx")


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return path


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.walls = os.path.join(self.tmp, "Wallpapers")
        self.music = os.path.join(self.tmp, "Music")
        self.paper = write(os.path.join(self.walls, "Arknights", "W.jpg"), b"picture one" * 1000)
        self.song = write(os.path.join(self.music, "Wallpaper music", "Lunatic.m4a"), b"song")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def store(self):
        return Store(self.walls)


class FingerprintTests(Base):
    @unittest.skipUnless(os.path.exists(WALLFX), "Ashura's wallfx not on this machine")
    def test_matches_ashura_wallfx_key(self):
        loader = importlib.machinery.SourceFileLoader("wallfx", WALLFX)
        spec = importlib.util.spec_from_loader("wallfx", loader)
        wallfx = importlib.util.module_from_spec(spec)
        loader.exec_module(wallfx)
        small = self.paper
        big = write(os.path.join(self.tmp, "big.bin"), os.urandom(5 << 20))
        for f in (small, big):
            self.assertEqual(fingerprint(f), wallfx._key(f))


class StoreTests(Base):
    def test_link_and_resolve_store_relative_paths(self):
        s = self.store()
        s.link(self.paper, self.song)
        s.save()
        self.assertTrue(os.path.exists(os.path.join(self.walls, ".wallsong", "links.json")))
        out = Store(self.walls).resolve(self.paper)
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["title"], "Lunatic")
        rec = next(iter(Store(self.walls).papers.values()))
        self.assertEqual(rec["path"], os.path.join("Arknights", "W.jpg"))

    def test_missing_music_file(self):
        s = self.store()
        s.link(self.paper, self.song)
        os.remove(self.song)
        out = s.resolve(self.paper)
        self.assertEqual(out["status"], "missing")
        self.assertIn("not found", out["reason"])

    def test_url_music(self):
        s = self.store()
        s.link(self.paper, "https://www.youtube.com/watch?v=abc")
        self.assertEqual(s.resolve(self.paper)["status"], "ok")

    def test_unlinked_is_none(self):
        self.assertEqual(self.store().resolve(self.paper)["status"], "none")

    def test_moved_wallpaper_keeps_link(self):
        s = self.store()
        s.link(self.paper, self.song)
        s.save()
        new = os.path.join(self.walls, "Other", "W renamed.jpg")
        os.makedirs(os.path.dirname(new))
        os.rename(self.paper, new)
        s = self.store()
        out = s.resolve(new)
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["found_by"], "moved")
        s.save()
        self.assertEqual(next(iter(self.store().papers.values()))["path"], os.path.join("Other", "W renamed.jpg"))

    def test_regraded_in_place_is_rekeyed_and_old_key_removed(self):
        s = self.store()
        s.link(self.paper, self.song)
        old = next(iter(s.papers))
        write(self.paper, b"regraded picture" * 1000)
        out = s.resolve(self.paper)
        self.assertEqual(out["found_by"], "path")
        self.assertNotIn(old, s.papers)
        self.assertEqual(len(s.papers), 1)

    def test_edited_and_moved_found_by_name(self):
        s = self.store()
        s.link(self.paper, self.song)
        os.remove(self.paper)
        new = write(os.path.join(self.walls, "Elsewhere", "W.jpg"), b"edited" * 100)
        out = s.resolve(new)
        self.assertEqual(out["found_by"], "name")
        self.assertEqual(len(s.papers), 1)

    def test_folder_rule(self):
        s = self.store()
        s.data["folders"]["Arknights"] = {"music": {"kind": "url", "url": "https://x"}}
        out = s.resolve(self.paper)
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["source"], "folder")

    def test_scan_moves_rekeys_and_drops(self):
        s = self.store()
        other = write(os.path.join(self.walls, "Arknights", "gone.jpg"), b"gone")
        third = write(os.path.join(self.walls, "Arknights", "graded.jpg"), b"before")
        for p in (self.paper, other, third):
            s.link(p, self.song)
        s.save()
        os.remove(other)                                       # deleted
        os.rename(self.paper, os.path.join(self.walls, "W.jpg"))  # moved
        write(third, b"after the regrade")                     # edited in place
        s = self.store()
        report = s.scan()
        self.assertEqual(report["moved"], 1)
        self.assertEqual(report["rekeyed"], 1)
        self.assertEqual(report["dropped"], [os.path.join("Arknights", "gone.jpg")])
        self.assertEqual(len(s.papers), 2)

    def test_store_skips_its_own_folder_and_low_res(self):
        write(os.path.join(self.walls, "low res", "W.jpg"), b"original")
        s = self.store()
        s.link(self.paper, self.song)
        self.assertEqual(s.scan()["dropped"], [])


class CliTests(Base):
    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        code = 0
        with redirect_stdout(out), redirect_stderr(err):
            try:
                main(["--wallpapers", self.walls, *args])
            except SystemExit as e:
                code = e.code if isinstance(e.code, int) else 1
        return code, out.getvalue(), err.getvalue()

    def test_exit_codes(self):
        self.assertEqual(self.run_cli("resolve", self.paper)[0], 1)
        self.assertEqual(self.run_cli("link", self.paper, self.song)[0], 0)
        code, out, _ = self.run_cli("resolve", "--json", self.paper)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["status"], "ok")
        os.remove(self.song)
        self.assertEqual(self.run_cli("resolve", self.paper)[0], 2)
        self.assertIn("(!)", self.run_cli("list")[1])
        self.assertEqual(self.run_cli("unlink", self.paper)[0], 0)
        self.assertEqual(self.run_cli("resolve", self.paper)[0], 1)


if __name__ == "__main__":
    unittest.main()
