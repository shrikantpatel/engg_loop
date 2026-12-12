from textutils.core import word_count, truncate, is_palindrome


def test_word_count_basic():
    assert word_count("hello world") == 2


def test_word_count_extra_spaces():
    assert word_count("hello    world") == 2


def test_word_count_newlines_and_tabs():
    assert word_count("hello\nworld\tagain") == 3


def test_word_count_empty():
    assert word_count("") == 0
    assert word_count("   ") == 0


def test_truncate():
    assert truncate("hello", 10) == "hello"
    assert truncate("hello world", 8) == "hello..."


def test_is_palindrome():
    assert is_palindrome("A man, a plan, a canal: Panama")
    assert not is_palindrome("hello")
