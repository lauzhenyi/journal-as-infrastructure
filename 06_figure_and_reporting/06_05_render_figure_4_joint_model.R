#!/usr/bin/env Rscript

# Render Figure 4: the joint EffJ, early CJR, and later uptake model.

Sys.setenv(XDG_CACHE_HOME = "/private/tmp/journal_structure_font_cache")
dir.create(Sys.getenv("XDG_CACHE_HOME"), recursive = TRUE, showWarnings = FALSE)

suppressPackageStartupMessages({
  library(data.table)
  library(ggplot2)
  library(patchwork)
})

point_path <- "results/cumulative_handoff/joint_effj_cjr_handoff_results.csv"
draw_path <- "results/cumulative_handoff/joint_effj_cjr_handoff_bootstrap_draws.csv"
permutation_draw_path <- "revision/analysis/fine_cluster_permutation_statistics.csv"
permutation_summary_path <- "revision/analysis/claim_audit/fine_permutation_level.csv"
figure_dir <- Sys.getenv("JASIST_FIGURE_DIRECTORY", "results/direct_outcome_gap/figures/main")
dir.create(figure_dir, recursive = TRUE, showWarnings = FALSE)

font_family <- "Arial"
ink <- "#171717"
blue <- "#0072B2"
grey <- "#666666"
orange <- "#D55E00"
green <- "#009E73"
light_grey <- "#E2E2E2"

point <- fread(point_path)[universe == "full" & analytic_field == "pooled"]
draws <- fread(draw_path)[universe == "full"]
permutation_draws <- fread(permutation_draw_path)[universe == "full" & draw > 0]
permutation_summary <- fread(permutation_summary_path)[universe == "full"]
stopifnot(
  nrow(permutation_draws) == permutation_summary$shuffles,
  all(permutation_draws$pairs == permutation_summary$opportunities)
)

transform_percent <- function(x) {
  100 * (exp(x * log(2)) - 1)
}

effect_map <- data.table(
  effect = c(
    "total_log_effect_per_log_effj",
    "direct_log_effect_per_log_effj",
    "indirect_log_effect_per_log_effj"
  ),
  effect_label = c(
    "Total association",
    "Conditional association\nholding early CJR constant",
    "Association through\nearly CJR"
  )
)

forest_data <- melt(
  point,
  measure.vars = effect_map$effect,
  variable.name = "effect",
  value.name = "log_estimate"
)[effect_map, on = "effect"]

bootstrap_intervals <- melt(
  draws,
  id.vars = "repetition",
  measure.vars = effect_map$effect,
  variable.name = "effect",
  value.name = "log_estimate"
)[
  , .(
    lower = transform_percent(quantile(log_estimate, 0.025)),
    upper = transform_percent(quantile(log_estimate, 0.975))
  ),
  by = effect
]

forest_data <- bootstrap_intervals[
  forest_data,
  on = "effect"
][
  , `:=`(
    estimate = transform_percent(log_estimate),
    effect_label = factor(effect_label, levels = rev(effect_map$effect_label))
  )
][
  , estimate_text := sprintf(
    "%.2f%% [%.2f, %.2f]", estimate, lower, upper
  )
][
  , log_text := paste0(
    "log coefficient ",
    sub("-", "\u2212", sprintf("%.6f", log_estimate), fixed = TRUE)
  )
][
  , `:=`(
    label_x = fifelse(
      effect == "indirect_log_effect_per_log_effj", estimate - 0.10, estimate
    ),
    label_hjust = fifelse(
      effect == "indirect_log_effect_per_log_effj", 1, 0.5
    )
  )
]

share_point <- 100 *
  point$indirect_log_effect_per_log_effj /
  point$total_log_effect_per_log_effj

share_draws <- 100 *
  draws$indirect_log_effect_per_log_effj /
  draws$total_log_effect_per_log_effj

share_median <- median(share_draws)
share_interval <- quantile(share_draws, c(0.025, 0.975))

p_path <- ggplot() +
  annotate(
    "rect",
    xmin = c(0.20, 2.68, 5.13), xmax = c(1.68, 4.16, 6.61),
    ymin = 1.20, ymax = 2.28,
    fill = c("#F2F2F2", "#EAF4FB", "#EAF7F1"),
    colour = grey, linewidth = 0.45
  ) +
  annotate(
    "text",
    x = c(0.94, 3.42, 5.87), y = 1.74,
    label = c(
      "Journal\ndispersion\n(EffJ)",
      "Early CJR\nyears y to y+2",
      "Later uptake across\nvs. within journals\nyears y+3 to y+4"
    ),
    family = font_family, fontface = "bold", size = c(3.25, 3.25, 3.00), lineheight = 0.95
  ) +
  annotate(
    "segment", x = 1.82, xend = 2.54, y = 1.74, yend = 1.74,
    colour = blue, linewidth = 0.9
  ) +
  annotate(
    "segment", x = 4.30, xend = 4.99, y = 1.74, yend = 1.74,
    colour = blue, linewidth = 0.9
  ) +
  annotate(
    "text", x = 2.18, y = 2.72,
    label = sprintf(
      "Doubling of EffJ\nassociated with\nearly CJR %.2f%%",
      point$early_cjr_change_percent_per_effj_doubling
    ),
    family = font_family, size = 3.10, colour = blue,
    fontface = "bold", lineheight = 0.95
  ) +
  annotate(
    "text", x = 4.64, y = 2.72,
    label = sprintf(
      "Doubling of early CJR associated with\nlater uptake across vs. within journals\n+%.2f%%",
      transform_percent(point$b_early_log_cjr_to_later_cross_boundary)
    ),
    family = font_family, size = 2.95, colour = blue,
    fontface = "bold", lineheight = 0.95
  ) +
  annotate(
    "curve", x = 1.05, xend = 5.78, y = 1.06, yend = 1.06,
    curvature = 0.17,
    colour = grey, linewidth = 0.75, linetype = "dashed"
  ) +
  annotate(
    "label", x = 3.42, y = 0.18,
    label = sprintf(
      paste0(
        "Doubling of EffJ at fixed early CJR\n",
        "%.2f%% change in the ratio of later uptake"
      ),
      point$direct_change_percent_per_effj_doubling
    ),
    family = font_family, size = 3.10, colour = grey, lineheight = 0.95,
    fill = "white", linewidth = 0, label.padding = unit(0.8, "mm")
  ) +
  coord_cartesian(xlim = c(0.02, 6.80), ylim = c(0.02, 3.00), clip = "off") +
  theme_void(base_family = font_family) +
  theme(plot.margin = margin(4, 6, 4, 4))

p_forest <- ggplot(forest_data, aes(x = estimate, y = effect_label)) +
  geom_vline(xintercept = 0, colour = grey, linewidth = 0.45) +
  geom_errorbar(
    aes(xmin = lower, xmax = upper, colour = effect),
    orientation = "y", width = 0, linewidth = 0.75
  ) +
  geom_point(aes(colour = effect), size = 2.6) +
  geom_text(
    aes(
      x = label_x, label = estimate_text, hjust = label_hjust,
      colour = effect
    ),
    nudge_y = 0.23,
    family = font_family, size = 3.00
  ) +
  geom_text(
    aes(
      x = label_x, label = log_text, hjust = label_hjust,
      colour = effect
    ),
    nudge_y = -0.23,
    family = font_family, size = 2.80
  ) +
  scale_colour_manual(
    values = c(
      total_log_effect_per_log_effj = orange,
      direct_log_effect_per_log_effj = grey,
      indirect_log_effect_per_log_effj = blue
    ),
    guide = "none"
  ) +
  scale_x_continuous(limits = c(-3.35, 0.35), breaks = c(-3, -2, -1, 0)) +
  labs(
    x = "Change in the ratio of later uptake across versus\nwithin journals for a doubling of EffJ (%)",
    y = NULL
  ) +
  theme_classic(base_size = 10.8, base_family = font_family) +
  theme(
    axis.title = element_text(size = 10.8, colour = ink),
    axis.text = element_text(size = 9.8, colour = ink),
    axis.line = element_line(linewidth = 0.4, colour = ink),
    axis.ticks = element_line(linewidth = 0.4, colour = ink),
    plot.margin = margin(3, 8, 4, 6)
  )

p_share <- ggplot() +
  annotate(
    "text", x = 0.50, y = 3.62,
    label = "Through early CJR",
    hjust = 0.5, family = font_family, fontface = "bold",
    size = 3.10, colour = blue
  ) +
  annotate(
    "text", x = 0.50, y = 3.12,
    label = sprintf("%.6f", point$indirect_log_effect_per_log_effj),
    hjust = 0.5, family = font_family, fontface = "bold",
    size = 4.20, colour = blue
  ) +
  annotate(
    "segment", x = 0.13, xend = 0.87, y = 2.80, yend = 2.80,
    linewidth = 0.65, colour = ink
  ) +
  annotate(
    "text", x = 0.50, y = 2.46,
    label = sprintf("%.6f", point$total_log_effect_per_log_effj),
    hjust = 0.5, family = font_family, fontface = "bold",
    size = 4.20, colour = orange
  ) +
  annotate(
    "text", x = 0.50, y = 2.02,
    label = "Total association",
    hjust = 0.5, family = font_family, fontface = "bold",
    size = 3.10, colour = orange
  ) +
  annotate(
    "text", x = 0.45, y = 1.42,
    label = "\u00d7 100 =",
    hjust = 1, family = font_family, fontface = "bold",
    size = 3.25, colour = ink
  ) +
  annotate(
    "text", x = 0.48, y = 1.42,
    label = sprintf("%.1f%%", share_point),
    hjust = 0, family = font_family, fontface = "bold",
    size = 4.65, colour = green
  ) +
  annotate(
    "text", x = 0.50, y = 0.57,
    label = paste0(
      "of the association between EffJ\n",
      "and the ratio of later uptake\n",
      "is statistically accounted for\n",
      "by early CJR"
    ),
    hjust = 0.5, family = font_family, fontface = "bold",
    size = 2.75, lineheight = 1.02, colour = ink
  ) +
  coord_cartesian(xlim = c(0, 1), ylim = c(0.20, 3.90), clip = "off") +
  theme_void(base_family = font_family) +
  theme(plot.margin = margin(3, 6, 4, 8))

bottom_panel <- (p_forest | p_share) +
  plot_layout(widths = c(1.34, 0.66))

toy_rows <- data.table(
  y = seq(5.10, 1.60, length.out = 6),
  paper = paste0("P", 1:6),
  cites = c("-", "P1", "-", "P3", "P2", "-"),
  observed_journal = c("A", "A", "B", "B", "C", "C"),
  permuted_journal = c("B", "A", "C", "A", "B", "C")
)
journal_colors <- c(A = orange, B = blue, C = green)

histogram <- hist(
  permutation_draws$level,
  breaks = 12,
  plot = FALSE,
  right = FALSE
)
histogram_data <- data.table(
  value_min = head(histogram$breaks, -1),
  value_max = tail(histogram$breaks, -1),
  count = histogram$counts
)[count > 0]

observed_gap <- permutation_summary$observed_gap_pp
null_mean <- permutation_summary$null_mean_gap_pp
null_low <- permutation_summary$null_low_gap_pp
null_high <- permutation_summary$null_high_gap_pp

# Panel d is drawn as three pieces so that every label is at least about
# 6 pt when the figure is printed at 0.84\linewidth: hypotheses across the top,
# the toy permutation on the left, and the null histogram on the right.
d_text <- 2.95
p_hypotheses <- ggplot() +
  annotate("rect", xmin = c(0.55, 10.25), xmax = c(10.15, 19.95),
           ymin = 0.05, ymax = 0.95, fill = c("#F3F3F3", "#FFF2E8"), colour = NA) +
  annotate("text", x = c(0.80, 10.50), y = 0.50, label = c("H[0]", "H[A]"),
           parse = TRUE, hjust = 0, family = font_family, fontface = "bold",
           size = 3.6, colour = c(grey, orange)) +
  annotate("text", x = c(1.70, 11.40), y = 0.50,
           label = c(
             "Journal labels are exchangeable within fine\ntext clusters and publication years.",
             "The gap is larger for the journals that published\nthe papers than after we shuffle journal labels."
           ),
           hjust = 0, family = font_family, size = d_text, colour = ink,
           lineheight = 0.94) +
  coord_cartesian(xlim = c(0, 20), ylim = c(0, 1), expand = FALSE, clip = "off") +
  theme_void(base_family = font_family)

table_left <- c(0.00, 6.00)
column_offsets <- c(0.62, 1.85, 3.28)
p_toy <- ggplot() +
  annotate("text", x = table_left + 2.00, y = 6.55,
           label = c("Observed data", "One permutation"),
           family = font_family, fontface = "bold", size = 3.10) +
  annotate("rect", xmin = table_left, xmax = table_left + 4.00, ymin = 1.15, ymax = 6.05,
           fill = "white", colour = grey, linewidth = 0.38) +
  annotate("rect", xmin = table_left, xmax = table_left + 4.00, ymin = 5.50, ymax = 6.05,
           fill = "#EFEFEF", colour = NA) +
  annotate("text", x = c(table_left[1] + column_offsets, table_left[2] + column_offsets),
           y = 5.775, label = rep(c("Paper", "Cites", "Journal"), 2),
           family = font_family, fontface = "bold", size = d_text) +
  geom_text(data = toy_rows, aes(x = table_left[1] + column_offsets[1], y = y, label = paper),
            family = font_family, size = d_text) +
  geom_text(data = toy_rows, aes(x = table_left[1] + column_offsets[2], y = y, label = cites),
            family = font_family, size = d_text) +
  geom_text(data = toy_rows,
            aes(x = table_left[1] + column_offsets[3], y = y, label = observed_journal,
                colour = observed_journal),
            family = font_family, fontface = "bold", size = 3.1) +
  geom_text(data = toy_rows, aes(x = table_left[2] + column_offsets[1], y = y, label = paper),
            family = font_family, size = d_text) +
  geom_text(data = toy_rows, aes(x = table_left[2] + column_offsets[2], y = y, label = cites),
            family = font_family, size = d_text) +
  geom_text(data = toy_rows,
            aes(x = table_left[2] + column_offsets[3], y = y, label = permuted_journal,
                colour = permuted_journal),
            family = font_family, fontface = "bold", size = 3.1) +
  annotate("segment", x = 4.12, xend = 5.88, y = 3.35, yend = 3.35,
           arrow = arrow(length = unit(1.5, "mm"), type = "closed"),
           colour = ink, linewidth = 0.60) +
  annotate("text", x = 5.00, y = 4.45, label = "shuffle\njournal\nlabels\nonly",
           family = font_family, fontface = "bold", size = d_text, lineheight = 0.92) +
  annotate("text", x = table_left + 2.00, y = 0.55,
           label = c("One fine text cluster\nin one publication year",
                     "Journal counts stay\nA=2, B=2, C=2"),
           family = font_family, size = d_text, colour = grey, lineheight = 0.92) +
  scale_colour_manual(values = journal_colors, guide = "none") +
  coord_cartesian(xlim = c(0, 10), ylim = c(0, 6.90), expand = FALSE, clip = "off") +
  theme_void(base_family = font_family)

hist_top <- max(pretty(c(0, max(histogram$counts)), 4))
p_null <- ggplot(histogram_data) +
  geom_rect(aes(xmin = value_min, xmax = value_max, ymin = 0, ymax = count),
            fill = "#969696", colour = NA) +
  geom_vline(xintercept = null_mean, colour = blue, linewidth = 0.68,
             linetype = "dashed") +
  geom_vline(xintercept = observed_gap, colour = orange, linewidth = 1.05) +
  annotate("text", x = null_mean + 0.30, y = hist_top * 0.97,
           label = sprintf("Null mean %.2f pp", null_mean),
           hjust = 0, vjust = 1, family = font_family, fontface = "bold",
           size = 3.0, colour = blue) +
  annotate("text", x = null_mean + 0.30, y = hist_top * 0.80,
           label = sprintf("95%% null range\n%.2f to %.2f pp", null_low, null_high),
           hjust = 0, vjust = 1, family = font_family, size = d_text,
           colour = grey, lineheight = 0.92) +
  annotate("text", x = observed_gap - 0.25, y = hist_top * 0.97,
           label = sprintf("Observed %.2f pp", observed_gap),
           hjust = 1, vjust = 1, family = font_family, fontface = "bold",
           size = 3.0, colour = orange) +
  annotate("text", x = observed_gap - 0.25, y = hist_top * 0.80,
           label = sprintf("p = %.3f", permutation_summary$upper_tail_p),
           hjust = 1, vjust = 1, family = font_family, fontface = "bold",
           size = 3.0, colour = orange) +
  scale_x_continuous(limits = c(0, 10.4), breaks = seq(0, 10, 2),
                     expand = expansion(mult = c(0, 0.01))) +
  scale_y_continuous(limits = c(0, hist_top), expand = expansion(mult = c(0, 0.02))) +
  labs(
    title = sprintf("Null distribution from %d shuffles", permutation_summary$shuffles),
    x = "Citation probability within minus\nacross journals (percentage points)",
    y = "Number of shuffles"
  ) +
  theme_classic(base_size = 8.6, base_family = font_family) +
  theme(
    axis.title = element_text(size = 8.6, colour = ink),
    axis.text = element_text(size = 8.2, colour = ink),
    axis.line = element_line(linewidth = 0.4, colour = ink),
    axis.ticks = element_line(linewidth = 0.4, colour = ink),
    panel.grid.major.y = element_line(colour = "#ECECEC", linewidth = 0.32),
    plot.title = element_text(size = 9.0, face = "bold", hjust = 0),
    plot.margin = margin(2, 6, 2, 10)
  )

p_permutation <- wrap_elements(
  full = p_hypotheses / ((p_toy | p_null) + plot_layout(widths = c(1.12, 0.88))) +
    plot_layout(heights = c(0.20, 1.00))
)

figure <- p_path / bottom_panel / p_permutation +
  plot_layout(heights = c(0.86, 0.86, 1.30)) +
  plot_annotation(
    tag_levels = "a",
    theme = theme(
      plot.tag = element_text(
        family = font_family, size = 9.2, face = "bold"
      ),
      plot.tag.position = c(0, 1)
    )
  )

width_in <- 190 / 25.4
height_in <- 200 / 25.4
stem <- file.path(figure_dir, "figure_4_joint_model")

ggsave(
  paste0(stem, ".pdf"), figure, device = cairo_pdf,
  width = width_in, height = height_in, units = "in", bg = "white"
)
ragg::agg_png(
  paste0(stem, ".png"), width = width_in, height = height_in,
  units = "in", res = 200, background = "white"
)
print(figure)
dev.off()
ragg::agg_tiff(
  paste0(stem, ".tiff"), width = width_in, height = height_in,
  units = "in", res = 300, compression = "lzw", background = "white"
)
print(figure)
dev.off()

cat("Rendered Figure 4 joint model.\n")
