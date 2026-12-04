"""Tests for src/entities.py (entity matching)."""
import pytest

from entities import country_from_jurisdiction, file_prefix, match_site, normalise


def test_normalise():
    assert normalise("Full Tilt Poker") == "fulltiltpoker"
    assert normalise(" PokerStars.com ") == "pokerstarscom"


@pytest.mark.parametrize("raw, expected, method", [
    ("Absolute Poker", "ABS", "exact"),
    ("abs", "ABS", "exact"),
    ("PokerStars", "PS", "exact"),
    ("PokerStars.com", "PS", "contains"),
    ("Full Tilt Pokr", "FTP", "contains"),
    ("iPoker Network", "IPN", "exact"),
    ("Party Poker", "PTY", "exact"),
    ("Ongame", "ONG", "exact"),
])
def test_match_site(raw, expected, method):
    assert match_site(raw) == (expected, method)


def test_match_site_fuzzy_typo():
    assert match_site("Pokerstras")[0] == "PS"


def test_unknown_site_is_not_matched():
    assert match_site("Some Other Casino") == (None, "unmatched")
    assert match_site("") == (None, "empty")


def test_file_prefix():
    assert file_prefix("data/handhq/ABS-x/0.5/abs NLH handhq_278-OBFUSCATED.phhs") == "abs"


@pytest.mark.parametrize("name, iso2, method", [
    ("Isle of Man", "IM", "direct"),
    ("Gibraltar", "GI", "direct"),
    ("Kahnawake, Canada", "CA", "last part of name"),
    ("Alderney", "GG", "alias"),
])
def test_country_from_jurisdiction(name, iso2, method):
    code, _, _, how = country_from_jurisdiction(name)
    assert (code, how) == (iso2, method)


def test_network_has_no_jurisdiction():
    assert country_from_jurisdiction(None)[3] == "no single jurisdiction"
