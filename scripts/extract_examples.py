#!/usr/bin/env python3
"""
Pull the example profiles out of ctddump's per-file Parquet, before the
merge and the sort.

``config/examples.tsv`` names profiles that show the issues the comparison
turned up (pressure order, copies, direction marks, values flagged good, the
density threshold, platform codes). Each row gives the profile as it reaches
nrtqclib and the source records it was made from: the file (``filename``)
and the records in it (``src_profile_nos``, ctddump's ``src_profile_no``,
which is the file's own ``profile_no``). This script reads those records
from ``convert``'s per-file Parquet, where they are as the source file
stores them, and writes them out for plotting. It needs only python3 and
polars, so it runs where the ctddump pipeline does:

    python3 extract_examples.py --examples examples.tsv --root PIPELINE_ROOT \\
        --out examples_out [--qc ar_ar=path/to/nrt_qc_output.parquet ...]

The per-file Parquet is looked for at
``<root>/output/convert/<region>/<product>/<filename>.parquet``, the layout
ctddump's ``convert_data.sh`` writes (``--convert`` points elsewhere). With
``--qc``, the profile is also taken from nrtqclib's output for that dataset,
merged, sorted and flagged, so a figure can set the two side by side.

Written to ``--out``:

- ``<example>.source.csv``: every column of the records, in the order the
  file stores them, with ``row_in_file``;
- ``<example>.qc.csv``: the profile in nrtqclib's output, by
  ``observation_no`` (with ``--qc`` only);
- ``summary.tsv``: one row per record of each example: levels, the first,
  last, smallest and largest pressure, the steps back up, the repeated
  pressures, the levels that repeat the one above exactly, and the
  direction marks; a record not found is listed as missing.

The output is data from the source files: keep it out of git.
"""

import argparse
import os
import sys
from typing import Dict, List, Optional

import polars as pl

#: ctddump's file stem of each product, and where ``convert`` puts its
#: per-file Parquet under ``output/convert``.
STEM_DIRS: Dict[str, str] = {
    "nrt_ar_ar": "ar/ar",
    "nrt_ar_gl": "ar/gl",
    "cora_ar": "ar/cora",
    "nrt_bo_bo": "bo/bo",
    "cora_bo": "bo/cora",
    "nrt_mo_mo": "mo/mo",
    "nrt_mo_gl": "mo/gl",
    "cora_mo": "mo/cora",
}

SUMMARY_COLUMNS: List[str] = [
    "example_id",
    "topic",
    "case",
    "dataset_id",
    "platform_code",
    "profile_no",
    "filename",
    "src_profile_no",
    "found",
    "n_levels",
    "pres_first",
    "pres_last",
    "pres_min",
    "pres_max",
    "n_steps_up",
    "n_repeated_pres",
    "n_repeated_levels",
    "direction",
    "ctddump_version",
]


def read_examples(path: str, only: Optional[List[str]] = None) -> pl.DataFrame:
    """The example list, as text, limited to ``only`` when given."""
    examples = pl.read_csv(path, separator="\t", infer_schema_length=0)
    if only:
        examples = examples.filter(pl.col("example_id").is_in(only))
    return examples


def source_path(convert: str, stem: str, filename: str) -> str:
    """Where ``convert`` wrote the per-file Parquet of ``filename``."""
    name = filename[:-3] if filename.endswith(".nc") else filename
    return os.path.join(convert, STEM_DIRS[stem], f"{name}.parquet")


def file_version(path: str) -> str:
    """The ctddump version stamped in a Parquet file (0.43 on), or empty."""
    try:
        meta = pl.read_parquet_metadata(path)
    except Exception:  # an older polars, or no metadata
        return ""
    return str(meta.get("ctddump_version", "")) if meta else ""


def source_records(path: str, platform: str, records: List[int]) -> pl.DataFrame:
    """
    The records of ``platform`` numbered ``records`` in one per-file
    Parquet, with every column, in stored order (``row_in_file``).
    """
    scan = pl.scan_parquet(path)
    scan = (
        scan.with_row_index("row_in_file")
        if hasattr(scan, "with_row_index")
        else scan.with_row_count("row_in_file")
    )
    return (
        scan.filter(
            (pl.col("platform_code").cast(pl.Utf8) == platform)
            & pl.col("profile_no").cast(pl.Int64).is_in(records)
        )
        .collect()
        .sort("row_in_file")
    )


def record_summary(frame: pl.DataFrame) -> pl.DataFrame:
    """
    Per record, in stored order: levels, pressures, the steps back up
    (a level shallower than the one before), repeated pressures, levels
    that repeat the one before in every value, and the direction marks.
    """
    columns = frame.columns
    previous = [c for c in ("pres", "temp", "psal") if c in columns]
    pres = pl.col("pres") if "pres" in columns else pl.lit(None, dtype=pl.Float64)
    same_record = pl.col("profile_no") == pl.col("profile_no").shift(1)
    repeat_all = (
        pl.all_horizontal([pl.col(c).eq_missing(pl.col(c).shift(1)) for c in previous])
        if previous
        else pl.lit(False)
    )
    marks = (
        pl.col("direction").cast(pl.Utf8).fill_null("").unique().sort().str.join(",")
        if "direction" in columns
        else pl.lit("")
    )
    return (
        frame.with_columns(
            (same_record & (pres < pres.shift(1))).fill_null(False).alias("_up"),
            (same_record & (pres == pres.shift(1))).fill_null(False).alias("_rep"),
            (same_record & repeat_all).fill_null(False).alias("_same"),
        )
        .group_by("profile_no", maintain_order=True)
        .agg(
            pl.len().alias("n_levels"),
            pres.first().alias("pres_first"),
            pres.last().alias("pres_last"),
            pres.min().alias("pres_min"),
            pres.max().alias("pres_max"),
            pl.col("_up").sum().alias("n_steps_up"),
            pl.col("_rep").sum().alias("n_repeated_pres"),
            pl.col("_same").sum().alias("n_repeated_levels"),
            marks.alias("direction"),
        )
    )


def qc_profile(path: str, platform: str, profile_no: int) -> pl.DataFrame:
    """The profile in nrtqclib's output, by ``observation_no``."""
    return (
        pl.scan_parquet(path)
        .filter(
            (pl.col("platform_code").cast(pl.Utf8) == platform)
            & (pl.col("profile_no").cast(pl.Int64) == profile_no)
        )
        .collect()
        .sort("observation_no")
    )


def extract(
    examples: pl.DataFrame,
    convert: str,
    out: str,
    qc: Optional[Dict[str, str]] = None,
) -> pl.DataFrame:
    """
    Write each example's source records (and its nrtqclib profile, with
    ``qc``) to ``out`` and return the summary, which is written too.
    """
    os.makedirs(out, exist_ok=True)
    qc = qc or {}
    rows: List[Dict[str, object]] = []
    for example in examples.iter_rows(named=True):
        records = [int(n) for n in example["src_profile_nos"].split(",") if n]
        base = {
            key: example[key]
            for key in (
                "example_id",
                "topic",
                "case",
                "dataset_id",
                "platform_code",
                "profile_no",
                "filename",
            )
        }
        key = f"{example['platform_code']}:{example['profile_no']}"
        name = f"{example['example_id']}_{key.replace(':', '_')}"
        path = source_path(convert, example["ctddump_stem"], example["filename"])
        if not os.path.exists(path):
            print(f"{example['example_id']}: no file {path}", file=sys.stderr)
            rows += [{**base, "src_profile_no": n, "found": False} for n in records]
            continue
        frame = source_records(path, example["platform_code"], records)
        frame.write_csv(os.path.join(out, f"{name}.source.csv"))
        version = file_version(path)
        summary = (
            {r["profile_no"]: r for r in record_summary(frame).iter_rows(named=True)}
            if frame.height
            else {}
        )
        for n in records:
            found = summary.get(n)
            row = {
                **base,
                "src_profile_no": n,
                "found": found is not None,
                "ctddump_version": version,
            }
            if found:
                row.update({k: v for k, v in found.items() if k != "profile_no"})
            rows.append(row)
        if example["dataset_id"] in qc:
            profile = qc_profile(
                qc[example["dataset_id"]],
                example["platform_code"],
                int(example["profile_no"]),
            )
            profile.write_csv(os.path.join(out, f"{name}.qc.csv"))
        print(
            f"{example['example_id']} {key}: "
            f"{frame.height} levels from {len(summary)} of {len(records)} records"
        )
    table = pl.DataFrame(rows, infer_schema_length=None)
    for column in SUMMARY_COLUMNS:
        if column not in table.columns:
            table = table.with_columns(pl.lit(None).alias(column))
    table = table.select(SUMMARY_COLUMNS)
    table.write_csv(os.path.join(out, "summary.tsv"), separator="\t")
    return table


def _qc_paths(values: List[str]) -> Dict[str, str]:
    paths = {}
    for value in values:
        dataset, _, path = value.partition("=")
        if not path:
            raise SystemExit(f"--qc takes dataset=path, not: {value}")
        paths[dataset] = path
    return paths


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--examples", default="config/examples.tsv")
    parser.add_argument("--root", default=".", help="the ctddump pipeline root")
    parser.add_argument(
        "--convert", help="the per-file Parquet (default: <root>/output/convert)"
    )
    parser.add_argument("--out", default="examples_out")
    parser.add_argument(
        "--qc",
        action="append",
        default=[],
        metavar="DATASET=PATH",
        help="nrtqclib's output for a dataset_id of the list; repeatable",
    )
    parser.add_argument("--only", help="example ids, comma separated")
    args = parser.parse_args(argv)
    convert = args.convert or os.path.join(args.root, "output", "convert")
    only = args.only.split(",") if args.only else None
    examples = read_examples(args.examples, only)
    table = extract(examples, convert, args.out, _qc_paths(args.qc))
    missing = table.filter(~pl.col("found"))
    print(
        f"wrote {args.out}: {examples.height} examples, "
        f"{missing.height} records not found"
    )
    return 1 if missing.height else 0


if __name__ == "__main__":
    sys.exit(main())
