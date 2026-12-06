/**
 * Plain names for the things the data calls by column name.
 *
 * The columns this site reads are the `nrtqclib` output's own: `temp_qc`,
 * `temp_nrt_flag`, `psal_qc_spike`. Whoever ran the build reads those at a
 * glance and nobody else does, so no panel shows one without words beside it.
 * The words live here, in one module, rather than in whichever page happened
 * to need them first.
 *
 * Nothing here is configurable, because none of it is a choice the build
 * makes: the flag scheme is the IOC/Argo one and the check names are
 * `nrtqclib`'s. What the build does decide, which input values count as an
 * anomaly, is read from the variable entry instead of being restated here.
 */

/**
 * The meaning the IOC/Argo scheme gives a flag value.
 *
 * Only the values the scheme fixes are listed. Anything else gets no gloss
 * rather than a guess: input datasets do put the upper values to their own
 * uses, and a wrong word under a number is worse than no word at all.
 */
const FLAG_MEANINGS = new Map([
  [0, "not assessed"],
  [1, "good"],
  [2, "probably good"],
  [3, "probably bad"],
  [4, "bad"],
  [9, "missing"],
]);

/**
 * The checks `nrtqclib` runs, keyed by the item part of the column name.
 *
 * The same list is in the table on the About page, which describes what each
 * one looks for; this is the short name and the test number alone, because a
 * panel showing twenty rows has no room for a description and the About page
 * is one click away.
 */
const QC_CHECKS = new Map([
  ["impossible_date", { test: "RTQC2", label: "Impossible date" }],
  ["impossible_location", { test: "RTQC3", label: "Impossible location" }],
  ["position_on_land", { test: "RTQC4", label: "Position on land" }],
  ["global_range", { test: "RTQC6", label: "Global range" }],
  ["regional_range", { test: "RTQC7", label: "Regional range" }],
  ["pressure_increasing", { test: "RTQC8", label: "Pressure increasing" }],
  ["spike", { test: "RTQC9", label: "Spike" }],
  ["gradient", { test: "RTQC11", label: "Gradient" }],
  ["digit_rollover", { test: "RTQC12", label: "Digit rollover" }],
  ["stuck_value", { test: "RTQC13", label: "Stuck value" }],
  ["density_inversion", { test: "RTQC14", label: "Density inversion" }],
  ["temp_to_psal", { test: null, label: "Temperature flag carried over" }],
]);

/**
 * A check's name in words, from the item part of its column name:
 * `density_inversion` is "Density inversion". The item itself when the
 * check is not one of nrtqclib's.
 *
 * @param {string} item
 * @returns {string}
 */
export function checkLabel(item) {
  return QC_CHECKS.get(item)?.label ?? item;
}

/**
 * The two sides a profile class is given for, named as the categories name
 * them: the levels only nrtqclib flags, and those only the original flags.
 */
export const CLASS_SIDES = [
  { key: "nrtqclib", label: "nrtqclib only", who: "nrtqclib" },
  { key: "original", label: "Original only", who: "the original" },
];

/**
 * The choices of the dashboard's class filter: any profile first, then the
 * classes each side can be given, in the order nrtqc-diff's rules apply
 * them. A class one side cannot be given is offered under the other only.
 * Empty when the catalog has no classes, as a build before data format 10.
 *
 * @param {object} catalog catalog.json.
 * @returns {Array<object>} `{side, key, group, label, description}`, with
 *          `side` and `key` null for any profile.
 */
export function classOptions(catalog) {
  const classes = catalog?.classes;
  if (!classes?.classes) return [];
  const options = [
    {
      side: null,
      key: null,
      group: null,
      label: "Any profile",
      description: "Every profile, whatever the reason the two sides differ on it.",
    },
  ];
  for (const side of CLASS_SIDES) {
    for (const [key, words] of Object.entries(classes.classes)) {
      const only = classes.one_side?.[key];
      if (only && only !== side.key) continue;
      options.push({
        side: side.key,
        key,
        group: side.label,
        label: classes.names?.[key] ?? key,
        description: `Levels only ${side.who} flags: ${words}.`,
      });
    }
  }
  return options;
}

/**
 * What the flag scheme calls one value.
 *
 * @param {number|string|null} value
 * @returns {string|null} the meaning, or null for a value the scheme leaves
 *          open and for no flag at all.
 */
export function flagMeaning(value) {
  if (value === null || value === undefined) return null;
  return FLAG_MEANINGS.get(Number(value)) ?? null;
}

/**
 * A flag value with its meaning in brackets, for a cell: `4 (bad)`.
 *
 * @param {number|string|null} value
 * @returns {string}
 */
export function flagWithMeaning(value) {
  if (value === null || value === undefined) return "none";
  const meaning = flagMeaning(value);
  return meaning === null ? String(value) : `${value} (${meaning})`;
}

/**
 * What the data mode codes stand for, as ctddump writes them.
 *
 * Per observation and parameter: `temp_dm`, `psal_dm`, `pres_dm`. An empty
 * cell is a fill value and says nothing.
 */
const DATA_MODE_MEANINGS = new Map([
  ["R", "real time"],
  ["A", "adjusted in real time"],
  ["D", "delayed mode"],
]);

/**
 * The key of the data mode choice that applies no filter.
 *
 * Not one of the build's groups: every profile is published under exactly
 * one of those, and this is the two of them together.
 */
export const ALL_MODES = "all";

/**
 * The data mode choices a page offers, the build's groups first.
 *
 * The first is the default, and the build lists "NRT only" first: a reader
 * who chooses nothing compares two sets of automated flags, which is what
 * the site is named for, rather than an automated set against an operator's.
 * A group no dataset published a profile in is left out, since choosing it
 * would only empty the page; a build that has some brings it back.
 *
 * @param {object} catalog the parsed catalog.json.
 * @returns {Array<object>} `{key, label, description}` entries.
 */
export function dataModeOptions(catalog) {
  const datasets = (catalog.regions ?? []).flatMap((region) =>
    region.products.flatMap((product) => product.datasets)
  );
  // A catalog without per-group counts offers every group, as before.
  const published = (key) =>
    datasets.length === 0 ||
    datasets.some((d) => !d.modes || (d.modes[key]?.n_profiles ?? 0) > 0);
  return [
    ...(catalog.data_modes ?? []).filter((mode) => published(mode.key)),
    {
      key: ALL_MODES,
      label: "All profiles",
      description:
        "Every group together, which mixes automated input flags with " +
        "delayed mode ones.",
    },
  ];
}

/**
 * One data mode code with its meaning: `D (delayed mode)`.
 *
 * @param {string|null} value a code from a `_dm` column.
 * @returns {string}
 */
export function dataModeWithMeaning(value) {
  if (value === null || value === undefined || value === "") return "not given";
  const meaning = DATA_MODE_MEANINGS.get(String(value));
  return meaning === undefined ? String(value) : `${value} (${meaning})`;
}

/**
 * What this product does with one value of its input flag, in a sentence.
 *
 * The scheme cannot answer this on its own. Which input values count as an
 * anomaly is `bad_flag_values`, a per-variable setting of the build, so the
 * same number can be an anomaly in one product and not in the next; a reader
 * looking at a contingency row is owed that rather than left to infer it from
 * the colour of the header.
 *
 * @param {number|null} value the input flag value.
 * @param {object} variable a `variables` entry of catalog.json.
 * @returns {string}
 */
export function inputFlagNote(value, variable) {
  if (value === null || value === undefined) {
    return (
      "No usable flag came with these observations, so there is nothing to " +
      "compare unless nrtqclib flagged them."
    );
  }
  const meaning = flagMeaning(value);
  const named =
    meaning === null ? `Input flag ${value}` : `Input flag ${value} (${meaning})`;
  const number = Number(value);
  if ((variable.bad_flag_values ?? []).includes(number)) {
    return `${named}: counted as an anomaly for this product.`;
  }
  if ((variable.missing_flag_values ?? []).includes(number)) {
    return `${named}: carries no judgement, so there is nothing to compare.`;
  }
  return `${named}: not counted as an anomaly for this product.`;
}

/**
 * Split a per-item QC column into the check it belongs to.
 *
 * An item writes either one column per variable (`temp_qc_spike`) or one for
 * the whole profile (`qc_impossible_date`), and the set of items is whatever
 * the `nrtqclib` run wrote, so a column this list does not know still has to
 * come back with something readable.
 *
 * @param {string} column the column name.
 * @param {Array<object>} [variables] the `variables` array of catalog.json.
 * @returns {{column: string, item: string, label: string, test: string|null,
 *           variable: object|null}}
 */
export function qcCheck(column, variables = []) {
  let item = column;
  let variable = null;
  for (const candidate of variables) {
    const prefix = `${candidate.name}_qc_`;
    if (column.startsWith(prefix)) {
      variable = candidate;
      item = column.slice(prefix.length);
      break;
    }
  }
  if (variable === null && column.startsWith("qc_")) {
    item = column.slice("qc_".length);
  }
  const known = QC_CHECKS.get(item);
  return {
    column,
    item,
    label: known ? known.label : sentenceCase(item),
    test: known ? known.test : null,
    variable,
  };
}

/**
 * Whether a per-item QC column has anything to say about one variable.
 *
 * A check that reads one variable writes a column per variable and belongs to
 * that one alone. A check that judges the profile, its date or its pressure
 * writes a single column, and the computed flag of every variable takes it
 * in, so it belongs to all of them.
 *
 * @param {string} column the column name.
 * @param {object} variable a `variables` entry of catalog.json.
 * @param {Array<object>} [variables] the `variables` array of catalog.json.
 * @returns {boolean}
 */
export function checkAppliesTo(column, variable, variables = []) {
  const check = qcCheck(column, variables);
  return check.variable === null || check.variable.name === variable.name;
}

/**
 * The tooltip for a check: its test number, where it has one.
 *
 * @param {string} column the column name.
 * @param {Array<object>} [variables] the `variables` array of catalog.json.
 * @returns {string}
 */
export function checkNote(column, variables = []) {
  const check = qcCheck(column, variables);
  const where = "Described on the About page.";
  return check.test === null ? where : `${check.test}. ${where}`;
}

/**
 * Whether a column is one of the per-check QC flag columns.
 *
 * A check writes either `{var}_qc_{item}` or, when it judges the profile,
 * `qc_{item}`. The rolled-up flags (`temp_qc`, `temp_nrt_flag`) are not
 * checks and do not match: this is the shape of an item column alone.
 *
 * @param {string} column the column name.
 * @returns {boolean}
 */
export function isItemColumn(column) {
  return /(^|_)qc_[a-z0-9_]+$/.test(column);
}

/**
 * The checks that fired on one observation, split by what they decided.
 *
 * The computed flag is the most severe flag among the checks that apply to
 * the variable, so the checks holding that value are the ones that set it and
 * the rest fired under it. A reader looking at a flagged marker is asking
 * which test put it there, and the answer is the first group.
 *
 * Firing means a flag worse than good, the same threshold the QC check panel
 * uses. A check that ran and passed says nothing about this observation.
 *
 * @param {object} row one observation, with its item columns.
 * @param {object} variable a `variables` entry of catalog.json.
 * @param {Array<object>} [variables] the `variables` array of catalog.json,
 *                        needed to tell a per-variable column from a
 *                        per-profile one.
 * @returns {{decisive: Array<object>, others: Array<object>}} checks as
 *          `qcCheck` returns them with a `flag` added, worst first.
 */
export function firedChecks(row, variable, variables = []) {
  const computed = row[variable.nrt_flag];
  const decisive = [];
  const others = [];

  for (const [column, value] of Object.entries(row)) {
    if (!isItemColumn(column)) continue;
    if (value === null || value === undefined) continue;
    const flag = Number(value);
    if (!(flag > 1)) continue;
    if (!checkAppliesTo(column, variable, variables)) continue;
    const check = { ...qcCheck(column, variables), flag };
    const decided =
      computed !== null && computed !== undefined && flag === Number(computed);
    (decided ? decisive : others).push(check);
  }

  const worstFirst = (a, b) => b.flag - a.flag || a.label.localeCompare(b.label);
  decisive.sort(worstFirst);
  others.sort(worstFirst);
  return { decisive, others };
}

/**
 * An underscored name as a sentence: `stuck_value` becomes `Stuck value`.
 *
 * @param {string} name
 * @returns {string}
 */
function sentenceCase(name) {
  const words = name.replace(/_/g, " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}
