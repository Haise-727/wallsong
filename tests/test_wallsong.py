import io
import json
import os
import shutil
import stat
import subprocess
import tempfile
import time
import unittest
from unittest import mock
from contextlib import redirect_stdout, redirect_stderr

from wallsong import completion, helptext, media, player, spotify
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
                main(["--wallpapers", self.walls, "--music", self.music, *args])
            except SystemExit as e:
                code = e.code if isinstance(e.code, int) else 1
                if isinstance(e.code, str):             # sys.exit("message") prints it
                    err.write(e.code + "\n")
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


class SameNameTests(Base):
    """Edited and moved wallpapers that share a file name with others."""

    def link_at(self, rel, data, song):
        p = write(os.path.join(self.walls, rel), data)
        self.run_cli("link", p, song)
        return p

    def test_resolve_prefers_the_folder_of_the_same_name(self):
        other = write(os.path.join(self.music, "Other.m4a"), b"other")
        g = self.link_at("Live/Genshin/cover.jpg", b"genshin" * 500, self.song)
        a = self.link_at("Live/Arknights/cover.jpg", b"arknights" * 500, other)
        os.remove(g); os.remove(a)
        moved = write(os.path.join(self.walls, "Games", "Genshin", "cover.jpg"), b"genshin, edited" * 500)
        res = self.store().resolve(moved)
        self.assertEqual((res["status"], res["found_by"]), ("ok", "name"))
        self.assertEqual(os.path.basename(res["music"]["path"]), "Lunatic.m4a")

    def test_resolve_never_guesses(self):
        other = write(os.path.join(self.music, "Other.m4a"), b"other")
        linked = [self.link_at(f"Live/{folder}/cover.jpg", folder.encode() * 500, song)
                  for folder, song in (("Genshin", self.song), ("Arknights", other))]
        for p in linked:                                    # both move away at once
            os.remove(p)
        elsewhere = write(os.path.join(self.walls, "Misc", "cover.jpg"), b"new" * 500)
        self.assertEqual(self.store().resolve(elsewhere)["status"], "none")

    def test_scan_keeps_a_link_it_cannot_place(self):
        g = self.link_at("Live/Genshin/cover.jpg", b"genshin" * 500, self.song)
        os.remove(g)
        write(os.path.join(self.walls, "A", "cover.jpg"), b"one" * 500)
        write(os.path.join(self.walls, "B", "cover.jpg"), b"two" * 500)
        report = self.store().scan()
        self.assertEqual((report["unsure"], report["dropped"]), (["Live/Genshin/cover.jpg"], []))
        code, out, _ = self.run_cli("scan")
        self.assertIn("kept, unsure: Live/Genshin/cover.jpg", out)
        self.assertEqual(len(self.store().papers), 1)       # the unsure one is still there

    def test_scan_picks_the_folder_of_the_same_name(self):
        g = self.link_at("Live/Genshin/cover.jpg", b"genshin" * 500, self.song)
        os.remove(g)
        write(os.path.join(self.walls, "Games", "Genshin", "cover.jpg"), b"edited" * 500)
        write(os.path.join(self.walls, "Games", "Arknights", "cover.jpg"), b"another" * 500)
        report = self.store().scan()
        self.assertEqual((report["rekeyed"], report["unsure"]), (1, []))
        res = self.store().resolve(os.path.join(self.walls, "Games", "Genshin", "cover.jpg"))
        self.assertEqual(res["status"], "ok")

    def test_scan_keeps_links_on_a_drive_that_is_away(self):
        drive = os.path.join(self.tmp, "drive")
        os.makedirs(drive)
        os.symlink(drive, os.path.join(self.walls, "Live"))
        self.link_at("Live/Genshin/a.jpg", b"genshin" * 500, self.song)
        os.rename(drive, drive + "-away")
        report = self.store().scan()
        self.assertEqual((report["away"], report["dropped"]), (["Live/Genshin/a.jpg"], []))
        code, out, _ = self.run_cli("scan")
        self.assertIn("kept, out of reach: Live/Genshin/a.jpg", out)
        os.rename(drive + "-away", drive)
        self.assertEqual(self.store().scan()["kept"], 1)

    def test_a_symlink_loop_is_walked_once(self):
        os.symlink(self.walls, os.path.join(self.walls, "Arknights", "loop"))
        papers = list(self.store().wallpapers())
        self.assertEqual([os.path.basename(p) for p in papers], ["W.jpg"])


class LinksFileTests(Base):
    """links.json is the only place the links live: a bad one must never be made worse."""

    def setUp(self):
        super().setUp()
        self.file = os.path.join(self.walls, ".wallsong", "links.json")
        self.other = write(os.path.join(self.walls, "Other.jpg"), b"other" * 500)

    def spoil(self, text):
        write(self.file, text.encode())

    def test_a_broken_file_is_named_and_nothing_is_written(self):
        self.run_cli("link", self.paper, self.song)
        self.spoil('{"papers": {')                  # a sync conflict, a full disk
        for args in (("list",), ("resolve", self.paper), ("link", self.other, self.song)):
            code, out, err = self.run_cli(*args)
            self.assertEqual(code, 1)
            self.assertIn(f"wallsong: cannot read {self.file}", err)
            self.assertNotIn("Traceback", err)
        with open(self.file) as f:
            self.assertEqual(f.read(), '{"papers": {')

    def test_the_backup_is_the_file_before_the_last_save(self):
        self.run_cli("link", self.paper, self.song)
        with open(self.file) as f:
            first = json.load(f)
        self.run_cli("link", self.other, self.song)
        with open(self.file + ".bak") as f:
            self.assertEqual(json.load(f), first)
        self.spoil("<<<<<<< HEAD")
        err = self.run_cli("list")[2]
        self.assertIn("links.json.bak next to it", err)
        shutil.copy(self.file + ".bak", self.file)
        self.assertIn("Arknights/W.jpg", self.run_cli("list")[1])

    def test_wrong_shapes_and_newer_formats_are_refused(self):
        for text, says in (("[]", "not a JSON object"),
                           ('{"papers": []}', '"papers" is not a set of records'),
                           ('{"papers": {"ab": {"music": "x.mp3"}}}', '"papers" is not'),
                           ('{"version": "1"}', "bad version"),
                           ('{"version": 2}', "from a newer wallsong (format 2")):
            self.spoil(text)
            self.assertIn(says, self.run_cli("list")[2], text)

    def test_two_wallsongs_saving_at_once_keep_both_changes(self):
        self.run_cli("link", self.paper, self.song)
        a, b = self.store(), self.store()
        a.link(self.other, self.song)
        b.unlink(self.paper)
        a.save()
        b.save()                                    # read before a saved, so it merges
        papers = {r["path"] for r in self.store().papers.values()}
        self.assertEqual(papers, {"Other.jpg"})

    def test_a_failed_save_leaves_the_file_and_no_temp_file(self):
        self.run_cli("link", self.paper, self.song)
        with open(self.file) as f:
            before = f.read()
        s = self.store()
        s.link(self.other, self.song)
        with mock.patch("wallsong.store.json.dump", side_effect=OSError(28, "No space left on device")):
            with self.assertRaises(OSError):
                s.save()
        with open(self.file) as f:
            self.assertEqual(f.read(), before)
        self.assertEqual([n for n in os.listdir(os.path.dirname(self.file)) if n.endswith(".tmp")], [])

    def test_download_skips_a_hand_made_record_without_music(self):
        self.spoil('{"papers": {"ab": {"path": "Arknights/W.jpg"}}}')
        code, out, _ = self.run_cli("download")
        self.assertEqual((code, out.strip()), (0, "nothing to download (no links to URLs)"))


class MovedSongTests(Base):
    """A song file that moved is found again by its fingerprint."""

    def setUp(self):
        super().setUp()
        self.file = os.path.join(self.walls, ".wallsong", "links.json")

    def resolve(self):
        code, out, err = self.run_cli("resolve", self.paper)
        return code, out.strip()

    def test_a_song_moved_and_renamed_in_the_music_folder_is_found(self):
        self.run_cli("link", self.paper, self.song)
        new = os.path.join(self.music, "Arknights", "Lunatic (OST).m4a")
        os.makedirs(os.path.dirname(new))
        os.rename(self.song, new)
        self.assertEqual(self.resolve(), (0, new))
        rec = next(iter(self.store().papers.values()))
        self.assertTrue(rec["music"]["path"].endswith("Lunatic (OST).m4a"))   # saved

    def test_a_song_renamed_where_it_is_is_found_outside_the_music_folder(self):
        song = write(os.path.join(self.tmp, "Downloads", "x.opus"), b"elsewhere")
        self.run_cli("link", self.paper, song)
        os.rename(song, os.path.join(self.tmp, "Downloads", "Proper Name.opus"))
        self.assertEqual(self.resolve()[0], 0)

    def test_a_deleted_song_stays_missing(self):
        self.run_cli("link", self.paper, self.song)
        os.remove(self.song)
        write(os.path.join(self.music, "Other.m4a"), b"sonG")      # same size, other song
        self.assertEqual(self.resolve()[0], 2)

    def old_link(self):
        """A link as an older wallsong wrote it: the song without a fingerprint."""
        self.run_cli("link", self.paper, self.song)
        with open(self.file) as f:
            data = json.load(f)
        for rec in data["papers"].values():
            del rec["music"]["fp"], rec["music"]["size"]
        write(self.file, json.dumps(data).encode())

    def test_an_old_link_gets_its_fingerprint_on_the_next_resolve(self):
        self.old_link()
        self.resolve()
        self.assertIn("fp", next(iter(self.store().papers.values()))["music"])

    def test_an_old_link_is_found_by_a_unique_file_name(self):
        self.old_link()
        moved = os.path.join(self.music, "Sorted", "Lunatic.m4a")
        os.makedirs(os.path.dirname(moved))
        os.rename(self.song, moved)
        self.assertEqual(self.resolve(), (0, moved))

    def test_an_old_link_with_two_files_of_its_name_is_left_alone(self):
        self.old_link()
        for folder in ("A", "B"):
            write(os.path.join(self.music, folder, "Lunatic.m4a"), b"song")
        os.remove(self.song)
        self.assertEqual(self.resolve()[0], 2)

    def test_scan_and_doctor_name_the_new_place(self):
        self.run_cli("link", self.paper, self.song)
        self.run_cli("link", self.walls, self.song)                 # the same song twice
        new = os.path.join(self.music, "Lunatic 2.m4a")
        os.rename(self.song, new)
        code, out, _ = self.run_cli("doctor")
        self.assertIn("it is at", out)
        out = self.run_cli("scan")[1]
        self.assertEqual(out.count("song moved:"), 1, out)
        self.assertEqual({rec["music"]["path"] for _, _, rec in self.store().records()},
                         {new})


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
        self.assertEqual(self.run_cli("link", folder, "https://example.com/a", "--title", "A", "--no-check")[0], 0)
        out = self.store().resolve(plain)                     # no record: the folder rule
        self.assertEqual((out["source"], out["title"]), ("folder", "A"))
        self.assertIn("Arknights/ (folder)", self.run_cli("list")[1])
        self.assertEqual(self.run_cli("unlink", folder)[0], 0)
        self.assertEqual(self.store().resolve(plain)["status"], "none")

    def test_a_rule_for_the_whole_collection(self):
        top = write(os.path.join(self.walls, "Top.jpg"), b"top" * 500)
        self.assertEqual(self.run_cli("link", self.walls, "https://example.com/all", "--title", "All", "--no-check")[0], 0)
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

    def test_a_path_with_escaped_spaces_still_resolves(self):
        odd = write(os.path.join(self.walls, "Lilith (night) it's.jpg"), b"odd" * 500)
        self.run_cli("link", odd, self.song)
        code, out, _ = self.run_cli("resolve", odd.replace(" ", "\\ "))   # as waypaper passes it
        self.assertEqual((code, os.path.basename(out.strip())), (0, "Lunatic.m4a"))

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
# Stand-in for yt-dlp. --simulate (the link check): a dead video for URLs with "dead",
# else the title. A download: find -o TEMPLATE, write "<dir>/Song Title.opus", print
# title<TAB>path.
case "$*" in *--simulate*)
    case "$*" in *dead*) echo "ERROR: [youtube] dead: This video is unavailable" >&2; exit 1;; esac
    echo "Song Title"; exit 0;;
esac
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

    def test_a_url_is_checked_when_linked(self):
        code, out, _ = self.run_cli("link", self.paper, "https://example.com/watch?v=ok")
        self.assertEqual(code, 0)
        self.assertEqual(self.store().resolve(self.paper)["title"], "Song Title")   # its real name
        code, _, err = self.run_cli("link", self.paper, "https://example.com/watch?v=dead")
        self.assertEqual(code, 1)
        self.assertIn("cannot play that link: This video is unavailable", err)
        self.assertEqual(self.store().resolve(self.paper)["title"], "Song Title")   # the old link stays
        self.assertEqual(self.run_cli("link", self.paper, "https://example.com/dead", "--no-check")[0], 0)

    def test_link_with_download(self):
        code, _, err = self.run_cli("--music", self.music, "link", self.paper, "https://x/y", "--download")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.store().resolve(self.paper)["music"]["kind"], "file")


class FakeMpv(Base):
    """mpv is replaced by a stand-in that logs its arguments and waits to be stopped."""

    def setUp(self):
        super().setUp()
        bindir = os.path.join(self.tmp, "bin")
        self.log = os.path.join(self.tmp, "mpv.log")
        os.makedirs(bindir)
        fake = os.path.join(bindir, "mpv")
        with open(fake, "w") as f:
            f.write(f"""#!/bin/sh
# Stand-in for mpv: log the arguments, then wait (and stop when told to).
echo "$*" >> {self.log}
trap 'kill $! 2>/dev/null; exit 0' TERM
sleep 30 & wait
""")
        os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
        self.old_env = {k: os.environ.get(k) for k in ("PATH", "XDG_RUNTIME_DIR")}
        os.environ["PATH"] = bindir + os.pathsep + os.environ["PATH"]
        os.environ["XDG_RUNTIME_DIR"] = os.path.join(self.tmp, "run")
        os.makedirs(os.environ["XDG_RUNTIME_DIR"])
        self.other = write(os.path.join(self.walls, "Other.jpg"), b"other" * 500)
        self.other_song = write(os.path.join(self.music, "Other.m4a"), b"other song")

    def tearDown(self):
        player.stop()
        for k, v in self.old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        super().tearDown()

    def plays(self, wait=0.6):
        """The songs the fake mpv was started with, after WAIT seconds."""
        time.sleep(wait)
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [os.path.basename(line.split(" -- ")[-1].strip()) for line in f]


class SpotifyTests(Base):
    """Spotify song links: the page says which song, YouTube has its audio."""

    PAGE = ('<meta property="og:title" content="Blinding Lights"/>'
            '<meta property="og:description" content="The Weeknd · After Hours · Song · 2020"/>'
            '<meta name="music:duration" content="200"/>')
    # a real search for "The Weeknd Blinding Lights", 2026-12-11
    RESULTS = [("4NRXx6U8ABQ", 263, "The Weeknd - Blinding Lights (Official Video)", "The Weeknd"),
               ("fHI8X4OXluQ", 204, "The Weeknd - Blinding Lights (Official Audio)", "The Weeknd"),
               ("XwxLwG2_Sxk", 200, "The Weeknd - Blinding Lights (Lyrics)", "7clouds"),
               ("VxikmfreAec", 255, "The Weeknd - Blinding Lights (live at SoFi Stadium)", "ATMDaidai"),
               ("ewfdRy5jfF8", 199, "The Weeknd - Blinding Lights (Live On The 2020 MTV VMAs)", "The Weeknd"),
               ("-_4bx6yX5Ck", 1170, "The Weeknd - Blinding Lights (Extended 20 Minute Loop)", "IDMaxDi")]
    URL = "https://open.spotify.com/track/0VjIjW4GlUZAMYd2vXMi3b?si=x"

    def test_the_page_says_which_song(self):
        self.assertEqual(spotify.song_info(self.PAGE),
                         {"title": "Blinding Lights", "artist": "The Weeknd", "duration": 200})
        with self.assertRaises(RuntimeError):
            spotify.song_info("<html>no song here</html>")

    def test_pick_the_same_song_not_a_version_of_it(self):
        info = spotify.song_info(self.PAGE)
        self.assertEqual(spotify.pick(info, self.RESULTS)[0], "fHI8X4OXluQ")   # the artist's audio
        live_only = [r for r in self.RESULTS if "Live" in r[2] or "live" in r[2]]
        self.assertEqual(spotify.pick(info, live_only)[0], "ewfdRy5jfF8")      # only if nothing else fits
        too_long = [r for r in self.RESULTS if r[1] > 250]
        self.assertIsNone(spotify.pick(info, too_long))

    def test_only_song_links(self):
        self.assertEqual(spotify.track_url("spotify:track:0VjIjW4GlUZAMYd2vXMi3b"),
                         "https://open.spotify.com/track/0VjIjW4GlUZAMYd2vXMi3b")
        for other in ("https://open.spotify.com/album/6eUW0wxWtzkFdaEFsTJto6",
                      "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M"):
            with self.assertRaises(spotify.NotASong):
                spotify.track_url(other)
        code, _, err = self.run_cli("link", self.paper, "https://open.spotify.com/album/6eUW0wxWtzkFdaEFsTJto6")
        self.assertEqual(code, 1)
        self.assertEqual(self.store().papers, {})

    def test_link_stores_the_youtube_match_and_the_spotify_source(self):
        with mock.patch("wallsong.spotify.fetch_page", return_value=self.PAGE), \
             mock.patch("wallsong.spotify.search_youtube", return_value=self.RESULTS):
            code, out, err = self.run_cli("link", self.paper, self.URL)
        self.assertEqual(code, 0, err)
        music = self.store().resolve(self.paper)["music"]
        self.assertEqual(music, {"kind": "url", "url": "https://www.youtube.com/watch?v=fHI8X4OXluQ",
                                 "title": "The Weeknd - Blinding Lights",
                                 "source": "https://open.spotify.com/track/0VjIjW4GlUZAMYd2vXMi3b"})

    def test_queries_drop_brackets_then_the_bracketed_part(self):
        info = {"artist": "Example Band", "title": "夜明け (Yoake) [Remastered]"}
        self.assertEqual(spotify._queries(info),
                         ["Example Band 夜明け Yoake Remastered", "Example Band 夜明け"])
        self.assertEqual(spotify._queries({"artist": "A", "title": "Plain"}), ["A Plain"])

    def test_an_empty_first_search_falls_back(self):
        page = self.PAGE.replace("Blinding Lights", "Blinding Lights (Night Drive)")
        def search(query):
            return [] if "Night Drive" in query else self.RESULTS   # only the short title finds it
        with mock.patch("wallsong.spotify.fetch_page", return_value=page), \
             mock.patch("wallsong.spotify.search_youtube", side_effect=search):
            ref = spotify.resolve(self.URL)
        self.assertEqual(ref["url"], "https://www.youtube.com/watch?v=fHI8X4OXluQ")

    def test_no_match_links_nothing(self):
        with mock.patch("wallsong.spotify.fetch_page", return_value=self.PAGE), \
             mock.patch("wallsong.spotify.search_youtube", return_value=self.RESULTS[-1:]):
            code, _, err = self.run_cli("link", self.paper, self.URL)
        self.assertEqual(code, 1)
        self.assertIn("no YouTube upload", err)
        self.assertEqual(self.store().papers, {})


class SwitchTests(FakeMpv):
    def test_switch_plays_in_the_background_and_stop_ends_it(self):
        self.run_cli("link", self.paper, self.song)
        code, out, _ = self.run_cli("switch", self.paper)
        self.assertEqual((code, out.strip()), (0, "playing Lunatic"))
        self.assertEqual(self.plays(), ["Lunatic.m4a"])
        pid = player.current()
        self.assertIsNotNone(pid)
        self.assertEqual(self.run_cli("stop")[1].strip(), "stopped")
        time.sleep(0.3)
        self.assertFalse(os.path.exists(f"/proc/{pid}") and player.current())
        self.assertEqual(self.run_cli("stop")[1].strip(), "nothing was playing")

    def test_a_wallpaper_without_music_stops_the_last_song(self):
        self.run_cli("link", self.paper, self.song)
        self.run_cli("switch", self.paper)
        self.plays()
        self.assertEqual(self.run_cli("switch", self.other)[0], 1)
        self.assertIsNone(player.current())

    def test_quick_switches_with_a_delay_play_only_the_last(self):
        self.run_cli("link", self.paper, self.song)
        self.run_cli("link", self.other, self.other_song)
        for paper in (self.paper, self.other, self.paper, self.other):
            self.run_cli("switch", paper, "--delay", "0.5")
        self.assertEqual(self.plays(1.2), ["Other.m4a"])

    def test_the_delay_is_added_to_the_start(self):
        self.run_cli("link", self.paper, self.song, "--start", "10")
        self.run_cli("switch", self.paper, "--offset", "2", "--delay", "0.2")
        self.plays()
        with open(self.log) as f:
            self.assertIn("--start=12.2", f.read())

    def test_a_reused_pid_is_not_taken_for_the_player(self):
        with open(player.pidfile(), "w") as f:     # this test's own PID, another start time
            f.write(f"{os.getpid()} 1\n")
        self.assertIsNone(player.current())
        self.assertEqual(self.run_cli("stop")[1].strip(), "nothing was playing")


class DoctorTests(FakeMpv):
    def test_all_fine(self):
        self.run_cli("link", self.paper, self.song)
        code, out, _ = self.run_cli("--music", self.music, "doctor")
        self.assertEqual(code, 0, out)
        self.assertIn("(2 wallpapers)", out)
        self.assertIn("nothing wrong", out)

    def test_problems_are_named_and_exit_1(self):
        self.run_cli("link", self.paper, self.song)
        os.remove(self.song)
        code, out, _ = self.run_cli("doctor")
        self.assertEqual(code, 1)
        self.assertIn("problem: Arknights/W.jpg: music file not found", out)
        code, out, _ = self.run_cli("--wallpapers", os.path.join(self.tmp, "nowhere"), "doctor")
        self.assertIn("MISSING", out)

    def test_a_broken_links_file_is_reported_with_the_rest(self):
        write(os.path.join(self.walls, ".wallsong", "links.json"), b"{")
        code, out, _ = self.run_cli("doctor")
        self.assertEqual(code, 1)
        self.assertIn("links: the links file cannot be read", out)
        self.assertIn("programs:", out)


class CompletionTests(Base):
    def test_every_shell_lists_every_command(self):
        for shell in completion.SHELLS:
            code, out, _ = self.run_cli("completion", shell)
            self.assertEqual(code, 0)
            for name in helptext.COMMANDS:
                self.assertIn(name, out, f"{shell}: {name}")

    @unittest.skipUnless(shutil.which("bash"), "bash is needed")
    def test_bash_script_parses(self):
        script = self.run_cli("completion", "bash")[1]
        self.assertEqual(subprocess.run(["bash", "-n"], input=script, text=True).returncode, 0)

    @unittest.skipUnless(shutil.which("fish"), "fish is needed")
    def test_fish_script_completes(self):
        script = os.path.join(self.tmp, "wallsong.fish")
        with open(script, "w") as f:
            f.write(self.run_cli("completion", "fish")[1])
        out = subprocess.run(["fish", "--no-config", "-c", f"source {script}; complete -C 'wallsong li'"],
                             capture_output=True, text=True).stdout
        self.assertEqual([line.split("\t")[0] for line in out.splitlines()], ["link", "list"])


class Videos(Base):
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
        subprocess.run(cmd + ["-nostdin", "-c:v", "libx264", "-pix_fmt", "yuv420p", path], check=True)
        return path


@unittest.skipUnless(HAVE_FFMPEG, "ffmpeg and ffprobe are needed")
class ExtractTests(Videos):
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


@unittest.skipUnless(HAVE_FFMPEG, "ffmpeg and ffprobe are needed")
class ExtractFailureTests(Videos):
    """Whatever goes wrong, the video stays as it was and nothing half done is left."""

    def setUp(self):
        super().setUp()
        self.vid = self.video("Live/Other/Song.mp4", "tone")
        with open(self.vid, "rb") as f:
            self.before = f.read()
        self.backups = os.path.join(self.tmp, "originals")

    def unchanged(self):
        with open(self.vid, "rb") as f:
            self.assertEqual(f.read(), self.before)
        self.assertEqual(self.store().resolve(self.vid)["status"], "none")
        songs = os.path.join(self.music, "Wallpaper music", "Other")    # where extract puts it
        left = os.listdir(songs) if os.path.isdir(songs) else []
        self.assertEqual(left, [], "a song was left behind")
        self.assertEqual([f for f in os.listdir(os.path.dirname(self.vid)) if "wallsong-strip" in f], [])

    @unittest.skipIf(os.geteuid() == 0, "root ignores permissions")
    def test_a_folder_it_cannot_write(self):
        folder = os.path.dirname(self.vid)
        os.chmod(folder, 0o555)
        try:
            code, _, err = self.run_cli("--music", self.music, "extract", "--backup", self.backups, self.vid)
        finally:
            os.chmod(folder, 0o755)
        self.assertEqual(code, 1)
        self.assertIn("the video is unchanged", err)
        self.unchanged()

    @unittest.skipIf(os.geteuid() == 0, "root ignores permissions")
    def test_a_backup_folder_it_cannot_write(self):
        os.makedirs(self.backups)
        os.chmod(self.backups, 0o555)
        try:
            code, _, _ = self.run_cli("--music", self.music, "extract", "--backup", self.backups, self.vid)
        finally:
            os.chmod(self.backups, 0o755)
        self.assertEqual(code, 1)
        self.unchanged()

    def test_the_final_swap_failing_puts_the_original_back(self):
        with mock.patch("wallsong.media.os.replace", side_effect=OSError("disk said no")):
            code, _, err = self.run_cli("--music", self.music, "extract", "--backup", self.backups, self.vid)
        self.assertEqual(code, 1)
        self.unchanged()
        self.assertEqual([f for _, _, fs in os.walk(self.backups) for f in fs], [])

    def test_an_existing_backup_is_not_overwritten(self):
        old = write(os.path.join(self.backups, "Live", "Other", "Song.mp4"), b"an older original")
        code, _, err = self.run_cli("--music", self.music, "extract", "--backup", self.backups, self.vid)
        self.assertEqual(code, 0, err)
        with open(old, "rb") as f:
            self.assertEqual(f.read(), b"an older original")
        with open(os.path.join(self.backups, "Live", "Other", "Song (2).mp4"), "rb") as f:
            self.assertEqual(f.read(), self.before)

    def test_a_leftover_from_an_interrupted_run_and_running_twice(self):
        write(os.path.join(os.path.dirname(self.vid), ".Song.wallsong-strip.mp4"), b"half written")
        args = ("--music", self.music, "extract", "--backup", self.backups, self.vid)
        self.assertEqual(self.run_cli(*args)[0], 0)
        self.assertEqual([f for f in os.listdir(os.path.dirname(self.vid)) if f.startswith(".")], [])
        code, out, _ = self.run_cli(*args)                # again: nothing left to do
        self.assertEqual(code, 0)
        self.assertIn("no sound track, left alone", out)
        self.assertEqual(self.store().resolve(self.vid)["status"], "ok")


class ReadmeTests(unittest.TestCase):
    def test_readme_matches_the_help(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        r = subprocess.run(["python3", os.path.join(root, "tools", "readme.py"), "--check"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
