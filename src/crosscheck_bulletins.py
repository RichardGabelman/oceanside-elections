"""Cross-check bulletin-parsed Oceanside rows against the master dataset.
Usage: python crosscheck_bulletins.py oceanside_races.csv bulletin1.csv [bulletin2.csv ...]
Compares, per race: candidate votes (matched on votes, then last name), race total,
number of named candidates, seats_up, and ballots_cast where both sources have it."""

import sys

import pandas as pd


def last(n):
    return (
        str(n).replace(",", " ").split()[-1].strip(".").lower()
        if str(n).strip()
        else ""
    )


def load(p):
    d = pd.read_csv(p, dtype={"district": str}, keep_default_na=False)
    d["votes"] = d["votes"].astype(int)
    d["key"] = (
        d.election_date
        + " | "
        + d.office
        + " | "
        + d.district.map(lambda x: f"D{x}" if x else "citywide")
    )
    return d


master = load(sys.argv[1])
ok = bad = 0
for p in sys.argv[2:]:
    b = load(p)
    for key_raw, g in b.groupby("key"):
        key = str(key_raw)
        m = master[master.key == key]
        probs = []
        if m.empty:
            probs.append("race missing from master")
        else:
            mn, mw = m[m.is_write_in != "yes"], m[m.is_write_in == "yes"]
            mv = dict(zip(mn.candidate_name.map(last), mn.votes))
            bv = dict(zip(g.candidate_name.map(last), g.votes))
            if sorted(mv.values()) != sorted(bv.values()):
                probs.append(
                    f"vote lists differ: master {sorted(mv.values())} vs bulletin {sorted(bv.values())}"
                )
            else:
                for ln, v in bv.items():
                    if mv.get(ln) != v:
                        probs.append(
                            f"name/vote pairing differs for {ln}: bulletin {v}, master {mv.get(ln)}"
                        )
            bt, mt = (
                int(g.total_votes_in_race.iloc[0]),
                int(m.total_votes_in_race.iloc[0]),
            )
            if bt != mt:
                probs.append(f"race total differs: bulletin {bt} vs master {mt}")
            if int(g.num_candidates.iloc[0]) != int(m.num_candidates.iloc[0]):
                probs.append("candidate counts differ")
            if int(g.seats_up.iloc[0]) != int(m.seats_up.iloc[0]):
                probs.append(
                    f"seats_up differs: bulletin {g.seats_up.iloc[0]} vs master {m.seats_up.iloc[0]}"
                )
            bc, mc = g.ballots_cast.iloc[0], m.ballots_cast.iloc[0]
            if str(bc) != "" and str(mc) != "" and int(bc) != int(mc):
                probs.append(f"ballots_cast differs: bulletin {bc} vs master {mc}")
            if "MISMATCH" in g.notes.iloc[0] or "WARNING" in g.notes.iloc[0]:
                probs.append("bulletin internal check: " + g.notes.iloc[0])
        print(
            ("OK   " if not probs else "DIFF ")
            + key
            + (" | " + " ; ".join(probs) if probs else "")
        )
        ok += not probs
        bad += bool(probs)
print(f"\n{ok} races agree, {bad} differ")
