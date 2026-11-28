"""Payment channels, day by day (radar): how much each channel carries and how unusual each channel-day is.

Unusual is judged on the channel's SHARE of the day's ACCEPTED payments (what the business actually gets: a channel
whose payments are refused keeps its attempts but loses its share), against its usual share on the other days of the data: a day when
every channel moves together (public holiday, quiet Sunday, busy end of month) is not a channel anomaly, a day when one
channel moves against the others is. That finds what the merchant-day engine does not see: a surge hidden in a normal
total, payments moving from one channel to another (substitution), and a channel dip spread thinly over many merchants.

Rarity s = -log10(two-sided tail of a robust z-score of the share), the engine's scale. On the radar it is drawn at
radius = 1 - 10^(-s / 3.5): a normal day sits near the centre, the engine's alert level (s = 3.5) lands on 0.9, and the
rim (1.0) is approached but never reached, however extreme the day. A channel-day the engine already declared a network
incident on (INC-<date>-<CHANNEL>) is drawn on the ring at least, with the incident id: every anomaly sits at 0.9 or more.
"""
from collections import defaultdict
from datetime import date, timedelta
from math import erfc, log10, sqrt
from statistics import median

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from .models import Incident, MerchantDay, Transaction

CHANNELS = ("ecom", "pos", "app", "nfc", "transfer")
LABELS = {"en": {"ecom": "E-commerce (CIB / Edahabia)", "pos": "POS terminal", "app": "Mobile app",
                 "nfc": "Contactless / NFC", "transfer": "Bank transfer"},
          "fr": {"ecom": "E-commerce (CIB / Edahabia)", "pos": "TPE (terminal)", "app": "Application mobile",
                 "nfc": "Sans contact / NFC", "transfer": "Virement bancaire"}}
ALERT = 3.5            # the engine's alert level (rarity): radius 0.9
MAX_RARITY = 12.0
MIN_DAY_TOTAL = 30     # below this a day's shares are too noisy to judge (radius kept, rarity 0)
MIN_MERCHANTS = 3      # categories with fewer merchants are merged into "Other" (no single merchant identifiable)
TXT = {"en": {"value": "{ch} carries the most value: {pct}% of accepted payments ({v} DZD over the period).",
              "growth": "{ch} is growing fastest: {sign}{pct}% payments in the last 7 days vs the 7 before.",
              "decline": "{ch} is declining: {pct}% payments in the last 7 days vs the 7 before.",
              "accept": "{ch} has the lowest acceptance rate: {pct}% of its payments accepted (network {net}%).",
              "unusual": "{ch} on {day}: {share}% of the day's accepted payments vs {usual}% usually ({dir}, about 1 in {odds} days).",
              "incident": "{ch} on {day}: network incident {inc}, {share}% of the day's accepted payments vs {usual}% usually.",
              "above": "above usual", "below": "below usual", "none": "No channel moved against the others in this period."},
       "fr": {"value": "{ch} porte le plus de valeur : {pct} % des paiements acceptés ({v} DZD sur la période).",
              "growth": "{ch} progresse le plus vite : {sign}{pct} % de paiements sur les 7 derniers jours par rapport aux 7 d'avant.",
              "decline": "{ch} recule : {pct} % de paiements sur les 7 derniers jours par rapport aux 7 d'avant.",
              "accept": "{ch} a le taux d'acceptation le plus bas : {pct} % de ses paiements acceptés (réseau {net} %).",
              "unusual": "{ch} le {day} : {share} % des paiements acceptés du jour contre {usual} % d'habitude ({dir}, environ 1 jour sur {odds}).",
              "incident": "{ch} le {day} : incident réseau {inc}, {share} % des paiements acceptés du jour contre {usual} % d'habitude.",
              "above": "au-dessus de l'habitude", "below": "en dessous de l'habitude",
              "none": "Aucun canal n'a évolué à contre-courant des autres sur cette période."}}


def channel_key(label: str) -> str:
    s = (label or "").lower()
    if "commerce" in s:
        return "ecom"
    if "pos" in s or "tpe" in s:
        return "pos"
    if "app" in s or "mobile" in s:
        return "app"
    if "nfc" in s or "contactless" in s or "sans contact" in s:
        return "nfc"
    if "transfer" in s or "virement" in s:
        return "transfer"
    return "unknown"


def radius(s: float) -> float:
    """Rarity -> radar radius in [0, 1): 0.9 at the alert level, never 1."""
    return round(1 - 10 ** (-min(max(0.0, s), MAX_RARITY) / ALERT), 4)


def rarity(z: float) -> float:
    """Two-sided normal tail of a z-score, as -log10 p (capped)."""
    p = erfc(abs(z) / sqrt(2))
    return round(min(MAX_RARITY, -log10(max(p, 1e-300))), 2)


def robust_z(x: float, others: list[float]) -> float:
    if len(others) < 5:
        return 0.0
    m = median(others)
    mad = median(abs(o - m) for o in others) * 1.4826
    return (x - m) / max(mad, 0.01)          # at least 1 point of share: no infinite z on a flat history


def scopes(db: Session) -> dict[str, list[str]]:
    """Merchant categories with their merchants; small ones merged into 'Other'."""
    rows = db.execute(select(Transaction.category, Transaction.merchant_id).distinct()).all()
    cats: dict[str, set] = defaultdict(set)
    for c, m in rows:
        cats[c or "Other"].add(m)
    out: dict[str, set] = defaultdict(set)
    for c, ms in cats.items():
        out[c if len(ms) >= MIN_MERCHANTS else "Other"] |= ms
    return {c: sorted(ms) for c, ms in sorted(out.items())}


def daily(db: Session, merchants: list[str] | None) -> dict:
    """{date: {channel: [payments, accepted, accepted value]}} for the scope (None = whole network)."""
    q = select(Transaction.date, Transaction.channel, func.count(),
               func.sum(case((Transaction.status == "Accepted", 1), else_=0)),
               func.sum(case((Transaction.status == "Accepted", func.coalesce(Transaction.amount, 0.0)), else_=0.0)))
    if merchants is not None:
        q = q.where(Transaction.merchant_id.in_(merchants))
    out: dict = defaultdict(lambda: defaultdict(lambda: [0, 0, 0.0]))
    for d, ch, n, acc, val in db.execute(q.group_by(Transaction.date, Transaction.channel)):
        cell = out[d][channel_key(ch)]
        cell[0] += int(n); cell[1] += int(acc or 0); cell[2] += float(val or 0)
    return out


def radar(db: Session, days: int = 14, category: str | None = None, lang: str = "en") -> dict:
    """The radar of the last `days` days for the network or one category, with the plain-language conclusions."""
    lang = "fr" if lang == "fr" else "en"
    cats = scopes(db)
    merchants = cats.get(category) if category else None
    if category and merchants is None:
        raise KeyError(category)
    data = daily(db, merchants)
    all_days = sorted(data)
    shown = all_days[-days:]
    totals = {d: sum(c[0] for k, c in data[d].items() if k in CHANNELS) for d in all_days}
    accepted = {d: sum(c[1] for k, c in data[d].items() if k in CHANNELS) for d in all_days}
    share = {d: {ch: (data[d][ch][1] / accepted[d] if accepted[d] else 0.0) for ch in CHANNELS} for d in all_days}
    used = [ch for ch in CHANNELS if any(data[d][ch][0] for d in all_days)]
    holidays = {d for (d,) in db.execute(select(MerchantDay.date).where(MerchantDay.is_holiday == 1).distinct())}
    incidents, by_channel = defaultdict(list), {}
    for i in db.scalars(select(Incident).where(Incident.id.like("INC-%"))):
        incidents[i.start_date].append(i.id)
        d0 = i.start_date
        while d0 <= i.end_date:                       # every day of the incident, on its channel
            by_channel[(d0, i.id.rsplit("-", 1)[-1].lower())] = i.id
            d0 = (date.fromisoformat(d0) + timedelta(days=1)).isoformat()
    series = []
    for ch in used:
        pts = []
        for d in shown:
            others = [share[o][ch] for o in all_days if o != d and accepted[o] >= MIN_DAY_TOTAL]
            z = robust_z(share[d][ch], others) if accepted[d] >= MIN_DAY_TOTAL else 0.0
            s = rarity(z)
            inc = by_channel.get((d, ch))
            r = max(radius(s), radius(ALERT)) if inc else radius(s)
            n, acc, val = data[d][ch]
            pts.append({"date": d, "payments": n, "accepted": acc, "value_dzd": round(val),
                        "acceptance": round(acc / n, 3) if n else None, "share": round(share[d][ch], 4),
                        "usual_share": round(median(others), 4) if len(others) >= 5 else None,
                        "rarity": s, "radius": r, "direction": "up" if z > 0 else "down" if z < 0 else "",
                        "unusual": s >= ALERT or bool(inc), "incident": inc})
        series.append({"channel": ch, "label": LABELS[lang][ch], "points": pts})
    unknown = [{"date": d, "payments": data[d]["unknown"][0]} for d in shown if data[d]["unknown"][0]]
    return {"scope": category or "all", "categories": [{"key": c, "merchants": len(ms)} for c, ms in cats.items()],
            "days": [{"date": d, "payments": totals[d], "holiday": d in holidays, "incidents": incidents.get(d, [])}
                     for d in shown],
            "alert_radius": radius(ALERT), "channels": series, "unknown_channel": unknown,
            "insights": insights(series, data, all_days, lang)}


def insights(series: list[dict], data: dict, all_days: list[str], lang: str) -> list[str]:
    """Which channel to focus on, in plain words: value, growth, acceptance, unusual days."""
    T, out = TXT[lang], []
    if not series:
        return out
    label = {s["channel"]: s["label"] for s in series}
    value = {ch: sum(p["value_dzd"] for p in s["points"]) for ch, s in ((s["channel"], s) for s in series)}
    total_v = sum(value.values()) or 1
    top = max(value, key=value.get)
    fmt = lambda x: f"{x:,.0f}".replace(",", " ")  # noqa: E731
    out.append(T["value"].format(ch=label[top], pct=round(100 * value[top] / total_v), v=fmt(value[top])))
    last, prev = all_days[-7:], all_days[-14:-7]
    if len(prev) == 7:
        change = {}
        for ch in label:
            a, b = sum(data[d][ch][0] for d in last), sum(data[d][ch][0] for d in prev)
            if b >= 20:
                change[ch] = (a - b) / b
        if change:
            up, down = max(change, key=change.get), min(change, key=change.get)
            if change[up] > 0.05:
                out.append(T["growth"].format(ch=label[up], sign="+", pct=round(100 * change[up])))
            if change[down] < -0.05:
                out.append(T["decline"].format(ch=label[down], pct=round(100 * change[down])))
    acc = {}
    for s in series:
        n = sum(p["payments"] for p in s["points"])
        if n >= 50:
            acc[s["channel"]] = sum(p["accepted"] for p in s["points"]) / n
    if acc:
        low = min(acc, key=acc.get)
        n_all = sum(p["payments"] for s in series for p in s["points"]) or 1
        net = sum(p["accepted"] for s in series for p in s["points"]) / n_all
        out.append(T["accept"].format(ch=label[low], pct=round(100 * acc[low]), net=round(100 * net)))
    hits = sorted(((p["rarity"], s, p) for s in series for p in s["points"] if p["unusual"]), key=lambda x: -x[0])
    for s_, s, p in hits[:3]:
        if p.get("incident"):
            out.append(T["incident"].format(ch=s["label"], day=p["date"], inc=p["incident"],
                                            share=round(100 * p["share"]), usual=round(100 * (p["usual_share"] or 0))))
            continue
        out.append(T["unusual"].format(ch=s["label"], day=p["date"], share=round(100 * p["share"]),
                                       usual=round(100 * (p["usual_share"] or 0)),
                                       dir=T["above"] if p["direction"] == "up" else T["below"],
                                       odds=fmt(round(10 ** s_))))
    if not hits:
        out.append(T["none"])
    return out
