"""Restore a verified snapshot into an empty PVC; never overwrite existing state."""
import os
import shutil
import sqlite3
import tarfile
import tempfile
from contextlib import closing
from pathlib import Path, PurePosixPath


def restore(archive, target, scratch):
    target, scratch = Path(target), Path(scratch)
    if any(entry.name != "lost+found" for entry in target.iterdir()):
        raise ValueError("restore requires an empty target; existing data is never deleted")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir=scratch) as temporary:
        with tarfile.open(archive, "r:gz") as tar:
            for entry in tar.getmembers():
                parts = PurePosixPath(entry.name).parts
                if not parts or parts[0] != "home" or ".." in parts or entry.issym() or entry.islnk() or not (entry.isfile() or entry.isdir()):
                    raise ValueError("unsafe archive member")
            tar.extractall(temporary, filter="data")
        home = Path(temporary)/"home"
        if not (home/"config.yaml").is_file():
            raise ValueError("not a Hermes snapshot")
        for path in home.rglob("*"):
            if not path.is_file():
                continue
            with path.open("rb") as probe:
                is_sqlite = probe.read(16) == b"SQLite format 3\x00"
            if is_sqlite:
                with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as db:
                    if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                        raise ValueError("restored SQLite failed integrity check")
        # Failure during copy leaves partial state visible; it is deliberately not
        # auto-cleared on retry. Inspect/recover that target with explicit approval.
        # A non-root fsGroup member can write into a root-owned PVC directory,
        # but cannot copy its mode/timestamps. Preserve the mount root metadata.
        for entry in home.iterdir():
            destination = target / entry.name
            if entry.is_dir():
                shutil.copytree(entry, destination)
            else:
                shutil.copy2(entry, destination)
    print("Hermes restore complete; SQLite integrity verified. No credentials printed.")


if __name__ == "__main__":
    restore("/backup/hermes.tar.gz", "/data", "/backup")
