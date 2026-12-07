"""A published table's rows depend on their values alone."""

import polars as pl

from nrtqc_diff.order import settled

FRAME = pl.DataFrame(
    {
        "dataset_id": ["b", "a", "a", "a", "b"],
        "n": [1, 5, 5, 2, 1],
        "reason": ["x", "z", "y", None, "w"],
    }
)


def test_the_order_that_matters_comes_first():
    rows = settled(FRAME, ["dataset_id", "n"], descending=[False, True])
    assert rows["dataset_id"].to_list() == ["a", "a", "a", "b", "b"]
    assert rows["n"].to_list() == [5, 5, 2, 1, 1]


def test_ties_go_by_the_other_columns_whatever_the_input_order():
    rows = settled(FRAME, ["dataset_id", "n"], descending=[False, True])
    assert rows["reason"].to_list() == ["y", "z", None, "w", "x"]
    for seed in range(5):
        shuffled = FRAME.sample(fraction=1.0, shuffle=True, seed=seed)
        assert settled(shuffled, ["dataset_id", "n"], [False, True]).equals(rows)


def test_an_expression_can_order_and_every_column_still_breaks_ties():
    rank = pl.col("reason").replace_strict({"z": 0, "y": 1}, default=2)
    rows = settled(FRAME, [rank])
    assert rows["reason"].to_list()[:2] == ["z", "y"]
    assert rows.columns == FRAME.columns


def test_an_empty_table_passes_through():
    assert settled(pl.DataFrame()).width == 0
