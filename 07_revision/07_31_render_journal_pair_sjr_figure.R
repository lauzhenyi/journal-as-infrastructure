#!/usr/bin/env Rscript

# Render the journal SJR comparison using the manuscript appendix style.
args <- commandArgs(trailingOnly = TRUE)
output <- if (length(args)) args[[1]] else {
  "revision/figures/journal_pair_sjr.pdf"
}
for (expression in parse(file = "scripts/render_appendix_figures.R")) {
  if (is.call(expression) && identical(expression[[1]], as.name("<-")) &&
      identical(expression[[2]], as.name("s1a_data"))) break
  eval(expression)
}

specifications <- c(
  "Common-sample baseline",
  "Signed SJR gap",
  "Signed log-SJR gap"
)
row_labels <- c(
  "Main analysis",
  "SJR difference",
  "Log SJR difference"
)
estimates <- read_csv(
  "revision/analysis/journal_pair_sjr_sensitivity.csv", show_col_types = FALSE
) %>%
  filter(sjr_timing == "Publication years", specification %in% specifications) %>%
  mutate(
    y_position = length(specifications) + 1L - match(specification, specifications),
    main_analysis = specification == specifications[[1]],
    estimate_label = sprintf("%.2f [%.2f, %.2f]", effect_percent, confidence_low, confidence_high)
  )
stopifnot(
  nrow(estimates) == length(specifications),
  !anyNA(estimates$y_position),
  !anyDuplicated(estimates$specification),
  length(unique(estimates$observations)) == 1L
)

figure <- ggplot(estimates, aes(x = effect_percent, y = y_position, colour = main_analysis)) +
  geom_vline(xintercept = 0, colour = dark_grey, linewidth = 0.4) +
  geom_errorbar(
    aes(xmin = confidence_low, xmax = confidence_high),
    orientation = "y", width = 0, linewidth = 0.7
  ) +
  geom_point(aes(shape = main_analysis), size = 2.2) +
  geom_text(
    aes(y = y_position + 0.29, label = estimate_label),
    family = font_family, size = 2.55
  ) +
  scale_colour_manual(values = c(`TRUE` = ink, `FALSE` = blue), guide = "none") +
  scale_shape_manual(values = c(`TRUE` = 18, `FALSE` = 16), guide = "none") +
  scale_y_continuous(
    breaks = seq_along(row_labels), labels = rev(row_labels),
    limits = c(0.55, length(row_labels) + 0.63)
  ) +
  scale_x_continuous(
    breaks = seq(-10, 0, by = 2),
    limits = c(floor(min(estimates$confidence_low)), 0.6)
  ) +
  labs(x = "Percent change in CJR when EffJ doubles", y = NULL, title = "SJR in publication years") +
  theme_appendix() +
  theme(axis.ticks.y = element_blank())

ggsave(output, figure, device = cairo_pdf, width = 183, height = 62, units = "mm", bg = "white")
