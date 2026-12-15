"""Under `--gate-shard K/N` a run keeps its share of pytest's own collection.

The hook is `_keep_this_shard` in `conftest.py`, which the merged gate reaches
through each backend shard's `--gate-shard`. These call it with stand ins for
the collected items and the configuration, over files of real sizes.
"""

from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from tests import conftest


def _items(root: Path) -> list[Any]:
    """Two tests in each of five files of five sizes, one of them below a subdirectory."""
    items = []
    for size, name in (
        (500, "test_a.py"),
        (400, "test_b.py"),
        (300, "deep/test_c.py"),
        (200, "x_test.py"),
        (100, "test_e.py"),
    ):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#" * size)
        items += [SimpleNamespace(path=path, nodeid=f"{name}::test_{n}") for n in (1, 2)]
    return items


def _shard(items: list[Any], asked: str | None) -> tuple[list[Any], list[Any]]:
    """What shard `asked` keeps of `items`, and what it deals away."""
    config = cast(
        pytest.Config, SimpleNamespace(getoption=lambda name: asked if name == "gate_shard" else None)
    )
    kept = list(items)
    away = conftest._keep_this_shard(config, kept)
    return kept, away


@pytest.mark.parametrize("shards", [1, 2, 3])
def test_every_collected_test_runs_in_exactly_one_shard(tmp_path: Path, shards: int) -> None:
    items = _items(tmp_path)
    ran = [item.nodeid for k in range(1, shards + 1) for item in _shard(items, f"{k}/{shards}")[0]]

    assert sorted(ran) == sorted(item.nodeid for item in items)


def test_a_file_s_tests_all_run_in_the_same_shard(tmp_path: Path) -> None:
    items = _items(tmp_path)
    files = [{item.path for item in _shard(items, f"{k}/2")[0]} for k in (1, 2)]

    assert files[0].isdisjoint(files[1])


def test_what_a_shard_deals_away_is_the_rest_of_the_collection(tmp_path: Path) -> None:
    """The coverage register counts it, so the whole run guard judges every file."""
    items = _items(tmp_path)
    kept, away = _shard(items, "1/2")

    assert sorted(item.nodeid for item in kept + away) == sorted(item.nodeid for item in items)
    assert kept
    assert away


def test_the_shards_take_about_equal_bytes(tmp_path: Path) -> None:
    """Sizes 500 400 300 200 100: largest first to the lighter hand gives 800 and 700."""
    items = _items(tmp_path)
    loads = sorted(
        sum({item.path: item.path.stat().st_size for item in _shard(items, f"{k}/2")[0]}.values())
        for k in (1, 2)
    )

    assert loads == [700, 800]


def test_a_run_without_the_option_keeps_everything(tmp_path: Path) -> None:
    items = _items(tmp_path)

    assert _shard(items, None) == (items, [])


@pytest.mark.parametrize("asked", ["0/2", "3/2", "2", "a/b", "1/0"])
def test_a_shard_that_is_not_k_of_n_is_refused(tmp_path: Path, asked: str) -> None:
    with pytest.raises(pytest.UsageError, match="--gate-shard takes K/N"):
        _shard(_items(tmp_path), asked)


def test_the_collection_hook_hands_the_register_what_it_dealt_away(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a sharded run fills it, so without this arm an unsharded run could
    not see the register lose the other shard's files."""
    items = _items(tmp_path)
    for item in items:
        item.iter_markers = lambda _name: []
    options = {"gate_shard": "1/2", "timeout": 0}
    config = cast(pytest.Config, SimpleNamespace(getoption=options.get))
    monkeypatch.setattr(conftest, "_DEALT_AWAY", [])
    kept = list(items)

    conftest.pytest_collection_modifyitems(config, kept)

    away = [item.nodeid for item in items if item not in kept]
    assert away
    assert sorted(item.nodeid for item in conftest._DEALT_AWAY) == sorted(away)
