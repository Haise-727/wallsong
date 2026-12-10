# Hooking wallsong to a wallpaper setter

Every setter needs one thing: run `wallsong switch` with the path of the new
wallpaper each time it changes.

```sh
wallsong switch /path/to/wallpaper --delay 2
```

`switch` stops the last song, then plays this wallpaper's song in the
background (or stays silent when it has none) and returns at once. `--delay 2`
waits two seconds first, and a newer switch in that time cancels it, so
cycling through wallpapers stays quiet and only the one you stop on plays.
Leave it out if you want the music at once.

The path has to be the wallpaper file itself (the one you linked), not a copy
the setter made. Set `WALLSONG_WALLPAPERS` if your wallpapers are not in
`~/Pictures/Wallpapers`.

## waypaper

In `~/.config/waypaper/config.ini`, under `[Settings]`:

```ini
post_command = wallsong switch "$wallpaper" --delay 2
```

Keep the double quotes. waypaper only escapes the spaces in the path, so a name
with brackets or an apostrophe ("Lilith (night).jpg") breaks without them;
wallsong undoes the escaped spaces itself.

## swww or awww

They have no hook, so set wallpapers through a small script and call that
instead of `swww img` (or `awww img`):

```sh
#!/bin/sh
# setwall: set a wallpaper and its music
swww img "$1" && wallsong switch "$1" --delay 2
```

The same goes for a script that picks a random wallpaper every few minutes:
add the `wallsong switch` line after its `swww img` line.

## hyprpaper

Same idea: after the `hyprctl hyprpaper` line that sets the wallpaper, add

```sh
wallsong switch "$wall" --delay 2
```

## mpvpaper (video wallpapers)

mpvpaper starts the video from the beginning, so start the music with it and
leave out the delay, or the two drift apart by that much:

```sh
mpvpaper -o "no-audio loop" '*' "$video" &
wallsong switch "$video"
```

`no-audio` keeps the video silent if it still has its own sound; better still,
run `wallsong extract` on it once, which moves that sound into a linked song.

## Variety

Variety runs `~/.config/variety/scripts/set_wallpaper` every time it sets a
wallpaper. Add this line near the end of that script:

```sh
wallsong switch "$3" --delay 2 &
```

Use `$3`, the original image. `$1` is a copy Variety made (with its effects
and clock drawn in), which wallsong does not know.

## feh, nitrogen or any other script

Wherever your script sets the wallpaper, add the `switch` line after it:

```sh
feh --bg-fill "$1" && wallsong switch "$1" --delay 2
```

## At login

Most setters restore the last wallpaper at login. Call `wallsong switch` with
that wallpaper from the same autostart line, or the music starts only after the
next change.

## Stopping

`wallsong stop` ends the music until the next switch. A wallpaper without a
song is silent anyway, so nothing else is needed when you pick one.
