---
id: 001
title: word_count gives wrong results
status: done
---

# Issue #1: word_count gives wrong results

`word_count("hello    world")` returns 5 instead of 2.
It also miscounts text with newlines/tabs, and returns 1 for an empty string.

Expected: count real words, no matter how they are separated by whitespace.
