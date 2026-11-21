"""Cross-check bulletin-parsed Oceanside rows against another dataset.

CLI:  python crosscheck_bulletins.py oceanside_races.csv bulletin1.csv [bulletin2.csv ...]
Import: crosscheck(master_df, bulletin_df) -> list of (race_key, [problems]); an empty
problem list means the race agrees.

Compared per race: candidate votes (matched on vote count, then last name), race total,
number of named candidates, seats_up, and ballots_cast where both sources have it."""

import sys

import pandas as pd


def last(name):
    parts = str(name).replace(",", " ").split()
    return parts[-1].strip(".").lower() if parts else ""


def race_key(date, office, district):
    return f"{date} | {office} | " + (f"D{district}" if district else "citywide")


def prepare(df):
    d = df.copy()
    d["votes"] = d["votes"].astype(int)
    d["key"] = [
        race_key(a, b, c)
        for a, b, c in zip(d["election_date"], d["office"], d["district"], strict=True)
    ]
    return d


def load(path):
    return prepare(pd.read_csv(path, dtype=str, keep_default_na=False))


def crosscheck(master, bulletin):
    master, bulletin = prepare(master), prepare(bulletin)
    results = []
    for key_raw, g in bulletin.groupby("key"):
        key = str(key_raw)
        m = master[master["key"] == key]
        probs = []
        if m.empty:
            probs.append("race missing from master")
        else:
            mn = m[m["is_write_in"] != "yes"]
            mv = dict(zip(mn["candidate_name"].map(last), mn["votes"], strict=True))
            bv = dict(zip(g["candidate_name"].map(last), g["votes"], strict=True))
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
                int(g["total_votes_in_race"].iloc[0]),
                int(m["total_votes_in_race"].iloc[0]),
            )
            if bt != mt:
                probs.append(f"race total differs: bulletin {bt} vs master {mt}")
            if int(g["num_candidates"].iloc[0]) != int(m["num_candidates"].iloc[0]):
                probs.append("candidate counts differ")
            if int(g["seats_up"].iloc[0]) != int(m["seats_up"].iloc[0]):
                probs.append(
                    f"seats_up differs: bulletin {g['seats_up'].iloc[0]} vs master {m['seats_up'].iloc[0]}"
                )
            bc, mc = str(g["ballots_cast"].iloc[0]), str(m["ballots_cast"].iloc[0])
            if bc != "" and mc != "" and int(bc) != int(mc):
                probs.append(f"ballots_cast differs: bulletin {bc} vs master {mc}")
            note = str(g["notes"].iloc[0])
            if "MISMATCH" in note or "WARNING" in note:
                probs.append("bulletin internal check: " + note)
        results.append((key, probs))
    return results


def main(argv):
    master = load(argv[0])
    ok = bad = 0
    for p in argv[1:]:
        for key, probs in crosscheck(master, load(p)):
            print(
                ("OK   " if not probs else "DIFF ")
                + key
                + (" | " + " ; ".join(probs) if probs else "")
            )
            ok += not probs
            bad += bool(probs)
    print(f"\n{ok} races agree, {bad} differ")


if __name__ == "__main__":
    main(sys.argv[1:])
