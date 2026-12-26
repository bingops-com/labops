"""Create a checked, private snapshot, using SQLite's online backup API."""
import os
import shutil
import sqlite3
import tarfile
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

EXCLUDE = {"node_modules", ".venv", ".cache", "__pycache__", ".briefing-snapshots"}


def snapshot(source, output):
    source, output = Path(source), Path(output)
    output.mkdir(parents=True, exist_ok=True)
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="hermes-snapshot-", dir=output) as temporary:
        tree = Path(temporary) / "home"
        tree.mkdir()
        for root, dirs, files in os.walk(source, followlinks=False):
            dirs[:] = [d for d in dirs if d not in EXCLUDE and not (Path(root)/d).is_symlink()]
            for name in files:
                path = Path(root) / name
                if path.is_symlink() or not path.is_file() or name.endswith(("-wal", "-shm", ".lock", ".sock")):
                    continue
                destination = tree / path.relative_to(source)
                destination.parent.mkdir(parents=True, exist_ok=True)
                with path.open("rb") as probe:
                    is_sqlite = probe.read(16) == b"SQLite format 3\x00"
                if is_sqlite:
                    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)) as src, closing(sqlite3.connect(destination)) as dst:
                        src.backup(dst)
                        if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                            raise ValueError("SQLite integrity check failed")
                else:
                    # Credential rotation/config writes use atomic replacement; retry if changed.
                    for attempt in range(3):
                        before = path.stat()
                        shutil.copyfile(path, destination)
                        after = path.stat()
                        if (before.st_ino, before.st_size, before.st_mtime_ns) == (after.st_ino, after.st_size, after.st_mtime_ns):
                            break
                    else:
                        raise ValueError("file changed repeatedly during snapshot")
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%SZ")
        archive = output / "hermes.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            tar.add(tree, arcname="home", recursive=True)
        with tarfile.open(archive) as tar:
            if not any(member.name == "home/config.yaml" for member in tar.getmembers()):
                raise ValueError("Hermes configuration not present; refuse empty backup")
        (output / "stamp").write_text(stamp)
    print("Hermes snapshot complete; SQLite integrity checked. No credentials printed.")


if __name__ == "__main__":
    snapshot(os.environ.get("HERMES_SNAPSHOT_SOURCE", "/data"), os.environ.get("HERMES_SNAPSHOT_OUTPUT", "/backup"))
