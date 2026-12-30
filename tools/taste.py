"""Taste markers: the per-book input of the no-agent estimate.

A book's markers say what in it moves the reader's score (book-markers.json holds the
vocabulary and each marker's prior effect, mostly 0). Screening sets them once per book; after that
the estimate is arithmetic: baseline plus each marker's effect, with the effects fitted
from the reader's reviews and pulled toward their priors. estimate.js does the same sum on
the page; `scores` prints it here.

    python tools/taste.py status
    python tools/taste.py batches <outdir> [--size 120] [--read] [--redo] [--thin]
        -> one agent per batch file, following tools/taste-prompt.md
    python tools/taste.py merge <files...>
    python tools/taste.py ticks <outdir>
        -> read books with the reader's notes, for the ticks step of tools/taste-prompt.md
    python tools/taste.py merge-ticks <files...>
    python tools/taste.py fit
    python tools/taste.py scores [--genre sf] [--form novel] [--audience adult] [--route cz|eloan]
                                 [--min 65] [--limit 20] [--blocked] [--json]
"""
import argparse
import hashlib
import io
import json
import math
import sys

import numpy as np

import readlog
import similarity

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except AttributeError:
        pass

MARKERS, TASTE = "book-markers.json", "book-taste.jsonl"
DEFAULT_SHAPE = [0.33, 0.67, 1.0]
# Must match TASTE_LAM, TASTE_LAM_TAGS, TASTE_RELAX, TASTE_MIN_EVIDENCE and TASTE_MIN_RATED in estimate.js.
LAM, LAM_TAGS, RELAX, MIN_EVIDENCE, MIN_RATED = 10, 12.5, 1, 2, 5


def vocabulary():
    markers = {m["id"]: m for m in json.load(io.open(MARKERS, encoding="utf-8"))["markers"]}
    digest = hashlib.sha256(" ".join(sorted(markers)).encode()).hexdigest()[:12]
    return markers, digest


def load_taste():
    try:
        lines = io.open(TASTE, encoding="utf-8").read().splitlines()
    except FileNotFoundError:
        return {}
    return {t["id"]: t for t in map(json.loads, lines[1:]) if t.get("id")}


def save_taste(taste):
    head = {
        "_readme": "Taste markers per shelf book: marker id -> strength (1 minor, 2 clear, 3 central), "
                   "in the vocabulary of book-markers.json. Written by tools/taste.py merge from agent "
                   "output following tools/taste-prompt.md. Ids as in book-profiles.jsonl.",
        "schema": 1,
        "_vd": "Digest of the marker ids when the book was marked; an older vd still counts, but "
               "`status` reports it because the book never had the chance to use a marker added since.",
    }
    with io.open(TASTE, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(head, ensure_ascii=False) + "\n")
        for k in sorted(taste):
            f.write(json.dumps(taste[k], ensure_ascii=False) + "\n")


def load_reviews():
    return {"reviews": readlog.on_shelf(readlog.doc()["reviews"])}


def status(a):
    _, vd = vocabulary()
    items, taste = similarity.shelf(), load_taste()
    have = [i for i in items if i["id"] in taste]
    old = sum(1 for i in have if taste[i["id"]].get("vd") != vd)
    reads = [i for i in items if i["id"].startswith("r:")]
    ticked = load_reviews()["reviews"]
    print(f"{len(have)} of {len(items)} shelf books marked; {old} on an older vocabulary; "
          f"{sum(1 for i in reads if i['id'] in ticked)} of {len(reads)} read books ticked")


def batches(a):
    taste = load_taste()
    thin = {i for i, t in taste.items() if a.thin and i.startswith("c:") and sum(t["m"].values()) < MIN_EVIDENCE}
    todo = [i for i in similarity.shelf()
            if (a.redo or i["id"] not in taste or i["id"] in thin) and (not a.read or i["id"].startswith("r:"))]
    for n in range(0, len(todo), a.size):
        path = f"{a.outdir}/taste_{n // a.size:03d}.jsonl"
        with io.open(path, "w", encoding="utf-8", newline="\n") as f:
            for i in todo[n:n + a.size]:
                # A read book is marked blind, as a candidate would be: its notes are the reader's
                # verdict, and marking from them would make the fit look better than it can be.
                line = {k: v for k, v in i.items() if v and not (k == "notes" and i["id"].startswith("r:"))}
                f.write(json.dumps(line, ensure_ascii=False) + "\n")
        print(path, min(a.size, len(todo) - n))
    print(f"{len(todo)} books to mark")


def _check_markers(got, markers, where, bad):
    out = {}
    for t, s in (got or {}).items():
        if t not in markers:
            bad.append(f"{where}: unknown marker {t}")
        elif s not in (1, 2, 3):
            bad.append(f"{where}: {t} strength {s!r}")
        else:
            out[t] = s
    return out


def merge(a):
    markers, vd = vocabulary()
    ids = {i["id"] for i in similarity.shelf()}
    taste = load_taste()
    ok, bad = 0, []
    for path in a.files:
        for line in io.open(path, encoding="utf-8"):
            if not line.strip():
                continue
            d = json.loads(line)
            k = d.get("id")
            if k not in ids:
                bad.append(f"{k}: not on the shelf")
                continue
            taste[k] = {"id": k, "m": dict(sorted(_check_markers(d.get("m"), markers, k, bad).items())), "vd": vd}
            ok += 1
    for k in set(taste) - ids:
        del taste[k]
    save_taste(taste)
    print(f"merged {ok}")
    for b in bad:
        print("  !", b)


def ticks(a):
    taste = load_taste()
    reads = [i for i in similarity.shelf() if i["id"].startswith("r:") and i.get("notes")]
    path = f"{a.outdir}/ticks.jsonl"
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        for i in reads:
            f.write(json.dumps({"id": i["id"], "title": i["title"], "author": i["author"], "notes": i["notes"],
                                "m": taste.get(i["id"], {}).get("m", {})}, ensure_ascii=False) + "\n")
    print(path, len(reads))


def merge_ticks(a):
    markers, _ = vocabulary()
    ids = {i["id"] for i in similarity.shelf() if i["id"].startswith("r:")}
    # As stored, for it is written back.
    doc = readlog.doc()
    ok, bad, changed = 0, [], {}
    for path in a.files:
        for line in io.open(path, encoding="utf-8"):
            if not line.strip():
                continue
            d = json.loads(line)
            k = d.get("id")
            if k not in ids:
                bad.append(f"{k}: not a read book")
                continue
            r = changed[k] = doc["reviews"][k]
            for side in ("helped", "hurt"):
                unknown = [t for t in d.get(side) or [] if t not in markers]
                bad += [f"{k}: unknown marker {t}" for t in unknown]
                r[side] = sorted(t for t in d.get(side) or [] if t in markers)
            r["added"] = dict(sorted(_check_markers(d.get("added"), markers, k, bad).items()))
            ok += 1
    if readlog.SOURCE == "account":
        import account
        bad += [f"{k}: no longer in the account" for k in account.save_ticks(changed)]
    else:
        with io.open(readlog.REVIEWS, "w", encoding="utf-8", newline="\n") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
            f.write("\n")
    print(f"merged ticks for {ok}")
    for b in bad:
        print("  !", b)


def design(markers, profiles, taste, reviews):
    """Scored books as rows: blind markers (what screening sees) and reviewed markers (what training sees).

    Also the ticks on the reader's other books, such as the unfinished ones.
    """
    graded = [m for m in markers.values() if m["kind"] == "graded"]
    tags = sorted({t for p in profiles.values() for t in p["tags"]} - similarity.UNSCORED)
    cols = [m["id"] for m in graded] + ["tag:" + t for t in tags]
    prior = np.array([m["prior"] for m in graded] + [0.0] * len(tags))
    is_tag = np.array([False] * len(graded) + [True] * len(tags))
    shape = {m["id"]: m.get("shape", DEFAULT_SHAPE) for m in graded}

    def row(m, tagw):
        x = np.zeros(len(cols))
        for i, mid in enumerate(cols[:len(graded)]):
            if m.get(mid):
                x[i] = shape[mid][m[mid] - 1]
        for j, t in enumerate(tags):
            x[len(graded) + j] = tagw.get(t, 0) / 3
        return x

    def ticked(rv):
        return {side: {cols.index(t) for t in rv.get(side, []) if t in cols} for side in ("helped", "hurt")}

    scored = [(r["id"], r["score"]) for r in similarity.readlog.rows()]
    rows = []
    for k, y in scored:
        rv = reviews.get(k, {})
        if y is None or (k not in taste and not rv.get("added")):
            continue
        blind = taste.get(k, {}).get("m", {})
        seen = {**blind, **{t: max(s, blind.get(t, 0)) for t, s in (rv.get("added") or {}).items()}}
        seen = {t: s for t, s in seen.items() if t not in (rv.get("removed") or [])}
        if any(markers[t]["kind"] == "veto" for t in seen):
            continue
        tagw = profiles.get(k, {}).get("tags", {})
        rows.append({"id": k, "y": float(y), "blind": row(blind, tagw), "seen": row(seen, tagw), **ticked(rv)})
    fitted = {r["id"] for r in rows}
    others = [ticked(rv) for k, rv in reviews.items() if k not in fitted and not rv.get("withdrawn")]
    return cols, prior, is_tag, rows, others


def solve(rows, others, prior, lam, relax):
    """Ridge toward the priors.

    A marker the reader has ticked on n books is pulled toward its prior 1 + relax*n times
    more weakly: he has said it matters, so his scores may move it further. One only ever ticked
    as hurting never adds points, and one only ever ticked as helping never takes any; for this
    the ticks on the books outside the fit (others) count too.
    """
    X = np.array([r["seen"] for r in rows])
    y = np.array([r["y"] for r in rows])
    A = np.c_[np.ones(len(y)), X]
    n, up, down = np.zeros((3, len(lam)))
    for r in rows:
        for c in r["helped"] | r["hurt"]:
            n[c] += 1
    for r in rows + others:
        up[list(r["helped"])] = down[list(r["hurt"])] = 1
    side = np.r_[0.0, up - down]
    pinned = np.zeros(len(side), bool)
    while True:
        pull = np.where(pinned, 1e9, np.r_[0.0, lam / (1 + relax * n)])
        theta = np.linalg.solve(A.T @ A + np.diag(pull), A.T @ y + np.where(pinned, 0.0, pull * np.r_[0.0, prior]))
        wrong = (side * theta < 0) & ~pinned
        if not wrong.any():
            return theta
        pinned |= wrong


def fit(a):
    markers, _ = vocabulary()
    profiles = similarity.load_profiles()
    cols, prior, is_tag, rows, others = design(markers, profiles, load_taste(), load_reviews()["reviews"])
    y = np.array([r["y"] for r in rows])
    print(f"{len(rows)} scored read books with markers (vetoed ones left out); "
          f"guess-the-mean {np.mean(np.abs(y - y.mean())):.1f}")

    def loo(lam, relax):
        err = []
        for i, r in enumerate(rows):
            theta = solve([t for j, t in enumerate(rows) if j != i], others, prior, lam, relax)
            err.append(abs(theta[0] + r["blind"] @ theta[1:] - r["y"]))
        return float(np.mean(err))

    lam_of = lambda lt, lg: np.where(is_tag, lg, lt)
    theta0 = solve(rows, others, prior, lam_of(1e9, 1e9), 0)
    print(f"priors only, baseline fitted: {np.mean(np.abs(theta0[0] + np.array([r['blind'] for r in rows]) @ prior - y)):.1f}")
    best = None
    for lt in a.lam_taste:
        for lg in a.lam_tags:
            for relax in a.relax:
                e = loo(lam_of(lt, lg), relax)
                if best is None or e < best[0]:
                    best = (e, lt, lg, relax)
                print(f"lam_taste={lt:<4} lam_tags={lg:<4} relax={relax:<3} LOO {e:.1f}")
    e, lt, lg, relax = best
    theta = solve(rows, others, prior, lam_of(lt, lg), relax)
    print(f"\nbest LOO {e:.1f} at lam_taste={lt} lam_tags={lg} relax={relax}; baseline {theta[0]:.1f}")
    moved = sorted(((theta[i + 1] - prior[i], cols[i], prior[i], theta[i + 1]) for i in range(len(cols)) if not is_tag[i]),
                   key=lambda x: -abs(x[0]))
    for d, c, p, w in moved[:15]:
        print(f"  {c:28} prior {p:+6.1f} -> {w:+6.1f}")


def predictor():
    """A function (markers, profile tags) -> {"score", "veto", "parts"}, the page's tasteEstimate()."""
    markers, _ = vocabulary()
    cols, prior, is_tag, rows, others = design(markers, similarity.load_profiles(), load_taste(), load_reviews()["reviews"])
    theta = solve(rows, others, prior, np.where(is_tag, LAM_TAGS, LAM), RELAX) if rows else np.zeros(len(cols) + 1)
    weight = dict(zip(cols, theta[1:]))

    def predict(m, tags):
        veto = next((t for t in m if markers[t]["kind"] == "veto"), None)
        if veto or len(rows) < MIN_RATED or sum(m.values()) < MIN_EVIDENCE:
            return {"score": None, "veto": veto, "parts": []}
        parts = [(t, weight[t] * markers[t].get("shape", DEFAULT_SHAPE)[s - 1]) for t, s in m.items() if t in weight]
        raw = theta[0] + sum(p for _, p in parts) + sum(weight.get("tag:" + t, 0) * w / 3 for t, w in tags.items())
        return {"score": max(0, min(100, math.floor(raw + 0.5))), "veto": None,
                "parts": sorted(((t, round(p, 1)) for t, p in parts if abs(p) >= 0.5), key=lambda x: -abs(x[1]))}

    return predict


def shelf_scores():
    """{cache key: prediction} for every shelf book."""
    predict, taste, profiles = predictor(), load_taste(), similarity.load_profiles()
    return {b["key"]: predict(taste.get("c:" + b["key"], {}).get("m", {}), profiles.get("c:" + b["key"], {}).get("tags", {}))
            for b in similarity.cache_books()}


def shelf_rows():
    """Every shelf book as {"key", "score", "blocked", "why"}, for the tools that write card texts."""
    pred, books = shelf_scores(), similarity.cache_books()
    known = similarity.notes(books)
    return [{"key": b["key"], "score": pred[b["key"]]["score"], "blocked": pred[b["key"]]["veto"],
             "why": known.get(b["key"], "")} for b in books]


def scores(a):
    pred = shelf_scores()
    reviewed = {r["key"] for r in similarity.readlog.rows(kind="c")}
    rows = []
    for b in similarity.cache_books():
        p, route = pred[b["key"]], b.get("cz", {}).get("state")
        if (b["key"] in reviewed or any(v and b.get(f) != v for f, v in
                                        (("genre", a.genre), ("form", a.form), ("audience", a.audience)))
                or (a.route and route != {"cz": "verified", "eloan": "eloan"}[a.route])):
            continue
        if bool(p["veto"]) != a.blocked or (not a.blocked and (p["score"] is None or p["score"] < a.min)):
            continue
        rows.append((b, p, route))
    rows.sort(key=lambda x: -(x[1]["score"] or 0))
    for b, p, route in rows[:a.limit]:
        if a.json:
            print(json.dumps({"key": b["key"], "title": b.get("czTitle") or b.get("title"), "author": b.get("author"),
                              "series": b.get("series"), "route": route, **p}, ensure_ascii=False))
        else:
            print(f"{p['veto'] or p['score']} {b['key']} | {b.get('czTitle') or b.get('title')} | {b.get('author')} | {route} | "
                  + ", ".join(f"{t} {x:+.0f}" for t, x in p["parts"][:5]))
    print(f"{len(rows)} books", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    s = sub.add_parser("batches")
    s.add_argument("outdir"), s.add_argument("--size", type=int, default=120)
    s.add_argument("--read", action="store_true"), s.add_argument("--redo", action="store_true")
    s.add_argument("--thin", action="store_true", help="also the shelf books with too few markers for a score")
    s = sub.add_parser("merge")
    s.add_argument("files", nargs="+")
    s = sub.add_parser("ticks")
    s.add_argument("outdir")
    s = sub.add_parser("merge-ticks")
    s.add_argument("files", nargs="+")
    s = sub.add_parser("fit")
    s.add_argument("--lam-taste", type=float, nargs="+", default=[2, 5, 10])
    s.add_argument("--lam-tags", type=float, nargs="+", default=[LAM_TAGS])
    s.add_argument("--relax", type=float, nargs="+", default=[0, 1, 3])
    s = sub.add_parser("scores")
    s.add_argument("--genre"), s.add_argument("--form"), s.add_argument("--audience")
    s.add_argument("--route", choices=["cz", "eloan"]), s.add_argument("--min", type=int, default=0)
    s.add_argument("--limit", type=int), s.add_argument("--blocked", action="store_true"), s.add_argument("--json", action="store_true")
    a = ap.parse_args()
    {"status": status, "batches": batches, "merge": merge, "ticks": ticks,
     "merge-ticks": merge_ticks, "fit": fit, "scores": scores}[a.cmd](a)


if __name__ == "__main__":
    main()
