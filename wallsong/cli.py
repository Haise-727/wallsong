"""wallsong command line."""
import argparse
import json
import os
import shutil
import sys

from . import __version__
from .store import Store, music_label, music_problem

DEFAULT_WALLPAPERS = "~/Pictures/Wallpapers"


def _print_json(obj):
    json.dump(obj, sys.stdout, ensure_ascii=False, indent=1)
    sys.stdout.write("\n")


def cmd_link(store, a):
    if not os.path.isfile(a.paper):
        sys.exit(f"wallsong: wallpaper not found: {a.paper}")
    rec = store.link(a.paper, a.music, a.start, a.volume)
    store.save()
    problem = music_problem(rec["music"])
    print(f"linked {rec['path']} -> {music_label(rec['music'])}")
    if problem:
        print(f"warning: {problem}", file=sys.stderr)


def cmd_unlink(store, a):
    if not os.path.isfile(a.paper):
        sys.exit(f"wallsong: wallpaper not found: {a.paper}")
    ok = store.unlink(a.paper)
    store.save()
    print("unlinked" if ok else "no link for that wallpaper")


def cmd_resolve(store, a):
    out = store.resolve(a.paper)
    store.save()                                    # a re-key found on the way is kept
    if a.json:
        _print_json(out)
    elif out["status"] == "ok":
        print(out["music"].get("path") or out["music"].get("url"))
    elif out["status"] == "missing":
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
        })
    if a.json:
        _print_json({"papers": rows, "folders": store.data["folders"]})
        return
    if not rows:
        print("no links yet")
    for r in rows:
        flag = "" if r["exists"] and not r["problem"] else "  (!)"
        print(f"{r['path']}  ->  {music_label(r['music'] or {})}{flag}")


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
                      f"--force-media-title={out['title']}", "--", target])


def main(argv=None):
    p = argparse.ArgumentParser(prog="wallsong", description="Remember which music belongs to which wallpaper.")
    p.add_argument("--version", action="version", version=f"wallsong {__version__}")
    p.add_argument("--wallpapers", default=os.environ.get("WALLSONG_WALLPAPERS", DEFAULT_WALLPAPERS),
                   help="the wallpapers folder; links live in its .wallsong folder (default %(default)s)")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("link", help="give a wallpaper its music (a file or a URL)")
    s.add_argument("paper"); s.add_argument("music")
    s.add_argument("--start", type=float, default=0.0, help="seconds to skip at the start of the music")
    s.add_argument("--volume", type=float, default=1.0, help="1.0 is unchanged")
    s.set_defaults(fn=cmd_link)

    s = sub.add_parser("unlink", help="remove a wallpaper's music"); s.add_argument("paper"); s.set_defaults(fn=cmd_unlink)

    s = sub.add_parser("resolve", help="what plays for a wallpaper (exit 0 ok, 1 none, 2 missing)")
    s.add_argument("paper"); s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_resolve)

    s = sub.add_parser("list", help="every link"); s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_list)

    s = sub.add_parser("scan", help="re-key moved or edited wallpapers, drop links whose wallpaper is gone")
    s.add_argument("--dry-run", action="store_true"); s.set_defaults(fn=cmd_scan)

    s = sub.add_parser("play", help="play a wallpaper's music with mpv (plain, no ducking)")
    s.add_argument("paper"); s.add_argument("--offset", type=float, default=0.0, help="seconds already elapsed")
    s.set_defaults(fn=cmd_play)

    a = p.parse_args(argv)
    a.fn(Store(a.wallpapers), a)


if __name__ == "__main__":
    main()
