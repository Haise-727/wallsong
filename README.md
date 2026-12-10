# wallsong

Remember which music belongs to which wallpaper.

wallsong keeps a small link file inside your wallpapers folder
(`.wallsong/links.json`). Each wallpaper is recognised by a fingerprint of its
content, so a wallpaper keeps its music when you move or rename it. If you edit it in
place (say, a colour grade) or edit and move it, wallsong still finds it by its old path
or file name and quietly updates the link.

Music is a file or a URL. wallsong does not duck, fade or sync anything itself: front
ends (a shell, a bar, a wallpaper script) ask it what to play and handle playback their
own way. A plain `play` command is included as a default.

```sh
wallsong link ~/Pictures/Wallpapers/Arknights/W.jpg ~/Music/Lunatic.m4a
wallsong resolve --json ~/Pictures/Wallpapers/Arknights/W.jpg   # exit 0 ok, 1 none, 2 missing
wallsong play ~/Pictures/Wallpapers/Arknights/W.jpg
wallsong list
wallsong scan            # after reorganising: re-key moved or edited wallpapers, drop gone ones
```

Requires Python 3.11+. `play` needs mpv. No Python dependencies.

Status: early. See `docs/PLAN.md`.
