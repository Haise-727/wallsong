"""Content fingerprints for wallpapers.

A wallpaper is recognised by its content, not its path, so moving or renaming it keeps
its music. The fingerprint is the sha1 of the file size plus its first and last MB,
cut to 16 hex characters. It matches Ashura's wallfx cache key on purpose, so both
agree on which file is which. Reading 2 MB costs a few milliseconds even for a large
video.
"""
import hashlib
import os

MB = 1 << 20


def fingerprint(path):
    st = os.stat(path)
    h = hashlib.sha1(str(st.st_size).encode())
    with open(path, "rb") as f:
        h.update(f.read(MB))
        if st.st_size > 2 * MB:
            f.seek(-MB, os.SEEK_END)
            h.update(f.read(MB))
    return h.hexdigest()[:16]
