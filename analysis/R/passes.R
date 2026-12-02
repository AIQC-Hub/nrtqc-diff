# Figures of the Merged passes and upcasts page: how nrtqclib's flags fall
# on the profiles ctddump marks as holding several passes, and on the
# upcasts it keeps apart, against downcasts; and a climb against its own
# dive.

source("analysis/R/setup.R")
message("Merged passes and upcasts")

pass_labels <- c(down = "Downcast", up = "Upcast", mixed = "Merged passes")
pass_colours <- c("Downcast" = "#2a78d6", "Upcast" = "#7d5ba6",
                  "Merged passes" = "#cc3355")
pass_label <- function(key) factor(unname(pass_labels[key]), levels = pass_labels)

# The nrtqclib checks that compare a level with its neighbours, and the
# pressure check, which a repeated pressure fails.
tests <- c("pressure_increasing", "spike", "gradient", "density_inversion")

# The fewest levels behind a bar, and behind a climb or dive bar: a product
# with a pair or two is left out of the pairs figure.
min_levels <- 1000
min_pair_levels <- 10000

items <- read_table("passes_items")
if (!is.null(items)) {
  # Every product and data mode at sea, per pass: the levels each check
  # fails, per thousand levels with a value.
  rates <- items |>
    filter(item %in% tests) |>
    with_datasets() |>
    group_by(short, variable, cast_pass, item) |>
    summarise(n = sum(n_obs), failed = sum(n_flagged), .groups = "drop") |>
    filter(n >= min_levels) |>
    mutate(
      rate = 1000 * failed / n,
      pass = pass_label(cast_pass),
      check = check_label(item),
      variable = variable_label(variable)
    )
  if (nrow(rates) > 0) {
    plot <- ggplot(rates, aes(rate, forcats::fct_rev(short), fill = pass)) +
      geom_col(width = 0.75, position = position_dodge2(width = 0.8, reverse = TRUE)) +
      facet_grid(variable ~ check, scales = "free_x",
                 labeller = labeller(check = label_wrap_gen(14))) +
      scale_fill_manual(values = pass_colours, drop = TRUE) +
      scale_x_continuous(trans = "sqrt", breaks = c(0, 1, 5, 10, 50, 200, 500),
                         expand = expansion(mult = c(0, 0.05))) +
      labs(x = "Levels nrtqclib fails, per thousand (square root scale)", y = NULL,
           fill = NULL) +
      theme(panel.spacing.x = unit(4, "mm"), legend.position = "top")
    save_figure(plot, "passes_tests", height = 40 + 6 * n_distinct(rates$short) *
                  n_distinct(rates$variable))
  }

  # A climb against its own dive: the pairs of an upcast kept apart and the
  # downcast of the same platform, time and position.
  pairs <- items |>
    filter(paired, item %in% tests, cast_pass %in% c("down", "up")) |>
    with_datasets() |>
    group_by(short, variable, cast_pass, item) |>
    summarise(n = sum(n_obs), failed = sum(n_flagged), .groups = "drop") |>
    filter(n >= min_pair_levels) |>
    mutate(
      rate = 1000 * failed / n,
      pass = pass_label(cast_pass),
      check = check_label(item),
      variable = variable_label(variable)
    )
  if (nrow(pairs) > 0) {
    plot <- ggplot(pairs, aes(rate, forcats::fct_rev(short), fill = pass)) +
      geom_col(width = 0.75, position = position_dodge2(width = 0.8, reverse = TRUE)) +
      facet_grid(variable ~ check, scales = "free_x",
                 labeller = labeller(check = label_wrap_gen(14))) +
      scale_fill_manual(values = pass_colours, drop = TRUE) +
      scale_x_continuous(expand = expansion(mult = c(0, 0.05)),
                         breaks = function(lim) pretty(c(0, lim[2]), n = 3)) +
      labs(x = "Levels nrtqclib fails, per thousand", y = NULL, fill = NULL) +
      theme(panel.spacing.x = unit(4, "mm"), legend.position = "top")
    save_figure(plot, "passes_pairs", height = 35 + 6 * n_distinct(pairs$short) *
                  n_distinct(pairs$variable))
  }
}
