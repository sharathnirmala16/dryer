"""R's own parser as the oracle for dryer's R support. Skipped without R."""

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "tests" / "fixtures" / "r" / "syntax.R"


def _load_parity():
    spec = importlib.util.spec_from_file_location("r_parity", ROOT / "tools" / "r_parity.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["r_parity"] = module
    spec.loader.exec_module(module)
    return module


parity = _load_parity()
RSCRIPT = parity.find_rscript()
pytestmark = pytest.mark.skipif(RSCRIPT is None, reason="R is not installed")


@pytest.fixture(scope="module")
def r_parse():
    """R's parse of each named source, cached for the module."""

    cache = {}

    def parsed(path: Path):
        if path not in cache:
            cache[path] = parity.r_parse_all(RSCRIPT, [path])[0]
        return cache[path]

    return parsed


def _check(r_parse, path: Path, source: str | None = None):
    parity._KIND_CACHE.clear()
    ok, message, rows, trees = r_parse(path)
    text = source if source is not None else path.read_text(encoding="utf-8")
    return parity.check_file(path, text, ok, message, rows, trees)


def test_the_fixture_agrees_with_r(r_parse):
    result = _check(r_parse, FIXTURE)
    assert result.failures == []
    assert result.forms == 10


def test_the_fixture_uses_every_r_token_type(r_parse):
    result = _check(r_parse, FIXTURE)
    expected = parity.R_TOKENS - parity.R_NEVER - parity.R_OUTSIDE
    assert expected - set(result.tokens) == set()


def test_r_rejects_what_tree_sitter_rejects(r_parse, tmp_path):
    broken = tmp_path / "broken.R"
    broken.write_text("f <- function(x {\n  x\n}\n", encoding="utf-8")
    result = _check(r_parse, broken)
    assert result.failures == []


def test_two_expressions_on_one_line_are_rejected_by_both(r_parse, tmp_path):
    run_on = tmp_path / "run_on.R"
    run_on.write_text("f <- function(x) x\ng <- (x) log1p(x)\n", encoding="utf-8")
    assert _check(r_parse, run_on).failures == []


def test_a_rejection_dryer_misses_is_a_failure(r_parse, tmp_path):
    chained = tmp_path / "chained.R"
    chained.write_text("f <- function(x) 1 < x < 3\n", encoding="utf-8")
    failures = _check(r_parse, chained).failures
    assert failures and failures[0].startswith("parse: R rejects")


def test_an_empty_slot_that_is_lost_is_caught(r_parse, monkeypatch):
    from dryer import rnorm

    monkeypatch.setattr(rnorm, "_fill_empty_slots", lambda pairs: [norm for _, norm in pairs if norm is not None])
    failures = _check(r_parse, FIXTURE).failures
    assert any(failure.startswith("tree:") for failure in failures)


def test_a_lost_operator_spelling_is_caught(r_parse, monkeypatch):
    from dryer import astnorm

    monkeypatch.setattr(astnorm, "_TEXT_SYMBOLS", astnorm._TEXT_SYMBOLS - {"special"})
    failures = _check(r_parse, FIXTURE).failures
    assert any(failure.startswith("treatment: R SPECIAL") for failure in failures)


def test_a_literal_read_as_a_name_is_caught(r_parse, monkeypatch):
    from dryer import astnorm

    monkeypatch.setattr(astnorm, "_LITERALS", astnorm._LITERALS - {"na"})
    failures = _check(r_parse, FIXTURE).failures
    assert any("should be :literal" in failure for failure in failures)


def test_a_wrong_form_span_is_caught(r_parse, monkeypatch):
    from dryer import extract

    monkeypatch.setattr(extract, "_r_binding", lambda node: node)
    failures = _check(r_parse, FIXTURE).failures
    assert any(failure.startswith("forms:") for failure in failures)


def test_a_nested_function_taken_as_a_form_is_caught(r_parse, monkeypatch):
    from dryer import extract
    from dryer.treesitter import descendants

    def every_function(data, root):
        return [extract._r_binding(node) for node in descendants(root) if node.type == "function_definition"]

    monkeypatch.setattr(extract, "_r_nodes", every_function)
    monkeypatch.setitem(extract._PICKERS, "r", ("r", every_function))
    failures = _check(r_parse, FIXTURE).failures
    assert any(failure.startswith("forms:") for failure in failures)


def test_a_token_difference_is_caught(r_parse):
    source = FIXTURE.read_text(encoding="utf-8").replace("out ** 2", "out ^ 2", 1)
    failures = _check(r_parse, FIXTURE, source).failures
    assert any(failure.startswith("tokens:") for failure in failures)


def test_a_grouping_difference_is_caught(r_parse):
    # Same tokens, different shape: hand R's tree with `|` and `>` swapped
    # between their expressions, as if precedence disagreed.
    import dataclasses

    ok, message, rows, trees = r_parse(FIXTURE)
    rows = [dataclasses.replace(row) for row in rows]
    either = next(row for row in rows if row.token == "OR")
    greater = next(row for row in rows if row.token == "GT")
    either.parent, greater.parent = greater.parent, either.parent
    parity._KIND_CACHE.clear()
    failures = parity.check_file(FIXTURE, FIXTURE.read_text(encoding="utf-8"), ok, message, rows, trees).failures
    assert any(failure.startswith("grouping:") for failure in failures)
