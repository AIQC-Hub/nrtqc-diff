"""
What ctddump marks on the data and the comparison acts on (ctddump 0.43 on).

ctddump's ``dedup`` drops only obvious duplicates: profiles with the same
date and position (``key``) and copies of a record in one file (``copy``).
The other profiles it links, as the same cast stored again (``record``) or
under another platform code (``values``), reach nrtqclib with ``is_dup``
true, and ``dup_keep`` names the one that stands for its group. Comparing
all of them would count those casts twice, so the build and the analyses
leave out the linked profiles that do not stand for their group, and report
them on their own.

``convert`` also sets Sea-Bird's marker for a bad value (-9.99e-29) missing
in temperature and salinity, and names it in ``bad_value``; the level stays,
with its flags. A level without a value is compared with nothing: its input
flag, nrtqclib's flag and the flags of the variable's tests are set aside,
so the level counts as "no input flag" whatever the flags say.

``markdup`` marks levels that repeat an earlier level of their profile in
``obs_dup`` (``copy``: pressure, temperature and salinity; ``pres``: the
pressure only) and drops none. Those marks are counted per profile.
"""

import os
from typing import Dict, List, Optional

import polars as pl

from nrtqc_diff.config import VariableSpec
from nrtqc_diff.order import settled

IS_DUP_COLUMN: str = "is_dup"
DUP_KEEP_COLUMN: str = "dup_keep"
DUP_GROUP_COLUMN: str = "dup_group"
DUP_REASON_COLUMN: str = "dup_reason"
OBS_DUP_COLUMN: str = "obs_dup"
BAD_VALUE_COLUMN: str = "bad_value"

#: The per-profile counts the build publishes, when the input has the columns.
N_LEFT_OUT_COLUMN: str = "n_dup_left_out"
N_OBS_DUP_COPY_COLUMN: str = "n_obs_dup_copy"
N_OBS_DUP_PRES_COLUMN: str = "n_obs_dup_pres"
N_BAD_VALUE_COLUMN: str = "n_bad_value"

#: ``obs_dup``'s values and what they mean.
OBS_DUP_KINDS: Dict[str, str] = {
    "copy": "repeats the pressure, temperature and salinity of an earlier level",
    "pres": "repeats only the pressure of an earlier level",
}

#: ``dup_reason``'s values, as ctddump 0.43.1 names them. A profile can
#: carry several, joined by ``+``.
DUP_REASONS: Dict[str, str] = {
    "key": "the same date and position, rounded",
    "copy": "a copy of a record in the same file",
    "record": "the same cast stored again as another record",
    "values": "the same levels under another platform code",
}

#: The QC difference columns of ctddump's ``<stem>.pairs.tsv``.
PAIR_QC_COLUMNS: List[str] = ["temp_qc_diff", "psal_qc_diff", "pres_qc_diff"]

#: How many platforms per dataset the repeated levels table names.
TOP_PLATFORMS: int = 10


def has_links(names: List[str]) -> bool:
    """Whether an input carries ctddump's links (0.43 on)."""
    return IS_DUP_COLUMN in names and DUP_KEEP_COLUMN in names


def left_out() -> pl.Expr:
    """
    Whether a profile is linked to others and does not stand for its group.

    :return: A never-null boolean expression.
    """
    return (pl.col(IS_DUP_COLUMN) & ~pl.col(DUP_KEEP_COLUMN)).fill_null(False)


def no_value(variable: VariableSpec) -> pl.Expr:
    """
    Whether a level has no value for ``variable``: null or NaN.

    :return: A never-null boolean expression.
    """
    return pl.col(variable.name).cast(pl.Float64, strict=False).is_nan().fill_null(True)


def flags_of(variable: VariableSpec, names: List[str]) -> List[str]:
    """
    The flag columns that judge the value of ``variable``: the input flag,
    nrtqclib's flag and the flag of each of its tests (``temp_qc_spike``).
    The tests of the whole profile (``qc_impossible_date``) are left alone.
    """
    prefix = f"{variable.name}_qc_"
    columns = [variable.flag, variable.nrt_flag]
    columns += [c for c in names if c.startswith(prefix)]
    return [c for c in columns if c in names]


def without_missing_values(
    scan: pl.LazyFrame, variables: List[VariableSpec]
) -> pl.LazyFrame:
    """
    Set aside the flags of every level without a value.

    A level whose value is missing has nothing to compare, but it keeps the
    flag its producer gave it, and nrtqclib flags it too (mostly 1). Left
    as they are, the two would count as agreement or disagreement about a
    value that is not there. Nulled, the level is "no input flag", as a
    missing level with an empty flag already is.

    :param scan: An NRT QC output.
    :param variables: The configured variables.
    :return: The scan, with those flags null.
    """
    names = scan.collect_schema().names()
    exprs = []
    for variable in variables:
        if variable.name not in names:
            continue
        missing = no_value(variable)
        exprs += [
            pl.when(~missing).then(pl.col(c)).alias(c)
            for c in flags_of(variable, names)
        ]
    return scan.with_columns(exprs) if exprs else scan


def prepare(
    scan: pl.LazyFrame,
    variables: List[VariableSpec],
    missing: bool = True,
) -> pl.LazyFrame:
    """
    The data the comparison reads: each linked group once, and (with
    ``missing``) no flags on levels without a value.

    An input from before ctddump 0.43 has no links and passes unchanged.

    :param scan: An NRT QC output.
    :param variables: The configured variables.
    :param missing: Whether to set aside the flags of missing values.
    :return: The scan to compare.
    """
    if has_links(scan.collect_schema().names()):
        scan = scan.filter(~left_out())
    return without_missing_values(scan, variables) if missing else scan


def profile_marks(names: List[str], variables: List[VariableSpec]) -> List[pl.Expr]:
    """
    Per-profile aggregations of ctddump's level marks, for the columns the
    input has: repeated levels by kind, levels that held Sea-Bird's bad
    value, levels without a value per variable, and the profile's link.

    :param names: The input's columns.
    :param variables: The configured variables.
    :return: Expressions for a ``group_by`` over the profile keys.
    """
    out: List[pl.Expr] = []
    if OBS_DUP_COLUMN in names:
        kind = pl.col(OBS_DUP_COLUMN)
        out += [
            (kind == "copy").sum().cast(pl.Int32).alias(N_OBS_DUP_COPY_COLUMN),
            (kind == "pres").sum().cast(pl.Int32).alias(N_OBS_DUP_PRES_COLUMN),
        ]
    if BAD_VALUE_COLUMN in names:
        marked = pl.col(BAD_VALUE_COLUMN).fill_null("") != ""
        out.append(marked.sum().cast(pl.Int32).alias(N_BAD_VALUE_COLUMN))
    for variable in variables:
        if variable.name in names:
            out.append(
                no_value(variable)
                .sum()
                .cast(pl.Int32)
                .alias(f"{variable.name}_n_no_value")
            )
    for column in (IS_DUP_COLUMN, DUP_GROUP_COLUMN, DUP_REASON_COLUMN):
        if column in names:
            out.append(pl.col(column).first())
    return out


def link_profiles(raw: pl.LazyFrame) -> pl.DataFrame:
    """
    The linked profiles of one input, before any is left out.

    :param raw: The NRT QC output as nrtqclib wrote it.
    :return: One row per linked profile: the keys, ``dup_group``,
             ``dup_reason``, ``dup_keep`` and ``n_obs``; empty without links.
    """
    names = raw.collect_schema().names()
    if not has_links(names):
        return pl.DataFrame()
    return (
        raw.filter(pl.col(IS_DUP_COLUMN).fill_null(False))
        .group_by("platform_code", "profile_no")
        .agg(
            pl.col(DUP_GROUP_COLUMN).first(),
            pl.col(DUP_REASON_COLUMN).first(),
            pl.col(DUP_KEEP_COLUMN).first(),
            pl.len().alias("n_obs"),
        )
        .collect(engine="streaming")
    )


def left_out_per_group(links: pl.DataFrame) -> pl.DataFrame:
    """
    How many profiles of each group are left out.

    :param links: :func:`link_profiles`.
    :return: ``dup_group`` and :data:`N_LEFT_OUT_COLUMN`.
    """
    if not links.height:
        return pl.DataFrame(
            schema={DUP_GROUP_COLUMN: pl.UInt32, N_LEFT_OUT_COLUMN: pl.Int32}
        )
    return links.group_by(DUP_GROUP_COLUMN).agg(
        (~pl.col(DUP_KEEP_COLUMN).fill_null(True))
        .sum()
        .cast(pl.Int32)
        .alias(N_LEFT_OUT_COLUMN)
    )


def link_counts(links: pl.DataFrame) -> Dict[str, int]:
    """
    The catalog's counts of the linked profiles of one dataset.

    :param links: :func:`link_profiles`.
    :return: Profiles linked, of them left out, and the observations left out.
    """
    if not links.height:
        return {
            "n_profiles_linked": 0,
            "n_profiles_left_out": 0,
            "n_observations_left_out": 0,
        }
    out = links.filter(~pl.col(DUP_KEEP_COLUMN).fill_null(True))
    return {
        "n_profiles_linked": links.height,
        "n_profiles_left_out": out.height,
        "n_observations_left_out": int(out["n_obs"].sum()),
    }


def _labelled(frame: pl.DataFrame, labels: List[pl.Expr]) -> pl.DataFrame:
    return frame.with_columns(labels).select(
        [e.meta.output_name() for e in labels]
        + [c for c in frame.columns if c not in [e.meta.output_name() for e in labels]]
    )


def linked_table(links: pl.DataFrame, labels: List[pl.Expr]) -> pl.DataFrame:
    """
    The linked profiles of one dataset by ``dup_reason``: linked, standing
    for their group (and compared), left out, and the levels left out.

    :param links: :func:`link_profiles`.
    :param labels: The dataset's label columns, as literals.
    :return: One row per reason; empty without links.
    """
    if not links.height:
        return pl.DataFrame()
    keep = pl.col(DUP_KEEP_COLUMN).fill_null(True)
    table = (
        links.group_by(pl.col(DUP_REASON_COLUMN).fill_null("").alias("dup_reason"))
        .agg(
            pl.len().cast(pl.Int64).alias("n_linked"),
            keep.sum().cast(pl.Int64).alias("n_kept"),
            (~keep).sum().cast(pl.Int64).alias("n_left_out"),
            pl.col("n_obs").filter(~keep).sum().cast(pl.Int64).alias("n_obs_left_out"),
            pl.col(DUP_GROUP_COLUMN).n_unique().cast(pl.Int64).alias("n_groups"),
        )
        .pipe(settled, ["n_linked"], descending=True)
    )
    return _labelled(table, labels)


def pair_table(path: str, labels: List[pl.Expr]) -> Optional[pl.DataFrame]:
    """
    ctddump's pairs of one dataset by reason: how many, how many dropped,
    and how many whose QC flags differ, per variable and in any.

    :param path: ``<stem>.pairs.tsv`` beside ``markdup``'s output.
    :param labels: The dataset's label columns, as literals.
    :return: One row per reason, None when the file is missing.
    """
    if not os.path.isfile(path):
        return None
    pairs = pl.read_csv(path, separator="\t", infer_schema_length=10000)
    diffs = [c for c in PAIR_QC_COLUMNS if c in pairs.columns]
    differ = [(pl.col(c).cast(pl.Int64, strict=False).fill_null(0) > 0) for c in diffs]
    dropped = (
        pl.col("dropped").cast(pl.Utf8).fill_null("") != ""
        if "dropped" in pairs.columns
        else pl.lit(False)
    )
    aggs = [
        pl.len().cast(pl.Int64).alias("n_pairs"),
        dropped.sum().cast(pl.Int64).alias("n_dropped"),
    ]
    aggs += [
        d.sum().cast(pl.Int64).alias(f"n_{c.removesuffix('_diff')}_differ")
        for c, d in zip(diffs, differ)
    ]
    if differ:
        aggs.append(pl.any_horizontal(differ).sum().cast(pl.Int64).alias("n_qc_differ"))
    table = pairs.group_by(pl.col("reason").cast(pl.Utf8)).agg(aggs).sort("reason")
    return _labelled(table, labels)


def repeated_tables(
    scan: pl.LazyFrame, labels: List[pl.Expr]
) -> Dict[str, pl.DataFrame]:
    """
    The repeated levels ``markdup`` marked in one dataset, as compared.

    :param scan: :func:`prepare`'s scan.
    :param labels: The dataset's label columns, as literals.
    :return: ``levels_repeated`` (one row per kind: levels, profiles,
             platforms) and ``levels_repeated_platforms`` (the
             :data:`TOP_PLATFORMS` platforms with the most), empty without
             the column.
    """
    if OBS_DUP_COLUMN not in scan.collect_schema().names():
        return {}
    marked = scan.filter(pl.col(OBS_DUP_COLUMN).fill_null("") != "").select(
        "platform_code", "profile_no", pl.col(OBS_DUP_COLUMN).alias("kind")
    )
    per_profile = (
        marked.group_by("platform_code", "profile_no", "kind")
        .agg(pl.len().alias("n_obs"))
        .collect(engine="streaming")
    )
    kinds = per_profile.group_by("kind").agg(
        pl.col("n_obs").sum().cast(pl.Int64).alias("n_obs"),
        pl.len().cast(pl.Int64).alias("n_profiles"),
        pl.col("platform_code").n_unique().cast(pl.Int64).alias("n_platforms"),
    )
    platforms = (
        per_profile.group_by(pl.col("platform_code").cast(pl.Utf8))
        .agg(
            pl.col("n_obs")
            .filter(pl.col("kind") == "copy")
            .sum()
            .cast(pl.Int64)
            .alias("n_copy"),
            pl.col("n_obs")
            .filter(pl.col("kind") == "pres")
            .sum()
            .cast(pl.Int64)
            .alias("n_pres"),
            pl.struct("platform_code", "profile_no")
            .n_unique()
            .cast(pl.Int64)
            .alias("n_profiles"),
        )
        .with_columns((pl.col("n_copy") + pl.col("n_pres")).alias("n_obs"))
        .sort(["n_obs", "platform_code"], descending=[True, False])
        .head(TOP_PLATFORMS)
    )
    return {
        "levels_repeated": _labelled(kinds.sort("kind"), labels),
        "levels_repeated_platforms": _labelled(platforms, labels),
    }


def bad_value_table(
    scan: pl.LazyFrame, variables: List[VariableSpec], labels: List[pl.Expr]
) -> pl.DataFrame:
    """
    The levels that held Sea-Bird's bad value in one dataset, as compared
    (after ``clean`` and ``dedup``), per platform, variable and input flag.

    :param scan: :func:`prepare`'s scan with ``missing`` false, so the input
                 flags are still there.
    :param variables: The configured variables.
    :param labels: The dataset's label columns, as literals.
    :return: One row per platform, variable and flag: levels and profiles;
             empty without the column.
    """
    if BAD_VALUE_COLUMN not in scan.collect_schema().names():
        return pl.DataFrame()
    frames = []
    for variable in variables:
        marked = scan.filter(
            pl.col(BAD_VALUE_COLUMN).fill_null("").str.contains(variable.name)
        )
        frames.append(
            marked.group_by(
                pl.col("platform_code").cast(pl.Utf8),
                pl.col(variable.flag).cast(pl.Utf8).fill_null("").alias("input_flag"),
            )
            .agg(
                pl.len().cast(pl.Int64).alias("n_obs"),
                pl.col("profile_no").n_unique().cast(pl.Int64).alias("n_profiles"),
            )
            .with_columns(pl.lit(variable.name).alias("variable"))
            .collect(engine="streaming")
        )
    table = pl.concat(frames, how="diagonal_relaxed").sort(
        ["n_obs", "platform_code", "variable"], descending=[True, False, False]
    )
    return (
        _labelled(
            table.select(
                "platform_code", "variable", "input_flag", "n_obs", "n_profiles"
            ),
            labels,
        )
        if table.height
        else pl.DataFrame()
    )


def linked_rules() -> Dict[str, object]:
    """What ``meta.json`` says about the linked profiles and the marks."""
    return {
        "reasons": DUP_REASONS,
        "left_out": "is_dup true and dup_keep false",
        "obs_dup": OBS_DUP_KINDS,
        "bad_value": "-9.99e-29 set missing by ctddump's convert",
        "missing_values": "a level without a value has its flags set aside",
    }
