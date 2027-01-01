"""wallsong command line.

Each command is a small function taking the store and the parsed arguments. The help
text of every command comes from helptext.py, which `wallsong help` prints too.
"""
import argparse
import json
import os
import shutil
import sys

from . import __version__, completion, helptext, media, player, spotify
from .store import BrokenStore, Store, find_song, gain_for, music_label, music_problem, music_ref

DEFAULT_WALLPAPERS = "~/Pictures/Wallpapers"
DEFAULT_MUSIC = "~/Music"
MUSIC_SUBDIR = "Wallpaper music"  # downloads and extracts go in <music>/<this>/<folder>/
# extract's default backup. Outside the wallpapers folder on purpose: wallpaper pickers
# that list every video under it would show the originals too.
ORIGINALS = os.path.join(os.environ.get("XDG_DATA_HOME") or "~/.local/share", "wallsong", "originals")


def _print_json(obj):
    json.dump(obj, sys.stdout, ensure_ascii=False, indent=1)
    sys.stdout.write("\n")


def _need_exists(path):
    if not os.path.exists(path):
        sys.exit(f"wallsong: not found: {path}")


def given_paper(path):
    """PATH as given, or with its escaped spaces undone when only that exists.

    waypaper hands post_command the path with every space as "\\ "; quoted, those
    backslashes stay in the name. Brackets or quotes in a name break it unquoted.
    """
    if not os.path.exists(path) and "\\ " in path:
        plain = path.replace("\\ ", " ")
        if os.path.exists(plain):
            return plain
    return path


def music_home(store, a, paper):
    """Where new music for PAPER goes: <music>/Wallpaper music/<its folder name>/."""
    base = os.path.join(os.path.expanduser(a.music_dir), MUSIC_SUBDIR)
    rel = store.rel(paper)
    if os.path.isabs(rel):  # outside the collection: no sub-folder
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


def cmd_link(store, a):
    for p in a.paper:
        _need_exists(p)
    if spotify.is_spotify(a.music):
        print("finding the Spotify song on YouTube ...", flush=True)
        try:
            music = spotify.resolve(a.music)
        except (ValueError, RuntimeError, OSError) as e:  # not a song, no match, offline
            sys.exit(f"wallsong: {e}")
        print(f"  {music['title']}: {music['url']}")
    else:
        music = music_ref(a.music)
        if music["kind"] == "url" and not a.no_check:
            title = _checked_title(music["url"])
            if title:
                music["title"] = title
    if music["kind"] == "url" and a.title:
        music["title"] = a.title
    level = measure(music)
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


def _checked_title(url):
    """Ask yt-dlp whether URL plays; its title, or "" when yt-dlp is not there."""
    print("checking the link ...", flush=True)
    try:
        return media.check_url(url)
    except media.ToolMissing:
        print("warning: yt-dlp is not installed, so the link was not checked "
              "(playing it needs yt-dlp too)", file=sys.stderr)
        return ""
    except RuntimeError as e:
        sys.exit(f"wallsong: cannot play that link: {e} (--no-check links it anyway)")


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
    out = store.resolve(given_paper(a.paper))
    store.save()  # a re-key found on the way is kept
    if a.json:
        _print_json(out)
    elif out["status"] == "ok":
        print(out["music"].get("path") or out["music"].get("url"))
    elif "reason" in out:  # a missing song, or no such wallpaper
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
    for p in report["unsure"]:
        print(f"  kept, unsure: {p} (several files have its name; link the right one again)")
    for p in report["away"]:
        print(f"  kept, out of reach: {p} (the folder it is in is on a drive that is not mounted)")
    for old, new in report["songs"]:
        print(f"  song moved: {old} -> {new}")


def mpv_command(out, offset=0.0):
    """The mpv command line that plays a resolve answer: audio only, looping, levelled."""
    m = out["music"]
    target = os.path.abspath(os.path.expanduser(m["path"])) if m["kind"] == "file" else m["url"]
    start = float(out.get("start", 0.0)) + float(offset)
    return ["mpv", "--no-video", "--loop-file=inf", "--quiet", "--msg-level=all=error",
            f"--audio-client-name={player.CLIENT}",
            f"--start={start}", f"--volume={round(100 * float(out.get('volume', 1.0)))}",
            *([f"--af=lavfi=[volume={out['gain']}dB]"] if "gain" in out else []),
            f"--force-media-title={out['title']}", "--", target]


def cmd_play(store, a):
    """A plain default player: mpv, audio only, looping. No ducking (front ends do that)."""
    out = store.resolve(given_paper(a.paper))
    store.save()
    if out["status"] != "ok":
        sys.exit(out.get("reason") or "no music for this wallpaper")
    if not shutil.which("mpv"):
        sys.exit("wallsong: mpv is needed to play")
    cmd = mpv_command(out, a.offset)
    os.execvp(cmd[0], cmd)


def cmd_switch(store, a):
    """The wallpaper changed: end the last song and play this one's in the background."""
    out = store.resolve(given_paper(a.paper))
    store.save()
    if out["status"] != "ok":
        player.stop()
        if "reason" in out:
            print(out["reason"], file=sys.stderr)
        sys.exit({"none": 1, "missing": 2}[out["status"]])
    if not shutil.which("mpv"):
        player.stop()
        sys.exit("wallsong: mpv is needed to play")
    # a video wallpaper kept running during the delay, so the music starts that much later
    player.replace(mpv_command(out, a.offset + a.delay), a.delay)
    print(f"playing {out['title']}" + (f" in {a.delay:g} s" if a.delay else ""))


def cmd_stop(store, a):
    print("stopped" if player.stop() else "nothing was playing")


def _download(store, a, refs, where_for):
    """Download each URL reference once and point every record at the file."""
    failed = 0
    for ref in refs:
        dest = music_home(store, a, where_for(ref) if callable(where_for) else where_for)
        print(f"downloading {music_label(ref)} ...", flush=True)
        try:
            # a Spotify match keeps the song's own name, not the YouTube upload's
            name = ref.get("title") if ref.get("source") else None
            path, title = media.download_audio(ref["url"], dest, name)
        except (media.ToolMissing, RuntimeError) as e:
            print(f"  failed: {e}", file=sys.stderr)
            failed += 1
            continue
        new = music_ref(path)
        new["title"], new["source"] = title, ref.get("source") or ref["url"]
        n = store.replace_music(ref, new, measure(new))
        store.save()  # keep each finished download
        print(f"  saved {new['path']} ({n} link{'s' if n != 1 else ''})")
    if failed:
        sys.exit(1)


def cmd_download(store, a):
    """URLs of the given papers/folders, or of every record when none are given."""
    owners = {}  # url -> a wallpaper or folder using it
    if a.paper:
        for p in a.paper:
            _need_exists(p)
            if os.path.isdir(p):
                rec = store.data["folders"].get(store.folder_key(p))
            else:
                rec = store.find(p)[1]
            if rec and rec.get("music", {}).get("kind") == "url":
                owners.setdefault(json.dumps(rec["music"], sort_keys=True), p)
    else:
        for kind, key, rec in store.records():
            if rec.get("music", {}).get("kind") == "url":
                owners.setdefault(json.dumps(rec["music"], sort_keys=True),
                                  store.abs(rec.get("path", "") if kind == "paper" else key))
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
                try:
                    backup = media.strip_audio(
                        video, os.path.join(backup_root, rel_dir) if backup_root else None)
                except (RuntimeError, OSError):
                    if song and os.path.exists(song):  # not linked: do not leave it behind
                        os.remove(song)
                    raise
            if song:
                rec = store.link(video, song)  # after the strip: the new fingerprint
                rec.update(measure(rec["music"]))
                store.save()
            parts = [f"music -> {music_ref(song)['path']}" if song else "silent track removed"]
            if backup:
                parts.append(f"original kept in {backup}")
            elif not a.keep_audio:
                parts.append("sound removed")
            print(f"{name}: " + ", ".join(parts))
        except (media.ToolMissing, RuntimeError, OSError) as e:
            print(f"{name}: failed, the video is unchanged: {e}", file=sys.stderr)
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


def _check_links(store):
    """Print what doctor finds in the links; returns the number of problems."""
    papers, folders = len(store.papers), len(store.data["folders"])
    print(f"links: {papers} wallpaper{'s' * (papers != 1)}, {folders} folder rule{'s' * (folders != 1)}")
    broken, unmeasured, urls = [], 0, 0
    for kind, key, rec in store.records():
        name = rec.get("path", key) if kind == "paper" else ("every wallpaper" if key == "." else key + "/")
        m = rec.get("music", {})
        if kind == "paper" and not os.path.exists(store.abs(rec.get("path", ""))):
            broken.append(f"{name}: the wallpaper is gone (`wallsong scan` drops or finds it)")
        elif music_problem(m):
            moved = m.get("kind") == "file" and find_song(m, store.music)
            broken.append(f"{name}: {music_problem(m)}"
                          + (f" (it is at {music_ref(moved)['path']} now; `wallsong scan` relinks it)" if moved else ""))
        elif m.get("kind") == "url":
            urls += 1
        elif "lufs" not in rec:
            unmeasured += 1
    for line in broken:
        print(f"  problem: {line}")
    if unmeasured:
        print(f"  {unmeasured} not measured yet: `wallsong level` makes them play equally loud")
    if urls:
        print(f"  {urls} play from the web: `wallsong download` keeps them working offline")
    if not (broken or unmeasured or urls):
        print("  all fine")
    return len(broken)


def cmd_doctor(store, a):
    """Check what wallsong needs and what is wrong with the links. Exit 1 on a problem."""
    problems = 0
    home = os.path.expanduser("~")
    short = lambda p: p.replace(home, "~", 1) if p.startswith(home) else p
    print(f"wallsong {__version__} on Python {sys.version.split()[0]}")

    print("\nprograms:")
    for prog, used_for, needed in (("mpv", "play, switch, URL playback", True),
                                   ("ffmpeg", "extract, level", False),
                                   ("ffprobe", "extract", False),
                                   ("yt-dlp", "download, URL playback", False)):
        where = shutil.which(prog)
        state = "ok" if where else ("MISSING" if needed else "not installed")
        problems += not where and needed
        print(f"  {prog:9}{state:15}{used_for}")

    print("\nfolders:")
    walls = store.root
    if os.path.isdir(walls):
        n = sum(1 for _ in store.wallpapers())
        print(f"  wallpapers  {short(walls)}  ({n} wallpaper{'s' * (n != 1)})")
    else:
        problems += 1
        print(f"  wallpapers  {short(walls)}  MISSING (use --wallpapers or WALLSONG_WALLPAPERS)")
    music = os.path.expanduser(a.music_dir)
    print(f"  music       {short(music)}" + ("" if os.path.isdir(music) else "  (not there yet)"))

    print()
    if a.broken_store:
        problems += 1
        print("links: the links file cannot be read")
        for line in a.broken_store.splitlines():
            print(f"  {line}")
    else:
        problems += _check_links(store)

    pid = player.current()
    print(f"\nplayer: {'running, PID ' + str(pid) if pid else 'not running'} (`switch` starts it)")
    print(f"\n{problems} problem{'s' * (problems != 1)} found" if problems else "\nnothing wrong")
    sys.exit(1 if problems else 0)


def cmd_completion(parsers, a):
    print(completion.script(a.shell, parsers))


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


def build_parser():
    p = argparse.ArgumentParser(prog="wallsong", add_help=False)  # -h is handled in main()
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
    s.add_argument("--no-check", action="store_true", help="link a URL without asking yt-dlp whether it plays")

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

    s = command("switch", cmd_switch)
    s.add_argument("paper", metavar="PAPER")
    s.add_argument("--offset", type=float, default=0.0, metavar="S", help="seconds already elapsed")
    s.add_argument("--delay", type=float, default=0.0, metavar="S",
                   help="wait this long first; a newer switch in the meantime cancels it")

    command("stop", cmd_stop)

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

    command("doctor", cmd_doctor)

    s = command("completion", None)
    s.add_argument("shell", choices=completion.SHELLS, metavar="SHELL", help=" or ".join(completion.SHELLS))

    s = command("help", None)
    s.add_argument("topic", nargs="?", metavar="COMMAND|TOPIC")
    return p, parsers


def main(argv=None):
    if os.name != "posix":
        sys.exit("wallsong: Windows is not supported yet (the player and the file locks "
                 "need Linux or another Unix)")
    argv = sys.argv[1:] if argv is None else list(argv)
    p, parsers = build_parser()
    if "-h" in argv or "--help" in argv:  # -h anywhere: the command's help, or the list
        named = [w for w in argv if w in parsers]
        if named:
            parsers[named[0]].print_help()
        else:
            print(helptext.overview())
        return
    a = p.parse_args(argv)
    if a.cmd is None:
        print(helptext.overview())
        return
    if a.cmd in ("help", "completion"):  # these need the parsers, not the store
        (cmd_help if a.cmd == "help" else cmd_completion)(parsers, a)
        return
    try:
        store = Store(a.wallpapers, a.music_dir)
        a.broken_store = None
    except BrokenStore as e:
        if a.cmd != "doctor":  # doctor reports it with the rest
            sys.exit(f"wallsong: {e}")
        store, a.broken_store = Store(a.wallpapers, a.music_dir, load=False), str(e)
    a.fn(store, a)


if __name__ == "__main__":
    main()
