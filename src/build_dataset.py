"""Rebuild oceanside_races.csv from the raw San Diego County ROV files.

Run from the folder that holds the parser scripts:

    python build_dataset.py --raw data/raw --out data/oceanside_races.csv --work out

What it does, in order:
  1. Parses each election with its primary source (see SOURCES below).
  2. For XLS / cv-text years, parses that year's bulletin PDF too and cross-checks every
     race (votes, totals, candidate counts, seats). Passing races are tagged in `notes`;
     failures are tagged and make the script exit non-zero.
  3. For bulletin-only years, tags rows as single-source and notes anything the bulletin
     does not print (per-contest ballots cast) or that needs context (at-large era).
  4. Sorts, writes the CSV, and runs validation checks.
  5. Optionally diffs the result against an existing dataset (--compare).

Raw files are expected in one folder per election year, e.g. data/raw/2012/, data/raw/2018/
(a flat data/raw/ folder also works). Edit SOURCES when you add an election. File patterns
are globs, so a download-date suffix does not matter, and the * between words means spaces,
underscores or no separator at all all match. Each pattern must match exactly one file within
that year's folder.
"""

import argparse
import csv
import glob
import os
import sys
from collections import defaultdict

import pandas as pd

import crosscheck_bulletins as cc
import parse_rov_bulletin as pb
import parse_rov_cv_txt as pc
import parse_rov_xls as px

# Fail early, with a clear message, if an older copy of a helper script is in the folder.
for _name in ("race_key", "crosscheck", "prepare"):
    if not hasattr(cc, _name):
        sys.exit(
            "crosscheck_bulletins.py in this folder is an older version (missing "
            f"{_name!r}). Copy the latest crosscheck_bulletins.py next to build_dataset.py."
        )

NEEDLE = "CITY OF OCEANSIDE"  # keeps city contests, drops school districts and measures
COLS = pb.COLS
IDX = {c: i for i, c in enumerate(COLS)}

SOURCES = [
    {
        "year": 2012,
        "type": "bulletin",
        "pattern": "201211bull*.pdf",
        "extra_note": "Raw page text was compared by eye against the parsed rows.",
    },
    {"year": 2014, "type": "bulletin", "pattern": "201411bull*.pdf"},
    {"year": 2016, "type": "bulletin", "pattern": "201611bull*.pdf"},
    {
        "year": 2018,
        "type": "cv_txt",
        "pattern": "20181106cv*.txt",
        "date": "2018-11-06",
        "etype": "general",
        "bulletin": "201811bull*.pdf",
    },
    {
        "year": 2020,
        "type": "xls",
        "pattern": "Official*Final*Statement*of*Votes*Cast*2020*PG*.xls",
        "bulletin": "202011bull*.pdf",
    },
    {
        "year": 2022,
        "type": "xls",
        "pattern": "Official*Final*Statement*of*Votes*Cast*202211*.xls",
        "bulletin": "202211bull*.pdf",
    },
    {
        "year": 2024,
        "type": "xls",
        "pattern": "Official*Final*Statement*of*Votes*Case*202411*.xls",
        "bulletin": "202411bull*.pdf",
    },
    # 2026: .xlsx spreadsheet; the bulletin PDF is a scan, so its Oceanside races were keyed by hand
    # into data/manual/2026_oceanside_bulletin_manual.csv (committed to the repo, not a Registrar file)
    {
        "year": 2026,
        "type": "xls",
        "pattern": "Official*Final*Statement*of*Votes*Cast*202611*.xls*",
        "bulletin_manual": "2026*bulletin*manual*.csv",
    },
]

CHECKED = (
    "Cross-checked against the election's bulletin PDF "
    "(candidate votes, race total, candidate count, seats_up)."
)
CHECKED_MANUAL = (
    "Cross-checked against the election's bulletin PDF, a scanned image keyed by hand "
    "(candidate votes, race total, candidate count, seats_up)."
)
SINGLE = "Single source (bulletin PDF); internal consistency checks only."
NO_CAST = "The bulletin prints no per-contest ballots cast."
AT_LARGE = "At-large era: council was vote-for-2 citywide."


# ----------------------------------------------------------------------------- helpers
def find_one(raw, pattern, year, hint=""):
    """Find the single file matching `pattern` for `year`.

    Looks in <raw>/<year>/ first (one folder per election year); if that folder does not
    exist, falls back to searching anywhere under <raw>, so a flat layout works too."""
    year_dir = os.path.join(raw, str(year))
    if os.path.isdir(year_dir):
        hits = sorted(glob.glob(os.path.join(year_dir, "**", pattern), recursive=True))
        where = year_dir
    else:
        hits = sorted(glob.glob(os.path.join(raw, "**", pattern), recursive=True))
        where = raw
    if len(hits) != 1:
        present = sorted(
            os.path.relpath(f, where)
            for f in glob.glob(os.path.join(where, "**", "*"), recursive=True)
            if os.path.isfile(f)
        )
        sys.exit(
            f"Expected exactly one file matching {pattern!r} under {where!r}, found {len(hits)}: {hits}\n"
            f"Files actually in that folder: {present[:25] or 'none (is the folder empty or misnamed?)'}\n"
            "Fix the file name or edit the matching pattern in SOURCES at the top of build_dataset.py."
            + (f"\n{hint}" if hint else "")
        )
    return hits[0]


def find_manual(manual, raw, pattern, year):
    """Hand-keyed check files live in the manual folder (committed to the repository).
    Falls back to that year's raw folder if the file was put there instead."""
    hits = sorted(glob.glob(os.path.join(manual, "**", pattern), recursive=True))
    if len(hits) == 1:
        return hits[0]
    if len(hits) > 1:
        sys.exit(
            f"Expected one file matching {pattern!r} under {manual!r}, found {len(hits)}: {hits}"
        )
    return find_one(
        raw,
        pattern,
        year,
        hint=f"Hand-keyed check files belong in {manual!r}. Copy the file named like {pattern!r} "
        "from the repository's data/manual/ folder there.",
    )


def read_rows(path):
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.reader(fh)
        next(reader)  # header
        return list(reader)


def frame(rows):
    return pd.DataFrame(rows, columns=COLS)


def sentence(text):
    text = text.strip()
    return text if text.endswith((".", "!", "?")) else text + "."


def join_notes(*parts):
    return " ".join(sentence(p) for p in parts if p and p.strip())


def race_of(row):
    return cc.race_key(
        row[IDX["election_date"]], row[IDX["office"]], row[IDX["district"]]
    )


def sort_key(row):
    # by date, office, district; winners first; then votes high to low
    return (
        row[IDX["election_date"]],
        row[IDX["office"]],
        row[IDX["district"]],
        row[IDX["is_winner"]] != "yes",
        -int(row[IDX["votes"]]),
    )


# ----------------------------------------------------------------------------- parsing
def parse_source(src, raw, work):
    path = find_one(raw, src["pattern"], src["year"])
    out = os.path.join(work, f"{src['year']}_{src['type']}.csv")
    if src["type"] == "xls":
        px.main(path, out, NEEDLE)
    elif src["type"] == "cv_txt":
        pc.main(path, out, NEEDLE, src["date"], src["etype"])
    elif src["type"] == "bulletin":
        pb.main(path, out, NEEDLE)
    else:
        sys.exit(f"Unknown source type {src['type']!r}")
    return read_rows(out)


def annotate_single_source(rows, src):
    """Bulletin-only years: tag provenance and what the bulletin leaves out."""
    by_race = defaultdict(list)
    for r in rows:
        by_race[race_of(r)].append(r)
    for race_rows in by_race.values():
        no_cast = all(r[IDX["ballots_cast"]] == "" for r in race_rows)
        for r in race_rows:
            r[IDX["candidate_name"]] = r[IDX["candidate_name"]].title()
            parts = [r[IDX["notes"]], SINGLE]
            if src.get("extra_note"):
                parts.append(src["extra_note"])
            if no_cast:
                parts.append(NO_CAST)
            if int(r[IDX["seats_up"]]) > 1 and r[IDX["office"]] == "City Council":
                parts.append(AT_LARGE)
            r[IDX["notes"]] = join_notes(*parts)


def annotate_cross_checked(rows, src, raw, work, manual):
    """XLS / cv years: compare with the same election's bulletin; return failure messages."""
    if "bulletin_manual" in src:
        # scanned bulletin with no text layer: compare against a hand-keyed CSV in the same schema
        check_rows = read_rows(
            find_manual(manual, raw, src["bulletin_manual"], src["year"])
        )
    else:
        bulletin_path = find_one(raw, src["bulletin"], src["year"])
        out = os.path.join(work, f"{src['year']}_bulletin_check.csv")
        pb.main(bulletin_path, out, NEEDLE)
        check_rows = read_rows(out)
    results = cc.crosscheck(frame(rows), frame(check_rows))
    tag = CHECKED_MANUAL if "bulletin_manual" in src else CHECKED
    fails = {key: probs for key, probs in results if probs}
    for r in rows:
        key = race_of(r)
        if key in fails:
            r[IDX["notes"]] = join_notes(
                r[IDX["notes"]], "CROSS-CHECK FAILED: " + "; ".join(fails[key])
            )
        else:
            r[IDX["notes"]] = join_notes(r[IDX["notes"]], tag)
    # a race the primary source has but the bulletin lacks is also worth knowing about
    seen = {key for key, _ in results}
    missing = sorted({race_of(r) for r in rows} - seen)
    messages = [f"{k}: {'; '.join(p)}" for k, p in fails.items()]
    messages += [f"{k}: race not found in the bulletin" for k in missing]
    return messages


# ----------------------------------------------------------------------------- validation
def validate(all_rows):
    df = frame(all_rows)
    for col in ("votes", "seats_up", "num_candidates", "total_votes_in_race"):
        df[col] = df[col].astype(int)
    df["race"] = [race_of(r) for r in all_rows]
    failures, soft = [], []

    dupes = df[df.duplicated(["race", "candidate_name"], keep=False)]
    if not dupes.empty:
        failures.append(f"duplicate candidate rows: {sorted(set(dupes['race']))}")

    for race, g in df.groupby("race"):
        named = g[g["is_write_in"] != "yes"]
        seats = int(g["seats_up"].iloc[0])
        winners = int((named["is_winner"] == "yes").sum())
        if winners != seats:
            failures.append(f"{race}: {winners} winners marked for {seats} seats")
        if len(named) != int(g["num_candidates"].iloc[0]):
            failures.append(
                f"{race}: num_candidates {g['num_candidates'].iloc[0]} but {len(named)} named rows"
            )
        total, ssum = int(g["total_votes_in_race"].iloc[0]), int(g["votes"].sum())
        if ssum > total:
            failures.append(
                f"{race}: candidate votes {ssum} exceed printed total {total}"
            )
        elif ssum < total:
            soft.append((race, total - ssum))
    return failures, soft, df


def compare(all_rows, old_path):
    """Diff against an existing dataset on every column except notes."""
    new = frame(all_rows)
    old = pd.read_csv(old_path, dtype=str, keep_default_na=False)
    key = ["election_date", "office", "district", "candidate_name"]
    merged = new.merge(
        old, on=key, how="outer", suffixes=("_new", "_old"), indicator=True
    )
    only_new, only_old = (
        merged[merged["_merge"] == "left_only"],
        merged[merged["_merge"] == "right_only"],
    )
    both = merged[merged["_merge"] == "both"]
    print(f"\nCompare with {old_path}:")
    print(
        f"  rows in rebuild only: {len(only_new)} | rows in existing only: {len(only_old)} | in both: {len(both)}"
    )
    clean = True
    for col in [c for c in COLS if c not in [*key, "notes"]]:
        n = int((both[f"{col}_new"] != both[f"{col}_old"]).sum())
        if n:
            clean = False
            print(f"  column {col}: {n} rows differ")
    n_notes = int((both["notes_new"] != both["notes_old"]).sum())
    print(
        f"  notes text differs on {n_notes} rows (expected when note wording was standardized)"
    )
    print(
        "  all non-notes columns identical"
        if clean and not len(only_new) and not len(only_old)
        else "  DIFFERENCES FOUND in non-notes columns or row sets"
    )


# ----------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(
        description="Rebuild the Oceanside elections dataset from raw ROV files."
    )
    ap.add_argument("--raw", default="data/raw", help="folder with the raw ROV files")
    ap.add_argument(
        "--out", default="data/oceanside_races.csv", help="dataset to write"
    )
    ap.add_argument(
        "--work", default="out", help="folder for intermediate per-election CSVs"
    )
    ap.add_argument(
        "--manual",
        help="folder with hand-keyed check files (default: a folder named 'manual' next to --raw)",
    )
    ap.add_argument(
        "--compare", help="existing dataset to diff against (all columns except notes)"
    )
    a = ap.parse_args()
    manual = a.manual or os.path.join(os.path.dirname(os.path.abspath(a.raw)), "manual")

    os.makedirs(a.work, exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)

    all_rows, failures = [], []
    for src in SOURCES:
        rows = parse_source(src, a.raw, a.work)
        if src["type"] == "bulletin":
            annotate_single_source(rows, src)
        else:
            failures += annotate_cross_checked(rows, src, a.raw, a.work, manual)
        all_rows += rows

    all_rows.sort(key=sort_key)
    with open(a.out, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(COLS)
        writer.writerows(all_rows)

    more_failures, soft, df = validate(all_rows)
    failures += more_failures

    print(
        f"\nWrote {a.out}: {len(df)} rows, {df['race'].nunique()} races, "
        f"{df['election_date'].nunique()} elections"
    )
    if soft:
        total_gap = sum(g for _, g in soft)
        print(
            f"Printed total exceeds listed votes in {len(soft)} races ({total_gap} votes; "
            "write-ins the source does not itemize): "
            + ", ".join(f"{r.split(' | ')[0][:4]} {r.split(' | ')[1]}" for r, _ in soft)
        )
    if a.compare:
        compare(all_rows, a.compare)
    if failures:
        print("\nFAILURES:")
        for f in failures:
            print("  -", f)
        sys.exit(1)
    print("\nAll cross-checks and validation checks passed.")


if __name__ == "__main__":
    main()
