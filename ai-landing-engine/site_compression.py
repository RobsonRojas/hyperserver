"""Pre-compressed variants for generated sites (openspec: productionize-runtime-p1, 2.1).

For every textual file larger than MIN_BYTES the renderer writes:
  <file>.gz  gzip (zlib, level 9)
  <file>.br  brotli (quality 11), made by the edge-host helper brotli_compress
Variants are removed again when the file becomes small or is no longer textual, so
no orphaned variant is ever served. The edge picks a variant from Accept-Encoding.

    python3 site_compression.py rebuild <output-dir>   # regenerate variants for existing sites
"""

from __future__ import annotations

import gzip
import os
import shutil
import subprocess
import sys

TEXTUAL = {".html", ".htm", ".css", ".js", ".json", ".svg", ".txt", ".xml"}
MIN_BYTES = 1024
VARIANT_SUFFIXES = (".gz", ".br")


def brotli_helper() -> str | None:
    """Path of the brotli_compress helper, or None when it is not built."""
    env = os.environ.get("BROTLI_HELPER")
    if env and os.path.isfile(env):
        return env
    here = os.path.dirname(os.path.abspath(__file__))
    for candidate in (
        os.path.join(here, "..", "edge-host", "brotli_compress"),
        os.path.join(here, "brotli_compress"),
    ):
        if os.path.isfile(candidate):
            return os.path.abspath(candidate)
    return shutil.which("brotli_compress")


def is_compressible(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in TEXTUAL and not path.endswith(VARIANT_SUFFIXES)


def remove_variants(path: str) -> None:
    for suffix in VARIANT_SUFFIXES:
        try:
            os.remove(path + suffix)
        except FileNotFoundError:
            pass


def write_variants(path: str) -> list[str]:
    """Writes the .gz and .br variants of one file. Returns the variant paths written."""
    if not is_compressible(path) or not os.path.isfile(path):
        return []
    size = os.path.getsize(path)
    if size < MIN_BYTES:
        remove_variants(path)
        return []
    with open(path, "rb") as fh:
        data = fh.read()
    written = []
    gz_path = path + ".gz"
    with open(gz_path, "wb") as fh:
        fh.write(gzip.compress(data, compresslevel=9, mtime=0))
    written.append(gz_path)
    helper = brotli_helper()
    br_path = path + ".br"
    if helper is None:
        try:
            os.remove(br_path)
        except FileNotFoundError:
            pass
    else:
        result = subprocess.run([helper, path, br_path], capture_output=True, check=False)
        if result.returncode == 0:
            written.append(br_path)
        else:
            try:
                os.remove(br_path)
            except FileNotFoundError:
                pass
    return written


def rebuild_tree(root: str) -> list[str]:
    """Regenerates variants for every compressible file under ``root``."""
    done: list[str] = []
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            path = os.path.join(dirpath, name)
            if is_compressible(path):
                done.extend(write_variants(path))
            elif path.endswith(VARIANT_SUFFIXES):
                base = path.rsplit(".", 1)[0]
                if not os.path.isfile(base) or os.path.getsize(base) < MIN_BYTES or not is_compressible(base):
                    os.remove(path)  # orphan
    return done


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "rebuild":
        generated = rebuild_tree(sys.argv[2])
        print(f"{len(generated)} variant(s) written")
        sys.exit(0)
    print("usage: site_compression.py rebuild <output-dir>", file=sys.stderr)
    sys.exit(64)
