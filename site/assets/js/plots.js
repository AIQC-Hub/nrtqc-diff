/**
 * The profile plots: measurement on the x axis, pressure down the y axis.
 *
 * Plotly is used for one reason: pan, box zoom, scroll zoom and reset come
 * with it, and a QC reader spends most of the time zooming into a few
 * decibars around a flagged point. It is vendored locally by
 * scripts/fetch_assets.sh; see docs/SITE.md for the alternatives considered.
 */

import { LIB_ROOT } from "./db.js";
import { dataModeWithMeaning, firedChecks, flagWithMeaning } from "./labels.js";

let plotlyPromise = null;

/**
 * Load Plotly once per page, from the vendored copy.
 *
 * @returns {Promise<object>} the Plotly namespace.
 */
export function loadPlotly() {
  if (plotlyPromise === null) {
    plotlyPromise = new Promise((resolve, reject) => {
      if (window.Plotly) {
        resolve(window.Plotly);
        return;
      }
      const script = document.createElement("script");
      script.src = LIB_ROOT + "plotly/plotly.min.js";
      script.onload = () => resolve(window.Plotly);
      script.onerror = () =>
        reject(
          new Error(
            "Could not load libs/plotly/plotly.min.js. Run: bash scripts/fetch_assets.sh"
          )
        );
      document.head.appendChild(script);
    });
  }
  return plotlyPromise;
}

/**
 * The interval an axis is allowed to reach, from the values drawn on it.
 *
 * Plotly lets you zoom and pan as far as you like by default, and a reader
 * who scrolls out once too often ends up looking at an empty frame with the
 * cast a speck in the corner, then has to double click to find it again.
 * `minallowed` and `maxallowed` stop the range leaving this interval, so
 * zooming out ends at the data rather than continuing into nothing.
 *
 * The margin is what keeps a point at the extreme off the frame edge: the
 * limits have to sit slightly outside the data, or the initial autorange gets
 * clamped to the data itself and the deepest marker is drawn on the axis.
 *
 * @param {Array<number>} values the values drawn on the axis, nulls included.
 * @param {number} [margin=0.05] how far past the data the limits sit, as a
 *                 share of the span.
 * @returns {object} `{minallowed, maxallowed}`, or `{}` when there is nothing
 *          finite to bound, which leaves the axis unconstrained.
 */
export function axisBounds(values, margin = 0.05) {
  let low = Infinity;
  let high = -Infinity;
  for (const value of values) {
    if (!Number.isFinite(value)) continue;
    if (value < low) low = value;
    if (value > high) high = value;
  }
  if (low > high) return {};

  const span = high - low;
  // A profile can be one observation deep, or hold one value repeated down
  // the cast. An axis whose two limits are equal has nothing to draw in, so
  // fall back to a margin that does not depend on the span.
  const pad = span > 0 ? span * margin : Math.max(Math.abs(high) * margin, 0.5);
  return { minallowed: low - pad, maxallowed: high + pad };
}

/**
 * The axis settings that hold one axis to its data.
 *
 * The range is set outright rather than left to autorange. The opening view
 * is the whole allowed interval either way, and stating it keeps the axis
 * pointing the right way: with `minallowed` and `maxallowed` in place,
 * Plotly's autorange sometimes returns the pair the other way round and draws
 * the axis backwards. Salinity, which falls as pressure rises, came out
 * running from 7.4 down to 7.0 across the page.
 *
 * @param {Array<number>} values the values drawn on the axis.
 * @param {object} [options]
 * @param {boolean} [options.reversed=false] whether the axis runs downwards,
 *                  as the pressure axis does.
 * @returns {object} settings to merge into the axis, empty but for the
 *          direction when there is nothing finite to bound.
 */
function axisLimits(values, options = {}) {
  const { reversed = false } = options;
  const { minallowed, maxallowed } = axisBounds(values);
  if (minallowed === undefined) {
    return reversed ? { autorange: "reversed" } : {};
  }
  return {
    minallowed,
    maxallowed,
    range: reversed ? [maxallowed, minallowed] : [minallowed, maxallowed],
  };
}

/**
 * Keep a drag from squeezing the range against the axis limits.
 *
 * Plotly enforces `minallowed` and `maxallowed` one edge at a time. Drag past
 * a limit and the edge against it is held while the far edge keeps coming, so
 * the pan quietly turns into a zoom: an axis already showing its whole range
 * creeps inwards every time the reader drags. A pan is a translation, so the
 * span is the thing to defend. Catch the drag, and if the span came back
 * smaller, restore it against whichever limit the drag ran into.
 *
 * Only a drag of the pan tool is watched. A box zoom is a drag that narrows
 * the range on purpose, and a scroll wheel changes it with no mouse button
 * down at all, so both pass straight through.
 *
 * @param {object} Plotly the Plotly namespace.
 * @param {HTMLElement} node the plot node, already drawn.
 * @param {Array<string>} [axes] the layout names of the axes to defend, for a
 *        figure with more than one x axis.
 */
function holdSpanWhileDragging(Plotly, node, axes = ["xaxis", "yaxis"]) {
  let started = null;
  let correcting = false;

  // `_fullLayout` is the only place the current range can be read from
  // whatever put it there: `node.layout` carries no range until something
  // sets one, and an autoranged axis never does.
  const rangeOf = (name) => node._fullLayout[name].range;
  const spanOf = (name) => Math.abs(rangeOf(name)[1] - rangeOf(name)[0]);
  const spans = () => Object.fromEntries(axes.map((name) => [name, spanOf(name)]));

  node.addEventListener("mousedown", () => {
    started = spans();
  });

  node.on("plotly_relayout", () => {
    const wanted = started;
    started = null;
    if (!wanted || correcting) return;
    // Only the pan tool is watched. With the zoom tool a drag draws a box,
    // and narrowing the range is the whole point of it.
    if (node._fullLayout.dragmode !== "pan") return;

    const update = {};
    for (const name of axes) {
      const axis = node._fullLayout[name];
      const { minallowed, maxallowed } = axis;
      if (!Number.isFinite(minallowed) || !Number.isFinite(maxallowed)) continue;

      const range = rangeOf(name);
      const span = Math.abs(range[1] - range[0]);
      // Only a shrink is ever wrong here: a double click reset grows the
      // span back, and nothing else that reaches this point changes it.
      if (span >= wanted[name] * (1 - 1e-9)) continue;

      const limit = maxallowed - minallowed;
      const width = Math.min(wanted[name], limit);
      const tolerance = limit * 1e-6;
      const anchorLow = Math.min(...range) - minallowed <= tolerance;
      const restored = anchorLow
        ? [minallowed, minallowed + width]
        : [maxallowed - width, maxallowed];
      // The pressure axis runs downwards, so its range is stored high first.
      update[`${name}.range`] = range[0] > range[1] ? restored.reverse() : restored;
    }

    if (Object.keys(update).length === 0) return;
    correcting = true;
    Plotly.relayout(node, update).finally(() => {
      correcting = false;
    });
  });
}

/**
 * The flags on one observation, as the hover box says them.
 *
 * Both flag columns are named in words with the column under the words, the
 * same pairing the contingency tables head their axes with, because a hover
 * box reading `temp_qc = 4, temp_nrt_flag = 3` needs the schema to be read at
 * all. The values carry the word the IOC/Argo scheme gives them.
 *
 * Then the part the plot alone cannot answer: the computed flag is a roll-up,
 * so the box names the checks behind it. The ones holding the computed value
 * set it; anything else that fired is listed under them with its own flag, so
 * a reader can see that a spike was called bad while the gradient check only
 * called it probably good.
 *
 * Last, the data mode of every configured column, because a delayed mode
 * input flag is an operator's decision rather than an automated one, and
 * that changes what a disagreement means.
 *
 * @param {object} row one observation.
 * @param {object} variable a `variables` entry of catalog.json.
 * @param {Array<object>} variables the `variables` array of catalog.json.
 * @param {object|null} dataMode the `data_mode` entry of catalog.json.
 * @returns {string} Plotly hover markup, one item per line.
 */
function flagStory(row, variable, variables, dataMode) {
  // Muted, like the column names elsewhere on the dashboard: it answers a
  // second question, asked by fewer readers than ask the first.
  const column = (name) => `<span style="color:#667079">${name}</span>`;
  const lines = [
    `Flag in the input data ${column(variable.flag)}: ` +
      flagWithMeaning(row[variable.flag]),
    `Flag nrtqclib computed ${column(variable.nrt_flag)}: ` +
      flagWithMeaning(row[variable.nrt_flag]),
  ];

  const { decisive, others } = firedChecks(row, variable, variables);
  if (decisive.length > 0) {
    // No flag value beside these: it is the computed one, on the line above.
    lines.push(`Set by: ${decisive.map((check) => check.label).join(", ")}`);
  }
  if (others.length > 0) {
    const heading = decisive.length > 0 ? "Also fired" : "Fired";
    const named = others.map((check) => `${check.label} (${check.flag})`);
    lines.push(`${heading}: ${named.join(", ")}`);
  }
  if (decisive.length === 0 && others.length === 0) {
    lines.push("No nrtqclib check flagged this observation.");
  }
  if (dataMode) {
    const modes = dataMode.columns.map(
      (name) => `${dataModeWithMeaning(row[name])} ${column(name)}`
    );
    lines.push(`Data mode: ${modes.join(", ")}`);
  }
  return lines.join("<br>");
}

/**
 * Draw one variable of one profile.
 *
 * Every observation is drawn twice: once as a thin grey line giving the shape
 * of the cast, and once as a marker coloured by which source flagged it. The
 * line is what makes a single flagged point readable as a spike rather than
 * as a dot in space.
 *
 * @param {Array<object>} rows the profile's observations, any order.
 * @param {object} options
 * @param {object} options.variable a `variables` entry from catalog.json.
 * @param {Array<object>} options.statuses the `statuses` array of catalog.json.
 * @param {Array<object>} [options.variables] the `variables` array of
 *   catalog.json, which the hover text needs to tell a check that reads this
 *   variable from one that judges the whole profile. Left out, only this
 *   variable's own columns are recognised.
 * @param {object} [options.dataMode] the `data_mode` entry of catalog.json.
 *   Given, a delayed mode observation is drawn as a diamond rather than a
 *   circle, in the same colour, and the hover box names every data mode.
 * @param {number} [options.height] the plot height in pixels. Left out, the
 *   plot fills the box it is put in: it is created responsive, so it follows
 *   that box for the life of the page.
 * @returns {Promise<HTMLElement>} the plot node.
 */
export async function profilePlot(rows, options) {
  const {
    variable,
    statuses,
    height,
    variables = [variable],
    dataMode = null,
  } = options;
  const delayed = (row) => Boolean(dataMode && row[dataMode.delayed_column]);
  const node = document.createElement("div");
  node.className = "nq-plot";

  const measured = rows.filter(
    (row) => row[variable.name] !== null && row[variable.name] !== undefined
  );
  if (measured.length === 0) {
    node.textContent = `No ${variable.label.toLowerCase()} measurements in this profile.`;
    node.classList.add("nq-empty");
    return node;
  }

  const Plotly = await loadPlotly();
  const ordered = [...measured].sort((a, b) => a.pres - b.pres);

  const traces = [
    {
      x: ordered.map((row) => row[variable.name]),
      y: ordered.map((row) => row.pres),
      mode: "lines",
      type: "scatter",
      line: { color: "#cfd6dd", width: 1 },
      hoverinfo: "skip",
      showlegend: false,
      name: "profile",
    },
  ];

  for (const status of statuses) {
    const subset = ordered.filter(
      (row) => row[variable.status_column] === status.key
    );
    if (subset.length === 0) continue;
    const quiet = status.key === "agree_good";
    traces.push({
      x: subset.map((row) => row[variable.name]),
      y: subset.map((row) => row.pres),
      customdata: subset.map((row) => [
        row.observation_no,
        flagStory(row, variable, variables, dataMode),
      ]),
      mode: "markers",
      type: "scatter",
      name: status.label,
      marker: {
        color: status.color,
        // A delayed mode observation keeps its category colour and changes
        // shape, so the colour still answers "which source flagged it". The
        // small grey markers of "neither flagged" are drawn open, because a
        // filled grey diamond of that size is not told from a circle.
        symbol: subset.map((row) =>
          delayed(row) ? (quiet ? "diamond-open" : "diamond") : "circle"
        ),
        size: subset.map((row) => (quiet ? (delayed(row) ? 6 : 5) : 9)),
        // An open marker is drawn by its line alone, so it needs a width.
        line: {
          color: "#33383d",
          width: quiet ? subset.map((row) => (delayed(row) ? 1.2 : 0)) : 0.8,
        },
      },
      // White box with the category's colour as its border, rather than the
      // colour behind the text: this label is five lines of flags and check
      // names, and white-on-crimson is not a paragraph anybody reads.
      hoverlabel: {
        align: "left",
        bgcolor: "#ffffff",
        bordercolor: status.color,
        font: { color: "#33383d", size: 12 },
      },
      hovertemplate:
        `<b>${variable.label} %{x:.3f}</b> ${variable.unit}<br>` +
        "pressure %{y:.1f} db, observation %{customdata[0]}<br>" +
        "%{customdata[1]}" +
        "<extra>" + status.label + "</extra>",
    });
  }

  const limits = {
    x: axisLimits(ordered.map((row) => row[variable.name])),
    y: axisLimits(ordered.map((row) => row.pres), { reversed: true }),
  };

  const layout = {
    ...(height === undefined ? {} : { height }),
    margin: { l: 58, r: 16, t: 34, b: 44 },
    title: {
      text: variable.label,
      font: { size: 14 },
      x: 0,
      xanchor: "left",
    },
    xaxis: {
      title: { text: variable.unit ? `${variable.label} (${variable.unit})` : variable.label },
      zeroline: false,
      gridcolor: "#eceff2",
      ...limits.x,
    },
    yaxis: {
      title: { text: "Pressure (db)" },
      gridcolor: "#eceff2",
      ...limits.y,
    },
    showlegend: false,
    plot_bgcolor: "#ffffff",
    paper_bgcolor: "#ffffff",
    hovermode: "closest",
  };

  const config = {
    responsive: true,
    scrollZoom: true,
    displaylogo: false,
    modeBarButtonsToRemove: ["select2d", "lasso2d", "toggleSpikelines"],
  };

  await Plotly.newPlot(node, traces, layout, config);
  if (height === undefined) fitToBox(Plotly, node);
  if (limits.x.minallowed !== undefined || limits.y.minallowed !== undefined) {
    holdSpanWhileDragging(Plotly, node);
  }
  return node;
}

/**
 * The shallowest and deepest pressure among a profile's observations.
 *
 * A loop rather than `Math.min(...)`, which spreads every observation onto
 * the stack.
 *
 * @param {Array<object>} rows the profile's observations.
 * @returns {Array<number>|null} `[shallowest, deepest]`, or null when no
 *          observation has a pressure.
 */
export function pressureRange(rows) {
  let range = null;
  for (const { pres } of rows) {
    if (pres === null || pres === undefined) continue;
    range = range ? [Math.min(range[0], pres), Math.max(range[1], pres)] : [pres, pres];
  }
  return range;
}

/**
 * The column a profile's levels are joined in, on the Values page.
 *
 * `src_observation_no` is the level's place in its record as the source file
 * stored it, which ctddump keeps from 0.42 on, with the record in
 * `src_profile_no`. Before that the only order there is is
 * `observation_no`, which ctddump numbers after sorting by pressure. Asked
 * of the rows rather than of the catalog, so the page follows whichever data
 * it is given.
 *
 * @param {Array<object>} rows the profile's observations.
 * @returns {string} `src_observation_no` or `observation_no`.
 */
export function levelOrderColumn(rows) {
  const stored = rows.some(
    (row) => row.src_observation_no !== null && row.src_observation_no !== undefined
  );
  return stored ? "src_observation_no" : "observation_no";
}

/**
 * Draw every variable of one profile as lines in level order, no QC.
 *
 * The Values page asks what the values themselves do: whether a profile
 * holds two passes, where a cast turns, whether a sensor broke. Markers
 * coloured by flag answer a different question and hide the shape under
 * them, so here each variable is one line joining its levels in order, with
 * a small dot at each level so that the spacing of the levels shows too: a
 * merge of several passes is often twice as dense as the platform's clean
 * casts.
 *
 * One figure with a column per variable, all on one pressure axis. Merged
 * passes are read by holding temperature against salinity at the same depth,
 * so zooming into a few decibars of one has to zoom the other with it.
 *
 * In the stored order, a profile joined from several records of the file is
 * drawn record by record, in the order of their numbers, with a break in the
 * line between two records: the order inside a record is the file's, the
 * order between records is not.
 *
 * @param {Array<object>} rows the profile's observations, any order.
 * @param {object} options
 * @param {Array<object>} options.variables the `variables` array of
 *   catalog.json, one column each, in that order.
 * @param {string} [options.order] the column the levels are joined in;
 *   `levelOrderColumn(rows)` when left out.
 * @returns {Promise<HTMLElement>} the plot node.
 */
export async function valuesPlot(rows, options) {
  const { variables, order = levelOrderColumn(rows) } = options;
  const node = document.createElement("div");
  node.className = "nq-plot nq-values-plot";

  const stored = order === "src_observation_no";
  const record = (row) => (stored ? Number(row.src_profile_no) : 0);
  const ordered = [...rows].sort(
    (a, b) => record(a) - record(b) || Number(a[order]) - Number(b[order])
  );
  const records = new Set(ordered.map(record)).size;
  const series = variables.map((variable) =>
    ordered.filter((row) => Number.isFinite(row[variable.name]) && Number.isFinite(row.pres))
  );
  // A level's place in words for the hover box; the record only when the
  // profile joins more than one.
  const place = (row) =>
    stored && records > 1
      ? `record ${row.src_profile_no}, level ${row[order]}`
      : `level ${row[order]}`;
  // The values of one column, with a gap between two records so the line
  // does not join them.
  const column = (levels, value) => {
    const out = [];
    levels.forEach((row, at) => {
      if (at > 0 && record(row) !== record(levels[at - 1])) out.push(null);
      out.push(value(row));
    });
    return out;
  };
  if (series.every((levels) => levels.length === 0)) {
    node.textContent = "No measurements in this profile.";
    node.classList.add("nq-empty");
    return node;
  }

  const Plotly = await loadPlotly();
  const gap = 0.06;
  const width = (1 - gap * (variables.length - 1)) / variables.length;
  const axisName = (index) => (index === 0 ? "x" : `x${index + 1}`);
  const layoutName = (index) => (index === 0 ? "xaxis" : `xaxis${index + 1}`);

  const traces = [];
  const layout = {
    margin: { l: 58, r: 16, t: 16, b: 44 },
    showlegend: false,
    plot_bgcolor: "#ffffff",
    paper_bgcolor: "#ffffff",
    hovermode: "closest",
    yaxis: {
      title: { text: "Pressure (db)" },
      gridcolor: "#eceff2",
      ...axisLimits(
        series.flat().map((row) => row.pres),
        { reversed: true }
      ),
    },
  };

  variables.forEach((variable, index) => {
    const levels = series[index];
    const start = index * (width + gap);
    traces.push({
      x: column(levels, (row) => row[variable.name]),
      y: column(levels, (row) => row.pres),
      customdata: column(levels, place),
      connectgaps: false,
      xaxis: axisName(index),
      yaxis: "y",
      type: "scatter",
      mode: "lines+markers",
      line: { color: "#33383d", width: 1 },
      marker: { color: "#33383d", size: 3 },
      name: variable.label,
      hoverlabel: {
        align: "left",
        bgcolor: "#ffffff",
        bordercolor: "#33383d",
        font: { color: "#33383d", size: 12 },
      },
      hovertemplate:
        `<b>${variable.label} %{x:.3f}</b> ${variable.unit ?? ""}<br>` +
        "pressure %{y:.1f} db, %{customdata}" +
        "<extra></extra>",
    });
    layout[layoutName(index)] = {
      domain: [start, start + width],
      anchor: "y",
      title: {
        text: variable.unit ? `${variable.label} (${variable.unit})` : variable.label,
      },
      zeroline: false,
      gridcolor: "#eceff2",
      ...axisLimits(levels.map((row) => row[variable.name])),
    };
  });

  const config = {
    responsive: true,
    scrollZoom: true,
    displaylogo: false,
    modeBarButtonsToRemove: ["select2d", "lasso2d", "toggleSpikelines"],
  };

  await Plotly.newPlot(node, traces, layout, config);
  fitToBox(Plotly, node);
  holdSpanWhileDragging(Plotly, node, [
    "yaxis",
    ...variables.map((_, index) => layoutName(index)),
  ]);
  // After the drag guard, so that it has read the pan before the columns are
  // refitted under it.
  fitValuesToDepth(
    Plotly,
    node,
    traces.map((trace, index) => ({ axis: layoutName(index), x: trace.x, y: trace.y }))
  );
  return node;
}

/**
 * Fit each column's value axis to the levels in the pressure range on screen.
 *
 * The columns share their pressure axis, so zooming into a few decibars of
 * one zooms them all in depth, but each value axis kept the whole profile's
 * range: a salinity zigzag of 0.1 in a column spanning 25 to 35 was a strip
 * one pixel wide. Whenever the pressure range changes, every column the
 * reader did not zoom itself is refitted to the values between the two
 * pressures on screen, with the same margin the opening view has. A column
 * the reader box zoomed, scrolled or dragged keeps the range they gave it;
 * a double click puts every axis back.
 *
 * @param {object} Plotly the Plotly namespace.
 * @param {HTMLElement} node the plot node, already drawn.
 * @param {Array<object>} columns `{axis, x, y}` per column: the layout name
 *        of its value axis, its values and their pressures.
 */
function fitValuesToDepth(Plotly, node, columns) {
  node.on("plotly_relayout", (event) => {
    const keys = Object.keys(event ?? {});
    // Only a change of depth asks for a refit. The refit itself changes
    // value axes alone, so it never sets this off again.
    if (!keys.some((key) => key.startsWith("yaxis"))) return;
    const [top, bottom] = node._fullLayout.yaxis.range;
    const low = Math.min(top, bottom);
    const high = Math.max(top, bottom);

    const update = {};
    for (const { axis, x, y } of columns) {
      if (keys.some((key) => key.startsWith(`${axis}.`))) continue;
      const visible = x.filter(
        (_, index) => Number.isFinite(y[index]) && y[index] >= low && y[index] <= high
      );
      const { minallowed, maxallowed } = axisBounds(visible);
      if (minallowed === undefined) continue;
      const limits = node._fullLayout[axis];
      update[`${axis}.range`] = [
        Math.max(minallowed, limits.minallowed ?? -Infinity),
        Math.min(maxallowed, limits.maxallowed ?? Infinity),
      ];
    }
    if (Object.keys(update).length > 0) Plotly.relayout(node, update);
  });
}

/**
 * Keep a plot the size of the box it is in.
 *
 * A plot is drawn before the page attaches it, so at creation Plotly has
 * nothing to measure and falls back to its own default height; `responsive`
 * only corrects that on a window resize. Watching the node catches the
 * insertion as well as every later change, including a panel that grows
 * because the window did.
 *
 * @param {object} Plotly the loaded Plotly module.
 * @param {HTMLElement} node the plot node.
 * @returns {void}
 */
function fitToBox(Plotly, node) {
  let drawn = "";
  const observer = new ResizeObserver(() => {
    const box = node.getBoundingClientRect();
    if (box.width === 0 || box.height === 0) return;
    const size = `${Math.round(box.width)}x${Math.round(box.height)}`;
    if (size === drawn) return;
    drawn = size;
    Plotly.Plots.resize(node);
  });
  observer.observe(node);
}
