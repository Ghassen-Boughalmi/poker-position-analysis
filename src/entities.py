"""Resolve entity-matching issues and enrich the cleaned data with reference data.

Reads  data/processed/hands.parquet   (output of clean.py)
       data/reference/sites.csv       (hand-researched site reference table, with sources)
Writes data/processed/hands_final.parquet  (analysis-ready data)
       data/processed/entity_report.csv    (every raw entity value and how it was matched)

Entity problems resolved here:

  E1  Site names: the same site appears in three different forms
        folder code   'ABS'
        file name     'abs NLH handhq_278-OBFUSCATED.phhs'
        venue field   'Absolute Poker'
      Each raw value is matched to a canonical site code by normalised and
      fuzzy string matching against known aliases. Values that can't be
      matched, or that point to a different site than the folder, are reported.

  E2  Licensing jurisdictions: free-text names ('Isle of Man',
      'Kahnawake, Canada', 'Alderney') are converted to ISO 3166 country codes
      with pycountry. Networks (iPoker, Ongame) have no single jurisdiction
      because each site on them was licensed separately: left missing, with
      the reason recorded.

  E3  Stakes: the folder label (e.g. '50NLH') implies a big blind of
      label / 100 (0.50). Hands whose actual big blind differs are flagged.

  E4  Currencies: the currency field (only some sites) and the currency
      symbol are converted to ISO 4217 codes (USD, EUR, GBP); conflicts flagged.

Usage:
    python src/entities.py
"""
from __future__ import annotations

import difflib
import re
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pycountry

ROOT = Path(__file__).resolve().parent.parent
IN_FILE = ROOT / "data" / "processed" / "hands.parquet"
SITES_FILE = ROOT / "data" / "reference" / "sites.csv"
OUT_FILE = ROOT / "data" / "processed" / "hands_final.parquet"
REPORT_FILE = ROOT / "data" / "processed" / "entity_report.csv"

# Known spellings of each site (E1). Short codes are matched exactly only.
SITE_ALIASES = {
    "ABS": ["abs", "absolute", "absolute poker", "absolutepoker"],
    "FTP": ["ftp", "full tilt", "full tilt poker", "fulltilt", "fulltiltpoker"],
    "IPN": ["ipn", "ipoker", "ipoker network", "playtech"],
    "ONG": ["ong", "ongame", "ongame network", "bwin"],
    "PS": ["ps", "pokerstars", "poker stars"],
    "PTY": ["pty", "party", "partypoker", "party poker", "partygaming"],
}

# Jurisdictions that are not countries themselves but belong to one (E2).
JURISDICTION_ALIASES = {"alderney": "Guernsey"}   # Alderney is part of the Bailiwick of Guernsey

CURRENCY_SYMBOLS = {"$": "USD", "€": "EUR", "£": "GBP"}   # E4

STAKE_TIERS = [(50, "micro (25-50NL)"), (200, "low (100-200NL)"),
               (600, "mid (400-600NL)"), (np.inf, "high (1000NL)")]


def normalise(text: str) -> str:
    """Lower-case and keep only letters and digits: 'Full Tilt Poker' -> 'fulltiltpoker'."""
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


def match_site(raw: str, cutoff: float = 0.8) -> tuple[str | None, str]:
    """Match one raw site name to a canonical site code.

    Returns (site_code or None, method). Methods, tried in order:
      exact     the normalised value equals an alias
      contains  a (4+ character) alias appears inside the value
      fuzzy     closest alias by similarity ratio >= cutoff (handles typos)
    """
    value = normalise(raw)
    if not value:
        return None, "empty"
    for code, aliases in SITE_ALIASES.items():
        if value in {normalise(a) for a in aliases}:
            return code, "exact"
    for code, aliases in SITE_ALIASES.items():
        if any(len(normalise(a)) >= 4 and normalise(a) in value for a in aliases):
            return code, "contains"
    lookup = {normalise(a): code for code, aliases in SITE_ALIASES.items() for a in aliases}
    close = difflib.get_close_matches(value, list(lookup), n=1, cutoff=cutoff)
    if close:
        return lookup[close[0]], "fuzzy"
    return None, "unmatched"


def file_prefix(source_file: str) -> str:
    """The site part of a file name: '.../abs NLH handhq_278-OBFUSCATED.phhs' -> 'abs'."""
    name = Path(str(source_file)).name
    return re.split(r"[\s_\-]", name, maxsplit=1)[0]


def resolve_sites(df: pd.DataFrame, report: list[dict]) -> pd.DataFrame:
    """E1: match venue names and file names to site codes and check them against the folder."""
    for column, values in [("venue", df["venue"].astype("string")),
                           ("file name", df["source_file"].map(file_prefix))]:
        counts = values.fillna("").value_counts()
        matches = {raw: match_site(raw) for raw in counts.index}
        for raw, n in counts.items():
            code, method = matches[raw]
            report.append({"entity": "site", "source": column, "raw_value": raw,
                           "resolved_to": code, "method": method, "rows": int(n)})
        resolved = values.fillna("").map(lambda v: matches[v][0])
        key = "site_from_venue" if column == "venue" else "site_from_file"
        df[key] = resolved.astype("category")

    folder = df["site_code"].astype(str)
    df["site_conflict"] = ((df["site_from_venue"].astype(str) != folder) |
                           (df["site_from_file"].astype(str) != folder))
    print(f"  E1 sites: {df['site_conflict'].sum():,} rows where venue or file name "
          f"disagrees with the folder (or couldn't be matched)")
    return df


def country_from_jurisdiction(name: str) -> tuple[str | None, str | None, str | None, str]:
    """E2: turn a jurisdiction name into (ISO alpha-2, alpha-3, country name, method)."""
    if not isinstance(name, str) or not name.strip():
        return None, None, None, "no single jurisdiction"
    candidates = [name, name.split(",")[-1].strip()]          # 'Kahnawake, Canada' -> 'Canada'
    alias = JURISDICTION_ALIASES.get(name.strip().lower())
    if alias:
        candidates.append(alias)
    for i, candidate in enumerate(candidates):
        try:
            c = pycountry.countries.lookup(candidate)
            method = ["direct", "last part of name", "alias"][i]
            return c.alpha_2, c.alpha_3, c.name, method
        except LookupError:
            continue
    return None, None, None, "unmatched"


def enrich_sites(df: pd.DataFrame, report: list[dict]) -> pd.DataFrame:
    """Merge the site reference table (with ISO country codes) onto the data."""
    sites = pd.read_csv(SITES_FILE)
    iso = sites["licence_jurisdiction_2009"].map(country_from_jurisdiction)
    sites[["licence_iso2", "licence_iso3", "licence_country", "iso_method"]] = pd.DataFrame(
        iso.tolist(), index=sites.index)
    for _, s in sites.iterrows():
        report.append({"entity": "jurisdiction", "source": "sites.csv",
                       "raw_value": s["licence_jurisdiction_2009"], "resolved_to": s["licence_iso2"],
                       "method": s["iso_method"], "rows": np.nan})

    # Check the join on the distinct site codes first: every site in the data
    # must appear exactly once in the reference table.
    codes = pd.DataFrame({"site_code": df["site_code"].astype(str).unique()})
    check = codes.merge(sites, on="site_code", how="left", validate="one_to_one", indicator=True)
    missing = check.loc[check["_merge"] == "left_only", "site_code"].tolist()
    print(f"  E2 jurisdictions: {sites['licence_iso2'].notna().sum()} of {len(sites)} sites "
          f"resolved to an ISO country code; sites missing from reference table: {missing or 'none'}")

    # Add the reference columns (a lookup by site code keeps memory low on 12M rows).
    ref = sites.set_index("site_code")
    for col in ["site_name", "site_type", "operator_2009", "licence_jurisdiction_2009",
                "licence_iso2", "licence_iso3", "licence_country"]:
        df[col] = df["site_code"].astype(str).map(ref[col]).astype("category")
    return df


def resolve_stakes(df: pd.DataFrame, report: list[dict]) -> pd.DataFrame:
    """E3: numeric stakes from the label, the expected big blind, and a mismatch flag."""
    labels = df["stakes_label"].astype(str)
    df["stakes_nl"] = labels.str.extract(r"(\d+)")[0].astype("Int64")
    df["expected_big_blind"] = df["stakes_nl"].astype("float64") / 100
    df["stakes_mismatch"] = ~np.isclose(df["big_blind"], df["expected_big_blind"])
    tiers = pd.Series(pd.NA, index=df.index, dtype="object")
    for limit, name in reversed(STAKE_TIERS):
        tiers[df["stakes_nl"].astype("float64") <= limit] = name
    df["stakes_tier"] = pd.Categorical(tiers, categories=[t for _, t in STAKE_TIERS], ordered=True)

    mism = df[df["stakes_mismatch"]].groupby(["stakes_label", "big_blind"], observed=True).size()
    for (label, bb), n in mism.items():
        report.append({"entity": "stakes", "source": "stakes_label vs big_blind",
                       "raw_value": f"{label} with big blind {bb}", "resolved_to": "flagged",
                       "method": "mismatch", "rows": int(n)})
    print(f"  E3 stakes: {df['stakes_mismatch'].sum():,} rows whose big blind doesn't match "
          f"the stakes label ({df['stakes_mismatch'].mean():.2%})")
    return df


def resolve_currency(df: pd.DataFrame, report: list[dict]) -> pd.DataFrame:
    """E4: one ISO 4217 currency code per row, from the currency field or the symbol."""
    field = df["currency"].astype("string").str.strip().str.upper()
    from_symbol = df["currency_symbol"].astype("string").map(CURRENCY_SYMBOLS)
    df["currency_iso"] = field.fillna(from_symbol).astype("category")
    df["currency_conflict"] = field.notna() & from_symbol.notna() & (field != from_symbol)
    df["currency_conflict"] = df["currency_conflict"].fillna(False).astype(bool)

    combos = df.groupby(["currency", "currency_symbol", "currency_iso"],
                        observed=True, dropna=False).size()
    for (cur, sym, iso), n in combos.items():
        report.append({"entity": "currency", "source": "currency / currency_symbol",
                       "raw_value": f"currency={cur}, symbol={sym}", "resolved_to": iso,
                       "method": "field" if pd.notna(cur) else "symbol", "rows": int(n)})
    print(f"  E4 currency: {df['currency_iso'].isna().sum():,} rows unresolved, "
          f"{df['currency_conflict'].sum():,} rows where field and symbol disagree")
    return df


def main() -> None:
    """Run all entity-resolution steps and save the final dataset and report."""
    start = time.time()
    df = pd.read_parquet(IN_FILE)
    print(f"Loaded {len(df):,} rows\n")
    report: list[dict] = []

    df = resolve_sites(df, report)
    df = enrich_sites(df, report)
    df = resolve_stakes(df, report)
    df = resolve_currency(df, report)

    df.to_parquet(OUT_FILE, index=False)
    rep = pd.DataFrame(report)
    rep.to_csv(REPORT_FILE, index=False)

    unmatched = rep[rep["method"].isin(["unmatched", "empty"])]
    print(f"\nEntity report: {len(rep)} distinct raw values, {len(unmatched)} unmatched")
    if len(unmatched):
        print(unmatched[["entity", "source", "raw_value", "rows"]].to_string(index=False))
    print(f"\nSaved {OUT_FILE.name} and {REPORT_FILE.name} in {time.time() - start:.0f}s")


if __name__ == "__main__":
    main()
