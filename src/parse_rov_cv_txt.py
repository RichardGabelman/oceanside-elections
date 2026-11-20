"""Parse the San Diego County ROV precinct canvass text file (e.g. 20180605cv.txt, the
'cvtxt' zip for 2018 and earlier) into the long-format schema in oceanside_races_template.csv.

The file is tab-delimited, one row per consolidated precinct x contest x statistic x count
type. Rows end with a stray trailing tab, so it must be read with index_col=False.
Candidate rows carry a 'contest_id:candidate_id' key; 'Registered Voters' and 'Times
Counted' rows carry per-contest turnout. We sum the 'Total' count type across precincts.
The file also holds a pre-summed 'Election Total' pseudo-precinct for every contest; it is
EXCLUDED from our sums (summing it too doubles every number) and used only as a cross-check.

Two layouts are handled, detected from the first line:
  * June 2018 style: tab-delimited WITH a header row (stats_contest, stats_candidate, ...).
  * Nov 2018 style: comma-delimited, NO header, 24 positional fields (contest name is field
    5, candidate/stat label field 14, candidate key field 15, count type field 20, votes
    field 22). It also carries explicit "Write-in" rows, kept here as is_write_in = yes.

Usage:
  python parse_rov_cv_txt.py 20180605cv.txt out.csv "CITY OF OCEANSIDE" 2018-11-06 general
Caveats:
  * seats_up is not in the file. It defaults to 1 and the notes column flags any contest
    whose votes exceed ballots cast (probably vote-for-N); set seats_up from the bulletin.
  * Names in the text files lose accents (CH-VEZ); use the bulletin PDF for display names.
"""

import csv
import os
import sys

import pandas as pd

COLS = [
    "election_date",
    "election_type",
    "office",
    "district",
    "seats_up",
    "num_candidates",
    "candidate_name",
    "votes",
    "is_incumbent",
    "is_winner",
    "is_write_in",
    "total_votes_in_race",
    "ballots_cast",
    "undervotes",
    "geography",
    "certified",
    "source",
    "date_retrieved",
    "notes",
]


def load(path):
    with open(path, encoding="latin-1") as fh:
        first = fh.readline()
    if first.startswith('"37",'):
        # Nov 2018 layout: no header; pick the nine positional fields we need.
        names = [
            "consolidation_name",
            "contest_id",
            "stats_contest",
            "cand_stat_id",
            "stats_candidate",
            "contest_id_cand_id",
            "cnt_id",
            "count_type",
            "stats_votes",
        ]
        df = pd.read_csv(
            path,
            header=None,
            usecols=[2, 4, 5, 13, 14, 15, 19, 20, 22],
            names=names,
            dtype=str,
            encoding="latin-1",
            index_col=False,
            keep_default_na=False,
        )
        # usecols returns columns in file order, which matches `names` above
    else:
        df = pd.read_csv(path, sep="\t", dtype=str, encoding="latin-1", index_col=False)
    for c in df.columns:
        df[c] = df[c].fillna("").str.strip().str.strip('"').str.strip()
    df["stats_votes"] = (
        pd.to_numeric(df["stats_votes"], errors="coerce").fillna(0).astype(int)
    )
    return df[df["count_type"] == "Total"]


def main(path, out_csv, needle, date, etype, seats_override=None):
    import re

    df = load(path)
    c = df[df["stats_contest"].str.upper().str.contains(needle.upper(), regex=False)]
    c = c[~c["stats_contest"].str.upper().str.contains("MEASURE|PROPOSITION")]
    src = os.path.basename(path) + " (SD County ROV precinct canvass text file)"
    rows = []
    for (cid, title), g in c.groupby(["contest_id", "stats_contest"], sort=False):
        et = g["consolidation_name"].str.strip().str.lower() == "election total"
        gp, ge = g[~et], g[et]

        def tally(x):
            cast = int(x[x.stats_candidate == "Times Counted"]["stats_votes"].sum())
            cand = (
                x[x.contest_id_cand_id != ""]
                .groupby("stats_candidate")["stats_votes"]
                .sum()
                .sort_values(ascending=False)
            )
            return cast, cand

        def is_wi(n):
            return n.strip().lower().startswith("write-in")

        cast, cand = tally(gp)
        named = cand[[not is_wi(n) for n in cand.index]]
        wi = cand[[is_wi(n) for n in cand.index]]
        total = int(cand.sum())  # official 'Total Votes' includes write-ins
        check = ""
        if len(ge):
            ecast, ecand = tally(ge)
            ok = (ecast == cast) and ecand.sort_index().equals(cand.sort_index())
            check = (
                " Precinct sums match the file's Election Total row."
                if ok
                else " WARNING: precinct sums differ from the file's Election Total row."
            )
        seats = (seats_override or {}).get(title, 1)
        winners = set(named.index[:seats])
        d = re.search(r"DISTRICT NO\. (\d+)", title.upper())
        office = re.sub(
            r"^CITY OF [A-Z ]+? (?=MAYOR|MEMBER|CITY COUNCIL|CITY CLERK|TREASURER|CITY ATTORNEY)",
            "",
            title.upper(),
        )
        office = re.sub(r"\s*DISTRICT NO\. \d+", "", office).strip().title()
        note = (
            "winner = top vote-getter(s); names lose accents in text file; write-in votes appear only where the file has Write-in rows."
            + check
        )
        if total > cast and seats == 1:
            note += " VOTES EXCEED BALLOTS CAST: probably vote-for-N; set seats_up from bulletin."
        for name, v in cand.items():
            wflag = "yes" if is_wi(name) else ""
            rows.append(
                [
                    date,
                    etype,
                    office,
                    d.group(1) if d else "",
                    seats,
                    len(named),
                    name.title(),
                    int(v),
                    "",
                    "yes" if name in winners else "no",
                    wflag,
                    total,
                    cast,
                    "",
                    "district" if d else "citywide",
                    "yes",
                    src,
                    "",
                    note,
                ]
            )
    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(COLS)
        w.writerows(rows)
    print(f"{len(rows)} candidate rows -> {out_csv}")


if __name__ == "__main__":
    main(*sys.argv[1:6])
