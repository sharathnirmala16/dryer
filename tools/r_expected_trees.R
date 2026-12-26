# The normalized tree dryer should build for each R function, written a second
# time from R's own syntax tree. Usage:
#   Rscript r_expected_trees.R <list-file> <out-dir>
# For the file on line N, <out-dir>/N.trees holds one tree per line, in source
# order, for each function not written inside another function. Nothing is
# evaluated. tools/r_parity.py requires dryer to print exactly these trees.
options(keep.source = TRUE, expressions = 50000)

UNARY <- c("-", "+", "!", "~", "?")
BINARY <- c("+", "-", "*", "/", "^", "==", "!=", "<", ">", "<=", ">=", "&", "&&",
            "|", "||", "~", "?", ":", ":=", "=", "<-", "<<-")
SYNTAX <- c(BINARY, "!", "(", "{", "[", "[[", "$", "@", "::", ":::", "if", "for",
            "while", "repeat", "function", "break", "next")
HIDE <- ".written.as.a.call."
PIPE <- "%.written.as.a.pipe.%"
PLACEHOLDER <- ".pipe.placeholder."

quoted <- function(name) {
  paste0("\"", gsub("\"", "\\\"", gsub("\\", "\\\\", name, fixed = TRUE), fixed = TRUE), "\"")
}
named <- function(name) paste0("[:symbol ", quoted(sub(HIDE, "", name, fixed = TRUE)), "]")
form <- function(kind, ...) paste0("[:", paste(c(kind, ...), collapse = " "), "]")
is_empty <- function(e) is.symbol(e) && !nzchar(as.character(e))
operator <- function(name) {
  named(if (name == "<-") "=" else if (name == PIPE) "|>" else name)
}

symbol_tree <- function(e) {
  name <- as.character(e)
  if (name == "...") return("[:dots]")
  if (grepl("^\\.\\.[0-9]+$", name)) return("[:dot_dot_i]")
  ":symbol"
}

# A slot between commas may be empty: x[i, ] and x[, i] differ. x[] has none.
arguments_tree <- function(e) {
  n <- length(e)
  if (n == 1L || (n == 2L && is_empty(e[[2L]]) && !nzchar(names(e)[2L] %||% ""))) return("[:arguments]")
  keys <- names(e) %||% rep("", n)
  parts <- vapply(2:n, function(i) {
    empty <- is_empty(e[[i]])
    if (nzchar(keys[[i]])) {
      return(form("argument", ":symbol", named("="), if (!empty) tree(e[[i]])))
    }
    if (empty) ":empty" else form("argument", tree(e[[i]]))
  }, "")
  form("arguments", parts)
}

# What is called keeps its name; parentheses around it change nothing.
callee_tree <- function(f) {
  if (is.character(f)) return(named(f))
  if (is.symbol(f) && grepl("^\\.\\.(\\.|[0-9]+)$", as.character(f))) return(symbol_tree(f))
  if (is.symbol(f)) return(named(as.character(f)))
  if (is.call(f) && is.symbol(f[[1L]])) {
    head <- as.character(f[[1L]])
    if (head == "(") return(callee_tree(f[[2L]]))
    if (head %in% c("::", ":::")) return(namespace_tree(head, f, function(x) named(as.character(x))))
    if (head %in% c("$", "@") && is.symbol(f[[3L]])) {
      return(form(extract_kind(head), tree(f[[2L]]), callee_tree(f[[3L]])))
    }
  }
  tree(f)
}
extract_kind <- function(head) if (head == "@") "slot_operator" else "extract_operator"
namespace_tree <- function(head, e, side) {
  form(if (head == ":::") "internal_operator" else "namespace_operator", side(e[[2L]]), side(e[[3L]]))
}

function_tree <- function(e) {
  formals <- e[[2L]]
  parameters <- vapply(seq_along(formals), function(i) {
    key <- symbol_tree(as.name(names(formals)[[i]]))
    if (is_empty(formals[[i]])) form("parameter", key)
    else form("parameter", key, named("="), tree(formals[[i]]))
  }, "")
  form("function_definition", form("parameters", parameters), tree(e[[3L]]))
}

tree <- function(e) {
  if (is.symbol(e)) return(symbol_tree(e))
  if (!is.call(e)) return(":literal")
  n <- length(e)
  head <- if (is.symbol(e[[1L]])) as.character(e[[1L]]) else ""
  each <- function() vapply(as.list(e)[-1L], tree, "")
  if (head == "function") return(function_tree(e))
  if (head == "(") return(tree(e[[2L]]))
  if (head == "{") return(form("braced_expression", if (n > 1L) each()))
  if (head == "if") return(form("if_statement", each()))
  if (head == "for") return(form("for_statement", each()))
  if (head == "while") return(form("while_statement", each()))
  if (head == "repeat") return(form("repeat_statement", each()))
  if (head %in% c("break", "next")) return(form(head))
  if (head %in% c("$", "@")) return(form(extract_kind(head), each()))
  if (head %in% c("::", ":::")) return(namespace_tree(head, e, tree))
  if (head == "[") return(form("subset", tree(e[[2L]]), arguments_tree(e[-1L])))
  if (head == "[[") return(form("subset2", tree(e[[2L]]), arguments_tree(e[-1L])))
  if (n == 2L && head %in% UNARY) return(form("unary_operator", operator(head), tree(e[[2L]])))
  if (n == 3L && (head %in% BINARY || grepl("^%.*%$", head))) {
    return(form("binary_operator", tree(e[[2L]]), operator(head), tree(e[[3L]])))
  }
  form("call", callee_tree(e[[1L]]), arguments_tree(e))
}

# R's tree forgets three spellings dryer keeps: a pipe, its placeholder, and an
# operator written as a call, `+`(a, b). Mark them in the text first. A %%
# operator has the precedence and associativity of |>.
mark <- function(lines) {
  data <- getParseData(parse(text = lines, encoding = "UTF-8"), includeText = NA)
  data <- data[data$terminal, ]
  if (is.null(data) || !nrow(data)) return(lines)
  bare <- gsub("^[`\"']|[`\"']$", "", data$text)
  opens <- c(data$token[-1L] == "'('", FALSE)
  special <- bare %in% SYNTAX | grepl("^%.*%$", bare)
  written <- opens & special & (data$token == "SYMBOL_FUNCTION_CALL" | data$token == "STR_CONST")
  new <- ifelse(data$token == "PIPE", PIPE, ifelse(data$token == "PLACEHOLDER", PLACEHOLDER,
         ifelse(written, paste0("`", HIDE, bare, "`"), NA)))
  hits <- which(!is.na(new))
  for (i in rev(hits[order(data$line1[hits], data$col1[hits])])) {
    line <- lines[[data$line1[[i]]]]
    from <- data$col1[[i]]
    to <- data$col2[[i]]
    if (substr(line, from, to) != data$text[[i]]) stop("cannot place ", data$text[[i]], " on line ", data$line1[[i]])
    lines[[data$line1[[i]]]] <- paste0(substr(line, 1L, from - 1L), new[[i]], substr(line, to + 1L, nchar(line)))
  }
  lines
}

functions_in <- function(exprs) {
  found <- list()
  walk <- function(e) {
    if (!is.call(e)) return(invisible())
    if (identical(e[[1L]], quote(`function`))) {
      found[[length(found) + 1L]] <<- e
      return(invisible())
    }
    for (i in seq_along(e)) if (!is_empty(e[[i]])) walk(e[[i]])
  }
  for (e in as.list(exprs)) walk(e)
  # R's tree puts the target of `f -> x` first; the source order is what counts.
  at <- vapply(found, function(e) as.numeric(e[[4L]])[1:2], numeric(2))
  if (length(found)) found[order(at[1L, ], at[2L, ])] else found
}

if (!interactive()) {
  args <- commandArgs(trailingOnly = TRUE)
  paths <- readLines(args[[1L]], encoding = "UTF-8")
  for (i in seq_along(paths)) {
    lines <- readLines(paths[[i]], encoding = "UTF-8", warn = FALSE)
    out <- tryCatch({
      vapply(functions_in(parse(text = mark(lines), encoding = "UTF-8")), tree, "")
    }, error = function(e) paste("!error", gsub("[\r\n]+", " ", conditionMessage(e))))
    con <- file(file.path(args[[2L]], paste0(i, ".trees")), "wb")
    writeLines(enc2utf8(as.character(out)), con, useBytes = TRUE)
    close(con)
  }
}
