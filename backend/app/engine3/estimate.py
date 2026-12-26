"""Rough monthly earnings estimate for Engine 3 shorts. Every number is an estimate.

Ranges are published community reports (late 2025/2026) for short-form payouts:
  - TikTok Creator Rewards: about $0.40 - $1.20 per 1,000 qualified views
    (needs a video of 1 minute+, 10k followers, 100k views in 30 days, eligible country)
  - YouTube Shorts: about $0.05 - $0.15 per 1,000 views (varies a lot by niche and country)
These are estimates only, not promises.
"""
from __future__ import annotations

VIEW_PRESETS = {"low": 500, "typical": 5000, "strong": 15000}
TIKTOK_RPM = {"low": 0.40, "high": 1.20}
SHORTS_RPM = {"low": 0.05, "high": 0.15}
GATES = [
    "TikTok Creator Rewards: video 1 minute or longer, 10,000 followers, 100,000 views in 30 days, eligible country.",
    "YouTube Shorts: eligible country, channel in the YouTube Partner Programme, original content.",
    "Views and payouts change. These figures are estimates, not promises.",
]


def estimate(per_day: int = 3, views: list[int] | None = None) -> dict:
    per_day = max(1, min(10, int(per_day)))
    views = [int(v) for v in (views or [VIEW_PRESETS["low"], VIEW_PRESETS["typical"], VIEW_PRESETS["strong"]]) if int(v) > 0]
    if not views:
        views = [VIEW_PRESETS["typical"]]
    days = 30
    month_videos = per_day * days
    rows = []
    for v in views:
        monthly_views = month_videos * v
        tiktok_low = monthly_views / 1000 * TIKTOK_RPM["low"]
        tiktok_high = monthly_views / 1000 * TIKTOK_RPM["high"]
        shorts_low = monthly_views / 1000 * SHORTS_RPM["low"]
        shorts_high = monthly_views / 1000 * SHORTS_RPM["high"]
        rows.append({
            "median_views": v,
            "monthly_views": monthly_views,
            "tiktok": {"low": round(tiktok_low, 2), "high": round(tiktok_high, 2)},
            "shorts": {"low": round(shorts_low, 2), "high": round(shorts_high, 2)},
            "total": {"low": round(tiktok_low + shorts_low, 2), "high": round(tiktok_high + shorts_high, 2)},
        })
    return {
        "estimate": True,
        "label": "Estimate only",
        "currency": "USD",
        "per_day": per_day,
        "days": days,
        "videos_per_month": month_videos,
        "assumptions": {
            "tiktok_rpm_usd_per_1000": TIKTOK_RPM,
            "youtube_shorts_rpm_usd_per_1000": SHORTS_RPM,
        },
        "gates": GATES,
        "rows": rows,
        "note": "Every number is an estimate from published payout ranges, not a promise of income.",
    }
