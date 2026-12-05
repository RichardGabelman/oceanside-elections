"""Analyze the Oceanside elections dataset and produce every number and chart for the piece.

    python analyze.py --data ../data/oceanside_races.csv --out ../results

Analysis set: single-seat races with two or more candidates. One row per race, built from
the winner's row. Excluded and reported: vote-for-N races (shares are not comparable with
single-seat races) and unopposed races.

Headline measure: the winner's share of all votes counted in the race, as printed by the
Registrar. Everything else (named-candidates-only share, share of ballots cast, dropping
years) is reported as a robustness check, not as a replacement.

Outputs (all written to --out):
  races.csv, ranked.csv, by_type.csv, by_field_size.csv, by_year.csv, near_threshold.csv,
  robustness.csv, claims_ledger.csv, summary.txt,
  chart_winning_shares.png/.svg, chart_share_vs_candidates.png/.svg
"""

import argparse
import os

import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

plt.switch_backend("Agg")  # headless: write files, never open a window
# Deterministic SVG ids, so regenerating the charts does not create noisy git diffs
plt.rcParams["svg.hashsalt"] = "oceanside-elections"

# Colours from the Okabe-Ito colour-blind-safe palette (Okabe & Ito 2008; popularised by
# Wong 2011, Nature Methods): blue #0072B2 and vermillion #D55E00.
TYPE_COLORS = {"district council": "#0072B2", "citywide office": "#D55E00"}
# Text colour on each bar, chosen for WCAG contrast: white on blue is 5.2:1 and black on
# vermillion is 5.4:1 (white on vermillion would be only 3.9:1, below the 4.5:1 target).
LABEL_COLORS = {"district council": "white", "citywide office": "black"}
TYPE_MARKERS = {"district council": "o", "citywide office": "s"}
SHORT_OFFICE = {"City Council": "Council", "City Clerk": "Clerk"}
SOURCE_NOTE = (
    "Source: San Diego County Registrar of Voters official results. Single-seat races with two or "
    "more candidates;\nexcludes unopposed races and the at-large vote-for-two council races "
    "(2012, 2014, 2016)."
)


# ----------------------------------------------------------------------------- loading
def load(path):
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    for col in ("votes", "seats_up", "num_candidates", "total_votes_in_race"):
        df[col] = df[col].astype(int)
    df["ballots_cast"] = pd.to_numeric(
        df["ballots_cast"].replace("", pd.NA), errors="coerce"
    )
    df["year"] = df["election_date"].str[:4].astype(int)
    return df


def race_label(year, office, district):
    return f"{year} {SHORT_OFFICE.get(office, office)}" + (
        f" D{district}" if district else ""
    )


def build_races(df):
    """One row per analyzable race; also returns the labels of excluded races."""
    rows = []
    excluded = {"vote-for-N": [], "unopposed": []}
    for (date, office, district), g in df.groupby(
        ["election_date", "office", "district"], sort=True
    ):
        label = race_label(int(date[:4]), office, district)
        seats, n = int(g["seats_up"].iloc[0]), int(g["num_candidates"].iloc[0])
        if seats != 1:
            excluded["vote-for-N"].append(label)
            continue
        if n < 2:
            excluded["unopposed"].append(label)
            continue
        named = g[g["is_write_in"] != "yes"].sort_values("votes", ascending=False)
        winner = named[named["is_winner"] == "yes"].iloc[0]
        runner = named[named["candidate_name"] != winner["candidate_name"]].iloc[0]
        total = int(g["total_votes_in_race"].iloc[0])
        named_sum = int(named["votes"].sum())
        ballots = g["ballots_cast"].iloc[0]
        share = winner["votes"] / total * 100
        rows.append(
            {
                "year": int(date[:4]),
                "election_date": date,
                "office": office,
                "district": district,
                "label": label,
                "race_type": "district council"
                if g["geography"].iloc[0] == "district"
                else "citywide office",
                "candidates": n,
                "winner": winner["candidate_name"],
                "winner_votes": int(winner["votes"]),
                "runner_up": runner["candidate_name"],
                "runner_up_votes": int(runner["votes"]),
                "total_votes": total,
                "share_votes": share,
                "runner_up_share": runner["votes"] / total * 100,
                "margin_pts": share - runner["votes"] / total * 100,
                "under_50": share < 50,
                "share_named_only": winner["votes"] / named_sum * 100,
                "ballots_cast": None if pd.isna(ballots) else int(ballots),
                "share_ballots": None
                if pd.isna(ballots)
                else winner["votes"] / ballots * 100,
            }
        )
    return pd.DataFrame(rows), excluded


# ----------------------------------------------------------------------------- tables
def count_row(sub, col="share_votes"):
    n = len(sub)
    under = int((sub[col] < 50).sum())
    return {
        "races": n,
        "under_50": under,
        "pct_under_50": round(under / n * 100, 1) if n else None,
    }


def table_by(races, by, order=None):
    out = []
    for key, sub in races.groupby(by, sort=False):
        out.append(
            {
                "group": key,
                **count_row(sub),
                "median_share": round(sub["share_votes"].median(), 1),
                "lowest_share": round(sub["share_votes"].min(), 1),
                "highest_share": round(sub["share_votes"].max(), 1),
                "mean_candidates": round(sub["candidates"].mean(), 1),
            }
        )
    t = pd.DataFrame(out)
    if order:
        t = t.set_index("group").reindex(order).dropna(how="all").reset_index()
    return t


def field_size_bucket(n):
    return (
        "2 candidates"
        if n == 2
        else ("3 to 4 candidates" if n <= 4 else "5 or more candidates")
    )


def robustness(races):
    rows = []

    def add(name, sub, col="share_votes", note=""):
        rows.append({"scenario": name, **count_row(sub, col), "note": note})

    add("Baseline: winner's share of votes in the race", races)
    add(
        "Named candidates only (write-ins removed from denominator)",
        races,
        "share_named_only",
        "Write-ins are 0.1% to 0.7% of votes where itemized or implied.",
    )
    has_ballots = races[races["share_ballots"].notna()]
    add(
        "Share of ballots cast (races with ballots cast on file)",
        has_ballots,
        "share_ballots",
        "Counts ballots with no vote in the race as non-support; unavailable for 2012 and 2014.",
    )
    add("Excluding mayor's races", races[races["office"] != "Mayor"])
    add("District council races only", races[races["race_type"] == "district council"])
    add("Citywide offices only", races[races["race_type"] == "citywide office"])
    add("2018 onward (district era)", races[races["year"] >= 2018])
    add("Before 2018", races[races["year"] < 2018])
    for yr in sorted(races["year"].unique()):
        add(f"Dropping {yr}", races[races["year"] != yr])
    return pd.DataFrame(rows)


def make_claims(races, excluded):
    claims = []

    def add(cid, text, value, sub):
        claims.append(
            {
                "id": cid,
                "claim": text,
                "value": value,
                "races": " | ".join(sub["label"]),
            }
        )

    y0, y1 = int(races["year"].min()), int(races["year"].max())
    n = len(races)
    under = races[races["under_50"]]
    add(
        "C1",
        f"{len(under)} of {n} contested single-seat city races from {y0} to {y1} were won with under 50% "
        "of the votes in the race",
        f"{len(under)}/{n}",
        under,
    )
    for cid, kind in (("C2a", "district council"), ("C2b", "citywide office")):
        sub = races[races["race_type"] == kind]
        u = sub[sub["under_50"]]
        add(
            cid,
            f"{kind.capitalize()} races: {len(u)} of {len(sub)} won with under 50%",
            f"{len(u)}/{len(sub)}",
            u,
        )
    big = races[races["candidates"] >= 3]
    big_under = big[big["under_50"]]
    add(
        "C3",
        f"Races with three or more candidates: {len(big_under)} of {len(big)} won with under 50%",
        f"{len(big_under)}/{len(big)}",
        big_under,
    )
    exceptions = big[~big["under_50"]]
    ex_text = "; ".join(
        f"{r.label} ({r.winner}, {r.share_votes:.1f}%, {r.candidates} candidates)"
        for r in exceptions.itertuples()
    )
    add(
        "C4",
        f"Races with three or more candidates won with a majority: {ex_text or 'none'}",
        str(len(exceptions)),
        exceptions,
    )
    two = races[races["candidates"] == 2]
    two_major = two[~two["under_50"]]
    add(
        "C5",
        f"Two-candidate races: {len(two_major)} of {len(two)} won with a majority",
        f"{len(two_major)}/{len(two)}",
        two,
    )
    low = races.nsmallest(1, "share_votes")
    r = low.iloc[0]
    add(
        "C6",
        f"Lowest winning share: {r['label']}, {r['winner']} with {r['share_votes']:.1f}% "
        f"in a {r['candidates']}-candidate field",
        f"{r['share_votes']:.1f}%",
        low,
    )
    close = races.nsmallest(1, "margin_pts")
    r = close.iloc[0]
    add(
        "C7",
        f"Narrowest margin: {r['label']}, {r['winner']} over {r['runner_up']} by "
        f"{r['margin_pts']:.1f} points ({r['winner_votes'] - r['runner_up_votes']} votes)",
        f"{r['margin_pts']:.1f} pts",
        close,
    )
    add(
        "C8",
        f"Median winning share across all {n} races: {races['share_votes'].median():.1f}%",
        f"{races['share_votes'].median():.1f}%",
        races,
    )
    add(
        "C9",
        f"Excluded from the analysis: {len(excluded['vote-for-N'])} vote-for-N races "
        f"({', '.join(excluded['vote-for-N'])}) and {len(excluded['unopposed'])} unopposed races "
        f"({', '.join(excluded['unopposed'])})",
        f"{len(excluded['vote-for-N'])}+{len(excluded['unopposed'])}",
        races.iloc[0:0],
    )
    return pd.DataFrame(claims)


# ----------------------------------------------------------------------------- charts
def chart_winning_shares(races, out_base):
    data = races.sort_values("share_votes").reset_index(drop=True)
    fig, ax = plt.subplots(figsize=(9.5, 7.8))
    ypos = range(len(data))
    ax.barh(
        ypos,
        data["share_votes"],
        color=[TYPE_COLORS[t] for t in data["race_type"]],
        height=0.72,
    )
    ax.set_yticks(list(ypos))
    ax.set_yticklabels(data["label"], fontsize=9)
    ax.invert_yaxis()
    for y, r in zip(ypos, data.itertuples(), strict=True):
        ax.text(
            1.0,
            y,
            f"{r.share_votes:.1f}%",
            va="center",
            ha="left",
            color=LABEL_COLORS[r.race_type],
            fontsize=9,
            fontweight="bold",
        )
        ax.text(
            98,
            y,
            f"{r.candidates} candidates",
            va="center",
            ha="right",
            fontsize=9,
            color="#333333",
        )
    ax.text(
        98,
        -1.0,
        "Field size",
        ha="right",
        va="center",
        fontsize=8.5,
        color="#333333",
        fontweight="bold",
    )
    ax.axvline(50, color="black", linestyle="--", linewidth=1.1, zorder=4)
    ax.text(50.8, -1.0, "50%", fontsize=9, va="center", fontweight="bold")
    ax.set_xlim(0, 100)
    ax.set_xticks([0, 10, 20, 30, 40, 50, 60, 70])
    ax.set_xlabel("Winner's share of votes cast in the race (%)", x=0.35)
    ax.spines[["top", "right"]].set_visible(False)
    fig.suptitle(
        "Most contested Oceanside city races were won without a majority",
        x=0.02,
        ha="left",
        fontsize=13,
        fontweight="bold",
    )
    y0, y1 = int(races["year"].min()), int(races["year"].max())
    fig.text(
        0.02,
        0.925,
        f"Winning share in each contested single-seat race, {y0} to {y1}, lowest to highest",
        fontsize=10,
    )
    fig.legend(
        handles=[Patch(color=c, label=t.capitalize()) for t, c in TYPE_COLORS.items()],
        loc="upper left",
        bbox_to_anchor=(0.14, 0.915),
        ncol=2,
        frameon=False,
        fontsize=9,
    )
    fig.text(0.02, 0.005, SOURCE_NOTE, fontsize=7.5, color="#444444", va="bottom")
    fig.subplots_adjust(left=0.17, right=0.97, top=0.85, bottom=0.12)
    save(fig, out_base)


def chart_share_vs_candidates(races, out_base):
    fig, ax = plt.subplots(figsize=(8.5, 6))
    for kind, sub in races.groupby("race_type"):
        ax.scatter(
            sub["candidates"],
            sub["share_votes"],
            s=70,
            color=TYPE_COLORS[kind],
            marker=TYPE_MARKERS[kind],
            edgecolor="white",
            linewidth=0.8,
            zorder=3,
        )
    ax.axhline(50, color="black", linestyle="--", linewidth=1.1)
    ax.text(ax.get_xlim()[1], 50.8, "50%", ha="right", fontsize=9)
    notable = races[
        (races["share_votes"] < 32)
        | ((races["candidates"] >= 3) & (~races["under_50"]))
    ]
    right_edge = races["candidates"].max()
    for r in notable.itertuples():
        near_edge = r.candidates >= right_edge - 1
        ax.annotate(
            f"{r.label} ({r.winner.split()[-1]})",
            (r.candidates, r.share_votes),
            textcoords="offset points",
            xytext=(-8, 7) if near_edge else (8, 5),
            ha="right" if near_edge else "left",
            fontsize=8,
        )
    ax.set_xticks(range(2, int(races["candidates"].max()) + 1))
    ax.set_xlabel("Number of candidates in the race")
    ax.set_ylabel("Winner's share of votes cast in the race (%)")
    ax.set_ylim(20, 75)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(
        handles=[
            Line2D(
                [0],
                [0],
                marker=TYPE_MARKERS[t],
                color="w",
                markerfacecolor=c,
                markersize=9,
                label=t.capitalize(),
            )
            for t, c in TYPE_COLORS.items()
        ],
        loc="upper right",
        frameon=False,
    )
    fig.suptitle(
        "Crowded fields usually meant winners below 50%",
        x=0.02,
        ha="left",
        fontsize=13,
        fontweight="bold",
    )
    fig.text(0.02, 0.005, SOURCE_NOTE, fontsize=7.5, color="#444444", va="bottom")
    fig.subplots_adjust(left=0.1, right=0.97, top=0.92, bottom=0.17)
    save(fig, out_base)


def save(fig, out_base):
    fig.savefig(out_base + ".png", dpi=200, metadata={"Software": None})
    fig.savefig(out_base + ".svg", metadata={"Date": None})
    plt.close(fig)


# ----------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="Analyze the Oceanside elections dataset.")
    ap.add_argument("--data", default="data/oceanside_races.csv")
    ap.add_argument("--out", default="results")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)

    df = load(a.data)
    races, excluded = build_races(df)

    def path(name):
        return os.path.join(a.out, name)

    races.round(3).to_csv(path("races.csv"), index=False)
    races.sort_values("share_votes")[
        ["label", "race_type", "winner", "candidates", "share_votes", "margin_pts"]
    ].round(3).to_csv(path("ranked.csv"), index=False)
    by_type = table_by(races, "race_type")
    by_type.to_csv(path("by_type.csv"), index=False)
    races = races.assign(field_size=races["candidates"].map(field_size_bucket))
    by_field = table_by(
        races,
        "field_size",
        ["2 candidates", "3 to 4 candidates", "5 or more candidates"],
    )
    by_field.to_csv(path("by_field_size.csv"), index=False)
    by_year = table_by(races.sort_values("year"), "year")
    by_year.to_csv(path("by_year.csv"), index=False)
    near = races[(races["share_votes"] - 50).abs() <= 5].sort_values("share_votes")
    near[["label", "winner", "candidates", "share_votes", "margin_pts"]].round(
        3
    ).to_csv(path("near_threshold.csv"), index=False)
    robust = robustness(races)
    robust.to_csv(path("robustness.csv"), index=False)
    claims = make_claims(races, excluded)
    claims.to_csv(path("claims_ledger.csv"), index=False)

    chart_winning_shares(races, path("chart_winning_shares"))
    chart_share_vs_candidates(races, path("chart_share_vs_candidates"))

    lines = ["NUMBERS FOR THE DRAFT (each is traceable in claims_ledger.csv)", ""]
    lines += [f"  {r.id}: {r.claim}" for r in claims.itertuples()]
    lines += [
        "",
        "BY RACE TYPE",
        by_type.to_string(index=False),
        "",
        "BY FIELD SIZE",
        by_field.to_string(index=False),
        "",
        "BY YEAR",
        by_year.to_string(index=False),
        "",
        "WITHIN 5 POINTS OF 50%",
        near[["label", "winner", "candidates", "share_votes"]]
        .round(2)
        .to_string(index=False),
        "",
        "ROBUSTNESS (does the headline survive other reasonable choices?)",
        robust[["scenario", "races", "under_50", "pct_under_50"]].to_string(
            index=False
        ),
        "",
        "RANKED, LOWEST WINNING SHARE FIRST",
        races.sort_values("share_votes")[
            ["label", "winner", "candidates", "share_votes"]
        ]
        .round(2)
        .to_string(index=False),
    ]
    text = "\n".join(lines)
    with open(path("summary.txt"), "w", encoding="utf-8") as fh:
        fh.write(text + "\n")
    print(text)
    print(f"\nWrote tables and charts to {a.out}")


if __name__ == "__main__":
    main()
