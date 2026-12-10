"""
Reading the reports ctddump and seastamp wrote, for the analyses.

The inputs of an nrtqclib batch come out of two earlier tools: ctddump, which
converts the NetCDF files to parquet and cleans and de-duplicates them, and
seastamp, which adds the distance to the coast and the sea floor depth. Both
write small TSV reports as they go. This module turns those into tidy tables,
one row per dataset and whatever the table is about, keyed by the dataset id
of the build configuration rather than by the tools' own file stems.

Nothing here reads observations. The reports are a few hundred kilobytes, and
the one large file family, the ctddump header YAML (41 MB for a CORA
product), is scanned line by line for the two things the analyses need.
"""

import os
import re
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

import polars as pl

from nrtqc_diff.config import BuildConfig, DatasetSpec

_CONVERT_STEP = {"dir": "convert", "key": "convert", "label": "Converted"}
_DROPQC_STEP = {
    "dir": "clean/dropqc",
    "key": "dropqc",
    "label": "Bad time or position QC dropped",
}
_FILTER_STEP = {
    "dir": "clean/filter",
    "key": "filter",
    "label": "Outside the region dropped",
}
_DROPPRES_STEP = {
    "dir": "clean/droppres",
    "key": "droppres",
    "label": "Upcasts dropped",
}
_MARKPASS_STEP = {
    "dir": "clean/markpass",
    "key": "markpass",
    "label": "Passes marked",
}
_DROPNA_STEP = {
    "dir": "clean/dropna",
    "key": "dropna",
    "label": "All-missing profiles dropped",
}
_DEDUP_STEP = {"dir": "dedup/dedup", "key": "dedup", "label": "Duplicates removed"}

#: The ctddump pipeline steps whose per-platform reports are read, in the
#: order ctddump 0.38 runs them: the report directory under ``report/``, the
#: key written to the tables, and what the step did, in words. ``droppres``
#: drops the upcast levels of full casts, never a whole profile. ``markdup``
#: is left out: it only marks duplicates, so its counts are those of the step
#: before plus a column, which :func:`duplicate_table` reads.
CTDDUMP_STEPS: List[Dict[str, str]] = [
    _CONVERT_STEP,
    _DROPQC_STEP,
    _FILTER_STEP,
    _DROPPRES_STEP,
    _DROPNA_STEP,
    _DEDUP_STEP,
]

#: The steps of ctddump 0.41 and later, where ``markpass`` replaces
#: ``droppres``: it marks every profile's passes (``cast_pass``) and, with
#: ``--upcast keep`` (the default), drops nothing. The upcast of a full cast
#: is a profile of its own from the merge (``concat convert``) on, so it is
#: already counted at ``convert``; ``markpass`` only marks it ``up``.
CTDDUMP_STEPS_0_41: List[Dict[str, str]] = [
    _CONVERT_STEP,
    _DROPQC_STEP,
    _FILTER_STEP,
    _MARKPASS_STEP,
    _DROPNA_STEP,
    _DEDUP_STEP,
]

#: The steps of ctddump before 0.38, which had no ``droppres`` and ran
#: ``dropna`` before ``filter``.
CTDDUMP_STEPS_BEFORE_0_38: List[Dict[str, str]] = [
    _CONVERT_STEP,
    _DROPQC_STEP,
    _DROPNA_STEP,
    _FILTER_STEP,
    _DEDUP_STEP,
]

#: The cases ctddump's ``markpres`` and ``droppres`` file a full cast under,
#: in their order: a cast in one record (its upcast trimmed), a cast split
#: over records (its upcast records dropped), a cast split over a ``D`` and
#: an ``A`` record that only the direction mark tells apart (ctddump 0.41),
#: upcast records only (kept and sorted), and a cast kept whole because its
#: upcast holds the only temperature or salinity (both passes kept and
#: sorted together). Since 0.41 the upcasts are kept apart, not dropped.
CAST_CASES: List[str] = [
    "one_record",
    "split_records",
    "split_by_mark",
    "up_only",
    "kept_whole",
]

#: The cases of a cast split over records, whose downcast records kept can
#: themselves be stored out of order.
SPLIT_CASES: List[str] = ["split_records", "split_by_mark"]

#: The counts of an upcast summary (``markpres`` over whole files, or
#: ``droppres`` in the cleaned data), as written there.
UPCAST_COUNT_COLUMNS: List[str] = [
    "n_one_record",
    "n_split_records",
    "n_up_only",
    "n_kept_whole",
    "n_records_dropped",
    "n_levels_dropped",
    "n_platforms",
    "n_files",
    "n_split_by_mark",
]

#: The settings of ``markpres``'s upcast check, as its summary writes them.
UPCAST_SETTING_COLUMNS: List[str] = [
    "min_upcast_levels",
    "min_upcast_rise",
    "min_upcast_dbar",
]

#: The marks of the in situ format's ``DIRECTION`` variable, as ctddump
#: reads them: ``A`` ascending, ``D`` descending, ``U`` unknown, ``fill``
#: for a fill value and ``none`` for a file without the variable. Before
#: 0.42 the reports wrote both of the last two empty, read here as ``none``.
DIRECTION_MARKS: List[str] = ["A", "D", "U", "fill", "none"]

#: How a record is stored, by ctddump 0.39's ``direction.tsv``: its last
#: pressure deeper than its first (``down``), shallower (``up``), equal or a
#: single level (``flat``), or no pressure (``no_pres``).
DIRECTION_STORED: List[str] = ["down", "up", "flat", "no_pres"]

#: ``markpres``'s class of a record at the run's settings: a downcast and an
#: upcast in one record (``full``), a downcast, an upcast, neither (flat,
#: short or too few levels on either side), or no pressure.
DIRECTION_CLASSES: List[str] = ["full", "down", "up", "neither", "no_pres"]


def ctddump_steps(reports: str) -> List[Dict[str, str]]:
    """
    The ctddump steps of the run whose reports are in ``reports``: those of
    0.41 when a ``clean/markpass`` directory is there, of 0.38 to 0.40 when
    a ``clean/droppres`` one is, else those before.

    :param reports: The ctddump ``report`` directory.
    :return: :data:`CTDDUMP_STEPS_0_41`, :data:`CTDDUMP_STEPS` or
             :data:`CTDDUMP_STEPS_BEFORE_0_38`.
    """
    if os.path.isdir(os.path.join(reports, "clean", "markpass")):
        return CTDDUMP_STEPS_0_41
    if os.path.isdir(os.path.join(reports, "clean", "droppres")):
        return CTDDUMP_STEPS
    return CTDDUMP_STEPS_BEFORE_0_38


def cast_list_path(reports: str, source: str, kind: str) -> str:
    """
    Where the full casts of the cleaned data are listed: ``markpass``'s
    ``clean/markpass/<stem>.casts.<kind>.tsv`` (ctddump 0.41 and later),
    else ``droppres``'s ``clean/droppres/<stem>.<kind>.tsv`` (0.38 to 0.40).
    The two have the same columns; 0.41 adds ``n_split_by_mark``.

    :param reports: The ctddump ``report`` directory.
    :param source: The dataset's file stem.
    :param kind: ``profiles``, ``platforms`` or ``summary``.
    :return: The path, which may not exist.
    """
    marked = os.path.join(reports, "clean", "markpass", f"{source}.casts.{kind}.tsv")
    if os.path.isfile(marked):
        return marked
    return os.path.join(reports, "clean", "droppres", f"{source}.{kind}.tsv")


#: The data mode values ctddump counts per variable, as the column suffix and
#: the value written to the tables.
DATA_MODE_SUFFIXES: Dict[str, str] = {"r": "R", "a": "A", "d": "D", "unknown": ""}

#: The variables whose data mode ctddump counts.
DATA_MODE_VARIABLES: List[str] = ["temp", "psal", "pres"]

#: The presence columns of the header report, as written there.
HEADER_ITEMS: List[str] = [
    "temp",
    "psal",
    "pres",
    "deph",
    "time_qc",
    "position_qc",
]

#: A file entry of the header YAML starts at the left margin.
_FILE_LINE = re.compile(r"^(\S[^:]*):\s*$")

#: The file level data mode, four spaces in, under ``global_attributes``.
_DATA_MODE_LINE = re.compile(r"^    data_mode:\s*(\S*)\s*$")


def _sourced(config: BuildConfig) -> List[DatasetSpec]:
    """The datasets that name a report stem, in configuration order."""
    return [spec for spec in config.datasets if spec.source]


def _true(column: str) -> pl.Expr:
    """A text column of ``true`` and ``false`` as a never-null boolean."""
    return pl.col(column).cast(pl.Utf8).str.to_lowercase().eq("true").fill_null(False)


def _read_tsv(path: str) -> pl.DataFrame:
    """
    Read one ctddump or seastamp report.

    Every column is read as text first and cast where it is used, because
    an empty cell in a numeric column (``nobs_agree_pct`` of a comparison
    with nothing in common) would otherwise decide the column's type.

    :param path: The TSV file.
    :return: The table.
    """
    return pl.read_csv(path, separator="\t", infer_schema=False)


def _number(column: str) -> pl.Expr:
    """A report column as a float, empty cells as null."""
    return pl.col(column).cast(pl.Float64, strict=False)


def _label_columns(spec: DatasetSpec) -> List[pl.Expr]:
    """The columns that say which dataset a row is about."""
    return [
        pl.lit(spec.id).alias("dataset_id"),
        pl.lit(spec.region).alias("region"),
        pl.lit(spec.product).alias("product"),
        pl.lit(spec.label).alias("label"),
    ]


def step_table(config: BuildConfig, reports: str) -> pl.DataFrame:
    """
    Platforms, profiles and observations left after each ctddump step.

    :param config: The build configuration.
    :param reports: The ctddump ``report`` directory.
    :return: One row per dataset and step.
    """
    frames = []
    for spec in _sourced(config):
        for order, step in enumerate(ctddump_steps(reports)):
            path = os.path.join(reports, step["dir"], f"{spec.source}.parquet.tsv")
            if not os.path.isfile(path):
                continue
            table = _read_tsv(path).with_columns(
                _number("n_profiles"), _number("n_obs")
            )
            frames.append(
                pl.DataFrame(
                    {
                        "step": [step["key"]],
                        "step_order": [order],
                        "step_label": [step["label"]],
                        "n_platforms": [
                            int(table.filter(pl.col("n_profiles") > 0).height)
                        ],
                        "n_profiles": [int(table["n_profiles"].sum())],
                        "n_obs": [int(table["n_obs"].sum())],
                    }
                ).select(_label_columns(spec) + [pl.all()])
            )
    return _concat(frames)


def data_mode_table(config: BuildConfig, reports: str) -> pl.DataFrame:
    """
    Observations per data mode and variable, as converted and as kept.

    :param config: The build configuration.
    :param reports: The ctddump ``report`` directory.
    :return: One row per dataset, step (``convert`` or ``dedup``), variable
             and data mode, with the mode ``""`` for an unknown one.
    """
    frames = []
    for spec in _sourced(config):
        steps = ctddump_steps(reports)
        for step in (steps[0], steps[-1]):
            path = os.path.join(reports, step["dir"], f"{spec.source}.parquet.tsv")
            if not os.path.isfile(path):
                continue
            table = _read_tsv(path)
            rows = []
            for variable in DATA_MODE_VARIABLES:
                for suffix, mode in DATA_MODE_SUFFIXES.items():
                    column = f"{variable}_dm_{suffix}"
                    if column not in table.columns:
                        continue
                    rows.append(
                        {
                            "step": step["key"],
                            "variable": variable,
                            "data_mode": mode,
                            "n_obs": int(
                                table.select(_number(column).sum()).item() or 0
                            ),
                        }
                    )
            if rows:
                frames.append(
                    pl.DataFrame(rows).select(_label_columns(spec) + [pl.all()])
                )
    return _concat(frames)


def duplicate_table(config: BuildConfig, reports: str) -> pl.DataFrame:
    """
    Duplicate profiles ctddump marked, before it removed them.

    :param config: The build configuration.
    :param reports: The ctddump ``report`` directory.
    :return: One row per dataset.
    """
    frames = []
    for spec in _sourced(config):
        path = os.path.join(reports, "dedup", "markdup", f"{spec.source}.parquet.tsv")
        if not os.path.isfile(path):
            continue
        table = _read_tsv(path).with_columns(
            _number("n_profiles"), _number("n_obs"), _number("dup_profiles")
        )
        frames.append(
            pl.DataFrame(
                {
                    "n_platforms": [int(table.filter(pl.col("n_profiles") > 0).height)],
                    "n_platforms_with_duplicates": [
                        int(table.filter(pl.col("dup_profiles") > 0).height)
                    ],
                    "n_profiles": [int(table["n_profiles"].sum())],
                    "n_duplicate_profiles": [int(table["dup_profiles"].sum())],
                }
            ).select(_label_columns(spec) + [pl.all()])
        )
    return _concat(frames)


#: The totals of ctddump's ``checkpres`` summary, as written there:
#: profiles, platforms and files checked, profiles without any pressure (not
#: checked), and the profiles whose pressure steps down somewhere, split
#: into ``reversed`` (stored bottom up) and ``non_monotonic`` (down and up
#: again), with the platforms and files that hold them.
PRESSURE_ORDER_COLUMNS: List[str] = [
    "n_files",
    "n_platforms",
    "n_profiles",
    "n_no_pres",
    "n_bad_profiles",
    "n_reversed",
    "n_non_monotonic",
    "n_bad_platforms",
    "n_bad_files",
]


def pressure_order_table(config: BuildConfig, reports: str) -> pl.DataFrame:
    """
    The pressure order ctddump found in the source files, before its merge.

    ``checkpres`` runs on the per-file parquet, before ``concat convert``
    sorts each profile by increasing pressure, and writes
    ``convert/checkpres/<stem>.summary.tsv``. ctddump versions before 0.37
    did not, and a dataset without the file is left out.

    :param config: The build configuration.
    :param reports: The ctddump ``report`` directory.
    :return: One row per dataset.
    """
    frames = []
    for spec in _sourced(config):
        name = f"{spec.source}.summary.tsv"
        path = os.path.join(reports, "convert", "checkpres", name)
        if not os.path.isfile(path):
            continue
        table = _read_tsv(path)
        frames.append(
            table.head(1)
            .select(
                [
                    _number(c).cast(pl.Int64).alias(c)
                    if c in table.columns
                    else pl.lit(None, dtype=pl.Int64).alias(c)
                    for c in PRESSURE_ORDER_COLUMNS
                ]
            )
            .select(_label_columns(spec) + [pl.all()])
        )
    return _concat(frames)


#: The kinds of ``checkpres``'s profile list, as the counts of
#: :func:`pressure_order_direction_table` name them.
PRESSURE_ORDER_KINDS: Dict[str, str] = {
    "reversed": "n_reversed",
    "non_monotonic": "n_non_monotonic",
}


def _stored(first: pl.Expr, last: pl.Expr) -> pl.Expr:
    """
    How a record is stored, as ``direction.tsv`` has it (one of
    :data:`DIRECTION_STORED`): its last pressure deeper than its first, shallower,
    the same, or no pressure.
    """
    return (
        pl.when(first.is_null() | last.is_null())
        .then(pl.lit("no_pres"))
        .when(last > first)
        .then(pl.lit("down"))
        .when(last < first)
        .then(pl.lit("up"))
        .otherwise(pl.lit("flat"))
    )


def pressure_order_direction_table(config: BuildConfig, reports: str) -> pl.DataFrame:
    """
    The records ``checkpres`` counts as reversed or non-monotonic, by their
    ``DIRECTION`` mark and how they are stored.

    ``convert/checkpres/<stem>.profiles.tsv`` lists every such record with
    its mark (ctddump 0.39 on) and its first and last pressure, so the
    counts are over the records ``conversion_pressure_order`` counts, and
    each dataset's rows add up to its ``n_reversed`` and
    ``n_non_monotonic`` there. ``stored`` reads the first and last pressure
    as ``direction_marks`` does: a record stored wholly bottom up is ``up``;
    a non-monotonic one is ``up`` when it ends shallower than it starts.

    :param config: The build configuration.
    :param reports: The ctddump ``report`` directory.
    :return: One row per dataset, ``direction`` (one of
             :data:`DIRECTION_MARKS`) and ``stored`` (one of
             :data:`DIRECTION_STORED`), every pair, with ``n_reversed`` and
             ``n_non_monotonic``; a dataset whose list has no mark is left
             out.
    :raises ValueError: If a list has a mark or kind not listed.
    """
    grid = pl.DataFrame(
        {
            "direction": [d for d in DIRECTION_MARKS for _ in DIRECTION_STORED],
            "stored": DIRECTION_STORED * len(DIRECTION_MARKS),
        }
    )
    frames = []
    for spec in _sourced(config):
        path = os.path.join(
            reports, "convert", "checkpres", f"{spec.source}.profiles.tsv"
        )
        if not os.path.isfile(path):
            continue
        table = _read_tsv(path)
        if "direction" not in table.columns:
            continue
        table = table.select(
            pl.col("kind"),
            pl.col("direction").fill_null("").str.strip_chars().replace("", "none"),
            _stored(_number("pres_first"), _number("pres_last")).alias("stored"),
        )
        for column, known in (
            ("direction", DIRECTION_MARKS),
            ("kind", list(PRESSURE_ORDER_KINDS)),
        ):
            unknown = sorted(set(table[column].drop_nulls().to_list()) - set(known))
            if unknown:
                raise ValueError(
                    f"The pressure order list of {spec.id} has {column} "
                    f"{unknown}; expected one of {known}."
                )
        counts = table.group_by("direction", "stored").agg(
            *[
                (pl.col("kind") == kind).sum().cast(pl.Int64).alias(name)
                for kind, name in PRESSURE_ORDER_KINDS.items()
            ]
        )
        frames.append(
            grid.join(
                counts, on=["direction", "stored"], how="left", maintain_order="left"
            )
            .with_columns(
                [pl.col(c).fill_null(0) for c in PRESSURE_ORDER_KINDS.values()]
            )
            .select(_label_columns(spec) + [pl.all()])
        )
    return _concat(frames)


#: The dimension that numbers a source file's records (one profile each, as
#: ``checkpres`` counts them): ``TIME`` in the NRT products, ``N_PROF`` in
#: CORA. The first one a file's header lists is used.
RECORD_DIMENSIONS: List[str] = ["N_PROF", "TIME"]


#: The count columns of :func:`record_table`.
RECORD_COLUMNS: List[str] = [
    "n_files",
    "n_records",
    "n_checked",
    "n_no_pres",
    "n_converted",
    "n_merged_records",
    "n_unchecked",
]

_DIMENSIONS_LINE = re.compile(r"^  dimensions:\s*$")
_SECTION_LINE = re.compile(r"^  \S")
_DIMENSION_LINE = re.compile(r"^    (\w+):\s*(\d+)\s*$")


def _header_records(path: str) -> Tuple[int, Optional[int]]:
    """
    The files a ctddump header YAML lists, and their records summed.

    :param path: ``header/<stem>.yaml``.
    :return: The number of files, and of records; None when no file lists
             a :data:`RECORD_DIMENSIONS` entry among its dimensions.
    """
    files, records, seen = 0, 0, False
    found: Dict[str, int] = {}
    in_dimensions = False

    def close() -> int:
        nonlocal seen
        for name in RECORD_DIMENSIONS:
            if name in found:
                seen = True
                return found[name]
        return 0

    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if _FILE_LINE.match(line):
                records += close()
                files += 1
                found, in_dimensions = {}, False
            elif _DIMENSIONS_LINE.match(line):
                in_dimensions = True
            elif _SECTION_LINE.match(line):
                in_dimensions = False
            elif in_dimensions:
                dimension = _DIMENSION_LINE.match(line)
                if dimension:
                    found[dimension.group(1)] = int(dimension.group(2))
    records += close()
    return files, records if seen else None


def record_table(config: BuildConfig, reports: str, headers: str) -> pl.DataFrame:
    """
    Why ``checkpres`` counts more profiles than ``concat convert`` keeps.

    The per-file conversion keeps each record of a source file as a
    profile, and ``checkpres`` counts those. ``concat convert`` then drops
    the observations without a pressure and numbers the profiles by
    ``platform_code``, ``profile_timestamp``, ``longitude`` and
    ``latitude``: records of one platform with the same time and position
    become one profile. ``n_merged_records`` counts the records that joined an
    earlier one; nothing else is dropped while ``n_no_pres`` is 0.

    :param config: The build configuration.
    :param reports: The ctddump ``report`` directory.
    :param headers: The ctddump ``header`` directory.
    :return: One row per dataset with all three reports: ``n_files`` and
             ``n_records`` from the header, ``n_checked`` and ``n_no_pres``
             from ``checkpres``, ``n_converted`` from the step report,
             ``n_merged_records`` (checked less converted) and ``n_unchecked``
             (records neither checked nor counted as without pressure).
    """
    frames = []
    for spec in _sourced(config):
        header = os.path.join(headers, f"{spec.source}.yaml")
        summary = os.path.join(
            reports, "convert", "checkpres", f"{spec.source}.summary.tsv"
        )
        converted = os.path.join(reports, "convert", f"{spec.source}.parquet.tsv")
        if not all(os.path.isfile(p) for p in (header, summary, converted)):
            continue
        files, records = _header_records(header)
        checked = _read_tsv(summary).head(1)
        n_checked = int(float(checked["n_profiles"][0]))
        n_no_pres = int(float(checked["n_no_pres"][0]))
        n_converted = int(
            _read_tsv(converted).select(_number("n_profiles").sum()).item()
        )
        frames.append(
            pl.DataFrame(
                {
                    "n_files": [files],
                    "n_records": [records],
                    "n_checked": [n_checked],
                    "n_no_pres": [n_no_pres],
                    "n_converted": [n_converted],
                    "n_merged_records": [n_checked - n_converted],
                    "n_unchecked": [
                        None if records is None else records - n_checked - n_no_pres
                    ],
                },
                schema={c: pl.Int64 for c in RECORD_COLUMNS},
            ).select(_label_columns(spec) + [pl.all()])
        )
    return _concat(frames)


#: The columns of ``conversion_dates``, after the dataset labels.
DATE_COLUMNS = [
    "date_source",
    "n_files",
    "n_files_dated",
    "declared_first",
    "declared_last",
    "region_first",
    "region_last",
]

_GLOBAL_ATTRIBUTES_LINE = re.compile(r"^  global_attributes:\s*$")
_COVERAGE_START_LINE = re.compile(
    r"^    time_coverage_start:\s*['\"]?(\d{4}-\d{2}-\d{2})"
)
#: A date in a file name, as CORA's daily files carry it:
#: ``CO_DMQCGL01_19870324_PR_CT``.
_NAME_DATE = re.compile(r"_(\d{4})(\d{2})(\d{2})(?:_|$)")


def _header_dates(path: str) -> Tuple[int, List[str], List[str]]:
    """
    The dates a ctddump header YAML gives its files.

    A file is dated by its ``time_coverage_start`` global attribute, the
    first profile it says it holds, or failing that by a date in its name.
    Neither says when the file ends, except a name date of a daily file.

    :param path: ``header/<stem>.yaml``.
    :return: The number of files, the ``time_coverage_start`` dates and the
             name dates, as ISO dates; a file has one date at most.
    """
    files = 0
    starts: List[str] = []
    names: List[str] = []
    name_date: Optional[str] = None
    start: Optional[str] = None
    in_attributes = False

    def close() -> None:
        if start is not None:
            starts.append(start)
        elif name_date is not None:
            names.append(name_date)

    with open(path, encoding="utf-8") as handle:
        for line in handle:
            found = _FILE_LINE.match(line)
            if found:
                if files:
                    close()
                files += 1
                dated = _NAME_DATE.search(found.group(1))
                name_date = "-".join(dated.groups()) if dated else None
                start, in_attributes = None, False
            elif _GLOBAL_ATTRIBUTES_LINE.match(line):
                in_attributes = True
            elif _SECTION_LINE.match(line):
                in_attributes = False
            elif in_attributes and start is None:
                coverage = _COVERAGE_START_LINE.match(line)
                if coverage:
                    start = coverage.group(1)
    if files:
        close()
    return files, starts, names


def _region_dates(path: str) -> Tuple[Optional[str], Optional[str]]:
    """
    The first and last profile date in ``markdup``'s parquet.

    :param path: ``<stem>.parquet``, written after ``clean`` cut the
                 product to its region and before ``dedup`` removed a
                 duplicate.
    :return: The two ISO dates, None when the file has no timestamp.
    """
    dates = (
        pl.scan_parquet(path)
        .select(
            pl.col("profile_timestamp").min().alias("first"),
            pl.col("profile_timestamp").max().alias("last"),
        )
        .collect()
        .row(0)
    )
    return tuple(None if d is None else d.date().isoformat() for d in dates)


def date_table(
    config: BuildConfig, headers: Optional[str], dups: Optional[str]
) -> pl.DataFrame:
    """
    The dates each product covers, as declared and as found in the region.

    No ctddump report records the profile dates ``concat convert`` wrote,
    so this gives what can be had either side of it. Declared: from the
    source files' header, the earliest ``time_coverage_start`` (an NRT file
    states where it starts, not where it ends) or the first and last date
    in the names of daily files (CORA). Found: the first and last profile
    in ``markdup``'s parquet, inside the region and before ``dedup``.

    :param config: The build configuration.
    :param headers: The ctddump ``header`` directory, or None.
    :param dups: The directory holding ``markdup``'s ``<stem>.parquet``,
                 or None.
    :return: One row per dataset with either source: ``date_source``
             (``time_coverage_start``, ``file_name``, both joined by ``+``,
             or null), ``n_files`` and ``n_files_dated``,
             ``declared_first``, ``declared_last`` (null unless every file
             is dated by its name), ``region_first`` and ``region_last``.
    """
    frames = []
    for spec in _sourced(config):
        header = os.path.join(headers, f"{spec.source}.yaml") if headers else None
        parquet = os.path.join(dups, f"{spec.source}.parquet") if dups else None
        has_header = header is not None and os.path.isfile(header)
        has_parquet = parquet is not None and os.path.isfile(parquet)
        if not (has_header or has_parquet):
            continue
        files, starts, names = _header_dates(header) if has_header else (0, [], [])
        dated = starts + names
        sources = [
            name
            for name, found in (("time_coverage_start", starts), ("file_name", names))
            if found
        ]
        first, last = _region_dates(parquet) if has_parquet else (None, None)
        frames.append(
            pl.DataFrame(
                {
                    "date_source": ["+".join(sources) or None],
                    "n_files": [files if has_header else None],
                    "n_files_dated": [len(dated) if has_header else None],
                    "declared_first": [min(dated) if dated else None],
                    "declared_last": [
                        max(names) if names and len(names) == files else None
                    ],
                    "region_first": [first],
                    "region_last": [last],
                },
                schema={
                    c: pl.Int64 if c.startswith("n_") else pl.Utf8 for c in DATE_COLUMNS
                },
            ).select(_label_columns(spec) + [pl.all()])
        )
    return _concat(frames)


def pressure_order_profiles(spec: DatasetSpec, reports: str) -> Optional[pl.DataFrame]:
    """
    The profiles ctddump's ``checkpres`` found stepping down in pressure.

    ``convert/checkpres/<stem>.profiles.tsv`` lists each profile whose
    pressure decreases somewhere in the order the source file stores it,
    before ``concat convert`` sorts the levels. Its ``profile_no`` counts
    within one source file, so the profile is told by its file, platform,
    time and position instead.

    :param spec: The dataset.
    :param reports: The ctddump ``report`` directory.
    :return: ``filename``, ``platform_code``, ``profile_time`` (days, as
             nrtqclib's output has it), ``longitude``, ``latitude`` and
             ``kind`` (``reversed`` or ``non_monotonic``) and ``n_obs``, one
             row per listed profile; None when the dataset has no list, as before
             ctddump 0.37.
    """
    if not spec.source:
        return None
    path = os.path.join(reports, "convert", "checkpres", f"{spec.source}.profiles.tsv")
    if not os.path.isfile(path):
        return None
    return _read_tsv(path).select(
        pl.col("filename"),
        pl.col("platform_code"),
        _number("profile_time").alias("profile_time"),
        _number("longitude").alias("longitude"),
        _number("latitude").alias("latitude"),
        pl.col("kind"),
        _number("n_obs").cast(pl.Int64).alias("n_obs"),
    )


def upcast_cast_profiles(spec: DatasetSpec, reports: str) -> Optional[pl.DataFrame]:
    """
    The full casts ctddump's ``droppres`` handled in the cleaned data.

    ``clean/droppres/<stem>.profiles.tsv`` lists one row per cast inside the
    region and after ``dropqc``, before ``dropna`` and ``dedup``: its source
    file, platform, time and position, which also find it after the merge,
    and its ``case`` (one of :data:`CAST_CASES`). A cast is one profile of
    the merged data, whatever records it came from.

    :param spec: The dataset.
    :param reports: The ctddump ``report`` directory.
    :return: ``filename``, ``platform_code``, ``profile_timestamp`` (text, to
             the second), ``longitude``, ``latitude``, ``case``, ``n_kept``
             and ``n_dropped`` (levels), ``pres_deepest``, ``rise_dbar`` and
             ``rise_share``, one row per cast; None when the dataset has no
             list, as before ctddump 0.38.
    :raises ValueError: If the list has a case not in :data:`CAST_CASES`.
    """
    if not spec.source:
        return None
    path = cast_list_path(reports, spec.source, "profiles")
    if not os.path.isfile(path):
        return None
    table = _read_tsv(path)
    unknown = sorted(set(table["case"].drop_nulls().to_list()) - set(CAST_CASES))
    if unknown:
        raise ValueError(
            f"The droppres list of {spec.id} has cases {unknown}; expected one "
            f"of {CAST_CASES}."
        )
    table = _with_kept_order(table, _order_list_path(spec, reports))
    return table.select(
        pl.col("filename"),
        pl.col("platform_code"),
        pl.col("profile_timestamp"),
        _number("longitude").alias("longitude"),
        _number("latitude").alias("latitude"),
        pl.col("case"),
        _number("n_kept").cast(pl.Int64).alias("n_kept"),
        _number("n_dropped").cast(pl.Int64).alias("n_dropped"),
        _number("pres_deepest").alias("pres_deepest"),
        _number("rise_dbar").alias("rise_dbar"),
        _number("rise_share").alias("rise_share"),
        "kept_unsorted",
        "kept_max_decrease",
    )


def _order_list_path(spec: DatasetSpec, reports: str) -> str:
    """The path of a dataset's pressure order list (``checkpres``)."""
    return os.path.join(reports, "convert", "checkpres", f"{spec.source}.profiles.tsv")


def _with_kept_order(casts: pl.DataFrame, order_path: str) -> pl.DataFrame:
    """
    A cast list (``droppres``'s or ``markpres``'s ``profiles.tsv``, as read)
    with whether the downcast kept of each split cast was itself stored out
    of order.

    A split cast (``split_records``, or ``split_by_mark``, whose ``D``
    record is kept) lists its records in ``profile_no`` and
    ``profile_no_dropped`` the upcast records dropped; the rest are the
    downcast records kept. A kept record is stored out of order when the
    pressure order list (``convert/checkpres/<stem>.profiles.tsv``, over
    whole files, keyed by file, platform and ``profile_no``) holds it. A cast
    in one record cannot be told this way: its downcast and its upcast are
    one record, which the list always holds.

    :param casts: The cast list, every column as text.
    :param order_path: The pressure order list.
    :return: ``casts`` with ``kept_unsorted`` (bool: a kept record is in the
             list) and ``kept_max_decrease`` (dbar: the largest step back in
             pressure of the kept records, null when none steps back), both
             null for the cases other than :data:`SPLIT_CASES` and when
             there is no list.
    """
    split = pl.col("case").is_in(SPLIT_CASES)
    if not os.path.isfile(order_path):
        return casts.with_columns(
            pl.lit(None, pl.Boolean).alias("kept_unsorted"),
            pl.lit(None, pl.Float64).alias("kept_max_decrease"),
        )
    order_list = _read_tsv(order_path)
    listed = order_list.select(
        "filename",
        "platform_code",
        pl.col("profile_no").str.strip_chars().alias("_record"),
        pl.lit(True).alias("_listed"),
        (
            _number("max_decrease")
            if "max_decrease" in order_list.columns
            else pl.lit(None, pl.Float64)
        ).alias("_decrease"),
    ).unique(["filename", "platform_code", "_record"])
    indexed = casts.with_row_index("_cast")
    kept = (
        indexed.filter(split)
        .select(
            "_cast",
            "filename",
            "platform_code",
            pl.col("profile_no")
            .str.split(",")
            .list.eval(pl.element().str.strip_chars())
            .list.set_difference(
                pl.col("profile_no_dropped")
                .fill_null("")
                .str.split(",")
                .list.eval(pl.element().str.strip_chars())
            )
            .alias("_record"),
        )
        .explode("_record", empty_as_null=True)
        .join(listed, on=["filename", "platform_code", "_record"], how="left")
        .group_by("_cast")
        .agg(
            pl.col("_listed").fill_null(False).any().alias("kept_unsorted"),
            pl.col("_decrease").max().alias("kept_max_decrease"),
        )
    )
    return (
        indexed.join(kept, on="_cast", how="left")
        .sort("_cast")
        .drop("_cast")
        .with_columns(
            pl.when(split).then(pl.col("kept_unsorted")).alias("kept_unsorted"),
            pl.when(split).then(pl.col("kept_max_decrease")).alias("kept_max_decrease"),
        )
    )


def _cast_counts(table: pl.DataFrame, prefix: str) -> pl.DataFrame:
    """
    The casts of one upcast ``profiles.tsv`` (with :func:`_with_kept_order`'s
    columns) per case: how many, on how many platforms, the levels kept and
    dropped, and how many split casts kept a downcast stored out of order,
    every case of :data:`CAST_CASES` present, under column names led by
    ``prefix``. The last is null for the other cases, and when there is no
    pressure order list.
    """
    cases = pl.DataFrame({"case": CAST_CASES})
    unsorted = f"{prefix}kept_unsorted"
    counts = table.group_by("case").agg(
        pl.len().cast(pl.Int64).alias(f"{prefix}casts"),
        pl.col("platform_code").n_unique().cast(pl.Int64).alias(f"{prefix}platforms"),
        _number("n_kept").sum().cast(pl.Int64).alias(f"{prefix}levels_kept"),
        _number("n_dropped").sum().cast(pl.Int64).alias(f"{prefix}levels_dropped"),
        pl.when(pl.col("kept_unsorted").is_not_null().any())
        .then(pl.col("kept_unsorted").sum())
        .cast(pl.Int64)
        .alias(unsorted),
    )
    known = (
        table["kept_unsorted"].is_not_null().any()
        or not table["case"].is_in(SPLIT_CASES).any()
    )
    return (
        cases.join(counts, on="case", how="left")
        .with_columns(pl.exclude("case", unsorted).fill_null(0))
        .with_columns(
            pl.when(pl.col("case").is_in(SPLIT_CASES) & pl.lit(known))
            .then(pl.col(unsorted).fill_null(0))
            .alias(unsorted)
        )
    )


def upcast_table(config: BuildConfig, reports: str) -> pl.DataFrame:
    """
    The full casts ctddump found and what it did with them, per case.

    Two counts of each case: over whole files, before any filter, from
    ``markpres`` (``convert/upcast/<stem>.profiles.tsv``, the ``*_files``
    columns), and in the cleaned data, inside the region and after
    ``dropqc``, from ``droppres`` (``clean/droppres/<stem>.profiles.tsv``).
    The analyses add how many of the cleaned casts nrtqclib tested, after
    ``dropna`` and ``dedup``.

    For split casts (:data:`SPLIT_CASES`), ``n_kept_unsorted`` and
    ``n_files_kept_unsorted`` count
    those whose downcast kept was itself stored out of order (see
    :func:`_with_kept_order`), and ``kept_decrease_median`` is the median of
    their largest steps back (dbar), in the cleaned data.

    :param config: The build configuration.
    :param reports: The ctddump ``report`` directory.
    :return: One row per dataset and case of :data:`CAST_CASES`, for the
             datasets with a ``droppres`` list.
    """
    frames = []
    for spec in _sourced(config):
        cleaned = cast_list_path(reports, spec.source, "profiles")
        if not os.path.isfile(cleaned):
            continue
        order_path = _order_list_path(spec, reports)
        casts = _with_kept_order(_read_tsv(cleaned), order_path)
        table = _cast_counts(casts, "n_").join(
            casts.filter(pl.col("kept_unsorted").fill_null(False))
            .group_by("case")
            .agg(pl.col("kept_max_decrease").median().alias("kept_decrease_median")),
            on="case",
            how="left",
        )
        whole = os.path.join(
            reports, "convert", "upcast", f"{spec.source}.profiles.tsv"
        )
        if os.path.isfile(whole):
            files = _cast_counts(
                _with_kept_order(_read_tsv(whole), order_path), "n_files_"
            ).select(
                "case",
                "n_files_casts",
                "n_files_levels_dropped",
                "n_files_kept_unsorted",
            )
            table = table.join(files, on="case", how="left")
        frames.append(
            table.with_columns(
                pl.col("case")
                .replace_strict(CAST_CASES, list(range(len(CAST_CASES))))
                .alias("case_order")
            )
            .sort("case_order")
            .drop("case_order")
            .select(_label_columns(spec) + [pl.all()])
        )
    return _concat(frames)


def upcast_settings_table(config: BuildConfig, reports: str) -> pl.DataFrame:
    """
    The upcast counts over whole files at other settings of the check.

    ctddump's ``convert_data.sh sweep`` recounts the casts at the defaults
    and with one setting changed at a time, into
    ``convert/upcast/sweep/<setting>/<stem>.summary.tsv``. The defaults are
    the settings of ``convert/upcast/<stem>.summary.tsv``, the run's own.

    :param config: The build configuration.
    :param reports: The ctddump ``report`` directory.
    :return: One row per dataset and setting: ``setting`` (the directory
             name), ``changed`` (``default``, or the setting that differs
             from the default: ``levels``, ``rise`` or ``dbar``), the three
             settings and the counts of :data:`UPCAST_COUNT_COLUMNS`.
    """
    sweep = os.path.join(reports, "convert", "upcast", "sweep")
    names = {
        "min_upcast_levels": "levels",
        "min_upcast_rise": "rise",
        "min_upcast_dbar": "dbar",
    }
    frames = []
    for spec in _sourced(config):
        default_path = os.path.join(
            reports, "convert", "upcast", f"{spec.source}.summary.tsv"
        )
        if not (os.path.isfile(default_path) and os.path.isdir(sweep)):
            continue
        default = _read_tsv(default_path).row(0, named=True)
        defaults = {c: float(default[c]) for c in UPCAST_SETTING_COLUMNS}
        rows = []
        for setting in sorted(os.listdir(sweep)):
            path = os.path.join(sweep, setting, f"{spec.source}.summary.tsv")
            if not os.path.isfile(path):
                continue
            row = _read_tsv(path).row(0, named=True)
            changed = [
                names[c]
                for c in UPCAST_SETTING_COLUMNS
                if abs(float(row[c]) - defaults[c]) > 1e-9
            ]
            rows.append(
                {
                    "setting": setting,
                    "changed": "+".join(changed) if changed else "default",
                    **{c: float(row[c]) for c in UPCAST_SETTING_COLUMNS},
                    **{
                        c: int(float(row[c])) if row.get(c) not in (None, "") else None
                        for c in UPCAST_COUNT_COLUMNS
                    },
                }
            )
        if not rows:
            continue
        schema = {"setting": pl.Utf8, "changed": pl.Utf8}
        schema.update({c: pl.Float64 for c in UPCAST_SETTING_COLUMNS})
        schema.update({c: pl.Int64 for c in UPCAST_COUNT_COLUMNS})
        table = pl.DataFrame(rows, schema=schema)
        frames.append(
            table.with_columns((pl.col("changed") != "default").alias("_d"))
            .sort("_d", *UPCAST_SETTING_COLUMNS)
            .drop("_d")
            .select(_label_columns(spec) + [pl.all()])
        )
    return _concat(frames)


def upcast_platform_table(config: BuildConfig, reports: str) -> pl.DataFrame:
    """
    The full casts in the cleaned data per platform, from ``droppres``'s
    ``clean/droppres/<stem>.platforms.tsv``.

    :param config: The build configuration.
    :param reports: The ctddump ``report`` directory.
    :return: One row per dataset and platform with a cast: the counts of
             :data:`UPCAST_COUNT_COLUMNS` but ``n_platforms``, the dates of
             its first and last cast, and ``n_kept_unsorted``, its split
             casts whose downcast kept was stored out of order (see
             :func:`_with_kept_order`; null without split casts).
    """
    counts = [c for c in UPCAST_COUNT_COLUMNS if c != "n_platforms"]
    frames = []
    for spec in _sourced(config):
        path = cast_list_path(reports, spec.source, "platforms")
        if not os.path.isfile(path):
            continue
        table = _read_tsv(path)
        if not table.height:
            continue
        casts_path = cast_list_path(reports, spec.source, "profiles")
        unsorted = (
            _with_kept_order(_read_tsv(casts_path), _order_list_path(spec, reports))
            .filter(pl.col("case").is_in(SPLIT_CASES))
            .group_by("platform_code")
            .agg(pl.col("kept_unsorted").sum().cast(pl.Int64).alias("n_kept_unsorted"))
            if os.path.isfile(casts_path)
            else pl.DataFrame(
                schema={"platform_code": pl.Utf8, "n_kept_unsorted": pl.Int64}
            )
        )
        frames.append(
            table.select(
                "platform_code",
                *[
                    _number(c).cast(pl.Int64).alias(c)
                    if c in table.columns
                    else pl.lit(None, pl.Int64).alias(c)
                    for c in counts
                ],
                "first_date",
                "last_date",
            )
            .join(unsorted, on="platform_code", how="left")
            .with_columns(
                pl.when(
                    (pl.col("n_split_records") > 0)
                    | (pl.col("n_split_by_mark").fill_null(0) > 0)
                )
                .then(pl.col("n_kept_unsorted").fill_null(0))
                .alias("n_kept_unsorted")
            )
            .sort("n_levels_dropped", "platform_code", descending=[True, False])
            .select(_label_columns(spec) + [pl.all()])
        )
    return _concat(frames)


def direction_table(config: BuildConfig, reports: str) -> pl.DataFrame:
    """
    The records of every source file by their ``DIRECTION`` mark, how they
    are stored and ``markpres``'s class, per platform, from ctddump 0.39's
    ``convert/upcast/<stem>.direction.tsv``.

    A record is one ``profile_no`` of one source file. The counts are over
    whole files, before the region and QC filters, every record counted,
    marked or not. Products that read the same files count the same records:
    the Arctic and Mediterranean NRT global products share platforms, so
    their rows must not be added.

    :param config: The build configuration.
    :param reports: The ctddump ``report`` directory.
    :return: One row per dataset, platform, ``direction`` (one of
             :data:`DIRECTION_MARKS`), ``stored`` (one of
             :data:`DIRECTION_STORED`) and ``class`` (one of
             :data:`DIRECTION_CLASSES`): ``n_records``.
    :raises ValueError: If a report has a mark, stored order or class not
                        listed.
    """
    frames = []
    for spec in _sourced(config):
        path = os.path.join(
            reports, "convert", "upcast", f"{spec.source}.direction.tsv"
        )
        if not os.path.isfile(path):
            continue
        table = _read_tsv(path).select(
            "platform_code",
            pl.col("direction").fill_null("").str.strip_chars(),
            "stored",
            "class",
            _number("n_records").cast(pl.Int64).alias("n_records"),
        )
        table = table.with_columns(
            pl.when(pl.col("direction") == "")
            .then(pl.lit("none"))
            .otherwise(pl.col("direction"))
            .alias("direction")
        )
        for column, known in (
            ("direction", DIRECTION_MARKS),
            ("stored", DIRECTION_STORED),
            ("class", DIRECTION_CLASSES),
        ):
            unknown = sorted(set(table[column].drop_nulls().to_list()) - set(known))
            if unknown:
                raise ValueError(
                    f"The direction report of {spec.id} has {column} {unknown}; "
                    f"expected one of {known}."
                )
        if not table.height:
            continue
        frames.append(
            table.group_by("platform_code", "direction", "stored", "class")
            .agg(pl.col("n_records").sum())
            .with_columns(
                *[
                    pl.col(c)
                    .replace_strict(known, list(range(len(known))))
                    .alias(f"_{c}")
                    for c, known in (
                        ("direction", DIRECTION_MARKS),
                        ("stored", DIRECTION_STORED),
                        ("class", DIRECTION_CLASSES),
                    )
                ]
            )
            .sort("platform_code", "_direction", "_stored", "_class")
            .drop("_direction", "_stored", "_class")
            .select(_label_columns(spec) + [pl.all()])
        )
    return _concat(frames)


def direction_file_table(config: BuildConfig, reports: str) -> pl.DataFrame:
    """
    The source files with and without a ``DIRECTION`` variable, and their
    records by mark, per dataset, from ctddump 0.42's
    ``convert/upcast/<stem>.direction_files.tsv``.

    Whole files, before the region and QC filters, as ``direction.tsv``. A
    product whose files have no variable at all is a fact of the product,
    which the page says once rather than on each of its profiles.

    :param config: The build configuration.
    :param reports: The ctddump ``report`` directory.
    :return: One row per dataset: ``n_files``, ``n_files_with``,
             ``n_files_without``, ``n_records`` and the records by mark
             (``n_a``, ``n_d``, ``n_u``, ``n_fill``, ``n_none``); empty
             before 0.42.
    """
    counts = ["n_records", "n_a", "n_d", "n_u", "n_fill", "n_none"]
    frames = []
    for spec in _sourced(config):
        path = os.path.join(
            reports, "convert", "upcast", f"{spec.source}.direction_files.tsv"
        )
        if not os.path.isfile(path):
            continue
        table = _read_tsv(path)
        if not table.height:
            continue
        files = table.group_by("filename").agg(
            (pl.col("direction_variable").str.strip_chars() == "yes")
            .any()
            .alias("with")
        )
        totals = table.select(
            [_number(c).cast(pl.Int64).sum().alias(c) for c in counts]
        )
        frames.append(
            pl.DataFrame(
                {
                    "n_files": [files.height],
                    "n_files_with": [int(files["with"].sum())],
                    "n_files_without": [int((~files["with"]).sum())],
                }
            )
            .hstack(totals)
            .select(_label_columns(spec) + [pl.all()])
        )
    return _concat(frames)


def upcast_settings(config: BuildConfig, reports: str) -> Dict[str, Dict[str, Any]]:
    """
    The settings ``markpres``'s upcast check ran with, per dataset, from
    ``convert/upcast/<stem>.summary.tsv``, for ``meta.json``.

    ``upcast`` is what became of the upcasts: ``markpass``'s ``upcast``
    (``clean/markpass/<stem>.summary.tsv``, ctddump 0.41 and later; ``keep``
    by default), else ``markpres``'s. ``markpres_upcast`` is ``markpres``'s
    own value, whose ``drop`` since 0.41 means only that it marked the
    upcasts, which the merge then keeps apart (``keep`` marks nothing, and
    the passes are sorted together as before 0.38).

    :param config: The build configuration.
    :param reports: The ctddump ``report`` directory.
    :return: ``{dataset id: {upcast, markpres_upcast, min_upcast_levels,
             min_upcast_rise, min_upcast_dbar}}``, for the datasets with a
             summary.
    """
    settings: Dict[str, Dict[str, Any]] = {}
    for spec in _sourced(config):
        path = os.path.join(reports, "convert", "upcast", f"{spec.source}.summary.tsv")
        if not os.path.isfile(path):
            continue
        row = _read_tsv(path).row(0, named=True)
        marked = row.get("upcast")
        passes = os.path.join(
            reports, "clean", "markpass", f"{spec.source}.summary.tsv"
        )
        kept = (
            _read_tsv(passes).row(0, named=True).get("upcast")
            if os.path.isfile(passes)
            else None
        )
        settings[spec.id] = {
            "upcast": kept if kept is not None else marked,
            "markpres_upcast": marked,
            **{c: float(row[c]) for c in UPCAST_SETTING_COLUMNS},
        }
    return settings


def dropped_platform_table(config: BuildConfig, reports: str) -> pl.DataFrame:
    """
    The profiles ctddump's ``dropqc`` step dropped, per platform.

    ``dropqc`` keeps a profile only if its time and position flags are both
    good or missing, and drops it before seastamp runs, so nothing stamps
    where it was. The per-platform reports before and after the step give
    how many each platform lost and the range of its positions before. A
    platform whose positions all fall on one point is ``fixed``: that point
    is where every one of its dropped profiles was, and it is kept as
    ``longitude`` and ``latitude``. Any other platform is left without one.

    :param config: The build configuration.
    :param reports: The ctddump ``report`` directory.
    :return: One row per dataset and platform present before the step,
             dropped profiles or not.
    """
    frames = []
    for spec in _sourced(config):
        before_path = os.path.join(reports, "convert", f"{spec.source}.parquet.tsv")
        after_path = os.path.join(
            reports, "clean", "dropqc", f"{spec.source}.parquet.tsv"
        )
        if not (os.path.isfile(before_path) and os.path.isfile(after_path)):
            continue
        before = _read_tsv(before_path)
        bounds = ["longitude_min", "longitude_max", "latitude_min", "latitude_max"]
        if all(c in before.columns for c in bounds):
            fixed = (_number("longitude_min") == _number("longitude_max")) & (
                _number("latitude_min") == _number("latitude_max")
            )
        else:
            fixed = pl.lit(False)
        after = _read_tsv(after_path).select(
            "platform_code", _number("n_profiles").cast(pl.Int64).alias("n_after")
        )
        table = (
            before.select(
                "platform_code",
                _number("n_profiles").cast(pl.Int64).alias("n_before"),
                fixed.fill_null(False).alias("fixed"),
                *[
                    _number(c) if c in before.columns else pl.lit(None, pl.Float64)
                    for c in ("longitude_min", "latitude_min")
                ],
            )
            .join(after, on="platform_code", how="left")
            .with_columns(
                (pl.col("n_before") - pl.col("n_after").fill_null(0)).alias(
                    "n_dropped"
                ),
                pl.when(pl.col("fixed"))
                .then(pl.col("longitude_min"))
                .alias("longitude"),
                pl.when(pl.col("fixed")).then(pl.col("latitude_min")).alias("latitude"),
            )
            .select(
                "platform_code",
                "n_before",
                "n_dropped",
                "fixed",
                "longitude",
                "latitude",
            )
        )
        frames.append(table.select(_label_columns(spec) + [pl.all()]))
    return _concat(frames)


#: Duplicate groups larger than this are pooled into one size class.
DUP_SIZE_CAP: int = 10

#: The kinds of duplicate group, in the order the tables list them.
DUP_KINDS: List[str] = ["within", "across", "both"]

#: How many multi-platform platform sets to keep per dataset, commonest
#: first. The rest are summed into a row of their own.
DUP_PLATFORM_SETS: int = 15

#: How far apart in time the members of a group (or the two profiles of a
#: pair) are, in order: the same second; under a minute; under an hour; and
#: more, which still means the same date, since ctddump groups by date.
DUP_TIME_CLASSES: List[str] = [
    "same_second",
    "within_minute",
    "within_hour",
    "same_date",
]

#: The upper ends of the time classes but the last, in seconds, exclusive.
DUP_TIME_LIMITS_S: List[float] = [1.0, 60.0, 3600.0]

#: The time classes that count as the same time for :data:`DUP_MATCHES`.
DUP_SAME_TIME: List[str] = ["same_second", "within_minute"]

#: Whether every member has the same number of levels.
DUP_LEVEL_CLASSES: List[str] = ["same", "differ"]

#: How the values of members with the same number of levels compare, level
#: by level in stored order: all equal (missing equal to missing); all
#: within :data:`DUP_VALUE_TOLERANCES`; all within the wider
#: :data:`DUP_NEAR_TOLERANCES`; or not. ``not_compared`` is a group whose
#: members differ in their number of levels.
DUP_VALUE_CLASSES: List[str] = [
    "identical",
    "close",
    "near",
    "different",
    "not_compared",
]

#: The largest spread across members at one level that still counts as
#: ``close``, per variable, in the variable's unit. A variable missing from
#: the data is left out of the comparison.
DUP_VALUE_TOLERANCES: Dict[str, float] = {"pres": 0.1, "temp": 0.001, "psal": 0.001}

#: The largest spread that still counts as ``near``: one copy holding
#: temperature or salinity to two decimals where another holds three. Each
#: product, region or CORA may round differently; ``near`` keeps those
#: groups apart from both ``close`` and ``different``.
DUP_NEAR_TOLERANCES: Dict[str, float] = {"pres": 0.1, "temp": 0.01, "psal": 0.01}

#: The values are stored in single precision, so a spread of exactly the
#: tolerance can come out a little above it. A spread up to this factor of
#: the tolerance is still ``close`` (or ``near``).
DUP_TOLERANCE_SLACK: float = 1.01

#: How many observations of duplicate groups :func:`duplicate_checks` reads
#: at a time. All of CORA Arctic's at once peaked at 3.4 GB; each chunk scans
#: the file again, which takes a few seconds.
DUP_CHUNK_LEVELS: int = 5_000_000

#: Whether the members sit at exactly one position, or only within the
#: 0.001 degree that ctddump groups by.
DUP_POSITION_CLASSES: List[str] = ["equal", "within"]

#: A position counts as whole degrees when both coordinates are this close
#: to an integer.
DUP_WHOLE_DEGREE_TOLERANCE: float = 1e-6

#: What a group or pair is taken to be: ``confirmed``, the same time and
#: values ``identical`` or ``close``; ``same_time``, the same time but not
#: those values (``near`` among them); ``candidate``, everything else.
DUP_MATCHES: List[str] = ["confirmed", "same_time", "candidate"]

#: Which member of a group survives ``dedup``, as found in nrtqclib's output:
#: ``most_obs``, the one member with the most observations; ``first_of_tied``,
#: of members tied on the most, the first in ``markdup``'s row order (the
#: rule ctddump states); ``other``, any other member; ``none`` or
#: ``several`` when no member, or more than one, reached the output.
#: From ctddump 0.43.1 on, the list says which members ``dedup`` drops
#: (``dup_drop``) and the rest are kept, linked: ``as_listed`` when exactly
#: those reached the output, ``kept_missing`` when a member not dropped is
#: absent, ``dropped_present`` when a dropped one is there.
DUP_KEPT: List[str] = [
    "most_obs",
    "first_of_tied",
    "other",
    "none",
    "several",
    "as_listed",
    "kept_missing",
    "dropped_present",
]


def _order(column: str, values: List[str]) -> pl.Expr:
    """A text column as its position in ``values``, for sorting."""
    return pl.col(column).replace_strict(values, range(len(values)))


def time_class(seconds: pl.Expr) -> pl.Expr:
    """The :data:`DUP_TIME_CLASSES` entry for a time apart in seconds."""
    expr = pl.when(seconds < DUP_TIME_LIMITS_S[0]).then(pl.lit(DUP_TIME_CLASSES[0]))
    for limit, name in zip(DUP_TIME_LIMITS_S[1:], DUP_TIME_CLASSES[1:]):
        expr = expr.when(seconds < limit).then(pl.lit(name))
    return expr.otherwise(pl.lit(DUP_TIME_CLASSES[-1]))


def match_class() -> pl.Expr:
    """The :data:`DUP_MATCHES` entry from the ``time`` and ``values`` columns."""
    same_time = pl.col("time").is_in(DUP_SAME_TIME)
    return (
        pl.when(same_time & pl.col("values").is_in(["identical", "close"]))
        .then(pl.lit("confirmed"))
        .when(same_time)
        .then(pl.lit("same_time"))
        .otherwise(pl.lit("candidate"))
    )


def _within(
    spreads: List[pl.Expr], variables: List[str], tolerances: Dict[str, float]
) -> pl.Expr:
    """Whether every spread stays within its variable's tolerance."""
    if not spreads:
        return pl.lit(True)
    return pl.all_horizontal(
        [s <= tolerances[v] * DUP_TOLERANCE_SLACK for s, v in zip(spreads, variables)]
    )


def value_classes(levels: pl.LazyFrame, variables: List[str]) -> pl.DataFrame:
    """
    Compare the members of each group level by level.

    A level is ``identical`` when every member has the same value of every
    variable, or every member lacks it; ``close`` when the spread (largest
    minus smallest) stays within :data:`DUP_VALUE_TOLERANCES`; ``near``
    when it stays within :data:`DUP_NEAR_TOLERANCES`. A value
    missing in one member and present in another, or a level some member
    lacks, makes the level ``different``. A group takes the worst class of
    its levels.

    Two aggregations, one per level and one per group, so that no member is
    joined against another: the observations are read once.

    :param levels: ``_gid`` (the group), ``_size`` (its number of members),
                   ``_level`` (the level number, the same in every member)
                   and the variables, as floats.
    :param variables: The variables to compare, each in
                      :data:`DUP_VALUE_TOLERANCES`.
    :return: ``_gid`` and ``values``, one row per group.
    """
    per_level = levels.group_by("_gid", "_level").agg(
        pl.len().alias("_n"),
        pl.col("_size").first(),
        *[pl.col(v).max().alias(f"_max_{v}") for v in variables],
        *[pl.col(v).min().alias(f"_min_{v}") for v in variables],
        *[pl.col(v).null_count().alias(f"_nulls_{v}") for v in variables],
    )
    missing = pl.col("_n") != pl.col("_size")
    for v in variables:
        nulls = pl.col(f"_nulls_{v}")
        missing = missing | ((nulls > 0) & (nulls < pl.col("_n")))
    per_group = per_level.group_by("_gid").agg(
        missing.any().alias("_missing"),
        *[
            (pl.col(f"_max_{v}").cast(pl.Float64) - pl.col(f"_min_{v}"))
            .max()
            .alias(f"_spread_{v}")
            for v in variables
        ],
    )
    spreads = [pl.col(f"_spread_{v}").fill_null(0.0) for v in variables]
    identical = (
        pl.all_horizontal([s == 0 for s in spreads]) if spreads else pl.lit(True)
    )
    close = _within(spreads, variables, DUP_VALUE_TOLERANCES)
    near = _within(spreads, variables, DUP_NEAR_TOLERANCES)
    return (
        per_group.select(
            "_gid",
            pl.when(pl.col("_missing"))
            .then(pl.lit("different"))
            .when(identical)
            .then(pl.lit("identical"))
            .when(close)
            .then(pl.lit("close"))
            .when(near)
            .then(pl.lit("near"))
            .otherwise(pl.lit("different"))
            .alias("values"),
        )
    ).collect(engine="streaming")


def value_columns(scan: pl.LazyFrame) -> List[str]:
    """The variables of :data:`DUP_VALUE_TOLERANCES` that ``scan`` holds."""
    present = scan.collect_schema().names()
    return [v for v in DUP_VALUE_TOLERANCES if v in present]


def value_floats(variables: List[str]) -> List[pl.Expr]:
    """
    The variables as ``Float32``, NaN as missing. Single precision is how
    they are stored, and halves what the per-level aggregation holds.
    """
    return [pl.col(v).cast(pl.Float32).fill_nan(None).alias(v) for v in variables]


def duplicate_checks(path: str, observations: str) -> Optional[pl.DataFrame]:
    """
    Check each duplicate group of one ctddump list against time and values.

    :param path: The duplicates list ``markdup`` wrote, ``<stem>.dups.tsv``.
    :param observations: ``markdup``'s parquet beside it, whose ``is_dup``
                         marks every member of every group.
    :return: One row per group: ``dup_group``, ``n_profiles``,
             ``n_platforms``, ``platforms``, ``kind`` as
             :func:`_duplicate_groups` gives them, and ``time``, ``levels``,
             ``values``, ``position``, ``whole_degree`` and ``match``. None
             when the list lacks the time or position columns or the parquet
             is missing.
    """
    listed = _read_tsv(path)
    needed = {"profile_timestamp", "longitude", "latitude", "n_obs"}
    if not needed <= set(listed.columns) or not os.path.isfile(observations):
        return None
    lon, lat = _number("longitude"), _number("latitude")

    def whole(column: pl.Expr) -> pl.Expr:
        return (column - column.round(0)).abs() <= DUP_WHOLE_DEGREE_TOLERANCE

    stamp = pl.col("profile_timestamp").str.to_datetime(
        "%Y-%m-%d %H:%M:%S", strict=False
    )
    groups = listed.group_by("dup_group").agg(
        (stamp.max() - stamp.min()).dt.total_seconds().alias("_spread_s"),
        (_number("n_obs").n_unique() == 1).alias("_same_levels"),
        ((lon.n_unique() == 1) & (lat.n_unique() == 1)).alias("_equal"),
        (whole(lon) & whole(lat)).all().alias("whole_degree"),
    )

    # The groups whose members have the same number of levels, numbered
    # into chunks of about DUP_CHUNK_LEVELS observations.
    keys = (
        listed.select(
            pl.col("dup_group").cast(pl.UInt32).alias("_gid"),
            pl.col("platform_code"),
            pl.col("profile_no").cast(pl.UInt32),
            _number("n_obs"),
        )
        .join(
            groups.filter("_same_levels").select(
                pl.col("dup_group").cast(pl.UInt32).alias("_gid")
            ),
            on="_gid",
        )
        .sort("_gid", "platform_code", "profile_no")
        .with_columns((pl.col("n_obs").cum_sum() // DUP_CHUNK_LEVELS).alias("_chunk"))
        .with_columns(
            pl.len().over("_gid").cast(pl.UInt32).alias("_size"),
            pl.col("_chunk").first().over("_gid"),
        )
    )
    scan = pl.scan_parquet(observations)
    variables = value_columns(scan)
    parts = []
    for _, chunk in keys.group_by("_chunk", maintain_order=True):
        levels = (
            scan.filter(pl.col("is_dup"))
            .select(
                pl.col("platform_code").cast(pl.Utf8),
                pl.col("profile_no").cast(pl.UInt32),
                pl.col("observation_no").cast(pl.UInt32).alias("_level"),
                *value_floats(variables),
            )
            .join(
                chunk.select("platform_code", "profile_no", "_gid", "_size").lazy(),
                on=["platform_code", "profile_no"],
            )
            .drop("platform_code", "profile_no")
        )
        parts.append(value_classes(levels, variables))
    values = (
        pl.concat(parts)
        if parts
        else pl.DataFrame(schema={"_gid": pl.UInt32, "values": pl.Utf8})
    ).select(pl.col("_gid").cast(pl.Utf8).alias("dup_group"), "values")

    return (
        _duplicate_groups(path)
        .join(groups, on="dup_group", how="left")
        .join(values, on="dup_group", how="left")
        .select(
            "dup_group",
            "n_profiles",
            "n_removed",
            "n_platforms",
            "platforms",
            "kind",
            time_class(pl.col("_spread_s")).alias("time"),
            pl.when(pl.col("_same_levels"))
            .then(pl.lit("same"))
            .otherwise(pl.lit("differ"))
            .alias("levels"),
            pl.col("values").fill_null("not_compared"),
            pl.when(pl.col("_equal"))
            .then(pl.lit("equal"))
            .otherwise(pl.lit("within"))
            .alias("position"),
            "whole_degree",
        )
        .with_columns(match_class().alias("match"))
    )


def _kept_as_listed(
    table: pl.DataFrame, found: pl.DataFrame, keys: List[str], types: pl.Schema
) -> pl.DataFrame:
    """
    :func:`duplicate_kept` for a list that says what ``dedup`` drops
    (``dup_drop``, ctddump 0.43.1 on): whether exactly the members not
    dropped reached the output.
    """
    rows = (
        table.select(
            pl.col("dup_group"),
            *[pl.col(k).cast(types[k]) for k in keys],
            _true("dup_drop").alias("_drop"),
        )
        .join(found, on=keys, how="left")
        .with_columns(pl.col("_kept").fill_null(False))
    )
    return (
        rows.group_by("dup_group")
        .agg(
            (pl.col("_drop") & pl.col("_kept")).any().alias("_extra"),
            (~pl.col("_drop") & ~pl.col("_kept")).any().alias("_missing"),
        )
        .select(
            "dup_group",
            pl.when(pl.col("_extra"))
            .then(pl.lit("dropped_present"))
            .when(pl.col("_missing"))
            .then(pl.lit("kept_missing"))
            .otherwise(pl.lit("as_listed"))
            .alias("kept_by"),
        )
    )


def duplicate_kept(path: str, observations: str, output: str) -> Optional[pl.DataFrame]:
    """
    Which member of each duplicate group reached nrtqclib's output.

    ``dedup`` keeps the member with the most observation rows in
    ``markdup``'s parquet, ties going to the one that appears first there,
    and keeps ``platform_code`` and ``profile_no``. Both are read here: the
    rows and first row of each member from the parquet, and the members
    found in the output.

    :param path: The duplicates list ``markdup`` wrote, ``<stem>.dups.tsv``.
    :param observations: ``markdup``'s parquet beside it.
    :param output: nrtqclib's output for the dataset.
    :return: ``dup_group`` and ``kept_by``, one of :data:`DUP_KEPT`, per
             group. None when the parquet or the output is missing.
    """
    if not (os.path.isfile(observations) and os.path.isfile(output)):
        return None
    keys = ["platform_code", "profile_no"]
    members = (
        pl.scan_parquet(observations, row_index_name="_row")
        .filter(pl.col("is_dup"))
        .group_by(keys)
        .agg(pl.len().alias("_rows"), pl.col("_row").min().alias("_first"))
        .collect(engine="streaming")
    )
    out = pl.scan_parquet(output)
    types = out.collect_schema()
    members = members.with_columns(pl.col(k).cast(types[k]) for k in keys)
    found = (
        out.select(keys)
        .join(members.lazy().select(keys), on=keys, how="semi")
        .unique()
        .with_columns(pl.lit(True).alias("_kept"))
        .collect(engine="streaming")
    )
    table = _read_tsv(path)
    if "dup_drop" in table.columns:
        return _kept_as_listed(table, found, keys, types)
    listed = table.select(
        pl.col("dup_group"),
        *[pl.col(k).cast(types[k]) for k in keys],
    )
    group = pl.col("dup_group")
    most = pl.col("_rows") == pl.col("_rows").max().over(group)
    first = pl.col("_first") == pl.col("_first").filter(most).min().over(group)
    rows = (
        listed.join(members, on=keys, how="left")
        .join(found, on=keys, how="left")
        .with_columns(
            pl.col("_kept").fill_null(False),
            (most.sum().over(group) > 1).alias("_tied"),
            most.alias("_most"),
            (most & first).alias("_first_of_most"),
        )
    )
    return (
        rows.group_by("dup_group")
        .agg(
            pl.col("_kept").sum().alias("_n_kept"),
            pl.col("_tied").first(),
            pl.col("_most").filter(pl.col("_kept")).first().alias("_most"),
            pl.col("_first_of_most").filter(pl.col("_kept")).first().alias("_first"),
        )
        .select(
            "dup_group",
            pl.when(pl.col("_n_kept") == 0)
            .then(pl.lit("none"))
            .when(pl.col("_n_kept") > 1)
            .then(pl.lit("several"))
            .when(pl.col("_most") & ~pl.col("_tied"))
            .then(pl.lit("most_obs"))
            .when(pl.col("_first"))
            .then(pl.lit("first_of_tied"))
            .otherwise(pl.lit("other"))
            .alias("kept_by"),
        )
    )


def _duplicate_groups(path: str) -> pl.DataFrame:
    """
    The duplicate groups of one ctddump ``.dups.tsv``, one row per group.

    A group is ``within`` one platform when all its profiles carry the same
    platform code; ``across`` platforms when each carries a different one;
    and ``both`` when it spans two or more platforms and at least one of
    them reports the cast more than once. Before ctddump 0.43 ``dedup`` kept
    one profile of each group, so a group of ``n`` lost ``n - 1``; from 0.43.1
    on it drops only the members the list marks ``dup_drop`` and keeps the
    rest, linked.

    :param path: The duplicates list ``markdup`` wrote.
    :return: ``dup_group``, ``n_profiles``, ``n_removed``, ``n_platforms``,
             ``platforms`` (the sorted codes joined by `` + ``) and ``kind``.
    """
    listed = _read_tsv(path)
    if "dup_drop" in listed.columns:
        removed = _true("dup_drop").sum().cast(pl.Int64)
    else:
        removed = pl.len().cast(pl.Int64) - 1
    return (
        listed.group_by("dup_group")
        .agg(
            pl.len().cast(pl.Int64).alias("n_profiles"),
            removed.alias("n_removed"),
            pl.col("platform_code").n_unique().cast(pl.Int64).alias("n_platforms"),
            pl.col("platform_code").unique().sort().str.join(" + ").alias("platforms"),
        )
        .with_columns(
            pl.when(pl.col("n_platforms") == 1)
            .then(pl.lit("within"))
            .when(pl.col("n_profiles") > pl.col("n_platforms"))
            .then(pl.lit("both"))
            .otherwise(pl.lit("across"))
            .alias("kind")
        )
    )


def duplicate_kind_tables(config: BuildConfig, dups: str) -> Dict[str, pl.DataFrame]:
    """
    Duplicates within one platform and across platforms, from ctddump's lists.

    When ``markdup``'s parquet sits beside a list, each group is also
    checked against time and values (:func:`duplicate_checks`): the kinds
    and sizes tables gain ``match``, and summed over it give the same
    counts as without.

    :param config: The build configuration.
    :param dups: The directory holding ``<stem>.dups.tsv`` and, for the
                 checks, ``<stem>.parquet``.
    :return: ``conversion_dup_kinds`` (one row per dataset and kind, and
             ``match`` when checked), ``conversion_dup_sizes`` (per dataset,
             kind, ``match`` when checked, and group size, the sizes above
             :data:`DUP_SIZE_CAP` pooled), ``conversion_dup_platforms`` (the
             commonest platform sets behind the groups spanning two or more
             platforms, ``across`` and ``both``) and, when checked,
             ``conversion_dup_checks`` (per dataset, kind and every check).
    """
    kinds, sizes, sets, checks, kept = [], [], [], [], []
    for spec in _sourced(config):
        path = os.path.join(dups, f"{spec.source}.dups.tsv")
        if not os.path.isfile(path):
            continue
        observations = os.path.join(dups, f"{spec.source}.parquet")
        checked = duplicate_checks(path, observations)
        survivors = duplicate_kept(path, observations, spec.path)
        groups = _duplicate_groups(path) if checked is None else checked
        by = ["kind"] if checked is None else ["kind", "match"]
        order = [_order("kind", DUP_KINDS)]
        if checked is not None:
            order.append(_order("match", DUP_MATCHES))
        labels = _label_columns(spec)
        if survivors is not None:
            kept.append(
                survivors.join(groups.select("dup_group", "n_profiles"), on="dup_group")
                .group_by("kept_by")
                .agg(
                    pl.len().cast(pl.Int64).alias("n_groups"),
                    pl.col("n_profiles").sum().alias("n_profiles"),
                )
                .sort(_order("kept_by", DUP_KEPT))
                .select(labels + [pl.all()])
            )
        counts = [
            pl.len().cast(pl.Int64).alias("n_groups"),
            pl.col("n_profiles").sum().alias("n_profiles"),
            pl.col("n_removed").sum().alias("n_removed"),
        ]
        kinds.append(
            groups.group_by(by).agg(counts).sort(order).select(labels + [pl.all()])
        )
        sizes.append(
            groups.with_columns(
                pl.col("n_profiles").clip(upper_bound=DUP_SIZE_CAP + 1).alias("size")
            )
            .group_by(*by, "size")
            .agg(
                pl.len().cast(pl.Int64).alias("n_groups"),
                pl.col("n_profiles").sum().alias("n_profiles"),
            )
            .with_columns(
                pl.when(pl.col("size") > DUP_SIZE_CAP)
                .then(pl.lit(f"{DUP_SIZE_CAP + 1}+"))
                .otherwise(pl.col("size").cast(pl.Utf8))
                .alias("size_label")
            )
            .sort(*order, "size")
            .select(labels + [pl.all()])
        )
        if checked is not None:
            keys = ["time", "levels", "values", "position", "whole_degree"]
            checks.append(
                checked.group_by("kind", *keys, "match")
                .agg(counts)
                .sort(
                    _order("kind", DUP_KINDS),
                    _order("time", DUP_TIME_CLASSES),
                    _order("levels", DUP_LEVEL_CLASSES),
                    _order("values", DUP_VALUE_CLASSES),
                    _order("position", DUP_POSITION_CLASSES),
                    "whole_degree",
                )
                .select(labels + [pl.all()])
            )
        across = (
            groups.filter(pl.col("n_platforms") > 1)
            .group_by("platforms")
            .agg(
                pl.col("n_platforms").first(),
                pl.len().cast(pl.Int64).alias("n_groups"),
                pl.col("n_profiles").sum().alias("n_profiles"),
                pl.col("n_removed").sum().alias("n_removed"),
            )
            .sort(["n_groups", "platforms"], descending=[True, False])
            .with_row_index("rank", offset=1)
        )
        top = across.filter(pl.col("rank") <= DUP_PLATFORM_SETS)
        rest = across.filter(pl.col("rank") > DUP_PLATFORM_SETS)
        if rest.height:
            top = pl.concat(
                [
                    top,
                    rest.select(
                        pl.lit(None, pl.UInt32).alias("rank"),
                        pl.lit(f"{rest.height} other sets").alias("platforms"),
                        pl.lit(None, pl.Int64).alias("n_platforms"),
                        pl.col("n_groups").sum(),
                        pl.col("n_profiles").sum(),
                        pl.col("n_removed").sum(),
                    ),
                ],
                how="vertical_relaxed",
            )
        sets.append(top.select(labels + [pl.all()]))
    return {
        "conversion_dup_kinds": _concat(kinds),
        "conversion_dup_sizes": _concat(sizes),
        "conversion_dup_platforms": _concat(sets),
        "conversion_dup_checks": _concat(checks),
        "conversion_dup_kept": _concat(kept),
    }


def duplicate_rules() -> Dict[str, object]:
    """The classes and cuts of the duplicate checks, for ``meta.json``."""
    return {
        "time_classes": DUP_TIME_CLASSES,
        "time_limits_s": DUP_TIME_LIMITS_S,
        "same_time": DUP_SAME_TIME,
        "level_classes": DUP_LEVEL_CLASSES,
        "value_classes": DUP_VALUE_CLASSES,
        "value_tolerances": DUP_VALUE_TOLERANCES,
        "near_tolerances": DUP_NEAR_TOLERANCES,
        "tolerance_slack": DUP_TOLERANCE_SLACK,
        "position_classes": DUP_POSITION_CLASSES,
        "whole_degree_tolerance": DUP_WHOLE_DEGREE_TOLERANCE,
        "matches": DUP_MATCHES,
        "kept": DUP_KEPT,
    }


def file_table(config: BuildConfig, reports: str) -> pl.DataFrame:
    """
    How many source files carry each variable ctddump reads.

    :param config: The build configuration.
    :param reports: The ctddump ``report`` directory.
    :return: One row per dataset and item, with the dataset's file count.
    """
    frames = []
    for spec in _sourced(config):
        path = os.path.join(reports, "header", f"{spec.source}.yaml.tsv")
        if not os.path.isfile(path):
            continue
        table = _read_tsv(path)
        rows = [
            {
                "item": item,
                "n_files": table.height,
                "n_with": int((table[f"has_{item}"] == "true").sum()),
            }
            for item in HEADER_ITEMS
            if f"has_{item}" in table.columns
        ]
        frames.append(pl.DataFrame(rows).select(_label_columns(spec) + [pl.all()]))
    return _concat(frames)


def extra_parameter_table(config: BuildConfig, reports: str) -> pl.DataFrame:
    """
    The other parameters the source files carry, which ctddump does not read.

    :param config: The build configuration.
    :param reports: The ctddump ``report`` directory.
    :return: One row per dataset and parameter.
    """
    frames = []
    for spec in _sourced(config):
        path = os.path.join(reports, "header", f"{spec.source}.yaml.tsv")
        if not os.path.isfile(path):
            continue
        table = _read_tsv(path)
        if "extra_params" not in table.columns:
            continue
        # ctddump separates them with semicolons; commas are accepted too.
        # A file lists each parameter once, so a count is a count of files.
        counts: Counter = Counter()
        for cell in table["extra_params"].fill_null(""):
            names = {name.strip() for name in re.split(r"[;,]", cell)}
            counts.update(name for name in names if name)
        if counts:
            frames.append(
                pl.DataFrame(
                    {
                        "parameter": list(counts),
                        "n_files": [int(n) for n in counts.values()],
                    }
                )
                .sort(["n_files", "parameter"], descending=[True, False])
                .select(_label_columns(spec) + [pl.all()])
            )
    return _concat(frames)


def header_data_mode_table(config: BuildConfig, headers: str) -> pl.DataFrame:
    """
    The file level ``data_mode`` attribute of the source files.

    ``M`` (mixed) is the interesting value: such a file says its levels are
    in different modes, and ctddump only knows which if the file carries a
    per-level data mode variable as well. A file without the attribute is
    counted under ``""``.

    :param config: The build configuration.
    :param headers: The ctddump ``header`` directory of per-dataset YAML.
    :return: One row per dataset and attribute value.
    """
    frames = []
    for spec in _sourced(config):
        path = os.path.join(headers, f"{spec.source}.yaml")
        if not os.path.isfile(path):
            continue
        modes: List[str] = []
        current: Optional[str] = None
        with open(path, "r", encoding="utf-8") as handle:
            for line in handle:
                if _FILE_LINE.match(line):
                    if current is not None:
                        modes.append(current)
                    current = ""
                    continue
                found = _DATA_MODE_LINE.match(line)
                if found and current == "":
                    current = found.group(1).strip("'\"")
        if current is not None:
            modes.append(current)
        if not modes:
            continue
        frames.append(
            pl.DataFrame({"data_mode": modes})
            .group_by("data_mode")
            .len("n_files")
            .with_columns(pl.col("n_files").cast(pl.Int64))
            .sort("data_mode")
            .select(_label_columns(spec) + [pl.all()])
        )
    return _concat(frames)


def compare_table(config: BuildConfig, reports: str) -> pl.DataFrame:
    """
    The profile matching ctddump did between products of one region.

    Only comparisons between two configured datasets are kept, each in both
    directions as ctddump writes them: the reference's coverage differs from
    the compared product's.

    :param config: The build configuration.
    :param reports: The ctddump ``report`` directory.
    :return: One row per reference and compared dataset.
    """
    by_stem = {spec.source: spec for spec in _sourced(config)}
    directory = os.path.join(reports, "compare")
    if not os.path.isdir(directory):
        return pl.DataFrame()
    frames = []
    for name in sorted(os.listdir(directory)):
        if not name.endswith(".tsv"):
            continue
        table = _read_tsv(os.path.join(directory, name))
        for row in table.iter_rows(named=True):
            reference = by_stem.get(row["reference"])
            compared = by_stem.get(row["compared"])
            if reference is None or compared is None:
                continue
            frames.append(
                pl.DataFrame(
                    {
                        "region": [reference.region],
                        "reference_id": [reference.id],
                        "reference_label": [reference.label],
                        "compared_id": [compared.id],
                        "compared_label": [compared.label],
                        **{
                            key: [_as_number(row[key])]
                            for key in row
                            if key not in ("reference", "compared")
                        },
                    }
                )
            )
    return _concat(frames)


def stamp_table(config: BuildConfig, reports: str) -> pl.DataFrame:
    """
    The seastamp summary of each dataset: totals and bands of both columns.

    :param config: The build configuration.
    :param reports: The seastamp ``report/stamp`` directory.
    :return: One row per dataset and report line, with the band order kept.
    """
    frames = []
    for spec in _sourced(config):
        path = os.path.join(reports, f"{spec.source}.tsv")
        if not os.path.isfile(path):
            continue
        table = (
            _read_tsv(path)
            .with_row_index("line")
            .with_columns(
                pl.col("line").cast(pl.Int64),
                *[_number(c) for c in ("rows", "locations", "min", "max", "mean")],
            )
        )
        frames.append(table.select(_label_columns(spec) + [pl.all()]))
    return _concat(frames)


def report_tables(config: BuildConfig) -> Dict[str, pl.DataFrame]:
    """
    Every table this module makes, by the name it is written under.

    A report directory the configuration does not name, or a dataset
    without a ``source``, contributes nothing rather than failing: the
    analyses of the NRT QC output do not need the reports.

    :param config: The build configuration, with an ``analyses`` section.
    :return: The tables, empty ones left out.
    """
    spec = config.analyses
    tables: Dict[str, pl.DataFrame] = {}
    if spec is not None and spec.ctddump_reports:
        tables["conversion_steps"] = step_table(config, spec.ctddump_reports)
        tables["conversion_data_mode"] = data_mode_table(config, spec.ctddump_reports)
        tables["conversion_duplicates"] = duplicate_table(config, spec.ctddump_reports)
        tables["conversion_files"] = file_table(config, spec.ctddump_reports)
        tables["conversion_extra_parameters"] = extra_parameter_table(
            config, spec.ctddump_reports
        )
        tables["conversion_compare"] = compare_table(config, spec.ctddump_reports)
        tables["conversion_pressure_order"] = pressure_order_table(
            config, spec.ctddump_reports
        )
        tables["upcast_casts"] = upcast_table(config, spec.ctddump_reports)
        tables["upcast_settings"] = upcast_settings_table(config, spec.ctddump_reports)
        tables["upcast_platforms"] = upcast_platform_table(config, spec.ctddump_reports)
        tables["direction_marks"] = direction_table(config, spec.ctddump_reports)
        tables["pres_order_direction"] = pressure_order_direction_table(
            config, spec.ctddump_reports
        )
        tables["direction_files"] = direction_file_table(config, spec.ctddump_reports)
    if spec is not None and spec.ctddump_headers:
        tables["conversion_file_data_mode"] = header_data_mode_table(
            config, spec.ctddump_headers
        )
    if spec is not None and spec.ctddump_reports and spec.ctddump_headers:
        tables["conversion_records"] = record_table(
            config, spec.ctddump_reports, spec.ctddump_headers
        )
    if spec is not None and (spec.ctddump_headers or spec.ctddump_dups):
        tables["conversion_dates"] = date_table(
            config, spec.ctddump_headers, spec.ctddump_dups
        )
    if spec is not None and spec.ctddump_dups:
        tables.update(duplicate_kind_tables(config, spec.ctddump_dups))
    if spec is not None and spec.seastamp_reports:
        tables["depth_stamp"] = stamp_table(config, spec.seastamp_reports)
    return {name: table for name, table in tables.items() if table.height}


def _as_number(value: Optional[str]) -> Optional[float]:
    """A report cell as a number, or None when it is empty or not one."""
    if value is None or value == "":
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _concat(frames: List[pl.DataFrame]) -> pl.DataFrame:
    """Stack per-dataset frames, or return an empty frame for none."""
    if not frames:
        return pl.DataFrame()
    return pl.concat(frames, how="diagonal_relaxed")
