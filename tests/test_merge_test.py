"""The merge test behind the interleaved passes settings."""

from datetime import datetime, timedelta

import numpy as np
import polars as pl
import yaml

from nrtqc_diff.config import read_config
from nrtqc_diff.merge_test import (
    MERGE_TEST_KINDS,
    MERGE_TEST_SETTINGS,
    Zigzag,
    half_level_merge,
    merge_test_rules,
    merge_test_table,
    nearby_merge,
)


def _smooth(n=200, shift=0.0):
    p = np.arange(n, dtype=float) * 2.0 + 1.0
    t = 15.0 - 10.0 * (1 - np.exp(-p / 150.0)) + shift
    s = 37.0 + 1.5 * (1 - np.exp(-p / 200.0)) + shift
    return {"pres": p, "temp": t, "psal": s}


def _found(profile, setting=(0.02, 10, 0.5)):
    x, p = profile["temp"], profile["pres"]
    zigzag = Zigzag(x, p, np.zeros(len(x), dtype=np.int64), 1)
    return len(zigzag.marked(*setting)) == 1


def test_zigzag_finds_passes_apart_and_nothing_else():
    single = _smooth()
    assert not _found(single)
    # A denser smooth profile must never be marked.
    assert not _found(half_level_merge(single, ["temp", "psal"], 0.0))
    # Two passes 0.1 apart alternate on every level.
    assert _found(half_level_merge(single, ["temp", "psal"], 0.1))
    # Below the smallest offset, a = 0.05 cannot see passes 0.02 apart.
    close = half_level_merge(single, ["temp", "psal"], 0.02)
    assert not _found(close, (0.05, 10, 0.5))


def test_runs_do_not_cross_profiles():
    # Two short zigzags in two profiles back to back make no run of ten.
    merged = half_level_merge(_smooth(n=5), ["temp", "psal"], 0.1)
    n = len(merged["pres"])
    x = np.concatenate([merged["temp"], merged["temp"]])
    p = np.concatenate([merged["pres"], merged["pres"]])
    pid = np.repeat(np.arange(2), n)
    assert len(Zigzag(x, p, pid, 2).marked(0.02, 10, 0.5)) == 0


def test_nearby_merge_is_cut_to_the_shared_range():
    first = _smooth(n=100)
    second = {k: v[10:50] for k, v in _smooth(n=100, shift=0.05).items()}
    merged = nearby_merge(first, second)
    assert merged["pres"].min() == second["pres"].min()
    assert merged["pres"].max() == second["pres"].max()
    assert np.all(np.diff(merged["pres"]) >= 0)
    far = {k: v + 1000.0 if k == "pres" else v for k, v in second.items()}
    assert nearby_merge(first, far) is None


def _config(tmp_path):
    path = tmp_path / "c.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "variables": [
                    {"name": "temp", "flag": "temp_qc", "nrt_flag": "temp_nrt"},
                    {"name": "psal", "flag": "psal_qc", "nrt_flag": "psal_nrt"},
                ],
                "data_mode": {"columns": ["temp_dm"]},
                "datasets": [{"id": "a", "region": "R", "product": "P", "path": "a"}],
            }
        ),
        encoding="utf-8",
    )
    return read_config(str(path))


def test_the_table_counts_every_setting_and_kind(tmp_path):
    config = _config(tmp_path)
    start = datetime(2020, 1, 1)
    rows, profiles = [], []
    # Platform P: four casts an hour apart, then one a day later; Q: one
    # short profile, which is not drawn.
    for no, hours in enumerate([0, 1, 2, 3, 27], start=1):
        profile = _smooth(n=60, shift=0.001 * no)
        for i, p in enumerate(profile["pres"]):
            rows.append(("P", no, i, p, profile["temp"][i], profile["psal"][i]))
        profiles.append(("P", no, start + timedelta(hours=hours), 60, "down"))
    rows += [("Q", 1, i, float(i), 10.0, 35.0) for i in range(10)]
    profiles.append(("Q", 1, start, 10, "down"))
    raw = pl.DataFrame(
        rows,
        schema=[
            "platform_code",
            "profile_no",
            "observation_no",
            "pres",
            "temp",
            "psal",
        ],
        orient="row",
    ).lazy()
    mine = pl.DataFrame(
        profiles,
        schema=[
            "platform_code",
            "profile_no",
            "profile_timestamp",
            "n_obs",
            "cast_pass",
        ],
        orient="row",
    ).with_columns(pl.lit("monotonic").alias("pres_order"))
    table = merge_test_table(raw, mine, config.datasets[0], config)
    assert table.height == len(MERGE_TEST_SETTINGS) * len(MERGE_TEST_KINDS)
    chosen = {
        r["kind"]: r for r in table.filter(pl.col("chosen")).iter_rows(named=True)
    }
    assert chosen["single"]["n_tried"] == 5 and chosen["single"]["n_found"] == 0
    assert chosen["denser"]["n_found"] == 0
    assert chosen["passes_0_1"]["n_found"] == 5
    # P:1 to 3 have a next cast within 3 h, P:4 one 24 h later; P:5 none.
    assert chosen["nearby_3h"]["n_tried"] == 3
    assert chosen["nearby_3_24h"]["n_tried"] == 1
    assert table["dataset_id"].unique().to_list() == ["a"]
    assert merge_test_rules()["chosen"]["zigzag_min_run"] == 10
