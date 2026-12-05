# Poker Position Analysis

**Does where you sit at a poker table decide how much you win?**

An end-to-end data analysis of **~2.2 million real online no-limit Texas hold'em hands**
(July 2009, six poker sites, stakes from $0.10/$0.25 to $5/$10). The pipeline downloads and samples
raw hand histories, replays every hand with the poker rules to calculate each player's result,
cleans the data, resolves mismatched entities, and analyses how a player's **seat position**
affects their win rate and behaviour. The results are presented in an interactive dashboard.

---

## Key findings

**Yes, seat position strongly affects results.** Win rate in 6-player hands (3.6 million player-hands, 92,207 players):

| Seat | Win rate (bb/100) | 95% CI |
|---|---|---|
| SB (small blind) | −22.4 | −24.4 to −20.4 |
| BB (big blind) | −39.4 | −41.5 to −37.3 |
| UTG | +8.3 | +6.4 to +10.1 |
| HJ | +12.4 | +10.5 to +14.3 |
| CO | +16.1 | +14.1 to +18.0 |
| BTN (button) | **+25.1** | +22.9 to +27.2 |

* **Position effect:** the win rate rises at every seat from the big blind to the button, a 64 bb/100 gap.
* **Statistical significance:** Wald test χ²(5) = 2,862, p < 0.001 (player-clustered standard errors); every seat differs from the button, even the cutoff (+9.0 bb/100, z = 6.0).
* **With controls (regression, all table sizes):** relative to early position, blinds −37.2, middle +5.0, late +11.3 bb/100 (all p < 0.001). The pattern holds at every stake level and on every site with enough data, and without iPoker.
* **Behaviour:** players enter 22.7% of pots from UTG vs 29.7% from the button (odds ratio 1.43) and raise more often too (14.2% → 18.3%).
* **Time series:** counted from all 13.9M hands (iPoker excluded); traffic peaks at 16:00 UTC and is quietest at 07:00 UTC. In a rolling-origin test, a SARIMA model forecast hourly traffic with 15% lower error than the best baseline (MAE 3,395 vs 4,011 hands/hour).

*bb/100 = big blinds won per 100 hands, the standard poker win-rate measure. Profit is before rake.*

---

## Quick start (reproduce everything)

Requirements: Python 3.11+ (the parser uses the built-in `tomllib`), about 5 GB of free disk space, internet access for the download.

```powershell
git clone https://github.com/Ghassen-Boughalmi/poker-position-analysis.git
cd poker-position-analysis
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt

python run_pipeline.py                # download -> ingest -> clean -> entities -> timeseries -> aggregate -> tests
streamlit run dashboard/app.py        # open the dashboard
```

* A quick test run on a 2% sample: `python run_pipeline.py --fraction 0.02`
* Restart from a later step: `python run_pipeline.py --from clean`
* The analysis notebooks are in `notebooks/` and run after the pipeline.

All ingestion and transformation is scripted in Python. Nothing is edited by hand. The random
sample uses a fixed seed (42), so every run produces the same data.

---

## Data

**Source:** *A Dataset of Poker Hand Histories*, University of Toronto, published on Zenodo
(version 2): <https://zenodo.org/records/13997158>, file `poker-hand-histories.zip`
(1.9 GB, MD5 `0918a30f97bda0129897b7e0f1ec895a`). Hands are stored in the open
[PHH format](https://phh.readthedocs.io/).

The analysis uses the **HandHQ** part: 21.6 million anonymised hands played 1–23 July 2009 on
Absolute Poker, Full Tilt Poker, iPoker Network, Ongame Network, PokerStars and PartyPoker.
A **stratified random sample of 10% of the files in every site/stakes folder** is used, so every
site and stake level is represented.

---

## Pipeline

```
data/raw/poker-hand-histories.zip
        │  src/download.py    resumable download + checksum
        ▼
        │  src/ingest.py      stratified 10% sample, parsed in parallel, read straight from the zip
        │  src/parsing.py     each hand replayed with the poker rules (pokerkit) -> profit per player
        ▼
data/interim/hands/*.parquet          (27 files, ~12M player-rows)
        │  src/clean.py       rules R1–R8, every change logged
        ▼
data/processed/hands.parquet  + cleaning_log.csv
        │  src/entities.py    entity resolution E1–E4 + site reference table (ISO codes)
        ▼
data/processed/hands_final.parquet  + entity_report.csv
        │  src/timeseries.py  hands per hour from ALL files (time series)
        │  src/aggregate.py   small summary tables
        ▼
data/processed/dashboard/  ──►  dashboard/app.py (Streamlit)
```

### Data engineering highlights

| Problem found | How it was resolved |
|---|---|
| The `winnings` field means something different on each site (FTP/IPN/PS record 0 when nobody calls; PartyPoker counts returned bets; 10–16% of hands on some sites have none) | Profit is calculated by **replaying every hand with the poker rules** (pokerkit), the same way for every site. Validated: 0 mismatches against recorded final stacks on 10,000 control hands |
| iPoker stacks unknown (`inf`) and no time zone | Kept for win rates, flagged `stack_known=False`; left out of the time series; robustness check without iPoker |
| Hands that can't be replayed or that contain nothing (one blind posted, everyone folds) | Dropped by rules R1/R4 in `clean.py`, counts logged per site |
| Duplicate hands; hand numbers only unique within a site | Key = site + hand number; exact duplicates removed (R2); conflicting numbers dropped (R3) |
| Table capacity (`seat_count`) missing on 4 of 6 sites | Imputed from the most players seen at that table, flagged (R6) |
| **Entity mismatch:** one site written three ways (`ABS` / `abs` / `Absolute Poker`) | Normalised + fuzzy matching against aliases, cross-checked; conflicts flagged (E1) |
| **Entity mismatch:** free-text licensing jurisdictions | Converted to **ISO 3166 country codes** with `pycountry` (e.g. Alderney → GG via alias) and merged from `data/reference/sites.csv` (E2) |
| Stakes label vs actual blinds; currency field vs symbol | Checked and flagged (E3); converted to ISO 4217 codes (E4) |
| Large download dropping mid-way; Parquet schema mismatches between files | Resumable download with HTTP Range + MD5 check; a fixed schema applied to every output file |

---

## Analysis (`notebooks/02_analysis.ipynb`)

* Win rate by position (bb/100) with **95% confidence intervals clustered by player** (the same
  players appear in many hands, so ordinary standard errors would be too small)
* Wald test and Kruskal–Wallis test of whether positions differ; button vs every other seat
* **OLS regression** of profit on position group, stakes, site and table size (player-clustered SEs)
* VPIP/PFR by position and a **logistic regression** of VPIP on position (odds ratios)
* **Robustness:** without iPoker, winsorised results, by stake level, by site
* **Time series:** hands per hour (UTC) counted from **all** files (`src/timeseries.py`), restricted
  to the period with steady data collection (9–20 July), daily rhythm, and a **SARIMA forecast**
  evaluated with rolling-origin testing against two baselines

`notebooks/01_data_quality.ipynb` documents the data audit that led to every cleaning rule.

---

## Dashboard

`streamlit run dashboard/app.py`. Five pages written for a non-technical audience:

1. **The story:** the answer in plain words, key numbers, the main chart
2. **Explore:** filter by table size, site and stakes
3. **How sure are we?:** interactive explanation of sampling noise in poker
4. **When do people play?:** hourly traffic and a weekday × hour heatmap
5. **Data & methods:** pipeline, cleaning log, entity matching, licensing table, limitations

---

## Repository structure

```
├── run_pipeline.py          one command to rebuild everything
├── src/                     download, ingest, parsing, clean, entities, timeseries, aggregate (+ inspection scripts)
├── tests/                   pytest unit tests (parsing edge cases, entity matching)
├── notebooks/               01_data_quality.ipynb, 02_analysis.ipynb
├── dashboard/app.py         Streamlit dashboard
├── data/reference/sites.csv researched site reference table, with sources
├── data/raw|interim|processed/   generated, not committed (see .gitignore)
├── reports/figures/         charts exported by the analysis notebook
└── requirements.txt
```

## Testing

```powershell
python -m pytest -v
```

42 tests covering position naming, profit calculation on real problem hands (heads-up blinds,
uncalled bets, unknown stacks, extra blind posts, split pots), VPIP/PFR, and entity matching.

## Development workflow

* `main` holds working code only; each task was developed on a `feature/<name>` branch and merged
  through a pull request (`project-setup`, `ingestion`, `cleaning`, `clean-script`, `entities`,
  `tests`, `analysis`, `dashboard`, …).
* Data files are never committed; they are rebuilt by the pipeline.

## Limitations

* Profit is **before rake** (the site's fee), so real results are slightly lower for everyone.
* Data is from 2009; player pools and strategy have changed since.
* A 10% file sample is used to keep the analysis feasible on a laptop.
* Player IDs are anonymised per site, so the same person can't be linked across sites.
* iPoker stack sizes and times are unreliable (handled as described above).
