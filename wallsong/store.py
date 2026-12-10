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

A folder can have a rule too ("folders", keyed by its path relative to the collection;
the collection itself is "."). A wallpaper without a record of its own uses the rule of
its deepest folder that has one.
"""
import datetime
import json
import os
import tempfile

from .fingerprint import fingerprint

VERSION = 1
STORE_DIR = ".wallsong"
# Songs are levelled to this loudness (a quiet background level; the player's own
# volume still applies), without lifting a peak above PEAK_ROOM.
TARGET_LUFS = -18.0
PEAK_ROOM = -1.0
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".avif", ".bmp", ".jxl", ".gif"}
VIDEO_EXTS = {".mp4", ".webm", ".mkv", ".mov", ".avi"}
SKIP_DIRS = {STORE_DIR, "low res"}   # Ashura's upscaler keeps originals in "low res"


def is_wallpaper(path):
    return os.path.splitext(path)[1].lower() in IMAGE_EXTS | VIDEO_EXTS


def music_ref(value):
    """A music reference from what the user gave: a URL or a file path."""
    if value.startswith(("http://", "https://")):
        return {"kind": "url", "url": value}
    path = os.path.abspath(os.path.expanduser(value))
    home = os.path.expanduser("~")
    if path.startswith(home + os.sep):            # keep ~ so links survive a new user name
        path = "~" + path[len(home):]
    return {"kind": "file", "path": path}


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


def music_label(ref):
    if ref.get("kind") == "file":
        return os.path.splitext(os.path.basename(ref.get("path", "")))[0]
    return ref.get("title") or ref.get("url", "")


class Store:
    def __init__(self, wallpapers):
        self.root = os.path.abspath(os.path.expanduser(wallpapers))
        self.dir = os.path.join(self.root, STORE_DIR)
        self.file = os.path.join(self.dir, "links.json")
        self.data = {"version": VERSION, "papers": {}, "folders": {}}
        if os.path.exists(self.file):
            with open(self.file, encoding="utf-8") as f:
                loaded = json.load(f)
            self.data["papers"] = loaded.get("papers", {})
            self.data["folders"] = loaded.get("folders", {})
        self.dirty = False

    @property
    def papers(self):
        return self.data["papers"]

    # ------------------------------------------------------------------ paths
    def rel(self, paper):
        path = os.path.abspath(os.path.expanduser(paper))
        if path.startswith(self.root + os.sep):
            return os.path.relpath(path, self.root)
        return path                                 # outside the collection: absolute

    def abs(self, rel):
        return rel if os.path.isabs(rel) else os.path.join(self.root, rel)

    def save(self):
        if not self.dirty:
            return
        os.makedirs(self.dir, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".links.", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=1, sort_keys=True)
            f.write("\n")
        os.replace(tmp, self.file)                  # never a half-written file
        self.dirty = False

    # ------------------------------------------------------------------ find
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
        return self.data["folders"].get(".")         # the whole collection's rule, if any

    def folder_key(self, folder):
        """A folder's key in "folders": its path relative to the collection ("." for itself)."""
        if os.path.abspath(os.path.expanduser(folder)) == self.root:
            return "."
        rel = self.rel(folder)
        if os.path.isabs(rel):
            raise ValueError(f"folder rules only work inside the wallpapers folder ({self.root})")
        return rel

    # ------------------------------------------------------------------ edit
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

    # ------------------------------------------------------------------ query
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
        music = rec.get("music", {})
        out = {"music": music, "title": music_label(music), "source": source,
               "start": rec.get("start", 0.0), "volume": rec.get("volume", 1.0)}
        gain = gain_for(rec)
        if gain is not None:
            out["gain"] = gain
        if how and how != "fingerprint":            # only when the record was updated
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
        """Walk the collection, re-key moved or edited wallpapers, drop the gone ones."""
        found = {}                                  # fingerprint -> rel path
        by_rel = {}
        for full in self.wallpapers():
            try:
                fp = fingerprint(full)
            except OSError:
                continue
            rel = os.path.relpath(full, self.root)
            found[fp] = rel
            by_rel[rel] = fp
        report = {"kept": 0, "moved": 0, "rekeyed": 0, "dropped": [], "unsure": []}
        claimed = set()
        for key in list(self.papers):
            rec = self.papers[key]
            if os.path.isabs(rec.get("path", "")):          # outside the collection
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
            if new is None:
                same = [fp for fp, rel in found.items()
                        if os.path.basename(rel) == rec.get("name") and fp not in self.papers]
                new = _one_by_folder(same, found.get, rec.get("path", ""))
                if new is None and len(same) > 1:    # several could be it: keep the link, ask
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
        return report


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
