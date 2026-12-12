import os
from pathlib import Path
import re
import stat
import sys
import tempfile


def pin(path, registry, digest):
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ValueError("Invalid image digest")
    source = path.read_text()
    pattern = rf"^( +image: +){re.escape(registry)}@sha256:[0-9a-f]{{64}}$"
    updated, count = re.subn(pattern, rf"\g<1>{registry}@{digest}", source, flags=re.MULTILINE)
    if count != 1:
        raise ValueError("Expected one pinned image in the installed Compose file")
    if updated == source:
        return
    metadata = path.stat()
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        candidate = Path(temporary.name)
    try:
        candidate.write_text(updated)
        os.chown(candidate, metadata.st_uid, metadata.st_gid)
        candidate.chmod(stat.S_IMODE(metadata.st_mode))
        os.replace(candidate, path)
    finally:
        candidate.unlink(missing_ok=True)


if __name__ == "__main__":
    pin(Path(sys.argv[1]), sys.argv[2], sys.argv[3])
