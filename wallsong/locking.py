"""File locks, shared by the link store and the background player."""
import contextlib
import os

try:
    import fcntl
except ImportError:  # Windows; cli.main() refuses to run there
    fcntl = None


@contextlib.contextmanager
def locked(path):
    """Hold an exclusive lock on PATH (a folder, or a file made if missing).

    Waits while another wallsong holds it. Yields the open descriptor.
    """
    flags = os.O_RDONLY if os.path.isdir(path) else os.O_RDONLY | os.O_CREAT
    fd = os.open(path, flags, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield fd
    finally:
        os.close(fd)
