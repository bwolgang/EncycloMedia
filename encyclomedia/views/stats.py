"""The Stats page: what's in the catalog, how it has grown, and what gets borrowed."""
from __future__ import annotations

import math
from datetime import date

from flask import Blueprint, render_template, request, url_for

from ..catalog import CREATOR_LABEL, MEDIA_TYPES
from .common import browse_url, catalog

bp = Blueprint("stats", __name__)

MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def month_name(key: str, short=True) -> str:
    y, m = key.split("-")
    return f"{MONTHS[int(m) - 1]} {y}" if short else f"{date(int(y), int(m), 1):%B %Y}"


def nice_ticks(top: int, count=4) -> list[int]:
    """Round axis values from 0 to at least `top`: 0, 5, 10, 15 / 0, 250, 500..."""
    if top <= 0:
        return [0, 1]
    raw = top / count
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    step = max(1, int(step)) if step >= 1 else 1
    n = math.ceil(top / step)
    return [i * step for i in range(n + 1)]


def line_chart(growth, width=900, height=260, pad=(16, 18, 30, 46), max_labels=6) -> dict | None:
    """Geometry for the growth chart: an SVG path, its area wash, points and axis ticks."""
    if len(growth) < 2:
        return None
    top, right, bottom, left = pad
    ticks = nice_ticks(max(n for _, n in growth))
    ymax = ticks[-1]
    plot_w, plot_h = width - left - right, height - top - bottom
    x = lambda i: left + plot_w * i / (len(growth) - 1)
    y = lambda n: top + plot_h * (1 - n / ymax)
    points = [{"x": round(x(i), 1), "y": round(y(n), 1), "n": n, "label": month_name(k, short=False)}
              for i, (k, n) in enumerate(growth)]
    line = "M" + " L".join(f"{p['x']},{p['y']}" for p in points)
    area = f"{line} L{points[-1]['x']},{top + plot_h} L{points[0]['x']},{top + plot_h} Z"
    every = max(1, math.ceil(len(growth) / max_labels))   # only a few month labels, evenly spaced
    xticks = [{"x": points[i]["x"], "label": month_name(growth[i][0])}
              for i in range(0, len(growth), every)]
    return {"width": width, "height": height, "line": line, "area": area, "points": points,
            "yticks": [{"y": round(y(t), 1), "label": f"{t:,}"} for t in ticks], "xticks": xticks,
            "left": left, "right": width - right, "base": top + plot_h}


@bp.get("/stats")
def stats_page():
    media_type = request.args.get("type") if request.args.get("type") in MEDIA_TYPES else None
    cat = catalog()
    s = cat.stats(media_type)
    decades_top = max((n for _, n in s["decades"]), default=0)
    titles = {it["title"]: it["id"] for it, _ in s["most_borrowed"]}
    links = {   # each bar's name leads to those items
        "genre_link": lambda g: browse_url({"type": media_type, "genre": [g]}),
        "location_link": lambda place: browse_url({"type": media_type, "location": place}),
        "creator_link": lambda name: browse_url({"type": media_type, "q": name}),
        "title_link": lambda title: url_for("items.item", item_id=titles[title]),
    }
    # Two drawings of the growth chart: one for wide screens, one sized for a phone, so its
    # text stays readable either way (CSS shows the one that fits).
    growth = line_chart(s["growth"])
    growth_narrow = line_chart(s["growth"], width=360, height=220, pad=(16, 14, 28, 36), max_labels=3)
    return render_template("stats.html", s=s, t=media_type, growth=growth, growth_narrow=growth_narrow, **links,
                           decade_ticks=nice_ticks(decades_top) if decades_top else [0],
                           who=(CREATOR_LABEL[media_type] + "s") if media_type else "Creators",
                           month_name=month_name)
