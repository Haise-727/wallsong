"""wallsong command line.

Each command is a small function taking the store and the parsed arguments. The help
text of every command comes from helptext.py, which `wallsong help` prints too.
"""
import argparse
import json
import os
import shutil
import sys

from . import __version__, helptext, media
from .store import Store, gain_for, music_label, music_problem, music_ref

DEFAULT_WALLPAPERS = "~/Pictures/Wallpapers"
DEFAULT_MUSIC = "~/Music"
MUSIC_SUBDIR = "Wallpaper music"     # downloads and extracts go in <music>/<this>/<folder>/
# extract's default backup. Outside the wallpapers folder on purpose: wallpaper pickers
# that list every video under it would show the originals too.
ORIGINALS = os.path.join(os.environ.get("XDG_DATA_HOME") or "~/.local/share", "wallsong", "originals")


def _print_json(obj):
    json.dump(obj, sys.stdout, ensure_ascii=False, indent=1)
    sys.stdout.write("\n")


def _need_exists(path):
    if not os.path.exists(path):
        sys.exit(f"wallsong: not found: {path}")


def music_home(store, a, paper):
    """Where new music for PAPER goes: <music>/Wallpaper music/<its folder name>/."""
    base = os.path.join(os.path.expanduser(a.music_dir), MUSIC_SUBDIR)
    rel = store.rel(paper)
    if os.path.isabs(rel):                          # outside the collection: no sub-folder
        return base
    folder = rel if os.path.isdir(paper) else os.path.dirname(rel)
    return os.path.join(base, os.path.basename(folder)) if folder else base


def measure(ref, cache=None):
    """{"lufs": .., "peak": ..} for a music file, or {} (a URL, no ffmpeg, unreadable).

    CACHE (a dict) avoids measuring the same file twice in one run.
    """
    if ref.get("kind") != "file" or not shutil.which("ffmpeg"):
        return {}
    path = os.path.expanduser(ref["path"])
    if cache is not None and path in cache:
        return cache[path]
    try:
        lufs, peak = media.loudness(path)
        level = {"lufs": lufs, "peak": peak}
    except (media.ToolMissing, RuntimeError, OSError):
        level = {}
    if cache is not None:
        cache[path] = level
    return level


# ------------------------------------------------------------------ commands
def cmd_link(store, a):
    for p in a.paper:
        _need_exists(p)
    music = music_ref(a.music)
    if music["kind"] == "url" and a.title:
        music["title"] = a.title
    level = measure(music)                          # once for every wallpaper
    for p in a.paper:
        try:
            rec = store.link(p, music, a.start, a.volume)
        except ValueError as e:
            sys.exit(f"wallsong: {e}")
        rec.update(level)
        what = f"{store.rel(p)}/ (folder rule)" if os.path.isdir(p) else rec["path"]
        print(f"linked {what} -> {music_label(music)}")
    store.save()
    if a.download and music["kind"] == "url":
        _download(store, a, [music], a.paper[0])
    elif music_problem(music):
        print(f"warning: {music_problem(music)}", file=sys.stderr)


def cmd_unlink(store, a):
    for p in a.paper:
        _need_exists(p)
        try:
            ok = store.unlink(p)
        except ValueError as e:
            sys.exit(f"wallsong: {e}")
        print(f"unlinked {store.rel(p)}" if ok else f"no link for {store.rel(p)}")
    store.save()


def cmd_resolve(store, a):
    out = store.resolve(a.paper)
    store.save()                                    # a re-key found on the way is kept
    if a.json:
        _print_json(out)
    elif out["status"] == "ok":
        print(out["music"].get("path") or out["music"].get("url"))
    elif "reason" in out:                           # a missing song, or no such wallpaper
        print(out["reason"], file=sys.stderr)
    sys.exit({"ok": 0, "none": 1, "missing": 2}[out["status"]])


def cmd_list(store, a):
    rows = []
    for fp, rec in sorted(store.papers.items(), key=lambda kv: kv[1].get("path", "")):
        rows.append({
            "fingerprint": fp,
            "path": rec.get("path"),
            "exists": os.path.exists(store.abs(rec.get("path", ""))),
            "music": rec.get("music"),
            "problem": music_problem(rec.get("music", {})),
            "start": rec.get("start", 0.0),
            "volume": rec.get("volume", 1.0),
            "gain": gain_for(rec),
        })
    folders = store.data["folders"]
    if a.json:
        _print_json({"papers": rows, "folders": folders})
        return
    if not rows and not folders:
        print("no links yet")
    for r in rows:
        flag = "" if r["exists"] and not r["problem"] else "  (!)"
        print(f"{r['path']}  ->  {music_label(r['music'] or {})}{flag}")
    for key, rec in sorted(folders.items()):
        flag = "  (!)" if music_problem(rec.get("music", {})) else ""
        where = "every wallpaper" if key == "." else f"{key}/ (folder)"
        print(f"{where}  ->  {music_label(rec.get('music', {}))}{flag}")


def cmd_scan(store, a):
    report = store.scan()
    if not a.dry_run:
        store.save()
    print(f"kept {report['kept']}, moved {report['moved']}, re-keyed {report['rekeyed']}, "
          f"dropped {len(report['dropped'])}" + (" (dry run, nothing saved)" if a.dry_run else ""))
    for p in report["dropped"]:
        print(f"  dropped: {p}")


def cmd_play(store, a):
    """A plain default player: mpv, audio only, looping. No ducking (front ends do that)."""
    out = store.resolve(a.paper)
    store.save()
    if out["status"] != "ok":
        sys.exit(out.get("reason") or "no music for this wallpaper")
    if not shutil.which("mpv"):
        sys.exit("wallsong: mpv is needed to play")
    m = out["music"]
    target = os.path.expanduser(m["path"]) if m["kind"] == "file" else m["url"]
    start = float(out.get("start", 0.0)) + float(a.offset)
    os.execvp("mpv", ["mpv", "--no-video", "--loop-file=inf", "--really-quiet",
                      f"--start={start}", f"--volume={round(100 * float(out.get('volume', 1.0)))}",
                      *([f"--af=lavfi=[volume={out['gain']}dB]"] if "gain" in out else []),
                      f"--force-media-title={out['title']}", "--", target])


def _download(store, a, refs, where_for):
    """Download each URL reference once and point every record at the file."""
    failed = 0
    for ref in refs:
        dest = music_home(store, a, where_for(ref) if callable(where_for) else where_for)
        print(f"downloading {music_label(ref)} ...", flush=True)
        try:
            path, title = media.download_audio(ref["url"], dest)
        except (media.ToolMissing, RuntimeError) as e:
            print(f"  failed: {e}", file=sys.stderr)
            failed += 1
            continue
        new = music_ref(path)
        new["title"], new["source"] = title, ref["url"]
        n = store.replace_music(ref, new, measure(new))
        store.save()                                # keep each finished download
        print(f"  saved {new['path']} ({n} link{'s' if n != 1 else ''})")
    if failed:
        sys.exit(1)


def cmd_download(store, a):
    """URLs of the given papers/folders, or of every record when none are given."""
    owners = {}                                     # url -> a wallpaper or folder using it
    if a.paper:
        for p in a.paper:
            _need_exists(p)
            if os.path.isdir(p):
                rec = store.data["folders"].get(store.folder_key(p))
            else:
                rec = store.find(p)[1]
            if rec and rec["music"].get("kind") == "url":
                owners.setdefault(json.dumps(rec["music"], sort_keys=True), p)
    else:
        for kind, key, rec in store.records():
            if rec.get("music", {}).get("kind") == "url":
                owners.setdefault(json.dumps(rec["music"], sort_keys=True),
                                  store.abs(rec["path"]) if kind == "paper" else store.abs(key))
    store.save()
    if not owners:
        print("nothing to download (no links to URLs)")
        return
    refs = [json.loads(k) for k in owners]
    _download(store, a, refs, lambda ref: owners[json.dumps(ref, sort_keys=True)])


def cmd_extract(store, a):
    backup_root = None if a.no_backup else os.path.expanduser(a.backup or ORIGINALS)
    for video in a.video:
        _need_exists(video)
        name = store.rel(video)
        try:
            codec = media.audio_codec(video)
            if codec is None:
                print(f"{name}: no sound track, left alone")
                continue
            db = media.max_volume(video)
            silent = db <= media.SILENT_DB
            if a.dry_run:
                plan = ("silent track: would remove it" if silent
                        else f"sound ({codec}, peak {db:.1f} dB): would copy it to "
                             f"{music_home(store, a, video)}"
                             + ("" if a.keep_audio else " and remove it from the video"))
                print(f"{name}: {plan}")
                continue
            song = None if silent else media.copy_audio(video, music_home(store, a, video), codec)
            if silent and a.keep_audio:
                print(f"{name}: silent track, nothing to keep")
                continue
            backup = None
            if not a.keep_audio:
                rel_dir = os.path.dirname(name) if not os.path.isabs(name) else ""
                backup = media.strip_audio(
                    video, os.path.join(backup_root, rel_dir) if backup_root else None)
            if song:
                rec = store.link(video, song)       # after the strip: the new fingerprint
                rec.update(measure(rec["music"]))
                store.save()
            parts = [f"music -> {music_ref(song)['path']}" if song else "silent track removed"]
            if backup:
                parts.append(f"original kept in {backup}")
            elif not a.keep_audio:
                parts.append("sound removed")
            print(f"{name}: " + ", ".join(parts))
        except (media.ToolMissing, RuntimeError) as e:
            print(f"{name}: failed: {e}", file=sys.stderr)
            store.save()
            sys.exit(1)


def cmd_level(store, a):
    """Measure the loudness of linked songs that have no measurement yet (or all)."""
    targets = None
    if a.paper:
        targets = set()
        for p in a.paper:
            _need_exists(p)
            if os.path.isdir(p):
                targets.add(("folder", store.folder_key(p)))
            else:
                fp, rec, _ = store.find(p)
                if rec is not None:
                    targets.add(("paper", fp))
    cache, done = {}, 0
    for kind, key, rec in list(store.records()):
        if targets is not None and (kind, key) not in targets:
            continue
        if "lufs" in rec and not a.again:
            continue
        level = measure(rec.get("music", {}), cache)
        name = rec.get("path", key + "/")
        if not level:
            m = rec.get("music", {})
            why = ("a URL (download it first)" if m.get("kind") == "url"
                   else music_problem(m) or ("ffmpeg is needed" if not shutil.which("ffmpeg") else "unreadable"))
            print(f"{name}: not measured, {why}")
            continue
        rec.update(level)
        store.dirty = True
        done += 1
        print(f"{name}: {level['lufs']:.1f} LUFS, peak {level['peak']:.1f} dB, plays at {gain_for(rec):+.1f} dB")
    store.save()
    if done == 0:
        print("nothing to measure" + ("" if a.again else " (every song is measured; --again measures them anew)"))


def cmd_help(parsers, a):
    what = a.topic
    if what is None:
        print(helptext.overview())
    elif what in parsers:
        parsers[what].print_help()
    elif what in helptext.TOPICS:
        print(helptext.topic(what))
    else:
        sys.exit(f"wallsong: no command or topic called {what!r} (try `wallsong help`)")


# ------------------------------------------------------------------ parser
def build_parser():
    p = argparse.ArgumentParser(prog="wallsong", add_help=False)   # -h is handled in main()
    p.add_argument("--version", action="version", version=f"wallsong {__version__}")
    p.add_argument("--wallpapers", metavar="DIR", default=os.environ.get("WALLSONG_WALLPAPERS", DEFAULT_WALLPAPERS))
    # dest differs from link's MUSIC argument, which would otherwise overwrite it
    p.add_argument("--music", dest="music_dir", metavar="DIR", default=os.environ.get("WALLSONG_MUSIC", DEFAULT_MUSIC))
    sub = p.add_subparsers(dest="cmd", metavar="COMMAND")
    parsers = {}

    def command(name, fn):
        doc = helptext.COMMANDS[name]
        s = sub.add_parser(name, help=doc["summary"], description=f"{doc['summary']}.\n\n{doc['description']}",
                           epilog="examples:\n" + "\n".join("  " + ln for ln in doc["examples"].splitlines()),
                           formatter_class=argparse.RawDescriptionHelpFormatter)
        s.set_defaults(fn=fn)
        parsers[name] = s
        return s

    s = command("link", cmd_link)
    s.add_argument("paper", nargs="+", metavar="PAPER", help="wallpaper files or folders")
    s.add_argument("music", metavar="MUSIC", help="a music file or an http(s) URL")
    s.add_argument("--start", type=float, default=0.0, metavar="S", help="seconds to skip at the start of the music")
    s.add_argument("--volume", type=float, default=1.0, metavar="V", help="1.0 is unchanged, 0.5 is half")
    s.add_argument("--title", help="a name to show for a URL")
    s.add_argument("--download", action="store_true", help="save a URL as a local file right away")

    s = command("unlink", cmd_unlink)
    s.add_argument("paper", nargs="+", metavar="PAPER", help="wallpaper files or folders")

    s = command("resolve", cmd_resolve)
    s.add_argument("paper", metavar="PAPER")
    s.add_argument("--json", action="store_true", help="print the full answer as JSON")

    s = command("list", cmd_list)
    s.add_argument("--json", action="store_true", help="print JSON")

    s = command("scan", cmd_scan)
    s.add_argument("--dry-run", action="store_true", help="report only, save nothing")

    s = command("play", cmd_play)
    s.add_argument("paper", metavar="PAPER")
    s.add_argument("--offset", type=float, default=0.0, metavar="S", help="seconds already elapsed")

    s = command("download", cmd_download)
    s.add_argument("paper", nargs="*", metavar="PAPER", help="wallpapers or folders (default: every URL link)")

    s = command("extract", cmd_extract)
    s.add_argument("video", nargs="+", metavar="VIDEO")
    s.add_argument("--keep-audio", action="store_true", help="copy and link the sound but leave the video as it is")
    g = s.add_mutually_exclusive_group()
    g.add_argument("--backup", metavar="DIR", help="where originals go (default ~/.local/share/wallsong/originals)")
    g.add_argument("--no-backup", action="store_true", help="do not keep the original videos")
    s.add_argument("--dry-run", action="store_true", help="only report what would happen")

    s = command("level", cmd_level)
    s.add_argument("paper", nargs="*", metavar="PAPER", help="wallpapers or folders (default: every link)")
    s.add_argument("--again", action="store_true", help="measure songs that were measured before too")

    s = command("help", None)
    s.add_argument("topic", nargs="?", metavar="COMMAND|TOPIC")
    return p, parsers


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    p, parsers = build_parser()
    if "-h" in argv or "--help" in argv:            # -h anywhere: the command's help, or the list
        named = [w for w in argv if w in parsers]
        if named:
            parsers[named[0]].print_help()
        else:
            print(helptext.overview())
        return
    a = p.parse_args(argv)
    if a.cmd is None:                               # plain `wallsong`: the list
        print(helptext.overview())
        return
    if a.cmd == "help":
        cmd_help(parsers, a)
        return
    a.fn(Store(a.wallpapers), a)


if __name__ == "__main__":
    main()
