# Figures of the Pressure order and upcasts page: how the profiles nrtqclib
# tested were stored in their source files, what ctddump (0.38 on) did with
# the full casts, and how the flags differ by the way a profile was stored.

source("analysis/R/setup.R")
message("Pressure order and upcasts")

# The orders of meta.json's rules, in words, and a colour each. Stored in
# order is left out of the bars: it is the rest of every product.
orders <- meta$rules$pres_order
order_keys <- orders$orders
order_labels <- unlist(orders$labels)[order_keys]
order_colours <- c(
  "Stored bottom up" = "#9ec5f0",
  "Stored down and up" = "#cc3355",
  "Merged from several" = "#f0a33a",
  "Full cast in one record, its downcast" = "#2a78d6",
  "Down and up records, downcast in order" = "#1baf7a",
  "Down and up records, downcast out of order" = "#0b6e4f",
  "Down and up records told apart by the direction mark" = "#8fd4b8",
  "Down and up records told apart by the direction mark, downcast out of order" = "#4f9c80",
  "Upcast records only" = "#7d5ba6",
  "Full cast kept whole" = "#333333",
  "Full cast left whole, marked mixed" = "#e07b91",
  "Upcast kept apart" = "#b39ddb"
)
order_label <- function(key) {
  factor(unname(order_labels[key]), levels = unname(order_labels))
}

# The fewest levels behind a bar of the test and status figures.
min_levels <- 100

# Every profile nrtqclib tested, by the way it was stored, as a share of the
# product's profiles; the label gives the share not stored in order and, in
# brackets, the number of those profiles.
profiles <- read_table("pres_order_profiles")
if (!is.null(profiles)) {
  profiles <- profiles |>
    with_datasets() |>
    group_by(dataset_id) |>
    mutate(share = n_profiles / sum(n_profiles)) |>
    ungroup() |>
    filter(pres_order != "monotonic") |>
    mutate(order = order_label(pres_order))
  totals <- profiles |>
    group_by(short) |>
    summarise(share = sum(share), n = sum(n_profiles), .groups = "drop")

  plot <- ggplot(profiles, aes(share, forcats::fct_rev(short), fill = order)) +
    geom_col(width = 0.7, colour = "white", linewidth = 0.3,
             position = position_stack(reverse = TRUE)) +
    geom_text(data = totals, inherit.aes = FALSE,
              aes(share, forcats::fct_rev(short),
                  label = paste0(percent(share, accuracy = 0.1), "  (", comma(n), ")")),
              hjust = -0.08, size = 2.4) +
    scale_fill_manual(values = order_colours, drop = TRUE) +
    scale_x_continuous(labels = label_percent(), expand = expansion(mult = c(0, 0.3))) +
    labs(x = "Profiles tested, share of the product's", y = NULL, fill = NULL) +
    guides(fill = guide_legend(ncol = 2))
  save_figure(plot, "upcast_orders", height = 85)
}

# The NRT levels compared, from the item cube: the products with a full cast
# among their NRT profiles only.
cube <- read_table("items_cube")
cast_orders <- unname(unlist(orders$cast_order_values %||% orders$cast_orders))
if (!is.null(cube)) {
  with_casts <- cube |>
    filter(pres_order %in% cast_orders) |>
    distinct(dataset_id) |>
    pull(dataset_id)
  cube <- cube |>
    filter(dataset_id %in% with_casts, !is.na(pres_order)) |>
    with_datasets()

  # The share of levels each side flags, by order: both, the input only,
  # nrtqclib only.
  flagged <- c("agree_bad", "original_only", "nrtqclib_only")
  status <- cube |>
    filter(status != "no_input_flag") |>
    group_by(short, variable, pres_order, status) |>
    summarise(n = sum(n_obs), .groups = "drop") |>
    group_by(short, variable, pres_order) |>
    mutate(total = sum(n), share = n / total) |>
    ungroup() |>
    filter(total >= min_levels, status %in% flagged) |>
    mutate(
      order = forcats::fct_rev(order_label(pres_order)),
      status = status_label(status),
      variable = variable_label(variable)
    )
  if (nrow(status) > 0) {
    plot <- ggplot(status, aes(share, order, fill = status)) +
      geom_col(width = 0.7, colour = "white", linewidth = 0.3,
               position = position_stack(reverse = TRUE)) +
      facet_grid(short ~ variable, scales = "free_y", space = "free_y") +
      scale_fill_manual(values = status_colours, drop = TRUE) +
      scale_x_continuous(labels = label_percent()) +
      labs(x = "NRT levels with an input flag, share flagged", y = NULL, fill = NULL) +
      theme(strip.text.y = element_text(angle = 0, hjust = 0))
    save_figure(plot, "upcast_status", height = 30 + 9 * n_distinct(status$order) *
                  n_distinct(status$short) / 2)
  }

  # The tests that compare a level with its neighbours in pressure, and the
  # pressure check: the share of levels nrtqclib fails, by order.
  tests <- c("pressure_increasing", "spike", "gradient", "digit_rollover",
             "density_inversion")
  tests <- intersect(tests, names(cube))
  failing <- cube |>
    select(short, variable, pres_order, n_obs, all_of(tests)) |>
    pivot_longer(all_of(tests), names_to = "item", values_to = "failed") |>
    group_by(short, variable, pres_order, item) |>
    summarise(n = sum(n_obs), n_failed = sum(n_obs[failed > 0]), .groups = "drop") |>
    filter(n >= min_levels) |>
    mutate(
      share = n_failed / n,
      order = forcats::fct_rev(order_label(pres_order)),
      check = check_label(item),
      variable = variable_label(variable)
    )
  if (nrow(failing) > 0) {
    plot <- ggplot(failing, aes(share, order, fill = variable)) +
      geom_col(width = 0.7, position = position_dodge(width = 0.75)) +
      facet_grid(short ~ check, scales = "free_y", space = "free_y",
                 labeller = labeller(check = label_wrap_gen(12))) +
      scale_fill_manual(values = c("#2a78d6", "#eb6834")) +
      scale_x_continuous(labels = label_percent(accuracy = 1),
                         breaks = function(lim) pretty(c(0, lim[2]), n = 2)) +
      labs(x = "NRT levels nrtqclib fails, share", y = NULL, fill = NULL) +
      theme(strip.text.y = element_text(angle = 0, hjust = 0),
            panel.spacing.x = unit(4, "mm"))
    save_figure(plot, "upcast_tests", height = 30 + 9 * n_distinct(failing$order) *
                  n_distinct(failing$short) / 2)
  }
}
