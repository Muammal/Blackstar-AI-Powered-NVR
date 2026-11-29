"""Black Star: access periods for people in the Face Library.

Each enrolled name may have a validity window. Names without an entry are
permanently authorized. The store is a small JSON file shared by the API
process (which writes it) and the face processor (which re-reads it whenever
the file changes on disk).

File format::

    {"Jane Doe": {"valid_from": 1767225600.0, "valid_until": 1767312000.0}}

Either bound may be null for an open-ended window.
"""

import json
import logging
import os
import threading
from typing import Any

from frigate.const import CONFIG_DIR

logger = logging.getLogger(__name__)

FACE_ACCESS_FILE = os.path.join(CONFIG_DIR, "face_access.json")

ACCESS_EXPIRED = "expired"
ACCESS_NOT_YET_VALID = "not_yet_valid"


def access_status(
    window: dict[str, Any] | None, now: float
) -> str | None:
    """Return None when authorized at ``now``, otherwise the reason it is not."""
    if not window:
        return None

    valid_from = window.get("valid_from")
    valid_until = window.get("valid_until")

    if valid_from is not None and now < float(valid_from):
        return ACCESS_NOT_YET_VALID

    if valid_until is not None and now >= float(valid_until):
        return ACCESS_EXPIRED

    return None


class FaceAccessStore:
    def __init__(self, path: str = FACE_ACCESS_FILE) -> None:
        self.path = path
        self._lock = threading.Lock()
        # (inode, mtime_ns, size): each write replaces the file, so this
        # changes even when two writes land within one mtime tick
        self._signature: tuple[int, int, int] | None = None
        self._data: dict[str, dict[str, Any]] = {}

    def _reload_if_changed(self) -> None:
        try:
            st = os.stat(self.path)
        except OSError:
            self._data, self._signature = {}, None
            return

        signature = (st.st_ino, st.st_mtime_ns, st.st_size)
        if signature == self._signature:
            return

        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            self._data = data if isinstance(data, dict) else {}
        except (OSError, ValueError) as e:
            logger.warning(f"Could not read face access file: {e}")
            self._data = {}

        self._signature = signature

    def all(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            self._reload_if_changed()
            return {k: dict(v) for k, v in self._data.items()}

    def get(self, name: str) -> dict[str, Any] | None:
        with self._lock:
            self._reload_if_changed()
            window = self._data.get(name)
            return dict(window) if window else None

    def status(self, name: str, now: float) -> str | None:
        return access_status(self.get(name), now)

    def _write(self) -> None:
        tmp = f"{self.path}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self._data, f, indent=2, sort_keys=True)
        os.replace(tmp, self.path)
        st = os.stat(self.path)
        self._signature = (st.st_ino, st.st_mtime_ns, st.st_size)

    def set(
        self, name: str, valid_from: float | None, valid_until: float | None
    ) -> None:
        """Set a window; both bounds None makes the person permanent."""
        with self._lock:
            self._reload_if_changed()

            if valid_from is None and valid_until is None:
                self._data.pop(name, None)
            else:
                self._data[name] = {
                    "valid_from": valid_from,
                    "valid_until": valid_until,
                }

            self._write()

    def rename(self, old: str, new: str) -> None:
        with self._lock:
            self._reload_if_changed()
            if old in self._data:
                self._data[new] = self._data.pop(old)
                self._write()

    def remove(self, name: str) -> None:
        with self._lock:
            self._reload_if_changed()
            if self._data.pop(name, None) is not None:
                self._write()
