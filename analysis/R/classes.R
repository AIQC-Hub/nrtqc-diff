# Figure of the Why the flags differ page: each class's share of the
# levels a side alone flags, per product, as two heat tables, one above
# the other. A table rather
# than stacked bars: sixteen classes matter on one side or the other, too
# many to colour apart, and the numbers in the cells are what is read.

source("analysis/R/setup.R")
message("Why the flags differ")

classes <- read_table("classes")
rules <- meta$rules$classes
if (!is.null(classes) && !is.null(rules)) {
  class_keys <- names(rules$classes)
  class_names <- unlist(rules$names)[class_keys]
  side_labels <- c(nrtqclib = "nrtqclib only", original = "Original only")
  shares <- classes |>
    with_datasets() |>
    group_by(short, side, class) |>
    summarise(n_levels = sum(n_levels), .groups = "drop") |>
    group_by(short, side) |>
    mutate(share = n_levels / sum(n_levels)) |>
    ungroup() |>
    filter(n_levels > 0) |>
    mutate(
      class = factor(unname(class_names[class]), levels = rev(class_names)),
      side = factor(unname(side_labels[side]), levels = side_labels),
      label = case_when(
        share >= 0.1 ~ percent(share, accuracy = 1),
        share >= 0.001 ~ percent(share, accuracy = 0.1),
        TRUE ~ "<0.1%"
      ),
      # White on the dark cells; the fill is on a square root scale, so
      # half way along it is a quarter.
      ink = ifelse(share >= 0.3, "white", "#0b0b0b")
    )
  if (nrow(shares) > 0) {
    plot <- ggplot(shares, aes(short, class, fill = share)) +
      geom_tile(colour = "white", linewidth = 0.6) +
      geom_text(aes(label = label, colour = ink), size = 2.1) +
      scale_colour_identity() +
      scale_fill_gradient(low = "#eaf2fc", high = "#1f4f99", limits = c(0, 1),
                          trans = "sqrt", guide = "none") +
      scale_x_discrete(position = "top", labels = label_wrap(9)) +
      # One side above the other, each with only the classes it has, so
      # that a product's column is wide enough for its name.
      facet_grid(side ~ ., scales = "free_y", space = "free_y", switch = "y") +
      labs(x = NULL, y = NULL) +
      theme(panel.grid.major = element_blank(),
            axis.ticks = element_blank(),
            axis.text.x = element_text(size = 6.5),
            strip.placement = "outside",
            strip.text.y.left = element_text(angle = 90, hjust = 0.5))
    rows <- n_distinct(paste(shares$side, shares$class))
    save_figure(plot, "classes_shares", height = 24 + 4.6 * rows)
  }
}
