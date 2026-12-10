from app.core.pagination import contains_pattern, prefix_pattern


def test_wildcards_and_escape_are_literal() -> None:
    assert contains_pattern("50%_off\\x") == "%50\\%\\_off\\\\x%"
    assert prefix_pattern("org.%") == "org.\\%%"


def test_term_is_trimmed_and_bounded() -> None:
    assert contains_pattern("  abc  ") == "%abc%"
    assert len(contains_pattern("a" * 500)) == 102
