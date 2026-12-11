"""Finding a statement's parameters the way SQLite numbers them, without a server."""

import pytest

from pylibsql._params import placeholders


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        ("SELECT 1", []),
        ("", []),
        ("SELECT ?", [None]),
        ("SELECT ?, ?", [None, None]),
        ("SELECT ?2", [None, "?2"]),
        ("SELECT ?2, ?1, ?2", ["?1", "?2"]),
        ("SELECT ?3, ?", [None, None, "?3", None]),
        ("SELECT :a, @b, $c, :a", [":a", "@b", "$c"]),
        ("SELECT :a, ?, :a", [":a", None]),
        ("SELECT ?2, :a", [None, "?2", ":a"]),
        ("SELECT :é, :a_1$", [":é", ":a_1$"]),
        ("SELECT $a::b, $f(x)", ["$a::b", "$f(x)"]),
        ("SELECT '?', 'it''s :a', \"?\", [?], `?`", []),
        ("SELECT x'3F'", []),
        ("SELECT ? -- ?\n, ? /* :a */", [None, None]),
        ("SELECT ? /* unterminated", [None]),
        ("SELECT '?", []),
        ("SELECT a?b", [None]),
        ("SELECT :", []),
        ("SELECT ?;", [None]),
        ("SELECT ?; -- done\n /* really */", [None]),
    ],
)
def test_placeholders(sql: str, expected: list[str | None]) -> None:
    assert placeholders(sql) == expected


@pytest.mark.parametrize("sql", ["SELECT 1; SELECT 2", "SELECT 1;;", "SELECT 1; ;"])
def test_a_second_statement_is_unknown(sql: str) -> None:
    assert placeholders(sql) is None
