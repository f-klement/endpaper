"""Where the image's `libyaz` is, how a binding loads it, and what a failed load says.

**Two bindings read it**: `z3950_yaz.py` (ZOOM, the Z39.50 client) and `iso2709_yaz.py`
(the MARC converter behind an ISO 2709 upload). Each is reached only through its own seam,
and neither may import the other, so the one fact both need lives here.

Loading is never done at import: a module importing this loads nothing, because every
machine the hermetic suite runs on has no YAZ.
"""

import ctypes
from collections.abc import Iterable
from typing import Any, Final

#: The library each binding loads, at the path the image puts it and nowhere else.
#:
#: **No setting, no environment variable and no search path can move it, deliberately.**
#: `ctypes.CDLL` runs a library's initialisers as it loads, so a path read from outside is
#: a switch that runs code in this process. A runtime setting would hand that switch to an
#: admin; an environment variable hands it to whoever sets the environment, who could
#: already `LD_PRELOAD`, so it would buy them nothing and cost a knob that has to be bounded,
#: documented and tested. A bare `libyaz.so.5` would ask the loader's search path, which is
#: the same switch spelled differently. **What is refused is a switch at run time, not a
#: second build**: a build that ships the library elsewhere, as a desktop bundle must,
#: changes this constant when it is built.
#:
#: **The prefix is fixed by the build rather than chosen here.** `docker/build-yaz.sh`
#: configures YAZ into `/opt/yaz` and libtool bakes that prefix into the binaries as their
#: RUNPATH, so the tree is not relocatable; the Dockerfile copies it to the same path.
#: `test_libyaz.py` reads both files and fails if either moves without this, and the image
#: smoke test loads the library from this path in the finished image, through each binding.
#:
#: Without the file, as in a run from source, a binding's caller degrades rather than
#: failing a request: a Z39.50 source is unreachable, and an ISO 2709 upload is refused
#: with a 400 that says the reader is not installed.
LIBRARY: Final = "/opt/yaz/lib/libyaz.so.5"

#: What to do about a library that will not load: the path is fixed, and a run from source
#: needs YAZ installed under it.
_NOT_LOADED: Final = "Path fixed in backend/libyaz.py; outside the image build YAZ with --prefix=/opt/yaz."

#: What to do about a library that loads without an entry point: it is a YAZ whose API
#: differs from the one a binding declares, so the prefix is not the remedy.
_NO_ENTRY_POINT: Final = "Another YAZ version: it lacks an entry point the binding declares."

#: One entry point a binding calls: its name, its return type and its argument types.
Signature = tuple[str, Any, list[Any]]


def load(signatures: Iterable[Signature], path: str = LIBRARY) -> Any:
    """The library at `path`, with every entry point in `signatures` declared.

    Raises the loader's `OSError` where the file will not load and `AttributeError` where it
    lacks a named entry point; `not_loaded` words either. **Every signature is declared**:
    ctypes defaults an undeclared return to `int`, which truncates a 64 bit pointer, and that
    failure is a segfault rather than an exception.
    """
    library = ctypes.CDLL(path)
    for name, restype, argtypes in signatures:
        function = getattr(library, name)
        function.restype = restype
        function.argtypes = argtypes
    return library


def not_loaded(error: Exception) -> str:
    """Why `load` failed and what to do about it, the loader's cause before the remedy.

    **The cause comes first** because a caller may cut the text, and the cause is what names
    what is wrong; musl's names the path as well.
    """
    remedy = _NO_ENTRY_POINT if isinstance(error, AttributeError) else _NOT_LOADED
    return f"library {LIBRARY} not loaded: {error}. {remedy}"
