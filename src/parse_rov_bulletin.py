"""Parse a San Diego County ROV election 'bulletin' PDF (e.g. 202011bull.pdf) into the
long-format schema in oceanside_races_template.csv.

Bulletins are two-column pages. We split every page into a left and a right column by
word position, rebuild lines within each column, then run a small state machine:

  * 2020/2022/2024 layout: TITLE lines, optional 'Vote For N', candidate lines
    'NAME 1,234 56.78%', then 'Total 9,999' (contest ends at 'Total').
  * 2018 layout: TITLE lines (ending in 'Total'), 'Number of Precincts', 'Vote For N',
    'Times Counted a/b', 'Total Votes N', then candidate lines (contest ends when the next
    title starts). 'Total Votes' includes write-ins, which are not listed by name.

Built-in checks per contest: printed percentage vs votes/total, and sum of candidate votes
vs the printed total. Results are written into the notes column.

Usage:
  python parse_rov_bulletin.py 202011bull.pdf out.csv "CITY OF OCEANSIDE"
"""

import csv
import os
import re
import sys
from datetime import datetime

import pdfplumber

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

MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
CAND = re.compile(r"^(?P<name>.+?)\s+(?P<votes>\d[\d,]*)\s+(?P<pct>\d{1,3}\.\d{2})%$")
NUMONLY = re.compile(r"^(?P<votes>\d[\d,]*)\s+(?P<pct>\d{1,3}\.\d{2})%$")
TOTAL = re.compile(r"^Total\s+(\d[\d,]*)$")
TOTALVOTES = re.compile(r"^Total Votes\s+(\d[\d,]*)$")
VOTEFOR = re.compile(r"^Vote For\s+(\d+)$")
NPREC = re.compile(r"^Number of Precincts\s+(\d+)$")
TIMES = re.compile(r"^Times Counted\s+(\d[\d,]*)\s*/\s*(\d[\d,]*)")
PRECREP = re.compile(r"^Precincts Reporting")
DATE_PAT = rf"(?:{MONTHS}) \d{{1,2}}, \d{{4}}"
WEEKDAY = r"(?:(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day, )?"
DATE_RE = re.compile(DATE_PAT)
HEADER = re.compile(
    r"^(County of San Diego|.*(General|Primary|Statewide) Election|Official Results|\(San Diego|"
    r"Registered( Turnout)?$|Voters$|Turnout$|Total Registration|Mail \d|Polls \d|Vote Centers \d|"
    r"Printed:|Date:|Time:|Page[: ]|Num\. Report|Registered Voters|Portion Only|"
    + WEEKDAY
    + DATE_PAT
    + r"|Gubernatorial|Presidential|Only\)|\(San Diego Portion)",
    re.IGNORECASE,
)


def num(s):
    return int(s.replace(",", ""))


def page_lines(page, split=306):
    """Rebuild text lines per column. Page header/footer rows (centered, or starting with
    Printed:/Date:/Time:/Page:) are dropped first, across the full width, so fragments of
    them never leak into contest titles when a column split cuts them in half."""
    words = page.extract_words()
    rows = {}
    for w in words:
        key = next((k for k in rows if abs(k - w["top"]) <= 2), None)
        rows.setdefault(w["top"] if key is None else key, []).append(w)
    keep = []
    for top, ws in rows.items():
        ws = sorted(ws, key=lambda w: w["x0"])
        text = " ".join(w["text"] for w in ws)
        starts = re.match(r"^(Printed:|Date:|Time:|Page[: ])", text)
        centered = ws[0]["x0"] > 100 and ws[0]["x0"] < split and HEADER.match(text)
        right_only = ws[0]["x0"] >= split and re.match(r"^(Time:|Page[: ]|Date:)", text)
        if starts or centered or right_only:
            continue
        keep += ws
    out = []
    for side in (0, 1):
        ws = [w for w in keep if (w["x0"] < split) == (side == 0)]
        rws = {}
        for w in ws:
            key = next((k for k in rws if abs(k - w["top"]) <= 2), None)
            rws.setdefault(w["top"] if key is None else key, []).append(w)
        for top in sorted(rws):
            line = " ".join(w["text"] for w in sorted(rws[top], key=lambda w: w["x0"]))
            line = re.sub(r"\s+", " ", line).strip()
            if line:
                out.append(line)
    return out


def clean_title(t):
    t = re.sub(r"\s+", " ", t).strip().upper()
    return re.sub(r"\s*\bTOTAL$", "", t).strip()


def clean_name(n):
    n = re.sub(r"^(DEM|REP|LIB|GRN|PF|AI|NPP) - ", "", n).strip()
    return re.sub(r"\s+(DEM|REP|LIB|GRN|PF|AI)$", "", n).strip()


def parse_pdf(path):
    contests, date, etype = [], "", "general"
    pending, cur, name_buf = [], None, []
    with pdfplumber.open(path) as pdf:
        head = pdf.pages[0].extract_text() or ""
        m = DATE_RE.search(head)
        if m:
            date = datetime.strptime(m.group(0), "%B %d, %Y").strftime("%Y-%m-%d")
        if "primary" in head.lower():
            etype = "primary"
        lines = [l for p in pdf.pages for l in page_lines(p)]

    def finish():
        nonlocal cur
        if cur and cur["cands"]:
            contests.append(cur)
        cur = None

    for line in lines:
        if HEADER.match(line):
            continue
        if cur is None:
            if VOTEFOR.match(line) or CAND.match(line) or NPREC.match(line):
                if NPREC.match(line) or (
                    pending and re.search(r"\bTotal$", pending[-1])
                ):
                    style = 2018
                else:
                    style = 2020
                cur = {
                    "title": clean_title(" ".join(pending)),
                    "cands": [],
                    "seats": 1,
                    "total": None,
                    "cast": None,
                    "style": style,
                    "pct": [],
                    "wrap": False,
                }
                pending, name_buf = [], []
                if NPREC.match(line):
                    continue
                if v0 := VOTEFOR.match(line):
                    cur["seats"] = int(v0.group(1))
                    continue
                # fall through to candidate handling below
            else:
                pending.append(line)
                continue
        # active contest
        if (
            cur["style"] == 2018
            and cur["cands"]
            and not (CAND.match(line) or NUMONLY.match(line))
        ):
            finish()
            pending = [line]
            continue
        if v := VOTEFOR.match(line):
            cur["seats"] = int(v.group(1))
            continue
        if NPREC.match(line) or PRECREP.match(line):
            continue
        if t := TIMES.match(line):
            cur["cast"] = num(t.group(1))
            continue
        if t := TOTALVOTES.match(line):
            cur["total"] = num(t.group(1))
            continue
        if cur["style"] == 2020 and (t := TOTAL.match(line)):
            cur["total"] = num(t.group(1))
            finish()
            name_buf = []
            continue
        if c := CAND.match(line):
            nm = " ".join(name_buf + [c.group("name")]).strip()
            name_buf = []
            cur["cands"].append(
                (clean_name(nm), num(c.group("votes")), float(c.group("pct")))
            )
            continue
        if c := NUMONLY.match(line):
            cur["wrap"] = True
            cur["cands"].append(
                (
                    clean_name(" ".join(name_buf)),
                    num(c.group("votes")),
                    float(c.group("pct")),
                )
            )
            name_buf = []
            continue
        name_buf.append(line)
    finish()
    return date, etype, contests


def to_rows(date, etype, c, src):
    t = c["title"]
    d = re.search(r"DISTRICT NO\. (\d+)", t)
    office = re.sub(
        r"^CITY OF [A-Z ]+? (?=MAYOR|MEMBER|CITY COUNCIL|CITY CLERK|TREASURER|CITY ATTORNEY)",
        "",
        t,
    )
    office = re.sub(r"\s*DISTRICT NO\. \d+", "", office).strip()
    office = re.sub(r"^MEMBER, ", "", office).title()
    cands = c["cands"]
    total = c["total"]
    ssum = sum(v for _, v, _ in cands)
    ranked = sorted(cands, key=lambda x: -x[1])
    winners = {n for n, _, _ in ranked[: c["seats"]]}
    notes = []
    bad = [n for n, v, p in cands if total and abs(v / total * 100 - p) > 0.011]
    notes.append(
        "printed percentages match votes/total"
        if not bad
        else "PERCENT MISMATCH: " + "; ".join(bad)
    )
    if total is None:
        notes.append("NO TOTAL FOUND")
    elif ssum == total:
        notes.append("candidate votes sum to printed total")
    elif ssum < total:
        notes.append(
            f"printed total exceeds named-candidate sum by {total - ssum} (write-ins)"
        )
    else:
        notes.append(f"WARNING: candidate sum {ssum} exceeds printed total {total}")
    if c["wrap"]:
        notes.append("wrapped candidate names present; check names")
    return [
        [
            date,
            etype,
            office,
            d.group(1) if d else "",
            c["seats"],
            len(cands),
            n,
            v,
            "",
            "yes" if n in winners else "no",
            "",
            total or "",
            c["cast"] or "",
            "",
            "district" if d else "citywide",
            "yes",
            src,
            "",
            "; ".join(notes),
        ]
        for n, v, _ in cands
    ]


def main(path, out_csv, needle):
    date, etype, contests = parse_pdf(path)
    src = os.path.basename(path) + " (SD County ROV bulletin)"
    rows, n = [], 0
    for c in contests:
        u = c["title"]
        if needle.upper() in u and not re.search(r"MEASURE|PROP(OSITION)? ", u):
            rows += to_rows(date, etype, c, src)
            n += 1
    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(COLS)
        w.writerows(rows)
    print(
        f"{os.path.basename(path)}: parsed {len(contests)} contests; kept {n} matching '{needle}' -> {out_csv}"
    )


if __name__ == "__main__":
    main(*sys.argv[1:4])
