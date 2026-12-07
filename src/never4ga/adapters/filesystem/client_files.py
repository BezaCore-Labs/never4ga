"""ClientFileStore over the real filesystem.

Deliberately dull. The only judgement here is what counts as "not text": a
binary file is read as empty and named by `non_text_files`, so a caller can
leave it out by name rather than write it as an empty file.
"""

from __future__ import annotations

import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import Final

from never4ga.errors import Never4gaError

__all__ = ["FileSystemClientFileStore"]

_ENCODING: Final = "utf-8"
_DIRECTORY_MODE: Final = 0o755


class ClientFileStoreError(Never4gaError):
    """A client's own directory could not be read or written."""


class FileSystemClientFileStore:
    def exists(self, root: Path) -> bool:
        return root.exists() or root.is_symlink()

    def is_symlink(self, root: Path) -> bool:
        return root.is_symlink()

    def read_tree(self, root: Path) -> Mapping[str, str] | None:
        if not root.exists():
            return None
        if root.is_file():
            return {root.name: self._read(root)}
        files: dict[str, str] = {}
        for path in sorted(root.rglob("*")):
            if path.is_file():
                files[path.relative_to(root).as_posix()] = self._read(path)
        return files

    def non_text_files(self, root: Path) -> tuple[str, ...]:
        if not root.is_dir():
            return ()
        found: list[str] = []
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            try:
                path.read_text(encoding=_ENCODING)
            except UnicodeDecodeError:
                found.append(path.relative_to(root).as_posix())
            except OSError as error:
                raise ClientFileStoreError(f"cannot read {path}: {error}") from error
        return tuple(found)

    def write_file(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True, mode=_DIRECTORY_MODE)
        path.write_text(text, encoding=_ENCODING)

    def remove_tree(self, root: Path) -> None:
        if root.is_symlink() or root.is_file():
            root.unlink(missing_ok=True)
        elif root.is_dir():
            shutil.rmtree(root)

    def _read(self, path: Path) -> str:
        try:
            return path.read_text(encoding=_ENCODING)
        except UnicodeDecodeError:
            # Present, and not something we can compare or reproduce as text.
            return ""
        except OSError as error:
            raise ClientFileStoreError(f"cannot read {path}: {error}") from error
