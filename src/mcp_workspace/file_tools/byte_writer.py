"""Write raw bytes and executable bits the way ``git checkout`` writes files.

The temp file is created with an explicit mode (0o777 or 0o666) so the kernel
applies the process umask, as git does. ``os.umask()`` is never called: it is
process-wide and would race with other threads.
"""

import logging
import os
import secrets
from pathlib import Path

logger = logging.getLogger(__name__)

_EXEC_MODE = 0o777
_PLAIN_MODE = 0o666
_ALL_X = 0o111
_ALL_R = 0o444


def supports_exec_bit() -> bool:
    """Return True where ``os.chmod`` can set the executable bit (POSIX).

    Returns:
        False on Windows, True elsewhere.
    """
    return os.name != "nt"


def write_bytes_atomically(
    abs_path: Path, data: bytes, executable: bool, mode: int | None = None
) -> None:
    """Write data to abs_path via a temp file in the same directory.

    Missing parent directories are created. The temp file is created with mode
    0o777 (executable) or 0o666 so the kernel applies the umask, as git
    checkout does. The bytes are written unchanged: no newline handling.

    Args:
        abs_path: Absolute path of the destination file.
        data: Exact bytes to write.
        executable: Create the file with the executable bits (umask applied).
        mode: Exact permission bits of the file, umask not applied; replaces
            what ``executable`` would give. They are set before the swap, so
            the destination never has other permissions.

    Raises:
        OSError: If a directory, the temp file or the destination can't be
            written, or the mode can't be set.
    """  # noqa: DOC502  # OSError propagates from mkdir, os.open, chmod and replace
    parent = abs_path.parent
    parent.mkdir(parents=True, exist_ok=True)
    tmp = parent / f".{abs_path.name}.{secrets.token_hex(4)}.tmp"
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
    create_mode = mode
    if create_mode is None:
        create_mode = _EXEC_MODE if executable else _PLAIN_MODE
    # Outside the try: a failed O_EXCL open must not unlink a file it didn't create.
    fd = os.open(tmp, flags, create_mode)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        if mode is not None:
            # Gives back the bits the umask removed when the file was created
            os.chmod(tmp, mode)
        if os.name == "nt" and abs_path.exists():
            abs_path.unlink()
        os.replace(tmp, abs_path)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError as e:
            logger.warning("Failed to remove temporary file %s: %s", tmp, e)


def set_executable(abs_path: Path, executable: bool) -> bool:
    """Set or clear the x bits, derived from the existing r bits, in place.

    The file content is not rewritten. Each x bit is set where the matching r
    bit is set (0o640 becomes 0o750), as git does for an executable file.

    Args:
        abs_path: Absolute path of an existing file.
        executable: Set the x bits when True, clear them when False.

    Returns:
        True if the mode changed; False when unchanged or where the
        executable bit is not supported (Windows).

    Raises:
        OSError: If the file can't be stat'ed or chmod'ed.
    """  # noqa: DOC502  # OSError propagates from os.stat and os.chmod
    if not supports_exec_bit():
        return False
    current = os.stat(abs_path).st_mode
    exec_bits = ((current & _ALL_R) >> 2) if executable else 0
    new = (current & ~_ALL_X) | exec_bits
    if new == current:
        return False
    os.chmod(abs_path, new)
    return True
