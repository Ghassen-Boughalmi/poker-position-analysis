"""Tests for src/parsing.py.

The hands below are real problem cases found in the data-quality audit
(notebooks/01_data_quality.ipynb). Expected profits are worked out by hand
from the poker rules.
"""
import math

import pytest

from parsing import contributions, hand_to_rows, position_names, preflop_flags

INF = float("inf")
META = {"site_code": "TEST", "stakes_label": "50NLH", "source_file": "test.phhs"}


def make_hand(blinds, stacks, actions, **extra):
    """Build a minimal PHH hand dictionary."""
    n = len(stacks)
    return {"variant": "NT", "antes": [0] * n, "blinds_or_straddles": blinds,
            "min_bet": max(blinds), "starting_stacks": stacks, "actions": actions,
            "players": [f"player{i}" for i in range(1, n + 1)], **extra}


def deal(n):
    """The hole-card deal actions for n players."""
    return [f"d dh p{i} ????" for i in range(1, n + 1)]


def profits(hand):
    return [r["profit"] for r in hand_to_rows(hand, META)]


# --- Position names ---------------------------------------------------------

@pytest.mark.parametrize("n, expected", [
    (3, ["SB", "BB", "BTN"]),
    (4, ["SB", "BB", "CO", "BTN"]),
    (5, ["SB", "BB", "UTG", "CO", "BTN"]),
    (6, ["SB", "BB", "UTG", "HJ", "CO", "BTN"]),
    (9, ["SB", "BB", "UTG", "UTG+1", "UTG+2", "LJ", "HJ", "CO", "BTN"]),
])
def test_position_names(n, expected):
    assert position_names(n) == expected


@pytest.mark.parametrize("n", range(3, 11))
def test_position_names_has_one_name_per_player(n):
    names = position_names(n)
    assert len(names) == n and len(set(names)) == n


# --- Profits from replaying the hand -----------------------------------------

def test_heads_up_blinds_are_reversed():
    """Heads-up: p1 is the big blind, p2 the button posting the small blind."""
    hand = make_hand([0.5, 1], [153.06, 157.32], deal(2) + ["p2 cbr 3.00", "p1 f"])
    rows = hand_to_rows(hand, META)
    assert [r["position"] for r in rows] == ["BB", "BTN/SB"]
    assert profits(hand) == pytest.approx([-1, 1])


def test_walk_big_blind_wins_small_blind():
    """Everyone folds to the big blind; the data recorded winnings of 0."""
    hand = make_hand([0.25, 0.5, 0, 0], [10.5, 53, 40.75, 138.35],
                     deal(4) + ["p3 f", "p4 f", "p1 f"], winnings=[0, 0, 0, 0])
    assert profits(hand) == pytest.approx([-0.25, 0.25, 0, 0])


def test_uncalled_bet_is_returned():
    """Flop bet of 52 is not called, so the bettor only wins the 90 pot."""
    hand = make_hand([5, 10, 0, 0, 0, 0], [300] * 6, deal(6) + [
        "p3 cbr 30", "p4 f", "p5 f", "p6 f", "p1 cc", "p2 cc",
        "d db Jh6d6h", "p1 cc", "p2 cc", "p3 cbr 52", "p1 f", "p2 f"])
    assert profits(hand) == pytest.approx([-30, -30, 60, 0, 0, 0])


def test_unknown_stacks_still_replay():
    """iPoker stores stacks as inf; the hand must still be replayed."""
    hand = make_hand([0.5, 1, 0, 0, 0], [INF] * 5,
                     deal(5) + ["p3 f", "p4 f", "p5 cbr 3.50", "p1 f", "p2 f"])
    rows = hand_to_rows(hand, META)
    assert profits(hand) == pytest.approx([-0.5, -1, 0, 0, 1.5])
    assert not rows[0]["stack_known"]


def test_invalid_hand_is_flagged():
    """Heads-up with only one blind and no ending can't be replayed."""
    hand = make_hand([2, 0], [INF, INF], deal(2) + ["p1 cc"])
    rows = hand_to_rows(hand, META)
    assert not rows[0]["replay_ok"]
    assert all(math.isnan(r["profit"]) for r in rows)


def test_negative_blind_is_an_extra_post():
    """-0.25 in the blinds means player 8 posted an extra 0.25 blind."""
    hand = make_hand([0.1, 0.25, 0, 0, 0, 0, 0, -0.25, 0],
                     [24.75, 17.5, 22.05, 25, 20.15, 29.6, 10.15, 15, 18.35],
                     deal(9) + ["p3 f", "p4 cbr 1.00", "p5 f", "p6 f", "p7 f",
                                "p8 f", "p9 f", "p1 f", "p2 f"])
    p = profits(hand)
    assert p[3] == pytest.approx(0.60)
    assert p[7] == pytest.approx(-0.25)
    assert sum(p) == pytest.approx(0)


def test_gross_winnings_field_is_ignored():
    """PartyPoker reported 1.35 'winnings'; the real profit is +0.35."""
    hand = make_hand([0.1, 0.25] + [0] * 8,
                     [4.75, 4.55, 13.86, 45.05, 4.65, 23.64, 22.29, 5.77, 25.47, 8.12],
                     deal(10) + ["p3 f", "p4 cbr 1"] + [f"p{i} f" for i in range(5, 11)] + ["p1 f", "p2 f"],
                     winnings=[0, 0, 0, 1.35, 0, 0, 0, 0, 0, 0])
    assert profits(hand)[3] == pytest.approx(0.35)


def test_split_pot_at_showdown_without_winnings_field():
    """Two players show the same hand and split the pot; winnings were missing."""
    hand = make_hand([0.25, 0.5, 0, 0, 0, 0], [39.50, 17.15, 45.57, 144.26, 17.20, 111.10],
                     deal(6) + ["p3 cc", "p4 f", "p5 f", "p6 f", "p1 cc", "p2 cc",
                                "d db JdJcQh", "p1 cc", "p2 cbr 1.50", "p3 cc", "p1 f",
                                "d db 9d", "p2 cbr 4.50", "p3 cc", "d db 3d",
                                "p2 cbr 10.65", "p3 cc", "p2 sm Qc8c", "p3 sm Qd9s"])
    rows = hand_to_rows(hand, META)
    assert profits(hand) == pytest.approx([-0.5, 0.25, 0.25, 0, 0, 0])
    assert rows[0]["winnings_missing"] and rows[0]["went_to_showdown"]


# --- Money put in and pre-flop behaviour -------------------------------------

def test_contributions_return_uncalled_part():
    hand = make_hand([0.25, 0.5, 0, 0, 0, 0], [50] * 6,
                     deal(6) + ["p3 f", "p4 f", "p5 f", "p6 cbr 2", "p1 f", "p2 f"])
    assert contributions(hand) == pytest.approx([0.25, 0.5, 0, 0, 0, 0.5])


def test_big_blind_check_is_not_vpip():
    actions = deal(3) + ["p3 cc", "p1 cc", "p2 cc", "d db AhKhQh"]
    vpip, pfr = preflop_flags(actions, n=3, bb_index=1)
    assert vpip == [True, False, True]
    assert pfr == [False, False, False]


def test_raise_counts_as_vpip_and_pfr():
    actions = deal(3) + ["p3 cbr 1.5", "p1 f", "p2 cc"]
    vpip, pfr = preflop_flags(actions, n=3, bb_index=1)
    assert vpip == [False, True, True]
    assert pfr == [False, False, True]


def test_every_hand_sums_to_zero():
    hand = make_hand([0.25, 0.5, 0, 0, 0, 0], [50] * 6,
                     deal(6) + ["p3 cbr 1.5", "p4 cc", "p5 f", "p6 f", "p1 f", "p2 f",
                                "d db 2c3c4d", "p3 cbr 2", "p4 f"])
    assert sum(profits(hand)) == pytest.approx(0)
