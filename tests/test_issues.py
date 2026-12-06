"""Profile-level issues: in every compared profile, whatever its flags say."""

from datetime import datetime

import polars as pl

from nrtqc_diff.config import ClassRules, VariableSpec
from nrtqc_diff.issues import (
    ANY_ISSUE,
    EXAMPLES_PER_GROUP,
    ISSUES,
    TREATMENTS,
    issue_examples,
    issue_frame,
    issue_table,
)

TEMP = VariableSpec("temp", "Temperature", "temp_qc", "temp_nrt_flag")
PSAL = VariableSpec("psal", "Salinity", "psal_qc", "psal_nrt_flag")
VARIABLES = [TEMP, PSAL]
LABEL = ["dataset_id", "region", "product", "label"]


def _profiles(rows):
    """The analyses' summary: one dict per profile, counts default to 0."""
    out = []
    for i, row in enumerate(rows):
        base = {
            "dataset_id": "ds",
            "region": "Sea",
            "product": "NRT",
            "label": "Sea NRT",
            "platform_code": row.get("platform_code", "P"),
            "profile_no": row.get("profile_no", i + 1),
            "profile_timestamp": datetime(2020, 1, 1 + i),
            "longitude": 10.0,
            "latitude": 55.0,
            "n_obs": row.get("n_obs", 50),
            "land": row.get("land", False),
            "elevation": row.get("elevation", -100.0),
            "cast_pass": row.get("cast_pass", "down"),
        }
        for v in ("temp", "psal"):
            for status in ("agree_bad", "original_only", "nrtqclib_only"):
                base[f"{v}_n_{status}"] = row.get(f"{v}_n_{status}", 0)
        out.append(base)
    return pl.DataFrame(out)


def _measures(rows):
    return pl.DataFrame(
        [
            {
                "platform_code": row.get("platform_code", "P"),
                "profile_no": row.get("profile_no", i + 1),
                "is_dup": row.get("is_dup", False),
                "merged_by": row.get("merged_by"),
                "density_fall": row.get("density_fall", 0.0),
                "temp_on_step": row.get("temp_on_step", 0.0),
                "psal_on_step": row.get("psal_on_step", 0.0),
                "n_obs_dup_pres": row.get("n_obs_dup_pres", 0),
                "n_obs_dup_copy": row.get("n_obs_dup_copy", 0),
                "n_bad_value": row.get("n_bad_value", 0),
            }
            for i, row in enumerate(rows)
        ],
        schema_overrides={"merged_by": pl.Utf8},
    )


ROWS = [
    {},  # clean, nothing flagged
    {"is_dup": True},  # linked, nothing flagged
    {"merged_by": "ctddump", "temp_n_nrtqclib_only": 5},
    {"cast_pass": "up", "psal_n_original_only": 2},
    {"land": True, "elevation": 30.0, "temp_n_agree_bad": 50},
    {"density_fall": 0.4},
    {"n_obs_dup_pres": 7},
    {"n_obs_dup_copy": 3, "n_obs_dup_pres": 1},
    {"n_bad_value": 12, "psal_n_original_only": 1, "temp_n_nrtqclib_only": 1},
    {"temp_on_step": 0.99},
    {"density_fall": 0.01, "temp_on_step": 0.5},  # under both thresholds
]


def _frame(rows=ROWS):
    return issue_frame(_profiles(rows), _measures(rows), VARIABLES, ClassRules())


def test_each_issue_is_found_whatever_the_flags():
    frame = _frame()
    found = {key: frame.filter(pl.col(key))["profile_no"].to_list() for key in ISSUES}
    assert found == {
        "linked": [2],
        "merged_passes": [3],
        "upcast": [4],
        "on_land": [5],
        "density_falls": [6],
        "pressure_repeats": [7, 8],
        "level_copies": [8],
        "bad_value": [9],
        "coarse_resolution": [10],
    }
    assert frame.filter(pl.col(ANY_ISSUE))["profile_no"].to_list() == list(range(2, 11))


def test_the_treatment_says_which_sides_flag_a_level():
    treatment = dict(_frame().select("profile_no", "treatment").iter_rows())
    assert treatment[1] == "neither"
    assert treatment[3] == "nrtqclib_only"
    assert treatment[4] == "original_only"
    assert treatment[5] == "both"  # agree_bad counts for both sides
    assert treatment[9] == "both"


def test_a_profile_the_measures_missed_has_no_issue_from_them():
    rows = [{"cast_pass": "up"}, {}]
    frame = issue_frame(
        _profiles(rows), _measures(rows[1:]).head(0), VARIABLES, ClassRules()
    )
    assert frame["upcast"].to_list() == [True, False]
    assert not frame["linked"].any()


def test_the_table_counts_profiles_per_issue_and_treatment():
    table = issue_table(_frame(), LABEL)
    rows = {r["issue"]: r for r in table.iter_rows(named=True)}
    assert list(rows) == [*ISSUES, ANY_ISSUE]
    assert all(r["n_compared"] == len(ROWS) for r in rows.values())
    assert rows["pressure_repeats"]["n_profiles"] == 2
    assert rows["pressure_repeats"]["n_neither"] == 2
    assert rows["pressure_repeats"]["share_neither"] == 1.0
    assert rows[ANY_ISSUE]["n_profiles"] == 9
    assert rows[ANY_ISSUE]["n_neither"] == 5
    for r in rows.values():
        assert sum(r[f"n_{t}"] for t in TREATMENTS) == r["n_profiles"]
    assert rows["linked"]["share"] == round(1 / len(ROWS), 4)


def test_examples_are_the_strongest_of_each_kind_with_published_ids():
    rows = [{"n_obs_dup_pres": n, "profile_no": n} for n in (1, 9, 4, 6, 2)]
    rows.append({"n_obs_dup_pres": 20, "profile_no": 99, "temp_n_agree_bad": 1})
    published = pl.DataFrame(
        {
            "dataset_id": ["ds"],
            "platform_code": ["P"],
            "profile_no": [99],
            "profile_id": ["P:99"],
        }
    )
    examples = issue_examples(_frame(rows), LABEL, published)
    mine = examples.filter(pl.col("issue") == "pressure_repeats")
    neither = mine.filter(pl.col("kind") == "neither")
    assert neither["profile_no"].to_list() == [9, 6, 4][:EXAMPLES_PER_GROUP]
    assert neither["profile_id"].to_list() == [None] * EXAMPLES_PER_GROUP
    flagged = mine.filter(pl.col("kind") == "flagged")
    assert flagged["profile_id"].to_list() == ["P:99"]
    assert flagged["value"].to_list() == [20.0]
    assert set(mine["measure"]) == {"n_obs_dup_pres"}


def test_examples_are_the_same_whatever_the_row_order():
    rows = [{"n_obs_dup_pres": 3, "profile_no": n} for n in range(1, 8)]
    frame = _frame(rows)
    empty = pl.DataFrame(
        schema={
            "dataset_id": pl.Utf8,
            "platform_code": pl.Utf8,
            "profile_no": pl.Int64,
            "profile_id": pl.Utf8,
        }
    )
    first = issue_examples(frame, LABEL, empty)
    again = issue_examples(frame.reverse(), LABEL, empty)
    assert first.equals(again)
    assert first["profile_no"].to_list() == [1, 2, 3]


def test_the_measures_by_slice_are_the_classes_measures():
    """Small slices cut profiles; each is measured whole all the same."""
    from test_classes import VARIABLES as CLASS_VARIABLES
    from test_classes import _cases

    from nrtqc_diff.classes import profile_classes
    from nrtqc_diff.issues import MEASURES, issue_measures

    frame = pl.concat(_cases().values(), how="diagonal")
    keys = frame.select("platform_code", "profile_no").unique()
    whole = profile_classes(frame.lazy(), keys, CLASS_VARIABLES).select(
        "platform_code", "profile_no", *MEASURES
    )
    sliced = issue_measures(
        frame.lazy(), keys, CLASS_VARIABLES, ClassRules(), chunk_rows=7
    )
    order = ["platform_code", "profile_no"]
    assert sliced.sort(order).equals(whole.sort(order))
