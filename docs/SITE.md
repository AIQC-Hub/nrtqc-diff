# The site

`site/` is an ordinary Quarto website with three pages of data and one of
prose. There is no build step for the JavaScript: `site/assets/js/` holds plain ES modules that
the browser loads directly.

```
site/
├── _quarto.yml           project, navbar, which folders are copied verbatim
├── index.qmd             the dashboard: sidebar, then Plots, Tables and Values
├── summary.qmd           every region and product at once
├── platforms.qmd         one product's platforms, each opening to its profiles
├── about.qmd             what the comparison means
├── analyses-*.qmd        the Analyses menu: figures and tables made locally
├── assets/
│   ├── dashboard.css     styling for the nq- widgets
│   └── js/
│       ├── app.js        the single module the pages import
│       ├── db.js         data access; the only file that knows about DuckDB
│       ├── queries.js    every SQL statement
│       ├── views.js      tree, tables, profile list, contingency, legend, bars
│       ├── labels.js     the column names and flag values, said in words
│       ├── plots.js      the profile plots
│       ├── analyses.js   the Analyses pages' tables and figures
│       └── regional.js   the regional centres' answers on their NRT QC tests
├── data/                 written by the build step  (gitignored)
├── libs/                 vendored by scripts/fetch_assets.sh  (gitignored)
└── _site/                rendered output  (gitignored)
```

## Rendering

```bash
bash scripts/serve.sh      # quarto preview with live reload
bash scripts/serve.sh --static   # render once, serve with range requests
quarto render site         # one-shot render into site/_site
```

`serve.sh` refuses to start when `site/data/` or `site/libs/` is missing and
says which command to run. Both are generated, so a fresh clone needs
`nrtqc-diff build` and `fetch_assets.sh` before it can render anything useful.

## The pages

**`summary.qmd` is the way in.** One row per region and product, over every
published profile: how much of each source dataset survived the trimming, and
how the two flag sources line up across what did. It answers "which product is
worth opening" before the reader has to guess, and it is the only page that
compares products against each other. Everything on it comes from
`profiles.parquet`, which carries `region` and `product` as columns, so a
product built from several datasets aggregates in SQL rather than in the page;
the totals the trimming was measured against come from `catalog.json`.

The counts there cover published profiles only. That is why "neither flagged"
is the largest column on the page, and why the last column is a percentage of
the published observations: it is the only figure on the row that compares fairly
between a product of 800 observations and one of 25 million.

**Every data page has a group choice**: "NRT only", "Estimated delayed
mode", "Delayed mode", "Data mode unknown", "On land" or "All profiles", the
first five read from
`data_modes` in `catalog.json` and the last added by `dataModeOptions` in
`labels.js`. A group no dataset published a profile in is left out of the
choice (the per-group counts are `modes` in each catalog entry), so the
current batch offers every group but Data mode unknown. "NRT
only" is the default, because it is the comparison the site is named for: two
sets of automated flags. A delayed mode input flag is likely to be an
operator's decision, and a disagreement with one means something else, so the
groups are kept apart unless the reader asks for all of them. `docs/DATA_MODEL.md` has
the rule. The choice is one `AND data_mode = ...` clause, `modeClause` in
`queries.js`, added to every query over `profiles`, so the three pages
cannot filter differently. Observation files are not filtered: they are only
read for a profile already chosen.

On the summary page it governs both tables, with the source totals read from
the per-group `modes` of each catalog entry, and a third table, **NRT against
delayed mode**, ignores it on purpose: it lists every group a product has,
one row per product and group with each product's rows together, as
percentages of "original only", "nrtqclib only" and both, of each group's own
observations. That is where the difference between the groups shows, and
the reason for having them. `regionProductTotals` groups by
`data_mode` as well as region and product, so all three tables are sums over
one query.

**`index.qmd` is the drill-down.** It is a Quarto dashboard with three pages
of its own, `Plots`, `Tables` and `Values`, declared as level 1 headings and drawn as tabs
in the dashboard's own navbar, under the site navbar. A third level 1 heading,
`# {.sidebar}`, makes the sidebar global, so it is the same sidebar on every
page rather than one per page. Its `title` is `Dashboard`, not the project
title: that bar sits directly under the site navbar, which already carries the
project title, so repeating it there said nothing twice.

**The sidebar is the whole selection**, and nothing else:

1. **Data mode**, a radio of four, with one line under it saying what the
   chosen group means. It restricts the profile list and the tree's counts.
2. **Product**, from the tree (`treeView`). Selecting one sets
   `selection = {region, product, datasets}`. The first product selects itself
   on load, because opening on an empty panel reads as a broken page. The
   count beside a product is its published profiles in the chosen data mode,
   which `setTreeMode` rewrites in place: a tree drawn again would select its
   first product again, and the reader would lose the one they were on.
3. **Why they differ** (`classFilterView`), a choice of one class from
   nrtqc-diff's profile classes, under a heading per side: "nrtqclib only"
   and "Original only", any profile first. It narrows the profile list and
   nothing else, with one line under it saying what the class means. It
   is a cell of its own rather than part of the list so that the choice
   holds when the product or the group changes; the tree's counts ignore
   it. The choices come from `classes` in the catalog (`classOptions` in
   `labels.js`), and a build without classes hides it.
4. **The profile**, from a searchable paged list (`profileListView`), three
   columns wide because the sidebar is narrow. It opens on the first page,
   worst disagreement first, with a row already selected: an empty panel
   reads as a broken page. Its value is the selected row, `null` when nothing
   is selected, and `false` until the first page arrives. The panels show a
   spinner (`loadingNote`) for `false` rather than asking the reader to pick
   a profile. `false` rather than `undefined`, because Observable's
   `Generators.input` holds back an undefined value and the panels stayed
   blank. The Profile panel on Plots also shows the spinner while it fetches
   the observations, when the fetch takes longer than a quarter of a second.

The list is a page at a time because a product here runs to 81,541 profiles
and 81,541 rows is not a thing a browser can hold: building them takes about
six seconds and every re-sort another five, measured on a fast desktop. So
the search box, the column the rows are ordered by and the page boundaries
are all settled by the query, in `profileSummary`, with `profileCount`
supplying the size of the whole answer for the pager. Sorting a page in the
browser would sort the page and say nothing about the rest of the product,
which is why `tableView` takes an `onSortChange` handler: given one, it shows
the rows in the order it was handed and passes the click back to whoever
fetched them.

The search matches `profile_id` or `platform_code`, anywhere in the value and
either case, against the whole product rather than the page on screen. That
is what makes a profile 60,000 rows down reachable: two words instead of 120
clicks through the pager.

Putting the profile list there rather than on one of the pages is what lets a
reader switch between the plots and the tables without losing their place, and
pick a different profile from either one. The cost is that the sidebar is
380px rather than 260px, and that the full per-variable breakdown does not fit
in it; that lives on the Tables page instead, for the selected profile.

**`Plots`** is two rows. The upper one shows one plot per variable for the
selected profile, side by side: measurement on the x axis, pressure down the y
axis, markers coloured by agreement category, with pan, box zoom, scroll zoom
and double click to reset. Zooming and panning stop at the data: see Plotting.
A delayed mode observation is a diamond rather than a circle, in the same
colour, so the colour still answers which source flagged it; the small grey
markers of "neither flagged" become open diamonds, because a filled grey one
that size is not told from a circle. The observation file carries `delayed`
for this, worked out at build time from the configured data mode columns.
Side by side rather than stacked because a cast is tall and narrow, so two
plots fit the page where two stacked ones do not. Past two or three variables
they wrap and the box scrolls. `.nq-plot` has a 320px minimum, which is what
decides when that happens.

Every page opens on the same line of **profile facts** (`profileFacts`): the
profile id, its platform and how many profiles of that platform the product
published, the product, the time, the position, the pressure range, the
number of observations, the data mode group, ctddump's pass error or
warning when it has one, and the input file. The group
says why: how many observations are delayed or have no mode, or that the
configuration set it for the whole product. Everything about the cast that is
not QC, so a reader on either page knows which one they are looking at
without going back to the sidebar. The input carries no platform name or
type, only the code, and every file here is a CTD cast, so the code and the
file name are what say where a profile came from. A fact whose column the
build did not copy is left out rather than shown empty. The Plots panel takes
the pressure range from the observations it has fetched; the Tables panel
draws none, so it asks `profilePressureRange`.

The **pass error or warning** is ctddump's judgement (0.42 on) of whether
the file's direction marks describe the profile's passes: every merged
profile is an error, and the reason, in words from `pass_reasons` in the
catalog, says how the file fails it, the worst being a file with no
`DIRECTION` variable at all. Its name is coloured, red for an error and
amber for a warning, so that a reader does not take it for one more fact
about the cast. It sits beside the group because the group says what the
profile is, and this says whether a user of the file could have known.

The **density inversions** fact gives nrtqc-diff's reason, in words from
`inversions.reasons` in the catalog, why nrtqclib alone flags density
inversions on a downcast, with the number of inversions. A profile no rule
explains is marked like a warning, since it may hold merged passes ctddump
did not find.

The **profile classes** say why each side alone flags levels of the
profile, by nrtqc-diff's rules (`classes` in the catalog, and
[`ANALYSES.md`](ANALYSES.md#profile-classes)): **nrtqclib only** and
**Original only**, each shown only when that side flags a level on its own.
nrtqclib's adds the test behind most of those levels, or for merged passes
what showed them. An unexplained nrtqclib class is marked like a warning,
since it is the one to look at; the original's is not, since a producer's
visual QC is explained by no rule. **Also found** lists the other issues
the rules found on the profile, leaving out the classes, the group, and the
marks that have facts of their own.

Three facts come from ctddump's marks (0.43.1 on), each shown only when it
applies. **Linked** names why ctddump links the profile to others it judges
the same cast (`links.reasons` in the catalog) and how many of the group
were left out of the comparison; the profile shown is the one that stands
for the group. **Repeated levels** counts the levels repeating an earlier
level, all values or the pressure only. **Missing values not declared as
missing** counts the levels whose source held -9.99e-29 (Sea-Bird's marker
for a bad value) as data, which ctddump sets missing; it is
marked like a warning, since those levels have no value to plot and count
as no input flag.

The **colour key** (`statusLegend`) heads that same panel, above the markers
it explains, so no card is spent on it and nothing pushes it off the screen.
Five categories take one row on any usual window and fall into two on a narrow
one, which is what the base `.nq-legend` rule already does. A profile with a
delayed mode observation adds the diamond to the key, and only such a profile:
on an NRT profile it would explain nothing on screen.

**The hover box** on a marker is where that observation says what happened to
it. Both flag columns are named the way the contingency tables name them, in
words with the column name beside them in grey, and each value carries the
word the IOC/Argo scheme gives it: `temp_qc = 4, temp_nrt_flag = 3`, which is
what the box used to say, needs the schema to be read at all.

Under those two lines the box names the checks behind the computed flag. That
flag is the most severe flag among the checks that apply to the variable, so
the checks holding its value are listed as having set it, and anything else
that fired is listed under them with its own flag, which is how a reader sees
that the spike test called a point bad while the gradient test only called it
probably good. `firedChecks` in `labels.js` does the splitting, off the item
columns of the observation row that `SELECT *` has already brought back, so
the hover costs no query. The last line gives every configured data mode
column with its meaning, `D (delayed mode) temp_dm`, because whether the input
flag above it came from an operator changes what a disagreement means. The
label itself is a white box with the category's
colour as its border rather than that colour behind the text: five lines of
white on crimson is not a paragraph anybody reads.

The plots have no height of their own. `.nq-profile` is a column, `.nq-plots`
takes what the key leaves, and `.nq-plot` is the full height of that, with a
200px floor under which the box scrolls instead. Plotly is created responsive
and `fitToBox` watches the node, so the plots follow the panel: a taller
window means taller plots, not more white space.

The lower row is **`nrtqclib QC checks that flagged`** (`profileItemBreakdown`):
which of `nrtqclib`'s own checks raised a flag on this profile, and on how many
observations. It answers the question the plots raise, which is why it sits
under them rather than with the tables. The code calls this an item firing;
the panel says it in words a reader who has never seen the code can follow.
The check is named twice over, in words and as the column it writes under
them, and the name links to the table on the About page that describes it.

`nrtqclib` is in the title because the plots beside it draw both sources at
once, and a table of flag values headed `QC check` could be read as either of
them.

There is one table per variable, side by side on the same terms as the
contingency tables, because a single list left the reader matching `psal_`
prefixes by eye against the plot they were looking at. A check that judges the
whole profile, its date or its pressure feeds both computed flags, so it is
listed under both variables rather than in a third table off to the side, and
the line above says so. Splitting the tables is also what makes room for the
column name: with the variable in the heading above the table, the check name
and the column it writes fit in one column of it.

**`Tables`** shows the same profile as numbers: a summary of the selected
profile, then the contingency tables. The summary is one row per variable and
one column per agreement category, over that profile alone, with the flagged
categories also drawn as a bar. Neither table selects anything, because the
sidebar does: the sidebar is the product's profile list, and listing every
profile here as well spent the top of the page on rows the reader had not
asked about while pushing their own profile's counts out to the edge.

The **colour key** sits down the right of the summary panel. The bar is the
only thing on this page that says anything in colour, and its key was a tab
away. It is beside the table rather than above it because what a table of two
rows leaves spare is width at its side, not height over it, and it is a
column rather than a row for the same reason. The two do not wrap: a narrow
window takes the width out of the table, which scrolls sideways in the box it
already has, rather than dropping the key under a panel too short to show it.

Everything downstream of a selection is an Observable cell, so a click
re-evaluates exactly the cells that depend on it and nothing else. All three
pages are in the DOM at once and the tabs only show and hide them, so a cell on the
hidden page still updates.

The **contingency tables** are the cross-tabulation the project is named for,
one per variable, side by side while the window has room for both and stacked
when it does not. Both axes carry a name in words with the column name under
it, every flag value carries the word the IOC/Argo scheme gives it, and the
line above the tables says what the red means, because that one is a setting
of the build rather than anything the scheme fixes.

**`Values`** shows the selected profile's values with no QC on them: each
variable is a line joining its levels in order, with a small dot at each
level, in one figure of a column per variable on a shared pressure axis
(`valuesPlot`). It asks what the values do rather than what either source
made of them. Two passes merged into one profile show as a line jumping
between two curves at every level, a merge of several passes as a scatter
around them, and a broken sensor or a profile stored upside down as a shape
no cast has. Plots answer a different question, and their coloured markers
hide that shape under them. The columns share the pressure axis because
merged passes are read by holding temperature against salinity at the same
depth: zooming into a few decibars of one zooms the other with it. Each
column's value axis then refits to the levels in the pressure range on
screen (`fitValuesToDepth`), or a zigzag of 0.1 in a column spanning 25 to 35
is a strip a pixel wide; a column the reader zoomed, scrolled or dragged
itself keeps the range they gave it, and a double click puts every axis
back. The profile's own marks, its group and the tests that put it there, are in the
facts line above the figure, as on the other pages; the page draws no flag
of any observation.

The order the levels are joined in decides what the line can show, so a note
above the figure names it. It is `src_observation_no`, the level's place in
the record as the input file stored it, when the observations carry that
column, and `observation_no` otherwise (`levelOrderColumn`). ctddump keeps
the stored order from 0.42 on; before, `observation_no` was numbered after
sorting by pressure and was all there was, so the line followed pressure: a
merge the sort interleaved showed, but a cast that turns did not. In the
stored order a profile joined from several records is drawn record by
record (`src_profile_no`), with a break in the line between two records,
because the order inside a record is the file's and the order between them
is not. A producer that merged and sorted its passes before writing the
file (LCLJ in the Arctic regional product) stored them sorted, so even the
stored order shows those as a line jumping between two curves.

The Plots and Values pages draw the same observations, so they are fetched
once, in `profile_fetch`, for both. The cell hands over the promise inside an
object rather than the rows: a promise a cell returns is resolved before the
cells that use it run, and the pages would then have no moment at which to
show their spinner.

**`platforms.qmd` sits between the two.** An ordinary page, not a dashboard:
a region, a product, a variable and a data mode are chosen at the top, and
under them is one row per platform of that product, with the same agreement counts, flagged
mix and percentage disagreeing as the summary page. Clicking a platform opens a row
under it listing that platform's profiles, and clicking it again closes it.
It answers the question the other two pages leave open: which platforms of a
product the disagreements come from.

The two lists are sized differently, and that decides where their work is
done. A product has at most a few hundred platforms, so `platformSummary`
returns them all in one `GROUP BY` and the page filters and sorts them
itself. A platform can have thousands of profiles (8,541 for the largest
here), so an open platform is a `profileListView` narrowed to it, paged by
the query exactly as the dashboard's sidebar is. The expanding row is the
`expand` option of `tableView`, which builds each platform's list the first
time it is opened and keeps it, so re-sorting the platforms or closing and
reopening one leaves its list on the page it was on. Changing the product or
the variable draws a new table, with every platform closed.

An open list is as wide as the platforms box, not as the table, and stays at
its left edge when the platforms scroll sideways. On a window too narrow for
every platform column the table overflows, and a list as wide as the table
would put its page size and its `Next` step past the right edge. The
container query units that do this are in `dashboard.css`.

**`about.qmd` is the prose page**, and carries one thing worth keeping
current: a table of the `nrtqclib` QC checks, one row per check, with the
column name it writes. The `nrtqclib QC checks that flagged` panel shows those
same column names and links to this table, which is how a reader turns
`temp_qc_spike` into a sentence. It is a summary of the `nrtqclib` NRT QC guide
it links to; if that library adds or renames a check, this table is the place
in this repository that goes stale, together with `QC_CHECKS` in `labels.js`.

**The Analyses pages** (`analyses-conversion`, `analyses-upcasts`, `analyses-passes`, `analyses-products`,
`analyses-depth`, `analyses-input-flags`, `analyses-data-mode`,
`analyses-probable-flags`, `analyses-flags`, `analyses-flags-original`,
`analyses-flags-nrtqclib`, `analyses-classes`) are a different kind of page. They
query nothing: their figures were drawn in R and their tables computed in
Python where the data is, and the pages fetch both from `data/analyses/`
with `analyses.js`. Without them, as in the demo build, each page says the
analyses were not published. `docs/ANALYSES.md` describes how they are made.

## Conventions

**Views.** Everything in `views.js` returns a DOM node with a `value` property
that emits an `input` event when it changes, which is the contract Quarto's
`viewof` needs. Nothing in `views.js` queries the database: the page passes in
rows and gets a node back.

**Imports.** Observable cells can only load plain JavaScript through dynamic
`import()`, so each page imports `app.js` once and everything else hangs off
it. The specifier is resolved against `document.baseURI` so the page works
under a GitHub Pages project subfolder as well as at a domain root. Inside the
modules, paths are resolved from `import.meta.url` for the same reason.

**SQL.** Every statement lives in `queries.js`, and the page reads as layout.
Values interpolated into SQL go through `literal()` even when they came from
our own catalog.

**Names in words.** Nothing on a page shows a column name or a flag number on
its own. `labels.js` holds the words: what the IOC/Argo scheme calls a flag
value, what a per-item QC column is called in English, and what this product
does with one input flag value, which comes from the variable entry rather
than from the scheme because `bad_flag_values` is a build setting. The column
name stays visible beside the words: it is what the team who ran the build
thinks in, and it is what a bug report has to quote.

**Styling against the theme.** Quarto tags every `<button>` it finds in a
cell's output with `btn btn-quarto`, so Bootstrap's button colours apply to
anything `views.js` builds. A widget that does not state its own `color` gets
the theme's, which is a near-white meant for a dark fill: the pager's steps
were drawn invisible on white, and the disabled one, which `.btn:disabled`
fills dark grey, was the only one a reader could see. Any button here states
its colour, its background and its disabled look.

**Sidebar height.** The sidebar is a flex column, but Quarto sizes each cell's
output to its content, so a tall tree and a page of profiles added up to more
than the panel and pushed the pager past the bottom edge. `dashboard.css`
gives the tree a share of the height (45%, scrolling inside itself beyond it)
and the profile list the rest, which is what keeps the pager on screen at any
window size without the sidebar scrolling.

**Sums are cast to `BIGINT`.** DuckDB sums whole numbers into a `HUGEINT`,
which reaches the page as an Arrow object rather than a number.
`formatCount` shows it correctly, which is what makes it easy to miss; then
`+` joins two of them as strings, and a rate built from one comes out a
million times too large. `COUNT(*)` and a cast `BIGINT` both arrive as plain
numbers.

**Colours and categories** are read from `catalog.json`, never hard coded.
Adding a category in `flags.py` makes it appear in the legend, the plots and
both summary tables without touching the site. That extends to which
categories mean a source flagged something: the build publishes a `flagged`
marker on each category, and `summary.qmd` filters on it rather than naming
`agree_bad`, `original_only` and `nrtqclib_only`. The data mode groups are the
same: their keys, labels and descriptions come from `data_modes`, so a group
added in `data_mode.py` reaches every page's choice, the tree and the side by
side table without touching the site.

## The data access seam

`db.js` is the only file that knows how the data is read. It currently uses
[stratum-duckdb](https://github.com/stratum-toolkit/stratum-duckdb): DuckDB
compiled to WebAssembly, querying parquet in the browser.

It reads the two kinds of file differently, on purpose:

- **`profiles.parquet` is fetched whole**, once, when the page opens. Every
  query over it sorts or sums across all of its rows, so reading it in pieces
  would fetch the same bytes in more round trips. It is 8 MB for the real
  batch, and it is the one download the reader waits for.
- **`obs/{id}.parquet` are registered as remote views**, so DuckDB reads them
  with HTTP range requests and fetches only the row groups a query needs.
  These files run to 126 MB; opening one profile costs about 2 MB of them.
  The build makes that possible by writing them in platform order, which
  `docs/DATA_MODEL.md` explains.

This needs a server that answers range requests. GitHub Pages does.
`quarto preview` does not, so against real data use
`bash scripts/serve.sh --static`, which renders once and serves the result
with a server that does.

Swapping in
[stratum-sqlite](https://github.com/stratum-toolkit/stratum-sqlite) means
rewriting `db.js` and the build's writers, and nothing else, as long as
`query()` keeps returning an array of plain objects. That is the reason for
the seam, so here is the trade-off recorded while it is fresh:

| | stratum-duckdb (chosen) | stratum-sqlite |
| --- | --- | --- |
| Runtime download | About 7 MB gzipped | About 1 MB |
| Data format | Parquet, columnar | One SQLite file |
| Large datasets | HTTP range requests fetch only the needed row groups | The whole file is downloaded first |
| SQL | `UNPIVOT`, window functions, `PIVOT` | Narrower |
| Offline | Loads its main module from jsDelivr at runtime | Fully self-hosted |

DuckDB wins here because observation-level data grows quickly, because the
per-dataset split lets a reader pay only for what they open, and because the
QC item breakdown is an `UNPIVOT` over a column set discovered at runtime.
The real batch settles the first two: 418 MB of observations, read a couple
of megabytes at a time. Reconsider if a deployment's published data settles
below roughly 20 MB in total and the 7 MB engine starts to dominate, or if
the site has to work with no network at all: DuckDB always fetches its main
module from jsDelivr, even when the binary companions are self-hosted.

## Plotting

Plotly is used for one reason: pan, box zoom, scroll zoom and reset come with
it, and a QC reader spends most of the time zooming into a few decibars around
a flagged point. Observable Plot renders nicer static figures but has no
built-in zoom, which would have to be rebuilt with `d3-zoom`.

It is vendored locally by `scripts/fetch_assets.sh` and loaded through a
script tag rather than `import()`, because the distributed bundle is UMD.
`loadPlotly()` does this once per page and fails with the command to run when
the file is missing.

### Zoom limits

Out of the box Plotly lets you zoom and pan without end, and one scroll too
many leaves the reader looking at an empty frame with the cast a speck in the
corner. Both axes are therefore bounded to the profile's own data plus a 5%
margin, through `minallowed` and `maxallowed` (Plotly 2.27 and later, so mind
the pinned version in `fetch_assets.sh` if it is ever moved backwards). The
margin matters: with the limits set exactly at the data, the initial autorange
is clamped to it and the deepest marker is drawn on the axis.

Plotly applies those limits one edge at a time, which is fine for zooming and
wrong for panning: drag past a limit and the edge against it is held while the
far edge keeps coming, so the pan quietly becomes a zoom and an axis already
showing everything creeps inwards on every drag. `holdSpanWhileDragging` in
`plots.js` defends the span, which is the thing a pan must not change. It
watches drags of the pan tool only, because a box zoom is a drag that narrows
the range deliberately, and a scroll wheel arrives with no button down.

The limits are derived per profile rather than configured. A plausible-range
setting per variable would be a different feature: this one is about not
losing the cast off the edge of the frame.

## Checking a change

The site has no test runner. After a change:

1. `quarto render site` must exit 0.
2. Open the rendered pages. On the dashboard, walk the three levels: pick each
   product, pick a profile with disagreements, confirm both plots draw on
   `Plots`, that `Values` draws the same profile as lines, zooms both
   columns together in depth and refits their values to the zoom, and that `Tables` shows the same profile, with its row marked in
   the table and the contingency totals matching it. On the summary page,
   switch the variable and confirm the counts change with it. On the
   platforms page, pick a product, open its largest platform and page through
   it, and confirm the platforms' profile counts add up to the summary page's
   figure for that product. Then switch the data mode on each page: on the
   dashboard the tree's counts change while the selected product stays
   selected, the list holds only that group, and a delayed profile draws
   diamonds and names its data mode in the facts; on the summary and
   platforms pages the three groups add up to "All profiles". Choose a
   class under "Why they differ": the list holds only that class, the
   facts of a profile in it name the class, and choosing another product
   keeps the class.
3. The browser console must be clean. DuckDB's own logger is chatty at info
   level; anything at error level is a real problem.
