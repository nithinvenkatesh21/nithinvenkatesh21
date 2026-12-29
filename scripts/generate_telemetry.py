"""Generate Nithin's NV-21 GitHub Observatory SVGs from live GraphQL data.

Zero external dependencies (Python 3 stdlib only).
Uses TELEMETRY_TOKEN if set (to include private contribution counts), otherwise GITHUB_TOKEN.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape

USERNAME = os.environ.get("GH_USERNAME", "nithinvenkatesh21")
TOKEN = os.environ.get("TELEMETRY_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
OUT_DIR = Path(os.environ.get("OUT_DIR", "assets"))

PINNED_SPECS = [
    ("orderbook", "C++", "C++20 thread-safe limit order book · ~451k ops/s · 2.21 µs"),
    ("trackforge", "TypeScript", "Git for audio tracks & stem revisions · Next.js 15"),
    ("vitalis", "Swift", "Local-first SwiftUI + HealthKit readiness tracker"),
    ("moviesstore", "Python", "Modular Django movie storefront backed by SQLite"),
]

LANG_COLORS = {
    "C++": "#f34b7d",
    "CMake": "#da3434",
    "Swift": "#f05138",
    "TypeScript": "#3178c6",
    "JavaScript": "#f1e05a",
    "Python": "#3572a5",
    "HTML": "#e34c26",
    "CSS": "#663399",
    "PLpgSQL": "#336790",
    "Shell": "#89e051",
    "C": "#555555",
    "Rust": "#dea584",
    "Go": "#00add8",
}

THEMES = {
    "dark": {
        "canvas": "#0d1117",
        "panel": "#10161d",
        "sub": "#0b1016",
        "border": "#222b36",
        "border_soft": "#1b232d",
        "grid": "#1a222c",
        "text": "#e6edf3",
        "text_mid": "#9fb0c3",
        "muted": "#64748b",
        "accent": "#34d068",
        "accent_bright": "#86efac",
        "accent_glow": "#22c55e",
        "amber": "#e5a93c",
        "ramp": ["#17202a", "#14532d", "#1e824c", "#34d068", "#86efac"],
        "sweep_opacity": "0.18",
        "area_top": "0.34",
        "area_bot": "0.01",
    },
    "light": {
        "canvas": "#ffffff",
        "panel": "#f6f8fa",
        "sub": "#ffffff",
        "border": "#d0d7de",
        "border_soft": "#dfe5eb",
        "grid": "#e6ebf1",
        "text": "#1f2328",
        "text_mid": "#424b57",
        "muted": "#656d76",
        "accent": "#1a7f37",
        "accent_bright": "#116329",
        "accent_glow": "#2da44e",
        "amber": "#b45309",
        "ramp": ["#e9edf2", "#a7e3bc", "#4cc37b", "#1a7f37", "#0f5323"],
        "sweep_opacity": "0.10",
        "area_top": "0.26",
        "area_bot": "0.02",
    },
}

QUERY = """
query($login: String!) {
  user(login: $login) {
    login
    contributionsCollection {
      totalCommitContributions
      totalPullRequestContributions
      totalPullRequestReviewContributions
      totalIssueContributions
      restrictedContributionsCount
      contributionCalendar {
        totalContributions
        weeks {
          firstDay
          contributionDays {
            date
            weekday
            contributionCount
            contributionLevel
          }
        }
      }
    }
    repositories(first: 100, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
      totalCount
      nodes {
        name
        pushedAt
        stargazerCount
        primaryLanguage { name color }
        languages(first: 8, orderBy: {field: SIZE, direction: DESC}) {
          edges {
            size
            node { name color }
          }
        }
      }
    }
  }
}
"""

LEVEL_MAP = {
    "NONE": 0,
    "FIRST_QUARTILE": 1,
    "SECOND_QUARTILE": 2,
    "THIRD_QUARTILE": 3,
    "FOURTH_QUARTILE": 4,
}


def fetch_github_data(username: str, token: str) -> dict:
    payload = json.dumps({"query": QUERY, "variables": {"login": username}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "nv21-telemetry-generator",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub GraphQL HTTP {exc.code}: {detail}") from exc
    if body.get("errors"):
        raise RuntimeError(f"GitHub GraphQL errors: {body['errors']}")
    return body["data"]["user"]


def compute_metrics(user: dict) -> dict:
    cc = user["contributionsCollection"]
    cal = cc["contributionCalendar"]
    weeks = cal["weeks"][-52:]
    all_days = [d for w in weeks for d in w["contributionDays"]]
    all_days.sort(key=lambda d: d["date"])

    active_days = sum(1 for d in all_days if d["contributionCount"] > 0)
    peak_day = max((d["contributionCount"] for d in all_days), default=0)

    longest_streak = 0
    run = 0
    for d in all_days:
        if d["contributionCount"] > 0:
            run += 1
            if run > longest_streak:
                longest_streak = run
        else:
            run = 0

    current_streak = 0
    trimmed = list(all_days)
    if trimmed and trimmed[-1]["contributionCount"] == 0:
        trimmed.pop()
    for d in reversed(trimmed):
        if d["contributionCount"] > 0:
            current_streak += 1
        else:
            break

    weekly_totals = [sum(d["contributionCount"] for d in w["contributionDays"]) for w in weeks]
    weekday_totals = [0] * 7
    for d in all_days:
        # GraphQL weekday: 0=Sun..6=Sat -> remap to 0=Mon..6=Sun
        idx = (d["weekday"] + 6) % 7
        weekday_totals[idx] += d["contributionCount"]

    repos = user["repositories"]["nodes"]
    repo_map = {r["name"]: r for r in repos}
    lang_bytes: dict[str, int] = {}
    lang_colors: dict[str, str] = {}
    for r in repos:
        for edge in r["languages"]["edges"]:
            name = edge["node"]["name"]
            color = edge["node"].get("color") or LANG_COLORS.get(name, "#8b949e")
            lang_bytes[name] = lang_bytes.get(name, 0) + int(edge["size"])
            lang_colors[name] = color

    sorted_langs = sorted(lang_bytes.items(), key=lambda kv: kv[1], reverse=True)
    total_bytes = sum(v for _, v in sorted_langs) or 1
    languages = [
        {"name": n, "pct": b * 100.0 / total_bytes, "color": lang_colors.get(n, "#8b949e")}
        for n, b in sorted_langs
    ]

    restricted = int(cc.get("restrictedContributionsCount") or 0)
    return {
        "login": user["login"],
        "total": int(cal["totalContributions"]),
        "commits": int(cc["totalCommitContributions"]),
        "prs": int(cc["totalPullRequestContributions"]),
        "reviews": int(cc["totalPullRequestReviewContributions"]),
        "issues": int(cc["totalIssueContributions"]),
        "restricted": restricted,
        "mode": "FULL" if restricted > 0 else "PUBLIC",
        "weeks": weeks,
        "weekly_totals": weekly_totals,
        "weekday_totals": weekday_totals,
        "active_days": active_days,
        "peak_day": peak_day,
        "current_streak": current_streak,
        "longest_streak": longest_streak,
        "public_repos": int(user["repositories"]["totalCount"]),
        "repo_map": repo_map,
        "languages": languages,
        "synced_date": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"),
    }


def polar_xy(cx: float, cy: float, r: float, angle_deg: float) -> tuple[float, float]:
    rad = math.radians(angle_deg - 90.0)
    return cx + r * math.cos(rad), cy + r * math.sin(rad)


def annular_arc(cx: float, cy: float, r_in: float, r_out: float, a0: float, a1: float) -> str:
    x1, y1 = polar_xy(cx, cy, r_out, a0)
    x2, y2 = polar_xy(cx, cy, r_out, a1)
    x3, y3 = polar_xy(cx, cy, r_in, a1)
    x4, y4 = polar_xy(cx, cy, r_in, a0)
    large = 1 if (a1 - a0) > 180 else 0
    return (
        f"M{x1:.2f},{y1:.2f} A{r_out:.2f},{r_out:.2f} 0 {large} 1 {x2:.2f},{y2:.2f} "
        f"L{x3:.2f},{y3:.2f} A{r_in:.2f},{r_in:.2f} 0 {large} 0 {x4:.2f},{y4:.2f} Z"
    )


def smooth_path(points: list[tuple[float, float]]) -> str:
    if not points:
        return ""
    if len(points) == 1:
        return f"M{points[0][0]:.2f},{points[0][1]:.2f}"
    parts = [f"M{points[0][0]:.2f},{points[0][1]:.2f}"]
    n = len(points)
    for i in range(n - 1):
        p0 = points[i - 1] if i > 0 else points[i]
        p1 = points[i]
        p2 = points[i + 1]
        p3 = points[i + 2] if i + 2 < n else points[i + 1]
        c1x = p1[0] + (p2[0] - p0[0]) / 6.0
        c1y = p1[1] + (p2[1] - p0[1]) / 6.0
        c2x = p2[0] - (p3[0] - p1[0]) / 6.0
        c2y = p2[1] - (p3[1] - p1[1]) / 6.0
        # Clamp overshoot to panel min/max y
        ys = [p[1] for p in points]
        lo, hi = min(ys), max(ys)
        c1y = max(lo, min(hi, c1y))
        c2y = max(lo, min(hi, c2y))
        parts.append(f"C{c1x:.2f},{c1y:.2f} {c2x:.2f},{c2y:.2f} {p2[0]:.2f},{p2[1]:.2f}")
    return " ".join(parts)


def render_telemetry_svg(m: dict, theme_name: str) -> str:
    t = THEMES[theme_name]
    w, h = 900, 504
    cx, cy = 219.0, 252.0

    # --- 1. Orbital Calendar Wedges (52 weeks x 7 days) ---
    weeks = m["weeks"]
    num_w = max(len(weeks), 1)
    step_deg = 360.0 / num_w
    gap_deg = 1.05
    r_base = 65.0
    ring_step = 9.3
    ring_thick = 6.9

    wedge_paths: list[str] = []
    month_ticks: list[str] = []
    last_month = None
    month_names = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]

    for wi, wk in enumerate(weeks):
        a0 = wi * step_deg + gap_deg / 2.0
        a1 = (wi + 1) * step_deg - gap_deg / 2.0
        # Month marker when firstDay enters a new month
        try:
            fd = dt.date.fromisoformat(wk["firstDay"])
            mo = fd.month
        except ValueError:
            mo = None
        tick_a = wi * step_deg
        is_month = mo is not None and mo != last_month
        if is_month:
            last_month = mo
            tx1, ty1 = polar_xy(cx, cy, 132.5, tick_a)
            tx2, ty2 = polar_xy(cx, cy, 139.5, tick_a)
            month_ticks.append(
                f'<line x1="{tx1:.2f}" y1="{ty1:.2f}" x2="{tx2:.2f}" y2="{ty2:.2f}" '
                f'stroke="{t["muted"]}" stroke-width="1" opacity="0.8"/>'
            )
            # Label slightly offset clockwise so it sits inside the month span
            lx, ly = polar_xy(cx, cy, 152.0, tick_a + 13.0)
            month_ticks.append(
                f'<text x="{lx:.2f}" y="{ly:.2f}" text-anchor="middle" dominant-baseline="central" '
                f'class="micro" fill="{t["muted"]}" font-size="7.8">{month_names[mo - 1]}</text>'
            )
        else:
            tx1, ty1 = polar_xy(cx, cy, 133.0, tick_a)
            tx2, ty2 = polar_xy(cx, cy, 136.0, tick_a)
            month_ticks.append(
                f'<line x1="{tx1:.2f}" y1="{ty1:.2f}" x2="{tx2:.2f}" y2="{ty2:.2f}" '
                f'stroke="{t["border"]}" stroke-width="0.9"/>'
            )

        for d in wk["contributionDays"]:
            # Map Mon=0 (inner) .. Sun=6 (outer)
            di = (d["weekday"] + 6) % 7
            r_in = r_base + di * ring_step
            r_out = r_in + ring_thick
            lvl = LEVEL_MAP.get(d["contributionLevel"], 0)
            fill = t["ramp"][lvl]
            path_d = annular_arc(cx, cy, r_in, r_out, a0, a1)
            wedge_paths.append(f'<path d="{path_d}" fill="{fill}"/>')

    # Current-week amber indicator needle at top (end of latest week)
    nx1, ny1 = polar_xy(cx, cy, 129.0, 359.5)
    nx2, ny2 = polar_xy(cx, cy, 140.5, 359.5)
    radar_sweep_d = annular_arc(cx, cy, 62.5, 131.0, -28.0, 0.0)

    # Legend squares (well below bottom month labels)
    legend_svg = []
    for i, col in enumerate(t["ramp"]):
        lx = 193 + i * 11
        legend_svg.append(f'<rect x="{lx}" y="427" width="8" height="8" rx="1.8" fill="{col}"/>')

    # --- 2. Weekly Signal Pulse (52-week smooth waveform) ---
    wt = m["weekly_totals"]
    max_wk = max(wt) if wt and max(wt) > 0 else 1
    avg_wk = (sum(wt) / len(wt)) if wt else 0.0
    px0, px1 = 454.0, 854.0
    py_bot, py_top = 212.0, 118.0
    span_x = px1 - px0
    span_y = py_bot - py_top
    pts = []
    for i, val in enumerate(wt):
        x = px0 + (span_x * i / max(len(wt) - 1, 1))
        y = py_bot - (val / max_wk) * span_y
        pts.append((x, y))
    wave_d = smooth_path(pts)
    area_d = f"{wave_d} L{px1:.2f},{py_bot:.2f} L{px0:.2f},{py_bot:.2f} Z"

    # Peak marker
    peak_idx = wt.index(max(wt)) if wt else 0
    peak_x, peak_y = pts[peak_idx] if pts else (px0, py_bot)

    # Scope horizontal gridlines
    grid_lines = []
    for frac, lbl in [(0.0, "0"), (0.5, str(round(max_wk / 2))), (1.0, str(max_wk))]:
        gy = py_bot - frac * span_y
        dash = ' stroke-dasharray="2,4"' if frac > 0 else ""
        grid_lines.append(
            f'<line x1="{px0:.1f}" y1="{gy:.1f}" x2="{px1:.1f}" y2="{gy:.1f}" '
            f'stroke="{t["grid"]}" stroke-width="1"{dash}/>'
        )
        grid_lines.append(
            f'<text x="{px0 - 6:.1f}" y="{gy + 3:.1f}" text-anchor="end" '
            f'class="mono" font-size="8" fill="{t["muted"]}">{lbl}</text>'
        )

    # Start / mid / end month labels
    def fmt_mo(idx: int) -> str:
        try:
            d = dt.date.fromisoformat(weeks[idx]["firstDay"])
            return d.strftime("%b '%y").upper()
        except Exception:
            return ""

    mo_start = fmt_mo(0)
    mo_mid = fmt_mo(len(weeks) // 2)
    mo_end = fmt_mo(len(weeks) - 1)

    # --- 3. Weekday Cadence Equalizer (7 segmented LED columns) ---
    day_labels = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
    wd = m["weekday_totals"]
    max_wd = max(wd) if max(wd) > 0 else 1
    best_wd_idx = wd.index(max(wd)) if any(wd) else 0
    eq_svg = []
    seg_count = 6
    col_w = 54.0
    start_x = 468.0
    for i, val in enumerate(wd):
        cx_bar = start_x + i * col_w
        lit = math.ceil((val / max_wd) * seg_count) if val > 0 else 0
        for s in range(seg_count):
            sy = 335 - s * 7.2
            if s < lit:
                ratio = (s + 1) / seg_count
                col = t["ramp"][4] if ratio > 0.84 else (t["ramp"][3] if ratio > 0.5 else t["ramp"][2])
            else:
                col = t["ramp"][0]
            eq_svg.append(
                f'<rect x="{cx_bar:.1f}" y="{sy:.1f}" width="32" height="4.8" rx="1.2" fill="{col}"/>'
            )
        lbl_col = t["text"] if i == best_wd_idx and val > 0 else t["muted"]
        eq_svg.append(
            f'<text x="{cx_bar + 16:.1f}" y="352" text-anchor="middle" class="micro" '
            f'font-size="8" fill="{lbl_col}">{day_labels[i]}</text>'
        )

    # --- 4. Language Spectrum Strip ---
    langs = m["languages"]
    bar_x, bar_y, bar_w, bar_h = 452.0, 403.0, 404.0, 9.0
    seg_rects = []
    cur_x = bar_x
    top_langs = langs[:6]
    other_pct = max(0.0, 100.0 - sum(l["pct"] for l in top_langs))
    bar_items = list(top_langs)
    if other_pct >= 0.4:
        bar_items.append({"name": "Other", "pct": other_pct, "color": t["muted"]})
    for idx, item in enumerate(bar_items):
        sw = bar_w * (item["pct"] / 100.0)
        if idx == len(bar_items) - 1:
            sw = max(0.0, (bar_x + bar_w) - cur_x)
        if sw > 0.5:
            seg_rects.append(
                f'<rect x="{cur_x:.2f}" y="{bar_y:.1f}" width="{sw:.2f}" height="{bar_h:.1f}" fill="{item["color"]}"/>'
            )
        cur_x += sw

    lang_legend = []
    shown_langs = langs[:5]
    if shown_langs:
        entries = []
        for item in shown_langs:
            label = item["name"] if len(item["name"]) <= 11 else item["name"][:10] + "…"
            txt = f'{label} {item["pct"]:.1f}%'
            entries.append((item, txt, 9.0 + len(txt) * 4.85))
        total_w = sum(w for _, _, w in entries)
        gap = max(8.0, (404.0 - total_w) / max(len(entries) - 1, 1)) if len(entries) > 1 else 0.0
        lx = 452.0
        for item, txt, iw in entries:
            if lx + iw > 860.0:
                break
            lang_legend.append(f'<circle cx="{lx + 3:.1f}" cy="431" r="2.8" fill="{item["color"]}"/>')
            lang_legend.append(
                f'<text x="{lx + 9:.1f}" y="434" class="mono" font-size="8.0" fill="{t["text_mid"]}">{escape(txt)}</text>'
            )
            lx += iw + gap

    # Mode badge colors
    mode_fill = t["accent"] if m["mode"] == "FULL" else t["amber"]

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="NV-21 GitHub Observatory for {escape(m["login"])}">
  <defs>
    <style>
      .mono {{ font-family: ui-monospace, "SF Mono", "JetBrains Mono", Menlo, Consolas, monospace; font-variant-numeric: tabular-nums; }}
      .sans {{ font-family: ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; }}
      .micro {{ font-family: ui-monospace, "SF Mono", "JetBrains Mono", Menlo, Consolas, monospace; letter-spacing: 0.14em; }}
    </style>
    <linearGradient id="waveArea" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="{t["accent_glow"]}" stop-opacity="{t["area_top"]}"/>
      <stop offset="100%" stop-color="{t["accent_glow"]}" stop-opacity="{t["area_bot"]}"/>
    </linearGradient>
    <linearGradient id="sweepGrad" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{t["accent_glow"]}" stop-opacity="0"/>
      <stop offset="100%" stop-color="{t["accent_glow"]}" stop-opacity="{t["sweep_opacity"]}"/>
    </linearGradient>
    <clipPath id="langClip">
      <rect x="{bar_x:.1f}" y="{bar_y:.1f}" width="{bar_w:.1f}" height="{bar_h:.1f}" rx="4.5"/>
    </clipPath>
    <clipPath id="waveClip">
      <rect x="{px0:.1f}" y="{py_top - 4:.1f}" width="{span_x:.1f}" height="{span_y + 6:.1f}"/>
    </clipPath>
    <radialGradient id="coreGlow" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="{t["accent_glow"]}" stop-opacity="0.13"/>
      <stop offset="100%" stop-color="{t["accent_glow"]}" stop-opacity="0"/>
    </radialGradient>
  </defs>

  <!-- Outer Seamless Canvas + Hardware Chassis -->
  <rect x="0" y="0" width="{w}" height="{h}" fill="{t["canvas"]}"/>
  <rect x="12" y="12" width="{w - 24}" height="{h - 24}" rx="12" fill="{t["panel"]}" stroke="{t["border"]}" stroke-width="1"/>

  <!-- Subtle corner registration marks -->
  <path d="M24,22 L24,28 M21,25 L27,25 M{w-24},22 L{w-24},28 M{w-27},25 L{w-21},25" stroke="{t["border"]}" stroke-width="1"/>

  <!-- Header Bar -->
  <circle cx="38" cy="36" r="3.4" fill="{t["accent"]}">
    <animate attributeName="opacity" values="1;0.32;1" dur="2.6s" repeatCount="indefinite"/>
  </circle>
  <text x="50" y="39.5" class="micro" font-size="10.5" font-weight="700" fill="{t["text"]}">NV-21</text>
  <text x="98" y="39.5" class="micro" font-size="10" fill="{t["muted"]}">// GITHUB OBSERVATORY</text>

  <text x="742" y="39.5" text-anchor="end" class="micro" font-size="9" fill="{t["muted"]}">SYNC {escape(m["synced_date"])} UTC</text>
  <rect x="756" y="27" width="116" height="18" rx="9" fill="{t["sub"]}" stroke="{t["border"]}" stroke-width="1"/>
  <circle cx="769" cy="36" r="2.6" fill="{mode_fill}"/>
  <text x="778" y="39.2" class="micro" font-size="8.4" fill="{t["text_mid"]}">MODE: {m["mode"]}</text>

  <line x1="28" y1="54" x2="{w - 28}" y2="54" stroke="{t["border_soft"]}" stroke-width="1"/>

  <!-- Panel 01: 365-Day Orbital Calendar -->
  <rect x="28" y="68" width="382" height="380" rx="8" fill="{t["sub"]}" stroke="{t["border_soft"]}" stroke-width="1"/>
  <text x="44" y="88" class="micro" font-size="8.8" fill="{t["muted"]}">01 / ORBITAL CALENDAR</text>
  <text x="394" y="88" text-anchor="end" class="micro" font-size="8.5" fill="{t["muted"]}">52W × 7D</text>

  <!-- Concentric guide ring + ticks -->
  <circle cx="{cx:.1f}" cy="{cy:.1f}" r="131.5" fill="none" stroke="{t["border_soft"]}" stroke-width="0.9"/>
  <circle cx="{cx:.1f}" cy="{cy:.1f}" r="60.0" fill="url(#coreGlow)" stroke="{t["border_soft"]}" stroke-width="0.9"/>
  {"".join(month_ticks)}
  {"".join(wedge_paths)}

  <!-- Rotating radar sweep beam -->
  <g>
    <path d="{radar_sweep_d}" fill="url(#sweepGrad)"/>
    <animateTransform attributeName="transform" type="rotate" from="0 {cx:.1f} {cy:.1f}" to="360 {cx:.1f} {cy:.1f}" dur="18s" repeatCount="indefinite"/>
  </g>

  <!-- Current-week amber hairline indicator -->
  <line x1="{nx1:.2f}" y1="{ny1:.2f}" x2="{nx2:.2f}" y2="{ny2:.2f}" stroke="{t["amber"]}" stroke-width="1.8" stroke-linecap="round"/>

  <!-- Center Readout -->
  <text x="{cx:.1f}" y="{cy - 4:.1f}" text-anchor="middle" class="sans" font-size="34" font-weight="700" fill="{t["text"]}" letter-spacing="-0.03em">{m["total"]}</text>
  <text x="{cx:.1f}" y="{cy + 14:.1f}" text-anchor="middle" class="micro" font-size="7.4" fill="{t["muted"]}">CONTRIBUTIONS</text>
  <text x="{cx:.1f}" y="{cy + 27:.1f}" text-anchor="middle" class="mono" font-size="8.0" fill="{t["accent"]}">{m["active_days"]} active days</text>

  <!-- Polar Legend -->
  <text x="186" y="434" text-anchor="end" class="micro" font-size="7.4" fill="{t["muted"]}">LESS</text>
  {"".join(legend_svg)}
  <text x="255" y="434" class="micro" font-size="7.4" fill="{t["muted"]}">MORE</text>

  <!-- Panel 02: Weekly Signal Pulse -->
  <rect x="424" y="68" width="448" height="184" rx="8" fill="{t["sub"]}" stroke="{t["border_soft"]}" stroke-width="1"/>
  <text x="440" y="88" class="micro" font-size="8.8" fill="{t["muted"]}">02 / WEEKLY SIGNAL PULSE</text>
  <text x="856" y="88" text-anchor="end" class="micro" font-size="8.5" fill="{t["muted"]}">PEAK {max_wk} · AVG {avg_wk:.1f}/W</text>
  {"".join(grid_lines)}
  <path d="{area_d}" fill="url(#waveArea)" clip-path="url(#waveClip)"/>
  <path d="{wave_d}" fill="none" stroke="{t["accent"]}" stroke-width="1.9" stroke-linejoin="round" stroke-linecap="round"/>

  <!-- Peak Marker -->
  <circle cx="{peak_x:.2f}" cy="{peak_y:.2f}" r="3.2" fill="{t["canvas"]}" stroke="{t["amber"]}" stroke-width="1.6"/>
  <line x1="{peak_x:.2f}" y1="{peak_y + 3.2:.2f}" x2="{peak_x:.2f}" y2="{py_bot:.2f}" stroke="{t["amber"]}" stroke-width="0.8" stroke-dasharray="2,3" opacity="0.55"/>

  <!-- Animated signal cursor tracing waveform -->
  <circle r="3.2" fill="{t["accent_bright"]}">
    <animateMotion dur="7s" repeatCount="indefinite" path="{wave_d}"/>
    <animate attributeName="opacity" values="0;1;1;0" keyTimes="0;0.08;0.9;1" dur="7s" repeatCount="indefinite"/>
  </circle>

  <text x="{px0:.1f}" y="229" class="micro" font-size="7.8" fill="{t["muted"]}">{mo_start}</text>
  <text x="{(px0 + px1)/2:.1f}" y="229" text-anchor="middle" class="micro" font-size="7.8" fill="{t["muted"]}">{mo_mid}</text>
  <text x="{px1:.1f}" y="229" text-anchor="end" class="micro" font-size="7.8" fill="{t["muted"]}">{mo_end}</text>
  <text x="440" y="244" class="mono" font-size="8.4" fill="{t["text_mid"]}">STREAK <tspan fill="{t["accent"]}" font-weight="600">{m["current_streak"]}d</tspan> · LONGEST <tspan fill="{t["text"]}" font-weight="600">{m["longest_streak"]}d</tspan></text>
  <text x="856" y="244" text-anchor="end" class="mono" font-size="8.4" fill="{t["text_mid"]}">BEST DAY <tspan fill="{t["amber"]}" font-weight="600">{m["peak_day"]}</tspan></text>

  <!-- Panel 03: Weekday Cadence Equalizer -->
  <rect x="424" y="266" width="448" height="96" rx="8" fill="{t["sub"]}" stroke="{t["border_soft"]}" stroke-width="1"/>
  <text x="440" y="285" class="micro" font-size="8.8" fill="{t["muted"]}">03 / WEEKDAY CADENCE</text>
  <text x="856" y="285" text-anchor="end" class="micro" font-size="8.5" fill="{t["muted"]}">PEAK: {day_labels[best_wd_idx]} ({wd[best_wd_idx]})</text>
  {"".join(eq_svg)}

  <!-- Panel 04: Language Spectrum -->
  <rect x="424" y="376" width="448" height="72" rx="8" fill="{t["sub"]}" stroke="{t["border_soft"]}" stroke-width="1"/>
  <text x="440" y="394" class="micro" font-size="8.8" fill="{t["muted"]}">04 / LANGUAGE SPECTRUM</text>
  <text x="856" y="394" text-anchor="end" class="micro" font-size="8.5" fill="{t["muted"]}">{len(langs)} LANGS · {m["public_repos"]} PUBLIC REPOS</text>
  <rect x="{bar_x:.1f}" y="{bar_y:.1f}" width="{bar_w:.1f}" height="{bar_h:.1f}" rx="4.5" fill="{t["ramp"][0]}"/>
  <g clip-path="url(#langClip)">
    {"".join(seg_rects)}
  </g>
  {"".join(lang_legend)}

  <!-- Footer Status Strip -->
  <line x1="28" y1="462" x2="{w - 28}" y2="462" stroke="{t["border_soft"]}" stroke-width="1"/>
  <text x="32" y="479" class="micro" font-size="8.4" fill="{t["muted"]}">COMMITS <tspan fill="{t["text"]}">{m["commits"]}</tspan>   ·   PRS <tspan fill="{t["text"]}">{m["prs"]}</tspan>   ·   REVIEWS <tspan fill="{t["text"]}">{m["reviews"]}</tspan>   ·   ISSUES <tspan fill="{t["text"]}">{m["issues"]}</tspan></text>
  <text x="{w - 32}" y="479" text-anchor="end" class="micro" font-size="8.2" fill="{t["muted"]}">@{escape(m["login"])} // AUTO-SYNCED VIA ACTIONS</text>
</svg>
'''


def fmt_pushed(pushed_at: str | None) -> str:
    if not pushed_at:
        return "ACTIVE"
    try:
        d = dt.datetime.fromisoformat(pushed_at.replace("Z", "+00:00"))
        return d.strftime("%b %Y").upper()
    except ValueError:
        return "ACTIVE"


def render_tape_svg(m: dict, theme_name: str) -> str:
    t = THEMES[theme_name]
    w, h = 900, 178
    cards = []
    repo_map = m["repo_map"]
    positions = [(28, 56), (456, 56), (28, 114), (456, 114)]
    cw, ch = 416, 48

    for (name, fallback_lang, tagline), (cx, cy) in zip(PINNED_SPECS, positions):
        repo = repo_map.get(name, {})
        lang = (repo.get("primaryLanguage") or {}).get("name") or fallback_lang
        color = (repo.get("primaryLanguage") or {}).get("color") or LANG_COLORS.get(lang, t["accent"])
        pushed = fmt_pushed(repo.get("pushedAt"))
        stars = int(repo.get("stargazerCount") or 0)
        star_txt = f"★ {stars}" if stars > 0 else pushed

        cards.append(
            f'<rect x="{cx}" y="{cy}" width="{cw}" height="{ch}" rx="7" fill="{t["sub"]}" stroke="{t["border_soft"]}" stroke-width="1"/>'
            f'<rect x="{cx}" y="{cy + 10}" width="3.2" height="{ch - 20}" rx="1.6" fill="{color}"/>'
            f'<text x="{cx + 15}" y="{cy + 21}" class="mono" font-size="12" font-weight="700" fill="{t["text"]}">{escape(name)}</text>'
            f'<text x="{cx + 15 + len(name) * 7.6 + 10:.1f}" y="{cy + 20.5}" class="micro" font-size="8.2" fill="{color}">{escape(lang.upper())}</text>'
            f'<text x="{cx + cw - 14}" y="{cy + 20.5}" text-anchor="end" class="micro" font-size="8" fill="{t["muted"]}">{escape(star_txt)}</text>'
            f'<text x="{cx + 15}" y="{cy + 37}" class="sans" font-size="10.2" fill="{t["text_mid"]}">{escape(tagline)}</text>'
        )

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="Selected systems ledger for {escape(m["login"])}">
  <defs>
    <style>
      .mono {{ font-family: ui-monospace, "SF Mono", "JetBrains Mono", Menlo, Consolas, monospace; }}
      .sans {{ font-family: ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; }}
      .micro {{ font-family: ui-monospace, "SF Mono", "JetBrains Mono", Menlo, Consolas, monospace; letter-spacing: 0.13em; }}
    </style>
  </defs>
  <rect x="0" y="0" width="{w}" height="{h}" fill="{t["canvas"]}"/>
  <rect x="12" y="8" width="{w - 24}" height="{h - 16}" rx="12" fill="{t["panel"]}" stroke="{t["border"]}" stroke-width="1"/>
  <text x="32" y="34" class="micro" font-size="9.2" font-weight="700" fill="{t["text"]}">NV-21 <tspan fill="{t["muted"]}" font-weight="400">// SELECTED SYSTEMS</tspan></text>
  <text x="{w - 32}" y="34" text-anchor="end" class="micro" font-size="8.4" fill="{t["muted"]}">SYSTEMS · AUDIO · MOBILE · WEB</text>
  <line x1="28" y1="45" x2="{w - 28}" y2="45" stroke="{t["border_soft"]}" stroke-width="1"/>
  {"".join(cards)}
</svg>
'''


def main() -> None:
    sample_path = os.environ.get("SAMPLE_JSON")
    if sample_path:
        user = json.loads(Path(sample_path).read_text(encoding="utf-8"))
    else:
        if not TOKEN:
            print("Missing TELEMETRY_TOKEN / GITHUB_TOKEN environment variable.", file=sys.stderr)
            sys.exit(1)
        user = fetch_github_data(USERNAME, TOKEN)

    metrics = compute_metrics(user)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for theme in ("dark", "light"):
        (OUT_DIR / f"telemetry-{theme}.svg").write_text(render_telemetry_svg(metrics, theme), encoding="utf-8")
        (OUT_DIR / f"tape-{theme}.svg").write_text(render_tape_svg(metrics, theme), encoding="utf-8")
    print(f"Generated telemetry + tape SVGs for @{metrics['login']} ({metrics['total']} contribs, mode={metrics['mode']}).")


if __name__ == "__main__":
    main()
