# Write R's own parse of each file, for tools/r_parity.py to compare with
# tree-sitter-r. Usage: Rscript r_parse_data.R <list-file> <out-dir>
# The list file holds one path per line. For the file on line N the output is
# <out-dir>/N.csv, R's getParseData table, and status.csv records whether R
# could parse it. Nothing is evaluated: parse() only reads.
args <- commandArgs(trailingOnly = TRUE)
paths <- readLines(args[[1]], encoding = "UTF-8")
out <- args[[2]]
status <- data.frame(index = seq_along(paths), ok = FALSE, message = "")
for (i in seq_along(paths)) {
  result <- tryCatch({
    exprs <- parse(paths[[i]], keep.source = TRUE, encoding = "UTF-8")
    data <- getParseData(exprs, includeText = NA)
    if (is.null(data)) {
      data <- data.frame(line1 = integer(), col1 = integer(), line2 = integer(),
                         col2 = integer(), id = integer(), parent = integer(),
                         token = character(), terminal = logical(), text = character())
    }
    data <- data[order(data$line1, data$col1, -data$line2, -data$col2, data$id), ]
    write.csv(data[, c("line1", "col1", "line2", "col2", "id", "parent", "token",
                       "terminal", "text")],
              file.path(out, paste0(i, ".csv")), row.names = FALSE, fileEncoding = "UTF-8")
    ""
  }, error = function(e) paste("error:", conditionMessage(e)))
  status$ok[[i]] <- identical(result, "")
  status$message[[i]] <- gsub("[\r\n]+", " ", result)
}
write.csv(status, file.path(out, "status.csv"), row.names = FALSE, fileEncoding = "UTF-8")
