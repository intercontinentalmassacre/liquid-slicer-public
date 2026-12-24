"""Platform-specific executable names and process-owned file locks."""
import os

ENGINE_NAME = 'liquid-slicer-engine.exe' if os.name == 'nt' else 'liquid-slicer-engine'

if os.name == 'nt':
    import errno
    import msvcrt
    import time

    def lock_exclusive(stream, *, blocking=True):
        # Lock the same byte in every handle. Windows allows locking past EOF.
        stream.seek(0)
        while True:
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                return
            except OSError as error:
                if error.errno not in (errno.EACCES, errno.EDEADLK, errno.EAGAIN):
                    raise
                if not blocking:
                    raise BlockingIOError(errno.EWOULDBLOCK, 'File is already locked') from error
                time.sleep(0.05)
else:
    import fcntl

    def lock_exclusive(stream, *, blocking=True):
        flags = fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB
        fcntl.flock(stream, flags)
