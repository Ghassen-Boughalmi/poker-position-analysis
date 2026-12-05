# Does Table Position Decide Who Wins at Poker?
### An analysis of 2.2 million online no-limit hold'em hands

**Author:** Ghassen Boughalmi
**Repository:** https://github.com/Ghassen-Boughalmi/poker-position-analysis

---

## Summary

This project asks whether a poker player's seat at the table changes how much they win. A
reproducible Python pipeline turned 2.2 million real online no-limit hold'em hands (July 2009, six
sites) into an analysis-ready dataset, replaying every hand with the rules of poker because the
sites recorded winnings inconsistently. In 6-player games the win rate rises steadily from the big
blind (**−39.4 bb/100**) to the button (**+25.1 bb/100**), a gap of 64 bb/100 that is highly
significant (Wald χ²(5) = 2,862, p < 0.001) and holds across every stake level, every site with
enough data, and after controlling for table size. Players also adapt: they play 31% more hands
from the button than from the first seat to act.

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

| Rule | Problem | Action | Rows affected |
|---|---|---|---|
| R1 | Hand can't be replayed (unfinished/invalid) | drop | 147,371 rows (25,424 hands, 1.3%) |
| R2 | Exact duplicate rows (hand stored twice) | keep one | 745 rows |
| R3 | One hand number shared by different hands | drop | 159 rows (13 hands) |
| R4 | No chips in the pot (a single blind returned) | drop | 3,104 rows (621 hands) |
| R5 | Unknown stacks (iPoker, `inf`) | set to missing, flag | 2,893,411 rows (574,985 hands) |
| R6 | Missing table capacity | impute from max players seen at that table, flag | 6,536,662 rows (1,102,320 hands) |
| R7 | Timestamps without a time zone (iPoker) | flag as not comparable | 2,893,411 rows |
| R8 | — | add profit in big blinds, position groups, table type | — |

Only 1.3% of rows had to be removed. After cleaning, **11.5 million player-rows from 1.97 million
hands and 151,802 players** remain.

### 3.4 Entity resolution (`entities.py`)
| Step | Mismatch | Resolution |
|---|---|---|
| E1 | The same site appears as a folder code (`ABS`), a file-name prefix (`abs`) and a venue name (`Absolute Poker`) | Normalised exact, containment and fuzzy matching against an alias list; all three must agree, conflicts are flagged and reported |
| E2 | Licensing jurisdictions are free text (`Isle of Man`, `Kahnawake, Canada`, `Alderney`) | Converted to **ISO 3166 country codes** with `pycountry` (Alderney → Guernsey, GG, via an alias), then merged from a researched reference table (`data/reference/sites.csv`, with a source for every row) after a one-to-one join check. The two networks have no single jurisdiction because each site on them was licensed separately; this is recorded as a reason, not guessed |
| E3 | Stakes label vs actual big blind | `50NLH` must mean a 0.50 big blind; mismatches flagged |
| E4 | Currency field vs currency symbol | Converted to ISO 4217 codes (USD, EUR, …); conflicts flagged |

**Outcome:** every venue name and file-name prefix matched its folder's site, so there were
**no site conflicts and no unmatched names**. Four of the six sites resolved to an ISO country code:
Isle of Man (IM), Guernsey (GG, via the Alderney alias), Canada (CA, from "Kahnawake, Canada") and
Gibraltar (GI). The two networks were left blank by design. **1,984 rows (0.02%)** had a big blind
that didn't match their stakes label (for example a $0.10 big blind in a 25NL folder) and were
excluded from the analysis.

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
* **Time series:** a first version counted hands per hour from the 10% file sample. That failed:
  each file is a block of ~1,000 hands from one table and one stretch of time, so the counts came
  in lumps that reflected which files were sampled, and a forecast lost to a naive baseline. The
  final version (`timeseries.py`) counts **every hand in every file** (13.9 million, iPoker
  excluded), converts time zones to UTC with July 2009 summer-time offsets, and keeps only the
  longest run of days whose volume is 60–160% of a typical day, because the dataset's collection
  volume halves around 9 July and collapses after 20 July. That leaves **9–20 July**. The daily
  rhythm is each hour's share of the day's hands, averaged over days. A SARIMA(1,0,1)(1,1,1)₂₄
  model on log(1 + hands) is evaluated with **rolling-origin** testing: for each of the last 5 days
  it is trained on all earlier hours and forecasts the next 24, and it is compared with "same hour
  yesterday" and "7-day average of the same hour".

## 5. Results

### 5.1 Win rate by seat
![Win rate by seat](figures/winrate_by_position.png)

6-player hands: 3,605,268 player-hands from 92,207 players (600,878 hands per seat).

| Seat | SB | BB | UTG | HJ | CO | BTN |
|---|---|---|---|---|---|---|
| bb/100 | −22.4 | −39.4 | +8.3 | +12.4 | +16.1 | **+25.1** |
| 95% CI | −24.4 to −20.4 | −41.5 to −37.3 | +6.4 to +10.1 | +10.5 to +14.3 | +14.1 to +18.0 | +22.9 to +27.2 |

The win rate rises at every step from the big blind to the button. Both blinds lose and all four
other seats win, each significantly (no interval crosses zero). The six values sum to zero, as they
must before rake, which is a useful check on the profit calculation. Clustering by player widens
the standard errors by only about 1% (factor 1.00–1.03), because a hand's result is dominated by
card luck rather than by who is playing.

### 5.2 Significance
* **Wald test** that all six seats are equal: χ²(5) = 2,862, p < 0.001.
* **Kruskal–Wallis:** H = 575,615, p < 0.001.
* **Button vs each seat** (bb/100, clustered SEs): vs BB +64.5 (z = 42.1), vs SB +47.4 (z = 31.7),
  vs UTG +16.8 (z = 11.7), vs HJ +12.6 (z = 8.6), vs CO +9.0 (z = 6.0). All p < 0.001, so even the
  neighbouring cutoff seat is measurably worse than the button.

### 5.3 Controlling for stakes, site and table size
All table sizes from 3 to 10 players (30% sample of hands, 3,799,052 rows), relative to early position:

| Term | bb/100 | 95% CI |
|---|---|---|
| Blinds | −37.2 | −39.3 to −35.1 |
| Middle | +5.0 | +2.5 to +7.4 |
| Late | +11.3 | +9.1 to +13.4 |
| Players at the table (per extra player) | −1.7 | −2.2 to −1.2 |

The position effect keeps the same order at every table size. The stake and site coefficients are
all about 0 (largest |coef| = 1.0, all p > 0.7). That is expected, not a finding: before rake,
every hand's profits sum to zero, and everyone in a hand shares its stakes and site, so their
average profit must be zero. The stake-by-stake and site-by-site comparisons in 5.5 are therefore
the stronger robustness check.

### 5.4 Behaviour
![VPIP and PFR by seat](figures/vpip_pfr_by_position.png)

| Seat | SB | BB | UTG | HJ | CO | BTN |
|---|---|---|---|---|---|---|
| VPIP % | 29.8 | 19.3 | 22.7 | 24.1 | 27.1 | 29.7 |
| PFR % | 11.8 | 6.2 | 14.2 | 14.8 | 16.5 | 18.3 |

From UTG to the button, players get steadily looser (VPIP 22.7% → 29.7%) and more aggressive
(PFR 14.2% → 18.3%). The logistic regression (500,000 rows, controlling for stakes and site) gives
odds ratios against UTG of 1.09 (HJ), 1.26 (CO) and **1.43 (BTN)**, all p < 0.001. The small blind
plays often (29.8%) but raises rarely, because completing half a bet is cheap. The big blind's
VPIP is lowest (19.3%) because checking for free doesn't count as entering the pot voluntarily.

### 5.5 Robustness
| Seat | Main | Without iPoker | Winsorised (0.5–99.5%) |
|---|---|---|---|
| SB | −22.4 | −22.2 | −21.7 |
| BB | −39.4 | −39.2 | −39.3 |
| UTG | +8.2 | +7.4 | +8.1 |
| HJ | +12.4 | +12.1 | +11.7 |
| CO | +16.1 | +16.1 | +14.9 |
| BTN | +25.1 | +25.9 | +22.9 |

The result barely moves when iPoker (unknown stacks) is removed or extreme hands are capped. By
stake level, the button is the best seat and the big blind the worst at every tier (micro +27.0 /
−36.7, low +22.0 / −39.1, mid +24.9 / −42.7, high +26.2 / −42.0). The same holds on every site
with enough 6-player hands (button +20.0 to +31.6). Ongame is the exception in data, not in
result: it has only 174 six-player rows, so it was left out of the site comparison.

### 5.6 When people play
![Hands per hour](figures/hands_per_hour.png)
![Forecast](figures/forecast.png)

13.9 million hands were counted. The steady period, 9–20 July, contains 5.5 million of them.

* **Daily rhythm:** play peaks in the late afternoon and evening UTC, at **16:00 UTC, with 5.0% of
  the day's hands**, and is quietest at **07:00 UTC (2.9%)**, a 1.7× swing. That fits a player base
  concentrated in Europe and North America.
* **Weekdays:** with only 12 days, each weekday appears once or twice, so the weekday averages
  (lowest Monday, highest Thursday to Saturday) are indicative only.
* **Forecast** (rolling origin, 5 test days, mean absolute error in hands per hour):

| Model | MAE | MAPE |
|---|---|---|
| **SARIMA** | **3,395** | **19.6%** |
| Same hour yesterday | 4,011 | 23.1% |
| 7-day average of the same hour | 4,177 | 23.8% |

SARIMA has the lowest average error, **15% below the best baseline**. It was the best model on 2 of
the 5 test days and never the worst, so it is the most consistent rather than better every day. A
convergence warning on one fit and the short history (12 days) are reasons to treat the forecast
as a demonstration of method rather than an operational tool.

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
* **Uneven data collection over time:** the dataset's daily volume halves around 9 July and
  collapses after 20 July, so the time series uses only 12 days, and weekday effects can't be
  estimated reliably.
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

1. **Seat matters a lot.** In 6-player games the win rate rises from −39.4 bb/100 in the big blind
   to +25.1 on the button.
2. **It isn't luck.** The differences are highly significant even with player-clustered errors;
   even the cutoff is measurably worse than the button.
3. **It holds with controls**: across table sizes, stake levels and sites.
4. **Players respond to position**, playing and raising more often the later they act, which is
   exactly the adjustment poker theory recommends.
5. **Traffic has a clear daily rhythm**, peaking in the European evening. A seasonal model forecasts
   it about 15% better than simple baselines, although the dataset's uneven collection limits how
   far the time series can be pushed.

The practical message for a player is the textbook one, now measured on real games: the blinds are
a cost of playing, and the money is won from late position.

## References

* *A Dataset of Poker Hand Histories*, University of Toronto (version 2), Zenodo,
  https://zenodo.org/records/13997158
* PHH format specification, https://phh.readthedocs.io/
* pokerkit (poker rules engine), University of Toronto Computer Poker Student Research Group
* Licensing sources for each site: see the `source_url` column in `data/reference/sites.csv`
