"""No engine module may share a name with a standard-library module
(openspec: fix-engine-module-shadows-stdlib).

The edge runs the engine scripts with the engine directory first on sys.path, so a file such as
compression.py replaces the interpreter's own `compression` package (new in Python 3.14, imported by
gzip) and breaks the renderer on hosts running that version. The reserved list makes the check work
on older interpreters too, where sys.stdlib_module_names does not yet contain the newer names.
"""

import os
import sys
import unittest

ENGINE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Names added to the standard library in recent Python versions, plus the one that already bit us.
RESERVED = {"compression", "annotationlib", "string", "tomllib", "zoneinfo", "graphlib", "wsgiref"}


def engine_modules():
    names = set()
    for entry in os.listdir(ENGINE_DIR):
        path = os.path.join(ENGINE_DIR, entry)
        if entry.endswith(".py"):
            names.add(entry[:-3])
        elif os.path.isdir(path) and os.path.isfile(os.path.join(path, "__init__.py")):
            names.add(entry)
    return names


class NoStdlibShadowingTest(unittest.TestCase):
    def test_engine_modules_do_not_shadow_stdlib(self):
        stdlib = set(getattr(sys, "stdlib_module_names", set())) | RESERVED
        clashes = sorted(engine_modules() & stdlib)
        self.assertEqual(
            clashes, [],
            "engine modules shadow standard-library modules (rename them, e.g. site_<name>.py): %s" % clashes)


if __name__ == "__main__":
    unittest.main()
