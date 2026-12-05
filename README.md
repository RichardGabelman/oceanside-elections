# Oceanside city elections: how often do winners fall short of a majority?

Oceanside's city elections are nonpartisan, so one round of voting decides each race and the winner
can take office with well under half the vote. This repository collects the official results of every
Oceanside city election in the November general elections from 2012 to 2024, measures how often that
happened, and publishes the data, code and charts so anyone can check the work.

Last updated: December 3, 2026.

## Main findings

Across 19 contested single-seat city races from 2012 to 2026:
 
- **11 of 19 (58%)** were won with under 50% of the votes cast in the race. The median winning share
  was 45.1%.
- **District council races: 8 of 10** were won with under 50%. **Citywide offices** (mayor, clerk,
  treasurer): **3 of 9**.
- **Field size matters.** All six two-candidate races were won with a majority. Of the 13 races with
  three or more candidates, 11 were won with under 50%.
- **The two exceptions** among crowded races were both mayor's races won by the same candidate, Jim
  Wood (54.1% in 2012, 63.1% in 2016).
- **Lowest winning share:** the 2020 mayor's race, 29.4% in a 12-candidate field. Second lowest: the
  2012 clerk's race, 29.7% in a 6-candidate field.
- **Narrowest margin:** the 2024 mayor's race, decided by 232 votes (0.3 points).

<br>

![Horizontal bar chart of the winner's share of votes in each of 19 contested Oceanside city races from 2012 to 2026, sorted from lowest (29.4%, the 2020 mayor's race) to highest (64.2%, the 2020 clerk's race), with a dashed line at 50%. Eleven winners fall below the line.](results/chart_winning_shares.png)

<br>

Larger vector version: [results/chart_winning_shares.svg](results/chart_winning_shares.svg).
 
These are descriptive results from a small number of races.


## Definitions

- **"Won with under 50%"** means the winner's votes divided by all votes counted in that race, as
  reported by the Registrar of Voters. (This is what is often called a plurality win.)
- **Analysis set:** races that elect one person and have at least two candidates. Two groups are left
  out, and the data for both is kept in the dataset:
  - **Three at-large vote-for-two council races (2012, 2014, 2016).** Each voter had two votes, so a
    winner's share of votes is capped well below what a single-seat race can produce and is not
    comparable. Oceanside has since moved to single-member districts, so these races also do not
    describe the current system.
  - **Four unopposed races** (2012 treasurer, 2016 clerk, 2020 treasurer, 2024 clerk).
- **Race types:** *district council* (single-member council districts, first used in 2018) and
  *citywide office* (mayor, city clerk, city treasurer, elected citywide in every year covered).

### Background on the council system

Oceanside's council was elected at-large through 2016. The council voted in May 2017 to move to
district elections, under the threat of a lawsuit. Districts 1 and 2 were first elected in 2018 and
Districts 3 and 4 in 2020, which completed the change. The mayor, clerk and treasurer remain elected
citywide. Sources: KPBS, "Oceanside begins move from citywide district elections" (May 4, 2017),
https://kpbs.org/news/politics/2017/05/04/oceanside-begins-move-citywide-district-elections ; Patch,
Oceanside 2020 council election coverage,
https://patch.com/california/oceanside-camppendleton/oceanside-city-council-election-2020-10-compete-2-seats

## Data

All results come from the San Diego County Registrar of Voters (https://www.sdvote.com), from the
post-election "Official Results" reports. Only November general elections are included.

| Election | Primary source | Second source for cross-check |
|---|---|---|
| 2012, 2014, 2016 | Results bulletin (PDF) | None |
| 2018 | Precinct canvass text file | Results bulletin (PDF) |
| 2020, 2022, 2024 | Statement of votes spreadsheet (XLS) | Results bulletin (PDF) |
| 2026 | Statement of votes spreadsheet (XLSX) | Results bulletin (scanned PDF, Oceanside races keyed by hand) |

`data/oceanside_races.csv` has one row per candidate per race: 96 rows, 24 races, 7 elections. Column
definitions are in `data/data_dictionary.csv`. The `source` and `notes` columns on every row say where
the numbers came from and which checks they passed.

## Reproducing the results

Requires Python 3.10 or newer. Install dependencies with `pip install -r requirements.txt`.

Layout (raw files go in one folder per election year; they are not redistributed here, so download
them from the Registrar's past election results archive):

```
oceanside-elections/
  README.md
  requirements.txt
  data/
    raw/2012/ ... raw/2026/      original Registrar files, untouched
    manual/                      hand-keyed check files, committed to the repo
                                 (2026_oceanside_bulletin_manual.csv)
    oceanside_races.csv          generated dataset
    data_dictionary.csv
  src/                           the scripts
  results/                       generated tables and charts (committed)
  out/                           intermediate build files (not committed)
```

From `src/`:

```
python build_dataset.py --raw ../data/raw --out ../data/oceanside_races.csv --work ../out
python analyze.py --data ../data/oceanside_races.csv --out ../results
```

- `build_dataset.py` parses every election, cross-checks each against its bulletin where a second
  source exists, validates the result and writes the dataset. It exits with an error if any check
  fails. It reads the hand-keyed files from `data/manual/` (change with `--manual`). Add `--compare existing.csv`
  to diff against another copy of the dataset.
- `analyze.py` builds the analysis set and writes the summary tables, a robustness table, the claims
  ledger and two charts.
- `results/` is committed, so the charts and tables can be read without running anything. Re-run
  `analyze.py` after any data change; its output is deterministic, so unchanged results produce no diff.
- File name patterns for the raw files are listed in `SOURCES` at the top of `build_dataset.py`. To add
  an election, add one entry.

Scripts: `parse_rov_bulletin.py`, `parse_rov_cv_txt.py` and `parse_rov_xls.py` read the three source
formats; `crosscheck_bulletins.py` compares two sources race by race.

## How the data was checked

- **Cross-checks.** For 2018 to 2026, every race was compared with the same election's bulletin on
  candidate votes, race total, candidate count and seats. All 17 races agree. (The 2018 comparison also
  covers ballots cast.) The 2026 bulletin is a scanned image with no text layer, so its two Oceanside
  races were keyed by hand (`data/manual/2026_oceanside_bulletin_manual.csv`, which is part of this repository and not a
  Registrar download), with the printed percentages checked against the votes.
- **Internal checks.** For all 1,369 contests in the seven text-based bulletins from 2012 to 2024 (not only Oceanside's), the
  printed percentages match each candidate's votes divided by the race total, and candidate votes
  never exceed the printed total.
- **The 2020 mayor's race** appears on two sheets of the 2020 spreadsheet because of its 12 candidates.
  The two sheets share the same precincts and turnout and were merged; the bulletin prints it as a
  single 12-candidate contest with the same total (83,116 votes).
- **Single-source years (2012, 2014, 2016)** rest on the bulletins alone. For 2012, the parsed rows were
  also compared by eye with the raw page text.


## Limitations

- **Small sample.** There are 17 analyzed races. Treat the numbers as a description of Oceanside's
  experience, not a statistical estimate.
- **Not causal.** The data show that crowded fields coincide with winners below 50%, not why.
- **No incumbency information.** `is_incumbent` is blank. It may explain exceptions such as the two
  Wood mayoral wins.
- **Write-ins.** Nine races from 2012 to 2016 have printed totals slightly above the listed
  candidates' votes (0.08% to 0.65%), almost certainly unitemized write-ins. The 2018 totals include
  write-ins, while 2020 to 2024 totals count named candidates only. Using named candidates only changes
  no result.
- **Ballots cast.** Per-race ballots cast is available only from 2016 on. Measured against all ballots
  cast (so voters who skipped a race count as non-support), 13 of 15 races fall under 50%. This is shown
  as a robustness check, not as the headline.
- **Rounding near 50%.** The 2024 mayor's race is 50.15% as printed by the Registrar and 50.147%
  exactly. Quote the vote counts (39,100 to 38,868) or the printed percentage, not a one-decimal figure.
- **Names.** Names in the 2018 text file lose accents (for example, Chavez for Chávez).
- **Robustness.** The share of races under 50% ranges from 54% to 67% when any single election year is
  dropped.

## Methods note

> Results are the winner's share of all votes counted in each race, from the San Diego County
> Registrar of Voters' official post-election reports for the November general elections of 2012 to
> 2026. The analysis covers 17 contested single-seat city races; at-large vote-for-two council races
> (2012, 2014, 2016) and unopposed races are excluded because their vote shares are not comparable. The
> 2026 election is excluded because it is not yet certified. Data, code and charts are available at
> https://github.com/RichardGabelman/oceanside-elections

## Charts
 
![Scatter chart of the winner's share of votes against the number of candidates in each contested race, with a dashed line at 50%. Races with two candidates are all above the line; most races with three or more candidates are below it.](results/chart_share_vs_candidates.png)
 
Both charts are in `results/` as PNG and SVG (`chart_winning_shares`, `chart_share_vs_candidates`). Bar
colors come from the Okabe-Ito color-blind-safe palette, and the label colors are chosen for readable
contrast.

## License and contact

MIT License for the code, the underlying results are public records of the San Diego County Registar of Voters

Richard Gabelman
contact@richardgabelman.com