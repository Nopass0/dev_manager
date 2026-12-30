"""Bounded local input helpers for the read-only release verifier."""

from contextlib import contextmanager
import os
import stat


@contextmanager
def open_regular(path, label):
    """Open a caller-supplied regular file, rejecting other file types.

    Recheck the open descriptor, not just the path. On systems supporting
    O_NONBLOCK, an intervening change to a pipe cannot block the open.
    This is not an immutable snapshot or permission to install anything.
    """
    if not stat.S_ISREG(path.stat().st_mode):
        raise ValueError(f"{label} must be a regular file")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError(f"{label} must be a regular file")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            yield stream
    finally:
        os.close(fd)
