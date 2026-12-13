"""
Issues of a profile as a whole, whatever its flags say.

The classes (:mod:`nrtqc_diff.classes`) explain why the two sides' flags
differ, so they are decided for the published profiles only: those a side
flags at least one level of. An issue of the profile itself, such as two
passes merged into one or a position on land, can be there whether or not
anything is flagged. This module looks for them in every compared profile,
and says how the flags treat the profiles that have them: no level flagged
by either side, by one side only, or by both.

The issues, each from a measure the classes already take
(:func:`~nrtqc_diff.classes.profile_measures`) or from the analyses' profile
summary:

=====================  ====================================================
``linked``             ctddump links it to other profiles of the same cast
                       (the group is compared once, through this profile)
``merged_passes``      several passes merged into one profile, by ctddump's
                       mark or our own signs (``merged_by``)
``upcast``             ctddump marks it as an upcast
``on_land``            a position on land, by seastamp's bathymetry
``density_falls``      the water at the top is denser than at the bottom
                       by more than ``fall_min``, leaving out the levels
                       both sides flag: upside down, or broken values
``pressure_repeats``   levels repeating only the pressure of one above
``level_copies``       levels copying every value of one above
``bad_value``          missing values not declared as missing: Sea-Bird's
                       marker for a bad value (-9.99e-29) stored as data
``coarse_resolution``  temperature or salinity stored to 0.1
=====================  ====================================================

``other`` is the union of the four issues no other measure of the
manuscript grades (:data:`OTHER_ISSUES`), and ``any`` the union of all
but ``coarse_resolution`` (:data:`ANY_ISSUES`). Values stored to 0.1 are
a property of the data, not an issue: it may be the precision the
instrument gives. They still matter to the tests that compare a level
with its neighbours, so they keep a row of their own, counted apart
(:data:`UNGRADED_ISSUES`), and stay a reason for disagreements.

Sparse levels are not an issue here: a float sampling every 10 dbar is
sampling as designed. No flag is changed.

The treatment reads the levels with a value, as the comparison does, so a
producer flag on a level without one (the bad value marker among them) does
not count there. ``n_original_none`` reads every level instead: the
profiles with the issue whose producer flags no level bad at all.
"""

from typing import Dict, List

import polars as pl

from nrtqc_diff.classes import (
    MERGED_BY_COLUMN,
    _coarse,
    classify,
    profile_measures,
    read_columns,
)
from nrtqc_diff.config import ClassRules, VariableSpec
from nrtqc_diff.flags import (
    AGREE_BAD,
    NRTQCLIB_ONLY,
    ORIGINAL_ONLY,
    is_one_of,
    original_flag,
)
from nrtqc_diff.inversions import CHUNK_ROWS, whole_profiles
from nrtqc_diff.linked import (
    IS_DUP_COLUMN,
    N_BAD_VALUE_COLUMN,
    N_OBS_DUP_COPY_COLUMN,
    N_OBS_DUP_PRES_COLUMN,
)

PROFILE_KEYS: List[str] = ["platform_code", "profile_no"]

#: The issues, in words for the site.
ISSUES: Dict[str, str] = {
    "linked": "linked to other profiles of the same cast",
    "merged_passes": "several passes merged into one profile",
    "upcast": "an upcast",
    "on_land": "a position on land",
    "density_falls": "denser at the top than at the bottom",
    "pressure_repeats": "levels repeating only the pressure of one above",
    "level_copies": "levels copying every value of one above",
    "bad_value": "missing values not declared as missing (-9.99e-29 stored as data)",
    "coarse_resolution": "temperature or salinity stored to 0.1",
}
#: The issues in a few words, for a list or a legend.
ISSUE_NAMES: Dict[str, str] = {
    "linked": "Linked",
    "merged_passes": "Merged passes",
    "upcast": "Upcast",
    "on_land": "On land",
    "density_falls": "Density falls",
    "pressure_repeats": "Pressure repeats",
    "level_copies": "Level copies",
    "bad_value": "Missing values not declared as missing",
    "coarse_resolution": "Stored to 0.1",
}
#: The row of :func:`issue_table` for a profile with any of
#: :data:`OTHER_ISSUES`.
OTHER_ISSUE: str = "other"
#: The issues counted apart: a property of the data rather than an issue
#: of the profile, so in neither :data:`OTHER_ISSUES` nor :data:`ANY_ISSUES`.
#: Values stored to 0.1 may be the precision the instrument gives.
UNGRADED_ISSUES: List[str] = ["coarse_resolution"]
#: The issues of the whole profile no other item of the manuscript grades:
#: ``linked``, ``on_land`` and ``merged_passes`` are graded apart, an
#: upcast is data, and :data:`UNGRADED_ISSUES` are counted apart.
OTHER_ISSUES: List[str] = [
    "density_falls",
    "pressure_repeats",
    "level_copies",
    "bad_value",
]
#: The row of :func:`issue_table` for a profile with any of
#: :data:`ANY_ISSUES`.
ANY_ISSUE: str = "any"
#: Every issue but :data:`UNGRADED_ISSUES`.
ANY_ISSUES: List[str] = [k for k in ISSUES if k not in UNGRADED_ISSUES]
#: The rows of :func:`issue_table` that are unions of issues, in their order.
UNIONS: Dict[str, str] = {
    OTHER_ISSUE: "Other profile issues",
    ANY_ISSUE: "Any of these",
}

#: Whether the producer flags at least one level of the profile bad, in any
#: compared variable, levels without a value included.
ORIGINAL_ANY_COLUMN: str = "original_flags_any_level"

#: How the flags treat a profile: which sides flag at least one level.
TREATMENTS: Dict[str, str] = {
    "neither": "no level flagged by either side",
    "original_only": "levels flagged by the producer only",
    "nrtqclib_only": "levels flagged by nrtqclib only",
    "both": "levels flagged by both sides",
}

#: The measure each issue's examples are ranked by, largest first; the
#: profile's levels where none says more.
STRENGTH: Dict[str, str] = {
    "linked": "n_obs",
    "merged_passes": "n_obs",
    "upcast": "n_obs",
    "on_land": "elevation",
    "density_falls": "density_fall",
    "pressure_repeats": N_OBS_DUP_PRES_COLUMN,
    "level_copies": N_OBS_DUP_COPY_COLUMN,
    "bad_value": N_BAD_VALUE_COLUMN,
    "coarse_resolution": "n_obs",
}

#: Examples per product, issue and kind (none flagged, or some).
EXAMPLES_PER_GROUP: int = 3

#: The measures :func:`issue_frame` takes from the classes' pass.
MEASURES: List[str] = [
    IS_DUP_COLUMN,
    MERGED_BY_COLUMN,
    "density_fall",
    "temp_on_step",
    "psal_on_step",
    N_OBS_DUP_PRES_COLUMN,
    N_OBS_DUP_COPY_COLUMN,
    N_BAD_VALUE_COLUMN,
]


def issue_measures(
    scan: pl.LazyFrame,
    candidates: pl.DataFrame,
    variables: List[VariableSpec],
    rules: ClassRules,
    chunk_rows: int = CHUNK_ROWS,
) -> pl.DataFrame:
    """
    :data:`MERGED_BY_COLUMN` and the other :data:`MEASURES` of every
    candidate profile, as the classes take them
    (:func:`~nrtqc_diff.classes.profile_measures` and
    :func:`~nrtqc_diff.classes.classify`), one slice of the input at a time.

    The classes keep every measure of the published profiles; over every
    compared profile, four times as many, that would cost a gigabyte, so
    each slice keeps only what the issues read. The rules decide each
    profile from its own row, so a slice decides what the whole would.

    :param scan: The NRT QC output, as nrtqclib wrote it.
    :param candidates: The keys of the profiles to measure.
    :param variables: The compared variables.
    :param rules: The class thresholds.
    :param chunk_rows: Rows per read.
    :return: One row per candidate with a level, keys as text and ``Int64``,
             with :data:`ORIGINAL_ANY_COLUMN` besides the measures.
    """
    names = scan.collect_schema().names()
    # Taken as read, ahead of whole_profiles setting aside the flags of a
    # level without a value: a producer flag there is still a mark.
    raw_bad = [
        is_one_of(original_flag(v), v.bad_flag_values)
        for v in variables
        if v.flag in names
    ]
    columns = [
        *read_columns(names, variables),
        (pl.any_horizontal(raw_bad) if raw_bad else pl.lit(False)).alias(
            ORIGINAL_ANY_COLUMN
        ),
    ]
    variable_names = [v.name for v in variables]
    parts = []
    for part in whole_profiles(scan, columns, candidates, variables, chunk_rows):
        measured = classify(
            profile_measures(part, variables, rules), variable_names, rules=rules
        )
        flagged = part.group_by(PROFILE_KEYS).agg(pl.col(ORIGINAL_ANY_COLUMN).any())
        parts.append(
            measured.select(
                *PROFILE_KEYS, *[c for c in MEASURES if c in measured.columns]
            ).join(flagged, on=PROFILE_KEYS, how="left")
        )
    if not parts:
        return pl.DataFrame()
    return pl.concat(parts, how="diagonal_relaxed")


def _flagged(side: str, variables: List[VariableSpec]) -> pl.Expr:
    """Whether a side flags at least one level of the profile, by the counts."""
    mine = ORIGINAL_ONLY if side == "original" else NRTQCLIB_ONLY
    return (
        pl.sum_horizontal(
            [
                pl.col(f"{v.name}_n_{AGREE_BAD}").fill_null(0)
                + pl.col(f"{v.name}_n_{mine}").fill_null(0)
                for v in variables
            ]
        )
        > 0
    )


def treatment(variables: List[VariableSpec]) -> pl.Expr:
    """The key of :data:`TREATMENTS` for a profile, from its status counts."""
    original, nrtqclib = (
        _flagged("original", variables),
        _flagged("nrtqclib", variables),
    )
    return (
        pl.when(original & nrtqclib)
        .then(pl.lit("both"))
        .when(original)
        .then(pl.lit("original_only"))
        .when(nrtqclib)
        .then(pl.lit("nrtqclib_only"))
        .otherwise(pl.lit("neither"))
        .alias("treatment")
    )


def issue_frame(
    profiles: pl.DataFrame,
    measures: pl.DataFrame,
    variables: List[VariableSpec],
    rules: ClassRules,
) -> pl.DataFrame:
    """
    Every compared profile with a column per issue (:data:`ISSUES`), its
    ``treatment`` and the measures its examples are ranked by.

    :param profiles: The analyses' profile summary of one dataset: the keys,
                     the status counts per variable, ``land``,
                     ``cast_pass``, ``elevation``, time and position.
    :param measures: :func:`issue_measures` over the same profiles.
    :param variables: The compared variables.
    :param rules: The class thresholds (``fall_min``, ``coarse_min_share``).
    """
    found = (
        measures.select(
            pl.col("platform_code").cast(pl.Utf8),
            pl.col("profile_no").cast(pl.Int64),
            *[
                pl.col(c)
                for c in [*MEASURES, ORIGINAL_ANY_COLUMN]
                if c in measures.columns
            ],
        )
        if measures.height
        else pl.DataFrame(schema={"platform_code": pl.Utf8, "profile_no": pl.Int64})
    )
    for name, dtype in (
        (IS_DUP_COLUMN, pl.Boolean),
        (MERGED_BY_COLUMN, pl.Utf8),
        ("density_fall", pl.Float64),
        ("temp_on_step", pl.Float64),
        ("psal_on_step", pl.Float64),
        (N_OBS_DUP_PRES_COLUMN, pl.Int32),
        (N_OBS_DUP_COPY_COLUMN, pl.Int32),
        (N_BAD_VALUE_COLUMN, pl.Int32),
        (ORIGINAL_ANY_COLUMN, pl.Boolean),
    ):
        if name not in found.columns:
            found = found.with_columns(pl.lit(None, dtype=dtype).alias(name))
    frame = profiles.with_columns(
        pl.col("platform_code").cast(pl.Utf8), pl.col("profile_no").cast(pl.Int64)
    ).join(found, on=PROFILE_KEYS, how="left")
    issues = {
        "linked": pl.col(IS_DUP_COLUMN),
        "merged_passes": pl.col(MERGED_BY_COLUMN).is_not_null(),
        "upcast": pl.col("cast_pass") == "up",
        "on_land": pl.col("land"),
        "density_falls": pl.col("density_fall") > rules.fall_min,
        "pressure_repeats": pl.col(N_OBS_DUP_PRES_COLUMN) > 0,
        "level_copies": pl.col(N_OBS_DUP_COPY_COLUMN) > 0,
        "bad_value": pl.col(N_BAD_VALUE_COLUMN) > 0,
        "coarse_resolution": _coarse(rules),
    }
    return frame.with_columns(
        *[e.fill_null(False).alias(k) for k, e in issues.items()],
        treatment(variables),
    ).with_columns(
        pl.any_horizontal(OTHER_ISSUES).alias(OTHER_ISSUE),
        pl.any_horizontal(ANY_ISSUES).alias(ANY_ISSUE),
        # A profile the measures missed has no level read as written;
        # its treatment, over the levels with a value, says what is known.
        pl.col(ORIGINAL_ANY_COLUMN).fill_null(
            pl.col("treatment").is_in(["original_only", "both"])
        ),
    )


def issue_table(frame: pl.DataFrame, label: List[str]) -> pl.DataFrame:
    """
    ``profile_issues``: per dataset and issue (and the unions
    :data:`OTHER_ISSUE` and :data:`ANY_ISSUE`), the compared profiles, those
    with the issue and their share, how many of them each
    :data:`TREATMENTS` holds, and ``n_original_none``: those whose producer
    flags no level bad, levels without a value included.

    ``n_neither + n_nrtqclib_only`` is the same count over the levels with a
    value, as the comparison reads them, so it is ``n_original_none`` or
    more.

    :param frame: :func:`issue_frame`'s rows, datasets stacked, with the
                  dataset columns ``label``.
    :param label: The dataset columns, ``dataset_id`` first.
    """
    rows = [*ISSUES, *UNIONS]
    parts = []
    for issue in rows:
        parts.append(
            frame.group_by(label, maintain_order=True).agg(
                pl.lit(issue).alias("issue"),
                pl.len().cast(pl.Int64).alias("n_compared"),
                pl.col(issue).sum().cast(pl.Int64).alias("n_profiles"),
                *[
                    (pl.col(issue) & (pl.col("treatment") == t))
                    .sum()
                    .cast(pl.Int64)
                    .alias(f"n_{t}")
                    for t in TREATMENTS
                ],
                (pl.col(issue) & ~pl.col(ORIGINAL_ANY_COLUMN))
                .sum()
                .cast(pl.Int64)
                .alias("n_original_none"),
            )
        )
    order = {key: i for i, key in enumerate(rows)}
    return (
        pl.concat(parts)
        .with_columns(
            (pl.col("n_profiles") / pl.col("n_compared")).round(4).alias("share"),
            pl.when(pl.col("n_profiles") > 0)
            .then((pl.col("n_neither") / pl.col("n_profiles")).round(4))
            .alias("share_neither"),
        )
        .sort(
            "dataset_id",
            pl.col("issue").replace_strict(order, return_dtype=pl.Int32),
        )
    )


def issue_examples(
    frame: pl.DataFrame, label: List[str], published: pl.DataFrame
) -> pl.DataFrame:
    """
    ``profile_issue_examples``: per dataset and issue, up to
    :data:`EXAMPLES_PER_GROUP` profiles no side flags a level of and as
    many some side does, the strongest by :data:`STRENGTH` first (ties by
    platform and profile number), with every issue the profile has.

    :param frame: :func:`issue_frame`'s rows with the dataset columns.
    :param label: The dataset columns, ``dataset_id`` first.
    :param published: ``dataset_id``, ``platform_code``, ``profile_no`` and
                      ``profile_id`` of the published profiles, so that an
                      example the dashboard can show carries its id.
    """
    all_issues = pl.concat_str(
        [pl.when(pl.col(k)).then(pl.lit(k)) for k in ISSUES],
        separator="+",
        ignore_nulls=True,
    )
    parts = []
    for issue, strength in STRENGTH.items():
        mine = frame.filter(pl.col(issue))
        if not mine.height:
            continue
        mine = mine.with_columns(
            pl.lit(issue).alias("issue"),
            pl.when(pl.col("treatment") == "neither")
            .then(pl.lit("neither"))
            .otherwise(pl.lit("flagged"))
            .alias("kind"),
            pl.lit(strength).alias("measure"),
            pl.col(strength).cast(pl.Float64).alias("value"),
            all_issues.alias("issues"),
        ).sort(
            ["value", "platform_code", "profile_no"],
            descending=[True, False, False],
            nulls_last=True,
        )
        parts.append(
            mine.group_by(["dataset_id", "kind"], maintain_order=True).head(
                EXAMPLES_PER_GROUP
            )
        )
    columns = [
        *label,
        "issue",
        "kind",
        "treatment",
        "platform_code",
        "profile_no",
        "profile_id",
        "profile_timestamp",
        "longitude",
        "latitude",
        "n_obs",
        "measure",
        "value",
        "issues",
        MERGED_BY_COLUMN,
    ]
    if not parts:
        return pl.DataFrame()
    ids = published.select(
        "dataset_id",
        pl.col("platform_code").cast(pl.Utf8),
        pl.col("profile_no").cast(pl.Int64),
        "profile_id",
    )
    order = {key: i for i, key in enumerate(ISSUES)}
    return (
        pl.concat(parts, how="diagonal_relaxed")
        .join(ids, on=["dataset_id", *PROFILE_KEYS], how="left")
        .select(columns)
        .sort(
            "dataset_id",
            pl.col("issue").replace_strict(order, return_dtype=pl.Int32),
            pl.col("kind") == "flagged",
            pl.col("value"),
            "platform_code",
            "profile_no",
            descending=[False, False, False, True, False, False],
            nulls_last=True,
        )
    )


def issue_rules(rules: ClassRules) -> Dict[str, object]:
    """The issues as ``meta.json`` records them, under ``rules.issues``."""
    return {
        "issues": ISSUES,
        "names": {**ISSUE_NAMES, **UNIONS},
        OTHER_ISSUE: OTHER_ISSUES,
        ANY_ISSUE: ANY_ISSUES,
        "ungraded": UNGRADED_ISSUES,
        "treatments": TREATMENTS,
        "strength": STRENGTH,
        "examples_per_group": EXAMPLES_PER_GROUP,
        "fall_min": rules.fall_min,
        "coarse_min_share": rules.coarse_min_share,
    }
