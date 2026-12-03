#!/usr/bin/env Rscript

# Render the broad-field journal proxy threshold sensitivity figure.

suppressPackageStartupMessages({
  library(ggplot2)
  library(readr)
})

arguments <- commandArgs(trailingOnly = TRUE)
project_root <- if (length(arguments) >= 1L) arguments[[1]] else "."
input_path <- if (length(arguments) >= 2L) {
  arguments[[2]]
} else {
  file.path(
    project_root,
    "results",
    "direct_outcome_gap",
    "broad_field_journal_proxy_results.csv"
  )
}
output_path <- if (length(arguments) >= 3L) {
  arguments[[3]]
} else {
  file.path(
    project_root,
    "results",
    "direct_outcome_gap",
    "figures",
    "appendix",
    "figure_s5_broad_field_journal_proxy.pdf"
  )
}

data <- read_csv(input_path, show_col_types = FALSE)
dir.create(dirname(output_path), recursive = TRUE, showWarnings = FALSE)
data$threshold_label <- factor(
  sprintf("%.1f (%d journals; %s model pairs)",
          data$minimum_effective_fields,
          data$journal_count,
          format(data$model_observations, big.mark = ",")),
  levels = rev(sprintf("%.1f (%d journals; %s model pairs)",
                       data$minimum_effective_fields,
                       data$journal_count,
                       format(data$model_observations, big.mark = ",")))
)
data$annotation <- sprintf(
  "%+.2f%% [%+.2f, %+.2f]",
  data$cjr_change_percent_for_effj_doubling,
  data$confidence_low,
  data$confidence_high
)

plot <- ggplot(
  data,
  aes(x = cjr_change_percent_for_effj_doubling, y = threshold_label)
) +
  geom_vline(xintercept = 0, colour = "#666666", linewidth = 0.45) +
  geom_errorbar(
    aes(xmin = confidence_low, xmax = confidence_high),
    orientation = "y",
    width = 0,
    linewidth = 1.2,
    colour = "#0072B2"
  ) +
  geom_point(size = 3.5, colour = "#0072B2") +
  geom_text(
    aes(label = annotation),
    nudge_y = 0.24,
    size = 20 / (72.27 / 25.4),
    family = "Arial",
    colour = "#0072B2"
  ) +
  scale_x_continuous(limits = range(pretty(c(data$confidence_low, data$confidence_high, 0), n = 6))) +
  scale_y_discrete(expand = expansion(add = c(0.45, 0.7))) +
  labs(
    x = "Adjusted CJR change (%) when EffJ doubles",
    y = "Minimum effective number of fields"
  ) +
  theme_classic(base_family = "Arial", base_size = 20) +
  theme(
    axis.title = element_text(size = 23, colour = "#171717"),
    axis.text = element_text(size = 20, colour = "#171717"),
    plot.margin = margin(12, 16, 12, 12)
  )

ggsave(
  output_path,
  plot,
  device = cairo_pdf,
  width = 366 / 25.4,
  height = 164 / 25.4,
  units = "in",
  bg = "white"
)
