# Changelog

All notable changes to this project are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.29.2] - 2026-12-13

### Changed

- **Flag 7 is "nominal value"** on the Input QC flags page, as the
  Copernicus in situ products' user manual (CMEMS-INS-PUM-013-030-036,
  issue 2.1) names it. The page notes that the regional reports use the
  older EuroGOOS name, "in excess of quoted value".

## [0.29.1] - 2026-12-13

### Changed

- **Values stored to 0.1 are counted apart (A28).** `coarse_resolution`
  is a property of the data, not an issue: it may be the precision the
  instrument gives. It leaves `OTHER_ISSUES`, so the `other` row of
  `profile_issues` is the union of `density_falls`, `pressure_repeats`,
  `level_copies` and `bad_value` in every dataset, and it leaves the `any`
  union too. Its own row, its examples and its `strength` stay, and so do
  the class and the density inversion reason "Stored to 0.1". `meta.json`
  lists the unions as `rules.issues.other` and `rules.issues.any`, and the
  issues counted apart as `rules.issues.ungraded`. No table's name or
  columns change, so `analyses_format` stays 24.
- **Flag 7 counts as good (A29).** `DEFAULT_BAD_FLAG_VALUES` and the
  `bad_flag_values` of both configurations are `[3, 4, 6]`, as the
  Copernicus format treats 7. No count changes: flag 7 occurs in none of
  the inputs, in no QC column (time, position, pressure, depth,
  temperature, salinity) of any dataset, CORA included.

## [0.29.0] - 2026-12-10

### Added

- **`passes_merge_test`:** the merge test behind ctddump's interleaved
  passes settings, now an `analyse` step on the current data. Per product,
  500 profiles stored in order (40 to 2,000 levels) are tried as they are,
  merged with a denser smooth copy of themselves, with a copy 0.02, 0.05 or
  0.1 apart, and with the next cast of their platform within 3 h or 3 to
  24 h. Each is run through the zigzag test at six settings. One row per
  product, setting and kind: `n_tried`, `n_found`, `share`, and `chosen`
  for ctddump's setting (a = 0.02, m = 10, c = 0.5). The settings are in
  `meta.json` as `rules.passes.merge_test`. Adds `numpy` as a dependency.
- **`split_by_mark_unsorted`:** a cast told apart by the direction mark
  whose `D` record kept was itself stored out of order, filed apart as
  `upcast_dropped_unsorted` is for split records (`n_split_by_mark_unsorted`
  in `conversion_pressure_order`; `upcast_casts` and `upcast_platforms`
  count `n_kept_unsorted` for these casts too). `meta.json` maps each case
  to its out of order order in `rules.pres_order.unsorted_orders`.

### Fixed

- **A full cast whose profile ctddump marked `mixed` is no longer filed
  as its downcast.** ctddump's cast list names every full cast it found
  (`one_record`, `split_records`, ...), but since 0.41 a cast in one record
  is cut only when the record holds exactly a downcast and an upcast and
  each part keeps its variables; otherwise it stays one profile, marked
  `mixed`. A split cast's downcast record can likewise hold several passes
  itself. `analyse` filed these under the cast's order too
  (`upcast_trimmed`, "its downcast", and so on). They now have an order of
  their own, `cast_mixed` ("Full cast left whole, marked mixed"), decided
  before the others (so it holds every `kept_whole` cast too); profiles
  carry the case as `cast_case`, and `upcast_casts` counts them per case
  as `n_tested_mixed`. In mo_gl, `n_upcast_trimmed` falls from 114 to 10,
  and in Baltic NRT from 919 to 2. These profiles were already in the
  Merged passes group, so no comparison of flags changes.

### Changed

- **`dm_share_hist` and `dm_threshold` count only the profiles `dm_groups`
  files by data mode:** no merged passes and no upcasts (land was already
  left out), so their NRT profiles at the estimate's share equal the
  `estimated_delayed` group.
- **`markpass`'s step is labelled "Passes marked"** in `conversion_steps`.
  It drops nothing: the upcast of a full cast is a profile of its own from
  the merge (`concat convert`) on, so the profile count does not change at
  this step. The docs said it rose there; they are corrected.
- **`rules.pres_order.upcast_settings.upcast` in `meta.json` says what
  became of the upcasts:** `markpass`'s `keep` (ctddump 0.41 and later),
  where it gave `markpres`'s `drop`, which since 0.41 means only that the
  upcasts were marked. `markpres`'s value is kept as `markpres_upcast`.
- `analyses_format` 24.

## [0.28.0] - 2026-12-08

### Added

- **`profile_issues` has an `other` row** per product, CORA included: the
  profiles with at least one of the five issues of the whole profile that
  no other measure grades (`density_falls`, `pressure_repeats`,
  `level_copies`, `bad_value`, `coarse_resolution`), with the same columns
  as the others. A profile can have several, so the row is a union, not a
  sum. `meta.json` lists the five as `rules.issues.other`.
- **`n_original_none` in `profile_issues`:** the profiles with the issue
  whose producer flags no level bad, levels without a value included. The
  treatment columns read only the levels with a value, as the comparison
  does, so `n_neither + n_nrtqclib_only` misses a producer flag on a level
  without one, such as a level that held the -9.99e-29 marker.
- **`pres_order_direction`:** the records ctddump's `checkpres` lists as
  reversed or non-monotonic, by their `DIRECTION` mark (`A`, `D`, `U`,
  `fill`, `none`) and how they are stored (`down`, `up`, `flat`), per
  product. Summed per product they are `conversion_pressure_order`'s
  `n_reversed` and `n_non_monotonic`. The pressure order section of the
  Conversion page shows them by mark.
- **`examples_levels`:** every level of the example profiles named in the
  new `analyses.examples` setting, in the order the source file stores
  them, with the record's `DIRECTION` mark, ctddump's pass mark, pressure,
  temperature, salinity and both sides' flags. The `test_nrt`
  configuration names E01, E03, E07, E08, E09, E10 and E12 of
  `config/examples.tsv`, so a figure can draw them from a released table.

### Changed

- **`bad_value` reads "Missing values not declared as missing"** on the
  site (the issue, the class tag, the dashboard's fact and the Conversion
  page's section), the term the paper uses. The key stays `bad_value`.
- **`analyses_format` 23** (was 22), for the new tables and column.

## [0.27.1] - 2026-12-07

### Fixed

- **Every analysis table comes out in the same row order every run.** Ten
  tables (`classes`, `depth_land_original`, `dm_estimated_platforms`,
  `dm_share_hist`, `items_combinations`, `items_cube`, `items_status`,
  `linked_profiles`, `passes_items`, `passes_status`) held the same values
  from run to run but not always in the same order, since a grouping or a
  sort with ties leaves the order open. Each is now sorted on what matters
  to a reader and then on every other column, so two runs of the same batch
  give byte-identical files. The pages and figures sort for themselves, so
  nothing they show changes.
- **"Issues of the profile itself" shows small shares as they are.** The
  page formatted the table's shares, already rounded to four decimals, so
  95 of 294,954 profiles read 0.030% rather than 0.032%. Both shares are
  now worked out from the counts.
- **The 0.26.1 entry below understated what it fixed.** The number of
  pairs moved by a few, but which copy of a cast was paired moved far
  more: in Mediterranean NRT global the pairs holding the same levels went
  from 66,444 (`data-2026-12-06`) and 66,375 (`data-2026-12-07`) to
  71,858, out of about 73,820 pairs each time, and `cora_pairs` and
  `cora_flags` moved with them. The ties between copies were the whole
  cause: the old code with the new tie-break alone gives the same 71,858.
  Which tied copy is chosen decides between 60,875 and 71,898 pairs with
  the same levels; the lowest platform code and profile number comes
  within 40 of the most.

## [0.27.0] - 2026-12-06

### Added

- **Profile issues** (`analyses_format` 22): `profile_issues` counts,
  per product, every compared profile with an issue of the profile as a
  whole, flagged or not: linked to other profiles of the same cast, merged
  passes, an upcast, a position on land, density falling with depth,
  repeated pressures, copied levels, Sea-Bird's bad value, values stored to
  0.1. Each is split by how the flags treat the profile: no level flagged
  by either side, by the producer only, by nrtqclib only, or by both.
  `profile_issue_examples` gives the strongest examples of each, both
  those no side flags and those some side does. The issues are taken from
  the classes' measures over all compared profiles, in `analyse`; the
  build and its files are unchanged. The "Why the flags differ" page shows
  the counts, and `meta.json` records the issues under `rules.issues`.

## [0.26.1] - 2026-12-06

### Fixed

- **The NRT to CORA matching gives the same pairs every run.** Copies of
  one cast tie on time and position, and the order the candidates came
  back in decided between them, which changed from run to run:
  `conversion_match`, `conversion_coverage`, `conversion_overlap`,
  `cora_pairs` and `cora_flags` moved by a few pairs between builds of the
  same batch (Mediterranean NRT global: 73,823 or 73,825 pairs). Ties now
  go to the lowest platform code and profile number on each side.

## [0.26.0] - 2026-12-06

### Added

- **A producer-side class, "Small inversions"** (`small_inversions`): most
  of the producer's one-sided levels sit on a density inversion of at
  least 0.0045 kg/m³ per dbar to the level above or below, and at most 5%
  of the levels both sides call good do. In the global NRT products and
  CORA, mostly on ship CTDs, the producer flags both levels of every
  inversion from about 0.005 kg/m³ per dbar, whatever the level spacing,
  where nrtqclib's test needs 0.03 kg/m³ between levels. The rule comes
  after "Surface or bottom" and before "Probably bad", so it takes
  profiles from "Probably bad" and "Isolated levels" as well as from
  "Unexplained". Its two thresholds are `small_min` and `small_good_max`
  in the `classes` section. No format changes: the class is a new value
  of `original_class`, and `meta.json` lists it under `rules.classes`.

## [0.25.0] - 2026-12-06

### Added

- **Profile classes** (`data_format` 10, `analyses_format` 21): every
  published profile gets a class per side, saying why nrtqclib alone
  (`nrtqclib_class`) and why the producer alone (`original_class`) flags
  levels of it, by the first rule that holds: broken values named in the
  configuration, the other variable bad at those levels, merged passes,
  an upcast, density falling with depth, pressure problems, repeated
  levels, nrtqclib's regional or global range, the whole profile, values
  stored to 0.1, sparse levels, the surface or bottom only, flagged
  probably bad, failing within the products' own margin, density
  inversions in steep gradients, within reach of nrtqclib's spike or
  gradient test, a few isolated levels, or unexplained. With them
  `nrtqclib_test` (the test behind most of nrtqclib's one-sided levels),
  `merged_by` (what shows merged passes: ctddump's mark, its branch and
  pressure density measures by thresholds of our own, or nrtqclib's flags
  flipping from level to level) and `profile_tags` (every issue found).
  No flag changes. `nrtqc-diff analyse` writes `classes`, `classes_tags`,
  `classes_platforms`, and `classes_labelled` and `classes_validation`
  against the 234 profiles labelled by eye, now in
  `config/profile_labels.tsv`, and prints each side's unexplained share.
- **A `classes` section in the configuration**: the named platforms and
  profiles, the labels file, and any threshold of the rules
  (`ClassRules`). The `inversions` section is still read.
- **`nrtqc-diff analyse -d`** reads a build written elsewhere.
- **The classes on the site**: the profile facts name both sides' classes,
  with the test behind nrtqclib's or what showed merged passes, and the
  other issues found; the dashboard's sidebar lists the profiles of one
  class ("Why they differ"); a new Analyses page, "Why the flags differ",
  has the rules, each class's share per product (`classes.R`), the
  issues found together, the platforms behind a class and the labelled
  profiles.

### Changed

- **`nrtqc-diff analyse` reads the published profiles**, so it runs after
  `nrtqc-diff build` with the same configuration, and stops on a build of
  another `data_format`. Its own density inversion pass is gone.
- **The density inversion reasons are decided in the classes' pass**, one
  pass per dataset in the build. The density fall now leaves out the
  levels both sides flag. `profiles.parquet` carries `n_good_temp` and
  `n_inversion_flagged`, which the residual is decided on, and
  `inversions_review_profiles` carries the profile's class, `merged_by`
  and tags in place of three of its measures.

## [0.24.0] - 2026-12-04

### Added

- **Density inversion reasons** (`data_format` 8, `analyses_format` 19):
  every profile at sea that ctddump leaves as a downcast, with a level
  nrtqclib alone flags for density inversion, gets a reason from its values
  (`inversion_reason`, with `n_inversions`): broken values named in the
  configuration (`inversions.platforms`, `inversions.profiles`), density
  falling from the top to the bottom, values stored to 0.1, sparse levels,
  a few isolated inversions, or to review. The profile facts show it on
  every page of the dashboard, and mark a profile to review. Set against
  234 profiles labelled by eye: 19 of the 22 merges go to review.
- **The residual on the Analyses:** the Merged passes and upcasts page
  counts the profiles nrtqclib alone flags 20% or more of, by reason, and
  lists the platforms with profiles to review (`inversions_reasons`,
  `inversions_review`, `inversions_review_profiles`). `analyse` prints the
  residual and the number to review, which `docs/RELEASING.md` now asks to
  be read before publishing data.
- **Example profiles:** `config/examples.tsv` names 31 profiles that show
  the issues found (pressure order, copies, direction marks, values flagged
  good, the density threshold, platform codes), with the source records
  each was made from, and `scripts/extract_examples.py` pulls those records
  from ctddump's per-file Parquet, before the merge and the sort, for
  figures.
- **ctddump 0.43.1's links and level marks** (`data_format` 9,
  `analyses_format` 20): the profile facts say when a profile stands for a
  group of linked profiles and how many were left out (`dup_reason`,
  `n_dup_left_out`), and count its repeated levels (`n_obs_dup_copy`,
  `n_obs_dup_pres`) and the levels whose source held Sea-Bird's bad value
  (`n_bad_value`). The catalog counts both per dataset (`links`,
  `values_missing`). The Data conversion page gains tables of the linked
  profiles and ctddump's pairs by reason (`linked_profiles`,
  `linked_pairs`), the repeated levels (`levels_repeated`,
  `levels_repeated_platforms`) and the bad value by platform and input flag
  (`levels_bad_value`).

### Changed

- **Each linked group is compared once.** ctddump 0.43.1 keeps the
  profiles it links as the same cast stored again or under another code;
  the build and the analyses leave out those that do not stand for their
  group (`is_dup` true, `dup_keep` false), so a cast is not counted twice.
- **A level without a value counts as no input flag,** whatever its flags
  say: its input flag, nrtqclib's flag and its tests' flags are set aside
  when the data is read. Before, a missing value with a producer flag
  counted as agreement or disagreement, as on the levels ctddump 0.43.1
  sets missing where the source held Sea-Bird's bad value.
- **The duplicate checks read what ctddump drops** (`dup_drop`) from
  0.43.1 on: `n_removed` counts those members, and `conversion_dup_kept`
  checks the output against them (`as_listed`, `kept_missing`,
  `dropped_present`). The Data conversion page describes the four reasons.
- The batch is the chain on ctddump 0.43.1.

## [0.23.1] - 2026-12-03

### Fixed

- **The Analyses pages refused their tables:** 0.23.0's `analyse` writes
  `analyses_format` 18, but `analyses.js` still read 17, so every Analyses
  page said the tables were of another format. The site now reads 18, and
  a test keeps the two equal. The data release (`data-2026-12-03`) is
  unchanged.

## [0.23.0] - 2026-12-03

### Added

- **Pass errors and warnings** (`data_format` 7): ctddump 0.42's
  `pass_severity` and `pass_reason` are published with each profile and
  shown in the profile facts on every page of the dashboard, in words from
  the catalog's new `pass_reasons`: every merged profile is an error, with
  the reason the file's `DIRECTION` marks fail to describe its passes (for
  five of the eight products, no such variable at all), and a downcast or
  upcast whose marks are wrong or missing gets a warning.
- **The stored order on the Values page:** the observation files carry
  ctddump 0.42's `src_profile_no` and `src_observation_no`, so the Values
  page joins the levels in the order the source file stores them, record
  by record with a break between records, instead of pressure order.
- **The same on the Analyses** (`analyses_format` 18): the Merged passes
  and upcasts page describes ctddump 0.42's two new tests, `branches` and
  `dense`, counts them per product and platform, and gains a section on
  the passes the files do not describe, with `passes_severity` (errors and
  warnings by reason) and `direction_files` (the source files with and
  without a `DIRECTION` variable). `passes_platforms` gains `n_branches`,
  `n_dense`, `n_error` and `n_warning`, and `passes_settings` the new
  tests' settings and counts. `direction_marks` tells a fill value
  (`fill`) from a file without the variable (`none`).

### Changed

- The batch's provenance is ctddump 0.42.0 (10.5281/zenodo.24760089), with
  seastamp 0.19.1 and nrtqclib 0.1.7 as before.

## [0.22.0] - 2026-12-02

### Added

- **Values**, a third page of the dashboard after Plots and Tables: the
  selected profile's temperature and salinity as lines joining the levels
  in order, with no QC flags, on one shared pressure axis whose zoom
  refits each column's values to the depths on screen, and the
  profile's group and pass marks in the facts above. It shows what the
  values do, such as two passes merged into one profile. The levels follow
  `src_observation_no`, the order the input file stored them in, when the
  observations carry it, and `observation_no` (pressure order) until then.
  The Plots and Values pages share one fetch of the observations.

## [0.21.0] - 2026-12-02

### Added

- **Merged passes and Upcast groups** (`data_format` 6): ctddump 0.41's
  pass mark files a profile holding two or more passes (`cast_pass`
  `mixed`) as "Merged passes" and an upcast kept as a profile of its own
  (`up`) as "Upcast", after land and before the data mode groups, so the
  other groups compare downcasts only. `profiles.parquet` gains `cast_pass`
  and `mixed_by`, the catalog's `data_mode` gains `cast_pass_column`,
  `mixed_by_column` and `mixed_tests`, and the profile facts say which
  tests found a profile's merged passes. An input from ctddump before 0.41
  has neither group.
- **The same groups in the Analyses** (`analyses_format` 17): `mixed` and
  `up` after `land` in every table's groups, so the item comparisons over
  `nrt` profiles hold downcasts only. ctddump 0.41's reports are read:
  `conversion_steps` gains `markpass` in place of `droppres`, and the cast
  lists come from `clean/markpass/<stem>.casts.*.tsv`. A cast split by the
  direction mark is a new case and order, `split_by_mark`, and an upcast
  kept apart a new order, `upcast_apart` (`n_split_by_mark`,
  `n_upcast_apart` in `conversion_pressure_order`).
- **Merged passes and upcasts**, a new Analyses page: how many profiles
  ctddump marks per product, test and platform, what its tests measured,
  how nrtqclib's flags fall on merged passes and upcasts against
  downcasts, the NRT comparison with and without them, and each climb
  against its own dive. New tables `passes_profiles`, `passes_platforms`,
  `passes_status`, `passes_items`, `passes_settings` and `passes_measures`,
  `rules.passes` in `meta.json`, and the figures `passes_tests` and
  `passes_pairs`.

### Changed

- The cast list and the pressure order list are matched to the profile
  that is not an upcast: a downcast and the upcast ctddump 0.41 keeps apart
  share file, time and position. The Pressure order and upcasts page says
  what 0.41 does instead of dropping, and its "Levels dropped" columns are
  "Upcast levels".
- The Direction marks section of the Pressure order and upcasts page, and
  `docs/ANALYSES.md`, say that "A stored down" is a mark against the stored
  order, not a wrong mark: most such records look like upcasts stored
  sorted by depth.

## [0.20.0] - 2026-11-30

### Added

- **Direction marks** (`analyses_format` 16): `direction_marks`, ctddump
  0.39's records by their `DIRECTION` mark (`A`, `D`, `U`, `none`), how
  they are stored and `markpres`'s class, per product and platform, over
  whole files. A section on the Pressure order and upcasts page.
- **The downcast kept of a split cast**: `pres_order` gains
  `upcast_dropped_unsorted`, a split cast whose downcast record kept was
  itself stored out of order (it is in the pressure order list);
  `upcast_dropped` is now the split casts whose downcast was stored in
  order. `upcast_casts` gains `n_kept_unsorted`, `kept_decrease_median`,
  `n_files_kept_unsorted`, `n_tested_kept_unsorted` and
  `n_obs_tested_kept_unsorted`, `conversion_pressure_order` gains
  `n_upcast_dropped_unsorted`, and `rules.pres_order` in `meta.json` gains
  `cast_order_values`, `unsorted_downcast_order` and `case_labels`.

### Changed

- The label of `upcast_dropped` is now "Down and up records, downcast in
  order".

## [0.19.0] - 2026-11-30

### Added

- **Full casts in the stored pressure order** (`analyses_format` 15):
  ctddump 0.38 keeps the downcast of a full down-and-up cast and drops its
  upcast. `pres_order` gains four orders from `droppres`'s list of casts,
  which take precedence over the pressure order list: `upcast_trimmed` (a
  cast in one record), `upcast_dropped` (a cast split over records),
  `upcast_only` (upcast records only, kept and sorted) and `kept_whole`
  (both passes kept, because the upcast holds the only temperature or
  salinity). A cast is matched to nrtqclib's output on platform, time to
  the second and position, one to one.
- `upcast_casts` (the casts per case, over whole files, in the cleaned data
  and tested), `upcast_settings` (the counts at other settings of the
  check), `upcast_platforms` (the casts per platform) and
  `pres_order_profiles` (every profile tested, per order).
  `conversion_pressure_order` gains `n_upcast_trimmed`, `n_upcast_dropped`,
  `n_upcast_only` and `n_kept_whole`, and `rules.pres_order` in `meta.json`
  gains `cast_orders` and `upcast_settings`.
- **Pressure order and upcasts**, a new page under Analyses, with the
  figures `upcast_orders`, `upcast_status` and `upcast_tests`
  (`analysis/R/upcasts.R`).

### Changed

- `conversion_steps` follows ctddump 0.38's steps when its `droppres`
  reports are there: `convert`, `dropqc`, `filter`, `droppres`, `dropna`,
  `dedup`. Without them, the steps of earlier versions are read as before.
  The `conversion_steps` figure shows observations beside profiles, since
  `droppres` drops levels only.

## [0.18.0] - 2026-11-18

### Added

- **nrtqclib against CORA with three checks set aside**
  (`analyses_format` 14): `cora_flags` and `cora_flags_platforms` gain
  `nrtqclib_three_only`, true where nrtqclib flags the NRT copy bad and
  every check that failed on it is density inversion, `temp_to_psal` or
  pressure increasing. Summed over it, both tables are unchanged.
- **The regional range and digit rollover in `items_response`** and
  `items_response_platforms`, for temperature and salinity. The regional
  range is banded by how far outside the dataset's regional limits, read
  from the nrtqclib configuration, over values inside the global range;
  the digit rollover by the jump from the level before as a multiple of
  nrtqclib's threshold, over levels both inside the global range.
- `response_tests` in `meta.json` can give clear bands per variable
  (`clear_by_variable`): the regional range's salinity failures are at
  most 1 outside, so its clear band is 0.5 to 1.

## [0.17.0] - 2026-11-17

### Added

- **The stored pressure order** (`analyses_format` 13): `items_cube` and
  `items_response` gain `pres_order`, how each profile nrtqclib tested was
  stored in its source files before ctddump merged and sorted it by
  pressure (`monotonic`, `reversed`, `non_monotonic`, or `merged` from
  several source profiles). It comes from matching ctddump's `checkpres`
  profile list to nrtqclib's output on file, platform, time and position.
  Summed over `pres_order`, both tables are unchanged.
- `conversion_pressure_order` gains `n_reversed_matched`,
  `n_non_monotonic_matched` and `n_merged`.
- New tables `pressure_repeats` and `pressure_repeat_platforms`: the
  repeated pressures behind band 1 of `pressure_increasing`, split into
  copied levels and repeats with other values, by stored order, with the
  profiles and platforms holding them.
- The bands table of the Flag differences page shows how each row's
  profiles were stored.
- **The duplicate groups checked against time and values**: new table
  `conversion_dup_checks` classes each of ctddump's duplicate groups by the
  spread of its timestamps, whether its members hold the same number of
  levels, how their pressure, temperature and salinity compare level by
  level (`identical`, `close`, `near`, `different`), whether their positions are
  equal, and whether they sit at whole degrees. `conversion_dup_kinds` and
  `conversion_dup_sizes` gain `match` (`confirmed`, `same_time`,
  `candidate`); summed over it they are unchanged. The cuts are in
  `meta.json` under `rules.duplicates`.
- New table `conversion_overlap_checks`: the casts two NRT products of one
  region share, checked the same way from nrtqclib's output.
- New table `conversion_records`: why ctddump's `checkpres` counts more
  profiles than `convert`. Each record of a source file is a profile until
  `concat convert` joins the records of one platform, time and position;
  the table gives the records, those checked, the profiles after the merge
  and the records joined.
- **Results by platform**: `items_platforms` gains `pres_order` and the
  observations nrtqclib flags only through the checks set aside
  (`n_agree_bad_set_aside`, `n_nrtqclib_only_set_aside`; the checks are in
  `rules.set_aside` of `meta.json`); summed over `pres_order`, the other
  columns are unchanged. New tables `items_response_platforms` (the clear
  failures of each test per platform), `cora_pairs_platforms` and
  `cora_flags_platforms` (the CORA comparison per NRT platform).
- New table `conversion_dates`: the dates each product covers either side
  of ctddump's `convert`, which records none: the first date the source
  files declare (and the last, for CORA's daily files) and the first and
  last profile in the region before `dedup`.
- New table `conversion_dup_kept`: which member of each duplicate group
  reached nrtqclib's output, against ctddump's rule (most observations,
  then first to appear).
- `meta.json` gains `nrtqc_parameters`: the tests and parameters of each
  nrtqclib `qc_item_set` a dataset ran and which set each ran, read from
  the batch's nrtqclib configuration without its paths; and ctddump's
  region boxes, from the new `provenance.regions` section, with the
  profiles of each dataset outside its region (none expected; `analyse`
  warns otherwise).

## [0.16.0] - 2026-11-12

### Added

- **Provenance in `meta.json`**: an optional `provenance` section of the
  configuration (the tools and their versions, the reference data, and the
  Copernicus Marine products with their dataset versions and DOIs) is copied
  into `meta.json`, with the nrtqclib configuration recorded as its SHA-256
  checksum. Each dataset also gets the dates of its first and last profile.
  `config/test_nrt.yaml` records the batch rerun with ctddump 0.37.2,
  seastamp 0.19.1, nrtqclib 0.1.7 and aiqclib 0.15.2 (nrtqclib's dependency
  that implements the QC tests).

### Changed

- The Flag differences in NRT page gives the global products' agreement
  with CORA from the rerun: the producer's kappa is 0.68 to 0.99, where it
  was 0.64 to 0.88. With tied pressures kept in source order, the NRT and
  CORA copies of a cast line up level for level, and most of the earlier
  disagreement in the Mediterranean global product goes.

### Fixed

- `config/test_nrt.yaml` pointed `ctddump_dups` at a folder that does not
  exist, so the duplicate tables would have been left out without a
  warning; it now reads `ctddump/dedup/markdup`, where ctddump writes them.

## [0.15.0] - 2026-11-12

### Added

- **`cora_flags` and `cora_pairs`**: the NRT flags of a cast set against
  CORA's for the same levels. For each pair of the NRT and CORA coverage
  whose copies hold the same levels at the same pressures (within 0.1
  dbar), on the NRT profiles of each variable, the observations are
  counted by the producer's NRT flag, nrtqclib's on the NRT copy, CORA's,
  and nrtqclib's on the CORA copy, by pressure band. `cora_pairs` counts
  the pairs through each condition. The Flag differences in NRT page has a
  section on them.

## [0.14.0] - 2026-11-12

### Added

- **`density_threshold` and `density_platforms`**: the density inversions
  of `items_response` counted again by platform group (ice-tethered
  profilers, `ITP-` and `TOP-`, against the rest), in finer bands around
  0.05 kg/m³ with the deeper and upper level's flags apart, and per
  platform with its level spacing. They show where a product runs its
  density test on some platforms only, which throwaway scripts showed
  before. The Flag differences in NRT page has a section on them.

## [0.13.0] - 2026-11-12

### Added

- **Frozen profile in `items_response`**: the test all three regional
  centres list and nrtqclib does not run. Each NRT profile at sea is set
  against the same platform's previous one at another time, and banded as
  different, within the Argo test's limits, or an exact repeat, the one
  clear failure. Only profiles inside the global range and not one value
  throughout are measured, as for stuck value. The Flag differences in NRT
  page shows it under the frozen profile row of the regional table and in
  the `items_response` figure: none of the products flags an exact repeat.

## [0.12.0] - 2026-11-11

### Added

- **Where the dropped profiles were**: `conversion_dropqc` and
  `conversion_dropqc_platforms` count the profiles ctddump's `dropqc` step
  dropped and place those of fixed platforms with the batch's stamp of the
  platform's one point, at sea or on land by the Depth page's rule and
  causes. Profiles of moving platforms stay unplaced: the reports give no
  position for each.

## [0.11.1] - 2026-11-10

### Changed

- **The Zenodo DOI**: the concept DOI `10.5281/zenodo.24094695`, which always
  resolves to the latest release, is in `CITATION.cff`, in a badge at
  the top of the README and in a new Citing section there.
  `docs/RELEASING.md` records it, and why the webhook shows 409 after a
  release.

## [0.11.0] - 2026-11-10

### Added

- **`CITATION.cff`**, with the repository connected to Zenodo: each
  published GitHub Release is archived there with a DOI, starting with
  this one. `docs/RELEASING.md` describes the extra steps.
- **Pressure order**, a section of Data conversion on ctddump's new
  pressure order check: ctddump sorts each profile by pressure when it
  merges the converted files, and the section gives, per product, the
  source profiles stored bottom up (reversed) or going down and up again
  (non-monotonic), in a figure and a table, and what the sort means for
  nrtqclib's pressure increasing, spike, gradient and density inversion
  tests. New table and figure `conversion_pressure_order`, read from
  ctddump's `checkpres` summaries (ctddump 0.37 or later); without them the
  section says the reports are missing. The flag pages and docs no longer
  say the data keep the recorded order.

### Changed

- **Density inversion as the regional flags show it.** The Flag
  differences in NRT and Flagged only by nrtqclib pages now say what the
  Arctic and Baltic inputs actually do, rather than the 0.05 kg/m³ per
  dbar the centres give: the Arctic input flags the deeper level at
  0.05 kg/m³ between levels of potential density, on ice-tethered
  profilers only, and the Baltic input shows a test on a few platforms
  only. `docs/REGIONAL_QC.md` records the check behind it. nrtqclib's
  default of 0.03 kg/m³ is unchanged.
- **NRT, CORA and overlap**, a page of its own after Data conversion: the
  coverage of each NRT product in CORA, the pairs of the same cast, and
  the overlap between the regional and global NRT products move there from
  Data conversion, which now follows ctddump's steps only. Other
  parameters moves up beside The source files.

## [0.10.0] - 2026-11-09

### Added

- **What the input flags show**, a section of Flag differences in NRT that
  checks the regional centres' answers against their flags. Each failure of
  nrtqclib's global range, spike, gradient, stuck value, density inversion
  and pressure increasing tests is measured again from the values and
  banded by how far past the threshold it is, and the share of each band
  the input flags is counted: a producer running the test flags nearly all
  of the clear failures. The claims table is now drawn from one shared
  module (`site/assets/js/regional.js`), with what the flags show under
  each answer. New table `items_response` and figure `items_response`;
  `analyses_format` is 12. The run takes about a minute longer.
- **Flagged only by the input** and **Flagged only by nrtqclib** pages, split
  from Flag differences in NRT, which keeps the comparison of the two sides.
  The summary page opens with which tests each regional centre says it runs
  beside nrtqclib's checks. The input page places each observation only the
  input flags in its profile (the whole profile, a stretch at the top or the
  bottom, a single level or several inside) and sets it against the tests
  the producers run that nrtqclib does not have (frozen profile, the
  Baltic's checks on the whole profile). The nrtqclib page adds, per check,
  whether the regional producer runs the same test, the share of what only
  nrtqclib flags it accounts for, and how two implementations of one test
  can differ. New table `items_shape` and figures `items_shape_original` and
  `items_shape_nrtqclib`; `analyses_format` is 11.
- The frozen profile test, listed by every regional centre, leaves no sign
  in the input flags: identical profiles of one platform hours apart are
  flagged all or none, and exact repeats of a platform's previous profile
  are hardly flagged. The Flagged only by the input page says so instead of
  suggesting the test lies behind whole flagged profiles, and the Data
  conversion page notes that the duplicate step matches on the day, so a
  platform's separate casts at one place that day are reduced to one.

- An **Input QC flags** page in the Analyses menu, after Depth: every
  observation of each product counted by its input flag value, for
  temperature and salinity, with a link to the matching page of the
  Arctic, Baltic and Mediterranean summary reports. A second table counts
  the observations the way those reports do (no flag filed under 9, profiles
  without a position flag left out), and with that rule the counts match
  theirs. `nrtqc-diff analyse` writes the new `input_flags` table and
  `analysis/R/input_flags.R` draws its figure; `analyses_format` is 9.
- A **Probably good and probably bad** page, after Delayed mode in NRT
  products, whose groups it uses: for input flags 2 and 3, the data mode of the observation
  itself, the group of its profile, how much of the profile carries the
  flag, how often nrtqclib flags the same observation bad, and which of its
  checks do, with a figure summing it up: where each flag's observations
  end up, in declared or estimated delayed mode profiles or in NRT ones
  with or without nrtqclib. New tables `dm_probable_obs` and
  `dm_probable_profiles`; `analyses_format` is 10.

### Changed

- The Flagged only by nrtqclib page no longer says the global producers
  sort profiles by pressure: no profile in these data goes shallower, so
  every failure of pressure increasing is a repeated pressure, which the
  Mediterranean global producer flags in its pressure flag.
- The About page says plainly that profiles neither source flags are not
  published, what counts as flagged for each source (an input value the
  build counts as an anomaly; an `nrtqclib` flag above 1), that a profile
  whose input flags are only usable or missing values is left out too
  when `nrtqclib` passes it, and that the Analyses pages are computed from
  every profile instead.
- The Summary and Platforms pages give the disagreements as percentages of
  the published observations instead of rates per 1,000, as the Delayed mode
  in NRT products page does. So do the Flag differences pages and their
  figures. A share under 1% keeps two significant digits
  (0.35%), so a small one does not round to 0.0%.
- The threshold figure on the Delayed mode in NRT products page has one
  panel per product and variable, each with a single line: the profiles
  the rule would estimate at each threshold, from zero, with the threshold
  in use marked. It used to draw every product of a region in one panel,
  with the declared delayed mode profiles as a second set of lines, which
  took two legends to read; those profiles are now in the table and the
  text alone.
- The same page states the threshold that defines the estimated delayed
  mode profiles, 60%, at the head of its rule, in a box near the top, and
  says that every page, the dashboard included, uses it while the other
  thresholds on the page are for comparison only.

## [0.9.1] - 2026-11-08

### Changed

- The Pages workflow uses `actions/checkout` v7 and `astral-sh/setup-uv`
  v10.3.3, which run on Node 24. GitHub had been forcing the old versions,
  written for the deprecated Node 20, onto Node 24 with a warning. setup-uv
  no longer publishes major version tags, so it is pinned to the release.

## [0.9.0] - 2026-11-08

### Added

- **Analyses pages**, under a new Analyses menu between Platforms and About:
  Data conversion (what ctddump kept at each step), Depth (profiles the
  bathymetry puts on land, and what the input's QC said about them), Delayed
  mode in NRT products (with a new estimated delayed mode group for NRT
  profiles whose flags look like an operator's), and Flag differences in NRT (which
  nrtqclib checks account for the disagreements, over NRT profiles at sea).
- `nrtqc-diff analyse` writes the tables behind them from the NRT QC output
  and the ctddump and seastamp reports, and `analysis/run_all.R` draws the
  figures in R with ggplot2, as SVG for the site and PDF for a manuscript.
  See `docs/ANALYSES.md`.
- An optional `analyses` section in the build configuration, and a `source`
  key per dataset naming its ctddump and seastamp file stem.
- `scripts/data_release.py` publishes and fetches `site/data/analyses/` with
  the rest of the data, when it is there.
- The Data conversion page splits ctddump's duplicates into those within one
  platform, those across platforms, and groups that are both (from its `.dups.tsv` lists, named by
  `analyses.ctddump_dups`), and matches the products of a region on date
  and place with and without the platform code.
- The Data conversion page asks how much of each NRT product the CORA of
  its region holds: every NRT profile in CORA's period is filed as found
  under the same platform code, found under another, nearby, on a platform
  CORA has, or on a platform it lacks, overall and year by year. The pairs
  found are then checked for the same number of observations. Profiles are
  matched within 0.001°
  rather than on rounded positions, which ctddump's rounding splits at a
  boundary.

- The Depth page sorts the land profiles by likely cause: a position in
  whole degrees, at the shore (at most 5 m up and 1 km from the coast),
  low but further from the coast, or higher, a wrong position. It replaces
  the scatter of height against distance to the coast.
- The Delayed mode in NRT products page leaves profiles on land out of its
  groups table and figure, which now cover the profiles at sea only.
- Estimated delayed mode is decided per variable: a profile whose salinity
  looks reworked by an operator leaves the salinity comparison and stays in
  the temperature one. The Delayed mode in NRT products page and the Flag
  differences page show the two variables apart.
- The dashboard and the other main pages file a profile as delayed mode
  when the flags of its temperature or salinity are estimated to be an
  operator's, by the rule the analyses use. The group is now called
  "Delayed mode", `profiles.parquet` has an `estimated_from` column naming
  the variables, the profile panel says so, and the catalog counts the
  estimated profiles. As in the analyses, a profile on land is not
  estimated. A data mode group no product has a profile in, such as "Data
  mode unknown" on the current batch, is no longer offered. The rule moves
  from `analyses.estimated_delayed` to `data_mode.estimated`, and
  `data_format` is 3.
- A new "On land" group on the dashboard, Summary and Platforms: profiles
  the bathymetry puts at or above sea level, decided before the data mode
  as in the analyses, so the other groups hold profiles at sea only. The
  choice is now called "Group", the profile panel gives a land profile's
  data mode, and `data_format` is 4.
- The profiles estimated to be delayed mode are a group of their own,
  "Estimated delayed mode", rather than part of "Delayed mode", which now
  holds only the profiles whose files declare it, and CORA. The estimate is
  a guess from the flags, so a reader can now look at it alone. The catalog
  counts it as `estimated_delayed` in `modes` instead of
  `n_profiles_estimated`, and `data_format` is 5.
- The preview server, `scripts/serve_static.py`, asks the browser to
  revalidate every file, so a reload after a new render no longer runs the
  old scripts.
- The NRT and delayed mode page is now called "Delayed mode in NRT
  products" and leaves CORA out. CORA is filed whole as delayed mode, so
  none of its profiles can be estimated; it only added rows that were all
  delayed mode. The `dm_` tables skip every dataset configured whole under
  one data mode.
- Its section on what the estimate changes is now one table per product and
  variable: the share of observations flagged by the input alone, as a
  percentage, with the estimated profiles counted as NRT and without them,
  and how many of those flags the estimated profiles held. It replaces the
  rates per 1,000 of each group, which had to be combined by hand.
- The estimated delayed mode rule needs 10 observations with a usable input
  flag instead of 5. With 5, three flagged values of five made exactly 60%,
  and many short profiles, most from a few ice-tethered profilers, sat on
  the threshold. They held few of the flags the estimate takes out of NRT.
  The page no longer says the count barely moves across the threshold
  everywhere: in some products it falls steadily.
- `docs/REGIONAL_QC.md`: the NRT QC tests the Arctic, Baltic and
  Mediterranean regional centres run, how the data bear them out, and why
  they do not describe the global product.
- `docs/NC2PARQUET.md` compares the NRT QC tests of the earlier `nc2parquet`
  scripts with the `nrtqclib` QC items: which items each implements, how the
  logic differs, and defects found in `nc2parquet`. It is documentation for
  the repository and is not part of the site.

### Changed

- The Pages workflow uses `actions/upload-pages-artifact` v5 and
  `actions/deploy-pages` v5. With v4, both deploys of 0.8.0 timed out: the
  deployment status came back empty for ten minutes.

### Fixed

- An empty data mode at a level where the parameter has no value no longer
  files a profile as "data mode unknown". ctddump leaves the data mode empty
  wherever the value is, so such a profile is NRT if the rest of it is.

## [0.8.0] - 2026-11-07

### Changed

- The input is now `nrtqclib` NRT QC output, built from ctddump, rather than
  `aiqclib` output, and the site names `nrtqclib` throughout. The published
  agreement category `aiqclib_only` is now `nrtqclib_only`.
- **Data format 2.** Data published by an earlier version will not deploy;
  rebuild it with `nrtqc-diff build`.
- The configuration has a required `data_mode` section naming the data mode
  columns (`temp_dm`, `psal_dm`, `pres_dm`) and the values that mean delayed
  mode (`D` by default).

### Added

- Profiles are split by **data mode**. A profile with at least one delayed
  mode observation, in temperature, salinity or pressure, is published as
  "Contains delayed mode", since a delayed mode input flag is likely to be an
  operator's decision rather than an automated one. One with no delayed
  observation but an empty data mode, which ctddump writes when the file
  gives no usable mode, is "Data mode unknown", and only the rest are "NRT
  only". Every page has the choice, NRT only by default, and "All profiles"
  puts the groups back together.
- A dataset's configuration can file all of its profiles under one data mode
  group with `data_mode`. The CORA datasets are filed as delayed mode: CORA's
  `DATA_MODE` describes the original observation, not the reprocessing QC
  that set its flags.
- The summary page has a table comparing the groups within each product,
  one row per product and group, as "original only", "nrtqclib only" and
  disagreement rates per 1,000 observations.
- The plots draw a delayed mode observation as a diamond in its category's
  colour, and the hover box gives every data mode with its meaning. The
  profile facts name the profile's group and, for a delayed one, how many of
  its observations are delayed.
- `profiles.parquet` carries `data_mode`, `n_obs_delayed` and
  `n_obs_unknown`; the observation files carry the data mode columns and
  `delayed`; each catalog entry carries its totals per group under `modes`
  and its configured `data_mode`.

### Fixed

- `nrtqc-diff build -o` no longer drops `row_group_size` from the
  configuration.

## [0.7.1] - 2026-09-24

### Fixed

- The dashboard's profile panels no longer say "Select a profile in the
  sidebar" while the first profile is still loading; they show a loading
  spinner instead. The list announced an empty selection just before
  selecting its first row, and the Profile panel kept that message on screen
  while it fetched the observations. The Profile panel on Plots also shows
  the spinner while it fetches a profile's observations, after a quarter of a
  second, so a quick switch does not flash it.

## [0.7.0] - 2026-09-24

### Added

- The **Profile** panel on Plots and the **Profile summary** panel on Tables
  open with a line of facts about the selected profile: its platform and how
  many profiles of it the product published, the product, the time in UTC,
  the position, the pressure range, the number of observations and the input
  file. The Profile summary row is 30px taller to hold it.

### Fixed

- The Profile summary line no longer calls the profile's summed
  disagreements "of them": it added temperature and salinity together, so a
  profile could show more disagreements than observations.

## [0.6.0] - 2026-09-23

### Added

- A **Platforms** page. Choose a region, a product and a variable, and it
  lists the product's platforms, one row each, with the agreement counts,
  the flagged mix and the disagreements per 1,000 observations. Clicking a
  platform opens its profiles under it, a page at a time, since one platform
  here has 8,541 of them; several can be open at once, and re-sorting the
  platforms keeps them open and on the page they were on.
- The profile list can be sorted by any column of `profiles.parquet` rather
  than four named ones, so the per-variable counts on the new page sort too.

## [0.5.1] - 2026-09-23

### Fixed

- The `Next` step of the profile list is legible, and `Previous` no longer
  looks like the one to press. Quarto tags every button in a cell's output
  with `btn btn-quarto`, so the theme drew the step that works in a near-white
  meant for a dark fill and filled the disabled one dark grey: the only button
  on the pager a reader could see was the one that does nothing.
- The pager is on screen without scrolling the sidebar. The tree and a page of
  profiles were each as tall as their contents, which together came to more
  than the panel, so reaching `Next` meant scrolling 500 rows and then the
  sidebar behind them. The tree now takes at most 45% of the sidebar and
  scrolls inside itself, and the list takes what is left.

## [0.5.0] - 2026-09-23

### Added

- A search box and a pager on the sidebar profile list. A product here runs
  to 81,541 profiles and the list stopped at 2,000, so most of a product was
  simply unreachable; 81,541 rows is not the alternative, because building
  them takes six seconds and every re-sort five more. The search matches a
  profile or platform code anywhere in the value, case-insensitively, over
  the whole product rather than the page on screen.
- `profileCount`, the size of the answer the page is a slice of, which is
  what lets the pager say `501-1,000 of 81,541` and a fruitless search say so
  rather than look like an empty product.

### Changed

- The order the profile list is in is now the query's, not the browser's.
  `profileSummary` takes the search, the order and the offset, and
  `tableView` takes an `onSortChange` handler: given one it renders the rows
  as handed and passes a header click back. Sorting in the browser sorted the
  2,000 rows that had been fetched and left the reader to assume it had
  sorted the product.

- The profile summary table carries the observations each row accounts for,
  as a column between the variable and the categories that split it. The
  count was in the line above the table, which is one place to read it when
  the question is asked of a row. It is added up from the five counts in the
  row rather than taken from `n_obs`, so what it shows is what the cells
  beside it make.
- The table is held to 48rem rather than 44rem, and its composition bar may
  narrow to 80px. 44rem was the width of seven columns exactly, so an eighth
  put the last category behind a sideways scroll on every window; the bar's
  96px floor is where the last 9px of a 1280px laptop had to come from.

## [0.4.0] - 2026-09-23

### Added

- `scripts/data_release.py`, which publishes a built `site/data` to a release
  of the data repository and fetches it back. The deploy renders what it
  finds rather than rebuilding: an `aiqclib` batch is 2.2 GB the build reads
  twice, and the workflow runs on every push to `main`, so building there
  spent two minutes re-deriving byte-identical files on a commit that touched
  a docstring. The trimming runs once, where the inputs are. One asset per
  published file, with `catalog.json` mapping each back to the path it belongs
  at, so fetching needs no build configuration and cannot disagree with what
  was published.
- `NRTQC_DATA_RELEASE`, the repository variable naming the release to deploy.
  Unset, the workflow generates and builds the demo exactly as before, which
  is what keeps a fork and a clean checkout deployable with no access to
  anything. A `workflow_dispatch` run can ask for the demo too.
- `data_format` in `catalog.json`, the shape of the published files. Data that
  is published rather than rebuilt can outlive the code that wrote it, so both
  ends of `data_release.py` compare that stamp with `DATA_FORMAT` in
  `build.py` and refuse anything else. A change to the published columns or
  file names now stops a deploy with a message saying to rebuild, rather than
  rendering a site against files that no longer match it.

### Changed

- `docs/RELEASING.md` no longer offers a GitHub release as a host the site
  could read from directly. It cannot be one: a release download carries no
  `access-control-allow-origin` header, on either the `github.com` hop or the
  signed one it redirects to, so a browser will not fetch it whatever the
  catalog says. The data is served from the Pages site, which does send that
  header and does answer range requests.

## [0.3.6] - 2026-09-23

### Changed

- The hover box on a profile plot reads without the schema. It names both
  flag columns the way the contingency tables do, in words with the column
  name beside them, and glosses each value with the word the IOC/Argo scheme
  gives it, in place of `temp_qc = 4, temp_nrt_flag = 3`.
- It also says which checks put the computed flag there: the checks holding
  that value are listed as having set it, and anything else that fired on the
  observation is listed under them with its own flag. The panel below the
  plots answers this for the profile; the hover answers it for the one point
  under the pointer.

## [0.3.5] - 2026-09-23

### Changed

- The QC check breakdown under the plots is one table per variable, side by
  side, rather than one list with `temp_` and `psal_` prefixes mixed together.
  A check that judges the whole profile is listed under both, because both
  computed flags take it in, and the line above the tables says so.
- The panel is titled `aiqclib QC checks that flagged`, and each row carries
  the column the check writes under its name rather than in a column of its
  own, which is what leaves the two tables room to sit beside each other.

## [0.3.4] - 2026-09-23

### Changed

- The panel breaking a profile down by QC check says whose flags it is
  showing. It is titled `aiqclib checks that flagged`, and a line above the
  table adds that the flags which came with the input data are one value per
  observation and break down no further. The plots beside it draw both
  sources at once, so a table of flag values could be read as either.

## [0.3.3] - 2026-09-23

### Changed

- Nothing on the dashboard shows a column name or a flag number on its own.
  The contingency tables head their axes "Flag in the input data" and "Flag
  aiqclib computed" with the column name under each, every flag value carries
  the word the IOC/Argo scheme gives it, and a line above the tables says that
  the red marks the values this product counts as an anomaly. Reading them
  used to need the schema.
- The `QC checks that flagged` panel names each check in words, keeps the
  column name in a second column, glosses the flag it raised, and links to the
  table on the About page that describes what the check looks for.
- The two contingency tables sit side by side while the window has room for
  both, which is down to a 1280px laptop, instead of stacking the second one
  out of sight.
- The demo generator writes every QC check the About page lists, rather than
  nine of them, and each one fires in at least one profile: the published site
  runs on this data, so a check it never wrote was a check no reader could see
  working. It also derives the rolled-up `temp_nrt_flag` and `psal_nrt_flag`
  from the item columns instead of from a second list.
- The About page counts the checks it lists correctly (twelve, eleven of them
  real-time tests) and says plainly that a check listed there can be absent
  from a product whose `aiqclib` run left it out.

## [0.3.2] - 2026-09-22

### Changed

- The colour key is on the Tables page too, down the right of the profile
  summary. The bar in that panel is the only thing on the page that says
  anything in colour, and its key was on the other tab.

## [0.3.1] - 2026-09-22

### Changed

- The first panel of the dashboard's Tables page is a summary of the selected
  profile alone: one row per variable, one column per agreement category, and
  a bar splitting what was flagged. It replaces the list of every profile in
  the product, which the sidebar already carries, so the top of the page is
  about the profile the reader picked rather than about the ones they did not.

## [0.3.0] - 2026-09-22

### Added

- A summary of the `aiqclib` QC checks on the About page: one row per check,
  with the Argo/CTD real-time test number, the flag column it writes and what
  it looks for. The column names are the ones the `QC checks that flagged`
  panel shows, so a reader can turn `temp_qc_spike` into a sentence without
  leaving the site. It summarises the `aiqclib` NRT QC guide, which it links
  to for thresholds and settings.

## [0.2.2] - 2026-09-22

### Changed

- The colour key heads the plot panel, above the markers it explains, rather
  than standing in a column of its own. The width that column took goes back
  to the plots. (The unreleased rule that forced the key into one column goes
  with the panel it was written for.)
- The QC checks a profile tripped move from the Tables tab to their own panel
  under the plots, where the question they answer is asked.
- That panel is titled `QC checks that flagged` rather than `QC items that
  fired`, and its first column is `QC check`. Firing is what the code calls
  it; this is the same thing in words that assume nothing.
- The plots are the height of the panel holding them rather than a fixed 700
  pixels, so a tall window gives tall plots and a short one still fits both
  rows. Under 200 pixels the box scrolls instead of flattening a cast.
- The contingency tables, which now have the lower half of the Tables tab to
  themselves, are held to a readable width rather than stretched across it.

## [0.2.1] - 2026-09-22

### Changed

- The dashboard's own navbar is titled `Dashboard` rather than the project
  title, which the site navbar directly above it already carries.
- The colour key moves out of the sidebar into its own column on the Plots
  tab, beside the markers it explains. The profile list gets the room it
  leaves behind.

## [0.2.0] - 2026-09-22

### Added

- A **Regions and products** page, between the dashboard and About. One row per
  region and product: how much of each source dataset survived the trimming,
  how the two flag sources line up across what did, and a rate per 1,000
  published observations so products of very different sizes can be compared.
- A `flagged` marker on each agreement category in `catalog.json`, saying
  whether at least one source flagged the observation. `is_anomaly` is now
  built from it, so the rule that decides which profiles are published and
  what the site is told about that rule cannot drift apart.
- `config/test_nrt.yaml`, building the real `aiqclib` `test_nrt` batch: 8
  datasets arranged as a region by product tree, 330 million observations in,
  430 MB out in about two minutes.
- `missing_flag_values` per variable, defaulting to `[0, 9]`. Values of the
  input flag that carry no judgement (no QC performed, missing value) are now
  reported as `no_input_flag` instead of being counted as the two sources
  agreeing the observation is good.
- `site.row_group_size`, the rows per parquet row group in the observation
  files, which is what one profile lookup costs the reader.
- `scripts/serve_static.py` and `scripts/serve.sh --static`, serving a
  rendered site with HTTP range requests. `quarto preview` does not answer
  them, so it cannot show what the deployed site really fetches.

### Changed

- The dashboard is split into two tabs, **Plots** and **Tables**, in the
  dashboard's own navbar under the site navbar. Plots draws one profile plot
  per variable, side by side and full width; Tables carries every published
  profile of the product with the full per-variable breakdown, the contingency
  tables and the QC items that fired.
- The profile list moves into the sidebar, which is now the whole drill-down:
  region, product, profile. Both tabs show the selected profile, so switching
  between them keeps your place and either one can be read against the other.
  The table on the Tables page follows that selection without being rebuilt,
  so picking a profile no longer resets the column it was sorted by.
- The profile plots no longer zoom or pan past their data. Both axes are
  bounded to the profile's values plus a 5% margin, so scrolling out stops at
  the cast instead of shrinking it to a speck in an empty frame. Panning holds
  its span at the limits rather than squeezing against them, which is what
  Plotly's own edge-by-edge clamping does. Axis ranges are set outright rather
  than left to autorange, which with the limits in place drew the salinity
  axis backwards.
- The **Product totals** panel is gone from the dashboard. It answered a
  question about the selected product only, which the new page now answers for
  every product at once, side by side.
- The demo inputs are written to `demo-data/` rather than `data/demo/`, and
  the generator sorts them by platform. `data` is a symlink to an `aiqclib`
  output tree in a working checkout, so the old path wrote into the real data;
  the sort is what the streaming build now requires of any input.
- The build streams. It reads each dataset twice under polars' streaming
  engine instead of loading it, which takes the largest dataset here from
  about 90 GB of memory (it could not run) to 2.4 GB.
- Observation files keep the input's row order rather than being sorted, and
  the build now requires the input to be ordered by `platform_code` and stops
  if it is not. Sorting is what memory use scales with; the order is what
  lets the site find a profile by reading one row group.
- The site reads observation files as remote views over HTTP range requests
  rather than downloading them whole. Opening a profile in the largest
  dataset costs about 2 MB instead of 126 MB. `profiles.parquet` is still
  fetched whole, because every query over it reads all of it anyway.
- `flags.py` states the agreement rule once as `status_predicates`, and
  derives both the published status column and the per-profile counts from
  it.

## [0.1.0] - 2026-09-21

### Added

- Build step (`nrtqc-diff build`) turning `aiqclib` NRT QC output into the
  site's data files: a catalog, one profile summary file, and one observation
  file per dataset.
- Trimming to profiles in which at least one source flagged at least one
  observation, by profile rather than by observation.
- Five agreement categories per observation and variable, shared by the
  legend, the tables and the plots through `catalog.json`.
- Quarto dashboard with a region and product tree, a per-profile summary
  table, per-variable contingency tables, a QC item breakdown, and zoomable
  profile plots of temperature and salinity against pressure.
- Data access over DuckDB WASM through stratum-duckdb, isolated in
  `site/assets/js/db.js`.
- `scripts/make_demo_data.py`, generating synthetic inputs so the site can be
  built and rendered without access to real data.
- `scripts/fetch_assets.sh`, vendoring the browser libraries into
  `site/libs/`.
