"""Pack or restore the two exact publisher corpora for offline machines."""

import argparse
import io
import json
import zipfile
from pathlib import Path

from scripts.run_checkpoint import publish

from ..evidence import CACHE, ROOT, digest
from .checks import HERE


def frozen_files(role):
    if role not in {"agent", "evaluator"}:
        raise ValueError("Unknown corpus")
    data = (ROOT if role == "agent" else HERE).joinpath("editions.json").read_bytes()
    return data, sorted({r["sha256"] + ".pdf" for r in json.loads(data)})


def pack(role, cache):
    manifest, names = frozen_files(role)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for name in ["editions.json", *names]:
            raw = manifest if name == "editions.json" else (cache / name).read_bytes()
            if name != "editions.json" and digest(raw) + ".pdf" != name:
                raise ValueError("Changed frozen publisher document")
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, raw)
    return buffer.getvalue()


def restore(role, raw, cache):
    manifest, names = frozen_files(role)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if (
            sorted(z.namelist()) != sorted(["editions.json", *names])
            or z.read("editions.json") != manifest
        ):
            raise ValueError("Unexpected members or wrong corpus")
        objects = {name: z.read(name) for name in names}
        if any(digest(b) + ".pdf" != name for name, b in objects.items()):
            raise ValueError("Changed archive document")
    cache.mkdir(parents=True, exist_ok=True)
    for name, b in objects.items():
        publish(cache / name, b)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["pack", "restore"])
    p.add_argument("role", choices=["agent", "evaluator"])
    p.add_argument("archive", type=Path)
    p.add_argument("--cache", type=Path, default=CACHE)
    a = p.parse_args()
    if a.action == "pack":
        raw = pack(a.role, a.cache)
        a.archive.parent.mkdir(parents=True, exist_ok=True)
        publish(a.archive, raw)
    else:
        raw = a.archive.read_bytes()
        restore(a.role, raw, a.cache)
    print(digest(raw), a.archive)


if __name__ == "__main__":
    main()
