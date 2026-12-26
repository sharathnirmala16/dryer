# Every token type R's grammar puts in parse data for a file it accepts,
# except PIPEBIND (=>), which R reads only with _R_USE_PIPEBIND_ set.
#line 3 "syntax.R"

scale_rows <- function(x, center = TRUE, ...) {
  stopifnot(is.matrix(x) & nrow(x) > 0, !anyNA(x) || isFALSE(center))
  out <- sweep(x, 1L, rowMeans(x, na.rm = TRUE), `-`)
  out[out > 1e3 | out < -0x10] <- NA_real_
  out ** 2 / 3 * 4 %% 5 %/% 6 ^ 7
}

`odd name` = function(a, b = NULL, ..1) {
  if (a == b && a != 1) "same" else if (a <= b) 'less' else r"(raw \ string)"
}

make_counter <- \(start = 0L) {
  count <- start
  function() {
    count <<- count + 1i
    count
  }
}

pipeline <- function(df) {
  df |> subset(select = -1) |> lm(formula = y ~ ., data = _)
}

tidy <- function(df) {
  df %>% dplyr::filter(.data$x >= 0, .data$y > 0) %in% base:::names(df)
}

loops <- function(n) {
  total <- 0; i <- 0
  for (k in 1:n) { if (k %% 2 == 0) next; total <- total + k }
  while (TRUE) { i <- i + 1; if (i > n) break }
  repeat { break }
  total -> result
  result ->> last_result
  ~ x + y
  invisible(result)
}

Shape <- setRefClass("Shape", fields = list(sides = "numeric"))
setMethod("show", "Shape", function(object) {
  cat(object@sides, Inf, NaN, NA, NA_integer_, NA_character_, NA_complex_, FALSE, "\n")
  x <- list(a = 1)[["a"]]
  ?show
  x
})

long_function_name <-
  function(value) {
    value + 1
  }

Store <- R6::R6Class("Store", public = list(
  get =
    function(key) {
      private$items[[key]]
    }
))

# Spellings R's parser reads as the same code, and near misses it does not.
spellings <- function(m, i, ...) {
  c(m[i, ], m[, i], m[i], m[], m[1, , 2], m[["a", exact = FALSE]], quote(expr = ))
  r"(sum)"(1); R"--[sum]--"(1); "a\"b"(1); `a\`b`(1); base::r"(sum)"(1)
  `sum`(1); "sum"(1); m$`f`(1); base::`sum`(1); base::"sum"(1); (sum)(1); (base::sum)(1)
  `+`(1, 2); `[`(m, 1); "if"(TRUE, 1)
  list("a" = 1, `b c` = 2, NULL = 3)
  1 -> x
  ( # a comment is not an operand
    x
  )
  m$a + m@a + m$"a"
  `...`; ...length(); base:::sum; m$...; m$`...`; m$...(1); m$`...`(1)
  switch(i, a = , b = 1, 2)
}
