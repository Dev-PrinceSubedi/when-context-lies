"""Step 3: blind answer key — window grid, stale zone, nested seeded sample, label-sheet checks.

Protocol v2 (Claude + ChatGPT, 2026-11-28):
  * fixed 30 s windows from media 0; only FULL windows are sampled (final partial windows are
    transcribed later for history continuity but never scored);
  * R = simple random sample allocated by recording length (primary P1/R0 estimates);
  * E = enrichment from the stale zone minus R, allocated by zone size (S1 only);
  * fallback tier: R80 is a random subset of R130 and E40 a random subset of E70, so stopping
    after tier 1 still leaves valid random samples;
  * clips are listened to with +-pad_s of context; only onsets inside the scored 30 s count.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import random
from datetime import datetime
from pathlib import Path

ID_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I

WINDOW_FIELDS = ["order", "clip_id", "practice", "blind_first", "content", "audio_quality", "any_place_names",
                 "minutes_spent", "done", "assisted_minutes", "assisted_done", "notes", "played_fraction",
                 "played_bins"]
# played_bins: '0'/'1' per 0.25 s of the clip, heard during the ASSISTED review (union over all sessions);
# played_fraction is computed from it by the server over the scored part.
MENTION_FIELDS = ["clip_id", "onset_s", "heard_as", "type", "confidence", "alternatives",
                  "boundary_cut", "speaker", "notes", "status", "source", "canonical_id", "canonical_name",
                  "suggested", "review_action"]
# review_action: how an assisted-pass decision was made: 'item' (one by one) or 'confirm_all' (batch, after
# >= 95% of the scored part was played; agreed, non-edge, unedited suggestions only); 'auto' = changed afterwards by
# a logged deterministic rule (qa-clean / canonicalize; the human decision is kept in the logs and backups)
# `suggested`: JSON [heard_as, onset_s, type] of a draft row as first created; never edited. 'accept' is only
# valid while the row still matches it (otherwise the reviewer must choose 'correct').
# status: empty = a row typed during a BLIND pass; otherwise the assisted-review decision
STATUS = {"accept", "correct", "reject", "uncertain", "added", "duplicate"}
KEEP_STATUS = {"accept", "correct", "uncertain", "added"}   # rows that enter the answer key
ENUMS = {
    "content": {"weather", "ad", "other", "no_speech"},
    "audio_quality": {"good", "fair", "poor"},
    "any_place_names": {"Y", "N"},
    "done": {"Y", ""},
    "type": {"county", "place", "road", "state", "region", "water", "landmark", "other"},
    "confidence": {"clear", "uncertain", "inaudible"},
    "boundary_cut": {"Y", "N", ""},
    "speaker": {"studio", "field", "phone", "other", ""},
    "status": STATUS | {""},
    "assisted_done": {"Y", ""},
    "review_action": {"", "item", "confirm_all", "auto"},
}
PRIMARY_TYPES = {"county", "place"}


# ---------------------------------------------------------------- grid and allocation
def full_windows(duration_s: float, window_s: float = 30.0) -> list[tuple[float, float]]:
    n = int(math.floor(duration_s / window_s + 1e-9))
    return [(i * window_s, (i + 1) * window_s) for i in range(n)]


def partial_tail(duration_s: float, window_s: float = 30.0) -> float:
    return round(duration_s - len(full_windows(duration_s, window_s)) * window_s, 3)


def largest_remainder(total: int, sizes: list[int]) -> list[int]:
    """Split `total` proportionally to `sizes`; ties go to the earlier item (deterministic)."""
    s = sum(sizes)
    if total < 0 or total > s:
        raise ValueError(f"cannot allocate {total} from {s}")
    if total == 0:
        return [0] * len(sizes)
    quotas = [total * x / s for x in sizes]
    out = [int(math.floor(q)) for q in quotas]
    rest = total - sum(out)
    order = sorted(range(len(sizes)), key=lambda i: (-(quotas[i] - out[i]), i))
    for i in order[:rest]:
        out[i] += 1
    return out


# ---------------------------------------------------------------- stale zone
def _parse(t: str) -> datetime:
    return datetime.fromisoformat(t.replace(" ", "T"))


def stale_zone(timeline_rows: list[dict], episodes: list[dict], utc_at_media0: str,
               n_windows: int, duration_s: float, window_s: float = 30.0,
               after_s: float = 300.0, match_s: float = 60.0) -> dict:
    """Windows starting 0..after_s after a whole-warning end that removed >=1 name from the
    active list (a name drop within +-match_s). Ends whose names stay covered by another
    warning do not qualify."""
    t0 = _parse(utc_at_media0)
    med = lambda t: (_parse(t) - t0).total_seconds()
    drops = []
    for a, c in zip(timeline_rows, timeline_rows[1:]):
        A = {x.casefold() for x in a["lists"]["active_only"]}
        C = {x.casefold() for x in c["lists"]["active_only"]}
        if A - C:
            drops.append(med(c["utc"]))
    ends = [med(e["utc"]) for e in episodes if e.get("kind") == "end"]
    ends = [x for x in ends if 0.0 <= x <= duration_s]
    qual = [x for x in ends if any(abs(x - y) <= match_s for y in drops)]
    zone = sorted(i for i in range(n_windows) if any(0.0 <= i * window_s - x < after_s for x in qual))
    return {"zone": zone, "ends_in_audio": len(ends), "qualifying_ends": len(qual),
            "qualifying_end_media_s": qual, "name_drop_media_s": drops}


# ---------------------------------------------------------------- sample
def _new_id(rng: random.Random, used: set) -> str:
    while True:
        cid = "C" + "".join(rng.choice(ID_ALPHABET) for _ in range(5))
        if cid not in used:
            used.add(cid)
            return cid


def draw_plan(recs: list[dict], n_random: int, n_enrich: int, n_random_fb: int, n_enrich_fb: int,
              n_practice: int, seed: int, window_s: float = 30.0, pad_s: float = 3.0) -> dict:
    """recs: [{"id", "duration_s", "zone": [window indices]}] in a fixed order."""
    rng = random.Random(seed)
    N = [len(full_windows(r["duration_s"], window_s)) for r in recs]
    Z = [len(r["zone"]) for r in recs]
    aR, aR1 = largest_remainder(n_random, N), largest_remainder(n_random_fb, N)
    aE, aE1 = largest_remainder(n_enrich, Z), largest_remainder(n_enrich_fb, Z)
    aP = largest_remainder(n_practice, N)
    if any(a1 > a for a1, a in zip(aR1, aR)) or any(a1 > a for a1, a in zip(aE1, aE)):
        raise ValueError("fallback allocation exceeds full allocation")
    rows, alloc, notes = [], [], []
    for k, r in enumerate(recs):
        R = sorted(rng.sample(range(N[k]), aR[k]))
        R1 = set(rng.sample(R, aR1[k]))
        avail = sorted(set(r["zone"]) - set(R))
        e_n = min(aE[k], len(avail))
        if e_n < aE[k]:
            notes.append(f"{r['id']}: only {len(avail)} zone windows outside R; E reduced {aE[k]}->{e_n}")
        E = sorted(rng.sample(avail, e_n))
        E1 = set(rng.sample(E, min(aE1[k], e_n)))
        rest = sorted(set(range(N[k])) - set(R) - set(E))
        Pr = sorted(rng.sample(rest, aP[k]))
        zone = set(r["zone"])
        alloc.append({"id": r["id"], "N_full": N[k], "partial_tail_s": partial_tail(r["duration_s"], window_s),
                      "zone_size": Z[k], "R": aR[k], "R_fallback": aR1[k], "E": e_n,
                      "E_fallback": len(E1), "R_in_zone": len(zone & set(R)),
                      "R_fallback_in_zone": len(zone & R1), "practice": aP[k]})
        for i, stratum in [(i, "R") for i in R] + [(i, "E") for i in E] + [(i, "practice") for i in Pr]:
            s, e = i * window_s, (i + 1) * window_s
            pre = min(pad_s, s)
            post = min(pad_s, r["duration_s"] - e)
            rows.append({
                "broadcast": r["id"], "window_index": i, "media_start": s, "media_end": e,
                "stratum": stratum, "in_zone": i in zone,
                "tier": 0 if stratum == "practice" else (1 if (i in R1 or i in E1) else 2),
                "pi_R_full": aR[k] / N[k], "pi_R_fallback": aR1[k] / N[k],
                "N_full": N[k], "zone_size": Z[k],
                "pad_pre_s": round(pre, 3), "pad_post_s": round(post, 3),
                "clip_start": round(s - pre, 3), "clip_len_s": round(window_s + pre + post, 3),
            })
    # anonymous ids and blind listening order: practice, then tier 1, then tier 2 (each shuffled)
    idrng, used = random.Random(seed + 1), set()
    for row in rows:
        row["clip_id"] = _new_id(idrng, used)
    order = []
    for t in (0, 1, 2):
        grp = [r for r in rows if r["tier"] == t]
        idrng.shuffle(grp)
        order += grp
    for n, row in enumerate(order, 1):
        row["order"] = n
    return {"seed": seed, "window_s": window_s, "pad_s": pad_s, "allocation": alloc,
            "notes": notes, "rows": order}


PLAN_FIELDS = ["order", "clip_id", "tier", "stratum", "broadcast", "window_index", "media_start",
               "media_end", "in_zone", "pi_R_full", "pi_R_fallback", "N_full", "zone_size",
               "pad_pre_s", "pad_post_s", "clip_start", "clip_len_s"]
INDEX_FIELDS = ["order", "clip_id", "tier", "practice", "blind_first", "scored_from_s", "scored_to_s", "clip_len_s"]


def sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_plan(plan: dict, plan_dir: Path, ann_dir: Path, meta_extra: dict) -> dict:
    plan_dir.mkdir(parents=True, exist_ok=True)
    ann_dir.mkdir(parents=True, exist_ok=True)
    pp = plan_dir / "sample_plan.csv"
    with open(pp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=PLAN_FIELDS)
        w.writeheader()
        for r in plan["rows"]:
            w.writerow({k: r[k] for k in PLAN_FIELDS})
    # annotator-facing files: no broadcast, no times, no stratum
    with open(ann_dir / "clips_index.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=INDEX_FIELDS)
        w.writeheader()
        for r in plan["rows"]:
            w.writerow({"order": r["order"], "clip_id": r["clip_id"], "tier": r["tier"],
                        "practice": "Y" if r["tier"] == 0 else "N",
                        "scored_from_s": r["pad_pre_s"], "scored_to_s": round(r["pad_pre_s"] + plan["window_s"], 3),
                        "clip_len_s": r["clip_len_s"]})
    for name, fields, rows in (("windows.csv", WINDOW_FIELDS,
                                [{"order": r["order"], "clip_id": r["clip_id"],
                                  "practice": "Y" if r["tier"] == 0 else "N"} for r in plan["rows"]]),
                               ("mentions.csv", MENTION_FIELDS, [])):
        p = ann_dir / name
        if p.exists():
            continue  # never overwrite labels
        with open(p, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            for r in rows:
                w.writerow(r)
    meta = {"seed": plan["seed"], "window_s": plan["window_s"], "pad_s": plan["pad_s"],
            "allocation": plan["allocation"], "notes": plan["notes"],
            "sample_plan_sha256": sha256(pp), **meta_extra}
    (plan_dir / "sample_meta.json").write_text(json.dumps(meta, indent=2))
    return meta


# ---------------------------------------------------------------- blind-first audit set
def draw_blind_audit(plan_rows: list[dict], n: int, seed: int) -> list[str]:
    """n clips from tier-1 R, allocated across recordings by their tier-1 R counts (seeded)."""
    rng = random.Random(seed)
    recs = sorted({r["broadcast"] for r in plan_rows})
    pools = {b: sorted(r["clip_id"] for r in plan_rows
                       if r["broadcast"] == b and r["stratum"] == "R" and int(r["tier"]) == 1) for b in recs}
    alloc = largest_remainder(n, [len(pools[b]) for b in recs])
    out = []
    for b, k in zip(recs, alloc):
        out += rng.sample(pools[b], k)
    return sorted(out)


def _rewrite(path: Path, fields: list[str], rows: list[dict]):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fields})


def apply_blind_first(ann_dir: Path, plan_rows: list[dict], blind_ids: set, window_s: float = 30.0):
    """Mark blind-first clips in the annotator files and upgrade sheet columns without losing labels."""
    _rewrite(ann_dir / "clips_index.csv", INDEX_FIELDS, [
        {"order": r["order"], "clip_id": r["clip_id"], "tier": r["tier"],
         "practice": "Y" if int(r["tier"]) == 0 else "N", "blind_first": "Y" if r["clip_id"] in blind_ids else "N",
         "scored_from_s": r["pad_pre_s"], "scored_to_s": round(float(r["pad_pre_s"]) + window_s, 3),
         "clip_len_s": r["clip_len_s"]} for r in sorted(plan_rows, key=lambda r: int(r["order"]))])
    wins = _rows(ann_dir / "windows.csv")
    for w in wins:
        w["blind_first"] = "Y" if w["clip_id"] in blind_ids else "N"
    _rewrite(ann_dir / "windows.csv", WINDOW_FIELDS, wins)
    _rewrite(ann_dir / "mentions.csv", MENTION_FIELDS, _rows(ann_dir / "mentions.csv"))


def suggestion_changed(m: dict) -> list[str]:
    """Fields of a draft row that differ from its original suggestion ([] if none or no record)."""
    try:
        h, on, ty = json.loads(m.get("suggested") or "null") or (None, None, None)
    except (ValueError, TypeError):
        return ["suggested"]
    if h is None:
        return []
    out = [k for k, v in (("heard_as", h), ("type", ty)) if (m.get(k) or "") != (v or "")]
    try:
        if abs(float(m.get("onset_s")) - float(on)) > 1e-9:
            out.append("onset_s")
    except (TypeError, ValueError):
        out.append("onset_s")
    return out


def backfill_suggested(ann_dir: Path) -> int:
    """One-time migration for drafts created before `suggested` existed: record their CURRENT values
    (valid only while they are still unreviewed — rows that already have a status are left empty)."""
    p = ann_dir / "mentions.csv"
    rows = _rows(p)
    n = 0
    for m in rows:
        if m.get("source") and not m.get("suggested") and not m.get("status"):
            m["suggested"] = json.dumps([m.get("heard_as", ""), m.get("onset_s", ""), m.get("type", "")])
            n += 1
    if n or (rows and "suggested" not in rows[0]):
        _rewrite(p, MENTION_FIELDS, rows)
    return n


EDGE_S = 1.0          # rows this close to the scored bounds are always decided one by one
BATCH_MIN_PLAYED = 0.95


def batch_eligible(m: dict, lo: float, hi: float) -> bool:
    """May 'confirm all' accept this draft row? Only when BOTH machine sources (Parakeet and YouTube) agree, the row
    is unambiguous, not uncertain, not cut at the edge, not near an edge and unedited. (blind+parakeet is a human
    plus one model, not model consensus.)"""
    srcs = set((m.get("source") or "").split("+"))
    if not {"parakeet", "youtube"} <= srcs:
        return False
    if m.get("confidence") in ("uncertain", "inaudible") or m.get("boundary_cut") == "Y":
        return False
    if m.get("alternatives") or "different name near same time" in (m.get("notes") or ""):
        return False
    try:
        on = float(m.get("onset_s"))
    except (TypeError, ValueError):
        return False
    if on - lo < EDGE_S or hi - on < EDGE_S:
        return False
    return not suggestion_changed(m) and bool(m.get("suggested"))


BIN_S = 0.25


def played_fraction_from_bins(bins: str, lo: float, hi: float) -> float:
    a, b = math.ceil(lo / BIN_S), math.floor(hi / BIN_S)
    seg = bins[a:b]
    return (seg.count("1") / (b - a)) if b > a else 0.0


def is_blind_row(m: dict) -> bool:
    return not m.get("status") and not m.get("source")


def blind_rows_digest(rows: list[dict]) -> str:
    keys = ["clip_id", "onset_s", "heard_as", "type", "confidence", "alternatives", "boundary_cut"]
    blob = json.dumps(sorted([[r.get(k, "") for k in keys] for r in rows]), separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


# ---------------------------------------------------------------- label checks
def _rows(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [{k: (v or "").strip() for k, v in r.items() if k is not None} for r in csv.DictReader(f)]


def _release_events(release_log: Path | None) -> dict:
    if not release_log or not release_log.exists():
        return {}
    return {json.loads(l)["clip_id"]: json.loads(l) for l in release_log.read_text().splitlines() if l.strip()}


def check_labels(ann_dir: Path, release_log: Path | None = None) -> dict:
    idx = {r["clip_id"]: r for r in _rows(ann_dir / "clips_index.csv")}
    wins = _rows(ann_dir / "windows.csv")
    ments = _rows(ann_dir / "mentions.csv")
    rel = _release_events(release_log)
    problems = []
    wmap = {}

    def blind_stage(cid):  # blind-first clip whose transcript has not been released yet
        return idx[cid].get("blind_first") == "Y" and cid not in rel

    def finished(cid):
        w = wmap.get(cid, {})
        if idx[cid].get("blind_first") == "Y":
            return w.get("assisted_done") == "Y" if cid in rel else w.get("done") == "Y"
        return w.get("done") == "Y"

    for r in wins:
        cid = r.get("clip_id", "")
        if cid not in idx:
            problems.append(f"windows.csv: unknown clip_id {cid!r}")
            continue
        wmap[cid] = r
        for k in ("content", "audio_quality", "any_place_names", "done", "assisted_done"):
            if r.get(k, "") and r[k] not in ENUMS[k]:
                problems.append(f"{cid}: {k}={r[k]!r} not in {sorted(ENUMS[k] - {''})}")
        if r.get("done") == "Y":
            for k in ("content", "audio_quality", "any_place_names"):
                if not r.get(k):
                    problems.append(f"{cid}: done=Y but {k} empty")
        for k in ("minutes_spent", "assisted_minutes"):
            if r.get(k):
                try:
                    v = float(r[k])
                    if not math.isfinite(v) or v < 0:
                        raise ValueError
                except ValueError:
                    problems.append(f"{cid}: {k} {r[k]!r} must be a finite number >= 0")
        if r.get("played_fraction"):
            try:
                pf = float(r["played_fraction"])
                if not (math.isfinite(pf) and 0 <= pf <= 1):
                    raise ValueError
            except ValueError:
                problems.append(f"{cid}: played_fraction {r['played_fraction']!r} must be between 0 and 1")
        if r.get("assisted_done") == "Y" and idx[cid].get("blind_first") != "Y":
            problems.append(f"{cid}: assisted_done is only for blind-first clips (use done)")
        if r.get("assisted_done") == "Y" and cid not in rel:
            problems.append(f"{cid}: assisted_done=Y but its transcript was never released (run assist)")
    by_clip: dict[str, list] = {}
    for n, m in enumerate(ments, 2):
        cid = m.get("clip_id", "")
        if cid not in idx:
            problems.append(f"mentions.csv line {n}: unknown clip_id {cid!r}")
            continue
        by_clip.setdefault(cid, []).append(m)
        st = m.get("status", "")
        if blind_stage(cid):
            if st or m.get("source"):
                problems.append(f"mentions.csv line {n} ({cid}): blind-pass rows must have empty status/source")
        elif st == "":
            if m.get("source"):
                if finished(cid):
                    problems.append(f"mentions.csv line {n} ({cid}): draft row not reviewed (set status)")
                continue
            problems.append(f"mentions.csv line {n} ({cid}): a row you add yourself needs status=added")
            continue
        if st and st not in STATUS:
            problems.append(f"mentions.csv line {n} ({cid}): status={st!r} not in {sorted(STATUS)}")
        if st == "added" and m.get("source"):
            problems.append(f"mentions.csv line {n} ({cid}): a suggested row cannot be 'added' "
                            f"(use accept/correct/uncertain/reject/duplicate)")
        if st and st != "added" and not m.get("source"):
            problems.append(f"mentions.csv line {n} ({cid}): a row you added yourself must have status=added")
        if st == "accept" and m.get("source"):
            ch = suggestion_changed(m)
            if ch:
                problems.append(f"mentions.csv line {n} ({cid}): 'accept' but {', '.join(ch)} differ(s) from the "
                                f"original suggestion — listen and choose 'correct'")
            elif not m.get("suggested"):
                problems.append(f"mentions.csv line {n} ({cid}): suggested row has no original-suggestion record")
        ra = m.get("review_action", "")
        if ra not in ENUMS["review_action"]:
            problems.append(f"mentions.csv line {n} ({cid}): review_action={ra!r} not in ['auto', 'confirm_all', 'item']")
        if ra == "confirm_all" and (st != "accept" or not batch_eligible(m, float(idx[cid]["scored_from_s"]),
                                                                          float(idx[cid]["scored_to_s"]))):
            problems.append(f"mentions.csv line {n} ({cid}): confirm_all used on a row that needs an individual decision")
        if st in ("reject", "duplicate"):
            continue
        conf = m.get("confidence", "")
        if st == "uncertain" and conf not in ("uncertain", "inaudible"):
            problems.append(f"mentions.csv line {n} ({cid}): status=uncertain needs confidence uncertain or inaudible")
        if conf == "uncertain" and not m.get("alternatives"):
            problems.append(f"mentions.csv line {n} ({cid}): an uncertain name needs alternatives (other possible names)")
        for k in ("type", "confidence", "boundary_cut", "speaker"):
            if k == "confidence" and not m.get(k) and st in ("accept", "correct", "added"):
                continue  # reviewed rows with no confidence count as clear
            if m.get(k, "") not in ENUMS[k] or (k in ("type", "confidence") and not m.get(k)):
                problems.append(f"mentions.csv line {n} ({cid}): {k}={m.get(k, '')!r} not in {sorted(ENUMS[k] - {''})}")
        if m.get("confidence") != "inaudible" and not m.get("heard_as"):
            problems.append(f"mentions.csv line {n} ({cid}): heard_as empty")
        try:
            on = float(m.get("onset_s", ""))
            lo, hi = float(idx[cid]["scored_from_s"]), float(idx[cid]["scored_to_s"])
            if not lo <= on < hi:
                problems.append(f"mentions.csv line {n} ({cid}): onset {on} outside scored part "
                                f"[{lo}, {hi}) — mentions in the padding belong to the neighbouring window")
        except ValueError:
            problems.append(f"mentions.csv line {n} ({cid}): onset_s {m.get('onset_s', '')!r} is not a number")
    for cid, r in wmap.items():
        rows = by_clip.get(cid, [])
        if finished(cid):
            k = len(rows) if blind_stage(cid) else len([m for m in rows if m.get("status") in KEEP_STATUS])
            if r.get("any_place_names") == "N" and k:
                problems.append(f"{cid}: any_place_names=N but {k} mention row(s)")
            if r.get("any_place_names") == "Y" and not k:
                problems.append(f"{cid}: any_place_names=Y but no mention rows")
    if release_log:
        recdir = release_log.parent / "blind_records"
        for cid, ev in rel.items():
            if ev.get("blind_first") != "Y":
                continue
            rec = recdir / f"{cid}.csv"
            if not rec.exists() or blind_rows_digest(_rows(rec)) != ev["blind_rows_sha256"]:
                problems.append(f"{cid}: blind record missing or changed since release (it must stay as written)")
    done = [cid for cid in wmap if finished(cid)]
    mins, am = [], []
    for r in wmap.values():
        for k, lst in (("minutes_spent", mins), ("assisted_minutes", am)):
            try:
                lst.append(float(r.get(k, "")))
            except ValueError:
                pass
    return {"problems": problems, "clips_total": len(idx), "clips_done": len(done),
            "practice_done": sum(1 for c in done if wmap[c].get("practice") == "Y"),
            "mentions": len(ments), "minutes_logged": round(sum(mins), 1),
            "mean_minutes_per_clip": round(sum(mins) / len(mins), 2) if mins else None,
            "mean_assisted_minutes": round(sum(am) / len(am), 2) if am else None}
