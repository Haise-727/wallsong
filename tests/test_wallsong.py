import io
import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr

from wallsong import helptext, media
from wallsong.cli import main
from wallsong.fingerprint import fingerprint
from wallsong.store import Store

HAVE_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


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

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        code = 0
        with redirect_stdout(out), redirect_stderr(err):
            try:
                main(["--wallpapers", self.walls, *args])
            except SystemExit as e:
                code = e.code if isinstance(e.code, int) else 1
        return code, out.getvalue(), err.getvalue()


class FingerprintTests(Base):
    def test_known_values(self):
        # Pinned so the format never drifts: other tools key their caches the same way
        # (Ashura's wallfx gave these exact values when they were pinned).
        self.assertEqual(fingerprint(self.paper), "984fdc7a202a5c1b")
        big = write(os.path.join(self.tmp, "big.bin"), bytes(range(256)) * (5 * 4096))
        self.assertEqual(fingerprint(big), "0ccb8ad5a5e91bac")


class StoreTests(Base):
    def test_gain_is_capped_by_the_peak(self):
        from wallsong.store import gain_for
        self.assertIsNone(gain_for({}))
        self.assertEqual(gain_for({"lufs": -8.0, "peak": 0.0}), -10.0)    # loud: down to -18
        self.assertEqual(gain_for({"lufs": -34.5, "peak": -19.2}), 16.5)  # quiet: up, room left
        self.assertEqual(gain_for({"lufs": -30.0, "peak": -3.0}), 2.0)    # the peak limits it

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

    def test_link_several_papers_and_a_folder_rule(self):
        two = write(os.path.join(self.walls, "Arknights", "Two.jpg"), b"two" * 500)
        plain = write(os.path.join(self.walls, "Arknights", "Event", "Three.jpg"), b"three" * 500)
        self.assertEqual(self.run_cli("link", self.paper, two, self.song, "--start", "4")[0], 0)
        self.assertEqual(len(self.store().papers), 2)
        self.assertEqual(self.store().resolve(two)["start"], 4.0)
        folder = os.path.join(self.walls, "Arknights")
        self.assertEqual(self.run_cli("link", folder, "https://example.com/a", "--title", "A")[0], 0)
        out = self.store().resolve(plain)                     # no record: the folder rule
        self.assertEqual((out["source"], out["title"]), ("folder", "A"))
        self.assertIn("Arknights/ (folder)", self.run_cli("list")[1])
        self.assertEqual(self.run_cli("unlink", folder)[0], 0)
        self.assertEqual(self.store().resolve(plain)["status"], "none")

    def test_a_rule_for_the_whole_collection(self):
        top = write(os.path.join(self.walls, "Top.jpg"), b"top" * 500)
        self.assertEqual(self.run_cli("link", self.walls, "https://example.com/all", "--title", "All")[0], 0)
        self.assertEqual(self.store().data["folders"].keys(), {"."})
        for paper in (top, self.paper):                       # top level and in a folder
            out = self.store().resolve(paper)
            self.assertEqual((out["source"], out["title"]), ("folder", "All"))
        self.assertIn("every wallpaper  ->  All", self.run_cli("list")[1])
        self.assertEqual(self.run_cli("unlink", self.walls)[0], 0)
        self.assertEqual(self.store().resolve(top)["status"], "none")

    def test_resolve_says_when_the_wallpaper_is_not_there(self):
        code, out, err = self.run_cli("resolve", os.path.join(self.walls, "nope.jpg"))
        self.assertEqual((code, out), (1, ""))
        self.assertIn("wallpaper not found", err)

    def test_folder_rule_outside_the_collection_is_refused(self):
        code, _, err = self.run_cli("link", self.music, self.song)
        self.assertEqual(code, 1)

    def test_help(self):
        code, out, _ = self.run_cli()
        self.assertEqual(code, 0)
        for name in helptext.COMMANDS:
            self.assertIn(f"\n  {name}", out)                 # every command is listed
        self.assertTrue(all(len(line) <= 80 for line in out.splitlines()))
        self.assertEqual(self.run_cli("help")[1], out)
        self.assertEqual(self.run_cli("-h")[1], out)
        self.assertIn("examples:", self.run_cli("help", "extract")[1])
        self.assertIn("examples:", self.run_cli("-h", "extract")[1])
        self.assertIn('"status"', self.run_cli("help", "json")[1])
        self.assertEqual(self.run_cli("help", "nothing")[0], 1)


class DownloadTests(Base):
    """yt-dlp is replaced by a stand-in that writes a file and prints what the real one does."""

    def setUp(self):
        super().setUp()
        bindir = os.path.join(self.tmp, "bin")
        os.makedirs(bindir)
        fake = os.path.join(bindir, "yt-dlp")
        with open(fake, "w") as f:
            f.write("""#!/bin/sh
# Stand-in for yt-dlp: find -o TEMPLATE, write "<dir>/Song Title.opus", print title<TAB>path.
while [ $# -gt 0 ]; do [ "$1" = "-o" ] && out="$2"; shift; done
dir=$(dirname "$out"); mkdir -p "$dir"; printf audio > "$dir/Song Title.opus"
printf 'Song Title\t%s\n' "$dir/Song Title.opus"
""")
        os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
        self.old_path = os.environ["PATH"]
        os.environ["PATH"] = bindir + os.pathsep + self.old_path

    def tearDown(self):
        os.environ["PATH"] = self.old_path
        super().tearDown()

    def test_download_replaces_every_use_of_the_url(self):
        two = write(os.path.join(self.walls, "Arknights", "Two.jpg"), b"two" * 500)
        url = "https://example.com/watch?v=1"
        self.run_cli("link", self.paper, two, url)
        code, out, err = self.run_cli("--music", self.music, "download")
        self.assertEqual(code, 0, err)
        self.assertIn("(2 links)", out)
        res = self.store().resolve(two)
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["music"]["source"], url)
        self.assertTrue(os.path.isfile(os.path.join(self.music, "Wallpaper music", "Arknights", "Song Title.opus")))
        self.assertIn("nothing to download", self.run_cli("download")[1])

    def test_link_with_download(self):
        code, _, err = self.run_cli("--music", self.music, "link", self.paper, "https://x/y", "--download")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.store().resolve(self.paper)["music"]["kind"], "file")


@unittest.skipUnless(HAVE_FFMPEG, "ffmpeg and ffprobe are needed")
class ExtractTests(Base):
    def video(self, rel, audio):
        """A one second test video: audio is "tone", "silence" or None.

        Each video gets its own frame rate: identical pictures would share a fingerprint
        once their sound is gone, and so share a link.
        """
        path = os.path.join(self.walls, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.rate = getattr(self, "rate", 9) + 1
        cmd = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc=size=64x36:rate={self.rate}:duration=1"]
        if audio:
            src = "sine=frequency=440:duration=1" if audio == "tone" else "anullsrc=r=44100:cl=mono"
            cmd += ["-f", "lavfi", "-i", src, "-shortest", "-c:a", "aac"]
        subprocess.run(cmd + ["-c:v", "libx264", "-pix_fmt", "yuv420p", path], check=True)
        return path

    def test_extract_tone_silence_and_none(self):
        tone = self.video("Live/Arknights/Lunatic.mp4", "tone")
        quiet = self.video("Live/Arknights/Quiet.mp4", "silence")
        mute = self.video("Live/Arknights/Mute.mp4", None)
        before = os.path.getsize(mute)
        self.assertIn("would copy", self.run_cli("--music", self.music, "extract", "--dry-run", tone)[1])
        self.assertIsNotNone(media.audio_codec(tone))           # dry run changed nothing

        backups = os.path.join(self.tmp, "originals")
        code, out, err = self.run_cli("--music", self.music, "extract", "--backup", backups, tone, quiet, mute)
        self.assertEqual(code, 0, err)
        song = os.path.join(self.music, "Wallpaper music", "Arknights", "Lunatic.m4a")
        self.assertTrue(os.path.isfile(song))
        for v in (tone, quiet, mute):
            self.assertIsNone(media.audio_codec(v))
        self.assertEqual(os.path.getsize(mute), before)         # left alone
        originals = os.path.join(backups, "Live", "Arknights")
        self.assertEqual(sorted(os.listdir(originals)), ["Lunatic.mp4", "Quiet.mp4"])
        res = self.store().resolve(tone)                        # linked to the stripped video
        self.assertEqual((res["status"], res.get("found_by")), ("ok", None))
        self.assertEqual(self.store().resolve(quiet)["status"], "none")
        self.assertEqual(self.store().scan()["dropped"], [])

    def test_default_backup_is_outside_the_collection(self):
        tone = self.video("Live/Other/Song.mp4", "tone")
        os.environ["XDG_DATA_HOME"] = os.path.join(self.tmp, "data")
        try:
            import importlib, wallsong.cli as cli
            importlib.reload(cli)                       # ORIGINALS reads XDG_DATA_HOME on import
            with redirect_stdout(io.StringIO()):
                cli.main(["--wallpapers", self.walls, "--music", self.music, "extract", tone])
        finally:
            del os.environ["XDG_DATA_HOME"]
            importlib.reload(cli)
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "data", "wallsong", "originals", "Live", "Other", "Song.mp4")))

    def test_songs_are_measured_and_levelled(self):
        tone = self.video("Live/Other/Song.mp4", "tone")
        self.run_cli("--music", self.music, "extract", "--backup", os.path.join(self.tmp, "o"), tone)
        res = self.store().resolve(tone)
        self.assertIn("gain", res)                     # measured by extract
        rec = next(iter(self.store().papers.values()))
        # ffmpeg's test sine is quiet (1/8 amplitude): lifted to -18 LUFS, never past -1 dB
        self.assertAlmostEqual(res["gain"], round(min(-18.0 - rec["lufs"], -1.0 - rec["peak"]), 1))
        self.assertLessEqual(res["gain"], -1.0 - rec["peak"])
        # level measures links made without a measurement
        s = self.store()
        for r in s.papers.values():
            r.pop("lufs"); r.pop("peak")
        s.dirty = True
        s.save()
        self.assertNotIn("gain", self.store().resolve(tone))
        code, out, _ = self.run_cli("level")
        self.assertIn("LUFS", out)
        self.assertIn("gain", self.store().resolve(tone))
        self.assertIn("nothing to measure", self.run_cli("level")[1])

    def test_keep_audio(self):
        tone = self.video("Live/Other/Song.mp4", "tone")
        self.run_cli("--music", self.music, "extract", "--keep-audio", tone)
        self.assertIsNotNone(media.audio_codec(tone))
        self.assertEqual(self.store().resolve(tone)["status"], "ok")
        self.assertFalse(os.path.exists(os.path.join(self.walls, ".wallsong", "originals")))


class ReadmeTests(unittest.TestCase):
    def test_readme_matches_the_help(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        r = subprocess.run(["python3", os.path.join(root, "tools", "readme.py"), "--check"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
