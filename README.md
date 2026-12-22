# dryer

dryer finds candidate duplicate code in Clojure, Java, Go, TypeScript, Rust, Python, Swift, and R. One run detects the language of each source file, normalizes that language's forms, and reports pairs whose structure is close enough to review.

Clojure follows [dry4clj](https://github.com/unclebob/dry4clj). Java, Go, TypeScript, Rust, and Python use the same idea on the functions and methods [crapper](https://github.com/unclebob/crapper) and [mutator](https://github.com/unclebob/mutator) already treat as one unit. Swift and R use that same unit. A form is only compared with forms written in the same language.

The score is Jaccard similarity of structural fingerprints:

```text
score = shared fingerprints / all fingerprints seen in either form
```

A score of `1.0` means the normalized structures have the same fingerprint set. The default `--threshold 0.82` reports candidates close enough to be worth review.

These two functions score `1.0`. The names, locals, predicates, and mapped functions differ, and those incidental symbols normalize away. A default run still skips them: they are three lines, and the default minimum is four.

```clojure
(defn alpha [xs]
  (let [ys (filter odd? xs)]
    (map inc ys)))

(defn beta [items]
  (let [kept (filter even? items)]
    (map dec kept)))
```

The same shape in the other languages scores `1.0` too: the called function or method stays, and the locals do not.

```java
int alpha(int[] xs) {
  int[] ys = filter(xs, odd);
  return map(ys, inc);
}
```

```python
def beta(items):
    kept = filter(items, even)
    return map(kept, dec)
```

```swift
func alpha(xs: [Int]) -> [Int] {
    let ys = filter(xs, odd)
    return map(ys, inc)
}
```

```r
alpha <- function(xs) {
  ys <- filter(xs, odd)
  map(ys, inc)
}
```

What stays is the call or method name, the operator, and the shape of the tree. What drops out is the local name, the field name, the literal, and the keyword. A Clojure keyword call `(:kind m)` and `(:id row)` is the same shape. So is `order.total` and `row.amount`.

## Run

```bash
./dryer
```

The first run creates `.venv` and installs the tool. From a project root it walks the tree, skips `test`, `spec`, `vendor`, `node_modules`, and `target`, and writes two results:

- a report on stdout, closest match first
- `.metrics/dry.edn`, replaced on every successful analysis

```bash
./dryer src/demo src/ui          # these files and trees
./dryer --changed                # git additions and edits
./dryer billing                  # path fragment
./dryer --threshold 0.9 src
./dryer --edn --min-lines 3 src
```

```text
--threshold N    Minimum structural similarity score, default 0.82
--min-lines N    Minimum source lines in a candidate form, default 4
--min-nodes N    Minimum normalized syntax nodes, default 20
--format F       text or edn, default text
--edn            Same as --format edn
--text           Same as --format text
```

Normalized syntax nodes are the structural pieces left after incidental names and literals are replaced. `--min-nodes` drops forms smaller than that before comparison.

Default text output for the invoice and receipt from dry4clj. They differ by one extra binding:

```text
DUPLICATE score=0.89
  src/billing/invoice.clj:3-13
  src/billing/receipt.clj:3-14
```

`.metrics/dry.edn` is the same report dry4clj prints as EDN, with the language added:

```clojure
{:candidates
 [{:score 0.890909090909
   :language "clojure"
   :left {:file "src/billing/invoice.clj", :start-line 3, :end-line 13}
   :right {:file "src/billing/receipt.clj", :start-line 3, :end-line 14}
   :left-nodes 158
   :right-nodes 166}]}
```

## What each language compares

| Language | Candidate | Left out |
| --- | --- | --- |
| Clojure | every top-level form except `ns` | reader-conditional branches other than `:clj` |
| Java | methods with a body | constructors, abstract methods, methods inside anonymous or local classes |
| Go | functions and methods with a body | function literals stay inside the enclosing function |
| TypeScript | functions, methods, and top-level arrow functions | callbacks nested inside another function |
| Rust | functions and methods with a body | functions inside `mod tests`, and closures |
| Python | functions and methods | functions nested inside another function |
| Swift | functions and methods with a body, computed properties, and file-level closures | initializers, subscripts, protocol requirements, and closures or functions nested inside another form |
| R | every function not written inside another function: bound with `<-` or `=`, an R6 or list method, or passed to a call such as `setMethod` | functions nested inside another function, and files under `renv`, `packrat`, `tests`, or named `test-*.R` |

A Swift computed property includes a SwiftUI `body`. A method on a struct, class, actor, enum, or extension is a candidate, and so is a deinit and a protocol method that has a default body. A protocol requirement does not. A closure written inside a function stays in that function. A closure bound with `let` or `var` at file scope is its own candidate, as a top-level arrow function is in TypeScript. Argument labels stay, including the label of a trailing closure, because in Swift they are part of the call. `>=`, `!=`, `...`, and `..<` stay. Locals, field names, and literals, including `nil`, do not. An interpolated string keeps the interpolation.

An R function bound with `<-` and the same function bound with `=` score `1.0`: both spell assignment. `<<-` and `->` stay distinct. A method called through `$` or `@` keeps its name, as `self$store$get(x)` does, and a field read through them does not. A namespaced call keeps the package and the function, so `stats::median` and `robust::median` differ. `%in%`, `%>%`, `|>`, `~`, and `:` stay, and `**` is the same as `^`. `NA`, `NULL`, `Inf`, `NaN`, `TRUE`, and numbers are literals. Argument names drop out, as Python keyword names do. A function an R6 class or a list returns from inside another function stays in that function, so a function that builds methods is one form. `\(x)` is the same as `function(x)`. `<-`, `->`, and `:` mean something else in Go, Java, and Rust, so they are kept for R only.

Clojure reader conditionals keep the `:clj` branch, as dry4clj does. Syntax-quote is kept as a `syntax-quote` form rather than expanded.

A missing or unreadable Clojure form is reported on stderr. Forms read before it are still compared. The run exits `0` after a report, `1` on a usage error, and `2` on an unknown `--format`.

## Checking R support against R

With R installed, R's own parser is the oracle for the R grammar dryer reads:

```bash
.venv/bin/python tools/r_parity.py path/to/r/code ...
```

Each R file is parsed by R (`parse()` and `getParseData()`; nothing is evaluated) and by tree-sitter-r. For every file the two must agree on whether it parses, on the token sequence, and on which tokens each operator and keyword groups, which is precedence and associativity. Every R token type must get its deliberate treatment in dryer: a constant becomes a literal, a name a symbol, an operator keeps its spelling, punctuation drops out. `...` and `..1` stay as structure, since no rename reaches them. The functions dryer compares must be the ones R's tree says are not inside another function, with the same line spans. The report ends with the R token types the files never used.

One difference is reported apart rather than as a failure. tree-sitter-r reads two expressions written on one line with nothing between them, `f <- (x) g(x)`, where R stops with "unexpected symbol". Such a file is not valid R; dryer compares what it can read of it, as it does in any language. The check only accepts this explanation when R's error is on a line where tree-sitter found two such expressions.

`tests/fixtures/r/syntax.R` uses every token type R's grammar produces for a file it accepts, except the experimental `=>` pipe bind. `tests/test_r_parity.py` runs the check on it, and breaks dryer on purpose to show each check fails when it should. Those tests skip when R is not installed. Set `RSCRIPT` to choose an R installation.

## Development

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
```
