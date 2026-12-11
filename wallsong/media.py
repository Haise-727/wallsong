"""Sound in video wallpapers, and music from URLs.

Everything here shells out: ffprobe/ffmpeg for video, yt-dlp for URLs. Nothing is
re-encoded: extracted sound is a stream copy, and a stripped video keeps its video
stream byte for byte (only the container is rewritten).
"""
import json
import os
import re
import shutil
import subprocess

# Container for a copied audio stream, by codec. Anything else goes in Matroska audio.
AUDIO_EXT = {"aac": ".m4a", "alac": ".m4a", "mp3": ".mp3", "opus": ".opus",
             "vorbis": ".ogg", "flac": ".flac"}

# A track whose loudest moment is below this is treated as silence (many wallpaper
# videos carry an empty track; true digital silence reads about -91 dB).
SILENT_DB = -50.0


class ToolMissing(RuntimeError):
    pass


def need(tool):
    if not shutil.which(tool):
        raise ToolMissing(f"{tool} is needed for this (install it and try again)")


def _run(cmd):
    """Run quietly; raise with ffmpeg's last lines on failure."""
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        tail = "\n".join((r.stderr or r.stdout).strip().splitlines()[-3:])
        raise RuntimeError(f"{os.path.basename(cmd[0])} failed: {tail}")
    return r


# ------------------------------------------------------------------ probing
def audio_codec(video):
    """Codec name of the first audio stream, or None when the video has no sound track."""
    need("ffprobe")
    r = _run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
              "stream=codec_name", "-of", "json", video])
    streams = json.loads(r.stdout or "{}").get("streams", [])
    return streams[0]["codec_name"] if streams else None


def max_volume(video):
    """Loudest sample of the first audio track in dB (ffmpeg volumedetect)."""
    need("ffmpeg")
    r = _run(["ffmpeg", "-hide_banner", "-nostats", "-i", video, "-map", "0:a:0",
              "-af", "volumedetect", "-f", "null", "-"])
    m = re.search(r"max_volume:\s*(-?[\d.]+|-inf) dB", r.stderr)
    if not m or m.group(1) == "-inf":
        return float("-inf")
    return float(m.group(1))


def loudness(path):
    """(integrated loudness in LUFS, sample peak in dBFS) of the first audio track.

    ffmpeg's ebur128 filter decodes the whole track: about a second for a song.
    """
    need("ffmpeg")
    r = _run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-map", "0:a:0",
              "-af", "ebur128=peak=sample", "-f", "null", "-"])
    summary = r.stderr[r.stderr.rfind("Summary:"):]
    i = re.search(r"I:\s*(-?[\d.]+|-inf) LUFS", summary)
    pk = re.search(r"Peak:\s*(-?[\d.]+|-inf) dBFS", summary)
    if not i or not pk or "inf" in (i.group(1), pk.group(1)):
        raise RuntimeError("no loudness (silent or unreadable)")
    return float(i.group(1)), float(pk.group(1))


# ------------------------------------------------------------------ editing
def unique_path(path):
    """PATH, or "name (2).ext" and so on when PATH is taken."""
    if not os.path.exists(path):
        return path
    stem, ext = os.path.splitext(path)
    n = 2
    while os.path.exists(f"{stem} ({n}){ext}"):
        n += 1
    return f"{stem} ({n}){ext}"


def copy_audio(video, dest_dir, codec):
    """Copy the first audio track into DEST_DIR, named after the video. Returns the path."""
    os.makedirs(dest_dir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(video))[0]
    dest = unique_path(os.path.join(dest_dir, stem + AUDIO_EXT.get(codec, ".mka")))
    _run(["ffmpeg", "-hide_banner", "-nostdin", "-i", video, "-map", "0:a:0", "-vn",
          "-c:a", "copy", dest])
    return dest


def strip_audio(video, backup_dir=None):
    """Remove every audio track from VIDEO in place.

    The stripped copy is written next to the video first. The original then moves to
    BACKUP_DIR (when given) and the copy takes its place, so the video is never missing
    or half written. Returns where the original went, or None.
    """
    folder, name = os.path.split(os.path.abspath(video))
    stem, ext = os.path.splitext(name)
    tmp = os.path.join(folder, f".{stem}.wallsong-strip{ext}")
    try:
        _run(["ffmpeg", "-hide_banner", "-nostdin", "-y", "-i", video, "-map", "0",
              "-map", "-0:a", "-c", "copy", "-map_metadata", "0", tmp])
        backup = None
        if backup_dir:
            os.makedirs(backup_dir, exist_ok=True)
            backup = unique_path(os.path.join(backup_dir, name))
            shutil.move(video, backup)
        try:
            os.replace(tmp, video)
        except OSError:
            if backup:                              # put the original back where it was
                shutil.move(backup, video)
            raise
        return backup
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


# ------------------------------------------------------------------ URLs
def check_url(url):
    """The title of what URL plays, or RuntimeError with yt-dlp's reason in plain words.

    Asked when a URL is linked, so a dead or private video is refused right away
    instead of failing silently the first time it should play.
    """
    need("yt-dlp")
    try:
        r = subprocess.run(["yt-dlp", "--simulate", "--no-playlist", "--no-warnings",
                            "--print", "%(title)s", url], capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        raise RuntimeError("yt-dlp got no answer within a minute (no internet?)")
    if r.returncode != 0:
        errors = [ln for ln in r.stderr.splitlines() if ln.startswith("ERROR:")]
        # "ERROR: [youtube] AAAAAAAAAAA: This video is unavailable" -> the last part
        reason = re.sub(r"^ERROR:\s*(\[[^\]]+\]\s*[^:]*:\s*)?", "", errors[-1]) if errors else ""
        raise RuntimeError(reason or "yt-dlp cannot read it")
    lines = r.stdout.strip().splitlines()
    return lines[-1] if lines else ""


def download_audio(url, dest_dir, name=None):
    """Download the best audio of URL into DEST_DIR with yt-dlp (no re-encode).

    Returns (path, title). The file is named NAME, or the title yt-dlp reports.
    """
    need("yt-dlp")
    os.makedirs(dest_dir, exist_ok=True)
    stem = name.replace("/", "-").replace("%", "%%") if name else "%(title)s"
    r = _run(["yt-dlp", "--no-playlist", "--no-progress", "-f", "bestaudio/best", "-x",
              "--no-overwrites", "-o", os.path.join(dest_dir, stem + ".%(ext)s"),
              "--print", "after_move:%(title)s\t%(filepath)s", url])
    lines = [ln for ln in r.stdout.splitlines() if "\t" in ln]
    if not lines:
        raise RuntimeError("yt-dlp did not report a file")
    title, path = lines[-1].split("\t", 1)
    if not os.path.isfile(path):
        raise RuntimeError(f"yt-dlp reported {path}, which does not exist")
    return path, name or title
