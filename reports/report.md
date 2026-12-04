# Does Table Position Decide Who Wins at Poker?
### An analysis of 2.2 million online no-limit hold'em hands

**Author:** Ghassen Boughalmi
**Repository:** https://github.com/Ghassen-Boughalmi/poker-position-analysis

---

## Summary

> **[RESULTS: fill in]** 3–4 sentences: the question, the data, the headline result (best vs worst
> seat in bb/100, with the significance test) and the main behavioural finding.

---

## 1. Question and motivation

In Texas hold'em, players take turns being the **button** (dealer), and the two seats after it
must post forced bets, the **small blind** and **big blind**, before seeing their cards. Poker
theory says position matters: players who act later see what others do first, which is an
information advantage, while the blinds pay to play every hand and act first after the flop.

This project measures how large the position effect really is in real games, and asks:

1. How much does a player's **win rate** differ by seat?
2. Is the difference **statistically significant** once the noise of poker is properly accounted for?
3. Does the effect hold after controlling for **stakes, poker site and table size**?
4. Do players **change their behaviour** by seat (how often they enter and raise pots)?
5. **When** do people play, and can hourly traffic be forecast?

The main metric is **bb/100**: big blinds won per 100 hands. Expressing results in big blinds
makes games with different stakes directly comparable.

## 2. Data

**Source:** *A Dataset of Poker Hand Histories*, University of Toronto, Zenodo record 13997158
(version 2), in the open PHH (Poker Hand History) format. The analysis uses the **HandHQ**
collection: 21.6 million anonymised no-limit hold'em hands played **1–23 July 2009** on six sites:
Absolute Poker (ABS), Full Tilt Poker (FTP), iPoker Network (IPN), Ongame Network (ONG),
PokerStars (PS) and PartyPoker (PTY), at stakes from 25NL ($0.10/$0.25) to 1000NL ($5/$10).

**Sampling.** The unzipped data is 16.3 GB across 21,782 files (27 site/stakes folders).
A **stratified random sample of 10% of the files in every folder** was drawn with a fixed seed
(42): 2,176 files, about **2.2 million hands and 12 million player-rows**. Stratifying guarantees
every site and stake level is represented, and the fixed seed makes the sample reproducible.

Each hand records the blinds, starting stacks, every action in order, cards shown at showdown,
a timestamp, the table, and anonymised player IDs. Depending on the site, it also records
winnings, final stacks, table capacity and currency.

## 3. Data engineering

All ingestion and transformation is scripted in Python. `run_pipeline.py` rebuilds every output
from the raw download with one command.

### 3.1 Ingestion
* **Download** (`download.py`): the 1.9 GB file is downloaded with HTTP Range requests, so it
  **resumes after dropped connections**, and is verified with an MD5 checksum.
* **Field audit** (`audit_fields.py`): before writing the parser, a sample of files from every
  site was checked for which fields exist and how often they are missing or invalid.
* **Parallel parsing** (`ingest.py`): files are read straight from the zip, without extracting
  16 GB, by one worker process per CPU core. Each worker returns a compact DataFrame. Output is
  one Parquet file per folder with a **fixed schema**, so files with empty columns still combine.
  The full sample ingests in a few minutes on a 20-core laptop.

### 3.2 Calculating profit: the main data-quality finding
The obvious approach, profit = winnings − money put in, produced impossible results: implied
rake of 100% on some sites and negative rake on others. A site-by-site audit
(`notebooks/01_data_quality.ipynb`) found that **the `winnings` field is defined differently on
each site**:

| Site | How `winnings` behaves |
|---|---|
| FTP, PS | often recorded as 0 when nobody called a bet |
| IPN | 0 in every hand (never recorded) |
| PTY | includes the returned, uncalled part of a bet ("won" 1.35 after raising to 1 and everyone folding) |
| ABS, FTP, PS | missing entirely in about 10–16% of hands (for example split pots) |

Two parser assumptions were also wrong. In **heads-up** play the blind order is reversed, and a
**negative blind** value means an extra blind posted by a player joining the table.

**Resolution:** profit is calculated by **replaying every hand with the rules of poker** using
`pokerkit`, a rules engine from the same research group as the dataset. It handles blinds,
uncalled bets, side pots, showdowns (evaluating the shown cards) and split pots, giving every
site the same definition of profit. Hands that can't be replayed are flagged `replay_ok = False`.
**Validation:** 0 mismatches against recorded final stacks on 10,000 control hands; Ongame's
recorded final stacks match exactly for every losing player, and differ for winners only by the
rake. Profit is therefore measured **before rake**.

### 3.3 Cleaning (`clean.py`)
Each rule comes from an audit finding, and its effect is logged per site in `cleaning_log.csv`.

| Rule | Problem | Action | **[RESULTS: rows/hands affected]** |
|---|---|---|---|
| R1 | Hand can't be replayed (unfinished/invalid) | drop | … |
| R2 | Exact duplicate rows (hand stored twice) | keep one | … |
| R3 | One hand number shared by different hands | drop | … |
| R4 | No chips in the pot (a single blind returned) | drop | … |
| R5 | Unknown stacks (iPoker, `inf`) | set to missing, flag | … |
| R6 | Missing table capacity (4 of 6 sites) | impute from max players seen at that table, flag | … |
| R7 | Timestamps without a time zone (iPoker) | flag as not comparable | … |
| R8 | — | add profit in big blinds, position groups, table type | — |

### 3.4 Entity resolution (`entities.py`)
| Step | Mismatch | Resolution |
|---|---|---|
| E1 | The same site appears as a folder code (`ABS`), a file-name prefix (`abs`) and a venue name (`Absolute Poker`) | Normalised exact, containment and fuzzy matching against an alias list; all three must agree, conflicts are flagged and reported |
| E2 | Licensing jurisdictions are free text (`Isle of Man`, `Kahnawake, Canada`, `Alderney`) | Converted to **ISO 3166 country codes** with `pycountry` (Alderney → Guernsey, GG, via an alias), then merged from a researched reference table (`data/reference/sites.csv`, with a source for every row) after a one-to-one join check. The two networks have no single jurisdiction because each site on them was licensed separately; this is recorded as a reason, not guessed |
| E3 | Stakes label vs actual big blind | `50NLH` must mean a 0.50 big blind; mismatches flagged |
| E4 | Currency field vs currency symbol | Converted to ISO 4217 codes (USD, EUR, …); conflicts flagged |

**[RESULTS: unmatched values / conflicts found, from entity_report.csv]**

## 4. Methods (`notebooks/02_analysis.ipynb`)

* **Sample:** hands with exactly 6 players, so seat names mean the same thing in every hand,
  excluding rows flagged in entity resolution.
* **Win rate by seat:** bb/100 from an OLS regression of profit on seat dummies. **Standard errors
  are clustered by player**, because the same players appear in thousands of hands. Treating every
  row as independent would make confidence intervals too narrow.
* **Are seats different?** A Wald test that all six seat means are equal (clustered covariance),
  and a Kruskal–Wallis test as a rank-based check, since poker results have very heavy tails.
  Then the button compared with each other seat.
* **Controls:** OLS of profit (bb/100) on position group (Blinds / Early / Middle / Late),
  stake level, site and number of players, using all 3–10 player tables (30% random sample of hands,
  player-clustered SEs).
* **Behaviour:** VPIP (voluntarily put money in the pot) and PFR (pre-flop raise) rates by seat,
  and a logistic regression of VPIP on seat, stakes and site (odds ratios relative to UTG).
* **Robustness:** without iPoker, results winsorised at the 0.5th/99.5th percentiles, by stake level,
  by site.
* **Time series:** hands per hour in UTC (time zones converted with July 2009 summer-time offsets;
  iPoker excluded), daily and weekly patterns, and a SARIMA(1,0,1)(1,1,1)₂₄ model trained on
  1–19 July and tested on 20–23 July against a seasonal-naive ("same hour yesterday") baseline.

## 5. Results

### 5.1 Win rate by seat
![Win rate by seat](figures/winrate_by_position.png)

**[RESULTS: fill in]** table of bb/100 with 95% CIs per seat; how much the clustered SEs widen
the intervals compared with naive SEs; which seats are significantly positive or negative.

### 5.2 Significance
**[RESULTS: fill in]** Wald χ²(5) and p-value; Kruskal–Wallis H and p-value; button vs other seats.

### 5.3 Controlling for stakes, site and table size
**[RESULTS: fill in]** regression coefficients for Blinds / Middle / Late vs Early, and whether
the position effect survives the controls.

### 5.4 Behaviour
![VPIP and PFR by seat](figures/vpip_pfr_by_position.png)

**[RESULTS: fill in]** VPIP/PFR by seat; odds ratios from the logistic regression.

### 5.5 Robustness
**[RESULTS: fill in]** whether the pattern holds without iPoker, winsorised, by stakes and by site.

### 5.6 When people play
![Hands per hour](figures/hands_per_hour.png)
![Forecast](figures/forecast.png)

**[RESULTS: fill in]** peak and quiet hours (UTC); weekday pattern; SARIMA vs seasonal-naive MAE/MAPE.

## 6. Dashboard

The Streamlit dashboard (`streamlit run dashboard/app.py`) presents the results to a
non-technical audience in five pages:

1. **The story:** the answer in plain words with key numbers and the main chart. The headline
   text is generated from the data, and only says "yes" if the significance test supports it.
2. **Explore:** filter by table size, site and stake level, with win rate and behaviour by seat,
   and a CSV download.
3. **How sure are we?:** a slider showing how the margin of error shrinks with more hands,
   explaining why poker needs millions of hands.
4. **When do people play?:** hourly traffic and a weekday × hour heatmap.
5. **Data & methods:** the pipeline, data problems and fixes, cleaning log, licensing table with
   ISO codes, and limitations.

To keep it fast, `aggregate.py` reduces the 12 million rows to small summary tables (sums and
sums of squares per site × stakes × table size × seat), from which any filtered win rate and
confidence interval is calculated. Filtered intervals are widened by the player-clustering factor
measured on the full data, so they aren't overconfident.

## 7. Limitations

* **Before rake:** profits exclude the site's fee, so everyone's real results are slightly lower.
  Comparisons between seats are only mildly affected, because rake is taken from the pot winner.
* **2009 data:** the player pool and strategy have changed a lot since.
* **10% sample of files:** chosen for laptop feasibility; it is stratified and still has millions
  of hands.
* **Anonymised players:** IDs are per site, so a person can't be followed across sites.
* **iPoker:** stacks and time zones are unknown; handled by flagging, robustness checks and
  exclusion from the time series.
* **Observational data:** seat is assigned by rotation, which is close to random, but player skill
  and table selection can still differ between games.

## 8. Reproducibility and code quality

* One command rebuilds everything: `python run_pipeline.py` (download → ingest → clean →
  entities → aggregate → tests), with a fixed random seed.
* **42 unit tests** (`pytest`) cover position naming, profit on real problem hands (heads-up
  blinds, uncalled bets, unknown stacks, extra blinds, split pots), VPIP/PFR and entity matching.
* Docstrings on every module and function; pure parsing functions kept separate from I/O.
* Git: every task was developed on a `feature/*` branch and merged into `main` through a pull request.
* Generated data is never committed; the small researched reference table is.

## 9. Conclusion

> **[RESULTS: fill in]** 3–5 sentences answering the five questions from section 1.

## References

* *A Dataset of Poker Hand Histories*, University of Toronto (version 2), Zenodo,
  https://zenodo.org/records/13997158
* PHH format specification, https://phh.readthedocs.io/
* pokerkit (poker rules engine), University of Toronto Computer Poker Student Research Group
* Licensing sources for each site: see the `source_url` column in `data/reference/sites.csv`
