# Releasing a version

A release goes to GitHub, to PyPI (`pipx install wallsong`) and, once the
package is there, to the AUR (`yay -S wallsong`). The tests run on
GitHub for every push to a branch; the README badge shows the last result.

## Every release

Pushing a version tag is the whole release: `.github/workflows/release.yml`
checks that the tag matches the version, runs the tests, uploads the package to
PyPI and creates the GitHub release. Nothing to click on GitHub.

1. Pick the number: the last part for fixes and small changes (0.6.1 to 0.6.2),
   the middle part for bigger features (0.6.2 to 0.7.0).
2. Set it in three places: `pyproject.toml`, `wallsong/__init__.py` and
   `pkgver` in `packaging/aur/PKGBUILD`.
3. Run the tests and check the README is current, then commit and push:

       python3 -m unittest discover -s tests
       python3 tools/readme.py --check

4. Write the release title and notes in a file: the first line is the title,
   then a blank line, then the notes in Markdown (no `#` headings: use bold).

       wallsong 0.6.1: a short hook

       What changed, for people reading the release page.

5. Tag with that file as the message and push the tag:

       git tag -a v0.6.1 -F notes.txt --cleanup=verbatim
       git push origin v0.6.1

   A plain `git tag v0.6.1` works too: the release is then titled
   "wallsong 0.6.1" and GitHub writes the notes from the commits.
6. Watch it in the Actions tab ("release", about two minutes), then check
   `pipx upgrade wallsong` and `wallsong --version`.
7. Update the AUR package (below), once it exists there.

If the release fails at "the tag matches the version", the number in
`pyproject.toml` and the tag differ: fix the file, delete the tag
(`git push --delete origin v0.6.1 && git tag -d v0.6.1`), then go from 3.
A version uploaded to PyPI can never be uploaded again, even after deleting it,
so a broken upload is fixed with the next number.

## PyPI setup (done 2026-12-11)

PyPI trusts the release workflow directly ("trusted publishing"), so no token is
stored anywhere. The settings, in case they need redoing: PyPI account,
Publishing, GitHub publisher with project `wallsong`, owner `Haise-727`,
repository `wallsong`, workflow `release.yml`, environment `pypi`; and on GitHub,
the repository's Settings, Environments, an environment named `pypi`.

## AUR (not set up yet)

AUR registration was closed on 2026-12-11. When it opens again: make an account
on https://aur.archlinux.org, add the SSH public key (`~/.ssh/id_ed25519.pub`)
in "My Account", and add this to `~/.ssh/config`:

    Host aur.archlinux.org
        IdentityFile ~/.ssh/id_ed25519
        User aur

Then the first upload:

    git clone ssh://aur@aur.archlinux.org/wallsong.git ~/Coding/aur-wallsong
    cd ~/Coding/aur-wallsong
    cp ~/Coding/Projects/wallsong/packaging/aur/PKGBUILD .
    updpkgsums                          # the real checksum instead of SKIP
    makepkg                             # builds and runs the tests
    makepkg --printsrcinfo > .SRCINFO
    git add PKGBUILD .SRCINFO && git commit -m "wallsong 0.6.1" && git push

Every later release, in `~/Coding/aur-wallsong`: copy the PKGBUILD over again (it
has the new `pkgver`), set `pkgrel=1`, then `updpkgsums`, `makepkg`,
`makepkg --printsrcinfo > .SRCINFO`, commit and push.
