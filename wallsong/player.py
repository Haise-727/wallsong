"""The background player behind `switch` and `stop`.

One player per user. Its PID sits in $XDG_RUNTIME_DIR/wallsong/player.pid; it is a
forked wallsong that waits out --delay and then becomes mpv (exec keeps the PID), so
the same file names it before and after. A switch kills the previous one first, which
is what makes rapid wallpaper changes safe: each one ends the last, and a waiting
player that is no longer the newest gives up instead of starting.

A PID is only killed if that process is still a wallsong one (its command line says
so), never a stranger that reused the number.
"""
import contextlib
import fcntl
import os
import signal
import time

CLIENT = "wallsong"     # mpv's --audio-client-name: the stream's name in PipeWire/Pulse


def _dir():
    base = os.environ.get("XDG_RUNTIME_DIR") or os.path.expanduser("~/.cache")
    path = os.path.join(base, "wallsong")
    os.makedirs(path, exist_ok=True)
    return path


def pidfile():
    return os.path.join(_dir(), "player.pid")


@contextlib.contextmanager
def _locked():
    """One switch at a time, so two at once cannot both leave a player running."""
    with open(os.path.join(_dir(), "player.lock"), "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield f


def _is_ours(pid):
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return b"wallsong" in f.read()
    except OSError:
        return False


def current():
    """The PID of the running player, or None."""
    try:
        with open(pidfile()) as f:
            pid = int(f.read().strip())
    except (OSError, ValueError):
        return None
    return pid if _is_ours(pid) else None


def _stop():
    pid = current()
    if pid:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGTERM)
    with contextlib.suppress(FileNotFoundError):
        os.remove(pidfile())
    return pid


def stop():
    """Stop the player; returns its PID, or None when nothing was playing."""
    with _locked():
        return _stop()


def replace(argv, delay=0.0):
    """Stop the player, then start mpv ARGV in the background after DELAY seconds.

    Returns the new player's PID. The child is detached (own session, no terminal),
    so a hook that runs `wallsong switch` returns at once and closing it does not end
    the music.
    """
    with _locked() as lock:
        _stop()
        ready_r, ready_w = os.pipe()
        pid = os.fork()
        if pid == 0:                                    # the player; never returns
            try:
                _become_player(lock, ready_r, ready_w, argv, delay)
            finally:
                os._exit(127)                           # exec failed, or anything raised
        os.close(ready_r)
        with open(pidfile(), "w") as f:
            f.write(f"{pid}\n")
        os.close(ready_w)                               # the child may go on now
        return pid


def _become_player(lock, ready_r, ready_w, argv, delay):
    lock.close()                                        # or the lock lasts while it waits
    os.close(ready_w)
    os.read(ready_r, 1)                                 # until the PID file names us
    os.close(ready_r)
    _detach()
    if delay > 0:
        time.sleep(delay)
    try:
        with open(pidfile()) as f:
            newest = int(f.read().strip()) == os.getpid()
    except (OSError, ValueError):
        newest = False
    if not newest:                                      # a later switch took over
        os._exit(0)
    os.execvp(argv[0], argv)


def _detach():
    os.setsid()
    os.chdir("/")
    null = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):
        os.dup2(null, fd)
    if null > 2:
        os.close(null)
