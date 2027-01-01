"""The link store: <wallpapers>/.wallsong/links.json.

Every record belongs to a wallpaper ("paper sided") and is keyed by the wallpaper's
content fingerprint. A record keeps the wallpaper's path (relative to the wallpapers
folder) and file name as hints, so a wallpaper can still be found after it changed:

  1. same fingerprint      moved or renamed: the path hint is updated
  2. same path             edited in place (a regrade): re-keyed to the new fingerprint
  3. same file name        edited and moved: re-keyed, if exactly one record whose
                           wallpaper is gone has that name

Re-keying deletes the old key, so stale links clean themselves up. `scan` does the same
for the whole collection and drops records whose wallpaper no longer exists.

A linked song file is recognised by its fingerprint as well. When it is not where the
record says, the music folder is searched for it (and the folder it was in, for a
rename), so a song moved or renamed there keeps playing. Links made before songs had
a fingerprint fall back to the file name, if exactly one file has it.

A folder can have a rule too ("folders", keyed by its path relative to the collection;
the collection itself is "."). A wallpaper without a record of its own uses the rule of
its deepest folder that has one.

Saving takes a lock on the .wallsong folder and merges with whatever another wallsong
saved since this one read the file, so two at once (a resolve while a download runs)
do not undo each other. The file it replaces is kept as links.json.bak.
"""
import contextlib
import copy
import datetime
import json
import os
import tempfile

from .fingerprint import fingerprint
from .locking import locked

VERSION = 1
STORE_DIR = ".wallsong"
# Songs are levelled to this loudness (a quiet background level; the player's own
# volume still applies), without lifting a peak above PEAK_ROOM.
TARGET_LUFS = -18.0
PEAK_ROOM = -1.0
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".avif", ".bmp", ".jxl", ".gif"}
VIDEO_EXTS = {".mp4", ".webm", ".mkv", ".mov", ".avi"}
SKIP_DIRS = {STORE_DIR, "low res"}  # Ashura's upscaler keeps originals in "low res"


def is_wallpaper(path):
    return os.path.splitext(path)[1].lower() in IMAGE_EXTS | VIDEO_EXTS


def music_ref(value):
    """A music reference from what the user gave: a URL or a file path."""
    if value.startswith(("http://", "https://")):
        return {"kind": "url", "url": value}
    path = os.path.abspath(os.path.expanduser(value))
    ref = {"kind": "file", "path": path}
    ref.update(_song_id(path))
    home = os.path.expanduser("~")
    if path.startswith(home + os.sep):  # keep ~ so links survive a new user name
        ref["path"] = "~" + path[len(home):]
    return ref


def _song_id(path):
    """{"fp": .., "size": ..} for a song file, or {} when it cannot be read."""
    try:
        return {"fp": fingerprint(path), "size": os.path.getsize(path)}
    except OSError:
        return {}


def find_song(ref, music_dir=None):
    """Where the song file REF names is now, or None.

    Looks through MUSIC_DIR and the folder the song was in (not below it: that could be
    the home folder). A song with a fingerprint must match it; for an old link without
    one, the file name must be unique.
    """
    old = os.path.expanduser(ref["path"])
    name = os.path.basename(old)
    candidates = []
    if music_dir and os.path.isdir(music_dir):
        for dirpath, dirs, files in os.walk(music_dir):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            candidates += [os.path.join(dirpath, n) for n in files]
    if os.path.isdir(os.path.dirname(old)):
        with os.scandir(os.path.dirname(old)) as entries:
            candidates += [e.path for e in entries if e.is_file()]
    candidates = sorted(set(map(os.path.abspath, candidates)))
    if "fp" in ref:
        same = [p for p in candidates if _same_song(p, ref)]
        same.sort(key=lambda p: os.path.basename(p) != name)   # a copy keeping its name first
        return same[0] if same else None
    named = [p for p in candidates if os.path.basename(p) == name]
    return named[0] if len(named) == 1 else None


def _same_song(path, ref):
    try:
        return os.path.getsize(path) == ref.get("size") and fingerprint(path) == ref["fp"]
    except OSError:
        return False


def music_problem(ref):
    """Why this music cannot play, or None. URLs are checked by the player."""
    if ref.get("kind") == "file":
        path = os.path.expanduser(ref.get("path", ""))
        if not os.path.isfile(path):
            return f"music file not found: {ref.get('path')}"
    elif ref.get("kind") != "url" or not ref.get("url"):
        return "unknown music reference"
    return None


def gain_for(rec):
    """dB to apply so this record's music plays at TARGET_LUFS, or None if unmeasured."""
    if "lufs" not in rec:
        return None
    gain = TARGET_LUFS - rec["lufs"]
    if "peak" in rec:
        gain = min(gain, PEAK_ROOM - rec["peak"])
    return round(max(-30.0, min(24.0, gain)), 1)


class BrokenStore(Exception):
    """links.json cannot be read, or was written by a newer wallsong."""


def music_label(ref):
    if ref.get("kind") == "file":
        return os.path.splitext(os.path.basename(ref.get("path", "")))[0]
    return ref.get("title") or ref.get("url", "")


class Store:
    def __init__(self, wallpapers, music=None, load=True):
        self.root = os.path.abspath(os.path.expanduser(wallpapers))
        self.music = os.path.abspath(os.path.expanduser(music)) if music else None
        self.dir = os.path.join(self.root, STORE_DIR)
        self.file = os.path.join(self.dir, "links.json")
        self.data = self._read() if load else {"version": VERSION, "papers": {}, "folders": {}}
        self.base = copy.deepcopy(self.data)  # as read, to merge with on save
        self.dirty = False

    def _read(self):
        """The file's data (empty if there is none yet). Raises BrokenStore."""
        try:
            with open(self.file, encoding="utf-8") as f:
                loaded = json.load(f)
        except FileNotFoundError:
            loaded = {}
        except (OSError, ValueError) as e:  # ValueError: bad JSON or not UTF-8
            raise BrokenStore(self._broken(e)) from None
        if not isinstance(loaded, dict):
            raise BrokenStore(self._broken("not a JSON object"))
        version = loaded.get("version", VERSION)
        if not isinstance(version, int):
            raise BrokenStore(self._broken(f"bad version {version!r}"))
        if version > VERSION:
            raise BrokenStore(f"{self.file} is from a newer wallsong (format {version}, "
                              f"this one reads {VERSION}): upgrade wallsong")
        data = {"version": VERSION}
        for part in ("papers", "folders"):
            data[part] = loaded.get(part, {})
            if not _are_records(data[part]):
                raise BrokenStore(self._broken(f'"{part}" is not a set of records'))
        return data

    def _broken(self, why):
        msg = f"cannot read {self.file}: {why}"
        if os.path.exists(self.file + ".bak"):
            msg += ("\nlinks.json.bak next to it holds the links as they were before the last save;"
                    "\ncopy it over links.json to go back to them")
        return msg

    @property
    def papers(self):
        return self.data["papers"]

    def rel(self, paper):
        path = os.path.abspath(os.path.expanduser(paper))
        if path.startswith(self.root + os.sep):
            return os.path.relpath(path, self.root)
        return path  # outside the collection: absolute

    def abs(self, rel):
        return rel if os.path.isabs(rel) else os.path.join(self.root, rel)

    def save(self):
        if not self.dirty:
            return
        os.makedirs(self.dir, exist_ok=True)
        with locked(self.dir):
            now = self._read()
            if now != self.base:  # another wallsong saved meanwhile
                for part in ("papers", "folders"):
                    self.data[part] = _merge(self.base[part], self.data[part], now[part])
            if os.path.exists(self.file):
                _write(self.file + ".bak", now)
            _write(self.file, self.data)
        self.base = copy.deepcopy(self.data)
        self.dirty = False

    def _rekey(self, old, new, rel):
        rec = self.papers.pop(old)
        rec["path"], rec["name"] = rel, os.path.basename(rel)
        self.papers[new] = rec
        self.dirty = True
        return rec

    def find(self, paper):
        """(fingerprint, record or None, how). Updates hints and re-keys as needed."""
        fp = fingerprint(paper)
        rel, name = self.rel(paper), os.path.basename(paper)
        rec = self.papers.get(fp)
        if rec is not None:
            if rec.get("path") != rel:
                rec["path"], rec["name"] = rel, name
                self.dirty = True
                return fp, rec, "moved"
            return fp, rec, "fingerprint"
        for key, r in list(self.papers.items()):
            if r.get("path") == rel:
                return fp, self._rekey(key, fp, rel), "path"
        gone = [k for k, r in self.papers.items()
                if r.get("name") == name and not os.path.exists(self.abs(r.get("path", "")))]
        key = _one_by_folder(gone, lambda k: self.papers[k].get("path", ""), rel)
        if key is not None:
            return fp, self._rekey(key, fp, rel), "name"
        return fp, None, None

    def folder_rule(self, paper):
        rel = self.rel(paper)
        if os.path.isabs(rel):
            return None
        folder = os.path.dirname(rel)
        while folder:
            rule = self.data["folders"].get(folder)
            if rule:
                return rule
            folder = os.path.dirname(folder)
        return self.data["folders"].get(".")  # the whole collection's rule, if any

    def folder_key(self, folder):
        """A folder's key in "folders": its path relative to the collection ("." for itself)."""
        if os.path.abspath(os.path.expanduser(folder)) == self.root:
            return "."
        rel = self.rel(folder)
        if os.path.isabs(rel):
            raise ValueError(f"folder rules only work inside the wallpapers folder ({self.root})")
        return rel

    @staticmethod
    def _record(music, start, volume):
        return {
            "music": music_ref(music) if isinstance(music, str) else music,
            "start": float(start),
            "volume": float(volume),
            "added": datetime.datetime.now().isoformat(timespec="seconds"),
        }

    def link(self, paper, music, start=0.0, volume=1.0):
        """Give PAPER its music, replacing any record it had. A folder gets a folder rule."""
        if os.path.isdir(paper):
            rec = self._record(music, start, volume)
            self.data["folders"][self.folder_key(paper)] = rec
            self.dirty = True
            return rec
        fp, _, _ = self.find(paper)
        rec = {"path": self.rel(paper), "name": os.path.basename(paper),
               **self._record(music, start, volume)}
        self.papers[fp] = rec
        self.dirty = True
        return rec

    def unlink(self, paper):
        """Remove PAPER's record (or a folder's rule). False when there was none."""
        if os.path.isdir(paper):
            if self.data["folders"].pop(self.folder_key(paper), None) is None:
                return False
            self.dirty = True
            return True
        fp, rec, _ = self.find(paper)
        if rec is None:
            return False
        del self.papers[fp]
        self.dirty = True
        return True

    def records(self):
        """Every record with a label: (kind, key, record), kind is "paper" or "folder"."""
        for key, rec in self.papers.items():
            yield "paper", key, rec
        for key, rec in self.data["folders"].items():
            yield "folder", key, rec

    def check_song(self, rec):
        """Fill in a song file's fingerprint, or find the file if it moved.

        Returns the song's new path when it was found somewhere else, else None.
        """
        music = rec.get("music", {})
        if music.get("kind") != "file" or not music.get("path"):
            return None
        if os.path.isfile(os.path.expanduser(music["path"])):
            if "fp" not in music:  # linked before songs had fingerprints
                music.update(_song_id(os.path.expanduser(music["path"])))
                self.dirty = True
            return None
        found = find_song(music, self.music)
        if found is None:
            return None
        music.update(music_ref(found))
        self.dirty = True
        return music["path"]

    def _scan_songs(self):
        """check_song for every record, each song looked for once: [(old, new path)]."""
        moved, found = {}, []
        for _, _, rec in self.records():
            music = rec.get("music", {})
            old = music.get("path")
            if old in moved:  # a song used by several records
                music.update(moved[old])
                self.dirty = True
            elif self.check_song(rec):
                moved[old] = {k: music[k] for k in ("path", "fp", "size")}
                found.append((old, music["path"]))
        return found

    def replace_music(self, old, new, extra=None):
        """Point every record that plays OLD at NEW (and set EXTRA fields). Returns how many."""
        n = 0
        for _, _, rec in self.records():
            if rec.get("music") == old:
                rec["music"] = new
                rec.update(extra or {})
                n += 1
        self.dirty = self.dirty or n > 0
        return n

    def resolve(self, paper):
        """What should play for PAPER: status ok / none / missing."""
        if not os.path.isfile(paper):
            return {"status": "none", "reason": f"wallpaper not found: {paper}"}
        _, rec, how = self.find(paper)
        source = "paper"
        if rec is None:
            rec, source = self.folder_rule(paper), "folder"
        if rec is None:
            return {"status": "none"}
        self.check_song(rec)
        music = rec.get("music", {})
        out = {"music": music, "title": music_label(music), "source": source,
               "start": rec.get("start", 0.0), "volume": rec.get("volume", 1.0)}
        gain = gain_for(rec)
        if gain is not None:
            out["gain"] = gain
        if how and how != "fingerprint":  # only when the record was updated
            out["found_by"] = how
        problem = music_problem(music)
        out["status"] = "missing" if problem else "ok"
        if problem:
            out["reason"] = problem
        return out

    def wallpapers(self):
        """Every wallpaper file in the collection (absolute paths).

        Symlinked folders are followed (a folder linked in from another drive is
        part of the collection), each real folder once, so a link loop ends.
        """
        seen = set()
        for dirpath, dirs, files in os.walk(self.root, followlinks=True):
            try:
                st = os.stat(dirpath)
            except OSError:
                dirs[:] = []
                continue
            if (st.st_dev, st.st_ino) in seen:
                dirs[:] = []
                continue
            seen.add((st.st_dev, st.st_ino))
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for n in files:
                if is_wallpaper(n):
                    yield os.path.join(dirpath, n)

    def scan(self):
        """Walk the collection, re-key moved or edited wallpapers, drop the gone ones.

        Song files that moved are looked for too (see find_song).
        """
        found = {}  # fingerprint -> rel path
        by_rel = {}
        for full in self.wallpapers():
            try:
                fp = fingerprint(full)
            except OSError:
                continue
            rel = os.path.relpath(full, self.root)
            found[fp] = rel
            by_rel[rel] = fp
        report = {"kept": 0, "moved": 0, "rekeyed": 0, "dropped": [], "unsure": [], "away": []}
        claimed = set()
        for key in list(self.papers):
            rec = self.papers[key]
            if os.path.isabs(rec.get("path", "")):  # outside the collection
                if os.path.exists(rec["path"]):
                    report["kept"] += 1
                    continue
            if key in found:
                if rec.get("path") != found[key]:
                    rec["path"], rec["name"] = found[key], os.path.basename(found[key])
                    self.dirty = True
                    report["moved"] += 1
                else:
                    report["kept"] += 1
                claimed.add(key)
                continue
            new = by_rel.get(rec.get("path"))
            if new is None and _drive_away(self.abs(rec.get("path", ""))):
                report["away"].append(rec.get("path"))
                continue
            if new is None:
                same = [fp for fp, rel in found.items()
                        if os.path.basename(rel) == rec.get("name") and fp not in self.papers]
                new = _one_by_folder(same, found.get, rec.get("path", ""))
                if new is None and len(same) > 1:  # several could be it: keep the link, ask
                    report["unsure"].append(rec.get("path"))
                    continue
            if new is not None and new not in self.papers and new not in claimed:
                self._rekey(key, new, found[new])
                claimed.add(new)
                report["rekeyed"] += 1
            else:
                report["dropped"].append(rec.get("path"))
                del self.papers[key]
                self.dirty = True
        report["songs"] = self._scan_songs()
        return report


def _drive_away(path):
    """Whether PATH is in a linked folder whose target is not there, as when the drive
    it is on is not mounted. Its wallpapers are out of reach, not gone."""
    folder = os.path.dirname(path)
    while folder != os.path.dirname(folder):
        if os.path.islink(folder) and not os.path.exists(folder):
            return True
        folder = os.path.dirname(folder)
    return False


def _are_records(value):
    return isinstance(value, dict) and all(
        isinstance(r, dict) and isinstance(r.get("music", {}), dict) for r in value.values())


def _write(path, data):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".links.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1, sort_keys=True)
            f.write("\n")
        os.replace(tmp, path)  # never a half-written file
    except BaseException:  # a full disk, say: leave no .tmp behind
        with contextlib.suppress(FileNotFoundError):
            os.remove(tmp)
        raise


def _merge(base, ours, theirs):
    """THEIRS with every record we added, changed or removed since BASE on top."""
    merged = dict(theirs)
    for key in base.keys() | ours.keys():
        if base.get(key) != ours.get(key):
            if key in ours:
                merged[key] = ours[key]
            else:
                merged.pop(key, None)
    return merged


def _one_by_folder(candidates, path_of, rel):
    """The one candidate that can be meant, or None.

    One candidate is it. Several (the same file name in several folders) are narrowed
    to the one whose folder has the same name as REL's ("Live/Genshin/cover.jpg" moved
    to "Games/Genshin/" still matches "Genshin"); if that still is not exactly one,
    nobody is picked: a wrong song is worse than none.
    """
    if len(candidates) == 1:
        return candidates[0]
    folder = os.path.basename(os.path.dirname(rel))
    near = [c for c in candidates if os.path.basename(os.path.dirname(path_of(c))) == folder]
    return near[0] if len(near) == 1 else None
