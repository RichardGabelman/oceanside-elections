"""Parse a San Diego County ROV 'Official Final Statement of Votes' (.xls or .xlsx) into the
long-format schema used in oceanside_races_template.csv.

Layout (2020 to 2026 files): sheet 0 is a document map; every other sheet is one contest.
Row 4 col 2 holds the contest title, row 5 holds candidate names (the 2026 file also has a
'Total Votes' header, which is not a candidate), and a row whose first cell is 'Contest
Total' holds registered voters (col 2), voters cast (col 3) and each candidate's final votes.
Legacy .xls files are read with xlrd; .xlsx files with openpyxl.
"""

import csv
import os
import re
import sys
from datetime import datetime

import xlrd
from openpyxl import load_workbook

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


def clean(s):
    return re.sub(r"\s+", " ", str(s)).strip()


NON_CANDIDATE_HEADERS = {
    "total votes",
    "registered voters",
    "voters cast",
    "turnout (%)",
}


class _Sheet:
    """Minimal xlrd-like view over rows read with openpyxl (None becomes '')."""

    def __init__(self, rows):
        width = max((len(r) for r in rows), default=0)
        self._rows = [
            ["" if c is None else c for c in r] + [""] * (width - len(r)) for r in rows
        ]
        self.nrows = len(self._rows)

    def cell_value(self, r, c):
        return self._rows[r][c] if c < len(self._rows[r]) else ""

    def row_values(self, r):
        return list(self._rows[r])


class _XlsBook:
    def __init__(self, path):
        self._wb = xlrd.open_workbook(path, on_demand=True)
        self.nsheets = self._wb.nsheets

    def title(self, i):
        sh = self._wb.sheet_by_index(i)
        return clean(sh.cell_value(4, 2)) if sh.nrows > 5 else ""

    def sheet(self, i):
        return self._wb.sheet_by_index(i)

    def release(self, i):
        self._wb.unload_sheet(i)


class _XlsxBook:
    def __init__(self, path):
        self._wb = load_workbook(path, read_only=True, data_only=True)
        self._names = self._wb.sheetnames
        self.nsheets = len(self._names)

    def title(self, i):
        ws = self._wb[self._names[i]]
        row = next(ws.iter_rows(min_row=5, max_row=5, values_only=True), ())
        return clean(row[2]) if len(row) > 2 and row[2] is not None else ""

    def sheet(self, i):
        return _Sheet(list(self._wb[self._names[i]].iter_rows(values_only=True)))

    def release(self, i):
        pass


def open_book(path):
    return (
        _XlsxBook(path) if path.lower().endswith((".xlsx", ".xlsm")) else _XlsBook(path)
    )


def parse_contest(sh):
    title = clean(sh.cell_value(4, 2))
    title = re.sub(r"^\d+\s+", "", title)  # drop leading '1 '
    hdr = sh.row_values(5)
    cand_cols = [
        (j, clean(v))
        for j, v in enumerate(hdr)
        if j >= 7 and clean(v) and clean(v).lower() not in NON_CANDIDATE_HEADERS
    ]
    total_row = next(
        (i for i in range(sh.nrows) if clean(sh.cell_value(i, 0)) == "Contest Total"),
        None,
    )
    if total_row is None or not cand_cols:
        return None
    row = sh.row_values(total_row)
    cast = int(float(row[3])) if row[3] != "" else None
    reg = int(float(row[2])) if row[2] != "" else None
    cands = [(name, int(float(row[j]))) for j, name in cand_cols if row[j] != ""]
    m = re.search(r"Vote For (\d+)", title, re.IGNORECASE)
    seats = int(m.group(1)) if m else 1
    date = ""
    for c in sh.row_values(1):
        try:
            date = datetime.strptime(clean(c), "%B %d, %Y").strftime("%Y-%m-%d")
            break
        except ValueError:
            pass
    return {
        "title": title,
        "cast": cast,
        "reg": reg,
        "cands": cands,
        "seats": seats,
        "date": date,
        "merged": False,
    }


def merge_split(contests):
    """The ROV report can split one contest with many candidates across consecutive
    sheets that share the same title, registered voters and voters cast (seen for the
    2020 Oceanside mayor race). Merge those into one contest and flag it."""
    out = []
    for c in contests:
        prev = out[-1] if out else None
        if (
            prev
            and prev["title"] == c["title"]
            and prev["date"] == c["date"]
            and prev["reg"] == c["reg"]
            and prev["cast"] == c["cast"]
            and not ({n for n, _ in prev["cands"]} & {n for n, _ in c["cands"]})
        ):
            prev["cands"] += c["cands"]
            prev["merged"] = True
        else:
            out.append(c)
    return out


def to_rows(c, source, notes_extra=""):
    t = c["title"]
    d = re.search(r"DISTRICT NO\. (\d+)", t)
    district = d.group(1) if d else ""
    office = re.sub(
        r"^CITY OF [A-Z ]+? (?=MAYOR|MEMBER|CITY CLERK|TREASURER|CITY ATTORNEY)", "", t
    )
    office = re.sub(r"\s*Vote For \d+", "", office)
    office = re.sub(r"\s*DISTRICT NO\. \d+", "", office).strip()
    office = re.sub(r"^MEMBER, ", "", office).title()
    total = sum(v for _, v in c["cands"])
    ranked = sorted(c["cands"], key=lambda x: -x[1])
    winners = {n for n, _ in ranked[: c["seats"]]}
    out = []
    for name, v in c["cands"]:
        out.append(
            [
                c["date"],
                "general",
                office,
                district,
                c["seats"],
                len(c["cands"]),
                name.title(),
                v,
                "",
                "yes" if name in winners else "no",
                "",
                total,
                c["cast"] or "",
                "",
                "district" if district else "citywide",
                "yes",
                source,
                "",
                (
                    "winner = top vote-getter(s) by votes; is_incumbent and is_write_in not in file. "
                    + notes_extra
                ).strip(),
            ]
        )
    return out


def main(path, out_csv, needle):
    book = open_book(path)
    src = os.path.basename(path) + " (SD County ROV precinct canvass, official final)"
    rows, seen, contests = [], 0, []
    for i in range(1, book.nsheets):
        title = book.title(i)
        if needle.upper() not in title.upper() or "MEASURE" in title.upper():
            book.release(i)
            continue
        c = parse_contest(book.sheet(i))
        if c:
            contests.append(c)
        book.release(i)
    for c in merge_split(contests):
        extra = (
            "Contest split across 2 sheets in source; merged (same precincts, registered and cast)."
            if c["merged"]
            else ""
        )
        rows += to_rows(c, src, extra)
        seen += 1
    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(COLS)
        w.writerows(rows)
    print(f"{seen} contests, {len(rows)} candidate rows -> {out_csv}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3])
