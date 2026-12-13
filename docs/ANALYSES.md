# The analyses

The Analyses menu of the site holds ten pages of figures and tables. Their
figures are meant to be reused in a manuscript, so they are drawn locally,
in R with ggplot2, rather than in the browser like the rest of the site.

```
nrtqclib output (2.2 GB)  ──┐
ctddump reports, dups (TSV) │
seastamp reports (TSV)      ├─ nrtqc-diff analyse ─→ site/data/analyses/tables/*.csv
site/data/profiles.parquet  │                      ─→ site/data/analyses/meta.json
  (nrtqc-diff build)      ──┘
                                                            │
                       Rscript analysis/run_all.R  ←────────┘
                                │
                                └─→ site/data/analyses/figures/*.svg, *.pdf
```

## Running it

From a checkout whose `data/` holds the `nrtqclib` batch, with the ctddump
and seastamp reports beside it (see the `analyses` section of
`config/test_nrt.yaml`), after `nrtqc-diff build` with the same
configuration: the profile classes are read from the published profiles,
not worked out again, and a build of another `data_format`, or one without
a configured dataset, stops the run. `-d` reads a build written elsewhere.

```bash
uv run nrtqc-diff build -c config/test_nrt.yaml     # first
uv run nrtqc-diff analyse -c config/test_nrt.yaml   # about 10 minutes, 5.0 GB
Rscript analysis/run_all.R                          # about 15 seconds
quarto render site
```

One page's figures can be redrawn alone with
`Rscript -e 'source("analysis/R/depth.R")'`.

### Why two languages

**Python reads the data and R only draws.** Everything that touches the
observations is in `src/nrtqc_diff/analyse.py`, which streams each input
with polars and writes small tidy tables: the largest has a few tens of
thousands of rows, and all of them together are about 4 MB. The R scripts
read nothing else. R is never handed observations: large data in R and
ggplot2 has crashed the machine before, and at this size the scripts peak at
about 400 MB.

Keep it that way. A figure that needs something new from the observations
gets a new table in `analyse.py` first, then a script that reads it.

The Python step is careful about memory in two ways, both measured:

- A cast inside a streaming aggregation, ahead of `first()`, makes polars
  materialise every group. Casting after collecting kept the profile pass
  at 1.5 GB on the Baltic file instead of 3.4 GB, and that pass is what grows
  with the input.
- `pl.collect_all` runs its queries side by side. The item pass collects
  them one at a time instead, which took its peak on the Arctic NRT file
  from 5.9 GB to 2.7 GB.

The full batch peaks at about 5.0 GB, in the build and the analyse alike,
though one build in three measured reached 6.0 GB, so leave room. To check
a change against that, run it
under a memory limit, for example `systemd-run --user --scope -p MemoryMax=8G`.

### R packages

`analysis/DESCRIPTION` lists the packages the scripts use, and
`analysis/renv.lock` records the versions the figures were drawn with
(R 4.4.1). The scripts do not activate renv; to rebuild that library
elsewhere, `renv::restore(project = "analysis")`.

## Configuration

The `analyses` section of the build configuration, and a `source` on each
dataset naming its file stem in the ctddump and seastamp reports
(`nrt_ar_ar`, `cora_bo`). `nrtqc-diff build` ignores both.

```yaml
analyses:
  out_dir: ../site/data/analyses
  ctddump_reports: ../data/../ctddump/report
  ctddump_headers: ../data/../ctddump/header
  ctddump_dups: ../data/../ctddump/dedup/markdup
  seastamp_reports: ../data/../seastamp/report/stamp
  land:
    column: bathymetry      # the sea floor depth column of the NRT QC output
    positive_depth: false   # GEBCO elevation: negative under water
    margins_m: [0, 5, 10, 20, 50, 100]
  estimated_delayed:
    sensitivity: [0.5, 0.6, 0.7, 0.8, 0.9, 1.0]
  examples:
    list: examples.tsv      # relative to the configuration's folder
    levels: [E01, E03, E07, E08, E09, E10, E12]
```

`examples` names the example profiles whose every level goes into
`examples_levels` (see [Example profiles](#example-profiles)); an id the
list does not hold stops the run.

The estimated delayed mode rule itself (`min_share`, `min_observations`,
`groups`) is `data_mode.estimated`, outside this section, because the build
applies it too: the dashboard files a profile as delayed mode when either
variable is estimated, while the analyses keep the variables apart.

`ctddump_dups` holds the duplicate lists ctddump's `markdup` writes beside
its data (`output/dedup/markdup/<stem>.dups.tsv`), not under `report/`: they
are what tells a duplicate within one platform from one across platforms.
When `markdup`'s parquet (`<stem>.parquet`) is beside a list, each group is
also checked against time and values (see
[Checking the duplicate groups](#checking-the-duplicate-groups)).

The report folders are resolved through symbolic links before `..`: they sit
next to the batch, which is reached through the `data` link, so
`../data/../ctddump` means the folder beside where the link points. A report
folder left out of the section only leaves its tables out.

The `classes` section, which the build reads too, names what the
[profile classes](#profile-classes) cannot find from the values:

```yaml
classes:
  labels: profile_labels.tsv        # the profiles labelled by eye
  platforms:
    OCL0077: broken_values
  profiles:                         # per dataset: profile numbers are
    ar_ar:
      "TOP-1:3": broken_values
  thresholds:                       # optional: any field of ClassRules
    isolated_max: 8
```

The platforms and profiles are those whose values are broken where the
producer flags them good, found by looking at them. The older `inversions`
section, with the same two keys, is still read and added to them. The
thresholds are the fields of `ClassRules` in `src/nrtqc_diff/config.py`,
where each is described; a threshold left out keeps its default, and
`meta.json` records them all as `rules.classes.thresholds`.
`config/profile_labels.tsv` holds only profile keys, times, file names and
labels, no values, like `config/examples.tsv`.

### Provenance

Neither ctddump's nor nrtqclib's parquet records which version wrote it, so
an optional top-level `provenance` section says where the batch came from,
and `nrtqc-diff analyse` copies it into `meta.json` under `provenance`:

```yaml
provenance:
  note: free text about the batch
  tools:            # name, version; optional doi, note
    - {name: ctddump, version: "0.37.2", doi: 10.5281/zenodo.24093111}
  nrtqclib_config: ../data/config/nrt_qc_config.yaml
  reference_data:   # name; optional version, doi, note
    - {name: "GSHHG", version: "2.3.7"}
  products:         # product, dataset, datasets; optional part, files, doi, downloaded, note
    - product: INSITU_BAL_PHYBGCWAV_DISCRETE_MYNRT_013_032
      dataset: cmems_obs-ins_bal_phybgcwav_mynrt_na_irr_202311
      doi: 10.48670/moi-00032
      datasets: [bo_bo]
  regions:          # region, include; optional exclude, source
    - region: Baltic Sea
      source: ctddump 0.37.2, scripts/clean_data.sh
      include: [{min_lon: 6, max_lon: 30, min_lat: 53, max_lat: 66}]
      exclude: [{min_lon: 6, max_lon: 15, min_lat: 60, max_lat: 66}]
```

Values are kept as text, as written. An unknown key, a missing required one,
or a product naming a dataset the configuration lacks is an error, so a typo
cannot drop a line from the record. `nrtqclib_config` is resolved like the
report folders and recorded as its file name and SHA-256 checksum, not its
path; a missing file is an error. Each dataset in `meta.json` also gets
`first_profile` and `last_profile`, the dates of its first and last profile,
which bound the download date when nothing else records it.

Keep the section current whenever the batch is rerun: it is the only record
of the versions behind the tables.

### Test parameters and regions

`meta.json` also gets `nrtqc_parameters`, the parameters a reader needs to
know what ran, without the files they came from:

- `nrtqclib.qc_item_sets`: each `qc_item_set` of the nrtqclib
  configuration that some dataset ran, its tests in order, each with its
  `params` as written there (an empty mapping when it has none): global
  and regional range, spike and gradient (`shallow`, `deep` and the
  `depth_threshold` between them), digit rollover, density inversion.
- `nrtqclib.datasets`: the set each dataset ran. A dataset is matched to an
  `nrt_qc_sets` entry by its `source` and the entry's input file name, or
  else by the entry's dataset folder among the parts of its `path`.
  Nothing else of the configuration is copied: no paths, folders or steps.
- `ctddump_regions`: `provenance.regions` as configured, ctddump's boxes
  per region (its step 4, `filter`), which no ctddump report records. A
  profile is kept inside an `include` box and outside every `exclude` box,
  edges included, a missing position outside. Each region gains `outside`,
  the profiles of each of its datasets in nrtqclib's output that lie
  outside it: there should be none, and `analyse` warns otherwise. A region
  name must be one a dataset has, and a box needs all four edges, its
  minimum at most its maximum.

## The groups

Every profile is filed under exactly one group per variable, decided in
this order. Land, ctddump's pass marks and declared delayed mode are the
same for every variable;
the estimate is made for each variable on its own, since an operator often
reworks salinity and leaves temperature alone (on this batch, most
estimated profiles are estimated for salinity only).

| Group | Rule |
| --- | --- |
| `land` | The highest sea floor elevation among its positions is at or above 0 m. The rule of nrtqclib's position on land test (RTQC4), which the batch did not run. |
| `mixed` | ctddump's `cast_pass` is `mixed` (0.41 or later): two or more passes in one profile, kept whole and sorted together. See [Merged passes and upcasts](#merged-passes-and-upcasts). |
| `up` | ctddump's `cast_pass` is `up`: an upcast kept as a profile of its own. |
| `delayed` | A delayed mode observation in a data mode column, or a product configured as delayed (CORA), as on the rest of the site. |
| `estimated_delayed` | Marked NRT, or with no data mode, and at least `min_share` of the variable's observations with a usable input flag are flagged by the input and not by nrtqclib. The variable counts only with `min_observations` or more such observations. |
| `unknown` | No delayed mode observation, but one with no data mode. |
| `nrt` | Everything else: at sea, real time throughout, not estimated for the variable. Each variable's item tables are computed over its own `nrt` profiles. |

The land group is the Depth page's subject, and the two pass groups that of
Merged passes and upcasts. The Delayed mode in NRT products page shows the
other groups, over the profiles at sea, and the analyses after it never
count land profiles; the item comparisons are over `nrt` profiles, so they
hold downcasts only. An input from ctddump before 0.41 has no `cast_pass`,
and no profile in either pass group. The Probably good and
probably bad page reads its groups for input flags 2 and 3 (the
`dm_probable_` tables). Both pages and their `dm_` tables also leave out every dataset configured whole under one data mode
(CORA): none of its profiles can be estimated, and it would only add rows
that are all delayed mode.

A usable input flag is one that is present and not among the variable's
`missing_flag_values` (0 and 9). The share is bimodal on this batch, and 0.6
is the default: a clear majority of the profile, since an automated test can
plausibly reject half of one. How much the threshold matters differs by
product. The count barely moves between 60% and 90% where the estimated
profiles are almost all flagged in full (Arctic regional), and falls
steadily where the shares spread between the humps (Arctic global salinity,
Mediterranean global temperature). `min_observations` is 10: with 5, three
flagged values of five made exactly 60%, and many short profiles sat on the
threshold.

## The tables

All are CSV under `tables/`, with `dataset_id`, `region`, `product` and
`label` leading each row where they apply. `meta.json` lists the tables
written, the datasets with their first and last profile dates, the
variables with their flag value lists, the agreement categories with their
colours, the groups, the pressure bands, the rules above and, when the
configuration has one, the provenance of the batch. `analyses_format` is raised with any change to a table's
name or columns.

| Table | One row per | Holds |
| --- | --- | --- |
| `conversion_steps` | dataset, ctddump step | platforms, profiles and observations left, in the order the run's ctddump runs its steps (`step_order`): `convert`, `dropqc`, `filter`, `markpass`, `dropna`, `dedup` for ctddump 0.41, which `analyse` tells by the `clean/markpass` reports; the same with `droppres` for 0.38 to 0.40 (`clean/droppres`); `convert`, `dropqc`, `dropna`, `filter`, `dedup` before. `droppres` drops levels, never a profile, and `markpass` (`--upcast keep`, the default) drops nothing, so its counts are those of `filter`: the upcast of a full cast is a profile of its own from the merge (`concat convert`) on, already counted at `convert`, and `markpass` only marks it `up`. Its label is "Passes marked". The last step is what nrtqclib checked: `analyse` warns if an output holds anything else |
| `conversion_data_mode` | dataset, step, variable, mode | observations per data mode, as converted and as kept; the mode is empty where ctddump found none, missing levels included |
| `conversion_duplicates` | dataset | profiles ctddump marked as duplicates (every member of a group, the one kept too), and the platforms they are on |
| `conversion_dup_kinds` | dataset, kind, match | duplicate groups `within` one platform, `across` platforms (one profile each), or `both` (several platforms, one repeating the cast): groups, profiles in them, profiles removed. `match` (`confirmed`, `same_time`, `candidate`) only when the groups were checked; summed over it the counts are the same |
| `conversion_dup_sizes` | dataset, kind, match, group size | groups of that many profiles; above 10 pooled as `11+`. `match` as above |
| `conversion_dup_checks` | dataset, kind, time, levels, values, position, whole degree, match | duplicate groups, the profiles in them and the profiles removed, by every check (see [Checking the duplicate groups](#checking-the-duplicate-groups)) |
| `conversion_dup_kept` | dataset, kept by | duplicate groups and the profiles in them, by which member reached nrtqclib's output (see [Checking the duplicate groups](#checking-the-duplicate-groups)) |
| `conversion_dup_platforms` | dataset, platform set | the 15 commonest sets of platform codes sharing casts, over groups `across` and `both`, then the rest in one row |
| `conversion_files` | dataset, variable | source files carrying it |
| `conversion_pressure_order` | dataset | ctddump's `checkpres` summary (`convert/checkpres/<stem>.summary.tsv`, ctddump 0.37 or later): profiles, platforms and files checked before the merge sorts by pressure, profiles without pressure, and those whose pressure steps down, `reversed` and `non_monotonic`, with the platforms and files holding them. Then from the profile list beside it (see [The stored pressure order](#the-stored-pressure-order)): the listed profiles found in nrtqclib's output (`n_reversed_matched`, `n_non_monotonic_matched`) and the output's profiles merged from several source profiles (`n_merged`), then filed under each full cast order (`n_upcast_trimmed`, `n_upcast_dropped`, `n_upcast_dropped_unsorted`, `n_split_by_mark`, `n_split_by_mark_unsorted`, `n_upcast_only`, `n_kept_whole`, `n_cast_mixed`; empty without a cast list), and the upcasts kept apart (`n_upcast_apart`, ctddump 0.41) |
| `pres_order_profiles` | dataset, stored pressure order (`pres_order`) | the profiles nrtqclib tested, every data mode and CORA included, their observations and platforms |
| `upcast_casts` | dataset, full cast case (`one_record`, `split_records`, `split_by_mark`, `up_only`, `kept_whole`) | ctddump's full casts (see [Full casts](#full-casts)): in the cleaned data, from `droppres` (`clean/droppres/<stem>.profiles.tsv`, 0.38 to 0.40) or `markpass` (`clean/markpass/<stem>.casts.profiles.tsv`, 0.41; the upcast levels kept apart rather than dropped, still counted as `n_levels_dropped`); `n_casts`, `n_platforms`, `n_levels_kept`, `n_levels_dropped`), over whole files from `markpres` (`convert/upcast/<stem>.profiles.tsv`; `n_files_casts`, `n_files_levels_dropped`), and those nrtqclib tested after `dropna` and `dedup` (`n_tested`, `n_obs_tested`), of which ctddump left whole and marked `mixed` (`n_tested_mixed`, filed `cast_mixed`). For split casts only (empty for the other cases), those whose downcast kept was itself stored out of order (see [The downcast kept](#the-downcast-kept)): in the cleaned data (`n_kept_unsorted`, with `kept_decrease_median`, the median of their largest steps back in dbar), over whole files (`n_files_kept_unsorted`) and tested (`n_tested_kept_unsorted`, `n_obs_tested_kept_unsorted`) |
| `upcast_settings` | dataset, setting of the upcast check | the counts of `markpres`'s summary over whole files at the defaults and with one setting changed at a time (`convert/upcast/sweep/<setting>/<stem>.summary.tsv`): `setting`, `changed` (`default`, `levels`, `rise` or `dbar`), the three settings and the counts of casts, records and levels |
| `upcast_platforms` | dataset, platform with a full cast | `droppres`'s or `markpass`'s counts per platform in the cleaned data (`clean/droppres/<stem>.platforms.tsv`, or `clean/markpass/<stem>.casts.platforms.tsv`), with its first and last cast, and its split casts whose downcast kept was stored out of order (`n_kept_unsorted`; empty without split casts) |
| `passes_profiles` | dataset, `cast_pass`, `mixed_by` | ctddump 0.41's pass marks on the profiles nrtqclib tested (see [Merged passes and upcasts](#merged-passes-and-upcasts)): `n_profiles`, `n_obs`, `n_platforms`. Every group, CORA and land included |
| `passes_platforms` | dataset, platform with an upcast or a mixed profile | `n_profiles` (all of the platform's), `n_up`, `n_mixed`, the mixed ones per test (`n_stored`, `n_repeat`, `n_zigzag`, `n_branches`, `n_dense`), ctddump 0.42's `n_error` and `n_warning`, with the first and last date of the marked ones |
| `passes_severity` | dataset, `pass_severity`, `cast_pass`, `pass_reason` | ctddump 0.42's errors and warnings on the profiles nrtqclib tested, by reason as written (see [Pass errors and warnings](#pass-errors-and-warnings)): `n_profiles`, `n_obs`, `n_platforms` |
| `passes_status` | dataset, `data_mode` (declared: `nrt`, `delayed`, `unknown`), `cast_pass`, `paired`, variable | Levels at sea with a value (`n_obs`) and per agreement category (`n_{status}`). `paired`: the profile is one of a climb and its own dive. Land profiles are left out |
| `passes_items` | the same, and nrtqclib item | Levels with a value the item fails (`n_flagged`, flag above 1) and those of them the input does not flag bad (`n_flagged_only`); a profile-wide item (`pressure_increasing`) is counted under each variable |
| `passes_merge_test` | dataset, zigzag setting (`zigzag_min_offset`, `zigzag_min_run`, `zigzag_max_smoothness`), kind of merge | The merge test behind the setting ([The merge test](#the-merge-test)): `chosen` (ctddump's setting), `kind`, `n_tried`, `n_found`, `share`. Settings in `rules.passes.merge_test` |
| `passes_settings` | dataset | `markpass`'s settings and counts in the cleaned data (`clean/markpass/<stem>.summary.tsv`): `upcast`, `repeat_*`, `zigzag_*`, `branches_*`, `dense_*`, `n_profiles`, `n_down`, `n_up`, `n_mixed`, `n_stored`, `n_repeat`, `n_zigzag`, `n_branches`, `n_dense`, `n_platforms`, `n_error`, `n_warning` |
| `passes_measures` | dataset, `cast_pass`, `found`, variable, `measure`, `bin_lo` | What `markpass`'s tests measured on every `up` and `mixed` profile it lists (`clean/markpass/<stem>.profiles.tsv`, before `dropna` and `dedup`), binned (`rules.passes.measure_bins`): `zigzag_run` (the longest run, levels) and `zigzag_smoothness` (of runs of four or more) per variable, `repeat_share` (repeated levels over levels with a temperature). `found`: the test is in the profile's `mixed_by`. `n_profiles` |
| `direction_files` | dataset | ctddump 0.42's source files with and without a `DIRECTION` variable (`convert/upcast/<stem>.direction_files.tsv`): `n_files`, `n_files_with`, `n_files_without`, and their records by mark, `n_records`, `n_a`, `n_d`, `n_u`, `n_fill`, `n_none`. Whole files, before the region and QC filters |
| `direction_marks` | dataset, platform, `direction` (`A`, `D`, `U`, `fill`, `none`), `stored` (`down`, `up`, `flat`, `no_pres`), `class` (`full`, `down`, `up`, `neither`, `no_pres`) | ctddump 0.39's records by their `DIRECTION` mark (`convert/upcast/<stem>.direction.tsv`): `n_records` (see [Direction marks](#direction-marks)). Whole files, before the region and QC filters |
| `pres_order_direction` | dataset, `direction`, `stored`, as `direction_marks`, every pair | the records `checkpres` lists as stepping back in pressure (`convert/checkpres/<stem>.profiles.tsv`), by their mark and how they are stored: `n_reversed`, `n_non_monotonic`. Summed per dataset they are `conversion_pressure_order`'s (see [Direction marks](#direction-marks)) |
| `conversion_records` | dataset | why `checkpres` counts more profiles than `convert` (see [Records and profiles](#records-and-profiles)): source files and their records from the header (`n_files`, `n_records`), records checked and without pressure from `checkpres` (`n_checked`, `n_no_pres`), profiles after the merge (`n_converted`), the records the merge joined to another (`n_merged_records`, checked less converted) and records neither checked nor without pressure (`n_unchecked`) |
| `conversion_dates` | dataset | the dates each product covers either side of `convert`, which records none (see [Product dates](#product-dates)): the source files and those dated from the header (`n_files`, `n_files_dated`), how they are dated (`date_source`: `time_coverage_start`, `file_name` or both), the first date declared and, when every file is a daily file dated by its name, the last (`declared_first`, `declared_last`), and the first and last profile inside the region before `dedup` (`region_first`, `region_last`), as ISO dates |
| `conversion_dropqc` | dataset | the profiles ctddump's `dropqc` dropped (time or position flag neither good nor missing), from the platform reports before and after it, and where they were as far as the reports tell: `n_moving` on a platform that moved, so unplaced; on a fixed platform (one point before the step) the batch stamped there, `n_sea` or `n_land`, the land ones by cause as on the Depth page; `n_not_stamped` on a fixed platform the batch holds nowhere at that point. seastamp runs after `dropqc`, so a dropped profile has no stamp of its own |
| `conversion_dropqc_platforms` | dataset, platform that lost a profile | its profiles before the step and dropped, its status as above, and for a fixed platform its point, the elevation and distance to the coast stamped there, and the land cause |
| `conversion_file_data_mode` | dataset, mode | source files declaring that global `data_mode` |
| `conversion_extra_parameters` | dataset, parameter | source files carrying a parameter ctddump does not read |
| `conversion_compare` | reference, compared dataset | ctddump's profile matching between products of one region, with the platform code in the key |
| `conversion_overlap` | dataset, compared dataset of its region | its profiles the other also has, matched on the date and positions within 0.001° (see below), with the platform code and without. The page shows the NRT products' rows |
| `conversion_overlap_checks` | NRT dataset, the NRT dataset of its region after it in the configuration, platform (`same` or `other`), time, levels, values, position, match | pairs of `n_matched_any_platform`, checked as a duplicate group of two would be, from nrtqclib's output |
| `conversion_coverage` | NRT dataset, CORA dataset of its region | CORA's period (first and last date) and the NRT profiles in each coverage class (see below) |
| `conversion_coverage_years` | NRT dataset, CORA dataset, year, coverage class | NRT profiles |
| `conversion_match` | NRT dataset, CORA dataset, coverage class | pairs of the same cast (`same_platform` or `other_platform`): how many, how many with the same number of observations, and on which side there are more |
| `cora_pairs` | NRT dataset, CORA dataset, variable, coverage class | the pairs counted through each condition of the level by level comparison (see below): `n_pairs`, `n_same_obs`, `n_nrt` (the NRT profile is `nrt` for the variable), `n_aligned` (the levels line up), `n_pres_exact` (at the same pressures exactly), and the observations compared (`n_obs`) |
| `cora_flags` | NRT dataset, CORA dataset, variable, coverage class, pressure band, the four flags | observations of the aligned pairs: the producer's NRT flag (`original_flag`), nrtqclib's on the NRT copy (`nrtqclib_flag`), CORA's (`cora_flag`) and nrtqclib's on the CORA copy (`cora_nrtqclib_flag`), as raw values, empty where missing; and `nrtqclib_three_only`, true where nrtqclib flags the NRT copy bad through the checks set aside alone (see [NRT flags against CORA's](#nrt-flags-against-coras)) |
| `cora_pairs_platforms` | as `cora_pairs`, and NRT platform | `cora_pairs` per platform of the NRT profile (see [By platform](#by-platform)) |
| `cora_flags_platforms` | as `cora_flags` without the pressure band, and NRT platform | `cora_flags` per platform of the NRT profile, summed over the pressure bands |
| `depth_stamp` | dataset, report line | seastamp's own summary, by rows and locations |
| `depth_summary` | dataset | profiles, land profiles, and what the input flagged on them |
| `depth_land_margin` | dataset, margin | land profiles at least that many metres up |
| `depth_elevation_hist` | dataset, 5 m bin | profiles by sea floor height within 100 m of sea level |
| `depth_land_position_qc` | dataset, land or sea, value | profiles by `position_qc` |
| `depth_land_original` | dataset, variable, class | land profiles with every, some, no observation flagged by the input |
| `depth_land_flags` | dataset, variable, flag | observations of land profiles by input flag |
| `depth_land_profiles` | land profile | position, height, distance to the coast, flags |
| `depth_land_cause` | dataset, likely cause | land profiles and their distinct positions: `whole_degrees` (both coordinates whole degrees), `shore` (at most 5 m up and 1 km from the coast), `low_far` (as low, further out), `inland` (higher), tested in that order |
| `input_flags` | dataset, variable, input flag, whether the profile has a `position_qc` | observations, over every profile: land, delayed mode and the rest |
| `dm_groups` | dataset, variable, data mode, group | profiles, observations and the variable's agreement counts |
| `dm_share_hist` | dataset, variable, data mode, share bin | profiles by input-only share; exactly 0 and exactly 1 are bins of their own. Only the profiles `dm_groups` files by data mode (not on land, not merged passes, not upcasts), so its NRT profiles at `data_mode.estimated.min_share` or more are `dm_groups`'s `estimated_delayed` |
| `dm_threshold` | dataset, variable, data mode, threshold | profiles at or above it, of the same profiles as `dm_share_hist` |
| `dm_estimated_platforms` | platform and variable with an estimated profile | its profiles, candidates, estimated and declared delayed ones |
| `dm_estimated_profiles` | profile estimated for either variable | its counts, and per variable its share and whether it is estimated |
| `dm_probable_obs` | dataset, variable, input flag 2 or 3, the observation's own data mode, group, nrtqclib bad | observations at sea, and how many each nrtqclib check failed (`fail_{item}`) |
| `dm_probable_profiles` | dataset, variable, input flag 2 or 3, group | profiles at sea carrying it, with it on one observation, and with it on most of the profile (the estimate's share and minimum) |
| `items_cube` | dataset, variable, stored pressure order (`pres_order`), pressure band, input flag, nrtqclib flag, failing checks | observations: every `items_` table below is a sum over this |
| `items_status` | dataset, variable, category | observations of NRT profiles |
| `items_by_item` | dataset, variable, check | failures, with the input too, only nrtqclib, and that check alone |
| `items_combinations` | dataset, variable, category, set of failing checks | observations |
| `items_depth` | dataset, variable, pressure band, category | observations |
| `items_original_flags` | dataset, variable, input flag, nrtqclib bad | observations |
| `items_platforms` | dataset, variable, platform, stored pressure order (`pres_order`) | profiles, observations and agreement counts, over the variable's NRT profiles, and the observations of `agree_bad` and `nrtqclib_only` that nrtqclib flags only through the checks set aside (`n_agree_bad_set_aside`, `n_nrtqclib_only_set_aside`; see [By platform](#by-platform)) |
| `items_shape` | dataset, variable, category (original only or nrtqclib only), place in the profile, input flag, negative pressure | observations, and the profiles they are in |
| `items_response` | dataset, test, flag it is set against (a variable, `density` for either variable's flag, `pres` for the pressure flag), stored pressure order (`pres_order`), band of how far past nrtqclib's threshold | failures (`n`, as observations, pairs of levels or profiles) and how many the input flags (`n_flagged`) |
| `items_response_platforms` | as `items_response`, the clear bands only, and platform | `items_response`'s clear failures per platform (see [By platform](#by-platform)) |
| `pressure_repeats` | dataset, flag it is set against (as in `items_response`), `pres_order`, kind (`copied`: the level above has the same pressure and values, both missing counting as equal; `other`) | the repeated pressures of `items_response`'s band 1 of `pressure_increasing` (`n`), how many the input flags, and the profiles and platforms holding them |
| `pressure_repeat_platforms` | dataset, flag, `pres_order`, platform with a repeated pressure | its profiles with one, its repeats, the copied ones, and how many of each the input flags |
| `density_threshold` | dataset, platform group (`ice_tethered` or `other`), measure (`level`: kg/m³ between levels; `dbar`: per dbar), band (`lower` exclusive, `upper` inclusive, empty for the last) | density inversions, and how many the input flags at either level (`n_flagged`), the deeper one (`n_flagged_deeper`) and the upper one (`n_flagged_upper`) |
| `density_platforms` | dataset, platform, its group and median level spacing (`spacing_dbar`), for platforms with an inversion | pairs of levels, inversions, those up to 0.05 kg/m³ (`n_small`) and above it (`n_clear`), and how many the input flags |
| `classes` | dataset, side (`nrtqclib`, `original`), class, and for nrtqclib's side the test behind most of its one-sided levels (`test`) | profiles (`n_profiles`), their platforms (`n_platforms`), their one-sided levels per variable (`n_levels_{variable}`) and in all (`n_levels`), and their share of the side's one-sided levels (`share_levels`) and of its profiles with any (`share_profiles`) in the dataset; see [Profile classes](#profile-classes) |
| `classes_tags` | dataset, combination of `profile_tags` (empty: none) | profiles with a class on either side, and each side's one-sided levels (`n_levels_nrtqclib`, `n_levels_original`) |
| `classes_platforms` | dataset, side, class, platform: the ten with the most profiles in the class | profiles, one-sided levels, and the platform's share of the class's profiles |
| `classes_labelled` | labelled profile (`label_id`) and its published match | `dataset_id`, `label`, `profile_id` (empty when not published) and the profile's class columns |
| `classes_validation` | label, side, class (`not_published` when the build left the profile out; empty when the side flags no level of it alone) | labelled profiles (`n_profiles`): a label matching several published profiles counts each |
| `profile_issues` | dataset, issue (`other` for a profile with at least one of the four graded nowhere else, `any` for one with at least one of the eight but `coarse_resolution`, which is counted apart) | compared profiles in the product (`n_compared`), those with the issue (`n_profiles`, `share`), and how the flags treat them: no level flagged by either side (`n_neither`, `share_neither`), by the producer only (`n_original_only`), by nrtqclib only (`n_nrtqclib_only`), by both (`n_both`); and those the producer flags no level of bad, levels without a value included (`n_original_none`). Every compared profile, published or not (see [Profile issues](#profile-issues)) |
| `examples_levels` | level of an example profile named in `analyses.examples.levels`, in stored order | the example (`example_id`, `case`), the dataset, the profile (`platform_code`, `profile_no`), its source record and the level's index in it (`filename`, `src_profile_no`, `src_observation_no`), the level by pressure (`observation_no`), the `DIRECTION` mark (`direction`, empty without the variable), ctddump's `cast_pass`, `mixed_by` and `bad_value`, pressure and its producer flag, then per variable the value, the producer flag and nrtqclib's (see [Example profiles](#example-profiles)) |
| `profile_issue_examples` | dataset, issue, kind (`neither`, `flagged`), example | up to three profiles of each kind with the most of the issue (`measure`, `value`): platform, profile number, `profile_id` when published, time, position, levels, `treatment`, every issue the profile has (`issues`) and `merged_by` |
| `inversions_reasons` | dataset, `inversion_reason` | profiles with a density inversion reason (see [Density inversion reasons](#density-inversion-reasons)), their platforms and the levels nrtqclib alone flags for density inversion (`n_profiles`, `n_platforms`, `n_flagged`), and the same for the residual (`n_residual_profiles`, `n_residual_platforms`, `n_residual_flagged`) |
| `inversions_review` | dataset, platform with a residual profile to review | those profiles (`n_profiles`), their flagged levels (`n_flagged`) and the platform's residual profiles (`n_residual`) |
| `inversions_review_profiles` | residual profile to review | `n_good`, `n_flagged`, `share_flagged`, `n_inversions`, and the profile's `nrtqclib_class`, `merged_by` and `profile_tags`, the highest share first |
| `linked_profiles` | dataset, `dup_reason` | ctddump's linked profiles (0.43 on, see [Linked profiles and level marks](#linked-profiles-and-level-marks)): groups, profiles linked, kept and compared (`n_kept`), left out (`n_left_out`) and their observations (`n_obs_left_out`) |
| `linked_pairs` | dataset, reason | ctddump's `<stem>.pairs.tsv` beside `markdup`'s output: pairs, pairs of which `dedup` removed one or both (`n_dropped`), and pairs whose input flags differ at some level, per variable and in any (`n_qc_differ`) |
| `levels_repeated` | dataset, kind (`copy`, `pres`) | levels ctddump's `obs_dup` marks as repeating an earlier level, in the profiles compared, with their profiles and platforms |
| `levels_repeated_platforms` | dataset, platform | the 10 platforms with the most repeated levels: copies, pressure only, and their profiles |
| `levels_bad_value` | dataset, platform, variable, input flag | levels whose source held Sea-Bird's bad value (ctddump's `bad_value`, 0.43.1 on) in the profiles compared, with their profiles |

### Where a one-sided flag sits

`items_shape` places each observation one source alone flags against the
observations the same source calls good in its profile, by pressure:
`whole` when it calls none of them good, `top` above the shallowest of
them, `bottom` below the deepest, and between them `inside_alone` when it
is its profile's only one there, `inside_several` otherwise. `no_pressure`
has no pressure to place it by. A test that judges a whole profile, one
that judges a level, and a check on the start of a cast (a soaking depth
left in) leave different marks, which is what the two "Flagged only by"
pages read. It takes two streaming passes per dataset and variable (the
good pressure range per profile, then the one-sided observations placed in
it) and adds about 25 seconds to the run.

### Whether the input runs a test

`items_response` checks what the regional centres say they run (see
[`REGIONAL_QC.md`](REGIONAL_QC.md)) against their flags. Each failure of
an nrtqclib test is measured again from the values, in the order nrtqclib
sees them (ctddump's, by increasing pressure), and put in a band by how far past nrtqclib's threshold it
is; the bands and which of them count as clear failures are
`RESPONSE_TESTS` in `analyse.py`, written to `meta.json` as
`response_tests`. A producer that runs the test flags nearly all of the
clear failures; one that does not flags them about as often as any other
observation.

- **Thresholds** are those of the `test_nrt` batch, as constants in
  `analyse.py` (`RESPONSE_GLOBAL_RANGE`, `RESPONSE_SPIKE`,
  `RESPONSE_GRADIENT`, `RESPONSE_DIGIT_ROLLOVER`); change them with the
  batch's `nrt_qc_config.yaml`. The regional range differs by region, so
  its limits are read from that file (`provenance.nrtqclib_config`, the
  set each dataset ran); without it the regional range is not measured.
- **Regional range** only on values inside the global range, so that the
  global range's failures are not banded twice. Salinity's regional
  maximum is 40 in every region and its global maximum 41, so a salinity
  is at most 1 outside: the bands go down to 0.1, and a test can name
  clear bands per variable (`clear_by_variable` in `response_tests`), here
  0.5 to 1 for salinity and 2 or more for temperature. The Baltic's
  temperature range is the global one, so it has no failures.
- **Digit rollover** is the jump from the level recorded before (by
  observation number, as nrtqclib takes it), over levels both inside the
  global range, so that a fill value is left to the range test.
- **Keeping the tests apart**: spike and gradient only on values inside
  the global range with both neighbours inside it, gradient only on
  levels that pass the spike test, and stuck value and density inversion
  only on values inside the range. A stuck profile counts as flagged when
  the input flags at least 95% of its values.
- **Frozen profile**, which nrtqclib does not run: each profile is set
  against the same platform's previous one at another time (one at the
  same time is a duplicate), across slices as well. The bands are
  different, within the Argo test's limits on 50 dbar slab means
  (`FROZEN_LIMITS`), and an exact repeat (the same pressures and values at
  every level); only an exact repeat is a clear failure, since profiles
  hours apart often pass Argo's limits. Only profiles inside the range and
  not one value throughout are measured, and one counts as flagged as a
  stuck profile does.
- **Density** is EOS-80 density at zero pressure from the in situ
  temperature, not nrtqclib's TEOS-10 potential density: close enough to
  band an inversion, not to repeat the test exactly. The centres give
  their threshold per dbar, so `density_inversion_per_dbar` divides by the
  pressure between the levels.
- **Pressure** is set against the pressure flag and each variable's flag,
  since a producer can flag a repeated pressure in the pressure flag only.
- **Density by platform.** The same pass counts the density inversions
  again for two tables a product that runs its test on some platforms
  only needs. `density_threshold` bands them finer around 0.05 kg/m³
  (`DENSITY_EDGES`), between levels and per dbar, per platform group:
  ice-tethered profilers, whose codes start `ITP-` or `TOP-`
  (`ICE_TETHERED_PREFIXES`), and the rest. It also counts the deeper and
  the upper level's flag apart, since a test flags one of the two.
  `density_platforms` counts each platform's inversions, clear above
  `DENSITY_CLEAR` (0.05 kg/m³ between levels, the clear bands of
  `items_response`), with its median level spacing, rounded to 0.01 dbar.
  Both count the pairs of `items_response`'s density inversion, and
  `meta.json` has the edges, the clear limit and the prefixes under
  `rules.density`.

A test needs a level's neighbours, which the streaming engine cannot give,
so the pass reads 2 million rows at a time, carries a profile cut by the
end of a slice over to the next, and numbers the profiles of a slice so
that it compares and groups on integers. NaN values are read as missing.
It adds about a minute to the run.

### The stored pressure order

ctddump's `concat convert` merges the source profiles of one platform,
time and position into one profile, from one file or several, and sorts
its levels by pressure before nrtqclib runs. A cast stored down and up again, or a
downcast and an upcast stored as two profiles, is then interleaved, and its
spikes, gradients and density inversions may come from the sort rather than
the water. `pres_order` in `items_cube`, `items_response` and the pressure
repeat tables says how each profile was stored, so the results can be read
with and without them. Summed over it, the tables are what they were
without it.

ctddump's `checkpres` (since 0.38, `markpres --order-report`) lists each
source profile whose pressure steps down
(`convert/checkpres/<stem>.profiles.tsv`). Its profile number counts within
one source file, so a listed profile is matched to nrtqclib's output on its
file, platform and `profile_time` exactly and its position within 0.0001°
(`rules.pres_order` in `meta.json`); one listed profile matching two of the
output's is an error. Several listed profiles can match one: those are the
merges.

| `pres_order` | Rule |
| --- | --- |
| `reversed` | One listed source profile, stored bottom up, and all of the profile's levels are its own. |
| `non_monotonic` | The same, stored down and up again. |
| `merged` | Two or more listed source profiles, or one with fewer levels than the profile: the rest came from a source profile the list does not hold. |
| `monotonic` | No listed source profile. It never steps down, though it may repeat a pressure, and it may still be a merge of parts each stored in order, which the list cannot show. |
| `upcast_trimmed` | A full cast in one record (`droppres`'s `one_record`): its levels after the deepest were dropped, and the downcast is left. |
| `upcast_dropped` | A cast split over records (`split_records`): its upcast records were dropped, and the downcast records are left, stored in order. |
| `upcast_dropped_unsorted` | The same, but a downcast record kept was itself stored out of order ([The downcast kept](#the-downcast-kept)). |
| `split_by_mark` | A cast of a `D` and an `A` record stored the same way, which only the direction mark tells apart (`split_by_mark`, ctddump 0.41): the `D` record is left as the downcast, stored in order. |
| `split_by_mark_unsorted` | The same, but the `D` record kept was itself stored out of order ([The downcast kept](#the-downcast-kept)). |
| `upcast_only` | Upcast records only (`up_only`): kept and sorted, as the only copy. |
| `kept_whole` | A full cast kept with both passes (`kept_whole`), because its upcast holds the only temperature or salinity: the sort interleaves them, as before ctddump 0.38. |
| `cast_mixed` | A full cast of any case whose profile ctddump 0.41 marked `mixed` (`cast_pass`): what nrtqclib tested is not one downcast. A cast in one record was left whole, because its record holds more passes than one downcast and one upcast, or a part would have lost a variable; a split cast mostly had its upcast records kept apart, but its downcast record itself holds several passes. The sort interleaves them. ctddump's cast list still files the cast under its case, with the levels it would have kept and cut; `cast_case` keeps that case. Decided before the other cast orders, so every `kept_whole` cast is here too. |
| `upcast_apart` | The upcast of a full cast, which ctddump 0.41 keeps as a profile of its own (`cast_pass` `up`) instead of dropping it. |
| empty | The dataset has neither list (ctddump before 0.37). |

The full cast orders come from ctddump's list of full casts and take
precedence over the pressure order list, which holds a full cast in one
record as `non_monotonic` and the upcast record of a split cast as what made
it `merged`. A listed profile that matches nothing was dropped by a later
ctddump step: outside the region, `dropqc`, `dropna`, `filter` or `dedup`. After the
sort, `pressure_increasing` can only find repeated pressures (band 1);
`pressure_repeats` tells a level written twice (`copied`) from a repeat with
other values.

### Full casts

ctddump 0.38 to 0.40 kept the downcast of a full down-and-up CTD cast and
dropped its upcast, so that the sort no longer interleaves the two passes;
0.41 keeps the upcast as a profile of its own instead. Since 0.41 the
upcast becomes that profile at the merge (`concat convert` keeps the levels
`markpres` marked apart, with the downcast's platform, time and position),
so it is counted from `convert` on; `markpass`, which replaces `droppres` at
the same point, marks it `up`, drops nothing, and lists the casts in
`clean/markpass/<stem>.casts.profiles.tsv`. Not every cast listed leaves
one downcast: a record holding more passes than a downcast and an upcast,
or a cast whose parts would not each keep their variables, stays one
profile, which `markpass` marks `mixed` (by `stored`). The list still files
the cast under its case, with the levels it would have kept and cut, so
`analyse` files such a cast `cast_mixed` instead (in mo_gl, 104 of the 114
one-record casts tested, left whole, and 158 of the 5,701 split ones,
whose downcast record holds several passes; 63 of the latter still had
their upcast kept apart). No step drops an upcast as
such: `dropna` and `dedup` drop a few, as they drop any profile with no
value left or a duplicate (in mo_gl of `data-2026-12-11`, 5,933 upcasts at
`markpass`, 5,933 after `dropna`, 5,894 after `dedup`). The names
`upcast_trimmed`, `upcast_dropped` and `n_upcast_dropped` date from 0.38,
when the upcast was dropped: they now name the downcast of such a cast. The upcast kept apart shares
its downcast's file, platform, time and position, so `analyse` matches a
cast, and a source profile of the pressure order list, to the profile that
is not `up`, except a cast of upcast records only, and files the upcast
`upcast_apart`. `markpres`
finds the casts in each source file's stored order, before the merge, and
marks the upcast levels; `droppres` drops them after `dropqc` and `filter`,
before `dropna`, `markdup` and `dedup`. `droppres` lists every cast it
handled, inside the region (`clean/droppres/<stem>.profiles.tsv`), with its
file, platform, time to the second and position, which find it after the
merge: a cast is one profile there. `analyse` matches each cast to
nrtqclib's output on the platform, `profile_timestamp` to the second and the
position within 0.0001°, one to one, else it stops; a cast that matches
nothing was dropped by `dropna` or `dedup`. The case decides `pres_order`
([The stored pressure order](#the-stored-pressure-order)); the settings of
the check are in `rules.pres_order.upcast_settings` of `meta.json`, per
dataset (`upcast`: what became of the upcasts, `markpass`'s `keep` or
`drop`, else `markpres`'s value for 0.38 to 0.40; `markpres_upcast`:
`markpres`'s own value, whose `drop` since 0.41 means only that it marked
the upcasts), and the case of each order in `cast_orders` and `case_labels`.

### The downcast kept

A split cast is a downcast record and an upcast record (or more) of one
file, platform, time and position. Dropping the upcast leaves the downcast
record, which can itself step back in pressure here and there, as a record
stored alone can; the sort then still reorders its levels. In `droppres`'s
list, a cast's `profile_no` lists its records and `profile_no_dropped` the
upcast records dropped: the rest are the downcast records kept. A kept
record is stored out of order when the pressure order list
(`convert/checkpres/<stem>.profiles.tsv`, over whole files) holds it, on
the same file, platform and `profile_no`; its `max_decrease` is the largest
step back. Such a cast is filed `upcast_dropped_unsorted`, the others
`upcast_dropped`. A cast told apart by the direction mark (`split_by_mark`)
is read the same way, its `D` record the downcast kept: filed
`split_by_mark_unsorted` when the list holds it, else `split_by_mark` (in
`data-2026-12-11`, all seven of mo_gl's are in order). `meta.json` maps each
case to its out of order order in `rules.pres_order.unsorted_orders`. A cast in one record (`upcast_trimmed`) cannot be told
this way: its downcast and its upcast are one record, which the list always
holds.

### Merged passes and upcasts

ctddump 0.41 keeps every profile it used to trim or drop for its passes and
marks each one in `cast_pass` (`down`, `up`, `mixed`), carried through
seastamp and nrtqclib like `direction`, with `mixed_by` naming the tests
that found a `mixed` one: `stored` (the stored order goes down and up, by
the full-cast size rule), `repeat` (at least 10% of the levels with a
temperature, and at least 5, repeat the pressure above with a temperature
0.01 °C or more apart; not run on `up` profiles), and `zigzag` (temperature
or salinity alternates about the line between neighbouring levels by at
least 0.02 for 10 or more levels, each alternating series smooth within
0.5 of the offset). The `zigzag` settings come from a merge test run in
this repository's session on the 0.40 data: on 4,000 single profiles stored
in order it marked at most 0.3%, none of the denser smooth profiles made by
merging a profile with itself, 98% of self-merges whose passes differ by
0.05 and 93 to 95% of two nearby casts sorted together. Rerun on the 0.41
outputs, the reference implementation of `repeat` and `zigzag` agrees with
`mixed_by` on every profile, except the glider climbs `repeat` is not run on.

That merge test built only even merges, and real merges it missed (uneven
passes, several passes binned together, even ones too short for a run of
10) stayed `down`. ctddump 0.42 adds two tests, neither run on `up`
profiles: `branches` (in windows of 40 levels, levels split into an upper
and a lower branch about a line fitted to 7 levels, the branches at least
0.02 and twice the data's resolution apart, each within 0.1 of that
separation, with at least 45% of the steps changing branch) and `dense`
(at least 40 distinct pressures, at least 1.5 times the platform's median
density in distinct pressures per dbar, on irregular steps). They were
judged on 234 profiles plotted and labelled by eye in this repository's
session (20 of the 22 clear merges marked, none of the clean references,
7 of 179 single casts) and on merges at 1:1 to 1:3 ratios and of 3 to 5
passes; ctddump's `docs/report_back_missed_merges.md` has the details.

The analyses file `mixed`, then `up`, after `land` ([The groups](#the-groups)).
The page's tables count them (`passes_profiles`, `passes_platforms`), read
`markpass`'s settings and measures (`passes_settings`, `passes_measures`),
and count the flags by pass mark in one streaming pass per dataset that
groups the levels by declared data mode, pass and pairing, never by
profile (`passes_status`, `passes_items`). A climb is paired with its own
dive when exactly one `down` profile shares its dataset, platform,
`profile_timestamp` and position, and that downcast has no other climb.

### The merge test

`zigzag`'s settings (a = 0.02, m = 10, c = 0.5: `zigzag_min_offset`,
`zigzag_min_run`, `zigzag_max_smoothness`) were chosen on merges built from
real profiles with a known answer. `passes_merge_test` runs that test on
the current data (`src/nrtqc_diff/merge_test.py`). Per product, 500
profiles stored in order (`pres_order` `monotonic`, `cast_pass` `down`, 40
to 2,000 levels in nrtqclib's output) are drawn with a fixed seed, and each
is tried as it is and merged:

| Kind | The profile tried |
| --- | --- |
| `single` | As it is. Any mark is wrong, or a real merge delivered sorted: an upper limit on wrong marks. |
| `denser` | Merged with a copy of itself half a level off (the median step), values interpolated: a denser smooth profile. Must never be marked. |
| `passes_0_02`, `passes_0_05`, `passes_0_1` | The same, the copy 0.02, 0.05 or 0.1 higher in temperature and salinity: two passes of one cast that far apart. |
| `nearby_3h`, `nearby_3_24h` | Sorted together with the next profile of its platform that could have been drawn, taken within 3 h, or 3 to 24 h after it, both cut to the pressure range they share: two casts merged. |

Each is sorted by pressure and run through the zigzag test, a port of the
reference ctddump ported (`src/passes.rs`, `zigzag`), on temperature and
salinity apart; it is found when either is marked. The table has one row
per product, setting of `rules.passes.merge_test.settings` and kind:
`n_tried`, `n_found`, `share`, and `chosen` for ctddump's setting. Only
the zigzag test is run: `repeat`, `branches` and `dense` are not part of
it.

### Pass errors and warnings

ctddump 0.42 says on every profile whether the file's `DIRECTION` marks
describe its passes (`pass_severity`, `pass_reason`; the codes are in
`docs/DATA_MODEL.md` and in `meta.json` as `rules.passes.reasons`). Every
`mixed` profile is an error. `passes_severity` counts them by reason as
written, over the profiles nrtqclib tested, so a profile counts once; the
platforms table adds `n_error` and `n_warning`. Five products have no
`DIRECTION` variable in any file, which `direction_files` shows once per
product, and every merged profile there is an error for that reason.

### Profile classes

A profile where the two sides disagree usually disagrees for one reason,
and the reason is often not a test at all: two passes merged into one
profile, a broken sensor, or values stored too coarsely for nrtqclib's
thresholds. `src/nrtqc_diff/classes.py` gives every published profile a
class per side, by the first rule that holds: why nrtqclib alone flags
levels of it (`nrtqclib_class`) and why the producer alone does
(`original_class`), null for a side that flags nothing on its own. The two
sides get classes of their own because on the same profile their flags
often have different reasons. No flag changes; a class explains a
difference, it does not remove it. "One-sided levels" are a side's levels of
`nrtqclib_only` or `original_only`, counted per variable, and "most" is at
least half of them (`most`).

| Class | Side | Rule |
|---|---|---|
| `broken_values` | both | the platform or profile is named in `classes.platforms` or `classes.profiles` after looking at it |
| `other_variable` | both | most one-sided levels sit where the other variable is flagged bad by both sides: nrtqclib carries a bad temperature over to salinity (`temp_to_psal`), or a side's density test reads the bad values |
| `merged_passes` | both | ctddump marks the profile `mixed`; or, unless it marks it `up`, nrtqclib's flags flip between good and bad from level to level, or ctddump's measures show both two branches (not on values stored to 0.1) and dense, irregular pressures (not on sparse levels), by thresholds of our own; `merged_by` says which |
| `upcast` | both | ctddump marks it `up` |
| `density_falls` | both | the top is denser than the bottom by more than 0.05 kg/m³, leaving out the levels both sides flag: upside down, or broken values |
| `pressure_problem` | both | nrtqclib's pressure increasing test is behind most of its one-sided levels, or most sit at a level repeating only the pressure of one above (ctddump's `obs_dup`) |
| `repeated_levels` | both | the same for the stuck value test and levels copying one above |
| `regional_range` | nrtqclib | its regional range test is behind most of its one-sided levels |
| `out_of_range` | nrtqclib | its global range test is |
| `whole_profile` | both | the side calls no level of the variable good, or flags the time or the position |
| `coarse_resolution` | nrtqclib | 95% of the temperatures or salinities are on a 0.1 step, the median inversion is at most 0.15 kg/m³, and the density inversion, spike or gradient test is behind the levels |
| `sparse_levels` | nrtqclib | the median step between levels is 5 dbar or more, with the same tests behind them |
| `surface_or_bottom` | both | every one-sided level is above, or below, the levels the side calls good |
| `small_inversions` | producer | most one-sided levels sit on a density inversion of at least 0.0045 kg/m³ per dbar to the level above or below, and at most 5% of the levels both sides call good do: the producer flags every inversion from about 0.005 kg/m³ per dbar, mostly too small for nrtqclib's 0.03 kg/m³ between levels |
| `probably_bad` | producer | every one-sided level is flagged 3 |
| `near_threshold` | nrtqclib | most one-sided levels fail within the products' own margin: a density inversion up to 0.05 kg/m³, a spike or gradient up to twice nrtqclib's threshold |
| `at_gradient` | nrtqclib | its density inversion test is behind most one-sided levels, and most sit where temperature changes by 0.1 °C per dbar or more, or salinity by 0.05, from three levels above to three below |
| `below_threshold` | producer | most one-sided levels come within half of nrtqclib's spike or gradient threshold |
| `isolated` | both | at most 8 one-sided levels per variable |
| `unexplained` | both | none of these |

`nrtqclib_test` names the test behind most of nrtqclib's one-sided levels,
and `profile_tags` lists every issue found (merged passes, upcast, density
falls, coarse values, sparse levels, repeated pressures or levels, a
Sea-Bird bad value, a linked profile), not only the one that won.

`small_inversions` comes from the producers' flags themselves. In
DBFP:6072 (Arctic NRT global, 1995, 3,010 levels 1 dbar apart) the producer
alone flags 1,035 levels, temperature and salinity together; every one is
a level of a pair whose density falls with depth by more than about
0.0045 kg/m³, every level it leaves is not, and the largest inversion is
0.026 kg/m³, under nrtqclib's 0.03. Over the producer-only profiles of all
products, about 2,200 split the same way, and measured per dbar the split
stays between 0.0047 and 0.0050 kg/m³ whether the levels are 0.7, 1, 2 or
4 dbar apart: a test of about 0.005 kg/m³ per dbar on both levels of an
inversion, ten times under the 0.05 kg/m³ per dbar the Arctic and Baltic
centres give ([`REGIONAL_QC.md`](REGIONAL_QC.md#density-inversion-in-detail)).
It shows mostly on ship CTDs in the global NRT products and CORA (GACA,
SHIP, FNCM, IKOD, EXIC0013, 61858C, DBFP, NIGD), often flagged 3 in the
Mediterranean, which is why the rule comes before `probably_bad`. The
second condition keeps out noisy profiles where the producer flags only
some of many such inversions. The measure is nrtqc-diff's sigma-0, the same
as nrtqclib's, over the gap between the two levels.

The thresholds are our own, set by plotting twelve profiles per class,
side and product, and against the 234 profiles labelled by eye
(`config/profile_labels.tsv`, [Density inversion reasons](#density-inversion-reasons)).
The branch and pressure density measures are ctddump's (0.42 on), read with
thresholds of our own: branches at least 0.02 apart, roughness at most 0.1
of that, switching at least 0.35 (ctddump marks from 0.45); pressures at
least 1.4 times the platform's density, irregular at least 0.35 (ctddump
marks from 0.5). Ours need both signs together where ctddump needs one:
LCLJ:1145's salinity switches between two branches at 0.41, and its
pressures are irregular at 0.42, so ctddump leaves it a downcast. The flags flip on a profile of at least 20
values of which nrtqclib alone flags 20%, changing between at least 30% of
consecutive levels.

The measures are taken in one pass in the build, with the density inversion
reasons'; the analyses read them from the published profiles.
`classes` holds each class's share of the side's one-sided levels,
`classes_platforms` the platforms behind it, `classes_tags` the issues found
together, and `classes_validation` the classes of the labelled profiles.
Thresholds, names and the classes in words are in `meta.json` as
`rules.classes`. The page "Why the flags differ" (`analyses-classes.qmd`)
shows the rules, `classes_shares` (`classes.R`: each class's share of a
side's one-sided levels per product, as a heat table rather than stacked
bars, since so many classes matter on one side or the other), and the four
tables; the dashboard names a profile's classes in its facts and lists the
profiles of one class.

On the ctddump 0.43.1 batch the classes explain all but 2.1% of the
7.3 million levels nrtqclib alone flags, and all but 5.7% of the 6.9
million the producer alone flags. Unexplained, per product:

| Side | ar_ar | ar_gl | cora_ar | bo_bo | cora_bo | mo_mo | mo_gl | cora_mo |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| nrtqclib alone | 2.7% | 4.7% | 6.0% | 1.8% | 1.4% | 12.2% | 0.8% | 0.8% |
| producer alone | 1.3% | 13.0% | 2.5% | 13.4% | 7.7% | 50.2% | 23.1% | 20.3% |

nrtqclib's side is mostly upcasts (33% of its one-sided levels, nearly all
in the Mediterranean global and CORA products, where ctddump keeps the
upcasts its pressure increasing test fails along), merged passes (19%),
failures within the products' own margin (12%), the temperature carried
over to salinity on TOP-9 and TOP-17 (11%, `other_variable`) and density
inversions in steep gradients (6%, a quarter of the Baltic and
Mediterranean NRT levels). The producer's side is mostly whole profiles it
flags (54%) and profiles whose density falls with depth (29%, most of them
58S2 in the Arctic CORA). What stays unexplained on the producer's side is
largest in the Mediterranean NRT product, where it flags levels no test of
nrtqclib's comes near.

A label is matched on its dataset, platform, time and file name, since
profile numbers change between ctddump runs; six labels match several
published profiles, where ctddump now splits the record, so
`classes_validation` counts profiles. Of the published ones, 19 of the 20
labelled merges and 6 of the 10 likely merges are `merged_passes`; 25 of
the 36 labelled stored to 0.1 are `coarse_resolution` (6 are taken as
merged); 5 of the 7 sparse ones are `sparse_levels`, and all the upside
down ones `density_falls` (5) and broken ones `broken_values` (6). Of the
92 single casts labelled inversions at sharp gradients, 42 are
`at_gradient`, 29 `near_threshold` and 3 `unexplained`.

### Profile issues

The classes explain why the two sides' flags differ, so they are decided
for the published profiles only. An issue of the profile as a whole is
there whatever the flags say, so `profile_issues` looks for it in every
compared profile, published or not, from the measures the classes take
(`nrtqc_diff/issues.py`), and counts how the flags treat the profiles that
have it. The headline is `n_neither`: profiles with the issue that neither
the producer nor nrtqclib flags a level of, which both QC systems pass
whole and the build does not publish.

| Issue | From |
|---|---|
| `linked` | ctddump links it to other profiles of the same cast (the group is compared once, through this profile) |
| `merged_passes` | ctddump's `mixed` mark or our own signs, as for the class (`merged_by`) |
| `upcast` | ctddump's `up` mark |
| `on_land` | a position on land by seastamp's bathymetry, as in [The groups](#the-groups) |
| `density_falls` | the top denser than the bottom by more than 0.05 kg/m³, leaving out the levels both sides flag |
| `pressure_repeats` | at least one level repeating only the pressure of one above (ctddump's `obs_dup`) |
| `level_copies` | at least one level copying every value of one above |
| `bad_value` | missing values not declared as missing: Sea-Bird's marker for a bad value (-9.99e-29) stored as data, set missing by ctddump |
| `coarse_resolution` | 95% of the temperatures or salinities on a 0.1 step |

Sparse levels are left out: a float sampling every 10 dbar samples as
designed, even though nrtqclib's tests read such a profile differently.
An upcast is data, not an error, but neither QC system tells a profile's
direction, so it is counted. A profile with no level flagged can still
have its time or position flagged; the treatment reads the levels only.
"No level flagged" is the trimming rule's opposite, so those profiles are
exactly the ones the build leaves out.

`other` is the union of the four issues no other item of the manuscript
grades (`density_falls`, `pressure_repeats`, `level_copies`, `bad_value`;
`meta.json` lists them as `rules.issues.other`), and `any` the union of
the eight issues but `coarse_resolution` (`rules.issues.any`). A profile
can have several issues, so neither is the sum of its members.

`coarse_resolution` is counted apart (`rules.issues.ungraded`), in
neither union, since 0.30.0. Values stored to 0.1 are a property of the
data, not an issue: they may be the precision the instrument gives. They
still matter to the tests that compare a level with its neighbours, which
read the 0.1 steps as changes in the water, so the issue keeps its row,
its examples and its `strength`, and "Stored to 0.1" stays a class and a
density inversion reason. In the Baltic NRT product it was most of
`other` before.

Two issues read the treatment with care. Since 0.24.0 a level without a
value counts as "no input flag", whatever its producer flag, and the levels
holding Sea-Bird's bad value are such levels; so for `bad_value` the
treatment says how the profile's other levels are flagged, and the
producer's flags at the marker are in `levels_bad_value`. `n_neither +
n_nrtqclib_only` is therefore the count of profiles with no bad producer
flag (3, 4 or 6) on the temperature or salinity of a level with a value.
`n_original_none` counts the profiles with no bad producer flag on any
level, those without a value included, which is what a user of the files
sees; it is never more than the sum. Neither reads the pressure, time or
position flags. For `merged_passes`, one of
our own signs is nrtqclib's flags flipping from level to level, which
needs nrtqclib to flag something, so the count with no level flagged is a
lower bound.

`profile_issue_examples` gives, per product and issue, the three profiles
with the most of the issue that no side flags, and the three that some
side does: ranked by the repeated levels, the density fall, the bad values
or the height above sea level, by the levels where nothing says more, ties
by platform and profile number. They complement the hand-picked
`config/examples.tsv` ([Example profiles](#example-profiles)). Those no
side flags are not published, so they have no `profile_id`, and the
dashboard cannot show them; platform, profile number and time find them in
nrtqclib's output.

The pass takes the classes' measures over every compared profile (1.26
million in the `test_nrt` batch, against 337,000 published), so it runs in
`analyse` rather than the build, and adds no file to the data release.

### Density inversion reasons

nrtqclib's density inversion check flags both levels of every pair whose
sigma-0 inverts by more than 0.03 kg/m³, and merged passes were found
because it flags so much of them. Some profiles ctddump leaves as downcasts
still have a large share of their levels flagged by nrtqclib alone. The
**residual** is those at sea, not marked `mixed` or `up`, with at least 20
levels whose temperature the input calls good (a usable flag that is not a
bad one), of which nrtqclib alone flags 20% or more for density inversion.
Each should be a merge ctddump missed or a single cast with a reason.

`src/nrtqc_diff/inversions.py` gives every profile at sea, not `mixed` or
`up`, with at least one such level, a reason from its values, by the first
rule that holds:

| `inversion_reason` | Rule |
|---|---|
| `broken_values` | the platform or profile is named in the configuration (`classes.platforms`, `classes.profiles` per dataset) after looking at it |
| `density_falls` | the mean sigma-0 of the first five levels with one is more than 0.05 kg/m³ above that of the last five, leaving out the levels where either variable is flagged bad by both sides: upside down (58S2) or broken values |
| `coarse_resolution` | 95% of the temperatures or salinities are on a 0.1 step, and the median inversion is 0.15 kg/m³ or less, about one such step; merges stored to 0.1 invert by more |
| `sparse_levels` | the median step between consecutive levels is 5 dbar or more |
| `isolated` | 8 inversions or fewer beyond 0.03 kg/m³, or 12 or fewer with a median of 0.05 kg/m³ or less (the Arctic and Baltic centres' threshold) |
| `review` | none of these |

Sigma-0 is computed as nrtqclib computes it (aiqclib's `seawater.sigma0`,
UNESCO 1983 with the potential temperature), and consecutive levels are
compared in `observation_no` order, as its test compares them. The measures
are taken by the profile classes' pass in the build, so the reasons and the
classes are decided on the same numbers, and the thresholds they share
(`fall_levels`, `fall_min`, `coarse_min_share`, `coarse_max_inversion`,
`sparse_spacing`) are set once, in the `classes` section. The build
publishes the reason, `n_inversions`, `n_good_temp` and
`n_inversion_flagged` on each profile; the analyses count them from the
published profiles (`inversions_reasons`, `inversions_review`,
`inversions_review_profiles`) and print the residual and the number to
review. Thresholds and names are in `meta.json` as `rules.inversions`.

The density fall now leaves out the levels both sides
flag, as the classes' rule does: a surface spike both sides flag no longer
makes a profile's top dense. The numbers below were taken before that
change.

The rules were set against 234 profiles plotted and labelled by eye in this
repository's session, on the 0.41 data: candidates from every platform on
both sides of the 20% line, plus merged and clean references. Of those
labels, 19 of the 22 merges and 6 of the 10 likely merges go to `review`;
20 of the 26 stored to 0.1 are `coarse_resolution`, 6 of the 7 sparse ones
`sparse_levels`, and the 5 upside down ones `density_falls`. 30 of the 126
single casts labelled inversions at sharp gradients or noise also go to
`review`: the values cannot tell those two apart, nor some of them from a
close merge, so neither is a reason of its own. The page has the whole
table.

On the ctddump 0.42 data the residual is 8,998 profiles: 3,703 with
isolated inversions, 1,246 with sparse levels, 1,134 stored to 0.1, 365
whose density falls, 11 with broken values, and 2,539 to review, which hold
84,138 of the residual's 159,836 flagged levels. Those to review are mostly
on FKJB (288) and on the platforms where ctddump still misses close merges:
3YAR (281), LCLJ (198), 58C7 (190) and JWXY (111). The pass adds about a
minute to the build and to the analyses, within their usual peak memory.

### Example profiles

`config/examples.tsv` names profiles that show each kind of issue the
comparison turned up, for figures in the manuscript: pressure order
(passes stored or merged, a climb kept apart, upside down), copies (stored
twice, at another binning, shifted, stretched, under two codes, repeated
levels), direction marks against the stored order, values flagged good
that cannot be right, the density threshold (coarse values, sparse levels,
fine structure, noise) and the catch-all `SHIP` code. Each row gives the
profile as nrtqclib tested it (`dataset_id`, `platform_code`, `profile_no`,
from the ctddump 0.42 chain; 0.43 keeps those numbers) and the source
records it was made from (`filename`, `src_profile_nos`). `status` is
`to_look` for the ones not yet plotted.

`scripts/extract_examples.py` reads those records from ctddump's per-file
Parquet, before the merge and the sort, and writes them in stored order
with a summary per record (steps back up, repeated pressures, repeated
levels, direction marks); with `--qc` it adds the profile from nrtqclib's
output. It needs only python3 and polars, and runs from the ctddump
pipeline root on the server:

```bash
python3 extract_examples.py --examples examples.tsv --root . --out examples_out \
    --qc ar_ar=<nrtqclib output of ar_ar> ...
```

Its output is source data and stays out of git.

`examples_levels` releases the levels of a few of them, those
`analyses.examples.levels` names, so that a figure can be drawn from a
released table (R never reads observations). `analyse` takes them from
nrtqclib's output as written, with the producer flags of levels without a
value, and sorts each profile by `src_profile_no` and `src_observation_no`,
the order its source file stores it. `observation_no` is the order by
pressure that every test saw. The `test_nrt` configuration names E01 (an
unmarked record going down, back up and down again), E03 (passes the
producer merged and sorted, no `DIRECTION` variable), E07 and E08 (one
record marked `D` going down and up again, which ctddump splits into its
dive and climb), E09 and E10 (a dive and its climb stored as two records
marked `D` and `A`) and E12 (a record marked `A` stored going down). They
are Copernicus Marine's open data, a few thousand rows in all.

### Direction marks

The in situ format marks each record `A` (ascending), `D` (descending) or
`U` (unknown) in its `DIRECTION` variable. ctddump 0.39 reads the mark and
counts every record of a product's files by mark, by how it is stored (its
last pressure deeper than its first, `down`; shallower, `up`; equal or a
single level, `flat`; or `no_pres`) and by `markpres`'s class at the run's
settings (`full`, a downcast and an upcast in one record; `down`; `up`;
`neither`; `no_pres`), in `convert/upcast/<stem>.direction.tsv`. Since
0.42 a fill value is `fill` and a file without the variable `none`; before,
both were empty, read as `none`. `direction_files` counts the files with
and without the variable.
`direction_marks` keeps those counts per platform. They are over whole
files, before the region and QC filters. Products that read the same files
count the same records, so their rows must not be added: the Arctic and
Mediterranean NRT global products share many platforms.

`stored` is the order the pressures are stored in, not the way the
instrument moved, so a mark that disagrees with it (`A` stored `down`, say)
is not necessarily a wrong mark. On several Mediterranean platforms (FMCY,
FNCM, FABB and others) most `A` records stored going down follow a `D`
record of the same place and depth a few minutes earlier, and look like
upcasts the producer stored sorted by depth. Some are from years whose files
have depth but no `PRES`, where ctddump takes the pressure from depth, so a
check that reads `PRES` alone misses them.

`pres_order_direction` crosses the same mark and stored order with
`checkpres`'s list of the records that step back in pressure, which gives
each record's mark (ctddump 0.39 on) and its first and last pressure. Its
counts are over the records `conversion_pressure_order` counts and add up
to its `n_reversed` and `n_non_monotonic` per dataset. A mark the stored
order agrees with (`A` stored `up`, `D` stored `down`) says which way the
record runs overall; it does not say why the pressure steps back on the
way. In the Arctic and Baltic regional products and CORA every such record
is `none`.

### Records and profiles

ctddump converts each source file to parquet keeping every record (one
`TIME` index in the NRT products, one `N_PROF` index in CORA) as a profile,
and `checkpres` counts those. `concat convert` then drops the observations
without a pressure, and numbers profiles by the dense rank of
`platform_code`, `profile_timestamp`, `longitude` and `latitude` within the
platform (ctddump 0.37.2, `src/concat.rs`): records of one platform with the
same time and position become one profile, whichever files they came from.
So `n_checked` less `n_converted` is the number of records joined to an
earlier one, as long as `n_no_pres` is 0. Nothing else is dropped at this
step.

`n_records` sums the record dimension each file's header lists
(`header/<stem>.yaml`, `N_PROF` before `TIME`). A record the per-file
conversion writes no row for (every observation missing) is in
`n_records` but neither checked nor without pressure: `n_unchecked`.

### Product dates

No ctddump report records the dates of the profiles `concat convert`
writes, and its parquet is not kept, so `conversion_dates` gives the dates
either side of it.

- **Declared** (`header/<stem>.yaml`). An NRT file states where it starts,
  in its `time_coverage_start` global attribute, and nothing where it ends;
  `declared_first` is the earliest. A CORA daily file is dated by its name
  (`CO_DMQCGL01_<YYYYMMDD>_PR_CT`), which gives both ends. A file with the
  attribute is dated by it, and a file with neither is not dated.
- **In the region** (`markdup`'s `<stem>.parquet` in `ctddump_dups`). The
  first and last profile after `clean` (`dropqc`, `dropna`, then the
  region's boxes) and before `dedup`.

The kept dates, `first_profile` and `last_profile` of each dataset in
`meta.json`, come from nrtqclib's output. A declared start earlier than the
region's first profile means the earliest profiles were dropped at
`clean`: a global file reaches outside the region, or a file's earliest
profiles fail `dropqc` or `dropna`.

### Matching profiles across products

Two profiles of different products are the same cast when they share a
date and their positions are within 0.001° in longitude and in latitude.
ctddump's own comparison rounds positions to 3 decimals instead, and since
the products rarely store a position to the same last digit, a pair either
side of a rounding boundary is missed: the tolerance finds 4% to 11% more
pairs than the rounding on this batch. Each profile is paired at most once,
closest in time first, and when the platform code is not part of the match
a partner on the same platform is preferred.

### Checking the duplicate groups

ctddump's `markdup` groups profiles on the date and positions within
0.001° alone. Each group is checked further, from the list and from the
observations in `markdup`'s parquet, where `is_dup` marks every member:

| Check | Values | Rule |
| --- | --- | --- |
| `time` | `same_second`, `within_minute`, `within_hour`, `same_date` | the spread of the members' `profile_timestamp`: 0 s, under 60 s, under 3600 s, more |
| `levels` | `same`, `differ` | whether every member has the same number of observations |
| `values` | `identical`, `close`, `near`, `different`, `not_compared` | members with the same number of levels, level by level in stored order (ctddump's sort by pressure): the spread (largest minus smallest) of pressure, temperature and salinity at each level. `identical`: every spread 0, a value missing in every member counting as equal; `close`: within 0.1 dbar, 0.001 °C and 0.001, allowing 1% for single precision; `near`: within 0.1 dbar, 0.01 °C and 0.01, as when one copy holds temperature or salinity to two decimals and another to three (products, regions and CORA may each round differently); `different`: more, or a value missing in some members only. `not_compared` when the levels differ |
| `position` | `equal`, `within` | whether every member has the same longitude and latitude |
| `whole_degree` | true, false | every member at whole degrees in both coordinates |
| `match` | `confirmed`, `same_time`, `candidate` | `confirmed`: `time` is `same_second` or `within_minute`, `values` `identical` or `close`; `same_time`: the rest at those times, `near` among them; `candidate`: the rest |

A group of three or more counts as `identical` or `close` only if all its
members agree. The classes and cuts are in `meta.json` under
`rules.duplicates`. The groups are read in chunks of about 5 million
observations, which keeps CORA Arctic's near 1.7 GB.

`conversion_dup_kept` says which member of each group reached nrtqclib's
output. ctddump states that `dedup` keeps the member with the most
observation rows in `markdup`'s parquet, ties going to the first to appear
there (ctddump 0.37.2, `src/dedup.rs`), and it keeps `platform_code` and
`profile_no`. The member's rows and first row are read from the parquet:

| `kept_by` | Rule |
| --- | --- |
| `most_obs` | The one member with the most observations. |
| `first_of_tied` | Of members tied on the most, the first in `markdup`'s row order. |
| `other` | Any other member: the stated rule did not hold. |
| `none` | No member is in the output. |
| `several` | More than one member is in the output. |

From ctddump 0.43.1 on, `dedup` removes only some members of a group and
keeps the rest, linked, and the list says which (`dup_drop`). The check is
then against that list, and `n_removed` counts the members it drops rather
than all but one:

| `kept_by` | Rule |
| --- | --- |
| `as_listed` | Exactly the members not dropped are in the output. |
| `kept_missing` | A member not dropped is missing from the output. |
| `dropped_present` | A member dropped is in the output. |

### Linked profiles and level marks

ctddump 0.43.1 keeps the profiles it links as the same cast stored again
(`record`) or under another platform code (`values`), and names the one
that stands for each group (`dup_keep`). Every table here and every page
reads the data with the linked profiles that do not stand for their group
left out, so each cast is compared once (`src/nrtqc_diff/linked.py`;
[`DATA_MODEL.md`](DATA_MODEL.md#linked-profiles-counted-once)).
`linked_profiles` is read from nrtqclib's output as written, before that,
and says how many were left out.

The same module sets aside the flags of a level without a value, which then
counts as no input flag everywhere: in the density inversion residual, the
item tables and the comparisons with CORA alike. `levels_bad_value` is read
with the flags still there, to say which producers flag Sea-Bird's marker
as good. It counts the levels after `clean` and `dedup`, in the profiles
compared; ctddump's own `report/convert/<stem>.bad_values.tsv` counts them
at `convert`, before the region filter, so its numbers are larger for the
global products.

`conversion_overlap_checks` applies the same checks to the casts two NRT
products of one region share (`n_matched_any_platform` of
`conversion_overlap`), each pair of products once: `time` from the time
between the two, `values` from nrtqclib's output, and `platform` whether
the two carry the same code.

### NRT and CORA

An NRT product carries real time QC and CORA delayed mode QC of the same
casts, so each NRT product is compared with the products of its region
configured as `data_mode: delayed`. Every NRT profile is filed under the
first coverage class that fits:

| Class | Rule |
| --- | --- |
| `outside_period` | Dated before CORA's first profile or after its last. Left out of the coverage. |
| `same_platform` | Matched with the platform code. |
| `other_platform` | Matched on date and place alone, among the profiles still unpaired on both sides. |
| `nearby` | Same platform and date within 0.01°: probably the same cast, not paired. |
| `platform_only` | The platform is in CORA, the cast is not. |
| `no_platform` | The platform is not in CORA. |

The coverage is `same_platform` plus `other_platform` over the profiles in
CORA's period. Those two classes are the pairs. A pair under another code
is often one instrument named two ways (an ice-tethered profiler by its own
number in one product and a WMO number in the other), and its two versions
are usually sampled at different levels, so `conversion_match` keeps the
classes apart.

### NRT flags against CORA's

Machine learning trains on delayed mode flags, so `cora_flags` sets the NRT
flags of a cast against CORA's for the same levels. A pair of the coverage
is compared level by level when:

1. the two copies hold the same number of observations;
2. for the variable, the NRT profile is `nrt`, as in the `items_` tables
   (delayed mode, estimated delayed mode, unknown and land profiles are
   left out);
3. every observation number of one copy is in the other, and the two
   pressures of each level agree within 0.1 dbar (`rules.cora` in
   `meta.json`), both missing counting as agreeing.

`cora_pairs` counts the pairs left after each condition, so the
observations compared can be traced back to the casts.

`nrtqclib_three_only` splits the levels by whether nrtqclib flags the NRT
copy bad and every check that failed on it is one of `rules.set_aside`
(density inversion, `temp_to_psal`, pressure increasing), as in
`n_agree_bad_set_aside` of `items_platforms`. Leaving those levels out of
both sides gives nrtqclib's agreement with CORA with the three set aside,
as the agreement with the producer is given; summed over the column, the
counts are those without it. The pairs are taken
in platform order, about two million levels at a time, and both products are
read for each chunk, keeping only its profiles' levels. The files are
sorted by platform, so a chunk reads only the row groups of its platforms.

### By platform

A few platforms can carry a product's result, so the tables behind the
agreement, the response to each test and the comparison with CORA are also
given per platform. Summed over the platforms, each gives its table again
(the response table over its clear bands).

- **`items_platforms`** holds, per platform and stored pressure order, the
  four agreement counts as run. A two by two table without nrtqclib's
  design choices needs, besides, the observations nrtqclib flags only
  through the checks in `rules.set_aside` of `meta.json` (density
  inversion, the temperature flag carried over to salinity, pressure
  increasing): at least one of them failed and no other check did. An
  observation flagged with no failing check recorded is never set aside.
  Leaving those out turns `n_agree_bad` into `n_agree_bad` less
  `n_agree_bad_set_aside`, and `n_nrtqclib_only` likewise; the other
  counts stay.
- **`items_response_platforms`** gives the failures of the clear bands of
  each test (`clear` in `response_tests` of `meta.json`) per platform,
  stored pressure order and band, and how many the input flags.
- **`cora_pairs_platforms` and `cora_flags_platforms`** split the CORA
  comparison by the NRT profile's platform. The flags are summed over the
  pressure bands to keep the table small.

## The figures

Each figure is written twice, as SVG for the site and PDF for the
manuscript, at a journal's double-column width of 174 mm. `setup.R` holds
the theme, the palettes and `save_figure()`.

| Script | Figures |
| --- | --- |
| `conversion.R` | `conversion_steps`, `conversion_data_mode`, `conversion_duplicates`, `conversion_pressure_order`, `conversion_coverage`, `conversion_coverage_years` |
| `upcasts.R` | `upcast_orders`, `upcast_status`, `upcast_tests` |
| `depth.R` | `depth_land_qc`, `depth_land_map`, `depth_elevation`, `depth_land_cause` |
| `input_flags.R` | `input_flags_shares` |
| `data_mode.R` | `dm_groups`, `dm_share`, `dm_threshold`, `dm_probable` |
| `flag_differences.R` | `items_status`, `items_attribution`, `items_combinations`, `items_depth`, `items_shape_original`, `items_shape_nrtqclib`, `items_response` |
| `classes.R` | `classes_shares` |

Agreement categories take the site's own colours, read from `meta.json`, so
a figure and the dashboard say the same thing in the same colour. Products
take three categorical slots checked to stay apart under colour vision
deficiency in every pairing, and the groups four more plus a neutral grey.
Where more series than that share a panel, colour carries the product and
line type the region rather than adding hues.

## The pages

`site/analyses-*.qmd`, under the Analyses menu. Each reads `meta.json` and
the tables with `assets/js/analyses.js`, shows the figures as images, and
draws its tables with the same `tableView` as the rest of the site. Prose on
the pages carries no counts: those are in the tables, so the text stays
true when the data changes.

If the analyses are not in `site/data`, as in the demo build, every page
says so instead of failing, and the site renders all the same.

The site is public. The pages describe what the data shows; anything
learned from code that is not public stays out of them.

## Publishing

`scripts/data_release.py publish` uploads everything under
`site/data/analyses/` with the rest of the build, each file named by its
path with `--` for `/` (`analyses--tables--dm_groups.csv`), and `fetch`
puts them back. Run `nrtqc-diff analyse` and `run_all.R` before publishing;
a release without them deploys pages that say the analyses were not
published.
