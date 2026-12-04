"""Turn one poker hand (a PHH dictionary) into one row per player.

All functions here are pure: they take plain Python data and return plain
Python data, with no file access, so they are easy to unit-test.

Key outputs per player:
  * position (SB, BB, UTG, ..., BTN) and postflop_order (1 = acts first
    after the flop, n = acts last, i.e. the button)
  * contributed: chips put into the pot, after uncalled bets are returned
  * winnings and profit (= winnings - contributed); NaN if winnings unknown
  * vpip / pfr: pre-flop behaviour flags
"""
from __future__ import annotations

import math
from datetime import datetime


def position_names(n: int) -> list[str]:
    """Return position names in PHH player order (p1, p2, ...) for n players.

    For 3+ players PHH lists the small blind first, the big blind second and
    the button last. Heads-up hands are handled separately (see hand_to_rows).

    >>> position_names(6)
    ['SB', 'BB', 'UTG', 'HJ', 'CO', 'BTN']
    """
    if n < 3:
        raise ValueError("position_names needs at least 3 players")
    others = n - 2
    if others < 3:
        return ["SB", "BB"] + ["CO", "BTN"][2 - others:]
    back = ["BTN", "CO", "HJ", "LJ"][: others - 1][::-1]
    middle = [f"UTG+{i}" for i in range(1, others - len(back))]
    return ["SB", "BB", "UTG"] + middle + back


def contributions(hand: dict) -> list[float]:
    """Chips each player put into the pot, with uncalled bets returned.

    Rules (PHH action format):
      * blinds/straddles and antes are posted first
      * 'pN cc'     = check or call up to the current highest bet on the street
      * 'pN cbr X'  = bet or raise TO a total of X on the current street
      * 'd db ...'  = a new street is dealt: bets so far go into the pot
    At the end of each street, any amount the top bettor put in above the
    second-highest bet was not called and is returned to them.
    Calls are capped at the player's remaining stack (all-in for less).
    """
    n = len(hand["players"])
    stacks = list(hand["starting_stacks"])
    antes = hand.get("antes") or [0] * n
    blinds = hand.get("blinds_or_straddles") or [0] * n

    total = [float(a) for a in antes]               # chips already in the pot
    street = [min(float(b), stacks[i] - total[i]) for i, b in enumerate(blinds)]
    top = max(street)

    def close_street() -> None:
        ordered = sorted(street, reverse=True)
        if len(ordered) > 1 and ordered[0] > ordered[1]:
            street[street.index(ordered[0])] = ordered[1]   # return uncalled part
        for i in range(n):
            total[i] += street[i]
            street[i] = 0.0

    for action in hand.get("actions", []):
        parts = action.split()
        if parts[0] == "d":
            if parts[1] == "db":
                close_street()
                top = 0.0
            continue
        i = int(parts[0][1:]) - 1
        verb = parts[1]
        if verb == "cc":
            remaining = stacks[i] - total[i]
            street[i] = min(top, remaining)
        elif verb == "cbr":
            street[i] = float(parts[2])
            top = max(top, street[i])
    close_street()
    return total


def preflop_flags(actions: list[str], n: int, bb_index: int) -> tuple[list[bool], list[bool]]:
    """Return (vpip, pfr) lists: did each player voluntarily enter / raise pre-flop.

    The big blind checking when nobody raised is not counted as VPIP.
    """
    vpip = [False] * n
    pfr = [False] * n
    raised = False
    for action in actions:
        parts = action.split()
        if parts[0] == "d":
            if parts[1] == "db":
                break
            continue
        i = int(parts[0][1:]) - 1
        if parts[1] == "cbr":
            vpip[i] = pfr[i] = True
            raised = True
        elif parts[1] == "cc" and not (i == bb_index and not raised):
            vpip[i] = True
    return vpip, pfr


def hand_timestamp(hand: dict) -> datetime | None:
    """Combine the year/month/day/time fields into one datetime (None if incomplete)."""
    try:
        t = hand["time"]
        return datetime(hand["year"], hand["month"], hand["day"], t.hour, t.minute, t.second)
    except (KeyError, AttributeError, TypeError, ValueError):
        return None


def hand_to_rows(hand: dict, meta: dict) -> list[dict]:
    """Convert one hand into one dictionary per player.

    `meta` holds values that come from the file location rather than the hand
    itself (site code, stakes label, source file); they are copied into every row.
    Returns an empty list for hands that are not no-limit hold'em or that have
    fewer than 2 players.
    """
    players = hand.get("players") or []
    n = len(players)
    if hand.get("variant") != "NT" or n < 2:
        return []

    blinds = hand.get("blinds_or_straddles") or [0] * n
    big_blind = max(blinds)
    if big_blind <= 0:
        return []

    if n == 2:
        # Heads-up: the player posting the smaller blind is the button.
        sb_index = blinds.index(min(blinds))
        names = ["BTN/SB" if i == sb_index else "BB" for i in range(n)]
        order = [2 if i == sb_index else 1 for i in range(n)]
        bb_index = 1 - sb_index
    else:
        names = position_names(n)
        order = list(range(1, n + 1))        # p1 (SB) acts first after the flop
        bb_index = 1

    actions = hand.get("actions", [])
    contributed = contributions(hand)
    winnings = hand.get("winnings")
    finishing = hand.get("finishing_stacks")
    vpip, pfr = preflop_flags(actions, n, bb_index)
    showdown = any(a.split()[1] == "sm" for a in actions if not a.startswith("d"))
    ended_preflop = not any(a.startswith("d db") for a in actions)
    stack_known = all(math.isfinite(s) for s in hand["starting_stacks"])
    timestamp = hand_timestamp(hand)

    rows = []
    for i, player in enumerate(players):
        won = float(winnings[i]) if winnings is not None else math.nan
        rows.append({
            **meta,
            "hand_id": hand.get("hand"),
            "table": hand.get("table"),
            "venue": hand.get("venue"),
            "currency": hand.get("currency"),
            "currency_symbol": hand.get("currency_symbol"),
            "time_zone": hand.get("time_zone_abbreviation"),
            "timestamp": timestamp,
            "n_players": n,
            "seat_count": hand.get("seat_count"),
            "player": player,
            "position": names[i],
            "postflop_order": order[i],
            "big_blind": float(big_blind),
            "starting_stack": float(hand["starting_stacks"][i]),
            "contributed": contributed[i],
            "winnings": won,
            "profit": won - contributed[i],
            "finishing_stack": float(finishing[i]) if finishing is not None else math.nan,
            "vpip": vpip[i],
            "pfr": pfr[i],
            "went_to_showdown": showdown,
            "ended_preflop": ended_preflop,
            "stack_known": stack_known,
            "winnings_missing": winnings is None,
        })
    return rows
