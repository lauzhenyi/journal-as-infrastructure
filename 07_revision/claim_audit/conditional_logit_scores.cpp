#include <Rcpp.h>
#include <numeric>
#include <thread>

// [[Rcpp::export]]
Rcpp::NumericVector conditional_cross_product(Rcpp::NumericMatrix design,
                                              Rcpp::NumericVector values,
                                              int threads) {
  const int rows = design.nrow();
  const int columns = design.ncol();
  const double* matrix = REAL(design);
  const double* vector = REAL(values);
  Rcpp::NumericVector result(columns);
  double* products = REAL(result);
  std::vector<std::thread> workers;
  threads = std::min(threads, columns);
  for (int t = 0; t < threads; ++t) {
    workers.emplace_back([&, t] {
      for (int j = t; j < columns; j += threads) {
        const double* column = matrix + static_cast<R_xlen_t>(j)*rows;
        double sums[4] = {};
        int i = 0;
        for (; i + 3 < rows; i += 4) {
          for (int k = 0; k < 4; ++k) sums[k] += column[i+k] * vector[i+k];
        }
        double total = (sums[0] + sums[1]) + (sums[2] + sums[3]);
        for (; i < rows; ++i) total += column[i] * vector[i];
        products[j] = total;
      }
    });
  }
  for (auto& worker : workers) worker.join();
  return result;
}

// [[Rcpp::export]]
Rcpp::NumericMatrix conditional_group_scores(Rcpp::NumericMatrix x,
                                             Rcpp::IntegerVector group_sizes,
                                             Rcpp::IntegerVector y,
                                             Rcpp::NumericVector eta) {
  int p = x.ncol();
  Rcpp::NumericMatrix scores(group_sizes.size(), p);
  int start = 0;
  for (int g = 0; g < group_sizes.size(); ++g) {
    int n = group_sizes[g];
    int m = 0;
    double shift = eta[start];
    for (int i = start; i < start+n; ++i) {
      m += y[i];
      shift = std::max(eta[i], shift);
      if (y[i]) {
        for (int j = 0; j < p; ++j) scores(g,j) += x(i,j);
      }
    }
    std::vector<double> normalizer(m+1, 0.0);
    std::vector<double> moment((m+1)*p, 0.0);
    normalizer[0] = 1.0;
    for (int i = 0; i < n; ++i) {
      double weight = std::exp(eta[start+i] - shift);
      for (int k = std::min(i+1,m); k >= 1; --k) {
        for (int j = 0; j < p; ++j) {
          moment[k*p+j] += weight * (moment[(k-1)*p+j] + normalizer[k-1]*x(start+i,j));
        }
        normalizer[k] += weight*normalizer[k-1];
      }
    }
    for (int j = 0; j < p; ++j) scores(g,j) -= moment[m*p+j]/normalizer[m];
    start += n;
  }
  return scores;
}

// Evaluate the exact likelihood and the derivative with respect to each linear predictor.
// Prefix and suffix polynomials calculate the conditional probability of each outcome.
// [[Rcpp::export]]
Rcpp::List conditional_logit_residuals(Rcpp::NumericVector eta,
                                      Rcpp::IntegerVector sizes,
                                      Rcpp::IntegerVector y,
                                      int threads) {
  const int groups = sizes.size();
  if (threads < 1 || groups == 0 || y.size() != eta.size()) Rcpp::stop("Invalid likelihood input");
  threads = std::min(threads, groups);
  std::vector<int> offsets(groups + 1, 0);
  for (int i = 0; i < groups; ++i) offsets[i+1] = offsets[i] + sizes[i];
  if (offsets.back() != y.size()) Rcpp::stop("Group sizes do not match the outcome");
  Rcpp::NumericVector derivative(Rcpp::no_init(y.size()));
  double* residuals = REAL(derivative);
  const double* predictor = REAL(eta);
  const int* outcomes = INTEGER(y);
  std::vector<double> losses(threads, 0.0);
  std::vector<std::thread> workers;
  for (int t = 0; t < threads; ++t) {
    workers.emplace_back([&,t] {
      std::vector<double> prefix, suffix, weights;
      const int first = groups * static_cast<long long>(t) / threads;
      const int last = groups * static_cast<long long>(t+1) / threads;
      for (int group = first; group < last; ++group) {
        const int start = offsets[group];
        const int n = offsets[group+1] - start;
        int m = std::accumulate(outcomes+start, outcomes+start+n, 0);
        const bool complement = m > n-m;
        const double sign = complement ? -1.0 : 1.0;
        if (complement) m = n-m;
        if (m <= 0 || m >= n) {
          losses[t] = R_NaN;
          return;
        }
        double max_eta = sign * predictor[start];
        for (int i = 1; i < n; ++i) max_eta = std::max(max_eta, sign*predictor[start+i]);
        const int width = m+1;
        prefix.assign((n+1)*width, 0.0);
        weights.resize(n);
        prefix[0] = 1.0;
        for (int i = 0; i < n; ++i) {
          const double centered = sign * predictor[start+i] - max_eta;
          weights[i] = std::exp(centered);
          if (outcomes[start+i] != complement) losses[t] -= centered;
          double* next = &prefix[(i+1)*width];
          const double* prior = &prefix[i*width];
          next[0] = 1.0;
          for (int k = 1; k <= std::min(i+1,m); ++k) {
            next[k] = prior[k] + weights[i]*prior[k-1];
          }
        }
        const double total = prefix[n*width+m];
        if (total <= 0.0 || !std::isfinite(total)) {
          losses[t] = R_NaN;
          return;
        }
        losses[t] += std::log(total);
        suffix.assign(width,0.0);
        suffix[0] = 1.0;
        for (int i = n-1; i >= 0; --i) {
          const double* prior = &prefix[i*width];
          double inclusion = 0.0;
          for (int k = std::max(0,m-1-(n-1-i)); k <= std::min(i,m-1); ++k) {
            inclusion += prior[k]*suffix[m-1-k];
          }
          const double expected = weights[i]*inclusion/total;
          residuals[start+i] = sign * (expected - (outcomes[start+i] != complement));
          for (int k = std::min(n-i,m); k > 0; --k) suffix[k] += weights[i]*suffix[k-1];
        }
      }
    });
  }
  for (auto& worker : workers) worker.join();
  double loss = std::accumulate(losses.begin(), losses.end(), 0.0);
  if (!std::isfinite(loss)) Rcpp::stop("The exact conditional likelihood was non-finite");
  return Rcpp::List::create(Rcpp::_["loss"]=loss, Rcpp::_["derivative"]=derivative);
}
