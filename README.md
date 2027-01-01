# wallsong

[![tests](https://github.com/Haise-727/wallsong/actions/workflows/tests.yml/badge.svg)](https://github.com/Haise-727/wallsong/actions/workflows/tests.yml)
[![PyPI](https://img.shields.io/pypi/v/wallsong)](https://pypi.org/project/wallsong/)

Wallpaper music for Linux. Give a wallpaper its own song, and it plays when
that wallpaper is on screen. Works with mpvpaper, waypaper, swww/awww,
hyprpaper, Variety, feh or your own script.

## What it is for

* **Play music with a still wallpaper.** Link a song file or a URL to any
  picture. [Hook it to your wallpaper setter](#hook-it-to-your-wallpaper-setter)
  and the music changes with the wallpaper.
* **Separate the audio from a video wallpaper.** Your live wallpaper has sound
  built in and you want it muted, or kept as a music file. `wallsong extract`
  moves the sound out of the video.
* **Keep the song when files move.** Rename or reorganise your wallpapers and
  each one still has its music.

## How it works

You pick a song for a wallpaper once. wallsong keeps that link in a small file
inside your wallpapers folder (`.wallsong/links.json`) and tells any program
what to play when that wallpaper is shown. Wallpapers are recognised by a
fingerprint of their content, so a wallpaper keeps its song when you move it,
rename it, or even edit it. Songs are followed too when you move or rename
them inside your music folder.

It also handles the chores around wallpaper music:

* **Video wallpapers that come with sound.** `wallsong extract` copies the
  sound out into a music file (no re-encode), removes it from the video and
  links the two. Your wallpaper player can then stay muted while the music
  plays on its own and can be paused, faded or skipped.
* **Songs from the web.** Link a URL and play it as is, or let
  `wallsong download` save it as a local file with yt-dlp. A link is checked
  when you add it, so a dead or private video is turned away with the reason.
  A Spotify song link works too: it is matched to the same song on YouTube.
* **Songs at different volumes.** Every song file is measured once (EBU R128),
  so `play` and any front end can play them all equally loud.

wallsong does no fading or ducking itself. A desktop shell, bar or wallpaper
script asks `wallsong resolve --json` and plays the answer its own way. For
everything else, `wallsong switch` plays it in the background.

## Install

```sh
pipx install wallsong         # later: pipx upgrade wallsong
```

Or run it from a clone without installing:

```sh
git clone https://github.com/Haise-727/wallsong
ln -s "$PWD/wallsong/bin/wallsong" ~/.local/bin/wallsong
```

It needs Python 3.11 or newer, nothing else from PyPI. Built on Linux; on
Windows it does not start yet (the background player behind `switch` uses
Unix-only parts), and macOS is untested.

These programs are used when installed: **mpv** for playing, **ffmpeg** for
`extract` and `level`, **yt-dlp** for links (checking, playing, downloading,
Spotify matches). `wallsong doctor` checks all of it.

Tab completion: `wallsong help completion` has the line for bash, fish or zsh.

## Quick start

```sh
cd ~/Pictures/Wallpapers
wallsong link Arknights/W.jpg ~/Music/Lunatic.m4a      # one wallpaper
wallsong link Genshin "https://youtu.be/..."            # a whole folder
wallsong link Miku.mp4 "https://open.spotify.com/track/..." --download
wallsong extract --dry-run Live/*/*.mp4                 # what has sound?
wallsong extract Live/*/*.mp4                           # move it out and link it
wallsong play Arknights/W.jpg
wallsong list
wallsong doctor                                         # anything broken?
```

Run `wallsong` or `wallsong help` for the command list, and
`wallsong help COMMAND` for one command's options and examples.

## Hook it to your wallpaper setter

Run `wallsong switch` with the new wallpaper whenever it changes:

```sh
wallsong switch ~/Pictures/Wallpapers/Arknights/W.jpg --delay 2
```

It stops the last song and plays this one in the background, or stays silent
when the wallpaper has none. `--delay` keeps quick flicking through wallpapers
quiet. [docs/hooks.md](https://github.com/Haise-727/wallsong/blob/main/docs/hooks.md) has the line for waypaper, swww/awww,
hyprpaper, mpvpaper, Variety and feh.

Programs that want their own player (fades, ducking) read
`wallsong resolve --json PAPER` instead; `wallsong help json` describes it.
The [Ashura](https://github.com/Haise-727/ashura) desktop works this way, with
fades, ducking for other sound and a settings page for linking.

<!-- generated from wallsong/helptext.py by tools/readme.py: edit there -->

## Commands

### `wallsong link PAPER... MUSIC [--start S] [--volume V] [--title T] [--download] [--no-check]`

Give wallpapers (or a folder) their music.

```text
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
the song's source. Album and playlist links are refused.
```

```sh
wallsong link ~/Pictures/Wallpapers/Arknights/W.jpg ~/Music/Lunatic.m4a
wallsong link Arknights/*.jpg ~/Music/Arknights/theme.opus --start 12
wallsong link ~/Pictures/Wallpapers/Arknights "https://youtu.be/..." --download
wallsong link Anime/Miku.mp4 "https://open.spotify.com/track/..." --download
```

### `wallsong unlink PAPER...`

Remove the music of wallpapers (or a folder rule).

```text
The wallpaper is found the same way as everywhere else, so this works after a
move or an edit too. The music file itself is never touched.
```

```sh
wallsong unlink ~/Pictures/Wallpapers/Arknights/W.jpg
```

### `wallsong resolve PAPER [--json]`

What should play for a wallpaper.

```text
Prints the music file or URL. Exit status: 0 there is music, 1 no music
(silence is the right answer), 2 the music is linked but missing (a deleted
file, an unknown reference). Front ends should use --json; see
`wallsong help json`.

If the wallpaper was moved or edited, its record is updated on the way.
```

```sh
wallsong resolve ~/Pictures/Wallpapers/Arknights/W.jpg
wallsong resolve --json "$wallpaper"
```

### `wallsong list [--json]`

Every link and folder rule, problems marked (!).

```text
(!) means the wallpaper is gone or the music file is missing. Run
`wallsong scan` after reorganising your wallpapers to fix what can be fixed.
```

```sh
wallsong list
wallsong list --json | jq '.papers[] | select(.problem)'
```

### `wallsong scan [--dry-run]`

Follow moved wallpapers and songs, drop gone ones.

```text
Walks the whole wallpapers folder (skipping .wallsong and "low res"). Records
of moved wallpapers get their new path, edited ones get their new fingerprint,
and records whose wallpaper cannot be found any more are dropped. Song files
that moved are found again too ("song moved"). --dry-run prints the report
without saving anything. See `wallsong help matching`.
```

```sh
wallsong scan --dry-run
wallsong scan
```

### `wallsong play PAPER [--offset S]`

Play a wallpaper's music with mpv (plain, loops).

```text
A simple default player in the foreground: audio only, looping, at the
record's volume and levelled loudness (see `wallsong help level`), from its
start point plus --offset (seconds the wallpaper has already been shown, or a
video wallpaper's current time). It does not fade or duck; front ends that
want that run their own player from `resolve --json`. To play in the
background whenever the wallpaper changes, use `switch`.
```

```sh
wallsong play ~/Pictures/Wallpapers/Arknights/W.jpg --offset 3
```

### `wallsong switch PAPER [--offset S] [--delay S]`

Play a wallpaper's music in the background.

```text
The command to run from a wallpaper setter. It stops the song the last
switch started, then plays PAPER's music in the background (as `play` would)
and returns at once. A wallpaper without music leaves it silent.

--delay waits before starting, so flicking through wallpapers stays quiet:
each switch cancels the one before, and only the wallpaper you stay on plays.
The exit status is resolve's: 0 playing, 1 no music, 2 music missing.
docs/hooks.md has lines for waypaper, swww, hyprpaper, mpvpaper and more.
```

```sh
wallsong switch ~/Pictures/Wallpapers/Arknights/W.jpg
wallsong switch "$wallpaper" --delay 2           # in waypaper's post_command
```

### `wallsong stop`

Stop the music `switch` started.

```text
Ends the background player, if one is running.
```

```sh
wallsong stop
```

### `wallsong download [PAPER...]`

Save linked URLs as local files (yt-dlp).

```text
Downloads the music of the given wallpapers or folders, or of every link that
is still a URL when none are given. The best audio is saved without
re-encoding into <music>/Wallpaper music/<folder>/, named after its title.
Every record that used the URL then points at the file; the URL is kept as
"source" so it can be fetched again.
```

```sh
wallsong download
wallsong download ~/Pictures/Wallpapers/Arknights/W.jpg
```

### `wallsong extract VIDEO... [--keep-audio] [--backup DIR | --no-backup] [--dry-run]`

Move a video's own sound into a linked music file.

```text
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
it change. If a step fails, the video stays as it was and nothing is linked.
```

```sh
wallsong extract --dry-run ~/Pictures/Wallpapers/Live/*/*.mp4
wallsong extract ~/Pictures/Wallpapers/Live/Arknights/Lunatic.mp4
```

### `wallsong level [PAPER...] [--again]`

Measure songs' loudness so they all play equally loud.

```text
Wallpaper songs come from anywhere and their loudness differs a lot (27 dB
between a quiet piano piece and a mastered pop song is common). wallsong
measures each song once with ffmpeg (EBU R128) and keeps the result in its
link; `resolve` then reports a "gain" that brings the song to -18 LUFS,
never pushing its loudest moment above -1 dB. `play` applies it.

link, download and extract measure new songs by themselves. Run level for
links made before, or with --again after replacing a music file.
```

```sh
wallsong level
wallsong level --again ~/Pictures/Wallpapers/Arknights
```

### `wallsong doctor`

Check the setup and the links, say what to fix.

```text
Shows which of mpv, ffmpeg, ffprobe and yt-dlp are installed, whether the
wallpapers and music folders exist, and every link with a problem (a gone
wallpaper, a missing music file), plus songs not measured or not downloaded.
Exits 1 when it finds a problem, so scripts can use it too.
```

```sh
wallsong doctor
```

### `wallsong completion SHELL`

Print tab completion for bash, fish or zsh.

```text
Prints a completion script for commands, options, help topics and files.
Save it where your shell looks (examples), then open a new shell.
```

```sh
wallsong completion fish > ~/.config/fish/completions/wallsong.fish
wallsong completion bash > ~/.local/share/bash-completion/completions/wallsong
wallsong completion zsh > ~/.zfunc/_wallsong     # with ~/.zfunc in $fpath
```

## More

### How moved or edited wallpapers and songs are found

`wallsong help matching`

```text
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
exactly one file has it.
```

### Folder rules: one song for a whole folder

`wallsong help folders`

```text
`wallsong link <folder> <music>` gives a folder a rule. A wallpaper without a
record of its own plays the rule of its deepest folder that has one, so a rule
on "Arknights" covers "Arknights/Event/x.jpg" unless "Arknights/Event" has its
own. The wallpapers folder itself can have a rule too, a song for every
wallpaper that has nothing closer (`list` shows it as "every wallpaper", JSON
as the folder "."). Folder rules only work inside the wallpapers folder.
`resolve` reports "source": "folder" when a rule was used.
```

### The JSON that front ends read

`wallsong help json`

```text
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
fingerprint, path, exists, music, problem, start, volume and gain.
```

### Where wallsong keeps things

`wallsong help files`

```text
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
URL playback) when they are installed; nothing else.
```

<!-- end of generated part -->

## Where it is used

wallsong was made for [Ashura](https://github.com/Haise-727/ashura), which plays the
songs, fades them for other sound and lets you attach them in Settings.

## Development

```sh
python3 -m unittest discover -s tests     # extract tests run when ffmpeg is installed
python3 tools/readme.py                    # after editing wallsong/helptext.py
```

Pushing a version tag releases it to PyPI and GitHub; see
[docs/releasing.md](https://github.com/Haise-727/wallsong/blob/main/docs/releasing.md).

## Licence

MIT. wallsong never ships or hosts music; downloading is up to you and the
terms of the site you download from.
