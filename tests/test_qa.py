from textutils.core import word_count


def test_word_count_leading_and_trailing_whitespace():
    assert word_count("   hello world   ") == 2
    assert word_count("\n\thello\n") == 1


def test_word_count_unicode_whitespace():
    # NBSP, ideographic space, em space, and a mix of them separating words.
    assert word_count("hello world") == 2
    assert word_count("hello　world") == 2
    assert word_count("one two 　three") == 3


def test_word_count_only_whitespace_variants():
    assert word_count("\n\t \r\n") == 0
    assert word_count(" 　 ") == 0


def test_word_count_single_word_no_spaces():
    assert word_count("hello") == 1
    assert word_count("日本語") == 1


def test_word_count_punctuation_adjacent_words():
    assert word_count("hello, world!") == 2
    assert word_count("well-known (fact) -- yes") == 4


def test_word_count_huge_input():
    text = "word " * 1_000_000
    assert word_count(text) == 1_000_000
