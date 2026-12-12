def word_count(text: str) -> int:
    """Count the words in a piece of text."""
    return len(text.split(" "))  # BUG (planted): breaks on extra spaces/newlines


def truncate(text: str, max_len: int) -> str:
    """Shorten text to at most max_len characters, ending with '...' if cut."""
    if len(text) <= max_len:
        return text
    return text[: max_len - 3] + "..."


def is_palindrome(text: str) -> bool:
    """True if text reads the same backwards, ignoring case and non-letters."""
    cleaned = [c.lower() for c in text if c.isalnum()]
    return cleaned == cleaned[::-1]
