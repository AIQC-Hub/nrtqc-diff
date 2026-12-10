"""
Merged passes and upcasts: the tables of their Analyses page.

ctddump 0.41 keeps every profile it used to trim or drop for its passes, and
marks each one in ``cast_pass``: ``down``, ``up`` (an upcast kept as a
profile of its own) or ``mixed`` (two or more passes in one profile, kept
whole), with the tests that found a mixed one in ``mixed_by``. The analyses
file the last two under groups of their own (``ANALYSIS_GROUPS``), out of
the comparisons; this module says how many there are, where, what ctddump's
tests measured, and how nrtqclib's flags fall on them against downcasts.

The flag counts are one streaming pass per dataset that groups the
observations by a handful of keys (data mode, pass, paired or not), never
by profile, so its memory does not grow with the input.
"""

import os
from typing import Any, Dict, List

import polars as pl

from nrtqc_diff.config import BuildConfig, DatasetSpec
from nrtqc_diff.data_mode import (
    CAST_PASS_COLUMN,
    MIXED,
    MIXED_BY_COLUMN,
    PASS_REASON_COLUMN,
    PASS_REASONS,
    PASS_SEVERITY_COLUMN,
    UP,
)
from nrtqc_diff.flags import (
    STATUSES,
    is_one_of,
    item_columns,
    original_flag,
    status_predicates,
)
from nrtqc_diff.merge_test import merge_test_rules
from nrtqc_diff.order import settled

#: ctddump's per-profile pass marks, in the order the tables show them.
CAST_PASSES: List[str] = ["down", UP, MIXED]

#: ctddump's tests for a mixed profile, in the order ``mixed_by`` joins them:
#: the first three since 0.41, ``branches`` and ``dense`` since 0.42.
MIXED_TESTS: List[str] = ["stored", "repeat", "zigzag", "branches", "dense"]

#: ctddump's severities (0.42 on), in the order the tables show them.
PASS_SEVERITIES: List[str] = ["error", "warning"]

#: The settings and counts of ``markpass``'s summary
#: (``clean/markpass/<stem>.summary.tsv``), as written there.
MARKPASS_SETTINGS: List[str] = [
    "upcast",
    "repeat_min_share",
    "repeat_min_levels",
    "repeat_min_diff",
    "repeat_up",
    "zigzag_min_offset",
    "zigzag_min_run",
    "zigzag_max_smoothness",
    "branches_trend_levels",
    "branches_window",
    "branches_step",
    "branches_min_levels",
    "branches_min_sep",
    "branches_max_ratio",
    "branches_min_switch",
    "dense_min_ratio",
    "dense_min_irregularity",
    "dense_min_levels",
    "dense_min_profiles",
]
MARKPASS_COUNTS: List[str] = [
    "n_profiles",
    "n_down",
    "n_up",
    "n_mixed",
    "n_stored",
    "n_repeat",
    "n_zigzag",
    "n_branches",
    "n_dense",
    "n_platforms",
    "n_error",
    "n_warning",
]

#: Bins of the measures ``markpass`` lists per profile: the longest
#: zigzag run (levels), its smoothness, and the share of levels that repeat
#: a pressure with another temperature. Lower edges; the last bin is open.
MEASURE_BINS: Dict[str, List[float]] = {
    "zigzag_run": [0, 4, 6, 8, 10, 15, 20, 30, 50, 100],
    "zigzag_smoothness": [0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.75, 1.0, 1.5, 2.0],
    "repeat_share": [0.0, 0.02, 0.05, 0.1, 0.2, 0.3, 0.5, 0.75],
}

#: The keys a pair of a climb and its dive share: the upcast ctddump keeps
#: apart has its downcast's platform, time and position.
PAIR_KEYS: List[str] = [
    "dataset_id",
    "platform_code",
    "profile_timestamp",
    "longitude",
    "latitude",
]

PROFILE_KEYS: List[str] = ["platform_code", "profile_no"]
_DATASET_COLUMNS: List[str] = ["dataset_id", "region", "product", "label"]


def has_pass_marks(profiles: pl.DataFrame) -> bool:
    """Whether any profile carries ctddump's pass mark (ctddump 0.41 on)."""
    return (
        CAST_PASS_COLUMN in profiles.columns
        and profiles[CAST_PASS_COLUMN].is_not_null().any()
    )


def pass_profile_table(profiles: pl.DataFrame) -> pl.DataFrame:
    """
    The profiles nrtqclib tested per pass mark and, for a mixed one, per
    combination of tests.

    :param profiles: The classified profiles, datasets stacked, with
                     ``cast_pass``, ``mixed_by`` and ``n_obs``.
    :return: One row per dataset, ``cast_pass`` and ``mixed_by`` present:
             ``n_profiles``, ``n_obs``, ``n_platforms``; empty without marks.
    """
    if not has_pass_marks(profiles):
        return pl.DataFrame()
    order = {p: i for i, p in enumerate(CAST_PASSES)}
    return (
        profiles.filter(pl.col(CAST_PASS_COLUMN).is_not_null())
        .group_by(*_DATASET_COLUMNS, CAST_PASS_COLUMN, MIXED_BY_COLUMN)
        .agg(
            pl.len().cast(pl.Int64).alias("n_profiles"),
            pl.col("n_obs").sum().cast(pl.Int64).alias("n_obs"),
            pl.col("platform_code").n_unique().cast(pl.Int64).alias("n_platforms"),
        )
        .with_columns(
            pl.col(CAST_PASS_COLUMN)
            .replace_strict(order, default=len(order))
            .alias("_order")
        )
        .sort("dataset_id", "_order", MIXED_BY_COLUMN)
        .drop("_order")
    )


def _has_test(test: str) -> pl.Expr:
    """Whether ``mixed_by`` names the test."""
    return pl.col(MIXED_BY_COLUMN).fill_null("").str.split("+").list.contains(test)


def pass_platform_table(profiles: pl.DataFrame) -> pl.DataFrame:
    """
    The platforms with an upcast or a mixed profile, per dataset.

    :param profiles: The classified profiles, datasets stacked.
    :return: One row per dataset and platform: ``n_profiles`` (all of the
             platform's), ``n_up``, ``n_mixed`` and the mixed ones per test
             (``n_stored`` to ``n_dense``), ctddump's errors and warnings
             (``n_error``, ``n_warning``, zero before 0.42), with the first
             and last date of the marked ones; sorted by marked profiles.
             Empty without marks.
    """
    if not has_pass_marks(profiles):
        return pl.DataFrame()
    marked = pl.col(CAST_PASS_COLUMN).is_in([UP, MIXED])
    mixed = pl.col(CAST_PASS_COLUMN) == MIXED
    when = (
        pl.col("profile_timestamp") if "profile_timestamp" in profiles.columns else None
    )
    aggregations = [
        pl.len().cast(pl.Int64).alias("n_profiles"),
        (pl.col(CAST_PASS_COLUMN) == UP).sum().cast(pl.Int64).alias("n_up"),
        mixed.sum().cast(pl.Int64).alias("n_mixed"),
        *[
            (mixed & _has_test(t)).sum().cast(pl.Int64).alias(f"n_{t}")
            for t in MIXED_TESTS
        ],
        *[
            (
                (pl.col(PASS_SEVERITY_COLUMN) == severity).fill_null(False).sum()
                if PASS_SEVERITY_COLUMN in profiles.columns
                else pl.lit(0)
            )
            .cast(pl.Int64)
            .alias(f"n_{severity}")
            for severity in PASS_SEVERITIES
        ],
    ]
    if when is not None:
        # A date as text, whether the time came as a datetime or as text.
        if profiles.schema["profile_timestamp"] == pl.Utf8:
            day = when.str.slice(0, 10)
        else:
            day = when.cast(pl.Date).cast(pl.Utf8)
        aggregations += [
            day.filter(marked).min().alias("first_date"),
            day.filter(marked).max().alias("last_date"),
        ]
    return (
        profiles.group_by(*_DATASET_COLUMNS, "platform_code")
        .agg(aggregations)
        .filter((pl.col("n_up") + pl.col("n_mixed")) > 0)
        .with_columns((pl.col("n_up") + pl.col("n_mixed")).alias("_marked"))
        .sort("dataset_id", "_marked", "platform_code", descending=[False, True, False])
        .drop("_marked")
    )


def pass_severity_table(profiles: pl.DataFrame) -> pl.DataFrame:
    """
    The profiles ctddump calls an error or a warning, per dataset, by pass
    mark and reason: whether the file's direction marks describe the
    profile's passes (ctddump 0.42 on).

    The reason is ctddump's ``+`` joined codes as written, so a profile
    counts once; the page splits them when it needs a code alone.

    :param profiles: The classified profiles, datasets stacked.
    :return: One row per dataset, ``pass_severity``, ``cast_pass`` and
             ``pass_reason``: ``n_profiles``, ``n_obs``, ``n_platforms``;
             empty when no profile has a severity.
    """
    if (
        PASS_SEVERITY_COLUMN not in profiles.columns
        or profiles[PASS_SEVERITY_COLUMN].is_null().all()
    ):
        return pl.DataFrame()
    severity = {s: i for i, s in enumerate(PASS_SEVERITIES)}
    passes = {p: i for i, p in enumerate(CAST_PASSES)}
    return (
        profiles.filter(pl.col(PASS_SEVERITY_COLUMN).is_not_null())
        .group_by(
            *_DATASET_COLUMNS,
            PASS_SEVERITY_COLUMN,
            CAST_PASS_COLUMN,
            PASS_REASON_COLUMN,
        )
        .agg(
            pl.len().cast(pl.Int64).alias("n_profiles"),
            pl.col("n_obs").sum().cast(pl.Int64).alias("n_obs"),
            pl.col("platform_code").n_unique().cast(pl.Int64).alias("n_platforms"),
        )
        .with_columns(
            pl.col(PASS_SEVERITY_COLUMN)
            .replace_strict(severity, default=len(severity))
            .alias("_severity"),
            pl.col(CAST_PASS_COLUMN)
            .replace_strict(passes, default=len(passes))
            .alias("_pass"),
        )
        .sort(
            "dataset_id",
            "_severity",
            "_pass",
            "n_profiles",
            descending=[False, False, False, True],
        )
        .drop("_severity", "_pass")
    )


def dive_climb_pairs(profiles: pl.DataFrame) -> pl.DataFrame:
    """
    The upcasts kept apart paired with their own downcast: the one ``down``
    profile of the same dataset, platform, time and position. An upcast
    with no such downcast, or more than one, is left unpaired.

    :param profiles: The classified profiles, datasets stacked, with the
                     columns of :data:`PAIR_KEYS`.
    :return: ``dataset_id`` and both profiles' keys (``profile_no`` of the
             upcast, ``profile_no_down`` of the downcast).
    """
    empty = pl.DataFrame(
        schema={
            "dataset_id": pl.Utf8,
            "platform_code": pl.Utf8,
            "profile_no": pl.Int64,
            "profile_no_down": pl.Int64,
        }
    )
    if not has_pass_marks(profiles) or not set(PAIR_KEYS) <= set(profiles.columns):
        return empty
    keys = [*PAIR_KEYS, "profile_no"]
    up = profiles.filter(pl.col(CAST_PASS_COLUMN) == UP).select(keys)
    down = profiles.filter(pl.col(CAST_PASS_COLUMN) == "down").select(keys)
    pairs = up.join(down, on=PAIR_KEYS, how="inner", suffix="_down")
    single = pairs.filter(
        pl.len().over("dataset_id", "platform_code", "profile_no") == 1,
        pl.len().over("dataset_id", "platform_code", "profile_no_down") == 1,
    )
    return single.select(
        "dataset_id",
        "platform_code",
        pl.col("profile_no").cast(pl.Int64),
        pl.col("profile_no_down").cast(pl.Int64),
    )


def pass_flag_tables(
    scan: pl.LazyFrame,
    profiles: pl.DataFrame,
    pairs: pl.DataFrame,
    dataset: DatasetSpec,
    config: BuildConfig,
) -> Dict[str, pl.DataFrame]:
    """
    How the flags fall on one dataset's levels by pass mark, at sea.

    Profiles on land are left out, as in every comparison. Each profile is
    keyed by its declared data mode (``data_mode``: ``nrt``, ``delayed`` or
    ``unknown``, as its files have it; the estimate is left aside), its pass
    mark, and whether it is one of a climb and dive pair
    (:func:`dive_climb_pairs`), so the page can compare the levels of the
    "NRT only" group with and without the pass groups, and a climb with its
    own dive.

    :param scan: The dataset's NRT QC output.
    :param profiles: The dataset's classified profiles.
    :param pairs: The dataset's climb and dive pairs.
    :param dataset: The dataset.
    :param config: The build configuration.
    :return: ``passes_status``: per data mode, pass, ``paired`` and
             variable, the levels with a value (``n_obs``) and per
             agreement category (``n_{status}``); and ``passes_items``: per
             the same keys and nrtqclib item, the levels with a value it
             fails (``n_flagged``) and those the input does not flag bad
             (``n_flagged_only``). Empty without pass marks.
    """
    if not has_pass_marks(profiles):
        return {}
    names = scan.collect_schema().names()
    paired_keys = pl.concat(
        [
            pairs.select("platform_code", "profile_no"),
            pairs.select(
                "platform_code", pl.col("profile_no_down").alias("profile_no")
            ),
        ]
    ).with_columns(pl.lit(True).alias("paired"))
    keys = (
        profiles.filter(~pl.col("land"))
        .select(
            pl.col("platform_code").cast(pl.Utf8),
            pl.col("profile_no").cast(pl.Int64),
            pl.col("data_mode").alias("_mode"),
            pl.col(CAST_PASS_COLUMN).alias("_pass"),
        )
        .join(paired_keys, on=["platform_code", "profile_no"], how="left")
        .with_columns(pl.col("paired").fill_null(False))
    )
    by = ["_mode", "_pass", "paired"]
    variables = [v.name for v in config.variables]
    status_aggs: List[pl.Expr] = []
    item_aggs: List[pl.Expr] = []
    items: Dict[str, List[str]] = {}
    for variable in config.variables:
        name = variable.name
        present = pl.col(name).cast(pl.Float64, strict=False)
        present = present.is_not_null() & present.is_not_nan()
        status_aggs.append(present.sum().cast(pl.Int64).alias(f"{name}|n_obs"))
        for status, predicate in status_predicates(variable).items():
            status_aggs.append(
                (present & predicate).sum().cast(pl.Int64).alias(f"{name}|n_{status}")
            )
        input_bad = is_one_of(original_flag(variable), variable.bad_flag_values)
        mine = [
            c
            for c in item_columns(names, variables)
            if c.startswith((f"{name}_qc_", "qc_"))
            and not any(c.startswith(f"{o}_qc_") for o in variables if o != name)
        ]
        items[name] = mine
        for column in mine:
            failed = present & (
                pl.col(column).cast(pl.Int64, strict=False) > 1
            ).fill_null(False)
            item_aggs += [
                failed.sum().cast(pl.Int64).alias(f"{name}|{column}|n_flagged"),
                (failed & ~input_bad)
                .sum()
                .cast(pl.Int64)
                .alias(f"{name}|{column}|n_flagged_only"),
            ]
    grouped = (
        scan.with_columns(
            pl.col("platform_code").cast(pl.Utf8),
            pl.col("profile_no").cast(pl.Int64),
        )
        .join(keys.lazy(), on=["platform_code", "profile_no"], how="inner")
        .group_by(by)
        .agg(status_aggs + item_aggs)
        .collect(engine="streaming")
    )
    labels = [
        pl.lit(dataset.id).alias("dataset_id"),
        pl.lit(dataset.region).alias("region"),
        pl.lit(dataset.product).alias("product"),
        pl.lit(dataset.label).alias("label"),
    ]
    status_rows, item_rows = [], []
    for row in grouped.iter_rows(named=True):
        head = {
            "data_mode": row["_mode"],
            CAST_PASS_COLUMN: row["_pass"],
            "paired": row["paired"],
        }
        for name in variables:
            entry = dict(head, variable=name, n_obs=row[f"{name}|n_obs"])
            entry.update(
                {f"n_{s['key']}": row[f"{name}|n_{s['key']}"] for s in STATUSES}
            )
            status_rows.append(entry)
            for column in items[name]:
                item = (
                    column[len(f"{name}_qc_") :]
                    if column.startswith(f"{name}_qc_")
                    else column[len("qc_") :]
                )
                item_rows.append(
                    dict(
                        head,
                        variable=name,
                        item=item,
                        n_obs=row[f"{name}|n_obs"],
                        n_flagged=row[f"{name}|{column}|n_flagged"],
                        n_flagged_only=row[f"{name}|{column}|n_flagged_only"],
                    )
                )
    tables = {}
    if status_rows:
        tables["passes_status"] = settled(
            pl.DataFrame(status_rows).select(labels + [pl.all()])
        )
    if item_rows:
        tables["passes_items"] = settled(
            pl.DataFrame(item_rows).select(labels + [pl.all()])
        )
    return tables


def _sourced(config: BuildConfig) -> List[DatasetSpec]:
    return [spec for spec in config.datasets if spec.source]


def _markpass_path(reports: str, source: str, kind: str) -> str:
    return os.path.join(reports, "clean", "markpass", f"{source}.{kind}.tsv")


def _read_tsv(path: str) -> pl.DataFrame:
    return pl.read_csv(path, separator="\t", infer_schema_length=0)


def _number(column: str) -> pl.Expr:
    return pl.col(column).str.strip_chars().cast(pl.Float64, strict=False)


def markpass_settings(config: BuildConfig, reports: str) -> pl.DataFrame:
    """
    ``markpass``'s settings and counts per dataset, in the cleaned data
    (inside the region, after ``dropqc``; before ``dropna`` and ``dedup``),
    from ``clean/markpass/<stem>.summary.tsv``.

    :param config: The build configuration.
    :param reports: The ctddump ``report`` directory.
    :return: One row per dataset with a summary: :data:`MARKPASS_SETTINGS`
             as written, and :data:`MARKPASS_COUNTS`; empty before 0.41.
    """
    rows = []
    for spec in _sourced(config):
        path = _markpass_path(reports, spec.source, "summary")
        if not os.path.isfile(path):
            continue
        table = _read_tsv(path)
        rows.append(
            table.select(
                *[
                    pl.col(c) if c in table.columns else pl.lit(None, pl.Utf8).alias(c)
                    for c in MARKPASS_SETTINGS
                ],
                *[
                    _number(c).cast(pl.Int64).alias(c)
                    if c in table.columns
                    else pl.lit(None, pl.Int64).alias(c)
                    for c in MARKPASS_COUNTS
                ],
            )
            .head(1)
            .select(
                pl.lit(spec.id).alias("dataset_id"),
                pl.lit(spec.region).alias("region"),
                pl.lit(spec.product).alias("product"),
                pl.lit(spec.label).alias("label"),
                pl.all(),
            )
        )
    return pl.concat(rows, how="diagonal_relaxed") if rows else pl.DataFrame()


def _binned(value: pl.Expr, edges: List[float]) -> pl.Expr:
    """The lower edge of the bin of :data:`MEASURE_BINS` a value falls in."""
    expr = pl.lit(None, pl.Float64)
    for edge in edges:
        expr = pl.when(value >= edge).then(pl.lit(float(edge))).otherwise(expr)
    return expr


def markpass_measures(config: BuildConfig, reports: str) -> pl.DataFrame:
    """
    What ``markpass``'s tests measured on the profiles it lists (every
    ``up`` and ``mixed`` profile, in the cleaned data), binned.

    ``clean/markpass/<stem>.profiles.tsv`` gives per profile the longest
    zigzag run of temperature and of salinity with its smoothness (the
    qualifying run when there is one), and the levels with a temperature
    and those repeating a pressure with another temperature.

    :param config: The build configuration.
    :param reports: The ctddump ``report`` directory.
    :return: One row per dataset, ``cast_pass``, whether the profile is
             mixed by each test's verdict (``found``: the test is in
             ``mixed_by``), ``measure`` (``zigzag_run`` and
             ``zigzag_smoothness`` per ``variable``, ``repeat_share`` for
             temperature), and bin (``bin_lo``): ``n_profiles``. Empty
             before 0.41.
    """
    frames = []
    for spec in _sourced(config):
        path = _markpass_path(reports, spec.source, "profiles")
        if not os.path.isfile(path):
            continue
        table = _read_tsv(path)
        if not table.height:
            continue
        mixed_by = pl.col(MIXED_BY_COLUMN).fill_null("").str.split("+")
        long = []
        for variable in ("temp", "psal"):
            run = f"zigzag_{variable}_run"
            smooth = f"zigzag_{variable}_smoothness"
            if run not in table.columns:
                continue
            base = table.select(
                pl.col(CAST_PASS_COLUMN),
                mixed_by.list.contains("zigzag").alias("found"),
                pl.lit(variable).alias("variable"),
                _number(run).alias("_run"),
                _number(smooth).alias("_smooth"),
            )
            long.append(
                base.select(
                    CAST_PASS_COLUMN,
                    "found",
                    "variable",
                    pl.lit("zigzag_run").alias("measure"),
                    _binned(pl.col("_run"), MEASURE_BINS["zigzag_run"]).alias("bin_lo"),
                )
            )
            long.append(
                base.filter(pl.col("_run") >= 4).select(
                    CAST_PASS_COLUMN,
                    "found",
                    "variable",
                    pl.lit("zigzag_smoothness").alias("measure"),
                    _binned(pl.col("_smooth"), MEASURE_BINS["zigzag_smoothness"]).alias(
                        "bin_lo"
                    ),
                )
            )
        if {"n_temp", "n_repeat"} <= set(table.columns):
            long.append(
                table.select(
                    pl.col(CAST_PASS_COLUMN),
                    mixed_by.list.contains("repeat").alias("found"),
                    pl.lit("temp").alias("variable"),
                    pl.lit("repeat_share").alias("measure"),
                    _binned(
                        _number("n_repeat") / _number("n_temp"),
                        MEASURE_BINS["repeat_share"],
                    ).alias("bin_lo"),
                )
            )
        if not long:
            continue
        frames.append(
            pl.concat(long)
            .filter(pl.col("bin_lo").is_not_null())
            .group_by(CAST_PASS_COLUMN, "found", "variable", "measure", "bin_lo")
            .agg(pl.len().cast(pl.Int64).alias("n_profiles"))
            .sort(CAST_PASS_COLUMN, "measure", "variable", "found", "bin_lo")
            .select(
                pl.lit(spec.id).alias("dataset_id"),
                pl.lit(spec.region).alias("region"),
                pl.lit(spec.product).alias("product"),
                pl.lit(spec.label).alias("label"),
                pl.all(),
            )
        )
    return pl.concat(frames, how="diagonal_relaxed") if frames else pl.DataFrame()


def pass_rules() -> Dict[str, Any]:
    """What ``meta.json`` says of the pass tables."""
    return {
        "cast_passes": CAST_PASSES,
        "mixed_tests": MIXED_TESTS,
        "severities": PASS_SEVERITIES,
        "reasons": PASS_REASONS,
        "measure_bins": MEASURE_BINS,
        "pair_keys": PAIR_KEYS,
        "merge_test": merge_test_rules(),
    }
