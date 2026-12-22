"""Check dryer's R support against R's own parser.

    python tools/r_parity.py [--quiet] [--jobs N] PATH ...

Each R file under PATH is parsed twice: by R itself (parse() and
getParseData(), through tools/r_parse_data.R) and by the tree-sitter-r grammar
dryer reads. Five things must agree for every file:

  parse      R accepts the file exactly when tree-sitter parses it cleanly.
  tokens     Both produce the same token sequence.
  grouping   Every operator and keyword sits in an expression that covers the
             same tokens in both trees, so precedence and associativity agree.
  treatment  Every R token type is one dryer handles on purpose: a constant
             normalizes to :literal, a name to :symbol, an operator keeps its
             spelling, punctuation drops out.
  forms      The functions dryer compares are the ones R's tree says are not
             written inside another function, with the same line spans.

One difference is known and reported apart, not as a failure: tree-sitter-r
reads two expressions on one line with nothing between them, `f <- (x) g(x)`,
where R stops with "unexpected symbol". Such a file is not R, and dryer still
compares what it can read of it, as it does for any language. It is counted
as lenient only when R's error is on a line where tree-sitter found two such
expressions.

R evaluates nothing here: parse() only reads. The exit status is 0 when every
file agrees, 1 when any check fails, and 2 when Rscript cannot be found.
Set RSCRIPT to choose the R installation.
"""

from __future__ import annotations

import bisect
import csv
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from dryer.astnorm import normalize  # noqa: E402
from dryer.discover import iter_source_files, language_of  # noqa: E402
from dryer.extract import entries_in_source  # noqa: E402
from dryer.shape import pr  # noqa: E402
from dryer.treesitter import parse  # noqa: E402

EXPORTER = Path(__file__).resolve().parent / "r_parse_data.R"

# Every terminal token R's grammar (src/main/gram.y) can put in parse data,
# sorted by what dryer must do with it.
R_LITERALS = {"NUM_CONST", "STR_CONST", "NULL_CONST"}
R_NAMES = {
    "SYMBOL",
    "SYMBOL_FUNCTION_CALL",
    "SYMBOL_SUB",
    "SYMBOL_FORMALS",
    "SYMBOL_PACKAGE",
    "SLOT",
    "PLACEHOLDER",
}
R_OPERATORS = {
    "LEFT_ASSIGN",
    "EQ_ASSIGN",
    "RIGHT_ASSIGN",
    "EQ_SUB",
    "EQ_FORMALS",
    "'+'",
    "'-'",
    "'*'",
    "'/'",
    "'^'",
    "'~'",
    "'?'",
    "':'",
    "'!'",
    "GT",
    "GE",
    "LT",
    "LE",
    "EQ",
    "NE",
    "AND",
    "OR",
    "AND2",
    "OR2",
    "SPECIAL",
    "PIPE",
}
R_STRUCTURE = {"BREAK", "NEXT"}
R_DROPPED = {
    "FUNCTION",
    "'\\\\'",
    "IF",
    "ELSE",
    "FOR",
    "IN",
    "WHILE",
    "REPEAT",
    "'$'",
    "'@'",
    "NS_GET",
    "NS_GET_INT",
    "'('",
    "')'",
    "'{'",
    "'}'",
    "'['",
    "']'",
    "LBB",
    "','",
}
# Not part of any expression: comments, #line directives, and statement ends.
R_OUTSIDE = {"COMMENT", "LINE_DIRECTIVE", "';'"}
# Only in a failed or experimental parse: never in data for a file R accepts,
# except PIPEBIND, which R only reads with _R_USE_PIPEBIND_ set.
R_NEVER = {"END_OF_INPUT", "ERROR", "INCOMPLETE_STRING", "PIPEBIND"}
R_TOKENS = R_LITERALS | R_NAMES | R_OPERATORS | R_STRUCTURE | R_DROPPED | R_OUTSIDE | R_NEVER

# An operator or keyword whose expression must cover the same tokens in both
# parsers. `in`, `else` of a dangling if, separators, and closers are left out:
# they carry no grouping of their own.
GROUPED = (R_OPERATORS - {"EQ_SUB", "EQ_FORMALS"}) | {
    "FUNCTION",
    "'\\\\'",
    "IF",
    "ELSE",
    "FOR",
    "WHILE",
    "REPEAT",
    "'$'",
    "'@'",
    "NS_GET",
    "NS_GET_INT",
    "'('",
    "'{'",
    "'['",
    "LBB",
}

_ASSIGN = {"LEFT_ASSIGN", "EQ_ASSIGN", "RIGHT_ASSIGN"}
_ATOMIC = {
    "string",
    "identifier",
    "integer",
    "float",
    "complex",
    "na",
    "nan",
    "inf",
    "true",
    "false",
    "null",
    "dots",
    "dot_dot_i",
}
_LONG_STRING = re.compile(r"^\[(\d+) chars quoted with '(.)'\]$")


@dataclass
class Row:
    line1: int
    col1: int
    line2: int
    col2: int
    id: int
    parent: int
    token: str
    terminal: bool
    text: str


@dataclass
class FileResult:
    path: str
    failures: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    tokens: Counter = field(default_factory=Counter)
    forms: int = 0
    lines: int = 0


def find_rscript() -> str | None:
    chosen = os.environ.get("RSCRIPT")
    if chosen:
        return chosen
    found = shutil.which("Rscript")
    if found:
        return found
    installed = sorted(glob.glob("C:/Program Files/R/R-*/bin/Rscript.exe"))
    return installed[-1] if installed else None


def r_parse_all(rscript: str, paths: list[Path]) -> list[tuple[bool, str, list[Row]]]:
    csv.field_size_limit(2**31 - 1)
    with tempfile.TemporaryDirectory() as tmp:
        listing = Path(tmp) / "files.txt"
        listing.write_text("\n".join(path.as_posix() for path in paths) + "\n", encoding="utf-8")
        subprocess.run(
            [rscript, "--vanilla", str(EXPORTER), str(listing), tmp],
            check=True,
            capture_output=True,
        )
        with open(Path(tmp) / "status.csv", encoding="utf-8", newline="") as handle:
            status = list(csv.DictReader(handle))
        results = []
        for index, entry in enumerate(status, start=1):
            ok = entry["ok"] == "TRUE"
            rows: list[Row] = []
            if ok:
                with open(Path(tmp) / f"{index}.csv", encoding="utf-8", newline="") as handle:
                    for raw in csv.DictReader(handle):
                        rows.append(
                            Row(
                                int(raw["line1"]),
                                int(raw["col1"]),
                                int(raw["line2"]),
                                int(raw["col2"]),
                                int(raw["id"]),
                                int(raw["parent"]),
                                raw["token"],
                                raw["terminal"] == "TRUE",
                                raw["text"],
                            )
                        )
            results.append((ok, entry["message"], rows))
        return results


# ---------------------------------------------------------------- tree-sitter


def _ts_leaves(root) -> list:
    """Tokens in source order. A literal or name is one token, as in R."""

    leaves = []
    stack = list(reversed(root.children))
    while stack:
        node = stack.pop()
        if node.type == "comment":
            continue
        if node.type in _ATOMIC or node.child_count == 0:
            leaves.append(node)
            continue
        stack.extend(reversed(node.children))
    return leaves


def _ts_tokens(leaves, data: bytes):
    """(text, leaf) per token. tree-sitter reads `]]` as one token, R as two."""

    tokens = []
    for leaf in leaves:
        text = data[leaf.start_byte : leaf.end_byte].decode("utf-8")
        if leaf.type == "]]":
            tokens.extend([("]", leaf), ("]", leaf)])
        else:
            tokens.append((text, leaf))
    return tokens


def _ts_has_error(root) -> bool:
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type == "ERROR" or node.is_missing:
            return True
        stack.extend(node.children)
    return False


_R_ERROR_AT = re.compile(r":(\d+):(\d+): ")


def _run_on_lines(root, data: bytes) -> set[int]:
    """Lines where one expression follows another with no newline or `;`."""

    lines = set()
    stack = [root]
    while stack:
        node = stack.pop()
        stack.extend(node.children)
        if node.type not in {"program", "braced_expression"}:
            continue
        exprs = [child for child in node.named_children if child.type != "comment"]
        for before, after in zip(exprs, exprs[1:]):
            between = data[before.end_byte : after.start_byte]
            if b";" not in between and b"\n" not in between:
                lines.add(after.start_point[0] + 1)
    return lines


def _ts_group(leaf):
    parent = leaf.parent
    if parent is not None and parent.type in {"arguments", "parameters"}:
        return parent.parent
    return parent


# ---------------------------------------------------------------------- R side


def _r_terminals(rows: list[Row]) -> list[Row]:
    found = [row for row in rows if row.terminal and row.token not in R_OUTSIDE]
    found.sort(key=lambda row: (row.line1, row.col1))
    return found


def _same_text(row: Row, text: str) -> bool:
    """dryer reads a file with universal newlines, as Python does; R keeps a
    carriage return inside a string. R prints a long string as the length of
    its value: no quotes, each escape one character. The tokens after it must
    still line up, so a loose length here cannot hide a lexing difference."""

    if row.text.replace("\r\n", "\n").replace("\r", "\n") == text:
        return True
    long = _LONG_STRING.match(row.text)
    if row.token == "STR_CONST" and long:
        quote = long.group(2)
        if not (text.startswith(quote) and text.endswith(quote)):
            return False
        slack = text.count("\\") + text.count("\n")
        return abs(int(long.group(1)) - (len(text) - 2)) <= slack
    return False


def _r_ranges(rows: list[Row], index_of: dict[int, int]) -> dict[int, tuple[int, int]]:
    """Token index range each R node covers."""

    children: dict[int, list[int]] = {}
    for row in rows:
        children.setdefault(row.parent, []).append(row.id)
    ranges: dict[int, tuple[int, int]] = {}
    for row_id, position in index_of.items():
        ranges[row_id] = (position, position)
    order = []
    stack = [0]
    while stack:
        current = stack.pop()
        order.append(current)
        stack.extend(children.get(current, []))
    for current in reversed(order):
        spans = [ranges[child] for child in children.get(current, []) if child in ranges]
        if current not in ranges and spans:
            ranges[current] = (min(span[0] for span in spans), max(span[1] for span in spans))
    return ranges


def _r_forms(rows: list[Row]) -> list[tuple[int, int]]:
    """Functions not written inside another, spanned the way dryer spans them,
    derived from R's tree alone."""

    by_id = {row.id: row for row in rows}
    children: dict[int, list[Row]] = {}
    for row in rows:
        # A comment between `name <-` and `function` is a child of the
        # assignment in R's tree; it is not an operand.
        if row.token not in R_OUTSIDE:
            children.setdefault(row.parent, []).append(row)
    for kids in children.values():
        kids.sort(key=lambda row: (row.line1, row.col1))
    functions = {row.parent for row in rows if row.token in {"FUNCTION", "'\\\\'"}}

    def nested(row_id: int) -> bool:
        current = by_id[row_id].parent
        while current > 0:
            if current in functions:
                return True
            current = by_id[current].parent
        return False

    spans = []
    for row_id in functions:
        if nested(row_id):
            continue
        function = by_id[row_id]
        start, end = function.line1, function.line2
        parent = by_id.get(function.parent)
        if parent is not None:
            kids = children[parent.id]
            position = [kid.id for kid in kids].index(row_id)
            if len(kids) == 3 and kids[1].token in _ASSIGN:
                start, end = parent.line1, parent.line2
            elif position >= 2 and kids[position - 1].token == "EQ_SUB":
                start = kids[position - 2].line1
        spans.append((start, end))
    return sorted(spans)


# ---------------------------------------------------------------- the checks


_DOTS = re.compile(r"^\.\.(\.|\d+)$")


def _expected_normal(token: str, text: str) -> str:
    # R reads `...` and `..1` as symbols, but no rename reaches them: they are
    # the language's argument forwarding, so dryer keeps them as structure.
    if _DOTS.match(text):
        return "structure"
    if token in R_LITERALS:
        return ":literal"
    if token in R_NAMES:
        return ":symbol"
    if token in R_OPERATORS:
        return "operator"
    if token in R_STRUCTURE:
        return "structure"
    return "dropped"


_KIND_CACHE: dict[str, str] = {}


def _normal_kind(leaf, data: bytes) -> str:
    # A token's treatment depends only on its kind: one normalize per kind.
    if leaf.type not in _KIND_CACHE:
        _KIND_CACHE[leaf.type] = _normalized_kind(leaf, data)
    return _KIND_CACHE[leaf.type]


def _normalized_kind(leaf, data: bytes) -> str:
    value = normalize(leaf, data, "r")
    if value is None:
        return "dropped"
    printed = pr(value)
    if printed in {":literal", ":symbol"}:
        return printed
    if printed.startswith('[:symbol "'):
        return "operator"
    return "structure"


def check_file(path: Path, source: str, r_ok: bool, r_message: str, rows: list[Row]) -> FileResult:
    result = FileResult(path.as_posix(), lines=source.count("\n") + 1)
    data, tree = parse(source, "r")
    ts_ok = not _ts_has_error(tree.root_node)
    if not r_ok and ts_ok:
        error_at = _R_ERROR_AT.search(r_message)
        if error_at and int(error_at.group(1)) in _run_on_lines(tree.root_node, data):
            result.notes.append(f"lenient: tree-sitter reads past R's {r_message}")
            return result
    if r_ok != ts_ok:
        detail = r_message if not r_ok else "tree-sitter reports a syntax error"
        result.failures.append(f"parse: R {'accepts' if r_ok else 'rejects'} the file, {detail}")
        return result
    if not r_ok:
        return result

    terminals = _r_terminals(rows)
    for row in terminals:
        result.tokens[row.token] += 1
        if row.token not in R_TOKENS:
            result.failures.append(f"treatment: R token {row.token} has no treatment ({row.line1}:{row.col1})")
    tokens = _ts_tokens(_ts_leaves(tree.root_node), data)
    for position, (row, (text, leaf)) in enumerate(zip(terminals, tokens)):
        if not _same_text(row, text):
            result.failures.append(
                f"tokens: #{position} R {row.token} {row.text!r} at {row.line1}:{row.col1}, "
                f"tree-sitter {leaf.type} {text!r} at {leaf.start_point[0] + 1}:{leaf.start_point[1] + 1}"
            )
            return result
    if len(terminals) != len(tokens):
        result.failures.append(f"tokens: R reads {len(terminals)}, tree-sitter {len(tokens)}")
        return result

    index_of = {row.id: position for position, row in enumerate(terminals)}
    r_ranges = _r_ranges(rows, index_of)
    starts = [leaf.start_byte for _, leaf in tokens]

    def ts_range(node):
        first = bisect.bisect_left(starts, node.start_byte)
        last = bisect.bisect_left(starts, node.end_byte) - 1
        return (first, last)

    by_id = {row.id: row for row in rows}
    for position, row in enumerate(terminals):
        leaf = tokens[position][1]
        expected = _expected_normal(row.token, row.text)
        got = _normal_kind(leaf, data)
        if row.token in R_TOKENS and expected != got:
            result.failures.append(
                f"treatment: R {row.token} {row.text!r} at {row.line1}:{row.col1} should be "
                f"{expected}, dryer gives {got} (tree-sitter {leaf.type})"
            )
        if row.token not in GROUPED or leaf.type == "]]":
            continue
        group = _ts_group(leaf)
        r_group = by_id.get(row.parent)
        # R gathers `(var in seq)` into a forcond node; tree-sitter puts those
        # tokens straight on the for statement.
        if r_group is not None and r_group.token == "forcond":
            r_group = by_id.get(r_group.parent)
        r_span = r_ranges.get(r_group.id) if r_group is not None else None
        ts_span = ts_range(group) if group is not None else None
        if r_span != ts_span:
            result.failures.append(
                f"grouping: {row.text!r} at {row.line1}:{row.col1} groups tokens {r_span} in R, "
                f"{ts_span} in tree-sitter ({group.type if group is not None else None})"
            )

    r_forms = _r_forms(rows)
    entries = entries_in_source("r", source, path.as_posix(), path.as_posix())[0]
    dryer_forms = sorted((entry.start_line, entry.end_line) for entry in entries)
    result.forms = len(r_forms)
    if r_forms != dryer_forms:
        missing = sorted(set(r_forms) - set(dryer_forms))
        extra = sorted(set(dryer_forms) - set(r_forms))
        result.failures.append(f"forms: dryer misses {missing}, adds {extra}")
    return result


def r_files(paths: list[str]) -> list[Path]:
    found = []
    for raw in paths:
        path = Path(raw)
        if path.is_file():
            found.append(path.resolve())
            continue
        for dirpath, _, filenames in os.walk(path):
            for name in filenames:
                if language_of(name) == "r":
                    found.append((Path(dirpath) / name).resolve())
    return sorted(set(found), key=lambda item: item.as_posix())


def _check_batch(rscript: str, files: list[Path]) -> list[tuple[FileResult, bool]]:
    results = []
    for path, (ok, message, rows) in zip(files, r_parse_all(rscript, files)):
        source = path.read_text(encoding="utf-8", errors="replace")
        results.append((check_file(path, source, ok, message, rows), ok))
    return results


def run(paths: list[str], quiet: bool = False, jobs: int | None = None) -> tuple[int, list[FileResult]]:
    rscript = find_rscript()
    if rscript is None:
        print("Rscript not found. Install R or set RSCRIPT.", file=sys.stderr)
        return 2, []
    files = r_files(paths)
    jobs = max(1, min(jobs or os.cpu_count() or 1, len(files) or 1))
    batches = [files[start::jobs] for start in range(jobs)]
    checked: list[tuple[FileResult, bool]] = []
    if jobs == 1:
        checked = _check_batch(rscript, files)
    else:
        with ProcessPoolExecutor(jobs) as pool:
            for batch in pool.map(_check_batch, [rscript] * jobs, batches):
                checked.extend(batch)
    checked.sort(key=lambda item: item[0].path)
    results = [result for result, _ in checked]
    failed = [result for result in results if result.failures]
    seen = Counter()
    for result in results:
        seen.update(result.tokens)
    if not quiet:
        for result in results:
            if not result.failures and not result.notes:
                continue
            print(result.path)
            for note in result.notes:
                print("  " + note)
            for failure in result.failures[:10]:
                print("  " + failure)
            if len(result.failures) > 10:
                print(f"  ... {len(result.failures) - 10} more")
        rejected = sum(1 for _, ok in checked if not ok)
        print(
            f"{len(results)} files, {sum(r.lines for r in results)} lines, "
            f"{sum(r.forms for r in results)} forms, {sum(seen.values())} tokens; "
            f"{rejected} rejected by R, {sum(len(r.notes) for r in results)} of them read leniently; "
            f"{len(failed)} files disagree"
        )
        unseen = sorted(R_TOKENS - R_NEVER - R_OUTSIDE - set(seen))
        print("R token types never seen: " + (", ".join(unseen) if unseen else "none"))
    return (1 if failed else 0), results


def main(argv: list[str]) -> int:
    quiet = "--quiet" in argv
    args = [arg for arg in argv if arg != "--quiet"]
    jobs = None
    if "--jobs" in args:
        at = args.index("--jobs")
        jobs = int(args[at + 1])
        del args[at : at + 2]
    if not args:
        print(__doc__)
        return 1
    status, _ = run(args, quiet, jobs)
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
