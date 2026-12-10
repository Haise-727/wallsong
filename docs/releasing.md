# Releasing a version

Each release goes to three places: a git tag on GitHub, PyPI (`pipx install
wallsong`) and the AUR (`yay -S wallsong`). The tests run on GitHub for every
push; the README badge shows the last result.

## Every release

1. Set the new version in `pyproject.toml` and `wallsong/__init__.py`, run the
   tests, commit and push.
2. Tag it and push the tag:

       git tag v0.5.1 && git push origin v0.5.1

3. On GitHub, Releases, "Draft a new release", pick the tag, write what changed,
   Publish. This starts `.github/workflows/release.yml`, which builds the package
   and uploads it to PyPI (after the one-time setup below).
4. Update the AUR package (below).

## One time: PyPI

1. Make an account on https://pypi.org and turn on two-factor sign-in.
2. Account settings, Publishing, "Add a new pending publisher" (GitHub tab):
   project name `wallsong`, owner `Haise-727`, repository `wallsong`, workflow
   `release.yml`, environment `pypi`.
3. On GitHub, the repository's Settings, Environments, "New environment", name
   it `pypi`. Nothing else is needed: no token, no password.

The first published release then creates the project on PyPI.

## One time: AUR

1. Make an account on https://aur.archlinux.org and add your SSH public key in
   "My Account".
2. Clone the (still empty) package repo and add the files:

       git clone ssh://aur@aur.archlinux.org/wallsong.git aur-wallsong
       cp packaging/aur/PKGBUILD aur-wallsong/
       cd aur-wallsong
       updpkgsums                         # real checksum instead of SKIP (pacman-contrib)
       makepkg -si                        # builds, runs the tests, installs: try it
       makepkg --printsrcinfo > .SRCINFO
       git add PKGBUILD .SRCINFO && git commit -m "wallsong 0.5.0" && git push

## Later AUR updates

In `aur-wallsong`: set `pkgver` (and `pkgrel=1`), then `updpkgsums`, `makepkg -si`,
`makepkg --printsrcinfo > .SRCINFO`, commit, push. Copy the PKGBUILD back to
`packaging/aur/` here so the two stay the same.
