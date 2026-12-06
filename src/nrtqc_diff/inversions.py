"""
Named reasons for the density inversions nrtqclib alone flags.

nrtqclib's density inversion test flags both levels of every pair whose
potential density inverts by more than 0.03 kg/m³; the products' own tests,
where they run one, use 0.05. On a profile holding merged passes the test
flags a great many levels, and ctddump marks those profiles. What is left is
a residual of single casts where nrtqclib alone still flags many levels, and
the reasons here say, from the values alone, why a profile is in it:

========================  ==================================================
``broken_values``         the platform or profile is named in the
                          configuration (``inversions.platforms`` and
                          ``inversions.profiles``), after looking at it
``density_falls``         the water at the top of the profile is denser
                          than at the bottom: upside down, or broken values
``coarse_resolution``     temperature or salinity is stored to 0.1, and the
                          inversions are about one such step
``sparse_levels``         the levels are 5 dbar or more apart
``isolated``              few inversions: 8 or fewer, or 12 or fewer whose
                          median is within the products' 0.05 kg/m³
``review``                none of these: to be looked at, as it may hold
                          merged passes ctddump did not find
========================  ==================================================

The rules and their thresholds were set against 234 profiles labelled by
eye (``docs/ANALYSES.md``, *Density inversion reasons*); the thresholds
they share with the profile classes are set in the configuration
(:class:`~nrtqc_diff.config.ClassRules`). A reason is given to a profile at
sea that ctddump does not mark as merged passes or as an upcast, with at
least one level nrtqclib alone flags for density inversion.

The measures are taken by the profile classes' pass
(:func:`nrtqc_diff.classes.profile_measures`), from whole profiles in slices
of the input (:func:`whole_profiles`), never over the whole of it, so
memory stays bounded by the slice.
"""

from typing import Dict, Iterator, List, Optional

import polars as pl

from nrtqc_diff.config import ClassesSpec, ClassRules, VariableSpec
from nrtqc_diff.flags import is_one_of, original_flag, usable_flag
from nrtqc_diff.linked import without_missing_values

#: The column the published profile and the analyses carry the reason in.
REASON_COLUMN: str = "inversion_reason"

#: The column with the profile's count of inversions beyond
#: :data:`NRTQCLIB_THRESHOLD`.
COUNT_COLUMN: str = "n_inversions"

#: The published names of the measures ``n_good`` and ``n_flagged``
#: (:data:`MEASURES`), which the residual is decided on.
PUBLISHED_MEASURES: Dict[str, str] = {
    "n_good": "n_good_temp",
    "n_flagged": "n_inversion_flagged",
}

#: nrtqclib's flag for the density inversion test of temperature. The
#: salinity column carries the same flags.
DENSITY_ITEM: str = "temp_qc_density_inversion"

#: nrtqclib's threshold, in kg/m³ between consecutive levels.
NRTQCLIB_THRESHOLD: float = 0.03

#: The threshold the Arctic and Baltic centres give, in kg/m³.
CENTRE_THRESHOLD: float = 0.05

#: The step a coarsely stored value sits on. 0.1 °C or 0.1 in salinity is
#: about 0.02 to 0.08 kg/m³; merged passes stored to 0.1 invert by more
#: (``ClassRules.coarse_max_inversion``).
COARSE_STEP: float = 0.1

#: At most this many inversions are isolated, whatever their size.
ISOLATED_MAX: int = 8

#: At most this many inversions are isolated when their median is within
#: :data:`CENTRE_THRESHOLD`.
ISOLATED_SMALL_MAX: int = 12

#: The residual: profiles with at least this many levels with a usable,
#: good input temperature flag ...
RESIDUAL_MIN_LEVELS: int = 20

#: ... of which nrtqclib alone flags at least this share for density
#: inversion.
RESIDUAL_MIN_SHARE: float = 0.2

#: Rows read from the input at a time.
CHUNK_ROWS: int = 1_000_000

#: The reasons a platform can be named with in ``inversions.platforms``.
PLATFORM_REASONS: Dict[str, str] = {
    "broken_values": "the platform's values are broken",
}

#: Every reason, in the order the rules apply, in words for the site.
INVERSION_REASONS: Dict[str, str] = {
    **PLATFORM_REASONS,
    "density_falls": "the water at the top is denser than at the bottom",
    "coarse_resolution": "the values are stored to 0.1",
    "sparse_levels": "the levels are 5 dbar or more apart",
    "isolated": "a few isolated inversions",
    "review": "not explained by a rule",
}

PROFILE_KEYS: List[str] = ["platform_code", "profile_no"]

#: The per-profile measures the reasons are decided on, besides the keys,
#: as :func:`nrtqc_diff.classes.profile_measures` returns them:
#:
#: - ``n_good``: levels with a temperature and a good input flag for it;
#: - ``n_flagged``: levels nrtqclib alone flags for density inversion
#:   (:func:`flagged_alone`);
#: - ``n_inversions``: consecutive pairs whose sigma-0 inverts by more than
#:   :data:`NRTQCLIB_THRESHOLD`, and ``inversion_median`` the median of
#:   those inversions;
#: - ``density_fall``: the mean sigma-0 of the first
#:   ``ClassRules.fall_levels`` levels with one less that of the last,
#:   positive when the top is denser;
#: - ``level_spacing``: the median pressure step between consecutive levels;
#: - ``temp_on_step``, ``psal_on_step``: the share of values on
#:   :data:`COARSE_STEP`.
MEASURES: List[str] = [
    "n_good",
    "n_flagged",
    COUNT_COLUMN,
    "inversion_median",
    "density_fall",
    "level_spacing",
    "temp_on_step",
    "psal_on_step",
]


def flagged_alone(temp: VariableSpec) -> pl.Expr:
    """
    Whether nrtqclib flags a level for density inversion where the input
    calls the temperature good: a usable input flag that is not a bad one.

    :param temp: The temperature variable.
    :return: A never-null boolean expression.
    """
    flagged = pl.col(DENSITY_ITEM).cast(pl.Int64, strict=False) == 4
    return (flagged & good_input(temp)).fill_null(False)


def good_input(variable: VariableSpec) -> pl.Expr:
    """
    Whether the input flag of a level is usable and not a bad one.

    :param variable: The variable.
    :return: A never-null boolean expression.
    """
    return (
        usable_flag(variable)
        & ~is_one_of(original_flag(variable), variable.bad_flag_values)
    ).fill_null(False)


def _in_domain(value: pl.Expr, low: float, high: float) -> pl.Expr:
    return pl.when(value.is_between(low, high)).then(value)


def _lapse_rate(s: pl.Expr, t: pl.Expr, p: pl.Expr) -> pl.Expr:
    ds = s - 35.0
    return (
        (((-2.1687e-16 * t + 1.8676e-14) * t - 4.6206e-13) * p) * p
        + (
            (2.7759e-12 * t - 1.1351e-10) * ds
            + ((-5.4481e-14 * t + 8.733e-12) * t - 6.7795e-10) * t
            + 1.8741e-8
        )
        * p
        + (-4.2393e-8 * t + 1.8932e-6) * ds
        + ((6.6228e-10 * t - 6.836e-8) * t + 8.5258e-6) * t
        + 3.5803e-5
    )


def with_sigma0(frame: pl.LazyFrame, name: str = "_sigma") -> pl.LazyFrame:
    """
    ``frame`` with the potential density anomaly sigma-0 of its ``temp``,
    ``psal`` and ``pres``, in kg/m³, as nrtqclib computes it (aiqclib's
    ``seawater.sigma0``: UNESCO 1983, potential temperature by Fofonoff and
    Millard's Runge-Kutta step, then the one-atmosphere equation of state).
    Null where a value is missing or outside the equation's domain.

    Each Runge-Kutta stage is a column of its own: written as one nested
    expression, every stage would evaluate the ones before it again for
    each time it uses them, which runs to thousands of passes over the
    data.

    :param frame: Observations with ``temp`` (°C), ``psal`` and ``pres``
                  (dbar).
    :param name: The column to write.
    """
    s, t, p, q, xk = (pl.col(c) for c in ("_s", "_t", "_p", "_q", "_xk"))
    h = -pl.col("_p0")
    frame = frame.with_columns(
        _in_domain(pl.col("psal").cast(pl.Float64), 0.0, 60.0).alias("_s"),
        _in_domain(pl.col("temp").cast(pl.Float64), -10.0, 60.0).alias("_t"),
        _in_domain(pl.col("pres").cast(pl.Float64), -10.0, 20000.0).alias("_p"),
    ).with_columns(pl.col("_p").alias("_p0"))
    frame = frame.with_columns((h * _lapse_rate(s, t, p)).alias("_xk"))
    frame = frame.with_columns(
        (t + 0.5 * xk).alias("_t"), xk.alias("_q"), (p + 0.5 * h).alias("_p")
    )
    frame = frame.with_columns((h * _lapse_rate(s, t, p)).alias("_xk"))
    frame = frame.with_columns(
        (t + 0.29289322 * (xk - q)).alias("_t"),
        (0.58578644 * xk + 0.121320344 * q).alias("_q"),
    )
    frame = frame.with_columns((h * _lapse_rate(s, t, p)).alias("_xk"))
    frame = frame.with_columns(
        (t + 1.707106781 * (xk - q)).alias("_t"),
        (3.414213562 * xk - 4.121320344 * q).alias("_q"),
        (p + 0.5 * h).alias("_p"),
    )
    frame = frame.with_columns((h * _lapse_rate(s, t, p)).alias("_xk"))
    frame = frame.with_columns(
        _in_domain(t + (xk - 2.0 * q) / 6.0, -10.0, 60.0).alias("_t")
    )
    water = (
        999.842594
        + 6.793952e-2 * t
        - 9.095290e-3 * t**2
        + 1.001685e-4 * t**3
        - 1.120083e-6 * t**4
        + 6.536332e-9 * t**5
    )
    b = (
        8.24493e-1
        - 4.0899e-3 * t
        + 7.6438e-5 * t**2
        - 8.2467e-7 * t**3
        + 5.3875e-9 * t**4
    )
    c = -5.72466e-3 + 1.0227e-4 * t - 1.6546e-6 * t**2
    density = water + b * s + c * s.sqrt() * s + 4.8314e-4 * s**2 - 1000.0
    return frame.with_columns(density.fill_nan(None).alias(name)).drop(
        "_s", "_t", "_p", "_p0", "_q", "_xk"
    )


def _on_step(value: pl.Expr) -> pl.Expr:
    """The share of a variable's values that sit on :data:`COARSE_STEP`."""
    scaled = value.cast(pl.Float64) / COARSE_STEP
    on = (scaled - scaled.round(0)).abs() < 1e-3
    return on.filter(value.is_not_null()).mean()


def _named(column: pl.Expr, names: Optional[Dict[str, str]]) -> pl.Expr:
    if not names:
        return pl.lit(None, dtype=pl.Utf8)
    return column.replace_strict(names, default=None, return_dtype=pl.Utf8)


def reason(
    platforms: Optional[Dict[str, str]] = None,
    profiles: Optional[Dict[str, str]] = None,
    rules: Optional[ClassRules] = None,
) -> pl.Expr:
    """
    The reason of each profile from its measures (:data:`MEASURES`), in
    rule order (see the module docstring); null where nrtqclib alone flags
    no level, or the measures could not be taken.

    :param platforms: Platform codes named in the configuration, with
                      their reason from :data:`PLATFORM_REASONS`.
    :param profiles: The same for profile ids (``platform:profile_no``) of
                     the dataset, which come first.
    :param rules: The thresholds; the defaults when None.
    """
    rules = rules or ClassRules()
    median = pl.col("inversion_median")
    count = pl.col(COUNT_COLUMN)
    coarse = (pl.col("temp_on_step") >= rules.coarse_min_share) | (
        pl.col("psal_on_step") >= rules.coarse_min_share
    )
    profile_id = (
        pl.col("platform_code").cast(pl.Utf8)
        + pl.lit(":")
        + pl.col("profile_no").cast(pl.Utf8)
    )
    named = pl.coalesce(
        _named(profile_id, profiles), _named(pl.col("platform_code"), platforms)
    )
    return (
        pl.when(pl.col("n_flagged").fill_null(0) == 0)
        .then(pl.lit(None, dtype=pl.Utf8))
        .when(named.is_not_null())
        .then(named)
        .when((pl.col("density_fall") > rules.fall_min).fill_null(False))
        .then(pl.lit("density_falls"))
        .when(
            coarse.fill_null(False)
            & (median <= rules.coarse_max_inversion).fill_null(True)
        )
        .then(pl.lit("coarse_resolution"))
        .when((pl.col("level_spacing") >= rules.sparse_spacing).fill_null(False))
        .then(pl.lit("sparse_levels"))
        .when(
            (count <= ISOLATED_MAX)
            | (
                (count <= ISOLATED_SMALL_MAX)
                & (median <= CENTRE_THRESHOLD).fill_null(False)
            )
        )
        .then(pl.lit("isolated"))
        .otherwise(pl.lit("review"))
        .alias(REASON_COLUMN)
    )


def in_residual() -> pl.Expr:
    """
    Whether a profile with a reason is in the residual: enough good levels
    (:data:`RESIDUAL_MIN_LEVELS`) and a share flagged by nrtqclib alone of
    :data:`RESIDUAL_MIN_SHARE` or more.
    """
    good = pl.col("n_good")
    return (
        (good >= RESIDUAL_MIN_LEVELS)
        & (pl.col("n_flagged") >= RESIDUAL_MIN_SHARE * good)
    ).fill_null(False)


def whole_profiles(
    scan: pl.LazyFrame,
    columns: List[pl.Expr],
    candidates: pl.DataFrame,
    variables: List[VariableSpec],
    chunk_rows: int = CHUNK_ROWS,
) -> Iterator[pl.DataFrame]:
    """
    The rows of the candidate profiles, :data:`CHUNK_ROWS` rows of the input
    at a time, each profile whole in one slice.

    The rows of a profile cut by a slice's end are carried over to the
    next, which relies on the input holding each profile's rows together,
    as ctddump writes it. The flags of a level without a value say nothing
    (as in :func:`nrtqc_diff.linked.prepare`), applied here to each slice: a
    filter ahead of the slice would stop polars slicing at the file.

    :param scan: The NRT QC output.
    :param columns: What to read, besides the keys (read as text and
                    ``Int64``).
    :param candidates: The keys of the profiles to yield.
    :param variables: The variables whose flags are set aside where the
                      value is missing.
    :param chunk_rows: Rows per read.
    :return: One frame per slice holding a candidate, in input order.
    """
    keys = candidates.select(
        pl.col("platform_code").cast(pl.Utf8), pl.col("profile_no").cast(pl.Int64)
    ).unique()
    if not keys.height:
        return
    columns = [
        pl.col("platform_code").cast(pl.Utf8),
        pl.col("profile_no").cast(pl.Int64),
        *columns,
    ]
    total = scan.select(pl.len()).collect().item()
    carry: Optional[pl.DataFrame] = None
    for start in range(0, total, chunk_rows):
        part = scan.slice(start, chunk_rows).select(columns).collect()
        if carry is not None:
            part = pl.concat([carry, part])
        carry = None
        if start + chunk_rows < total and part.height:
            last = part.select(PROFILE_KEYS).tail(1).row(0)
            cut = (pl.col("platform_code") == last[0]) & (
                pl.col("profile_no") == last[1]
            )
            carry = part.filter(cut)
            part = part.filter(~cut)
        part = part.join(keys, on=PROFILE_KEYS, how="semi")
        if part.height:
            yield without_missing_values(part.lazy(), variables).collect()


def _reason_order() -> pl.Expr:
    return pl.col(REASON_COLUMN).replace_strict(
        {key: i for i, key in enumerate(INVERSION_REASONS)}, return_dtype=pl.Int32
    )


def inversion_tables(
    reasons: pl.DataFrame, label: List[str], extra: Optional[List[str]] = None
) -> Dict[str, pl.DataFrame]:
    """
    The tables of the *Density inversion reasons* section, from the
    profiles with a reason (:data:`REASON_COLUMN`), ``n_good``, ``n_flagged``
    and :data:`COUNT_COLUMN`, stacked over the datasets with the dataset
    columns ``label``.

    - ``inversions_reasons``: per dataset and reason, the profiles, their
      platforms and the levels nrtqclib alone flags, for every profile with
      a reason and for the residual (:func:`in_residual`) apart;
    - ``inversions_review``: per dataset and platform, the residual profiles
      no rule explains, against the platform's residual;
    - ``inversions_review_profiles``: those profiles, with their counts and
      the columns ``extra`` (the classes the profile is given), the highest
      share flagged first.

    :return: The tables, none when no profile has a reason.
    """
    reasons = reasons.filter(pl.col(REASON_COLUMN).is_not_null())
    if not reasons.height:
        return {}
    frame = reasons.with_columns(
        in_residual().alias("residual"),
        (pl.col("n_flagged") / pl.col("n_good")).alias("share_flagged"),
    )

    def counts(prefix: str) -> List[pl.Expr]:
        return [
            pl.len().cast(pl.Int64).alias(f"n_{prefix}profiles"),
            pl.col("platform_code")
            .n_unique()
            .cast(pl.Int64)
            .alias(f"n_{prefix}platforms"),
            pl.col("n_flagged").sum().cast(pl.Int64).alias(f"n_{prefix}flagged"),
        ]

    every = frame.group_by(label + [REASON_COLUMN]).agg(counts(""))
    residual = (
        frame.filter(pl.col("residual"))
        .group_by(label + [REASON_COLUMN])
        .agg(counts("residual_"))
    )
    by_reason = (
        every.join(residual, on=label + [REASON_COLUMN], how="left")
        .with_columns(
            pl.col(
                "n_residual_profiles", "n_residual_platforms", "n_residual_flagged"
            ).fill_null(0)
        )
        .sort(["dataset_id", _reason_order()])
    )
    resid = frame.filter(pl.col("residual"))
    review = resid.filter(pl.col(REASON_COLUMN) == "review")
    platforms = (
        review.group_by(label + ["platform_code"])
        .agg(
            pl.len().cast(pl.Int64).alias("n_profiles"),
            pl.col("n_flagged").sum().cast(pl.Int64).alias("n_flagged"),
        )
        .join(
            resid.group_by(["dataset_id", "platform_code"]).agg(
                pl.len().cast(pl.Int64).alias("n_residual")
            ),
            on=["dataset_id", "platform_code"],
            how="left",
        )
        .sort(
            ["dataset_id", "n_profiles", "platform_code"],
            descending=[False, True, False],
        )
    )
    profiles = review.select(
        label
        + [
            "platform_code",
            "profile_no",
            "n_good",
            "n_flagged",
            pl.col("share_flagged").round(3),
            COUNT_COLUMN,
        ]
        + [c for c in extra or [] if c in review.columns]
    ).sort(
        ["share_flagged", "dataset_id", "platform_code", "profile_no"],
        descending=[True, False, False, False],
    )
    return {
        "inversions_reasons": by_reason,
        "inversions_review": platforms,
        "inversions_review_profiles": profiles,
    }


def inversion_rules(classes: ClassesSpec) -> Dict[str, object]:
    """
    The rules as ``meta.json`` records them: the reasons in words, the
    thresholds, and the platforms and profiles the configuration names.
    """
    rules = classes.rules
    return {
        "reasons": INVERSION_REASONS,
        "nrtqclib_threshold": NRTQCLIB_THRESHOLD,
        "centre_threshold": CENTRE_THRESHOLD,
        "fall_levels": rules.fall_levels,
        "fall_min": rules.fall_min,
        "coarse_step": COARSE_STEP,
        "coarse_min_share": rules.coarse_min_share,
        "coarse_max_inversion": rules.coarse_max_inversion,
        "sparse_spacing": rules.sparse_spacing,
        "isolated_max": ISOLATED_MAX,
        "isolated_small_max": ISOLATED_SMALL_MAX,
        "residual_min_levels": RESIDUAL_MIN_LEVELS,
        "residual_min_share": RESIDUAL_MIN_SHARE,
        "platforms": classes.platforms,
        "profiles": classes.profiles,
    }
