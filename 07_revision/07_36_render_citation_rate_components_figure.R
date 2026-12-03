#!/usr/bin/env Rscript
# Render manuscript Figure S30: percent change in the within- and across-journal
# citation rates for an EffJ doubling, from the stored results in
# revision/analysis/citation_rate_components.csv (written by 07_35).
# Colours follow Figures 1c and 3a: within journals orange, across journals blue.
# Run from the project root:
#   Rscript source_code/07_revision/07_36_render_citation_rate_components_figure.R [output.pdf]
args <- commandArgs(trailingOnly = TRUE)
output <- if (length(args) >= 1) args[1] else
  "revision/manuscript_revision/figure_s30_citation_rate_components.pdf"

suppressPackageStartupMessages(library(ggplot2))

d <- read.csv("revision/analysis/citation_rate_components.csv", stringsAsFactors = FALSE)
d <- d[d$outcome %in% c("across", "within"), ]
stopifnot(nrow(d) == 12L)
sample_labels <- c(
  original_openalex = "OpenAlex topics\nMain sample",
  matched_openalex = "OpenAlex topics\nMatched sample",
  matched_text = "Text clusters\nMatched sample"
)
panel_labels <- c(baseline = "Baseline", subfield_trends = "With subfield trends")
rate_labels <- c(across = "Across journals", within = "Within journals")
d$sample_y <- match(d$sample, rev(names(sample_labels)))
d$estimate_y <- d$sample_y + ifelse(d$outcome == "within", 0.20, -0.20)
d$annotation <- sprintf("%+.2f%% [%+.2f, %+.2f]",
                        d$effect_percent, d$confidence_low, d$confidence_high)
# Keep labels inside the panel for estimates near the left axis limit.
d$label_x <- pmax(d$effect_percent, -1.0)
d$panel_label <- factor(panel_labels[d$specification], levels = panel_labels)
d$rate <- factor(rate_labels[d$outcome], levels = rate_labels)

ink <- "#171717"
blue <- "#0072B2"
orange <- "#D55E00"

plot <- ggplot(d, aes(x = effect_percent, y = estimate_y, colour = rate, shape = rate)) +
  geom_vline(xintercept = 0, colour = "#666666", linetype = "dashed", linewidth = 0.45) +
  geom_errorbar(aes(xmin = confidence_low, xmax = confidence_high),
                orientation = "y", width = 0, linewidth = 0.75) +
  geom_point(size = 2.6) +
  geom_label(aes(x = label_x, y = estimate_y + 0.09, label = annotation), vjust = 0, size = 3.1,
             family = "Arial", fill = "white", linewidth = 0,
             label.padding = grid::unit(0.05, "lines"), show.legend = FALSE) +
  facet_wrap(~panel_label, nrow = 1) +
  scale_colour_manual(values = c("Across journals" = blue, "Within journals" = orange)) +
  scale_shape_manual(values = c("Across journals" = 17, "Within journals" = 16)) +
  scale_x_continuous(limits = c(-6, 16.5), breaks = seq(-5, 15, 5)) +
  scale_y_continuous(breaks = seq_along(sample_labels), labels = rev(sample_labels),
                     expand = expansion(add = c(0.30, 0.40))) +
  labs(x = "Percent change in citation rate when EffJ doubles", y = NULL,
       colour = NULL, shape = NULL) +
  theme_classic(base_family = "Arial", base_size = 12) +
  theme(
    axis.ticks.y = element_blank(),
    axis.line.y = element_blank(),
    axis.text = element_text(colour = ink),
    legend.position = "top",
    panel.grid.major.x = element_line(colour = "#E5E5E5", linewidth = 0.35),
    panel.spacing = grid::unit(1, "lines"),
    strip.background = element_blank(),
    strip.text = element_text(face = "bold"),
    plot.margin = margin(6, 9, 8, 7)
  )

cairo_pdf(output, width = 7.2, height = 3.8, family = "Arial", pointsize = 10)
print(plot)
invisible(dev.off())
cat("Rendered", output, "\n")
