"""
Splitting profiles by data mode: automated NRT, delayed mode, or unknown.

The input carries a data mode per observation and parameter (``temp_dm``,
``psal_dm``, ``pres_dm``): ``R`` for real time, ``A`` for adjusted in real
time, ``D`` for delayed mode, and ``""`` when the file does not say. A delayed
mode flag is likely to be an operator's decision rather than the automated
tests', so comparing it with the flags ``nrtqclib`` computes asks a different
question from comparing two sets of NRT flags: not "do the two automated
systems agree" but "do the automated tests anticipate what an expert
decided". The answers are kept apart by publishing every profile under
exactly one of :data:`DATA_MODES`, which the site filters on.

An empty data mode is its own group rather than a quiet NRT. ctddump writes
``""`` for a parameter whose file gives no usable mode, such as one marked
``M`` (mixed) with no per-level variable, or a product file with no data mode
at all, and that can hide delayed mode data. "NRT only" therefore takes
positive evidence: every observation ``R`` or ``A`` in every configured
column.

ctddump also writes ``""`` at a level where the parameter itself has no
value, because the per-level data mode variable is a fill there too. That
says nothing about the profile, so an empty data mode counts only where the
parameter it describes has a value: ``temp_dm`` describes ``temp``.

Two more groups come from ctddump's pass mark (``cast_pass``, 0.41 or
later) rather than the data mode: a profile holding two or more passes
(``mixed``) and an upcast kept as a profile of its own (``up``). Like land,
they are decided before the data modes, so the comparisons of the data mode
groups hold downcasts only.

The split is by profile, like the trimming rule, because a profile is what a
reader opens. A dataset can also be filed whole under one group by its
configuration, for a product whose input flags come from its own delayed
mode QC whatever its data mode columns say.
"""

from typing import Dict, List, Optional, Sequence

import polars as pl

from nrtqc_diff.config import (
    DATA_MODE_KEYS,
    DEFAULT_BATHYMETRY_COLUMN,
    BuildConfig,
    DataModeSpec,
)
from nrtqc_diff.flags import is_one_of

#: Every observation of the profile is real time or adjusted in real time.
NRT: str = "nrt"
#: At least one observation of the profile is in delayed mode, or the
#: dataset is configured as delayed mode throughout.
DELAYED: str = "delayed"
#: No observation is in delayed mode, but at least one has no data mode.
UNKNOWN: str = "unknown"

#: The groups, in the order the site offers them, with the words it uses.
#: Kept here for the same reason as ``STATUSES``: the build copies it into
#: ``catalog.json`` and every page reads it from there.
DATA_MODES: List[Dict[str, str]] = [
    {
        "key": NRT,
        "label": "NRT only",
        "description": (
            "Profiles whose observations are all in real time or adjusted in "
            "real time: both flags come from automated tests."
        ),
    },
    {
        "key": DELAYED,
        "label": "Delayed mode",
        "description": (
            "Profiles with at least one delayed mode observation, or from a "
            "product whose flags come from its own delayed mode QC: the input "
            "flags there are likely to be an operator's decisions."
        ),
    },
    {
        "key": UNKNOWN,
        "label": "Data mode unknown",
        "description": (
            "Profiles with no delayed mode observation but at least one whose "
            "file gives no data mode, so they cannot be called NRT."
        ),
    },
]

assert [mode["key"] for mode in DATA_MODES] == DATA_MODE_KEYS

#: The bathymetry puts a position of the profile at or above sea level.
#: Not a data mode, so not one of :data:`DATA_MODES` (a dataset cannot be
#: configured as it), but a group the site publishes, decided before them.
LAND: str = "land"
#: Marked NRT, or with no data mode, but the flags of temperature or salinity
#: look like an operator's (:func:`is_estimated`). Not a data mode the files
#: declare, so not one of :data:`DATA_MODES` either.
ESTIMATED_DELAYED: str = "estimated_delayed"

#: ctddump's per-profile pass mark (0.41 or later), constant within a
#: profile: ``down``, ``up`` or ``mixed``.
CAST_PASS_COLUMN: str = "cast_pass"
#: For a ``mixed`` profile, the ctddump tests that found it, ``+`` joined in
#: the order ``stored``, ``repeat``, ``zigzag``, ``branches``, ``dense``;
#: empty otherwise.
MIXED_BY_COLUMN: str = "mixed_by"
#: ctddump's judgement (0.42 or later) of whether the file describes the
#: profile's passes, constant within a profile: ``error`` (every ``mixed``
#: profile), ``warning``, or empty.
PASS_SEVERITY_COLUMN: str = "pass_severity"
#: Why, as ctddump's codes joined with ``+`` (:data:`PASS_REASONS`); empty
#: with no severity.
PASS_REASON_COLUMN: str = "pass_reason"
#: Two or more passes in one profile (ctddump's ``mixed``): kept whole, not
#: repaired. A group the site publishes, decided after land and before the
#: data modes; the key is ctddump's value.
MIXED: str = "mixed"
#: An upcast kept as a profile of its own (ctddump's ``up``). Decided after
#: :data:`MIXED`, before the data modes.
UP: str = "up"
#: ctddump's test names in ``mixed_by``, with the words the site uses.
MIXED_TESTS: Dict[str, str] = {
    "stored": "stored order",
    "repeat": "repeated pressures",
    "zigzag": "interleaved passes",
    "branches": "two branches",
    "dense": "dense passes",
}
#: ctddump's codes in ``pass_reason``, with the words the site uses. The same
#: code can be an error (on a ``mixed`` profile) or a warning (on a ``down``
#: or ``up`` one): the severity says which.
PASS_REASONS: Dict[str, str] = {
    "no_variable": "the file has no direction variable",
    "fill": "the direction mark is a fill value",
    "unknown": "the direction mark is unknown (U)",
    "one_mark": "one direction mark for several passes",
    "several_marks": "several direction marks",
    "against_order": "the direction mark is against the stored order",
    "up_unmarked": "an upcast with no direction mark",
}


def _data_mode(key: str) -> Dict[str, str]:
    """:return: The entry of :data:`DATA_MODES` with this key."""
    return next(mode for mode in DATA_MODES if mode["key"] == key)


#: The groups the site publishes and offers, in that order: NRT, the two
#: delayed mode groups (estimated, then declared), unknown, land, then the
#: two pass groups, merged passes and upcasts. ``catalog.json`` carries them
#: as ``data_modes``.
PUBLISHED_GROUPS: List[Dict[str, str]] = [
    _data_mode(NRT),
    {
        "key": ESTIMATED_DELAYED,
        "label": "Estimated delayed mode",
        "description": (
            "Profiles marked NRT, or with no data mode, whose temperature or "
            "salinity flags look like an operator's: most of the variable's "
            "observations are flagged by the input and not by nrtqclib. An "
            "estimate from the flags, not a data mode the files declare. See "
            "the Delayed mode in NRT products page."
        ),
    },
    _data_mode(DELAYED),
    _data_mode(UNKNOWN),
    {
        "key": LAND,
        "label": "On land",
        "description": (
            "Profiles with a position the bathymetry puts at or above sea "
            "level, whatever their data mode: their disagreements are mostly "
            "about the position rather than the tests. See the Depth page."
        ),
    },
    {
        "key": MIXED,
        "label": "Merged passes",
        "description": (
            "Profiles holding two or more passes, such as a downcast and an "
            "upcast sorted together by pressure, which ctddump marks and keeps "
            "whole: the tests see the joins between the passes rather than "
            "the water. See the Merged passes and upcasts page."
        ),
    },
    {
        "key": UP,
        "label": "Upcast",
        "description": (
            "Upcasts kept as profiles of their own, mostly glider climbs: an "
            "upcast is often sampled more densely than its pressures are "
            "stored, so it repeats pressures. See the Merged passes and "
            "upcasts page."
        ),
    },
]

#: The published per-observation column saying whether any configured data
#: mode column holds a delayed value. The plots mark those observations.
DELAYED_COLUMN: str = "delayed"


def is_delayed(spec: DataModeSpec) -> pl.Expr:
    """
    Whether an observation is in delayed mode in any configured column.

    Cast to text first, because the data mode arrives as a string from
    ctddump but could as easily be categorical.

    :param spec: The configured data mode columns and values.
    :return: A boolean expression, never null.
    """
    tests = [
        is_one_of(pl.col(column).cast(pl.Utf8), spec.delayed_values)
        for column in spec.columns
    ]
    return pl.any_horizontal(tests)


def described_column(column: str) -> Optional[str]:
    """
    The parameter a data mode column describes, by ctddump's naming.

    :param column: A data mode column, such as ``temp_dm``.
    :return: ``temp`` for ``temp_dm``, or None for a name without the suffix.
    """
    return column[: -len("_dm")] if column.endswith("_dm") else None


def has_value(column: str) -> pl.Expr:
    """Whether a parameter has a value: neither null nor NaN."""
    value = pl.col(column).cast(pl.Float64, strict=False)
    return value.is_not_null() & value.is_not_nan()


def is_unknown(spec: DataModeSpec, names: Sequence[str] = ()) -> pl.Expr:
    """
    Whether an observation has no data mode in any configured column.

    Empty or null, which ctddump writes when the file gives no usable mode.
    An observation can be both this and :func:`is_delayed`, delayed in one
    column and empty in another; the delayed value decides its profile.

    A data mode column whose parameter is among ``names`` counts as empty
    only where that parameter has a value: at a level with no value the data
    mode is a fill as well, and says nothing about the file.

    :param spec: The configured data mode columns.
    :param names: The columns of the input, to find each parameter in.
    :return: A boolean expression, never null.
    """
    tests = []
    for column in spec.columns:
        empty = is_one_of(pl.col(column).cast(pl.Utf8), [""]) | pl.col(column).is_null()
        described = described_column(column)
        if described is not None and described in names:
            empty = empty & has_value(described)
        tests.append(empty)
    return pl.any_horizontal(tests)


def profile_data_mode(
    n_delayed: pl.Expr, n_unknown: pl.Expr, override: Optional[str] = None
) -> pl.Expr:
    """
    The data mode group of a profile, from its counts of telling observations.

    A delayed observation decides the profile, then an unknown one; only a
    profile with neither is NRT.

    :param n_delayed: The number of delayed mode observations in the profile.
    :param n_unknown: The number of observations with no data mode.
    :param override: A group to file the profile under regardless, from the
                     dataset's configuration, or None.
    :return: A ``Utf8`` expression yielding one key of :data:`DATA_MODES`.
    """
    if override is not None:
        return pl.lit(override)
    return (
        pl.when(n_delayed > 0)
        .then(pl.lit(DELAYED))
        .when(n_unknown > 0)
        .then(pl.lit(UNKNOWN))
        .otherwise(pl.lit(NRT))
    )


def input_only_share(variable: str, spec: DataModeSpec) -> pl.Expr:
    """
    The share of a variable's observations with a usable input flag that
    the input flags and nrtqclib does not, from a profile's counts
    ``{variable}_n_usable`` and ``{variable}_n_original_only``. Null below
    ``estimated_min_observations`` usable flags: a few flagged values are
    not a pattern.
    """
    usable = pl.col(f"{variable}_n_usable")
    return (
        pl.when(usable >= spec.estimated_min_observations)
        .then(pl.col(f"{variable}_n_original_only") / usable)
        .otherwise(None)
    )


def is_estimated(share: pl.Expr, declared: pl.Expr, spec: DataModeSpec) -> pl.Expr:
    """
    Whether a profile's flags of one variable are estimated to be delayed
    mode ones: its declared group is one the estimate applies to, and its
    input-only share (:func:`input_only_share`) reaches
    ``estimated_min_share``. An automated test rarely rejects most of a
    profile; an operator who judges a cast bad often rejects all of it.

    :param share: The variable's input-only share.
    :param declared: The profile's group from its data mode columns.
    :param spec: The data mode section, with the rule.
    :return: A boolean expression, never null.
    """
    if not spec.estimate:
        return pl.lit(False)
    return declared.is_in(spec.estimated_groups) & (
        share >= spec.estimated_min_share
    ).fill_null(False)


def pass_group(cast_pass: pl.Expr) -> pl.Expr:
    """
    The pass group of a profile from ctddump's ``cast_pass``: :data:`MIXED`,
    :data:`UP`, or null for a downcast and for an input without the column
    (ctddump before 0.41), whose profiles go to their data mode group.

    :param cast_pass: The profile's ``cast_pass``, as text.
    :return: A ``Utf8`` expression.
    """
    return (
        pl.when(cast_pass == MIXED)
        .then(pl.lit(MIXED))
        .when(cast_pass == UP)
        .then(pl.lit(UP))
        .otherwise(pl.lit(None, dtype=pl.Utf8))
    )


def sea_floor_elevation(column: str, positive_depth: bool) -> pl.Expr:
    """
    The height of the sea floor above sea level: negative under water.

    :param column: The sea floor column.
    :param positive_depth: Whether that column is positive under water.
    :return: A ``Float64`` expression.
    """
    value = pl.col(column).cast(pl.Float64, strict=False)
    return -value if positive_depth else value


def land_rule(config: BuildConfig) -> tuple:
    """
    The sea floor column and its sign, as ``(column, positive_depth)``: the
    ``analyses.land`` settings when there are any, else seastamp's defaults.
    A profile with any position at or above sea level is on land, and its
    flags are not estimated: an operator's rejection and a position on land
    look alike in the flags.
    """
    if config.analyses is not None:
        return config.analyses.bathymetry_column, config.analyses.positive_depth
    return DEFAULT_BATHYMETRY_COLUMN, False
