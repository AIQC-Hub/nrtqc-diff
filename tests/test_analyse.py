"""The analyses: how profiles are grouped, and what the tables count."""

import hashlib
import json
import os
from datetime import datetime

import polars as pl
import pytest
import yaml

from nrtqc_diff.analyse import (
    ANALYSIS_GROUPS,
    COVERAGE_CLASSES,
    RESPONSE_TESTS,
    SET_ASIDE_ITEMS,
    check_conversion_steps,
    classify,
    clear_bands,
    cora_tables,
    data_mode_tables,
    delayed_comparisons,
    dropped_tables,
    input_flag_table,
    land_causes,
    match_profiles,
    match_tables,
    only_set_aside,
    overlap_table,
    pressure_orders,
    probable_flag_table,
    profile_coverage,
    regional_limits,
    response_table,
    response_tables,
    run_analyses,
    shape_table,
)
from nrtqc_diff.build import build_site_data
from nrtqc_diff.config import VariableSpec, read_config
from nrtqc_diff.flags import STATUSES
from nrtqc_diff.reports import (
    CTDDUMP_STEPS_BEFORE_0_38,
    _with_kept_order,
    ctddump_steps,
    dropped_platform_table,
)

#: ``platform: (temp_dm, [(temp_qc, temp_nrt_flag, spike, date, elevation)])``.
#: Each platform is one profile built to land in one group.
CASES = {
    # One position the bathymetry puts 3 m above sea level: on land, so it is
    # left out whatever its flags say.
    "LAND": ("R", [(4, 1, 1, 1, -10.0), (4, 1, 1, 1, 3.0)] + [(1, 1, 1, 1, -10.0)] * 4),
    # NRT, but five of six observations flagged by the input alone: what an
    # operator's edits look like, so estimated delayed mode.
    "OPER": ("R", [(4, 1, 1, 1, -50.0)] * 5 + [(1, 1, 1, 1, -50.0)]),
    # The same pattern on three observations is too few to call.
    "FEW": ("R", [(4, 1, 1, 1, -50.0)] * 3),
    # Delayed mode already: filed as delayed, never as estimated.
    "DELAY": ("D", [(4, 1, 1, 1, -50.0)] * 6),
    # No data mode, and the operator pattern: estimated as well.
    "UNK": ("", [(4, 1, 1, 1, -50.0)] * 6),
    # Plain NRT: one observation the spike test alone flags, one the spike
    # and date tests both flag, one both sources flag, the rest good.
    "NRT": (
        "R",
        [
            (1, 4, 4, 1, -50.0),
            (1, 4, 4, 4, -50.0),
            (4, 4, 4, 1, -50.0),
        ]
        + [(1, 1, 1, 1, -50.0)] * 3,
    ),
}


#: The time of every profile of :data:`CASES`, as ctddump's lists write it.
PROFILE_TIMESTAMP = datetime(2018, 6, 13, 6, 0, 0)


@pytest.fixture
def analysed(tmp_path):
    """
    Run the analyses over :data:`CASES`, with small ctddump and seastamp
    reports beside them.

    :return: The output directory.
    """
    rows = []
    for platform, (temp_dm, observations) in sorted(CASES.items()):
        for number, (flag, nrt, spike, date, height) in enumerate(observations, 1):
            rows.append(
                {
                    "platform_code": platform,
                    "profile_no": 1,
                    "observation_no": number,
                    "pres": 30.0 * number,
                    "temp": 5.0,
                    "temp_qc": flag,
                    "temp_nrt_flag": nrt,
                    "temp_dm": temp_dm,
                    "pres_dm": "R" if temp_dm != "D" else "D",
                    "temp_qc_spike": spike,
                    "qc_impossible_date": date,
                    "bathymetry": height,
                    "dist_to_coast": 0.5,
                    "position_qc": 1,
                    "longitude": 20.0,
                    "latitude": 58.0,
                    "filename": f"PR_CT_{platform}",
                    "profile_time": 25000.25,
                    "profile_timestamp": PROFILE_TIMESTAMP,
                }
            )
    pl.DataFrame(rows).write_parquet(tmp_path / "input.parquet")

    reports = tmp_path / "ctddump" / "report"
    header_report = reports / "header"
    header_report.mkdir(parents=True)
    (header_report / "src.yaml.tsv").write_text(
        "filename\thas_temp\textra_params\nA\ttrue\tDOX1;CNDC\nB\tfalse\tDOX1\n",
        encoding="utf-8",
    )
    header = "platform_code\tn_profiles\tn_obs\ttemp_dm_r\ttemp_dm_d\n"
    for step, profiles in (("convert", 9), ("clean/droppres", 8), ("dedup/dedup", 6)):
        folder = reports / step
        folder.mkdir(parents=True)
        (folder / "src.parquet.tsv").write_text(
            header + f"A\t{profiles - 1}\t30\t20\t10\nB\t1\t2\t2\t0\nC\t0\t0\t0\t0\n",
            encoding="utf-8",
        )
    checkpres = reports / "convert" / "checkpres"
    checkpres.mkdir()
    (checkpres / "src.summary.tsv").write_text(
        "n_files\tn_platforms\tn_profiles\tn_no_pres\tn_bad_profiles\tpct_bad"
        "\tn_reversed\tn_non_monotonic\tn_bad_platforms\tn_bad_files\n"
        "3\t2\t9\t1\t3\t33.3\t1\t2\t1\t2\n",
        encoding="utf-8",
    )
    # NRT was stored down and up again; the other two listed profiles were
    # dropped before nrtqclib ran, so they match nothing.
    (checkpres / "src.profiles.tsv").write_text(
        "filename\tplatform_code\tprofile_no\tprofile_time\tlongitude\tlatitude"
        "\tkind\tdirection\tn_obs\tpres_first\tpres_last\n"
        "PR_CT_NRT\tNRT\t7\t25000.25\t20.0000001\t58.0\tnon_monotonic\t\t6"
        "\t1\t50\n"
        "PR_CT_NRT\tNRT\t8\t25001.25\t20.0\t58.0\tnon_monotonic\tnone\t6"
        "\t40\t2\n"
        "PR_CT_GONE\tGONE\t1\t25000.25\t20.0\t58.0\treversed\tA\t3\t30\t1\n"
        # The downcast record kept of X's split cast steps back somewhere.
        "PR_CT_X\tX\t2\t30000.25\t1.0\t2.0\tnon_monotonic\tD\t5\t1\t50\n",
        encoding="utf-8",
    )
    # ctddump 0.38's full casts. FEW is a cast kept whole; GONE was dropped
    # by dedup and matches nothing. Over whole files there are two more.
    droppres = reports / "clean" / "droppres"
    cast_columns = (
        "filename\tplatform_code\tprofile_no\tprofile_no_dropped"
        "\tprofile_timestamp\tlongitude\tlatitude\tcase\tn_kept\tn_dropped"
        "\tpres_min_kept\tpres_max_kept\tpres_deepest\trise_dbar\trise_share\n"
    )
    casts = (
        "PR_CT_FEW\tFEW\t3\t\t2018-06-13 06:00:00\t20.00001\t58.0\tkept_whole"
        "\t3\t0\t30\t90\t90\t60\t1.0\n"
        "PR_CT_GONE\tGONE\t1\t\t2018-06-13 06:00:00\t20.0\t58.0\tone_record"
        "\t4\t2\t1\t40\t40\t39\t0.97\n"
    )
    (droppres / "src.profiles.tsv").write_text(cast_columns + casts, encoding="utf-8")
    (droppres / "src.platforms.tsv").write_text(
        "platform_code\tn_files\tn_one_record\tn_split_records\tn_up_only"
        "\tn_kept_whole\tn_records_dropped\tn_levels_dropped\tfirst_date"
        "\tlast_date\nGONE\t1\t1\t0\t0\t0\t0\t2\t2018-06-13\t2018-06-13\n"
        "FEW\t1\t0\t0\t0\t1\t0\t0\t2018-06-13\t2018-06-13\n",
        encoding="utf-8",
    )
    upcast = reports / "convert" / "upcast"
    upcast.mkdir()
    (upcast / "src.profiles.tsv").write_text(
        cast_columns
        + casts
        + "PR_CT_X\tX\t1\t\t2018-06-13 06:00:00\t1.0\t2.0\tone_record"
        "\t5\t5\t1\t50\t50\t49\t0.98\n"
        + "PR_CT_X\tX\t2\t3\t2018-06-14 06:00:00\t1.0\t2.0\tsplit_records"
        "\t5\t7\t1\t50\t50\t49\t0.98\n",
        encoding="utf-8",
    )
    # ctddump 0.39's direction marks, whole files; an empty mark is none.
    (upcast / "src.direction.tsv").write_text(
        "platform_code\tdirection\tstored\tclass\tn_records\n"
        "X\tD\tdown\tdown\t4\n"
        "X\tA\tup\tup\t3\n"
        "X\tA\tdown\tdown\t2\n"
        "NRT\t\tdown\tdown\t5\n"
        "X\tfill\tdown\tdown\t1\n",
        encoding="utf-8",
    )
    # ctddump 0.42's files with and without the variable.
    (upcast / "src.direction_files.tsv").write_text(
        "filename\tplatform_code\tdirection_variable\tn_records\tn_a\tn_d"
        "\tn_u\tn_fill\tn_none\n"
        "PR_CT_X\tX\tyes\t10\t5\t4\t0\t1\t0\n"
        "PR_CT_NRT\tNRT\tno\t5\t0\t0\t0\t0\t5\n",
        encoding="utf-8",
    )
    summary = (
        "upcast\tmin_upcast_levels\tmin_upcast_rise\tmin_upcast_dbar"
        "\tn_one_record\tn_split_records\tn_up_only\tn_kept_whole"
        "\tn_records_dropped\tn_levels_dropped\tn_platforms\tn_files\n"
    )
    (upcast / "src.summary.tsv").write_text(
        summary + "drop\t5\t0.5\t5\t2\t1\t0\t1\t1\t14\t3\t3\n", encoding="utf-8"
    )
    for setting, row in (
        ("L5_R0.5_D5", "drop\t5\t0.5\t5\t2\t1\t0\t1\t1\t14\t3\t3\n"),
        ("L3_R0.5_D5", "drop\t3\t0.5\t5\t3\t1\t0\t1\t1\t16\t3\t3\n"),
    ):
        folder = upcast / "sweep" / setting
        folder.mkdir(parents=True)
        (folder / "src.summary.tsv").write_text(summary + row, encoding="utf-8")
    headers = tmp_path / "ctddump" / "header"
    headers.mkdir(parents=True)
    (headers / "src.yaml").write_text(
        "FILE_1:\n  global_attributes:\n    data_mode: M\n    title: x\n"
        "  variables:\n    TEMP:\n      data_mode: R\n"
        "FILE_2:\n  global_attributes:\n    title: y\n",
        encoding="utf-8",
    )
    dups = tmp_path / "ctddump" / "dups"
    dups.mkdir(parents=True)
    columns = "dup_group\tplatform_code\tprofile_no\tn_obs\n"
    (dups / "src.dups.tsv").write_text(
        columns
        + "1\tA\t1\t5\n1\tA\t2\t5\n1\tA\t3\t4\n2\tA\t4\t3\n2\tB\t1\t3\n"
        + "3\tA\t5\t3\n3\tA\t6\t3\n3\tC\t1\t3\n",
        encoding="utf-8",
    )
    stamp = tmp_path / "seastamp"
    stamp.mkdir()
    (stamp / "src.tsv").write_text(
        "column\tkind\titem\tunit\trows\tlocations\tmin\tmax\tmean\n"
        "bathymetry\tdepth\tland\tm\t1\t1\t\t\t\n",
        encoding="utf-8",
    )

    config = tmp_path / "config.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "site": {"data_dir": "out"},
                "variables": [
                    {"name": "temp", "flag": "temp_qc", "nrt_flag": "temp_nrt_flag"}
                ],
                # The profiles of CASES are short, so the minimum is lowered.
                "data_mode": {
                    "columns": ["temp_dm", "pres_dm"],
                    "estimated": {"min_observations": 5},
                },
                "datasets": [
                    {
                        "id": "one",
                        "region": "R",
                        "product": "P",
                        "path": "input.parquet",
                        "source": "src",
                    }
                ],
                "analyses": {
                    "out_dir": "analyses",
                    "ctddump_reports": "ctddump/report",
                    "ctddump_headers": "ctddump/header",
                    "ctddump_dups": "ctddump/dups",
                    "seastamp_reports": "seastamp",
                },
                "provenance": {
                    "tools": [{"name": "nrtqclib", "version": "0.1.7"}],
                    "nrtqclib_config": "batch/nrt_qc_config.yaml",
                },
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "batch").mkdir()
    (tmp_path / "batch" / "nrt_qc_config.yaml").write_bytes(b"qc: {}\n")
    # The analyses read the published profiles, so the build comes first.
    build_site_data(read_config(str(config)))
    run_analyses(read_config(str(config)))
    return tmp_path / "analyses"


def table(out, name):
    """Read one analysis table."""
    return pl.read_csv(out / "tables" / f"{name}.csv", infer_schema_length=None)


def test_every_profile_lands_in_its_group(analysed):
    groups = table(analysed, "dm_groups")
    found = {
        (row["data_mode"], row["group"]): row["n_profiles"]
        for row in groups.iter_rows(named=True)
    }
    assert found == {
        ("nrt", "land"): 1,
        ("nrt", "estimated_delayed"): 1,
        ("nrt", "nrt"): 2,
        ("delayed", "delayed"): 1,
        ("unknown", "estimated_delayed"): 1,
    }
    listed = table(analysed, "dm_estimated_profiles")["platform_code"].to_list()
    assert listed == ["OPER", "UNK"]


def test_a_short_profile_has_no_share(analysed):
    """FEW is in the NRT group but absent from the share histogram."""
    hist = table(analysed, "dm_share_hist")
    assert hist.filter(pl.col("data_mode") == "nrt")["n_profiles"].sum() == 2


def test_the_threshold_table_counts_at_or_above(analysed):
    thresholds = table(analysed, "dm_threshold").filter(pl.col("data_mode") == "nrt")
    by = dict(zip(thresholds["threshold"], thresholds["n_profiles"]))
    # OPER's share is 5/6, NRT's 0; neither reaches 1.
    assert by[0.6] == 1 and by[0.8] == 1 and by[0.9] == 0


def test_land_profiles_are_counted_with_their_flags(analysed):
    summary = table(analysed, "depth_summary").row(0, named=True)
    assert summary["n_land"] == 1
    assert summary["n_land_position_bad"] == 0
    assert summary["n_land_temp_any_bad"] == 1
    margin = table(analysed, "depth_land_margin")
    assert dict(zip(margin["margin_m"], margin["n_profiles"]))[5.0] == 0
    flags = table(analysed, "depth_land_flags")
    assert dict(zip(flags["original_flag"], flags["n_obs"])) == {1: 4, 4: 2}


def test_input_flags_count_every_observation(analysed):
    flags = table(analysed, "input_flags")
    # Land, delayed and estimated profiles too: the whole input is counted.
    expected = {1: 0, 4: 0}
    for _, observations in CASES.values():
        for flag, *_ in observations:
            expected[flag] += 1
    assert dict(zip(flags["original_flag"], flags["n_obs"])) == expected
    assert flags["has_position_qc"].to_list() == [True, True]


def test_input_flags_keep_profiles_without_a_position_flag(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "site": {"data_dir": "out"},
                "variables": [
                    {"name": "temp", "flag": "temp_qc", "nrt_flag": "temp_nrt_flag"}
                ],
                "data_mode": {"columns": ["temp_dm"]},
                "datasets": [
                    {"id": "one", "region": "R", "product": "P", "path": "x.parquet"}
                ],
            }
        ),
        encoding="utf-8",
    )
    spec = read_config(str(config))
    scan = pl.LazyFrame(
        {
            "temp_qc": ["1", "4", "", "1"],
            "position_qc": ["1", "1", "1", ""],
        }
    )
    rows = input_flag_table(scan, spec.datasets[0], spec).select(
        "original_flag", "has_position_qc", "n_obs"
    )
    assert rows.rows() == [(1, False, 1), (1, True, 1), (4, True, 1), (None, True, 1)]


def test_probable_flags_are_counted_by_mode_group_and_check(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "site": {"data_dir": "out"},
                "variables": [
                    {"name": "temp", "flag": "temp_qc", "nrt_flag": "temp_nrt_flag"}
                ],
                "data_mode": {"columns": ["temp_dm"]},
                "datasets": [
                    {"id": "one", "region": "R", "product": "P", "path": "x.parquet"}
                ],
            }
        ),
        encoding="utf-8",
    )
    spec = read_config(str(config))
    scan = pl.LazyFrame(
        {
            "platform_code": ["A", "A", "A", "B", "B", "C"],
            "profile_no": [1, 1, 1, 1, 1, 1],
            "temp_qc": ["3", "3", "1", "2", "3", "3"],
            "temp_dm": ["R", "R", "R", "D", None, "R"],
            "temp_nrt_flag": [4, 1, 1, 1, 4, 4],
            "temp_qc_spike": [4, 1, 1, 1, 1, 4],
        }
    )
    # C is on land, so its 3 is left out.
    profiles = pl.DataFrame(
        {
            "platform_code": ["A", "B", "C"],
            "profile_no": [1, 1, 1],
            "land": [False, False, True],
            "temp_group": ["nrt", "delayed", "land"],
        }
    )
    rows = {
        (r["flag"], r["obs_data_mode"], r["group"], r["nrtqclib_bad"]): r
        for r in probable_flag_table(scan, profiles, spec.datasets[0], spec).iter_rows(
            named=True
        )
    }
    assert set(rows) == {
        (3, "R", "nrt", True),
        (3, "R", "nrt", False),
        (2, "D", "delayed", False),
        (3, "", "delayed", True),
    }
    assert rows[(3, "R", "nrt", True)]["n_obs"] == 1
    assert rows[(3, "R", "nrt", True)]["fail_spike"] == 1
    assert rows[(3, "", "delayed", True)]["fail_spike"] == 0


def test_items_are_attributed_over_nrt_profiles_only(analysed):
    status = table(analysed, "items_status")
    counts = dict(zip(status["status"], status["n_obs"]))
    # NRT's six observations plus FEW's three, which only the input flags.
    assert counts == {
        "nrtqclib_only": 2,
        "agree_bad": 1,
        "agree_good": 3,
        "original_only": 3,
    }
    items = {
        row["item"]: row
        for row in table(analysed, "items_by_item").iter_rows(named=True)
    }
    assert items["spike"]["n_fail"] == 3
    assert items["spike"]["n_fail_nrtqclib_only"] == 2
    assert items["spike"]["n_alone_nrtqclib_only"] == 1
    assert items["impossible_date"]["n_fail_nrtqclib_only"] == 1
    combos = table(analysed, "items_combinations")
    pairs = {
        (row["status"], row["combination"]): row["n_obs"]
        for row in combos.iter_rows(named=True)
    }
    assert pairs[("nrtqclib_only", "spike+impossible_date")] == 1
    assert pairs[("nrtqclib_only", "spike")] == 1


def test_the_reports_are_read(analysed):
    steps = table(analysed, "conversion_steps")
    # ctddump 0.38's steps: the droppres report is there.
    assert steps["step"].to_list() == ["convert", "droppres", "dedup"]
    assert steps["step_order"].to_list() == [0, 3, 5]
    assert steps["n_platforms"].to_list() == [2, 2, 2]
    assert steps["n_profiles"].to_list() == [9, 8, 6]
    modes = table(analysed, "conversion_file_data_mode")
    assert dict(zip(modes["data_mode"].fill_null(""), modes["n_files"])) == {
        "M": 1,
        "": 1,
    }
    assert table(analysed, "depth_stamp")["item"].to_list() == ["land"]
    records = table(analysed, "conversion_records").row(0, named=True)
    assert (
        records["n_checked"],
        records["n_converted"],
        records["n_merged_records"],
    ) == (
        9,
        9,
        0,
    )
    assert records["n_records"] is None
    dates = table(analysed, "conversion_dates").row(0, named=True)
    assert (dates["n_files"], dates["n_files_dated"]) == (2, 0)
    assert dates["declared_first"] is None
    extra = table(analysed, "conversion_extra_parameters")
    assert dict(zip(extra["parameter"], extra["n_files"])) == {"DOX1": 2, "CNDC": 1}
    files = table(analysed, "conversion_files")
    assert dict(zip(files["item"], files["n_with"])) == {"temp": 1}
    order = table(analysed, "conversion_pressure_order").row(0, named=True)
    assert order["dataset_id"] == "one"
    assert (order["n_profiles"], order["n_reversed"], order["n_non_monotonic"]) == (
        9,
        1,
        2,
    )
    assert "pct_bad" not in order
    assert (
        order["n_reversed_matched"],
        order["n_non_monotonic_matched"],
        order["n_merged"],
    ) == (0, 1, 0)
    assert (
        order["n_upcast_trimmed"],
        order["n_upcast_dropped"],
        order["n_upcast_only"],
        order["n_kept_whole"],
    ) == (0, 0, 0, 1)


def test_the_cube_keeps_the_stored_pressure_order(analysed):
    cube = table(analysed, "items_cube")
    orders = cube.group_by("pres_order").agg(pl.col("n_obs").sum())
    # NRT's six observations, and FEW's three, a cast kept whole.
    assert dict(zip(orders["pres_order"], orders["n_obs"])) == {
        "non_monotonic": 6,
        "kept_whole": 3,
    }
    # Summed over the order, the status counts are those of items_status.
    status = table(analysed, "items_status")
    summed = cube.group_by("status").agg(pl.col("n_obs").sum())
    assert dict(zip(summed["status"], summed["n_obs"])) == dict(
        zip(status["status"], status["n_obs"])
    )
    # Per platform, split by the order too; summed, items_status again.
    platforms = table(analysed, "items_platforms")
    assert set(platforms["pres_order"]) == {"non_monotonic", "kept_whole"}
    for row in status.iter_rows(named=True):
        mine = platforms.filter(pl.col("variable") == row["variable"])
        assert mine[f"n_{row['status']}"].sum() == row["n_obs"]
    assert {"n_agree_bad_set_aside", "n_nrtqclib_only_set_aside"} <= set(
        platforms.columns
    )
    meta = json.loads((analysed / "meta.json").read_text(encoding="utf-8"))
    assert meta["rules"]["set_aside"] == SET_ASIDE_ITEMS
    assert meta["rules"]["pres_order"]["orders"] == [
        "monotonic",
        "reversed",
        "non_monotonic",
        "merged",
        "upcast_trimmed",
        "upcast_dropped",
        "upcast_dropped_unsorted",
        "split_by_mark",
        "split_by_mark_unsorted",
        "upcast_only",
        "kept_whole",
        "cast_mixed",
        "upcast_apart",
    ]
    assert meta["rules"]["pres_order"]["unsorted_orders"] == {
        "split_records": "upcast_dropped_unsorted",
        "split_by_mark": "split_by_mark_unsorted",
    }
    assert meta["rules"]["pres_order"]["cast_orders"]["kept_whole"] == "kept_whole"
    assert "upcast_dropped_unsorted" in meta["rules"]["pres_order"]["cast_order_values"]
    assert meta["rules"]["pres_order"]["case_labels"]["split_records"] == (
        "Down and up records, upcast dropped"
    )
    # ctddump 0.38 to 0.40: no markpass summary, so markpres's own value.
    assert meta["rules"]["pres_order"]["upcast_settings"]["one"] == {
        "upcast": "drop",
        "markpres_upcast": "drop",
        "min_upcast_levels": 5.0,
        "min_upcast_rise": 0.5,
        "min_upcast_dbar": 5.0,
    }


def test_the_upcast_reports_are_read(analysed):
    casts = table(analysed, "upcast_casts")
    assert casts["case"].to_list() == [
        "one_record",
        "split_records",
        "split_by_mark",
        "up_only",
        "kept_whole",
    ]
    by_case = {row["case"]: row for row in casts.iter_rows(named=True)}
    assert all(row["n_tested_mixed"] == 0 for row in by_case.values())
    # In the cleaned data: GONE's cast, which dedup dropped, and FEW's, tested.
    assert (by_case["one_record"]["n_casts"], by_case["one_record"]["n_tested"]) == (
        1,
        0,
    )
    assert by_case["one_record"]["n_levels_dropped"] == 2
    assert (by_case["kept_whole"]["n_casts"], by_case["kept_whole"]["n_tested"]) == (
        1,
        1,
    )
    assert by_case["kept_whole"]["n_obs_tested"] == 3
    # Over whole files, two more casts.
    assert by_case["one_record"]["n_files_casts"] == 2
    assert by_case["split_records"]["n_files_casts"] == 1
    assert by_case["split_records"]["n_files_levels_dropped"] == 7
    # X's downcast kept is in the pressure order list; no split cast is in
    # the region. The count is for split casts only.
    assert by_case["split_records"]["n_files_kept_unsorted"] == 1
    assert by_case["split_records"]["n_kept_unsorted"] == 0
    assert by_case["split_records"]["n_tested_kept_unsorted"] == 0
    assert by_case["one_record"]["n_kept_unsorted"] is None
    assert by_case["one_record"]["n_files_kept_unsorted"] is None
    assert by_case["kept_whole"]["n_tested_kept_unsorted"] is None
    settings = table(analysed, "upcast_settings")
    assert settings["changed"].to_list() == ["default", "levels"]
    assert settings["n_one_record"].to_list() == [2, 3]
    platforms = table(analysed, "upcast_platforms")
    assert platforms["platform_code"].to_list() == ["GONE", "FEW"]
    # Neither has a split cast.
    assert platforms["n_kept_unsorted"].null_count() == 2
    # Every profile tested, CORA and delayed mode too, per order.
    orders = table(analysed, "pres_order_profiles")
    assert dict(zip(orders["pres_order"], orders["n_profiles"])) == {
        "monotonic": 4,
        "non_monotonic": 1,
        "kept_whole": 1,
    }
    assert orders["n_obs"].sum() == sum(len(obs) for _, obs in CASES.values())


def test_the_direction_marks_are_read(analysed):
    marks = table(analysed, "direction_marks")
    rows = {
        (r["platform_code"], r["direction"], r["stored"], r["class"]): r["n_records"]
        for r in marks.iter_rows(named=True)
    }
    assert rows == {
        ("NRT", "none", "down", "down"): 5,
        ("X", "A", "down", "down"): 2,
        ("X", "A", "up", "up"): 3,
        ("X", "D", "down", "down"): 4,
        ("X", "fill", "down", "down"): 1,
    }
    # Platforms in order, then A, D, U, fill, none, then stored down before up.
    assert marks["platform_code"].to_list() == ["NRT", "X", "X", "X", "X"]
    assert marks["stored"].to_list()[1:3] == ["down", "up"]
    assert set(marks["dataset_id"]) == {"one"}


def test_the_pressure_order_list_is_counted_by_direction_mark(analysed):
    order = table(analysed, "pres_order_direction")
    # Every mark and stored order, zeros included.
    assert order.height == 5 * 4
    rows = {
        (r["direction"], r["stored"]): (r["n_reversed"], r["n_non_monotonic"])
        for r in order.iter_rows(named=True)
        if r["n_reversed"] or r["n_non_monotonic"]
    }
    # An empty mark is none, as in direction_marks.
    assert rows == {
        ("A", "up"): (1, 0),
        ("D", "down"): (0, 1),
        ("none", "down"): (0, 1),
        ("none", "up"): (0, 1),
    }
    # The totals are the list's, which checkpres's summary counts.
    assert (order["n_reversed"].sum(), order["n_non_monotonic"].sum()) == (1, 3)


def test_the_files_with_and_without_a_direction_variable_are_counted(analysed):
    files = table(analysed, "direction_files").row(0, named=True)
    assert (files["n_files"], files["n_files_with"], files["n_files_without"]) == (
        2,
        1,
        1,
    )
    assert (files["n_records"], files["n_fill"], files["n_none"]) == (15, 1, 5)


def test_a_split_cast_is_unsorted_when_a_kept_record_is_listed(tmp_path):
    order = tmp_path / "order.tsv"
    order.write_text(
        "filename\tplatform_code\tprofile_no\tkind\tmax_decrease\n"
        "F\tA\t5\tnon_monotonic\t0.2\n"
        # The upcast record dropped is listed too; it does not count.
        "F\tB\t8\treversed\t40\n"
        "F\tC\t1\tnon_monotonic\t3\n"
        # A D record told apart by the mark, stored out of order itself.
        "F\tD\t2\tnon_monotonic\t1.5\n",
        encoding="utf-8",
    )
    casts = pl.DataFrame(
        {
            "filename": ["F", "F", "F", "F", "F"],
            "platform_code": ["A", "B", "C", "D", "E"],
            "profile_no": ["4,5,6", "7, 8", "1", "1,2", "1,2"],
            "profile_no_dropped": ["6", "8", None, "1", "1"],
            "case": [
                "split_records",
                "split_records",
                "one_record",
                "split_by_mark",
                "split_by_mark",
            ],
        }
    )
    kept = _with_kept_order(casts, str(order))
    assert kept["kept_unsorted"].to_list() == [True, False, None, True, False]
    assert kept["kept_max_decrease"].to_list() == [0.2, None, None, 1.5, None]
    # Without a list nothing can be told.
    unknown = _with_kept_order(casts, str(tmp_path / "missing.tsv"))
    assert unknown["kept_unsorted"].null_count() == 5


def test_a_split_cast_with_an_unsorted_downcast_is_filed_apart():
    profiles = pl.DataFrame(
        {
            "platform_code": ["A", "B"],
            "profile_no": [1, 1],
            "filename": ["F", "F"],
            "profile_time": [10.5, 10.5],
            "profile_timestamp": ["2000-01-01 12:00:00"] * 2,
            "longitude": [5.0, 6.0],
            "latitude": [60.0, 60.0],
            "n_obs": [10, 10],
        }
    )
    casts = _casts(
        [
            ("A", "2000-01-01 12:00:00", 5.0, 60.0, "split_records"),
            ("B", "2000-01-01 12:00:00", 6.0, 60.0, "split_records"),
        ]
    ).with_columns(pl.Series("kept_unsorted", [True, False]))
    orders, counts = pressure_orders(profiles, None, casts)
    assert orders["pres_order"].to_list() == [
        "upcast_dropped_unsorted",
        "upcast_dropped",
    ]
    assert counts["upcast_dropped_unsorted"] == 1 and counts["upcast_dropped"] == 1
    # The same for a cast told apart by the direction mark.
    marked = casts.with_columns(pl.lit("split_by_mark").alias("case"))
    orders, counts = pressure_orders(profiles, None, marked)
    assert orders["pres_order"].to_list() == [
        "split_by_mark_unsorted",
        "split_by_mark",
    ]
    assert counts["split_by_mark_unsorted"] == 1 and counts["split_by_mark"] == 1


def test_before_ctddump_0_38_the_steps_keep_their_old_order(tmp_path):
    assert ctddump_steps(str(tmp_path)) == CTDDUMP_STEPS_BEFORE_0_38
    assert [s["key"] for s in CTDDUMP_STEPS_BEFORE_0_38] == [
        "convert",
        "dropqc",
        "dropna",
        "filter",
        "dedup",
    ]
    (tmp_path / "clean" / "droppres").mkdir(parents=True)
    assert [s["key"] for s in ctddump_steps(str(tmp_path))] == [
        "convert",
        "dropqc",
        "filter",
        "droppres",
        "dropna",
        "dedup",
    ]


def _casts(rows):
    return pl.DataFrame(
        rows,
        schema={
            "platform_code": pl.Utf8,
            "profile_timestamp": pl.Utf8,
            "longitude": pl.Float64,
            "latitude": pl.Float64,
            "case": pl.Utf8,
        },
        orient="row",
    )


def test_a_full_cast_takes_precedence_over_the_pressure_order_list():
    profiles = pl.DataFrame(
        {
            "platform_code": ["A", "A", "B", "C"],
            "profile_no": [1, 2, 1, 1],
            "filename": ["F", "F", "G", "G"],
            "profile_time": [10.5, 11.0, 10.5, 12.0],
            "profile_timestamp": [
                "2000-01-01 12:00:00",
                "2000-01-02 00:00:00",
                "2000-01-01 12:00:00",
                "2000-01-03 00:00:00",
            ],
            "longitude": [5.0, 5.0, 5.0, 5.0],
            "latitude": [60.0] * 4,
            "n_obs": [10, 10, 10, 10],
        }
    )
    listed = _listed(
        [
            # A 1: a full cast in one record, listed as non-monotonic.
            ("F", "A", 10.5, 5.0, 60.0, "non_monotonic", 14),
            # B 1: listed, and no cast.
            ("G", "B", 10.5, 5.0, 60.0, "reversed", 10),
        ]
    )
    casts = _casts(
        [
            ("A", "2000-01-01 12:00:00", 5.00002, 60.0, "one_record"),
            ("C", "2000-01-03 00:00:00", 5.0, 60.0, "up_only"),
            # Dropped by dedup: matches nothing.
            ("C", "2000-01-04 00:00:00", 5.0, 60.0, "split_records"),
        ]
    )
    orders, counts = pressure_orders(profiles, listed, casts)
    by_key = {
        (r["platform_code"], r["profile_no"]): r["pres_order"]
        for r in orders.iter_rows(named=True)
    }
    assert by_key == {
        ("A", 1): "upcast_trimmed",
        ("A", 2): "monotonic",
        ("B", 1): "reversed",
        ("C", 1): "upcast_only",
    }
    assert counts["non_monotonic"] == 1 and counts["upcast_trimmed"] == 1
    assert counts["upcast_dropped"] == 0 and counts["upcast_only"] == 1

    # Casts alone, without a pressure order list.
    alone, _ = pressure_orders(profiles, None, casts)
    assert alone["pres_order"].to_list() == [
        "upcast_trimmed",
        "monotonic",
        "monotonic",
        "upcast_only",
    ]

    # Two casts on one profile are refused.
    twice = _casts(
        [
            ("A", "2000-01-01 12:00:00", 5.0, 60.0, "one_record"),
            ("A", "2000-01-01 12:00:00", 5.0, 60.0, "up_only"),
        ]
    )
    with pytest.raises(ValueError, match="one to one"):
        pressure_orders(profiles, None, twice)


def _listed(rows):
    return pl.DataFrame(
        rows,
        schema={
            "filename": pl.Utf8,
            "platform_code": pl.Utf8,
            "profile_time": pl.Float64,
            "longitude": pl.Float64,
            "latitude": pl.Float64,
            "kind": pl.Utf8,
            "n_obs": pl.Int64,
        },
        orient="row",
    )


def test_a_listed_profile_is_told_by_its_file_time_and_position():
    profiles = pl.DataFrame(
        {
            "platform_code": ["A", "A", "A", "B", "C", "D"],
            "profile_no": [1, 2, 3, 1, 1, 1],
            "filename": ["F", "F", "F", "G", "G", "G"],
            "profile_time": [10.5, 10.5, 11.0, 10.5, 12.0, 13.0],
            # Profiles 1 and 2 share a file, platform and time, and only
            # their positions tell them apart.
            "longitude": [5.0, 6.0, 5.0, 5.0, 5.0, 5.0],
            "latitude": [60.0] * 6,
            "n_obs": [10, 10, 10, 10, 30, 25],
        }
    )
    listed = _listed(
        [
            ("F", "A", 10.5, 6.00005, 60.0, "reversed", 10),
            ("G", "B", 10.5, 5.0, 60.0, "non_monotonic", 10),
            # Another file: dropped by a later step, matches nothing.
            ("H", "B", 10.5, 5.0, 60.0, "non_monotonic", 10),
            # C: a downcast and an upcast stored as two profiles, merged.
            ("G", "C", 12.0, 5.0, 60.0, "non_monotonic", 10),
            ("G", "C", 12.0, 5.0, 60.0, "reversed", 20),
            # D: one listed profile, merged with one the list does not hold.
            ("G", "D", 13.0, 5.0, 60.0, "reversed", 20),
        ]
    )
    orders, counts = pressure_orders(profiles, listed)
    by_key = {
        (r["platform_code"], r["profile_no"]): r["pres_order"]
        for r in orders.iter_rows(named=True)
    }
    assert by_key == {
        ("A", 1): "monotonic",
        ("A", 2): "reversed",
        ("A", 3): "monotonic",
        ("B", 1): "non_monotonic",
        ("C", 1): "merged",
        ("D", 1): "merged",
    }
    assert counts == {
        "reversed": 3,
        "non_monotonic": 2,
        "merged": 2,
        "upcast_trimmed": 0,
        "upcast_dropped": 0,
        "upcast_dropped_unsorted": 0,
        "split_by_mark": 0,
        "split_by_mark_unsorted": 0,
        "upcast_only": 0,
        "kept_whole": 0,
        "cast_mixed": 0,
        "upcast_apart": 0,
    }

    unlisted, none = pressure_orders(profiles, None)
    assert unlisted["pres_order"].null_count() == 6 and none == {}

    # A position that cannot tell two profiles apart is refused.
    same = profiles.with_columns(pl.lit(5.0).alias("longitude"))
    with pytest.raises(ValueError, match="more than one"):
        pressure_orders(same, _listed([("F", "A", 10.5, 5.0, 60.0, "reversed", 10)]))
    with pytest.raises(ValueError, match="kinds"):
        pressure_orders(profiles, _listed([("F", "A", 10.5, 5.0, 60.0, "odd", 1)]))


def test_an_upcast_kept_apart_leaves_both_lists_to_its_downcast():
    """ctddump 0.41 keeps the upcast of a full cast as a profile of its own,
    with its downcast's file, time and position: the cast and the order
    lists match the downcast, the upcast is filed apart, and a cast of
    upcast records only matches its up profile."""
    profiles = pl.DataFrame(
        {
            "platform_code": ["A", "A", "B"],
            "profile_no": [1, 2, 1],
            "cast_pass": ["down", "up", "up"],
            "filename": ["F", "F", "G"],
            "profile_time": [10.5, 10.5, 12.0],
            "profile_timestamp": [
                "2000-01-01 12:00:00",
                "2000-01-01 12:00:00",
                "2000-01-03 00:00:00",
            ],
            "longitude": [5.0, 5.0, 5.0],
            "latitude": [60.0] * 3,
            "n_obs": [10, 8, 10],
        }
    )
    listed = _listed([("F", "A", 10.5, 5.0, 60.0, "non_monotonic", 18)])
    casts = _casts(
        [
            ("A", "2000-01-01 12:00:00", 5.0, 60.0, "one_record"),
            ("B", "2000-01-03 00:00:00", 5.0, 60.0, "up_only"),
        ]
    )
    orders, counts = pressure_orders(profiles, listed, casts)
    by_key = {
        (r["platform_code"], r["profile_no"]): r["pres_order"]
        for r in orders.iter_rows(named=True)
    }
    assert by_key == {
        ("A", 1): "upcast_trimmed",
        ("A", 2): "upcast_apart",
        ("B", 1): "upcast_only",
    }
    assert counts["non_monotonic"] == 1
    assert counts["upcast_apart"] == 1
    # A cast ctddump left whole, marked mixed, was not cut: filed apart
    # from the downcasts, its case kept.
    whole = profiles.filter(pl.col("profile_no") != 2).with_columns(
        pl.Series("cast_pass", ["mixed", "up"])
    )
    orders, counts = pressure_orders(whole, listed, casts)
    assert orders["pres_order"].to_list() == ["cast_mixed", "upcast_only"]
    assert orders["cast_case"].to_list() == ["one_record", "up_only"]
    assert counts["cast_mixed"] == 1 and counts["upcast_trimmed"] == 0
    # Without the cast list, the order list alone files the downcast.
    alone, _ = pressure_orders(profiles, listed)
    assert alone.filter(pl.col("profile_no") == 1)["pres_order"].to_list() == [
        "non_monotonic",
        "upcast_apart",
    ]


def test_duplicates_are_split_within_and_across_platforms(analysed):
    kinds = table(analysed, "conversion_dup_kinds")
    by_kind = {row["kind"]: row for row in kinds.iter_rows(named=True)}
    assert by_kind["within"]["n_groups"] == 1
    assert by_kind["within"]["n_profiles"] == 3
    assert by_kind["within"]["n_removed"] == 2
    assert by_kind["across"]["n_removed"] == 1
    assert by_kind["both"]["n_removed"] == 2
    assert kinds["kind"].to_list() == ["within", "across", "both"]
    sets = table(analysed, "conversion_dup_platforms")
    assert sorted(sets["platforms"].to_list()) == ["A + B", "A + C"]
    sizes = table(analysed, "conversion_dup_sizes")
    assert dict(zip(sizes["kind"] + sizes["size_label"], sizes["n_groups"])) == {
        "within3": 1,
        "across2": 1,
        "both3": 1,
    }


def test_the_step_check_reports_a_difference():
    steps = pl.DataFrame(
        {
            "dataset_id": ["a", "a"],
            "step_order": [0, 1],
            "n_profiles": [5, 3],
            "n_obs": [9, 6],
        }
    )
    same = pl.DataFrame({"dataset_id": ["a"] * 3, "n_obs": [2, 2, 2]})
    assert check_conversion_steps(steps, same) == []
    fewer = same.head(2)
    assert "holds 2" in check_conversion_steps(steps, fewer)[0]
    # A linked profile left out of the comparison is still in the output.
    linked = pl.DataFrame(
        {"dataset_id": ["a"], "n_left_out": [1], "n_obs_left_out": [2]}
    )
    assert check_conversion_steps(steps, fewer, linked) == []


def test_overlap_matches_with_and_without_the_platform(tmp_path):
    when = [datetime(2020, 1, 1, 6), datetime(2020, 1, 1, 18), datetime(2020, 1, 2)]
    profiles = pl.DataFrame(
        {
            "dataset_id": ["a", "a", "a", "b", "b"],
            "platform_code": ["P", "Q", "R", "P", "X"],
            "profile_no": [1, 1, 1, 1, 1],
            "profile_timestamp": when + [when[0], when[1]],
            "longitude": [1.0, 2.0, 3.0, 1.0004, 2.0],
            "latitude": [50.0, 50.0, 50.0, 50.0, 50.0],
        }
    )
    config = _two_dataset_config(tmp_path)
    overlap = overlap_table(profiles, config)
    row = overlap.filter(pl.col("dataset_id") == "a").row(0, named=True)
    assert row["compared_id"] == "b"
    assert row["n_profiles"] == 3
    assert row["n_matched_same_platform"] == 1
    assert row["n_matched_any_platform"] == 2


def test_a_pair_either_side_of_a_rounding_boundary_still_matches(tmp_path):
    """Rounded to 3 decimals these would be 2.001 and 2.000, and miss."""
    when = datetime(2020, 1, 1, 6)
    profiles = pl.DataFrame(
        {
            "dataset_id": ["a", "b"],
            "platform_code": ["P", "P"],
            "profile_no": [1, 7],
            "profile_timestamp": [when, when],
            "longitude": [2.0005, 2.00049],
            "latitude": [50.0, 50.0],
        }
    )
    overlap = overlap_table(profiles, _two_dataset_config(tmp_path))
    assert overlap["n_matched_same_platform"].to_list() == [1, 1]


def test_matched_profiles_are_compared_with_the_delayed_product(tmp_path):
    when = datetime(2020, 1, 1, 6)
    profiles = pl.DataFrame(
        {
            "dataset_id": ["a", "a", "a", "b", "b", "b"],
            "platform_code": ["P", "P", "Q", "P", "P", "Q"],
            "profile_no": [1, 2, 1, 1, 2, 1],
            "profile_timestamp": [when, when.replace(day=2), when] * 2,
            "longitude": [1.0, 1.0, 5.0, 1.0, 1.0, 5.0],
            "latitude": [50.0] * 6,
            "n_obs": [10, 11, 20, 10, 10, 25],
        }
    )
    tables = match_tables(profiles, _two_dataset_config(tmp_path, delayed="b"))
    summary = tables["conversion_match"].row(0, named=True)
    assert (summary["dataset_id"], summary["compared_id"]) == ("a", "b")
    assert summary["n_matched"] == 3
    assert summary["n_same_obs"] == 1
    assert summary["n_more_in_dataset"] == 1
    assert summary["n_more_in_compared"] == 1
    assert summary["coverage"] == "same_platform"


def test_each_nrt_profile_is_filed_by_whether_the_delayed_product_has_it(tmp_path):
    when = datetime(2020, 1, 1, 6)
    later = datetime(2021, 6, 1, 6)
    rows = [
        # dataset, platform, profile, time, longitude
        ("a", "P", 1, when, 1.0),  # same platform, date and place
        ("a", "P", 2, when, 2.0),  # under another code in b
        ("a", "P", 3, when, 3.0),  # 0.005 degrees off: nearby
        ("a", "P", 4, when, 4.0),  # P is in b, this cast is not
        ("a", "Z", 1, when, 5.0),  # Z is not in b at all
        ("a", "P", 5, later, 1.0),  # after b's last profile
        ("b", "P", 1, when, 1.0),
        ("b", "Q", 1, when, 2.0),
        ("b", "P", 3, when, 3.005),
        ("b", "P", 9, datetime(2019, 1, 1), 9.0),
    ]
    profiles = pl.DataFrame(
        rows,
        schema=[
            "dataset_id",
            "platform_code",
            "profile_no",
            "profile_timestamp",
            "longitude",
        ],
        orient="row",
    ).with_columns(pl.lit(50.0).alias("latitude"), pl.lit(10).alias("n_obs"))
    tables = match_tables(profiles, _two_dataset_config(tmp_path, delayed="b"))
    row = tables["conversion_coverage"].row(0, named=True)
    assert row["n_profiles"] == 6
    assert {name: row[f"n_{name}"] for name in COVERAGE_CLASSES} == {
        "same_platform": 1,
        "other_platform": 1,
        "nearby": 1,
        "platform_only": 1,
        "no_platform": 1,
        "outside_period": 1,
    }
    assert str(row["period_end"]) == "2020-01-01"
    summary = tables["conversion_match"]
    assert dict(zip(summary["coverage"], summary["n_matched"])) == {
        "same_platform": 1,
        "other_platform": 1,
    }
    years = tables["conversion_coverage_years"]
    assert years.filter(pl.col("year") == 2021)["coverage"].to_list() == [
        "outside_period"
    ]


def test_land_profiles_are_filed_by_their_likely_cause():
    rows = [
        # longitude, latitude, elevation (m), distance to the coast (km)
        (10.0, 57.0, 40.0, 12.0),  # whole degrees, whatever else holds
        (10.2, 57.3, 3.0, 0.4),  # low and close: the shore
        (10.2, 57.4, 0.0, 6.0),  # low but far from the coast
        (10.2, 57.5, 6.0, 0.2),  # higher than the shore allows
        (10.2, 57.5, 6.0, 0.2),  # the same position again
    ]
    on_land = pl.DataFrame(
        rows,
        schema=["longitude", "latitude", "elevation", "dist_to_coast"],
        orient="row",
    ).with_columns(
        pl.lit("a").alias("dataset_id"),
        pl.lit("R").alias("region"),
        pl.lit("P").alias("product"),
        pl.lit("A").alias("label"),
    )
    causes = land_causes(on_land)
    assert causes["cause"].to_list() == ["whole_degrees", "shore", "low_far", "inland"]
    assert causes["n_profiles"].to_list() == [1, 1, 1, 2]
    assert causes["n_positions"].to_list() == [1, 1, 1, 1]


def test_each_variable_is_estimated_on_its_own(tmp_path):
    """Salinity reworked, temperature not: out of the salinity comparison only."""
    path = tmp_path / "c.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "variables": [
                    {"name": n, "flag": f"{n}_qc", "nrt_flag": f"{n}_nrt"}
                    for n in ("temp", "psal")
                ],
                "data_mode": {"columns": ["temp_dm"]},
                "datasets": [{"id": "a", "region": "R", "product": "P", "path": "a"}],
                "analyses": {"out_dir": "out"},
            }
        ),
        encoding="utf-8",
    )
    config = read_config(str(path))
    profiles = pl.DataFrame(
        {
            "dataset_id": ["a", "a", "a"],
            "platform_code": ["SAL", "BOTH", "DM"],
            "profile_no": [1, 1, 1],
            "elevation": [-50.0] * 3,
            "data_mode": ["nrt", "nrt", "delayed"],
            "temp_n_usable": [10, 10, 10],
            "temp_n_original_only": [0, 9, 9],
            "psal_n_usable": [10, 10, 10],
            "psal_n_original_only": [9, 9, 9],
        }
    )
    groups = {
        row["platform_code"]: (row["temp_group"], row["psal_group"])
        for row in classify(profiles, config, config.analyses).iter_rows(named=True)
    }
    assert groups == {
        "SAL": ("nrt", "estimated_delayed"),
        "BOTH": ("estimated_delayed", "estimated_delayed"),
        "DM": ("delayed", "delayed"),
    }

    # ctddump's pass marks come after land and before the data mode, and a
    # profile in a pass group is not estimated.
    marked = profiles.with_columns(
        pl.Series("cast_pass", ["mixed", "up", "down"]),
        pl.Series("elevation", [-50.0, 3.0, -50.0]),
    )
    rows = {
        row["platform_code"]: row
        for row in classify(marked, config, config.analyses).iter_rows(named=True)
    }
    assert (rows["SAL"]["temp_group"], rows["SAL"]["psal_group"]) == ("mixed", "mixed")
    assert not rows["SAL"]["psal_estimated"]
    assert rows["BOTH"]["temp_group"] == "land"
    assert rows["DM"]["temp_group"] == "delayed"
    assert [g["key"] for g in ANALYSIS_GROUPS][:3] == ["land", "mixed", "up"]

    # The share histogram and thresholds count only the profiles filed by
    # data mode: the merged passes (SAL) and the upcast are left out, so the
    # NRT profiles at 0.6 or more are the estimated_delayed group.
    upcast = profiles.filter(pl.col("platform_code") == "BOTH").with_columns(
        pl.lit("UP").alias("platform_code")
    )
    counted = (
        pl.concat([profiles, upcast])
        .with_columns(
            pl.Series("cast_pass", ["mixed", "down", "down", "up"]),
            pl.lit(10).alias("n_obs"),
            pl.lit("R").alias("region"),
            pl.lit("P").alias("product"),
            pl.lit("A").alias("label"),
            *[
                pl.lit(0).alias(f"{v}_n_{key}")
                for v in ("temp", "psal")
                for key in [st["key"] for st in STATUSES] + ["flag2", "flag3"]
                if key != "original_only"
            ],
        )
        .pipe(classify, config, config.analyses)
    )
    tables = data_mode_tables(counted, config, config.analyses)
    for variable in ("temp", "psal"):
        hist = tables["dm_share_hist"].filter(
            (pl.col("variable") == variable)
            & (pl.col("data_mode") == "nrt")
            & (pl.col("bin_lo") >= 0.6)
        )
        groups = tables["dm_groups"].filter(
            (pl.col("variable") == variable) & (pl.col("group") == "estimated_delayed")
        )
        assert hist["n_profiles"].sum() == groups["n_profiles"].sum() == 1
    threshold = tables["dm_threshold"].filter(
        (pl.col("variable") == "psal")
        & (pl.col("data_mode") == "nrt")
        & (pl.col("threshold") == 0.6)
    )
    assert threshold["n_profiles"].sum() == 1


def test_paired_casts_are_compared_level_by_level_with_cora(tmp_path):
    """
    Five casts of platform P and one of Q, which CORA holds as X: only the
    pairs with the same levels, at the same pressures, of an NRT profile are
    counted, each level with its four flags.
    """
    when = datetime(2020, 1, 1, 6)
    # platform, cora platform, longitude, group, NRT pressures, CORA
    # pressures, (input, nrtqclib, cora, cora nrtqclib) flags per level.
    casts = [
        (
            "P",
            "P",
            1.0,
            "nrt",
            [5, 20, 60],
            [5, 20, 60],
            [(1, 1, 1, 1), (4, 1, 4, 4), (1, 4, 1, 4)],
        ),
        (
            "P",
            "P",
            2.0,
            "nrt",
            [5, 20, 60],
            [5.05, 20, 60],
            [(1, 1, 1, 1), (1, 1, 4, 1), (1, 1, 1, 1)],
        ),
        ("P", "P", 3.0, "nrt", [5, 20, 60], [5, 25, 60], [(1, 1, 1, 1)] * 3),
        ("P", "P", 4.0, "nrt", [5, 20, 60], [5, 20], [(1, 1, 1, 1)] * 3),
        ("P", "P", 5.0, "delayed", [5, 20, 60], [5, 20, 60], [(1, 1, 1, 1)] * 3),
        ("Q", "X", 6.0, "nrt", [5, 20], [5, 20], [(3, 4, 4, 4)] * 2),
    ]
    rows = {"a": [], "b": []}
    profiles = []
    for number, (code, code_c, lon, group, pres, pres_c, flags) in enumerate(casts, 1):
        for name, platform, levels in (("a", code, pres), ("b", code_c, pres_c)):
            for level, value in enumerate(levels, 1):
                flag = flags[level - 1]
                t_qc, t_nrt = (flag[0], flag[1]) if name == "a" else (flag[2], flag[3])
                # nrtqclib's checks: cast 1's bad third level fails density
                # inversion alone; Q fails it with the spike test; cast 2's
                # top level fails it but is not flagged bad.
                alone = number == 1 and level == 3
                rows[name].append(
                    {
                        "platform_code": platform,
                        "profile_no": number,
                        "observation_no": level,
                        "pres": float(value),
                        "t_qc": t_qc,
                        "t_nrt": t_nrt,
                        "t_qc_density_inversion": (
                            4
                            if alone or code == "Q" or (number, level) == (2, 1)
                            else 1
                        ),
                        "t_qc_spike": 4 if code == "Q" else 1,
                        "bathymetry": -100.0,
                    }
                )
            profiles.append(
                {
                    "dataset_id": name,
                    "platform_code": platform,
                    "profile_no": number,
                    "profile_timestamp": when,
                    "longitude": lon,
                    "latitude": 50.0,
                    "n_obs": len(levels),
                    "t_group": group if name == "a" else "delayed",
                }
            )
    for name, frame in rows.items():
        pl.DataFrame(frame).write_parquet(tmp_path / name)
    config = _two_dataset_config(tmp_path, delayed="b")
    profiles = pl.DataFrame(profiles)
    comparisons = delayed_comparisons(profiles, config)
    tables = cora_tables(comparisons, profiles, config, config.analyses)

    pairs = {r["coverage"]: r for r in tables["cora_pairs"].iter_rows(named=True)}
    counts = ["n_pairs", "n_same_obs", "n_nrt", "n_aligned", "n_pres_exact", "n_obs"]
    assert [pairs["same_platform"][c] for c in counts] == [5, 4, 3, 2, 1, 6]
    assert [pairs["other_platform"][c] for c in counts] == [1, 1, 1, 1, 1, 2]

    flags = tables["cora_flags"]
    four = ["original_flag", "nrtqclib_flag", "cora_flag", "cora_nrtqclib_flag"]
    same = flags.filter(pl.col("coverage") == "same_platform")
    combos = same.group_by(four).agg(pl.col("n_obs").sum())
    assert dict(zip(combos.select(four).rows(), combos["n_obs"])) == {
        (1, 1, 1, 1): 3,
        (4, 1, 4, 4): 1,
        (1, 4, 1, 4): 1,
        (1, 1, 4, 1): 1,
    }
    assert same.group_by("pres_label").agg(pl.col("n_obs").sum()).sort(
        "pres_label"
    ).rows() == [("10-50", 2), ("50-100", 2), ("< 10", 2)]
    # Set aside: only the level whose sole failing check is density
    # inversion, nrtqclib flagging it bad.
    aside = flags.filter(pl.col("nrtqclib_three_only"))
    assert aside.select("coverage", *four, "n_obs").rows() == [
        ("same_platform", 1, 4, 1, 4, 1)
    ]
    other = flags.filter(pl.col("coverage") == "other_platform")
    assert other.select(four).unique().rows() == [(3, 4, 4, 4)]
    assert other["compared_id"].unique().to_list() == ["b"]

    # Per NRT platform: P under its own code, Q under another; summed over
    # the platforms, the tables above.
    by_platform = {
        (r["platform_code"], r["coverage"]): [r[c] for c in counts]
        for r in tables["cora_pairs_platforms"].iter_rows(named=True)
    }
    assert by_platform == {
        ("P", "same_platform"): [5, 4, 3, 2, 1, 6],
        ("Q", "other_platform"): [1, 1, 1, 1, 1, 2],
    }
    flag_platforms = tables["cora_flags_platforms"]
    assert "pres_band" not in flag_platforms.columns
    five = [*four, "nrtqclib_three_only"]
    assert _summed(flag_platforms, ["coverage", *five]).equals(
        _summed(flags, ["coverage", *five])
    )
    assert flag_platforms.filter(pl.col("platform_code") == "Q")["n_obs"].sum() == 2


def _two_dataset_config(tmp_path, delayed=None):
    path = tmp_path / "c.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "variables": [{"name": "t", "flag": "t_qc", "nrt_flag": "t_nrt"}],
                "data_mode": {"columns": ["t_dm"]},
                "datasets": [
                    {
                        "id": name,
                        "region": "R",
                        "product": f"P{number}",
                        "path": name,
                        **({"data_mode": "delayed"} if name == delayed else {}),
                    }
                    for number, name in enumerate(["a", "b"], 1)
                ],
                "analyses": {"out_dir": "out"},
            }
        ),
        encoding="utf-8",
    )
    return read_config(str(path))


def test_meta_records_the_provenance_with_the_config_checksum(analysed):
    meta = json.loads((analysed / "meta.json").read_text(encoding="utf-8"))
    assert meta["provenance"]["tools"] == [{"name": "nrtqclib", "version": "0.1.7"}]
    assert meta["provenance"]["nrtqclib_config"] == {
        "file": "nrt_qc_config.yaml",
        "sha256": hashlib.sha256(b"qc: {}\n").hexdigest(),
    }
    assert meta["provenance"]["products"] == []
    # The batch configuration defines no sets, and no region is configured.
    assert meta["nrtqc_parameters"] == {
        "nrtqclib": {"qc_item_sets": {}, "datasets": {}}
    }


def _copies(platforms, numbers, when, lon=10.0, lat=55.0):
    """Profiles ready to match, all at one time and position."""
    n = len(numbers)
    return pl.DataFrame(
        {
            "platform_code": platforms
            if isinstance(platforms, list)
            else [platforms] * n,
            "profile_no": numbers,
            "profile_timestamp": [when] * n,
            "_lon": [lon] * n,
            "_lat": [lat] * n,
            "_date": [when.date()] * n,
        }
    )


@pytest.mark.parametrize("same_platform", [True, False])
def test_copies_of_a_cast_pair_the_same_way_every_time(same_platform):
    """Copies tie on time and position; the keys decide, not the row order."""
    when = datetime(2020, 5, 1, 12, 0)
    mine = _copies("A", [3, 1, 2], when)
    theirs = _copies(["A", "A", "A", "A"], [7, 5, 8, 6], when)
    pairs = set()
    for seed in range(20):
        out = match_profiles(
            mine.sample(fraction=1.0, shuffle=True, seed=seed),
            theirs.sample(fraction=1.0, shuffle=True, seed=seed + 100),
            same_platform=same_platform,
        )
        pairs.add(tuple(sorted(zip(out["profile_no"], out["profile_no_c"]))))
    assert pairs == {((1, 5), (2, 6), (3, 7))}


def test_coverage_is_the_first_and_last_profile_date():
    profiles = pl.DataFrame(
        {
            "dataset_id": ["a", "a", "b"],
            "profile_timestamp": [
                datetime(2020, 1, 2, 23, 0),
                datetime(2026, 6, 30, 20, 0),
                None,
            ],
        }
    )
    assert profile_coverage(profiles) == {
        "a": {"first_profile": "2020-01-02", "last_profile": "2026-06-30"}
    }
    assert profile_coverage(profiles.drop("profile_timestamp")) == {}


def test_meta_lists_the_tables_and_rules(analysed):
    meta = json.loads((analysed / "meta.json").read_text(encoding="utf-8"))
    written = sorted(name[:-4] for name in os.listdir(analysed / "tables"))
    assert meta["tables"] == written
    assert meta["rules"]["estimated_delayed"]["min_share"] == 0.6
    assert [g["key"] for g in meta["groups"]][0] == "land"
    assert meta["rules"]["classes"]["thresholds"]["most"] == 0.5


def test_the_classes_are_read_from_the_build(analysed):
    classes = table(analysed, "classes")
    assert classes.height
    for (dataset, side), group in classes.group_by("dataset_id", "side"):
        assert group["share_levels"].sum() == pytest.approx(1.0, abs=1e-3)
    assert set(classes["side"]) <= {"nrtqclib", "original"}


def test_the_profile_issues_count_every_compared_profile(analysed):
    issues = table(analysed, "profile_issues")
    meta = json.loads((analysed / "meta.json").read_text(encoding="utf-8"))
    assert set(meta["rules"]["issues"]["issues"]) < set(issues["issue"])
    rules = meta["rules"]["issues"]
    assert rules["ungraded"] == ["coarse_resolution"]
    assert "coarse_resolution" not in rules["other"] + rules["any"]
    assert issues["n_compared"].n_unique() == 1
    assert issues["n_compared"][0] == len(CASES)
    for row in issues.iter_rows(named=True):
        flagged = (
            row["n_neither"]
            + row["n_original_only"]
            + row["n_nrtqclib_only"]
            + row["n_both"]
        )
        assert flagged == row["n_profiles"]


def test_report_folders_follow_symbolic_links(tmp_path):
    """``link/../reports`` means beside where the link points."""
    target = tmp_path / "elsewhere" / "batch"
    target.mkdir(parents=True)
    (tmp_path / "elsewhere" / "reports").mkdir()
    (tmp_path / "repo" / "config").mkdir(parents=True)
    os.symlink(target, tmp_path / "repo" / "data")
    path = tmp_path / "repo" / "config" / "c.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "variables": [{"name": "t", "flag": "t_qc", "nrt_flag": "t_nrt"}],
                "data_mode": {"columns": ["t_dm"]},
                "datasets": [{"id": "a", "region": "R", "product": "P", "path": "x"}],
                "analyses": {
                    "out_dir": "out",
                    "ctddump_reports": "../data/../reports",
                },
            }
        ),
        encoding="utf-8",
    )
    spec = read_config(str(path)).analyses
    assert spec.ctddump_reports == os.path.realpath(tmp_path / "elsewhere" / "reports")


def test_a_share_outside_the_unit_interval_is_refused(tmp_path):
    path = tmp_path / "c.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "variables": [{"name": "t", "flag": "t_qc", "nrt_flag": "t_nrt"}],
                "data_mode": {"columns": ["t_dm"]},
                "datasets": [{"id": "a", "region": "R", "product": "P", "path": "x"}],
                "analyses": {"out_dir": "o"},
            }
        ),
        encoding="utf-8",
    )
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw["data_mode"]["estimated"] = {"min_share": 60}
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(ValueError, match="at most 1"):
        read_config(str(path))


def test_the_rule_in_the_analyses_section_points_to_its_new_place(tmp_path):
    path = tmp_path / "c.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "variables": [{"name": "t", "flag": "t_qc", "nrt_flag": "t_nrt"}],
                "data_mode": {"columns": ["t_dm"]},
                "datasets": [{"id": "a", "region": "R", "product": "P", "path": "x"}],
                "analyses": {"out_dir": "o", "estimated_delayed": {"min_share": 0.6}},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="moved to data_mode.estimated.min_share"):
        read_config(str(path))


def test_a_dataset_filed_whole_is_left_out_of_the_data_mode_tables(analysed):
    """A product like CORA has no NRT profile to estimate, so it is skipped."""
    config = analysed.parent / "config.yaml"
    raw = yaml.safe_load(config.read_text(encoding="utf-8"))
    whole = dict(raw["datasets"][0], id="whole", data_mode="delayed")
    raw["datasets"].append(whole)
    raw["analyses"]["out_dir"] = "analyses_whole"
    raw["site"]["data_dir"] = "out_whole"
    config.write_text(yaml.safe_dump(raw), encoding="utf-8")
    build_site_data(read_config(str(config)))
    run_analyses(read_config(str(config)))
    out = analysed.parent / "analyses_whole"

    for name in ["dm_groups", "dm_share_hist", "dm_threshold"]:
        assert set(table(out, name)["dataset_id"]) == {"one"}, name
    # The other pages still count it.
    assert set(table(out, "depth_summary")["dataset_id"]) == {"one", "whole"}


def test_one_sided_flags_are_placed_in_their_profiles(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "site": {"data_dir": "out"},
                "variables": [
                    {"name": "temp", "flag": "temp_qc", "nrt_flag": "temp_nrt_flag"}
                ],
                "data_mode": {"columns": ["temp_dm"]},
                "datasets": [
                    {"id": "one", "region": "R", "product": "P", "path": "x.parquet"}
                ],
            }
        ),
        encoding="utf-8",
    )
    spec = read_config(str(config))
    # A: the input flags the top level (at negative pressure), one level
    # inside and the bottom one; nrtqclib flags two levels inside.
    # B: the input flags all of it. C is not kept.
    scan = pl.LazyFrame(
        {
            "platform_code": ["A"] * 6 + ["B"] * 2 + ["C"],
            "profile_no": [1] * 9,
            "pres": [-1.0, 5.0, 10.0, 15.0, 20.0, 25.0, 1.0, 2.0, 1.0],
            "temp_qc": ["4", "1", "3", "1", "1", "4", "4", "4", "4"],
            "temp_nrt_flag": [1, 1, 1, 4, 4, 1, 1, 1, 1],
        }
    )
    keep = {"temp": pl.DataFrame({"platform_code": ["A", "B"], "profile_no": [1, 1]})}
    rows = {
        (r["status"], r["shape"], r["negative_pressure"]): (r["n_obs"], r["n_profiles"])
        for r in shape_table(scan, keep, spec.datasets[0], spec).iter_rows(named=True)
    }
    assert rows == {
        ("original_only", "top", True): (1, 1),
        ("original_only", "inside_alone", False): (1, 1),
        ("original_only", "bottom", False): (1, 1),
        ("original_only", "whole", False): (2, 1),
        ("nrtqclib_only", "inside_several", False): (2, 1),
    }


def test_failures_are_banded_by_how_far_past_the_threshold(tmp_path, monkeypatch):
    # Slices of four rows, so that profile A is cut by a slice edge and has
    # to be carried over whole.
    monkeypatch.setattr("nrtqc_diff.analyse.RESPONSE_CHUNK_ROWS", 4)
    config = tmp_path / "config.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "site": {"data_dir": "out"},
                "variables": [
                    {"name": "temp", "flag": "temp_qc", "nrt_flag": "temp_nrt_flag"},
                    {"name": "psal", "flag": "psal_qc", "nrt_flag": "psal_nrt_flag"},
                ],
                "data_mode": {"columns": ["temp_dm"]},
                "datasets": [
                    {"id": "one", "region": "R", "product": "P", "path": "x.parquet"}
                ],
            }
        ),
        encoding="utf-8",
    )
    spec = read_config(str(config))
    # A: a temperature spike of 2.5 times the threshold at its third level,
    # which the input flags, and a stuck salinity of five values it does
    # not. B: a temperature 10 above the global range at the top, flagged,
    # and a repeated pressure at the bottom, flagged in the pressure flag
    # only, and a NaN temperature, which is missing rather than out of
    # range. C is not compared, and its outlier must not count.
    scan = pl.LazyFrame(
        {
            "platform_code": ["A"] * 5 + ["B"] * 3 + ["C"],
            "profile_no": [1] * 9,
            "observation_no": [1, 2, 3, 4, 5, 1, 2, 3, 1],
            "pres": [1.0, 2.0, 3.0, 4.0, 5.0, 1.0, 2.0, 2.0, 1.0],
            "temp": [10.0, 10.0, 25.0, 10.0, 10.0, 50.0, 10.0, float("nan"), 100.0],
            "psal": [35.0] * 5 + [35.0, 35.1, 35.2, 35.0],
            "temp_qc": ["1", "1", "4", "1", "1", "4", "1", "1", "1"],
            "psal_qc": ["1"] * 9,
            "pres_qc": ["1"] * 7 + ["4", "1"],
        }
    )
    keep = {
        name: pl.DataFrame({"platform_code": ["A", "B"], "profile_no": [1, 1]})
        for name in ["temp", "psal"]
    }
    table = response_table(scan, keep, spec.datasets[0], spec)
    assert table["pres_order"].null_count() == table.height
    rows = {
        (r["test"], r["variable"], r["band"]): (r["n"], r["n_flagged"])
        for r in table.iter_rows(named=True)
    }
    assert rows[("global_range", "temp", 0)] == (6, 1)
    assert rows[("global_range", "temp", 3)] == (1, 1)
    assert ("global_range", "temp", 4) not in rows
    assert rows[("spike", "temp", 3)] == (1, 1)
    assert rows[("stuck_value", "psal", 2)] == (1, 0)
    assert rows[("stuck_value", "psal", 0)] == (1, 0)
    assert rows[("stuck_value", "temp", 0)] == (1, 0)
    assert rows[("density_inversion", "density", 5)] == (1, 1)
    assert rows[("density_inversion", "density", 0)] == (3, 1)
    assert rows[("pressure_increasing", "pres", 1)] == (1, 1)
    assert rows[("pressure_increasing", "temp", 1)] == (1, 0)


def test_repeated_pressures_are_split_by_order_and_by_what_they_carry(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "site": {"data_dir": "out"},
                "variables": [
                    {"name": "temp", "flag": "temp_qc", "nrt_flag": "temp_nrt_flag"},
                    {"name": "psal", "flag": "psal_qc", "nrt_flag": "psal_nrt_flag"},
                ],
                "data_mode": {"columns": ["temp_dm"]},
                "datasets": [
                    {"id": "one", "region": "R", "product": "P", "path": "x.parquet"}
                ],
            }
        ),
        encoding="utf-8",
    )
    spec = read_config(str(config))
    # A (stored monotonic): level 3 copies level 2 whole, unflagged. B
    # (stored down and up): level 2 repeats level 1's pressure with another
    # temperature, flagged in the pressure flag; level 4 copies level 3,
    # missing salinity included. C (monotonic): no repeat.
    scan = pl.LazyFrame(
        {
            "platform_code": ["A"] * 3 + ["B"] * 4 + ["C"] * 2,
            "profile_no": [1] * 9,
            "observation_no": [1, 2, 3, 1, 2, 3, 4, 1, 2],
            "pres": [1.0, 2.0, 2.0, 1.0, 1.0, 3.0, 3.0, 1.0, 2.0],
            "temp": [10.0, 9.0, 9.0, 10.0, 9.5, 8.0, 8.0, 10.0, 9.0],
            "psal": [35.0, 35.0, 35.0, 35.0, 35.0, None, None, 35.0, 35.0],
            "temp_qc": ["1"] * 9,
            "psal_qc": ["1"] * 9,
            "pres_qc": ["1", "1", "1", "1", "4", "1", "1", "1", "1"],
        }
    )
    order = pl.DataFrame(
        {
            "platform_code": ["A", "B", "C"],
            "profile_no": [1, 1, 1],
            "pres_order": ["monotonic", "non_monotonic", "monotonic"],
        }
    )
    tables = response_tables(
        scan, {"temp": order, "psal": order}, spec.datasets[0], spec
    )
    response = {
        (r["variable"], r["pres_order"], r["band"]): (r["n"], r["n_flagged"])
        for r in tables["items_response"]
        .filter(pl.col("test") == "pressure_increasing")
        .iter_rows(named=True)
    }
    assert response[("pres", "monotonic", 1)] == (1, 0)
    assert response[("pres", "non_monotonic", 1)] == (2, 1)
    repeats = {
        (r["variable"], r["pres_order"], r["kind"]): r
        for r in tables["pressure_repeats"].iter_rows(named=True)
    }
    # Each order's repeats add up to its band 1 in items_response.
    assert repeats[("pres", "monotonic", "copied")]["n"] == 1
    assert repeats[("pres", "non_monotonic", "copied")]["n"] == 1
    other = repeats[("pres", "non_monotonic", "other")]
    assert (other["n"], other["n_flagged"], other["n_profiles"]) == (1, 1, 1)
    assert ("pres", "monotonic", "other") not in repeats
    assert repeats[("temp", "non_monotonic", "other")]["n_flagged"] == 0
    platforms = {
        (r["variable"], r["platform_code"]): r
        for r in tables["pressure_repeat_platforms"].iter_rows(named=True)
    }
    b = platforms[("pres", "B")]
    assert (b["pres_order"], b["n"], b["n_copied"], b["n_flagged"]) == (
        "non_monotonic",
        2,
        1,
        1,
    )
    # Per platform, the clear bands only; summed, those of items_response.
    by_platform = tables["items_response_platforms"]
    clear = by_platform.filter(pl.col("test") == "pressure_increasing")
    assert set(clear["band"]) <= set(_clear_bands("pressure_increasing"))
    assert dict(
        zip(
            clear.filter(pl.col("variable") == "pres")["platform_code"],
            clear.filter(pl.col("variable") == "pres")["n"],
        )
    ) == {"A": 1, "B": 2}
    _assert_platforms_sum_to_response(tables)
    assert ("pres", "C") not in platforms


def test_density_inversions_are_counted_by_platform_and_finer_band(
    tmp_path, monkeypatch
):
    # Slices of four rows, so that ITP-1's two profiles fall in two slices
    # and its counts have to be summed.
    monkeypatch.setattr("nrtqc_diff.analyse.RESPONSE_CHUNK_ROWS", 4)
    config = tmp_path / "config.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "site": {"data_dir": "out"},
                "variables": [
                    {"name": "temp", "flag": "temp_qc", "nrt_flag": "temp_nrt_flag"},
                    {"name": "psal", "flag": "psal_qc", "nrt_flag": "psal_nrt_flag"},
                ],
                "data_mode": {"columns": ["temp_dm"]},
                "datasets": [
                    {"id": "one", "region": "R", "product": "P", "path": "x.parquet"}
                ],
            }
        ),
        encoding="utf-8",
    )
    spec = read_config(str(config))
    # At 10 degrees, 0.09 less salt at the deeper level is an inversion of
    # 0.070 kg/m³ and 0.03 less one of 0.023. ITP-1, twice, 1 dbar apart:
    # a clear inversion flagged at the deeper level, a stable pair and a
    # small inversion left alone. SHIP, 0.5 dbar apart: a clear inversion
    # left alone. C is not compared.
    profiles = [
        ("ITP-1", 1, [1.0, 2.0, 3.0, 4.0], [35.0, 34.91, 34.95, 34.92], 1),
        ("ITP-1", 2, [1.0, 2.0, 3.0, 4.0], [35.0, 34.91, 34.95, 34.92], 1),
        ("SHIP", 1, [0.5, 1.0, 1.5], [35.0, 34.91, 34.95], None),
        ("C", 1, [1.0, 2.0], [35.0, 34.0], None),
    ]
    rows = []
    for platform, number, pressures, salinities, flagged in profiles:
        for level, (pres, psal) in enumerate(zip(pressures, salinities)):
            rows.append(
                {
                    "platform_code": platform,
                    "profile_no": number,
                    "observation_no": level + 1,
                    "pres": pres,
                    "temp": 10.0,
                    "psal": psal,
                    "temp_qc": "4" if level == flagged else "1",
                    "psal_qc": "1",
                }
            )
    keep = {
        name: pl.DataFrame(
            {"platform_code": ["ITP-1", "ITP-1", "SHIP"], "profile_no": [1, 2, 1]}
        )
        for name in ["temp", "psal"]
    }
    tables = response_tables(pl.LazyFrame(rows), keep, spec.datasets[0], spec)

    platforms = {
        r["platform_code"]: r for r in tables["density_platforms"].iter_rows(named=True)
    }
    assert set(platforms) == {"ITP-1", "SHIP"}
    itp = platforms["ITP-1"]
    assert itp["platform_group"] == "ice_tethered"
    assert itp["spacing_dbar"] == 1.0
    assert (itp["n_pairs"], itp["n_inversions"]) == (6, 4)
    assert (itp["n_small"], itp["n_small_flagged"]) == (2, 0)
    assert (itp["n_clear"], itp["n_clear_flagged"], itp["n_clear_flagged_deeper"]) == (
        2,
        2,
        2,
    )
    ship = platforms["SHIP"]
    assert ship["platform_group"] == "other"
    assert ship["spacing_dbar"] == 0.5
    assert (ship["n_clear"], ship["n_clear_flagged"]) == (1, 0)

    threshold = {
        (r["platform_group"], r["measure"], r["lower"], r["upper"]): (
            r["n"],
            r["n_flagged_deeper"],
            r["n_flagged_upper"],
        )
        for r in tables["density_threshold"].iter_rows(named=True)
    }
    assert threshold == {
        ("ice_tethered", "level", 0.02, 0.03): (2, 0, 0),
        ("ice_tethered", "level", 0.06, 0.08): (2, 2, 0),
        ("ice_tethered", "dbar", 0.02, 0.03): (2, 0, 0),
        ("ice_tethered", "dbar", 0.06, 0.08): (2, 2, 0),
        ("other", "level", 0.06, 0.08): (1, 0, 0),
        ("other", "dbar", 0.1, 0.2): (1, 0, 0),
    }
    _assert_platforms_sum_to_response(tables)
    # The response table is as before.
    assert tables["items_response"].equals(
        response_table(pl.LazyFrame(rows), keep, spec.datasets[0], spec)
    )


def test_dropped_profiles_are_placed_where_the_platform_is_fixed(tmp_path):
    """
    A fixed platform's dropped profiles take the batch's stamp of its one
    point; a moving platform's, or a fixed one the batch does not hold at
    that point, stay unplaced.
    """
    columns = (
        "platform_code\tn_profiles\tlongitude_min\tlongitude_max"
        "\tlatitude_min\tlatitude_max\n"
    )
    before = (
        "LAND\t5\t10.5\t10.5\t57.5\t57.5\n"  # fixed, on land, inland
        "SEA\t4\t11.25\t11.25\t57.25\t57.25\n"  # fixed, at sea
        "MOVE\t3\t10\t12\t56\t58\n"  # moving
        "GONE\t2\t9.5\t9.5\t55.5\t55.5\n"  # fixed, every profile dropped
        "AWAY\t2\t9.25\t9.25\t55.25\t55.25\n"  # fixed, batch elsewhere
        "KEPT\t6\t9\t9\t55\t55\n"  # nothing dropped
    )
    after = "LAND\t3\nSEA\t3\nMOVE\t1\nAWAY\t1\nKEPT\t6\n"
    reports = tmp_path / "report"
    (reports / "convert").mkdir(parents=True)
    (reports / "clean" / "dropqc").mkdir(parents=True)
    (reports / "convert" / "src.parquet.tsv").write_text(columns + before)
    (reports / "clean" / "dropqc" / "src.parquet.tsv").write_text(
        "platform_code\tn_profiles\n" + after
    )
    pl.DataFrame(
        {
            "platform_code": ["LAND", "SEA", "MOVE", "AWAY", "KEPT"],
            "longitude": [10.5, 11.25, 11.0, 9.75, 9.0],
            "latitude": [57.5, 57.25, 57.0, 55.25, 55.0],
            "bathymetry": [30.0, -20.0, -50.0, 5.0, -10.0],
            "dist_to_coast": [8.0, 3.0, 10.0, 1.0, 2.0],
        }
    ).write_parquet(tmp_path / "input.parquet")
    config = tmp_path / "config.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "site": {"data_dir": "out"},
                "variables": [
                    {"name": "temp", "flag": "temp_qc", "nrt_flag": "temp_nrt_flag"}
                ],
                "datasets": [
                    {
                        "id": "one",
                        "region": "R",
                        "product": "P",
                        "path": "input.parquet",
                        "source": "src",
                    }
                ],
                "data_mode": {"columns": ["temp_dm"]},
                "analyses": {"out_dir": "analyses", "ctddump_reports": "report"},
            }
        ),
        encoding="utf-8",
    )
    config = read_config(str(config))
    drops = dropped_platform_table(config, config.analyses.ctddump_reports)
    assert drops.height == 6
    tables = dropped_tables(drops, config, config.analyses)

    platforms = tables["conversion_dropqc_platforms"]
    status = dict(zip(platforms["platform_code"], platforms["status"]))
    assert status == {
        "AWAY": "not_stamped",
        "GONE": "not_stamped",
        "LAND": "land",
        "MOVE": "moving",
        "SEA": "sea",
    }
    cause = dict(zip(platforms["platform_code"], platforms["cause"]))
    assert cause["LAND"] == "inland" and cause["SEA"] is None

    summary = tables["conversion_dropqc"].row(0, named=True)
    assert summary["n_profiles"] == 22
    assert summary["n_dropped"] == 2 + 1 + 2 + 2 + 1
    assert (
        summary["n_moving"],
        summary["n_not_stamped"],
        summary["n_sea"],
        summary["n_land"],
    ) == (2, 3, 1, 2)
    assert summary["n_land_inland"] == 2 and summary["n_land_shore"] == 0


def test_a_profile_is_set_against_the_platform_s_previous_one(tmp_path, monkeypatch):
    """
    The frozen profile test: an exact repeat, one within Argo's limits and
    one that differs; a repeat at the same time is a duplicate and one of
    another platform is not compared, nor are a stuck profile and one
    outside the range, even repeated. Slices of four rows cut between the
    profiles, so the previous profile has to come from the slice before.
    """
    monkeypatch.setattr("nrtqc_diff.analyse.RESPONSE_CHUNK_ROWS", 4)
    config = tmp_path / "config.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "site": {"data_dir": "out"},
                "variables": [
                    {"name": "temp", "flag": "temp_qc", "nrt_flag": "temp_nrt_flag"},
                    {"name": "psal", "flag": "psal_qc", "nrt_flag": "psal_nrt_flag"},
                ],
                "data_mode": {"columns": ["temp_dm"]},
                "datasets": [
                    {"id": "one", "region": "R", "product": "P", "path": "x.parquet"}
                ],
            }
        ),
        encoding="utf-8",
    )
    spec = read_config(str(config))
    # (platform, profile, time, temperatures, temperature flag)
    profiles = [
        ("A", 1, 0.0, [10.0, 9.0, 8.0], "1"),
        ("A", 2, 1.0, [10.0, 9.0, 8.0], "4"),  # exact repeat, flagged
        ("A", 3, 2.0, [10.005, 9.0005, 8.0], "1"),  # within Argo's limits
        ("A", 4, 3.0, [12.0, 9.0, 8.0], "1"),  # different
        ("A", 5, 3.0, [12.0, 9.0, 8.0], "1"),  # same time: a duplicate
        ("B", 1, 4.0, [12.0, 9.0, 8.0], "1"),  # another platform
        ("B", 2, 5.0, [5.0, 5.0, 5.0], "1"),  # stuck
        ("B", 3, 6.0, [5.0, 5.0, 5.0], "4"),  # stuck, repeated
        ("B", 4, 7.0, [-5.6, -5.6, -4.0], "4"),  # outside the range
        ("B", 5, 8.0, [-5.6, -5.6, -4.0], "4"),  # outside, repeated
    ]
    rows = []
    for i, (platform, number, time, temps, flag) in enumerate(profiles):
        for level, temp in enumerate(temps):
            rows.append(
                {
                    "platform_code": platform,
                    "profile_no": number,
                    "profile_time": time,
                    "observation_no": level + 1,
                    "pres": [10.0, 60.0, 110.0][level],
                    "temp": temp,
                    # Salinity changes from one profile to the next.
                    "psal": 30.0 + i + 0.1 * level,
                    "temp_qc": flag,
                    "psal_qc": "1",
                }
            )
    keep = {
        name: pl.DataFrame(
            {
                "platform_code": [p[0] for p in profiles],
                "profile_no": [p[1] for p in profiles],
            }
        )
        for name in ["temp", "psal"]
    }
    table = response_table(pl.LazyFrame(rows), keep, spec.datasets[0], spec)
    frozen = {
        (r["variable"], r["band"]): (r["n"], r["n_flagged"])
        for r in table.filter(pl.col("test") == "frozen_profile").iter_rows(named=True)
    }
    assert frozen == {
        ("temp", 0): (1, 0),
        ("temp", 1): (1, 0),
        ("temp", 2): (1, 1),
        ("psal", 0): (7, 0),
    }


def _summed(frame, keys):
    return frame.group_by(keys).agg(pl.col("n_obs").sum()).sort(keys)


def _clear_bands(test, variable="temp"):
    return clear_bands(next(t for t in RESPONSE_TESTS if t["key"] == test), variable)


def _assert_platforms_sum_to_response(tables):
    keys = ["test", "variable", "pres_order", "band"]
    clear = pl.DataFrame(
        [
            (t["key"], v, b)
            for t in RESPONSE_TESTS
            for v in ["temp", "psal", "density", "pres"]
            for b in clear_bands(t, v)
        ],
        schema=["test", "variable", "band"],
        orient="row",
    )
    response = (
        tables["items_response"]
        .with_columns(pl.col("band").cast(pl.Int64))
        .join(clear, on=["test", "variable", "band"], how="semi")
        .select(*keys, "n", "n_flagged")
        .sort(keys, nulls_last=True)
    )
    summed = (
        tables["items_response_platforms"]
        .with_columns(pl.col("band").cast(pl.Int64))
        .group_by(keys)
        .agg(pl.col("n").sum(), pl.col("n_flagged").sum())
        .sort(keys, nulls_last=True)
    )
    assert response.height > 0
    assert summed.equals(response)


def test_only_the_set_aside_checks_failing_sets_an_observation_aside():
    """
    Set aside: a density inversion alone, or with the temperature flag
    carried over. Kept: a spike with it, and no failing check at all.
    """
    variable = VariableSpec(
        name="psal", label="Salinity", flag="psal_qc", nrt_flag="psal_nrt"
    )
    frame = pl.DataFrame(
        {
            "psal_qc_density_inversion": ["4", "4", "4", "1", "1"],
            "psal_qc_temp_to_psal": ["1", "4", "1", "1", "1"],
            "psal_qc_spike": ["1", "1", "4", "4", "1"],
        }
    )
    columns = list(frame.columns)
    assert set(SET_ASIDE_ITEMS) >= {"density_inversion", "temp_to_psal"}
    found = frame.select(only_set_aside(columns, variable).alias("x"))["x"]
    assert found.to_list() == [True, True, False, False, False]


def test_regional_range_and_digit_rollover_are_banded(tmp_path):
    """
    The regional range over values inside the global range, by how far
    outside nrtqclib's regional limits of the dataset's set; the digit
    rollover over levels both inside the global range, by the jump from
    the level before as a multiple of the threshold.
    """
    (tmp_path / "batch").mkdir()
    (tmp_path / "batch" / "nrt_qc.yaml").write_text(
        yaml.safe_dump(
            {
                "qc_item_sets": [
                    {
                        "name": "set_a",
                        "items": [
                            {
                                "name": "regional_range",
                                "params": {
                                    "temp": {"min": -1.92, "max": 25.0},
                                    "psal": {"min": 2.0, "max": 40.0},
                                },
                            }
                        ],
                    }
                ],
                "nrt_qc_sets": [
                    {"name": "x", "dataset_folder_name": "run", "qc_item_set": "set_a"}
                ],
            }
        ),
        encoding="utf-8",
    )
    config = tmp_path / "config.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "site": {"data_dir": "out"},
                "variables": [
                    {"name": "temp", "flag": "temp_qc", "nrt_flag": "temp_nrt_flag"},
                    {"name": "psal", "flag": "psal_qc", "nrt_flag": "psal_nrt_flag"},
                ],
                "data_mode": {"columns": ["temp_dm"]},
                "datasets": [
                    {
                        "id": "one",
                        "region": "R",
                        "product": "P",
                        "path": "run/x.parquet",
                    }
                ],
                "provenance": {"nrtqclib_config": "batch/nrt_qc.yaml"},
            }
        ),
        encoding="utf-8",
    )
    spec = read_config(str(config))
    assert regional_limits(spec, spec.datasets[0]) == {
        "temp": (-1.92, 25.0),
        "psal": (2.0, 40.0),
    }
    # A: 32 °C, 7 over the regional maximum and flagged, between levels of
    # 10 °C (jumps of 2.2 times 10 °C); 50 °C is outside the global range,
    # so it and the level after it are left to the global range test. The
    # salinity of 40.7 is 0.7 over the regional maximum, a clear failure
    # for salinity, and jumps 1.14 times 5 each way.
    scan = pl.LazyFrame(
        {
            "platform_code": ["A"] * 5,
            "profile_no": [1] * 5,
            "observation_no": [1, 2, 3, 4, 5],
            "pres": [1.0, 2.0, 3.0, 4.0, 5.0],
            "temp": [10.0, 32.0, 10.0, 50.0, 10.0],
            "psal": [35.0, 40.7, 35.0, 35.0, 35.0],
            "temp_qc": ["1", "4", "1", "4", "1"],
            "psal_qc": ["1", "4", "1", "1", "1"],
        }
    )
    keep = {
        name: pl.DataFrame({"platform_code": ["A"], "profile_no": [1]})
        for name in ["temp", "psal"]
    }
    tables = response_tables(scan, keep, spec.datasets[0], spec)
    rows = {
        (r["test"], r["variable"], r["band"]): (r["n"], r["n_flagged"])
        for r in tables["items_response"].iter_rows(named=True)
        if r["test"] in ("regional_range", "digit_rollover")
    }
    assert rows == {
        ("regional_range", "temp", 0): (3, 0),
        ("regional_range", "temp", 5): (1, 1),
        ("regional_range", "psal", 0): (4, 0),
        ("regional_range", "psal", 3): (1, 1),
        ("digit_rollover", "temp", 3): (2, 1),
        ("digit_rollover", "psal", 0): (2, 0),
        ("digit_rollover", "psal", 2): (2, 1),
    }
    # Salinity's regional range is clear from 0.5 to 1, temperature's from 2.
    assert _clear_bands("regional_range", "psal") == [3]
    assert _clear_bands("regional_range", "temp") == [5, 6]
    platforms = {
        (r["test"], r["variable"], r["band"])
        for r in tables["items_response_platforms"].iter_rows(named=True)
        if r["test"] in ("regional_range", "digit_rollover")
    }
    assert platforms == {
        ("regional_range", "temp", 5),
        ("regional_range", "psal", 3),
        ("digit_rollover", "temp", 3),
    }
    _assert_platforms_sum_to_response(tables)


def test_without_an_nrtqclib_configuration_the_regional_range_is_not_banded(
    tmp_path,
):
    config = tmp_path / "config.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "site": {"data_dir": "out"},
                "variables": [
                    {"name": "temp", "flag": "temp_qc", "nrt_flag": "temp_nrt_flag"}
                ],
                "data_mode": {"columns": ["temp_dm"]},
                "datasets": [
                    {"id": "one", "region": "R", "product": "P", "path": "x.parquet"}
                ],
            }
        ),
        encoding="utf-8",
    )
    spec = read_config(str(config))
    assert regional_limits(spec, spec.datasets[0]) is None


def test_the_site_reads_the_format_analyse_writes():
    """The Analyses pages refuse tables of another format, so the constant
    in analyses.js must be raised with ANALYSES_FORMAT."""
    import re
    from pathlib import Path

    from nrtqc_diff.analyse import ANALYSES_FORMAT

    script = Path(__file__).parent.parent / "site" / "assets" / "js" / "analyses.js"
    found = re.search(
        r"const ANALYSES_FORMAT = (\d+);", script.read_text(encoding="utf-8")
    )
    assert found and int(found.group(1)) == ANALYSES_FORMAT


def _example_config(tmp_path, levels):
    """A dataset of two profiles and an example list naming both."""
    pl.DataFrame(
        {
            "platform_code": ["P"] * 5,
            "profile_no": [1, 1, 1, 2, 2],
            "observation_no": [1, 2, 3, 1, 2],
            # Profile 1 is stored bottom up: its deepest level comes first.
            "src_profile_no": [7, 7, 7, 8, 8],
            "src_observation_no": [3, 2, 1, 1, 2],
            "filename": ["F"] * 5,
            "direction": ["A", "A", "A", None, None],
            "cast_pass": ["down"] * 5,
            "pres": [1.0, 2.0, 3.0, 1.0, 2.0],
            "temp": [10.0, float("nan"), 8.0, 5.0, 4.0],
            "temp_qc": ["1", "4", "1", "1", "1"],
            "temp_nrt_flag": [1, 1, 1, 1, 4],
            "bathymetry": [-100.0] * 5,
        }
    ).write_parquet(tmp_path / "input.parquet")
    (tmp_path / "examples.tsv").write_text(
        "example_id\tcase\tdataset_id\tplatform_code\tprofile_no\n"
        "E01\tclimb\tone\tP\t1\nE02\tdive\tone\tP\t2\nE03\tother\tone\tQ\t9\n",
        encoding="utf-8",
    )
    config = tmp_path / "config.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "site": {"data_dir": "out"},
                "variables": [
                    {"name": "temp", "flag": "temp_qc", "nrt_flag": "temp_nrt_flag"}
                ],
                "data_mode": {"columns": ["temp_dm"]},
                "datasets": [
                    {
                        "id": "one",
                        "region": "R",
                        "product": "P",
                        "path": "input.parquet",
                    }
                ],
                "analyses": {
                    "out_dir": "analyses",
                    "examples": {"list": "examples.tsv", "levels": levels},
                },
            }
        ),
        encoding="utf-8",
    )
    return read_config(str(config))


def test_the_example_levels_are_in_stored_order(tmp_path):
    from nrtqc_diff.analyse import example_levels

    config = _example_config(tmp_path, ["E02", "E01"])
    levels = example_levels(config, config.analyses)
    # In the order the configuration names the examples, then as stored.
    assert levels["example_id"].to_list() == ["E02", "E02", "E01", "E01", "E01"]
    climb = levels.filter(pl.col("example_id") == "E01")
    assert climb["src_observation_no"].to_list() == [1, 2, 3]
    assert climb["pres"].to_list() == [3.0, 2.0, 1.0]
    # The flag of a level without a value is kept, as the file has it.
    assert climb["temp"].to_list() == [8.0, None, 10.0]
    assert climb["temp_qc"].to_list() == ["1", "4", "1"]
    assert levels.columns[:6] == [
        "example_id",
        "case",
        "dataset_id",
        "region",
        "product",
        "label",
    ]
    assert levels.columns[-3:] == ["temp", "temp_qc", "temp_nrt_flag"]


def test_an_example_the_list_lacks_stops_the_run(tmp_path):
    from nrtqc_diff.analyse import example_levels

    config = _example_config(tmp_path, ["E01", "E99"])
    with pytest.raises(ValueError, match="E99"):
        example_levels(config, config.analyses)


def test_an_example_not_in_the_output_is_left_out(tmp_path, capsys):
    from nrtqc_diff.analyse import example_levels

    config = _example_config(tmp_path, ["E03", "E01"])
    levels = example_levels(config, config.analyses)
    assert set(levels["example_id"]) == {"E01"}
    assert "E03" in capsys.readouterr().err
