"""Hashtag momentum from Instagram's official Hashtag Search API.

Instagram does not expose a hashtag's total post count, so we measure what matters for
"trending right now": how many posts used the tag in the last 1h / 6h / 24h, whether the
pace is speeding up, and how well its posts are doing.
"""
import math
from collections import Counter
from datetime import datetime, timezone

from analyzer import HASHTAG_RE

WEEKLY_LIMIT = 30   # unique hashtags per Instagram account per rolling 7 days
TRACK_LIMIT = 25    # keep 5 lookups spare


def _age_hours(ts, now):
    return (now - datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S%z")).total_seconds() / 3600


def analyze_tag(name, recent, top, now=None):
    now = now or datetime.now(timezone.utc)
    ages = sorted(_age_hours(m["timestamp"], now) for m in recent if m.get("timestamp"))
    ages = [a for a in ages if a <= 24]
    n24 = len(ages)
    n6 = sum(a <= 6 for a in ages)
    n1 = sum(a <= 1 for a in ages)
    span = min(24, ages[-1]) if ages else 0  # hours of history we can actually see
    # we only see part of the day if we hit the page limit, or lots of posts reach back < 20h
    capped = len(recent) >= 450 or (n24 >= 100 and span < 20)
    # pace over the visible window vs its newest part (6h, or half the window if shorter)
    w = min(6, span / 2) if span else 0
    n_new = sum(a <= w for a in ages) if w else 0
    pace_all = (n24 / span) if span else 0
    pace_new = (n_new / w) if w else 0
    est_day = int(pace_all * 24) if capped else n24
    momentum = round(pace_new / pace_all, 2) if pace_all else 0
    if n24 < 3:
        status = "Quiet"
    elif momentum >= 1.2:
        status = "Rising"
    elif momentum <= 0.8:
        status = "Cooling"
    else:
        status = "Steady"

    def eng(m):
        return (m.get("like_count") or 0) + (m.get("comments_count") or 0)
    recent_eng = sorted(eng(m) for m in recent)
    med_recent = recent_eng[len(recent_eng) // 2] if recent_eng else 0
    top_eng = sorted((eng(m) for m in top), reverse=True)
    top_bar = top_eng[min(8, len(top_eng) - 1)] if top_eng else 0  # likes needed to reach ~top 9

    # trend score: speed-up × size (log so huge tags don't always win)
    score = round((momentum if n24 >= 3 else 0) * math.log10(est_day + 10), 2)
    # competition: how crowded the tag is for a small page
    competition = "High" if est_day > 5000 else "Medium" if est_day > 300 else "Low"

    return {
        "tag": name, "status": status, "momentum": momentum, "score": score,
        "posts_1h": n1, "posts_6h": n6, "posts_24h": n24, "est_per_day": est_day,
        "estimated": capped, "per_hour_now": round(pace_new, 1), "window_hours": round(span, 1),
        "median_eng_recent": med_recent, "top_post_bar": top_bar, "competition": competition,
        "top_posts": [{"permalink": m.get("permalink"), "eng": eng(m), "type": m.get("media_type"),
                       "caption": (m.get("caption") or "")[:100]} for m in sorted(top, key=eng, reverse=True)[:3]],
        "_recent": recent,
    }


def related_rising(analyses, tracked, now=None):
    """Tags used alongside tracked tags, ranked by how much faster they appear in the newest
    part of each tag's visible window (same split as analyze_tag)."""
    now = now or datetime.now(timezone.utc)
    tracked = {t.lower() for t in tracked}
    rate_new, rate_all, total = Counter(), Counter(), Counter()
    for a in analyses:
        span = a.get("window_hours") or 0
        w = min(6, span / 2) if span else 0
        if not w:
            continue
        for m in a.get("_recent", []):
            if not m.get("timestamp"):
                continue
            age = _age_hours(m["timestamp"], now)
            if age > span:
                continue
            tags = {t.lower() for t in HASHTAG_RE.findall(m.get("caption") or "")} - tracked
            for t in tags:
                total[t] += 1
                rate_all[t] += 1 / span
                if age <= w:
                    rate_new[t] += 1 / w
    rows = []
    for t, n in total.items():
        if n < 5:
            continue
        lift = round(rate_new[t] / rate_all[t], 2) if rate_all[t] else 0
        rows.append({"tag": t, "seen": n, "momentum": lift,
                     "status": "Rising" if lift >= 1.25 else "Cooling" if lift <= 0.75 else "Steady"})
    rows.sort(key=lambda r: -(r["momentum"] * math.log10(r["seen"] + 10)))
    return rows[:20]


def public(a):
    return {k: v for k, v in a.items() if not k.startswith("_")}
