#!/usr/bin/env Rscript
# Render the Analysis figures from retained numerical results.
args <- commandArgs(trailingOnly = TRUE)
out <- "revision/figures"
items <- c("10", "11", "12", "13", "14", "26", "29")
audit_path <- NULL
sjr_results_path <- "revision/analysis/journal_pair_sjr_sensitivity.csv"
for (a in args) {
    if (startsWith(a, "--output-dir=")) out <- sub("--output-dir=", "", a, fixed=TRUE)
    else if (startsWith(a, "--items=")) items <- strsplit(sub("--items=", "", a, fixed=TRUE), ",", fixed=TRUE)[[1]]
    else if (startsWith(a, "--audit=")) audit_path <- sub("--audit=", "", a, fixed=TRUE)
    else if (startsWith(a, "--sjr-publication-years=")) sjr_results_path <- sub("--sjr-publication-years=", "", a, fixed=TRUE)
    else if (a == "--all") items <- c("06", "06_sjr", "07", "08", "10", "11", "12", "13", "14", "15", "16", "17", "18", "19", "21", "22", "23", "26", "27", "28", "29")
    else stop("Unknown argument: ", a)
}
dir.create(out, recursive=TRUE, showWarnings=FALSE)
audit <- list()
read_result <- function(path) {
    d <- read.csv(file.path("revision/analysis", path), stringsAsFactors=FALSE)
    attr(d, "source") <- path
    d
}
choose <- function(d, ...) {
    filters <- list(...)
    keep <- rep(TRUE, nrow(d))
    for (key in names(filters)) keep <- keep & d[[key]] %in% filters[[key]]
    z <- d[keep, , drop=FALSE]
    stopifnot(nrow(z) == 1L)
    attr(z, "source") <- attr(d, "source")
    z
}
row <- function(d, label, group="", estimate="effect_percent", low="confidence_low", high="confidence_high", colour="#0072B2", marker=16) {
    stopifnot(nrow(d)==1L)
    data.frame(label, group, estimate=d[[estimate]], low=d[[low]], high=d[[high]],
               colour, marker, source=attr(d,"source"), stringsAsFactors=FALSE)
}
combine <- function(...) do.call(rbind, list(...))
main_pair <- function() choose(read_result("pair_structure_results.csv"), universe="full", specification="Baseline: family and later-year FE")
sens <- function(spec) choose(read_result("sensitivity_results.csv"), universe="full", specification=spec)
main_rows <- function(spec) choose(read_result("claim_audit/main_pair_sensitivities_full.csv"), specification=spec)

specification <- function(item) {
    xlabel <- "Percent change in CJR when EffJ doubles"
    digits <- 2L; percent <- TRUE; null <- 0
    if (item == "06") {
        d <- read_result("pair_structure_results.csv")
        keys <- c("Baseline: family and later-year FE", "Common-sample baseline: unordered_journal_pair", "Journal-pair FE: unordered_journal_pair", "Common-sample baseline: ordered_journal_pair", "Journal-pair FE: ordered_journal_pair")
        labels <- c("Original model", "Original model on unordered-pair sample", "Add fixed effects for unordered pairs", "Original model on ordered-pair sample", "Add fixed effects for ordered pairs")
        r <- do.call(rbind,lapply(seq_along(keys),function(i) row(choose(d,universe="full",specification=keys[i]),labels[i],estimate="effect_for_effj_doubling",colour=if(i==1)"#161616" else "#A43F26",marker=if(i==1)18 else 16)))
    } else if (item == "06_sjr") {
        d <- read.csv(sjr_results_path, stringsAsFactors=FALSE)
        attr(d,"source") <- sjr_results_path
        keys <- c("Common-sample baseline", "Signed SJR gap", "Signed log-SJR gap")
        labels <- c("Main analysis", "SJR difference", "Log SJR difference")
        r <- do.call(rbind, lapply(seq_along(keys), function(i) {
            estimate <- choose(d, sjr_timing="Publication years", specification=keys[i])
            row(estimate, labels[i], "SJR in publication years",
                colour=if(i==1) "#161616" else "#0072B2", marker=if(i==1) 18 else 16)
        }))
    } else if (item == "07") {
        r <- combine(
            row(sens("Capped 2-20"), "Original model", colour="#161616", marker=18),
            row(sens("exclude_mdpi"), "Exclude MDPI"))
    } else if (item == "08") {
        r <- combine(row(main_rows("Common topic-year cells | earlier shares focal journal = 0"),"Earlier paper outside focal journal"),row(main_rows("Common topic-year cells | earlier shares focal journal = 1"),"Earlier paper in focal journal"),row(main_rows("Neither follow-on shares the focal journal"),"Both papers outside focal journal"))
    } else if (item == "10") {
        d <- read_result("temporal_results.csv"); z <- read_result("claim_audit/placebo_lead_contrasts.csv"); r <- NULL
        for(h in c(3,4,5)) r <- rbind(r,row(choose(d,universe="full",specification="Context-adjusted joint",lead_or_horizon=h,term="is_cross_journal:lead_log_eff_j"),paste0("y+",h),"Separate later years"))
        for(h in c(1,3,4,5)) r <- rbind(r,row(choose(z,universe="full",contrast=paste0("Lead t+",h)),paste0("y+",h),"Common cohorts",colour="#A43F26"))
    } else if (item == "11") {
        d <- read_result("claim_audit/follow_on_timing_and_topic.csv")
        r <- combine(row(sens("Family timing log_eff_j"),"Focal-year EffJ"),row(sens("Family timing leaveout_log_eff_j"),"Focal-year EffJ, leave lineage out",colour="#A43F26"),row(choose(d,exposure="followon_log_eff_j"),"Follow-on-year EffJ"),row(choose(d,exposure="leaveout_followon_log_eff_j"),"Follow-on-year EffJ, leave lineage out",colour="#A43F26"))
    } else if (item == "12") {
        d <- read_result("claim_audit/follow_on_timing_and_topic.csv")
        r <- combine(row(choose(d,exposure="log_eff_j"),"Focal paper's subfield and year"),row(choose(d,exposure="focal_topic_followon_year_log_eff_j"),"Focal paper's subfield; follow-on year"),row(choose(d,exposure="followon_log_eff_j"),"Follow-on paper's subfield and year"))
    } else if (item == "13") {
        d <- read_result("half_sample_reliability.csv"); r <- NULL
        for(metric in c("correlation","within_topic_correlation")) for(estimator in c("plug","unbiased")) {
            values <- d[d$universe=="full" & d$estimator==estimator,metric]
            z <- data.frame(effect_percent=mean(values),confidence_low=min(values),confidence_high=max(values));attr(z,"source")<-attr(d,"source")
            r <- rbind(r,row(z,if(estimator=="plug")"Observed shares" else "Unbiased concentration",if(metric=="correlation")"Raw log EffJ" else "After fixed effects",colour=if(estimator=="plug")"#235B7F" else "#A43F26"))
        }
        xlabel <- "Split-half correlation"; digits <- 3L; percent <- FALSE; null <- NA_real_
    } else if (item == "14") {
        d <- read_result("claim_audit/horizon_trends.csv")
        r <- do.call(rbind,lapply(1:3,function(h) row(choose(d,universe="full",horizon=h,topic_trends=TRUE),paste(h,if(h==1)"year" else "years"))))
    } else if (item == "15") {
        d <- read_result("claim_audit/pair_aligned_controls.csv")
        r <- combine(
            row(choose(d,specification="Main subfield-year specification"),
                "Main specification",colour="#161616",marker=18),
            row(choose(d,specification="Add original paper-pair controls"),
                "Add paper-pair controls"))
    } else if (item %in% c("17","18")) {
        d <- read_result("claim_audit/similarity_selection_translation.csv")
        keys <- if(item=="17") c("Cross-journal slope per EffJ doubling","Same-minus-cross slope per EffJ doubling") else c("Original gap implied CJR change","Within-topic gap implied CJR change")
        labels <- if(item=="17")c("Similarity across journals","Similarity within minus across journals") else c("Across topics and over time","Within each topic over time")
        r <- combine(row(choose(d,universe="full",contrast=keys[1]),labels[1],estimate="estimate",low="low",high="high"),row(choose(d,universe="full",contrast=keys[2]),labels[2],estimate="estimate",low="low",high="high"))
        if(item=="17") {xlabel<-"Similarity change in SDs when EffJ doubles";digits<-4L;percent<-FALSE} else xlabel<-"Implied percent change in CJR"
    } else if (item == "19") {
        d <- read_result("pair_structure_results.csv")
        keys <- c("Baseline: family and later-year FE","Original pair model without topic Jaccard","Original pair model without bibliographic coupling","Original pair model without either overlap control")
        labels <- c("Both controls","Drop topic Jaccard","Drop bibliographic coupling","Drop both controls")
        r <- do.call(rbind,lapply(1:4,function(i) row(choose(d,universe="full",specification=keys[i]),labels[i],estimate="effect_for_effj_doubling",colour=if(i==1)"#161616" else "#A43F26",marker=if(i==1)18 else 16)))
    } else if (item == "22") {
        p <- read_result("claim_audit/pairs_dyad_common_samples.csv")
        r <- combine(row(main_rows("Original main topic-year model"),"All assignments to focal papers","Citation counts by subfield and year"),row(main_rows("unique directed dyads"),"Count each ordered pair once","Citation counts by subfield and year"),row(main_rows("weighted directed dyads"),"Weight each assignment by 1/k","Citation counts by subfield and year"),row(choose(p,universe="full",specification="Original fixed effects all memberships"),"All assignments to focal papers","Whether the later paper cites the earlier paper",colour="#A43F26"),row(choose(p,universe="full",specification="Original fixed effects unique dyads"),"Count each ordered pair once","Whether the later paper cites the earlier paper",colour="#A43F26"),row(choose(p,universe="full",specification="Original fixed effects inverse multiplicity"),"Weight each assignment by 1/k","Whether the later paper cites the earlier paper",colour="#A43F26"))
    } else if (item == "23") {
        d <- read_result("claim_audit/pair_inference_full.csv");m <- read_result("claim_audit/main_dyadic_inference_full.csv");r <- NULL
        # The four-way fixest row is not reported: with nested topic and focal-paper clusters it effectively drops the topic dimension.
        labels <- c("Same OpenAlex topic", "Same paper in either position", "Same topic or same paper")
        for(i in 1:3) r <- rbind(r,row(choose(d,specification="Original focal-family and later-year fixed effects",inference=c("topic","dyadic","topic_and_dyadic","four_way")[i]),labels[i],"Whether the later paper cites the earlier paper"))
        for(i in 1:2) r <- rbind(r,row(choose(m,inference=c("Topic","Topic and dyadic")[i]),labels[c(1,3)[i]],"Citation counts by subfield and year",colour="#A43F26"))
    } else if (item == "26") {
        d <- read_result("within_field_taxonomy/later_uptake_matched_taxonomy_results.csv");z<-read_result("claim_audit/later_uptake_sensitivity.csv")
        r <- combine(row(choose(d,configuration="k1302_seed17",universe="full",taxonomy="openalex"),"OpenAlex topics"),row(choose(d,configuration="k1302_seed17",universe="full",taxonomy="text"),"Text clusters"),row(choose(z,universe="full",specification="Families with no shared early and late journal"),"Disjoint early and later journals",colour="#A43F26"))
        xlabel <- "Percent change in later uptake when early odds double";null<-NA_real_
    } else if (item == "27") {
        # Use the same full-sample estimates as the original family-size comparison.
        r <- combine(row(sens("Capped 2-20"),"Original model (2–20 follow-ons)",colour="#161616",marker=18),row(sens("Uncapped"),"No upper limit on follow-ons"),row(sens("Exclude top 1 percent by size"),"Exclude the largest 1% of lineages"),row(sens("Uncapped equal-family opportunities"),"Give each lineage equal total weight"))
    } else if (item == "29") {
        d<-read_result("within_field_taxonomy/text_taxonomy_wild_score_intervals.csv");m<-read_result("within_field_taxonomy/matched_taxonomy_results.csv");r<-NULL
        for(config in c("k1302_seed17","k1302_seed29","k1302_seed43","k2604_seed17","k2604_seed29","k2604_seed43")) {
            v<-choose(d,universe="full",configuration=config,scope="pooled")
            q<-choose(m,universe="full",taxonomy_configuration=config,taxonomy="text",design="topic",scope="pooled",specification="Context-adjusted")
            z<-data.frame(effect_percent=q$effect,confidence_low=v$confidence_low,confidence_high=v$confidence_high);attr(z,"source")<-paste(attr(d,"source"),attr(m,"source"),sep="; ")
            label<-sub("k([0-9]+)_seed([0-9]+)","\\1 clusters, seed \\2",config)
            r<-rbind(r,row(z,label))
        }
    } else stop("No forest specification for item ",item)
    stopifnot(all(is.finite(r$estimate)),all(r$low<=r$estimate),all(r$estimate<=r$high))
    list(rows=r,xlabel=xlabel,digits=digits,percent=percent,null=null,item=item)
}

forest <- function(spec) {
    d<-spec$rows; labels<-vapply(d$label,function(x)paste(unlist(strsplit(x,"\n",fixed=TRUE)),collapse="\n"),character(1))
    left<-max(.9,max(strwidth(unlist(strsplit(labels,"\n",fixed=TRUE)),units="in",cex=.92))+.22)
    left<-min(left,if(spec$item=="15")3.5 else 3.0)
    par(mai=c(.58,left,.14,.12),mgp=c(2.1,.55,0),las=1,xaxs="i",yaxs="i",bty="n")
    cursor<-0;ys<-numeric(nrow(d));heads<-list();last<-""
    for(i in seq_len(nrow(d))) {
        if(nzchar(d$group[i]) && d$group[i]!=last) {
            cursor<-cursor+.7
            heads[[length(heads)+1]]<-list(y=cursor,label=d$group[i])
            last<-d$group[i]
            cursor<-cursor+.9
        } else cursor<-cursor+1
        ys[i]<-cursor
        if(grepl("\n",labels[i],fixed=TRUE))cursor<-cursor+.25
    }
    limits<-range(d$low,d$high,if(is.finite(spec$null))spec$null else numeric())
    span<-diff(limits);if(span==0)span<-1
    limits<-limits+c(-.14,.14)*span
    if(identical(spec$xlabel,"Split-half correlation"))limits<-c(.5,1.02)
    if (identical(spec$item, "15")) limits <- range(pretty(limits, 6))
    plot(NA,xlim=limits,ylim=c(cursor+.7,0),xlab=spec$xlabel,ylab="",xaxt="n",yaxt="n")
    ticks<-pretty(limits,if(identical(spec$item,"15"))6 else 5);ticks<-ticks[ticks>=limits[1]&ticks<=limits[2]]
    if (spec$item=="15") {
        axis(1,at=ticks,tck=-.025,cex.axis=.9,lwd=0,lwd.ticks=1)
        segments(limits[1],cursor+.7,limits[2],cursor+.7,xpd=NA)
    } else {
        axis(1,at=limits,labels=FALSE,tick=FALSE)
        axis(1,at=ticks,tck=-.025,cex.axis=.9)
    }
    abline(v=ticks,col="#E5E5E5",lwd=.6)
    if(is.finite(spec$null))abline(v=spec$null,col="#777777",lty=2,lwd=.8)
    axis(2,at=ys,labels=labels,tick=FALSE,line=-.2,cex.axis=.92)
    for(h in heads)text(par("usr")[1],h$y,h$label,adj=c(0,.5),font=2,cex=.95,xpd=NA)
    for(i in seq_len(nrow(d))) {
        segments(d$low[i],ys[i],d$high[i],ys[i],col=d$colour[i],lwd=1.2)
        segments(c(d$low[i],d$high[i]),ys[i]-.045,c(d$low[i],d$high[i]),ys[i]+.045,col=d$colour[i],lwd=.9)
        points(d$estimate[i],ys[i],pch=d$marker[i],col=d$colour[i],cex=.8)
        fmt<-paste0("%+.",spec$digits,"f",if(spec$percent)"%%" else ""," [%+.",spec$digits,"f, %+.",spec$digits,"f]")
        annotation<-sprintf(fmt,d$estimate[i],d$low[i],d$high[i])
        half<-strwidth(annotation,cex=.84)/2
        x<-max(limits[1]+half,min(d$estimate[i],limits[2]-half))
        text(x,ys[i]-.28,annotation,col=d$colour[i],cex=.84)
    }
}

seed_figure <- function() {
    d<-read_result("within_field_taxonomy/seed_sensitivity_results.csv")
    d<-d[d$universe=="full",]
    limits<-c(floor(min(d$confidence_low)),max(1.5,ceiling(max(d$confidence_high))))
    par(mfrow=c(1,2),oma=c(2.6,0,0,0),mai=c(.55,.22,1.1,.18),ps=20,las=1,bty="n")
    for(design in c("topic","author")) {
        values<-d[d$design==design,]
        values<-values[order(values$effect_percent,values$seed),]
        stopifnot(nrow(values)==30L)
        positions<-seq_len(nrow(values))-1
        plot(NA,xlim=limits,ylim=c(30.5,-7),xlab="",ylab="",yaxt="n",xaxt="n")
        ticks<-pretty(limits,5)
        ticks<-ticks[ticks>=limits[1]&ticks<=limits[2]]
        axis(1,at=ticks,cex.axis=.9)
        abline(v=ticks,col="#E5E5E5",lwd=.6)
        abline(v=0,col="#777777",lty=3,lwd=1)
        segments(values$confidence_low,positions,values$confidence_high,positions,col="#17627E",lwd=.9)
        points(values$effect_percent,positions,pch=16,cex=.65,col="#17627E")
        pooled<-mean(values$effect_percent)
        half<-mean((100+values$effect_percent)*(log1p(values$confidence_high/100)-log1p(values$confidence_low/100))/2)
        segments(pooled-half,-3,pooled+half,-3,col="#963F10",lwd=1.8)
        points(pooled,-3,pch=18,cex=.7,col="#963F10")
        text(pooled,-5.2,sprintf("%+.2f%% [%+.2f, %+.2f]",pooled,pooled-half,pooled+half),col="#963F10",cex=.9)
        text(limits[1],-3,"Pooled",pos=4,col="#963F10",cex=.85)
        abline(h=-1.05,lty=2,col="#888888",lwd=.7)
        title(main=if(design=="topic")"Topic-year" else "Author–institution",cex.main=1.1,line=.2)
    }
    mtext("Percent change in CJR when EffJ doubles",side=1,outer=TRUE,line=1,cex=1.15)
}

coefficient_table <- function() {
    d<-read_result("claim_audit/pair_similarity_interactions.csv")
    variables<-c("sim_z","coupling_z","jaccard_z")
    names<-c("SPECTER2 cosine similarity","Bibliographic coupling (cosine)","Topic Jaccard similarity")
    labels<-c("Same-journal × similarity\n(EffJ = 1)","Log EffJ × similarity\n(across journals)","Same-journal × log EffJ\n× similarity")
    rows<-NULL
    for(v in seq_along(variables)) {
        terms<-paste0(c("same_journal:","log_eff_j:","same_journal:log_eff_j:"),variables[v])
        for(j in 1:3) {
            rows<-rbind(rows,row(choose(d,universe="full",contrast=terms[j]),labels[j],names[v],estimate="estimate",low="low",high="high"))
        }
    }
    rows$group<-factor(rows$group,levels=names)
    rows$label<-factor(rows$label,levels=rev(labels))
    format_value<-function(values) {
        ifelse(values!=0 & abs(values)<.0005,sprintf("%+.5f",values),sprintf("%+.3f",values))
    }
    rows$annotation<-paste0(format_value(rows$estimate)," [",format_value(rows$low),", ",format_value(rows$high),"]")
    plot<-ggplot2::ggplot(rows,ggplot2::aes(x=estimate,y=label))+
        ggplot2::geom_vline(xintercept=0,colour="#777777",linetype="dashed",linewidth=.6)+
        ggplot2::geom_errorbar(ggplot2::aes(xmin=low,xmax=high),orientation="y",width=.10,linewidth=1.0,colour="#0072B2")+
        ggplot2::geom_point(size=3.5,colour="#0072B2")+
        ggplot2::geom_text(ggplot2::aes(label=annotation),nudge_y=.24,vjust=0,size=20/(72.27/25.4),colour="#0072B2",family="Arial")+
        ggplot2::facet_wrap(~group,ncol=1)+
        ggplot2::scale_x_continuous(limits=c(-.30,.50),breaks=seq(-.2,.4,.2))+
        ggplot2::scale_y_discrete(expand=ggplot2::expansion(add=c(.45,.75)))+
        ggplot2::labs(title="Outcome: later follow-on cites earlier follow-on (0/1)",
                      subtitle=paste0("Primary PPML model (n = ",format(unique(d$observations[d$universe=="full"]),big.mark=","),")\n",
                                      "Similarity: 1 SD; same-journal: 0/1; log EffJ: natural log"),
                      x="Coefficient for log citation probability",y=NULL)+
        ggplot2::theme_classic(base_family="Arial",base_size=20)+
        ggplot2::theme(plot.title=ggplot2::element_text(size=30),
                       plot.subtitle=ggplot2::element_text(size=20,margin=ggplot2::margin(b=12)),
                       plot.title.position="plot",
                       axis.title.x=ggplot2::element_text(size=23),
                       axis.text=ggplot2::element_text(size=20,colour="#171717"),
                       axis.ticks.y=ggplot2::element_blank(),
                       panel.grid.major.x=ggplot2::element_line(colour="#E5E5E5",linewidth=.4),
                       panel.spacing=grid::unit(.8,"lines"),
                       strip.background=ggplot2::element_blank(),
                       strip.text=ggplot2::element_text(size=20,face="bold",hjust=0),
                       plot.margin=ggplot2::margin(12,16,12,12))
    print(plot)
}
permutation <- function() {
    d<-read_result("fine_cluster_permutation_statistics.csv");r<-choose(read_result("claim_audit/fine_permutation_level_reference.csv"),universe="full")
    values<-d$level[d$universe=="full" & d$draw>0]
    stopifnot(length(values)==999L)
    par(mai=c(.62,.55,.65,.12),mgp=c(2.1,.55,0),las=1,bty="l")
    hist(values,breaks=seq(min(values),max(values),length.out=28),col="#96AEC5",border="white",xlim=c(0,10.5),main="",xlab="Same-journal citation advantage (percentage points)",ylab="Permutations",cex.axis=.9)
    abline(v=r$estimate,col="#A43F26",lwd=1.2)
    title(main=sprintf("Observed %+.2f\n95%% CI [%+.2f, %+.2f]",r$estimate,r$confidence_low,r$confidence_high),cex.main=.95,col.main="#A43F26",font.main=1,line=1)
}

citation_rate_components <- function() {
    d <- read_result("citation_rate_components.csv")
    d <- d[d$outcome %in% c("across", "within"), ]
    sample_labels <- c(
        original_openalex = "OpenAlex topics\nMain sample",
        matched_openalex = "OpenAlex topics\nMatched sample",
        matched_text = "Text clusters\nMatched sample"
    )
    panel_labels <- c(baseline = "Baseline", subfield_trends = "With subfield trends")
    rate_labels <- c(across = "Across journals", within = "Within journals")
    d$sample_y <- match(d$sample, rev(names(sample_labels)))
    d$estimate_y <- d$sample_y + ifelse(d$outcome=="across", -.23, .23)
    d$label_x <- pmin(pmax(d$effect_pp, 0.35), 2.05)
    d$annotation <- sprintf("%+.3f [%+.3f, %+.3f]",
                            d$effect_pp, d$confidence_low_pp, d$confidence_high_pp)
    d$panel_label <- factor(panel_labels[d$specification], levels=panel_labels)
    d$rate <- factor(rate_labels[d$outcome], levels=rate_labels)
    stopifnot(nrow(d) == 12L)
    plot <- ggplot2::ggplot(d, ggplot2::aes(x=effect_pp, y=estimate_y, colour=rate, shape=rate)) +
        ggplot2::geom_vline(xintercept=0, colour="#666666", linetype="dashed", linewidth=.45) +
        ggplot2::geom_errorbar(ggplot2::aes(xmin=confidence_low_pp, xmax=confidence_high_pp),
                               orientation="y", width=0, linewidth=.75) +
        ggplot2::geom_point(size=2.6) +
        ggplot2::geom_label(ggplot2::aes(x=label_x, y=estimate_y+.10, label=annotation),
                            vjust=0, size=3.1, family="Arial", fill="white", linewidth=0,
                            label.padding=grid::unit(.07, "lines"), show.legend=FALSE) +
        ggplot2::facet_wrap(~panel_label, nrow=1) +
        ggplot2::scale_colour_manual(values=c("#A43F26", "#0072B2")) +
        ggplot2::scale_shape_manual(values=c(18, 16)) +
        ggplot2::scale_x_continuous(limits=c(-1, 3.5), breaks=0:3,
                                    expand=ggplot2::expansion(mult=0)) +
        ggplot2::scale_y_continuous(breaks=seq_along(sample_labels), labels=rev(sample_labels),
                                    expand=ggplot2::expansion(add=c(.25, .28))) +
        ggplot2::labs(x="Change in citation rate for a doubling of EffJ (percentage points)", y=NULL,
                      colour=NULL, shape=NULL) +
        ggplot2::theme_classic(base_family="Arial", base_size=12) +
        ggplot2::theme(
            axis.ticks.y=ggplot2::element_blank(),
            axis.line.y=ggplot2::element_blank(),
            axis.text=ggplot2::element_text(colour="#171717"),
            legend.position="top",
            panel.grid.major.x=ggplot2::element_line(colour="#E5E5E5", linewidth=.35),
            panel.spacing=grid::unit(1, "lines"),
            strip.background=ggplot2::element_blank(),
            strip.text=ggplot2::element_text(face="bold"),
            plot.margin=ggplot2::margin(6, 9, 8, 7)
        )
    print(plot)
    data.frame(
        label=paste(d$sample, d$outcome), group=d$specification,
        estimate=d$effect_pp, low=d$confidence_low_pp, high=d$confidence_high_pp,
        colour=ifelse(d$outcome=="across", "#A43F26", "#0072B2"),
        marker=ifelse(d$outcome=="across", 18L, 16L), source="citation_rate_components.csv"
    )
}

for(item in items) {
    spec<-if(item %in% c("01","16","21","28"))NULL else specification(item)
    n<-if(is.null(spec))0L else nrow(spec$rows)
    ng<-if(is.null(spec))0L else length(unique(spec$rows$group[nzchar(spec$rows$group)]))
    height<-if(item=="01")7.2 else if(item=="16")12 else if(item=="21")2.8 else if(item=="28")3.8 else max(1.6,.65+.39*n+.29*ng+.10*sum(grepl("\n",spec$rows$label,fixed=TRUE)))
    width<-if(item %in% c("01","16"))13 else if(item=="28")7.2 else 6.5
    path<-file.path(out,if(item=="06_sjr")"journal_pair_sjr" else paste0("item_",item))
    draw<-function() if(item=="01")seed_figure() else if(item=="16")coefficient_table() else if(item=="21")permutation() else if(item=="28")citation_rate_components() else forest(spec)
    cairo_pdf(paste0(path,".pdf"),width=width,height=height,family="Arial",pointsize=10);plotted<-draw();dev.off()
    png(paste0(path,".png"),width=width,height=height,units="in",res=300,type="cairo",family="Arial",pointsize=10);draw();dev.off()
    if(!is.null(spec))audit[[item]]<-cbind(item=item,spec$rows,interval=if(item=="13")"Range across ten splits" else "95% confidence interval")
    if(item=="28")audit[[item]]<-cbind(item=item,plotted,interval="95% confidence interval")
    cat("Rendered item",item,"\n")
}
if(!is.null(audit_path))write.csv(do.call(rbind,audit),audit_path,row.names=FALSE)
