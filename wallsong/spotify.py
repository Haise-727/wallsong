"""Spotify song links, played from YouTube.

Spotify's audio is DRM protected, so nothing can play or save it. What a song page
does give away, without signing in, is which song it is: title, artist and length
(its og: and music: meta tags). wallsong searches YouTube for "artist title" with
yt-dlp and takes the upload whose length matches, which keeps out live versions,
extended mixes and hour-long loops. If nothing is close enough, it says so rather
than link the wrong song.
"""
import html
import re
import time
import urllib.error
import urllib.request

from . import media

TRACK = re.compile(r"^(?:https?://open\.spotify\.com/(?:intl-[a-z-]+/)?track/|spotify:track:)([A-Za-z0-9]{22})")
OTHER = re.compile(r"^(?:https?://open\.spotify\.com/|spotify:)")

BRACKETS = re.compile(r"[()（）\[\]【】「」]")
BRACKETED = re.compile(r"[(（\[【「].*?[)）\]】」]")

MAX_OFF = 8          # seconds an upload may differ from Spotify's length
SEARCH = 8           # YouTube results to look at
# Versions nobody means by a plain song link, unless the song's own title says so
VARIANTS = ("live", "cover", "remix", "sped up", "slowed", "nightcore", "8d", "karaoke",
            "instrumental", "reverb", "mashup", "1 hour", "loop", "stage", "fancam", "concert",
            "performance", "dance practice", "ver.", "version", "reaction", "piano", "acoustic")


class NotASong(ValueError):
    pass


def is_spotify(url):
    return bool(OTHER.match(url))


def track_url(url):
    """The canonical song URL, or raise NotASong for albums, playlists and the like."""
    m = TRACK.match(url)
    if not m:
        raise NotASong("only Spotify song links work (open.spotify.com/track/...), "
                       "not albums, playlists or artists")
    return f"https://open.spotify.com/track/{m.group(1)}"


def fetch_page(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64)"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise RuntimeError("Spotify has no song at that link (check it in a browser)")
        raise RuntimeError(f"Spotify answered with an error ({e.code}); try again later")
    except (urllib.error.URLError, TimeoutError) as e:
        raise RuntimeError(f"could not reach Spotify (no internet?): {getattr(e, 'reason', e)}")


def song_info(page):
    """{"title", "artist", "duration"} from a song page's meta tags."""
    def meta(name):
        m = re.search(rf'<meta (?:property|name)="{re.escape(name)}" content="([^"]*)"', page)
        return html.unescape(m.group(1)) if m else ""
    title = meta("og:title")
    artist = meta("og:description").split(" · ")[0]     # "Artist · Album · Song · 1987"
    try:
        duration = int(meta("music:duration"))
    except ValueError:
        duration = 0
    if not title or not artist or not duration:
        raise RuntimeError("Spotify's page did not say which song this is")
    return {"title": title, "artist": artist, "duration": duration}


def search_youtube(query):
    """[(video id, seconds, title, channel)] for the first YouTube results.

    YouTube's search now and then answers with nothing for a query that works a
    second later, so an empty answer is asked once more.
    """
    media.need("yt-dlp")
    for attempt in range(2):
        r = media._run(["yt-dlp", "--flat-playlist", "--no-warnings",
                        "--print", "%(id)s\t%(duration)s\t%(title)s\t%(channel)s",
                        f"ytsearch{SEARCH}:{query}"])
        if r.stdout.strip():
            break
        time.sleep(1)
    out = []
    for line in r.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) == 4 and parts[1].replace(".", "", 1).isdigit():
            out.append((parts[0], float(parts[1]), parts[2], parts[3]))
    return out


def pick(info, results):
    """The result that is this song, or None. Closest length wins, with two weights:
    a version the song title does not ask for (live, remix...) only when nothing else
    fits, and the artist's own channel or YouTube's "Artist - Topic" audio counts as
    5 s closer, so it beats a fan upload that is a little nearer in length."""
    wanted = info["title"].lower()
    artist = info["artist"].lower()
    best, best_score = None, None
    for vid, secs, title, channel in results:
        off = abs(secs - info["duration"])
        if off > MAX_OFF:
            continue
        t = title.lower()
        score = off
        if any(v in t and v not in wanted for v in VARIANTS):
            score += 100
        if channel.lower().startswith(artist):        # "Artist", "Artist - Topic", "ARTIST OFFICIAL"
            score -= 5
        if best_score is None or score < best_score:
            best, best_score = (vid, secs, title, channel), score
    return best


def _queries(info):
    """What to search for, in turn: artist and title with brackets as spaces (brackets
    can make YouTube's search come back empty), then the title without its bracketed
    part ("セツナハナビ (Setsuna Hanabi)" is found as "セツナハナビ")."""
    def plain(text):
        return " ".join(BRACKETS.sub(" ", text).split())
    first = plain(info["artist"] + " " + info["title"])
    short = plain(info["artist"] + " " + BRACKETED.sub(" ", info["title"]))
    return [first] if short == first else [first, short]


def _search_all(queries):
    """The results of every query, each video once. With "audio" added, a search finds
    plain audio uploads, which have the studio length more often than videos do."""
    results, seen = [], set()
    for q in queries:
        for r in search_youtube(q):
            if r[0] not in seen:
                seen.add(r[0])
                results.append(r)
    return results


def resolve(url):
    """A music reference for a Spotify song link: its YouTube match, the song's name as
    the title and the Spotify link as the source."""
    song = track_url(url)
    info = song_info(fetch_page(song))
    match = None
    for query in _queries(info):
        match = pick(info, _search_all([query, f"{query} audio"]))
        if match:
            break
    if match is None:
        raise RuntimeError(f"no YouTube upload of {info['artist']} - {info['title']} "
                           f"has its length ({info['duration']} s); link a YouTube URL yourself")
    return {"kind": "url", "url": f"https://www.youtube.com/watch?v={match[0]}",
            "title": f"{info['artist']} - {info['title']}", "source": song}
