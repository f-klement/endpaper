"""Tests for backend/libyaz.py.

The suite holds no copy of YAZ, so what loads from `LIBRARY` is the image smoke test's. What
this file holds is that the path agrees with the build that puts the library there.
"""

from pathlib import Path

import libyaz
from tests.corpus import REPO


def executable_lines(path: Path) -> str:
    """A shell file or a Dockerfile without its comments, which quote the lines below."""
    return "\n".join(line for line in path.read_text().splitlines() if not line.lstrip().startswith("#"))


class TestTheLibraryPathIsWhereTheImagePutsIt:
    """`LIBRARY` is fixed, so the build and the copy have to agree with it.

    The prefix is written in three places, the recipe's `--prefix`, the Dockerfile's copy
    and `LIBRARY`, and libtool's RUNPATH means none of them can move alone. Each arm reads
    the executable lines only: a comment quoting the old line would otherwise keep it green.
    """

    PREFIX, _, NAME = libyaz.LIBRARY.rpartition("/lib/")

    def test_the_library_path_is_absolute(self):
        # A bare soname asks the loader's search path, which is a second way to choose
        # which code is loaded.
        assert libyaz.LIBRARY.startswith("/")
        assert self.NAME.startswith("libyaz.so.")

    def test_the_recipe_installs_yaz_under_that_prefix(self):
        recipe = executable_lines(REPO / "docker" / "build-yaz.sh")
        assert f"--prefix={self.PREFIX} " in recipe

    def test_the_runtime_subset_carries_that_library(self):
        recipe = executable_lines(REPO / "docker" / "build-yaz.sh")
        assert f"cp -a {self.PREFIX}/lib/{self.NAME}* /opt/yaz-runtime/lib/" in recipe

    def test_the_image_copies_the_subset_back_to_that_prefix(self):
        dockerfile = executable_lines(REPO / "Dockerfile")
        assert f"\nCOPY --from=yaz /opt/yaz-runtime {self.PREFIX}\n" in dockerfile
