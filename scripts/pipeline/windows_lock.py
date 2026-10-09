"""Windows byte-range locks, automatically released by the OS on process exit."""
import errno
import msvcrt
import time
LOCK_EX, LOCK_NB, LOCK_UN = 1, 2, 4

def flock(handle, operation):
    handle.seek(0)
    if operation == LOCK_UN:
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        return
    # Locking a byte beyond EOF is supported; do not append on every acquisition.
    while True:
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            return
        except OSError as exc:
            if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise
            if operation & LOCK_NB:
                raise BlockingIOError(errno.EAGAIN, 'Resource is locked') from None
            time.sleep(0.25)
