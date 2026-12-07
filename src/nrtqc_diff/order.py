"""
A fixed row order for the published tables.

Polars gives ``group_by`` results in any order, and ``sort`` leaves rows tied
on its keys in any order too, so a table sorted on what matters to a reader
can still come out in another order on the next run. :func:`settled` sorts
on those keys first and then on every other column, so the same values always
give the same file.
"""

from typing import Sequence, Union

import polars as pl


def settled(
    frame: pl.DataFrame,
    by: Sequence[Union[str, pl.Expr]] = (),
    descending: Union[bool, Sequence[bool]] = False,
) -> pl.DataFrame:
    """
    ``frame`` sorted by ``by``, ties broken by every other column in turn.

    :param frame: The table.
    :param by: The order that matters, as column names or expressions.
    :param descending: For ``by``: one value for all, or one per key. The
                       other columns are ascending.
    :return: The rows in an order that depends on their values alone.
    """
    if frame.width == 0:
        return frame
    by = list(by)
    if isinstance(descending, bool):
        descending = [descending] * len(by)
    named = {key for key in by if isinstance(key, str)}
    rest = [column for column in frame.columns if column not in named]
    return frame.sort(
        by + rest,
        descending=list(descending) + [False] * len(rest),
        nulls_last=True,
        maintain_order=True,
    )
