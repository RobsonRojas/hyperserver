"""No two test files may default to the same TCP port: the suite runs in one CI job, and a clash shows up there as
"Address already in use" in a test that has nothing to do with the new one."""

import glob
import os
import re
import unittest
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
# <NAME>_PORT = int(os.environ.get("<ENV>", "<number>")) or <NAME>_PORT = <number>
_DEFAULT = re.compile(r"""^\s*([A-Z][A-Z0-9_]*PORT[A-Z0-9_]*)\s*=\s*(?:int\(\s*os\.environ\.get\(\s*["'][A-Z0-9_]+["']\s*,\s*["'](\d{4,5})["']\s*\)\s*\)|(\d{4,5}))\s*$""", re.M)


class PortHygiene(unittest.TestCase):
    def test_default_ports_are_unique_across_test_files(self):
        owners = defaultdict(set)
        for path in sorted(glob.glob(os.path.join(HERE, "test_*.py"))):
            if os.path.basename(path) == os.path.basename(__file__):
                continue
            with open(path, encoding="utf-8") as fh:
                for name, env_default, literal in _DEFAULT.findall(fh.read()):
                    port = int(env_default or literal)
                    if port >= 1024:
                        owners[port].add(f"{os.path.basename(path)}:{name}")
        clashes = {port: sorted(who) for port, who in owners.items() if len({w.split(':')[0] for w in who}) > 1}
        self.assertEqual(clashes, {}, "the same default port is used by more than one test file")

    def test_the_check_would_catch_a_clash(self):
        text = 'A_PORT = int(os.environ.get("X", "18999"))\nB_PORT = 18999\n'
        ports = [int(a or b) for _n, a, b in _DEFAULT.findall(text)]
        self.assertEqual(ports, [18999, 18999])


if __name__ == "__main__":
    unittest.main()
