"""Help for every command and topic.

One source for `wallsong help`, `wallsong help <command>`, `wallsong <command> -h`
and the README, so the three never disagree. Each command has a one line summary,
a synopsis for the command list, a longer description and examples.
"""
import re

OVERVIEW = """\
wallsong remembers which music belongs to which wallpaper.

Links live in <wallpapers>/.wallsong/links.json. A wallpaper is recognised by a
fingerprint of its content, so it keeps its music when you move or rename it.
Songs are followed the same way when they move inside the music folder."""

COMMANDS = {
    "link": {
        "synopsis": "link PAPER... MUSIC [--start S] [--volume V] [--title T] [--download] [--no-check]",
        "summary": "give wallpapers (or a folder) their music",
        "description": """\
MUSIC is a file or an http(s) URL. Every PAPER gets the same music and any
music it had before is replaced. A PAPER that is a folder gets a folder rule:
its wallpapers without music of their own play it.

A URL is played straight from the web unless you add --download, which saves
the audio with yt-dlp into <music>/Wallpaper music/<folder>/ and links that
file instead (see `wallsong help download`). yt-dlp checks a URL first: a dead
or private video is refused with the reason, and a working one is named after
its title (--title names it yourself, --no-check skips the check).

Spotify's own audio cannot be played (DRM), so a Spotify song link is matched
to the same song on YouTube: same artist and title, and a length within 8 s of
Spotify's, which keeps out live versions and loops. The Spotify link stays as
the song's source. Album and playlist links are refused.""",
        "examples": """\
wallsong link ~/Pictures/Wallpapers/Arknights/W.jpg ~/Music/Lunatic.m4a
wallsong link Arknights/*.jpg ~/Music/Arknights/theme.opus --start 12
wallsong link ~/Pictures/Wallpapers/Arknights "https://youtu.be/..." --download
wallsong link Anime/Miku.mp4 "https://open.spotify.com/track/..." --download""",
    },
    "unlink": {
        "synopsis": "unlink PAPER...",
        "summary": "remove the music of wallpapers (or a folder rule)",
        "description": """\
The wallpaper is found the same way as everywhere else, so this works after a
move or an edit too. The music file itself is never touched.""",
        "examples": "wallsong unlink ~/Pictures/Wallpapers/Arknights/W.jpg",
    },
    "resolve": {
        "synopsis": "resolve PAPER [--json]",
        "summary": "what should play for a wallpaper",
        "description": """\
Prints the music file or URL. Exit status: 0 there is music, 1 no music
(silence is the right answer), 2 the music is linked but missing (a deleted
file, an unknown reference). Front ends should use --json; see
`wallsong help json`.

If the wallpaper was moved or edited, its record is updated on the way.""",
        "examples": """\
wallsong resolve ~/Pictures/Wallpapers/Arknights/W.jpg
wallsong resolve --json "$wallpaper\"""",
    },
    "list": {
        "synopsis": "list [--json]",
        "summary": "every link and folder rule, problems marked (!)",
        "description": """\
(!) means the wallpaper is gone or the music file is missing. Run
`wallsong scan` after reorganising your wallpapers to fix what can be fixed.""",
        "examples": "wallsong list\nwallsong list --json | jq '.papers[] | select(.problem)'",
    },
    "scan": {
        "synopsis": "scan [--dry-run]",
        "summary": "follow moved wallpapers and songs, drop gone ones",
        "description": """\
Walks the whole wallpapers folder (skipping .wallsong and "low res"). Records
of moved wallpapers get their new path, edited ones get their new fingerprint,
and records whose wallpaper cannot be found any more are dropped. Song files
that moved are found again too ("song moved"). --dry-run prints the report
without saving anything. See `wallsong help matching`.""",
        "examples": "wallsong scan --dry-run\nwallsong scan",
    },
    "play": {
        "synopsis": "play PAPER [--offset S]",
        "summary": "play a wallpaper's music with mpv (plain, loops)",
        "description": """\
A simple default player in the foreground: audio only, looping, at the
record's volume and levelled loudness (see `wallsong help level`), from its
start point plus --offset (seconds the wallpaper has already been shown, or a
video wallpaper's current time). It does not fade or duck; front ends that
want that run their own player from `resolve --json`. To play in the
background whenever the wallpaper changes, use `switch`.""",
        "examples": "wallsong play ~/Pictures/Wallpapers/Arknights/W.jpg --offset 3",
    },
    "switch": {
        "synopsis": "switch PAPER [--offset S] [--delay S]",
        "summary": "play a wallpaper's music in the background",
        "description": """The command to run from a wallpaper setter. It stops the song the last
switch started, then plays PAPER's music in the background (as `play` would)
and returns at once. A wallpaper without music leaves it silent.

--delay waits before starting, so flicking through wallpapers stays quiet:
each switch cancels the one before, and only the wallpaper you stay on plays.
The exit status is resolve's: 0 playing, 1 no music, 2 music missing.
docs/hooks.md has lines for waypaper, swww, hyprpaper, mpvpaper and more.""",
        "examples": """\
wallsong switch ~/Pictures/Wallpapers/Arknights/W.jpg
wallsong switch "$wallpaper" --delay 2           # in waypaper's post_command""",
    },
    "stop": {
        "synopsis": "stop",
        "summary": "stop the music `switch` started",
        "description": "Ends the background player, if one is running.",
        "examples": "wallsong stop",
    },
    "download": {
        "synopsis": "download [PAPER...]",
        "summary": "save linked URLs as local files (yt-dlp)",
        "description": """\
Downloads the music of the given wallpapers or folders, or of every link that
is still a URL when none are given. The best audio is saved without
re-encoding into <music>/Wallpaper music/<folder>/, named after its title.
Every record that used the URL then points at the file; the URL is kept as
"source" so it can be fetched again.""",
        "examples": "wallsong download\nwallsong download ~/Pictures/Wallpapers/Arknights/W.jpg",
    },
    "extract": {
        "synopsis": "extract VIDEO... [--keep-audio] [--backup DIR | --no-backup] [--dry-run]",
        "summary": "move a video's own sound into a linked music file",
        "description": """\
For each video with a sound track:
  1. the track is copied (no re-encode) to <music>/Wallpaper music/<folder>/,
  2. the sound is removed from the video (the original moves to the backup
     folder first),
  3. the video is linked to the new file.

A track that is silent (loudest moment under -50 dB) is only removed, with
nothing to keep. A video without sound is left alone. --keep-audio copies
and links but leaves the video as it is.

Originals go to ~/.local/share/wallsong/originals/<folder>/ unless --backup
says otherwise; delete them once you have listened to the results.
--dry-run only reports what would happen.

The video file is rewritten, so a folder kept in git or a sync service sees
it change. If a step fails, the video stays as it was and nothing is linked.""",
        "examples": """\
wallsong extract --dry-run ~/Pictures/Wallpapers/Live/*/*.mp4
wallsong extract ~/Pictures/Wallpapers/Live/Arknights/Lunatic.mp4""",
    },
    "level": {
        "synopsis": "level [PAPER...] [--again]",
        "summary": "measure songs' loudness so they all play equally loud",
        "description": """\
Wallpaper songs come from anywhere and their loudness differs a lot (27 dB
between a quiet piano piece and a mastered pop song is common). wallsong
measures each song once with ffmpeg (EBU R128) and keeps the result in its
link; `resolve` then reports a "gain" that brings the song to -18 LUFS,
never pushing its loudest moment above -1 dB. `play` applies it.

link, download and extract measure new songs by themselves. Run level for
links made before, or with --again after replacing a music file.""",
        "examples": "wallsong level\nwallsong level --again ~/Pictures/Wallpapers/Arknights",
    },
    "doctor": {
        "synopsis": "doctor",
        "summary": "check the setup and the links, say what to fix",
        "description": """\
Shows which of mpv, ffmpeg, ffprobe and yt-dlp are installed, whether the
wallpapers and music folders exist, and every link with a problem (a gone
wallpaper, a missing music file), plus songs not measured or not downloaded.
Exits 1 when it finds a problem, so scripts can use it too.""",
        "examples": "wallsong doctor",
    },
    "completion": {
        "synopsis": "completion SHELL",
        "summary": "print tab completion for bash, fish or zsh",
        "description": """\
Prints a completion script for commands, options, help topics and files.
Save it where your shell looks (examples), then open a new shell.""",
        "examples": """\
wallsong completion fish > ~/.config/fish/completions/wallsong.fish
wallsong completion bash > ~/.local/share/bash-completion/completions/wallsong
wallsong completion zsh > ~/.zfunc/_wallsong     # with ~/.zfunc in $fpath""",
    },
    "help": {
        "synopsis": "help [COMMAND | TOPIC]",
        "summary": "this list, or the full help of a command or topic",
        "description": "Without an argument, lists every command and topic.",
        "examples": "wallsong help link\nwallsong help json",
    },
}

TOPICS = {
    "matching": ("how moved or edited wallpapers and songs are found", """\
Every record is keyed by the wallpaper's fingerprint: sha1 of the file size
plus its first and last MB (16 hex characters). The record also keeps the
wallpaper's path and file name as hints. A wallpaper is found by:

  1. the same fingerprint   moved or renamed: the path hint is updated
  2. the same path          edited in place: re-keyed to the new fingerprint
  3. the same file name     edited and moved: re-keyed, when exactly one
                            record whose wallpaper is gone has that name
                            (several: the one from a folder of the same
                            name; still several: none, never a guess)

`scan` keeps a link it cannot place for sure and says so ("kept, unsure").
Links into a folder whose drive is not mounted are kept too.

The old key is deleted when a record is re-keyed, so nothing piles up.

A song file is fingerprinted the same way when it is linked. If it is not at
its path any more, wallsong looks for it in the music folder (--music, below
every sub-folder) and in the folder it was in, and follows it there: moving or
renaming a song keeps its links. A song linked before 0.6.2 has no fingerprint
until the next resolve or scan; until then it is found by its file name, when
exactly one file has it."""),

    "folders": ("folder rules: one song for a whole folder", """\
`wallsong link <folder> <music>` gives a folder a rule. A wallpaper without a
record of its own plays the rule of its deepest folder that has one, so a rule
on "Arknights" covers "Arknights/Event/x.jpg" unless "Arknights/Event" has its
own. The wallpapers folder itself can have a rule too, a song for every
wallpaper that has nothing closer (`list` shows it as "every wallpaper", JSON
as the folder "."). Folder rules only work inside the wallpapers folder.
`resolve` reports "source": "folder" when a rule was used."""),

    "json": ("the JSON that front ends read", """\
`resolve --json PAPER` prints one object:

  {"status": "ok" | "none" | "missing",
   "music": {"kind": "file", "path": "~/Music/x.m4a"}
            or {"kind": "url", "url": "https://...", "title": "..."},
   "title": "name to show",
   "source": "paper" | "folder",
   "start": 0.0,           seconds to skip at the start of the music
   "volume": 1.0,          1.0 is unchanged
   "gain": -4.2,           dB that levels the song (only once it is measured)
   "found_by": "moved" | "path" | "name",   only when the record was updated
   "reason": "..."}        only for "missing" (and a gone wallpaper)

"none" has no music key. File paths may start with ~. The exit status matches
the status (0, 1, 2).

`list --json` prints {"papers": [...], "folders": {...}}; each paper has
fingerprint, path, exists, music, problem, start, volume and gain."""),

    "files": ("where wallsong keeps things", """\
<wallpapers>/.wallsong/links.json     the links (paths relative to <wallpapers>)
<wallpapers>/.wallsong/links.json.bak the links before the last save
~/.local/share/wallsong/originals/    videos as they were before `extract`
<music>/Wallpaper music/<folder>/     downloaded and extracted music

<wallpapers> is ~/Pictures/Wallpapers unless --wallpapers or WALLSONG_WALLPAPERS
says otherwise; <music> is ~/Music unless --music or WALLSONG_MUSIC does. Moving
the whole wallpapers folder keeps every link.

If links.json gets damaged (a sync conflict, a hand edit), every command says
so and changes nothing; fix it, or copy links.json.bak over it.

Needs Python 3.11+. Uses mpv (play), ffmpeg (extract) and yt-dlp (download and
URL playback) when they are installed; nothing else."""),
}


def short(synopsis):
    """A synopsis without its [--options], for the command list."""
    return re.sub(r"\s*\[-[^\]]*\]", "", synopsis)


def overview():
    """The text for `wallsong`, `wallsong help` and `wallsong -h`."""
    width = max(len(short(c["synopsis"])) for c in COMMANDS.values()) + 3
    lines = [OVERVIEW, "", "usage: wallsong [--wallpapers DIR] [--music DIR] COMMAND ...", "", "commands:"]
    for c in COMMANDS.values():
        lines.append(f"  {short(c['synopsis']):{width}}{c['summary']}")
    lines += ["", "topics (wallsong help TOPIC):"]
    for name, (summary, _) in TOPICS.items():
        lines.append(f"  {name:{width}}{summary}")
    lines += ["", "options:",
              f"  {'--wallpapers DIR':{width}}wallpapers folder (default ~/Pictures/Wallpapers)",
              f"  {'--music DIR':{width}}music folder (default ~/Music)",
              f"  {'--version':{width}}print the version",
              "", "Run `wallsong help COMMAND` for its options and examples."]
    return "\n".join(lines)


def topic(name):
    summary, text = TOPICS[name]
    return f"wallsong help {name}: {summary}\n\n{text}"
