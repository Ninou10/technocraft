"""Next best action for every item of the priority queue (spec E3; design: docs/business/E3_next_best_action.md).

For each queue item (network incident INC-..., merchant episode MER-...-E..., rule anomaly RULE-..., life-cycle watch
LIFE-MER-...) this module says WHO acts, WHAT first, BY WHEN, WHY, and whether the problem has RECOVERED since, read
from the merchant-days scored after the item. It only reads results: transactions, is_anomaly, scores and the
submission are never changed. Texts are fixed templates filled with computed numbers (no generated text, no external
service), in English or French, and checked for forbidden wording.

`recommend()` is pure (plain dicts in, dict out) so it is unit-tested without data; `routers/recommendations.py`
loads the rows from the database.
"""
from __future__ import annotations

from statistics import median

LEVELS = ("CRITICAL", "HIGH", "MEDIUM", "LOW")
LEVEL_FROM = ((80.0, "CRITICAL"), (60.0, "HIGH"), (40.0, "MEDIUM"), (0.0, "LOW"))  # priority score bands (D-49)

# Deadlines by level (E3 doc s3): (acknowledge, first action) in minutes and default contact. Proposal: SATIM's real
# service levels replace these values.
SLA_BY_LEVEL = {"CRITICAL": (15, 60, "phone"), "HIGH": (60, 240, "email"),
                "MEDIUM": (480, 1440, "daily_list"), "LOW": (None, None, "digest")}
# A rule anomaly is a terminal-configuration check, not an outage: whatever its level, it goes to the daily list
# (first action next business day) instead of a 15-minute phone call. Its level is shown unchanged.
RULE_SLA = (None, 1440, "daily_list")
URGENT_DZD_PER_HOUR = 20_000.0      # M5: money at risk per hour that forces a first action within 1 h
RECURRENCE_STEP_UP = 2              # M2: earlier episodes of the merchant in the 7 days before -> technician visit
RECURRENCE_DAYS = 7
LONG_INTERRUPTION_DAYS = 3          # M3
RECOVERED_SHARE = 0.8               # network item: share of member merchants that must have recovered
RECOVERED_COUNT_SHARE = 0.8         # drops: a day with >= 80% of the usual payment count is a normal day
RESOLVED_AFTER_DAYS = 2             # 2 normal days in a row = RESOLVED, 1 = RECOVERING
LOW_TRUST_REFERENCES = {"category_peers", "blend_peers", "no_history"}

FORBIDDEN = ["fraud", "fraude", "frauduleu", "suspicious", "suspect", "suspicion", "criminal", "criminel", "launder",
             "blanchiment", "poisson", "z-score", "p-value"]

DROP_FAMILY = {"INTERRUPTION", "DROP_VOLUME", "PARTIAL_OUTAGE", "CHANNEL_DROP"}
DECLINE_FAMILY = {"SPIKE_DECLINED", "CHANNEL_DECLINED", "CHANNEL_OUTAGE"}
TERMINAL_FAMILY = DROP_FAMILY | {"SPIKE_DECLINED", "CHANNEL_DECLINED"}
RULE_TYPES = {"CONTACTLESS_OVER_LIMIT", "FOOD_AMOUNT_OVER_LIMIT"}

# Playbook. S5 actions are the pipeline's FIRST_ACTION sentences word for word (so "Do first" and the card agree),
# with an ID and a French version.
PLAYBOOK = {
    "CHANNEL_OUTAGE": ("A01", "satim_ops",
                       "SATIM operations: check the {channel} channel (gateway / switch) for all affected merchants at once.",
                       "Opérations SATIM : vérifier le canal {channel} (passerelle / commutateur) pour tous les commerçants touchés en une seule fois."),
    "INTERRUPTION": ("A02", "acquiring_bank", "Acquiring bank: call the merchant and check the terminal / connection.",
                     "Banque acquéreuse : appeler le commerçant et vérifier le terminal / la connexion."),
    "DROP_VOLUME": ("A03", "acquiring_bank",
                    "Acquiring bank: check the terminal and whether the merchant is still operating normally.",
                    "Banque acquéreuse : vérifier le terminal et que le commerçant fonctionne toujours normalement."),
    "PARTIAL_OUTAGE": ("A04", "acquiring_bank", "Acquiring bank: check when the terminal / connection stopped during the day.",
                       "Banque acquéreuse : vérifier à quelle heure le terminal / la connexion s'est arrêté(e) dans la journée."),
    "SPIKE_DECLINED": ("A05", "acquiring_bank", "Acquiring bank: look at the decline codes of the merchant's payments.",
                       "Banque acquéreuse : examiner les codes de refus des paiements du commerçant."),
    "CHANNEL_DECLINED": ("A06", "acquiring_bank", "Acquiring bank: look at the decline codes on the affected channel.",
                         "Banque acquéreuse : examiner les codes de refus sur le canal concerné."),
    "CHANNEL_DROP": ("A07", "acquiring_bank", "Acquiring bank: check the merchant's equipment for that channel.",
                     "Banque acquéreuse : vérifier l'équipement du commerçant pour ce canal."),
    "SPIKE_AMOUNT": ("A08", "acquiring_bank",
                     "Acquiring bank: confirm a price change or an amount entry error with the merchant.",
                     "Banque acquéreuse : confirmer avec le commerçant un changement de prix ou une erreur de saisie du montant."),
    "ATYPICAL_SURGE": ("A09", "acquiring_bank",
                       "Acquiring bank: check for repeated postings or a terminal replaying payments.",
                       "Banque acquéreuse : vérifier des enregistrements répétés ou un terminal qui rejoue des paiements."),
    "CANCELLATION_SPIKE": ("A10", "acquiring_bank", "Acquiring bank: ask the merchant why payments are being cancelled.",
                           "Banque acquéreuse : demander au commerçant pourquoi des paiements sont annulés."),
    "REFUND_SPIKE": ("A11", "acquiring_bank", "Acquiring bank: ask the merchant why refunds are rising.",
                     "Banque acquéreuse : demander au commerçant pourquoi les remboursements augmentent."),
    "UNUSUAL_HOURS": ("A12", "analyst", "Watch: payments at unusual hours; no action unless it repeats.",
                      "Surveiller : paiements à des heures inhabituelles ; aucune action sauf si cela se répète."),
    "CONTACTLESS_OVER_LIMIT": ("A20", "acquiring_bank",
                               "Acquiring bank: check the merchant's contactless terminal limit (payments above 2,500 DZD).",
                               "Banque acquéreuse : vérifier le plafond sans contact du terminal du commerçant (paiements au-dessus de 2 500 DZD)."),
    "FOOD_AMOUNT_OVER_LIMIT": ("A21", "acquiring_bank",
                               "Acquiring bank: confirm the food payment amount with the merchant (entry error?).",
                               "Banque acquéreuse : confirmer le montant du paiement alimentaire avec le commerçant (erreur de saisie ?)."),
}
STEP_UP = ("A13", "acquiring_bank",
           "Acquiring bank: send a technician or replace the terminal: the problem came back {k} times in 7 days.",
           "Banque acquéreuse : envoyer un technicien ou remplacer le terminal : le problème est revenu {k} fois en 7 jours.")
CHURN = ("A30", "merchant_relations",
         "Merchant relations: call the merchant about their activity ({detail}).",
         "Relations commerçants : appeler le commerçant au sujet de son activité ({detail}).")
NETWORK_RULE = ("A22", "satim_ops",
                "SATIM: decide whether the {rule} applies to this network before any merchant is contacted: {finding}",
                "SATIM : décider si la {rule} s'applique à ce réseau avant de contacter un commerçant : {finding}")
RULE_NAME = {"en": {"CONTACTLESS": "contactless cap of 2,500 DZD", "FOOD": "food payment limit of 25,000 DZD"},
             "fr": {"CONTACTLESS": "règle du plafond sans contact de 2 500 DZD",
                    "FOOD": "règle de la limite de 25 000 DZD pour l'alimentation"}}
ONBOARDING = ("A31", "acquiring_bank",
              "Acquiring bank: check the new merchant's terminal set-up; no alarm call ({detail}).",
              "Banque acquéreuse : vérifier l'installation du terminal du nouveau commerçant ; pas d'appel d'alerte ({detail}).")

OWNER_LABEL = {"en": {"satim_ops": "SATIM operations", "acquiring_bank": "Acquiring bank",
                      "merchant_relations": "Merchant relations", "analyst": "Analyst (watch)"},
               "fr": {"satim_ops": "Opérations SATIM", "acquiring_bank": "Banque acquéreuse",
                      "merchant_relations": "Relations commerçants", "analyst": "Analyste (surveillance)"}}
CHANNEL_LABEL = {"en": {"ecom": "E-commerce", "pos": "POS terminal", "app": "Mobile App", "nfc": "Contactless / NFC"},
                 "fr": {"ecom": "E-commerce", "pos": "TPE", "app": "Application mobile", "nfc": "Sans contact / NFC"}}

TXT = {
    "en": {
        "priority": "Priority {score}/100 ({level}).",
        "network": "{n} merchants hit on the same channel at the same time: one ticket instead of {n} calls.",
        "still": "Still not back to normal on the last complete day ({day}).",
        "recurring": "Came back {k} times in the 7 days before: a call alone did not fix it.",
        "long": "No payments for {d} days: ask whether the merchant has stopped trading.",
        "holiday": "Public holiday: activity can be low for a normal reason.",
        "new_ref": "Few days of history for this merchant: its usual level is estimated from similar shops.",
        "verify": "Verify first: open the day's transactions before contacting anyone.",
        "money": "About {dzd} DZD of payments at risk per hour: act within 1 hour.",
        "rule": "A payment rule was exceeded ({detail}); this is a configuration check, not an outage.",
        "rule_days": "Fired on {n} days ({a} to {b}): one check of this terminal covers all of them.",
        "rule_sla": "Configuration check: handled in the daily list, not an emergency call.",
        "rule_network": "The same rule fires at {m} merchants: wait for SATIM's decision on the rule ({nid}) before contacting this merchant's bank.",
        "net_rule": "One network decision instead of {m} separate terminal checks.",
        "lifecycle": "{detail}.",
        "ack": "acknowledge within {a}", "act": "act within {b}", "digest": "weekly review (digest)",
        "esc_crit": "Not acknowledged within 15 min: shift lead. Not back to normal within 2 h: operations manager.",
        "esc_high": "Not acknowledged within 1 h: shift lead. Not back to normal by the next day: operations manager.",
        "esc_med": "Not handled by the next business day: shift lead.",
        "esc_low": "No escalation: reviewed in the weekly digest; it moves up if it repeats.",
        "res_drop": "Resolved when the merchant takes at least 80% of its usual number of payments for {k} full days.",
        "res_decline": "Resolved when the rejection rate is back near its usual level for {k} full days.",
        "res_network": "Resolved when at least 80% of the {n} merchants are back to normal for {k} full days.",
        "res_other": "Resolved when the merchant's activity is back inside its usual range for {k} full days.",
        "res_rule": "Resolved when no payment exceeds the rule for {k} full days.",
        "res_life": "Resolved when the merchant's payments are back to their usual level.",
        "msg": "[{level}] {who}: {what}, {when}.{detail} Requested action: {action} Deadline: {deadline}.",
        "ev_count": "On {d}, {m} took {x} {pay} vs about {r} usually ({p}% of its usual level).",
        "ev_gap": "On {d}, the longest stretch without any payment at {m} was {x} h vs {r} h usually: check what happened then.",
        "ev_declined": "On {d}, {m} had {p}% of its payments rejected vs {r}% usually ({n} of {t} payments).",
        "ev_amount": "On {d}, the median payment at {m} was {x} DZD vs {r} DZD usually.",
        "ev_surge": "On {d}, {m} took {x} {pay} vs about {r} usually ({p}% more than usual).",
        "ev_cancel": "On {d}, {p}% of the payments at {m} were cancelled vs {r}% usually.",
        "ev_refund": "On {d}, {p}% of the payments at {m} were refunded vs {r}% usually.",
        "ev_members": "Merchants concerned: {ids}.",
        "ev_more": " and {k} more",
        "min": "{m} min", "h": "{h} h", "day1": "1 business day", "days": "{d} days",
        "span1": "on {a}", "span": "from {a} to {b}",
    },
    "fr": {
        "priority": "Priorité {score}/100 ({level}).",
        "network": "{n} commerçants touchés sur le même canal au même moment : un seul ticket au lieu de {n} appels.",
        "still": "Toujours pas revenu à la normale le dernier jour complet ({day}).",
        "recurring": "Revenu {k} fois dans les 7 jours précédents : un appel seul ne l'a pas réglé.",
        "long": "Aucun paiement depuis {d} jours : demander si le commerçant a cessé son activité.",
        "holiday": "Jour férié : une activité faible peut avoir une raison normale.",
        "new_ref": "Peu d'historique pour ce commerçant : son niveau habituel est estimé à partir de commerces similaires.",
        "verify": "Vérifier d'abord : ouvrir les transactions du jour avant de contacter qui que ce soit.",
        "money": "Environ {dzd} DZD de paiements à risque par heure : agir dans l'heure.",
        "rule": "Une règle de paiement a été dépassée ({detail}) ; c'est une vérification de configuration, pas une panne.",
        "rule_days": "Déclenchée sur {n} jours (du {a} au {b}) : une seule vérification de ce terminal les couvre tous.",
        "rule_sla": "Vérification de configuration : traitée dans la liste du jour, pas un appel d'urgence.",
        "rule_network": "La même règle se déclenche chez {m} commerçants : attendre la décision de SATIM sur la règle ({nid}) avant de contacter la banque de ce commerçant.",
        "net_rule": "Une seule décision réseau au lieu de {m} vérifications de terminal séparées.",
        "lifecycle": "{detail}.",
        "ack": "prendre en charge sous {a}", "act": "agir sous {b}", "digest": "revue hebdomadaire (synthèse)",
        "esc_crit": "Non pris en charge sous 15 min : chef d'équipe. Pas revenu à la normale sous 2 h : responsable des opérations.",
        "esc_high": "Non pris en charge sous 1 h : chef d'équipe. Pas revenu à la normale le lendemain : responsable des opérations.",
        "esc_med": "Non traité le jour ouvré suivant : chef d'équipe.",
        "esc_low": "Pas d'escalade : revu dans la synthèse hebdomadaire ; il remonte s'il se répète.",
        "res_drop": "Résolu quand le commerçant reçoit au moins 80 % de son nombre habituel de paiements pendant {k} jours complets.",
        "res_decline": "Résolu quand le taux de refus revient près de son niveau habituel pendant {k} jours complets.",
        "res_network": "Résolu quand au moins 80 % des {n} commerçants sont revenus à la normale pendant {k} jours complets.",
        "res_other": "Résolu quand l'activité du commerçant revient dans sa plage habituelle pendant {k} jours complets.",
        "res_rule": "Résolu quand aucun paiement ne dépasse la règle pendant {k} jours complets.",
        "res_life": "Résolu quand les paiements du commerçant reviennent à leur niveau habituel.",
        "msg": "[{level}] {who} : {what}, {when}.{detail} Action demandée : {action} Échéance : {deadline}.",
        "ev_count": "Le {d}, {m} a reçu {x} {pay} contre environ {r} habituellement ({p} % de son niveau habituel).",
        "ev_gap": "Le {d}, la plus longue période sans paiement chez {m} a duré {x} h contre {r} h habituellement : vérifier ce qui s'est passé à ce moment.",
        "ev_declined": "Le {d}, {p} % des paiements de {m} ont été refusés contre {r} % habituellement ({n} sur {t} paiements).",
        "ev_amount": "Le {d}, le paiement médian chez {m} était de {x} DZD contre {r} DZD habituellement.",
        "ev_surge": "Le {d}, {m} a reçu {x} {pay} contre environ {r} habituellement ({p} % de plus que d'habitude).",
        "ev_cancel": "Le {d}, {p} % des paiements de {m} ont été annulés contre {r} % habituellement.",
        "ev_refund": "Le {d}, {p} % des paiements de {m} ont été remboursés contre {r} % habituellement.",
        "ev_members": "Commerçants concernés : {ids}.",
        "ev_more": " et {k} autres",
        "min": "{m} min", "h": "{h} h", "day1": "1 jour ouvré", "days": "{d} jours",
        "span1": "le {a}", "span": "du {a} au {b}",
    },
}
LEVEL_LABEL = {"en": {"CRITICAL": "CRITICAL", "HIGH": "HIGH", "MEDIUM": "MEDIUM", "LOW": "LOW"},
               "fr": {"CRITICAL": "CRITIQUE", "HIGH": "ÉLEVÉ", "MEDIUM": "MOYEN", "LOW": "FAIBLE"}}


def _lang(lang: str) -> str:
    return lang if lang in TXT else "en"


def level_of(item: dict) -> str:
    """The item's level: its stored criticality, else from its 0-100 priority score."""
    crit = str(item.get("criticality") or "").upper()
    if crit in LEVELS:
        return crit
    score = float(item.get("severity") or 0.0)
    return next(name for low, name in LEVEL_FROM if score >= low)


def kind_of(item_id: str, lifecycle: str = "") -> str:
    if item_id.startswith("INC-"):
        return "network"
    if item_id.startswith(("RULE-", "NET-")):
        return "rule"
    if item_id.startswith("LIFE-"):
        return "onboarding" if lifecycle == "NEW_MERCHANT_PROFILE" else "churn"
    return "merchant"


def _duration(minutes: int | None, lang: str) -> str:
    T = TXT[lang]
    if minutes is None:
        return ""
    if minutes < 60:
        return T["min"].format(m=minutes)
    if minutes < 1440:
        return T["h"].format(h=round(minutes / 60))
    return T["day1"] if minutes == 1440 else T["days"].format(d=round(minutes / 1440))


def _fmt_dzd(x: float, lang: str) -> str:
    return f"{x:,.0f}".replace(",", " ")      # same format as the engine's texts (76 372 DZD) in both languages


def normal_day(day: dict, family: str) -> bool:
    """Does this merchant-day pass the recovery test of the item's family? (E3 doc s4)"""
    if day.get("is_anomaly"):
        return False
    if family in DROP_FAMILY:
        exp = day.get("expected_count")
        return not exp or (day.get("tx_count") or 0) >= RECOVERED_COUNT_SHARE * exp
    if family in DECLINE_FAMILY:
        rate, ref = day.get("declined_rate"), day.get("ref_declined_rate")
        return rate is None or ref is None or rate <= max(2 * ref, ref + 0.05)
    return True


def _streak(days_after: list[dict], family: str, rule_dates: set[str] | None) -> tuple[int, bool]:
    """Normal days in a row right after the item, and whether the latest day is still failing."""
    days_after = sorted(days_after, key=lambda d: d["date"])
    if not days_after:
        return 0, False
    ok = [(d["date"] not in rule_dates) if rule_dates is not None else normal_day(d, family) for d in days_after]
    streak = 0
    for v in ok:
        if not v:
            break
        streak += 1
    return streak, not ok[-1]


def recovery(item: dict, family: str, days_by_merchant: dict[str, list[dict]], data_end: str | None,
             rule_dates: dict[str, set[str]] | None = None) -> tuple[str, int]:
    """OPEN / RECOVERING / RESOLVED / STILL_FAILING from the merchant-days AFTER the item's last day."""
    end = item.get("end_date") or ""
    merchants = item.get("merchant_ids") or []
    if not merchants or not data_end or end >= data_end:
        return "OPEN", 0
    streaks, failing = [], 0
    for m in merchants:
        after = [d for d in days_by_merchant.get(m, []) if end < d["date"] <= data_end]
        s, still = _streak(after, family, None if rule_dates is None else rule_dates.get(m, set()))
        streaks.append(s)
        failing += int(still and s == 0)
    need = max(1, int(round(RECOVERED_SHARE * len(merchants)))) if len(merchants) > 1 else 1
    resolved = sum(s >= RESOLVED_AFTER_DAYS for s in streaks)
    started = sum(s >= 1 for s in streaks)
    typical = int(sorted(streaks)[len(streaks) // 2])
    if resolved >= need:
        return "RESOLVED", typical
    if started >= need:
        return "RECOVERING", typical
    if failing:
        return "STILL_FAILING", typical
    return "OPEN", typical


def _num(x, digits: int, lang: str) -> str:
    s = f"{x:,.{digits}f}".replace(",", " ")
    return s.replace(".", ",") if lang == "fr" else s


def _pct(x) -> str:
    return f"{100 * x:.0f}"


PAYMENT_WORD = {"en": ("payment", "payments"), "fr": ("paiement", "paiements")}


def _pay(n, lang: str) -> str:
    return PAYMENT_WORD[lang][0 if abs(n or 0) <= 1 and lang == "fr" or (n or 0) == 1 else 1]


def evidence(typ: str, merchant: str, window: list[dict], lang: str) -> str:
    """One sentence with the STORED numbers of the item's worst day (observed vs usual, the same values as the
    anomaly page); empty when they are missing."""
    T = TXT[lang]
    days = [d for d in window if d.get("is_anomaly")] or list(window)
    if not days:
        return ""
    cat = next((d.get("category") for d in days if d.get("category")), "")
    m = f"{merchant} ({cat})" if cat else merchant
    try:
        if typ in ("INTERRUPTION", "DROP_VOLUME", "CHANNEL_DROP"):
            d = min(days, key=lambda d: (d.get("tx_count") or 0) / (d.get("expected_count") or 1))
            if d.get("expected_count"):
                return T["ev_count"].format(d=d["date"], m=m, x=d.get("tx_count") or 0, pay=_pay(d.get("tx_count"), lang), r=_num(d["expected_count"], 0, lang),
                                            p=_pct((d.get("tx_count") or 0) / d["expected_count"]))
        elif typ == "PARTIAL_OUTAGE":
            d = max(days, key=lambda d: d.get("max_gap_hours") or 0)
            if d.get("max_gap_hours") is not None and d.get("ref_max_gap_hours") is not None:
                return T["ev_gap"].format(d=d["date"], m=m, x=_num(d["max_gap_hours"], 1, lang),
                                          r=_num(d["ref_max_gap_hours"], 1, lang))
        elif typ in ("SPIKE_DECLINED", "CHANNEL_DECLINED", "CHANNEL_OUTAGE"):
            d = max(days, key=lambda d: d.get("declined_rate") or 0)
            if d.get("declined_rate") is not None and d.get("ref_declined_rate") is not None:
                return T["ev_declined"].format(d=d["date"], m=m, p=_pct(d["declined_rate"]), r=_pct(d["ref_declined_rate"]),
                                               n=d.get("n_declined") or 0, t=d.get("tx_count") or 0)
        elif typ in ("SPIKE_AMOUNT", "AMOUNT_DROP"):
            d = max(days, key=lambda d: abs((d.get("amount_median") or 0) - (d.get("ref_amount_median") or 0)))
            if d.get("amount_median") is not None and d.get("ref_amount_median") is not None:
                return T["ev_amount"].format(d=d["date"], m=m, x=_num(d["amount_median"], 0, lang),
                                             r=_num(d["ref_amount_median"], 0, lang))
        elif typ == "ATYPICAL_SURGE":
            d = max(days, key=lambda d: (d.get("tx_count") or 0) / (d.get("expected_count") or 1))
            if d.get("expected_count"):
                return T["ev_surge"].format(d=d["date"], m=m, x=d.get("tx_count") or 0, pay=_pay(d.get("tx_count"), lang), r=_num(d["expected_count"], 0, lang),
                                            p=_pct((d.get("tx_count") or 0) / d["expected_count"] - 1))
        elif typ == "CANCELLATION_SPIKE":
            d = max(days, key=lambda d: d.get("cancelled_rate") or 0)
            if d.get("cancelled_rate") is not None and d.get("ref_cancelled_rate") is not None:
                return T["ev_cancel"].format(d=d["date"], m=m, p=_pct(d["cancelled_rate"]), r=_pct(d["ref_cancelled_rate"]))
        elif typ == "REFUND_SPIKE":
            d = max(days, key=lambda d: d.get("refunded_rate") or 0)
            if d.get("refunded_rate") is not None and d.get("ref_refunded_rate") is not None:
                return T["ev_refund"].format(d=d["date"], m=m, p=_pct(d["refunded_rate"]), r=_pct(d["ref_refunded_rate"]))
    except (TypeError, ValueError, ZeroDivisionError, KeyError):
        return ""
    return ""


def members_line(merchants: list[str], lang: str, shown: int = 8) -> str:
    T = TXT[lang]
    more = T["ev_more"].format(k=len(merchants) - shown) if len(merchants) > shown else ""
    return T["ev_members"].format(ids=", ".join(merchants[:shown]) + more)


def check_wording(texts: list[str]) -> None:
    low = " ".join(texts).lower()
    bad = [w for w in FORBIDDEN if w in low]
    if bad:
        raise ValueError(f"forbidden wording in a recommendation: {bad}")


def recommend(item: dict, *, lang: str = "en", days_by_merchant: dict[str, list[dict]] | None = None,
              data_end: str | None = None, earlier_episodes: int = 0, lifecycle: dict | None = None,
              rule_dates: dict[str, set[str]] | None = None, similar: dict | None = None,
              type_label: str = "", rank: int | None = None) -> dict:
    """Next best action for one queue item.

    item: Incident-like dict (id, start_date, end_date, merchants, days, anomaly_type, criticality, severity,
          impact_dzd, root_cause, merchant_ids: list, network_channel) or a LIFE- item (id, merchant_ids, lifecycle...).
    days_by_merchant: merchant-days of the item's merchants (dicts with date, is_anomaly, tx_count, expected_count,
          declined_rate, ref_declined_rate, is_holiday, reference_source).
    earlier_episodes: episodes of the merchant that started in the 7 days before this one.
    lifecycle: {"lifecycle", "lifecycle_status", "lifecycle_detail"} of the merchant (LIFE- items, onboarding check).
    rule_dates: for RULE- items, merchant -> dates on which the same rule fired.
    """
    lang = _lang(lang)
    T = TXT[lang]
    days_by_merchant = days_by_merchant or {}
    iid = item["id"]
    life = lifecycle or {}
    kind = kind_of(iid, life.get("lifecycle", ""))
    typ = item.get("anomaly_type") or ""
    merchants = list(item.get("merchant_ids") or [])
    level = level_of(item)
    reasons: list[str] = []
    verify_first = False

    # ---- scope (S1-S5) ----
    if kind in ("churn", "onboarding"):
        status_level = {"STOPPED": "HIGH", "AT_RISK": "MEDIUM", "NEW": "LOW"}
        level = status_level.get(str(life.get("lifecycle_status") or ""), "LOW")
        aid, owner, en, fr = CHURN if kind == "churn" else ONBOARDING
        detail = str(life.get("lifecycle_detail") or "")
        action = (en if lang == "en" else fr).format(detail=detail)
        reasons.append(T["lifecycle"].format(detail=detail[:1].upper() + detail[1:]) if detail else "")
        family = "LIFE"
    else:
        aid, owner, en, fr = PLAYBOOK.get(typ, PLAYBOOK["DROP_VOLUME"])
        chan = str(item.get("network_channel") or "")
        action = (en if lang == "en" else fr).format(channel=CHANNEL_LABEL[lang].get(chan, chan) or "")
        family = typ
        score = float(item.get("severity") or 0.0)
        reasons.append(T["priority"].format(score=round(score), level=LEVEL_LABEL[lang][level]))
        if kind == "network":
            n = int(item.get("merchants") or len(merchants))
            reasons.append(T["network"].format(n=n))
            if item.get("root_cause"):
                reasons.append(str(item["root_cause"]).rstrip(".") + ".")
        if kind == "rule":
            reasons.append(T["rule"].format(detail=str(item.get("root_cause") or typ)))

    # ---- modifiers (M1-M5) ----
    ack, act, contact = SLA_BY_LEVEL[level]
    if kind == "rule" and level != "LOW":                 # configuration check: daily list, level shown unchanged
        ack, act, contact = RULE_SLA
        reasons.append(T["rule_sla"])
    member_days = [d for m in merchants for d in days_by_merchant.get(m, [])]
    window = [d for d in member_days if item.get("start_date", "") <= d["date"] <= item.get("end_date", "")]
    status, normal_after = ("OPEN", 0)
    if kind not in ("churn", "onboarding"):
        status, normal_after = recovery(item, family, days_by_merchant, data_end,
                                        rule_dates if kind == "rule" else None)
    last_day = data_end or ""
    ongoing = status in ("OPEN", "STILL_FAILING") and (item.get("end_date") == last_day or status == "STILL_FAILING")
    if kind != "rule" and kind not in ("churn", "onboarding") and ongoing and level in ("CRITICAL", "HIGH"):   # M1
        contact = "phone"
        act = max(30, act // 2) if act else act
        reasons.append(T["still"].format(day=last_day))
    if kind == "merchant" and typ in TERMINAL_FAMILY and earlier_episodes >= RECURRENCE_STEP_UP:              # M2
        aid, owner, en, fr = STEP_UP
        action = (en if lang == "en" else fr).format(k=earlier_episodes)
        reasons.append(T["recurring"].format(k=earlier_episodes))
    ev = evidence(typ, merchants[0], window, lang) if kind == "merchant" and len(merchants) == 1 else ""
    if ev:
        reasons.insert(1, ev)
    if kind == "network" and merchants:
        reasons.append(members_line(merchants, lang))
    n_days = int(item.get("days") or 0) if kind == "merchant" else 0
    if typ == "INTERRUPTION" and n_days >= LONG_INTERRUPTION_DAYS:                                            # M3
        reasons.append(T["long"].format(d=n_days))
    if kind in ("merchant", "rule"):                                                                          # M4
        if any(d.get("is_holiday") for d in window):
            verify_first = True
            reasons.append(T["holiday"])
        if any(str(d.get("reference_source") or "") in LOW_TRUST_REFERENCES for d in window) \
                or life.get("lifecycle") == "NEW_MERCHANT_PROFILE":
            verify_first = True
            reasons.append(T["new_ref"])
        if verify_first:
            reasons.append(T["verify"])
    n_dates = len({d["date"] for d in window}) or max(1, int(item.get("days") or 1) // max(1, len(merchants)))
    dzd_per_hour = 0.0 if kind in ("rule", "churn", "onboarding") else float(item.get("impact_dzd") or 0.0) / n_dates / 24
    if dzd_per_hour >= URGENT_DZD_PER_HOUR and level != "LOW":                                                # M5
        act = min(act or 60, 60)
        ack = min(ack or 15, 15)
        reasons.append(T["money"].format(dzd=_fmt_dzd(round(dzd_per_hour, -2), lang)))

    # ---- texts ----
    if ack is None and act is None:
        deadline = T["digest"]
    else:
        deadline = ", ".join(x for x in (T["ack"].format(a=_duration(ack, lang)) if ack else "",
                                         T["act"].format(b=_duration(act, lang)) if act else "") if x)
    esc = T[{"CRITICAL": "esc_crit", "HIGH": "esc_high", "MEDIUM": "esc_med", "LOW": "esc_low"}[level]]
    if kind == "network":
        resolved_when = T["res_network"].format(n=len(merchants) or item.get("merchants", 0), k=RESOLVED_AFTER_DAYS)
    elif kind == "rule":
        resolved_when = T["res_rule"].format(k=RESOLVED_AFTER_DAYS)
    elif kind in ("churn", "onboarding"):
        resolved_when = T["res_life"]
    elif typ in DROP_FAMILY:
        resolved_when = T["res_drop"].format(k=RESOLVED_AFTER_DAYS)
    elif typ in DECLINE_FAMILY:
        resolved_when = T["res_decline"].format(k=RESOLVED_AFTER_DAYS)
    else:
        resolved_when = T["res_other"].format(k=RESOLVED_AFTER_DAYS)
    a, b = item.get("start_date", ""), item.get("end_date", "")
    when = "" if not a else (T["span1"].format(a=a) if a == b else T["span"].format(a=a, b=b))
    who = (", ".join(merchants[:3]) + ("…" if len(merchants) > 3 else "")) if merchants else ""
    cat = next((d.get("category") for d in window if d.get("category")), "")
    if len(merchants) == 1 and cat:
        who = f"{merchants[0]} ({cat})"
    message = T["msg"].format(level=LEVEL_LABEL[lang][level], who=who, what=type_label or typ or kind,
                              when=when, detail=(" " + ev) if ev else "", action=action, deadline=deadline).replace(" , .", ".").replace(", .", ".")
    reasons = [r for r in reasons if r]
    check_wording([action, message, resolved_when, esc, *reasons])
    return {"item_id": iid, "rank": rank, "kind": kind, "action_id": aid, "action": action, "owner": owner,
            "owner_label": OWNER_LABEL[lang][owner], "level": level, "contact": contact, "ack_minutes": ack,
            "act_minutes": act, "deadline_label": deadline, "escalation": esc, "verify_first": verify_first,
            "reasons": reasons, "message": message, "resolved_when": resolved_when, "status": status,
            "normal_days_after": normal_after, "dzd_per_hour": round(dzd_per_hour), "similar": similar,
            "merchant_ids": merchants, "start_date": a, "end_date": b}


def similar_cases(durations: list[int]) -> dict | None:
    """{n, median_days} of past episodes of the same type (Stage B), None when there are none."""
    durations = [int(x) for x in durations if x]
    return {"n": len(durations), "median_days": float(median(durations))} if durations else None


STATUS_ORDER = {"STILL_FAILING": 0, "OPEN": 1, "RECOVERING": 2, "RESOLVED": 3}
CONTACT_ORDER = {"phone": 0, "email": 1, "daily_list": 2, "digest": 3}


def sort_key(rec: dict) -> tuple:
    """Open items first, then by how urgently someone must act (phone, e-mail, daily list, digest), queue order
    inside; LIFE- items after the queue items; resolved items last."""
    resolved = rec["status"] == "RESOLVED"
    life = rec["kind"] in ("churn", "onboarding")
    return (resolved, life, CONTACT_ORDER.get(rec.get("contact"), 9),
            rec["rank"] if rec["rank"] is not None else 10**9, rec["item_id"])


# ---- rule anomalies: one card per merchant and rule, one network decision when the rule fires network-wide ----

def canonical_id(item_id: str) -> str:
    """The card an item belongs to: RULE-CONTACTLESS-MER-1234-20261106 -> RULE-CONTACTLESS-MER-1234 (one card per
    merchant and rule); every other id is its own card. Operator actions are stored under this id."""
    parts = item_id.split("-")
    if item_id.startswith("RULE-") and len(parts) == 5 and parts[-1].isdigit() and len(parts[-1]) == 8:
        return "-".join(parts[:4])
    return item_id


FINDING = {"en": "{share}% of accepted payments of this kind exceed it, at {m} merchants.",
           "fr": "{share} % des paiements acceptés de ce type la dépassent, chez {m} commerçants."}
WORST = {lvl: i for i, lvl in enumerate(LEVELS)}


def group_rule_items(recs: list[dict], findings: dict[str, dict] | None = None, lang: str = "en") -> list[dict]:
    """Merge the per-day RULE- recommendations into one card per merchant and rule (`covers` = the day ids), and add
    one NET-<RULE> decision card for SATIM when the rule fires network-wide (findings: rule prefix -> {share,
    payments, merchants}); the merchant cards then wait in the digest for that decision. Other items unchanged."""
    lang = _lang(lang)
    T = TXT[lang]
    findings = findings or {}
    groups: dict[str, list[dict]] = {}
    out = []
    for r in recs:
        cid = canonical_id(r["item_id"])
        if cid != r["item_id"]:
            groups.setdefault(cid, []).append(r)
        else:
            out.append(r)
    nets: dict[str, list[str]] = {}
    for cid, members in groups.items():
        members = sorted(members, key=lambda x: x["start_date"])
        last = members[-1]                                   # recovery is read after the LAST rule day
        prefix = cid.split("-")[1]
        g = dict(last)
        g.update(item_id=cid, covers=[m["item_id"] for m in members], start_date=members[0]["start_date"],
                 end_date=last["end_date"], level=min((m["level"] for m in members), key=WORST.get),
                 rank=min((m["rank"] for m in members if m["rank"] is not None), default=None))
        a, b, n = g["start_date"], g["end_date"], len(members)
        reasons = [x for x in last["reasons"] if not x.startswith(T["priority"].split("{")[0])]
        if n > 1:
            reasons.insert(1, T["rule_days"].format(n=n, a=a, b=b))
        if prefix in findings:
            nets.setdefault(prefix, []).append(cid)
            g.update(ack_minutes=None, act_minutes=None, contact="digest", deadline_label=T["digest"])
            reasons.append(T["rule_network"].format(m=int(findings[prefix].get("merchants") or 0), nid=f"NET-{prefix}"))
        g["reasons"] = reasons
        out.append(g)
    for prefix, cids in nets.items():
        f = findings[prefix]
        members = [c.split("-", 2)[2] for c in cids]
        aid, owner, en, fr = NETWORK_RULE
        finding = FINDING[lang].format(share=round(100 * float(f.get("share") or 0)), m=int(f.get("merchants") or len(members)))
        action = (en if lang == "en" else fr).format(rule=RULE_NAME[lang].get(prefix, prefix), finding=finding)
        reasons = [T["net_rule"].format(m=len(cids)), T["rule_sla"]]
        ack, act, contact = RULE_SLA
        deadline = T["act"].format(b=_duration(act, lang))
        check_wording([action, *reasons])
        out.append({"item_id": f"NET-{prefix}", "rank": None, "kind": "rule", "action_id": aid, "action": action,
                    "owner": owner, "owner_label": OWNER_LABEL[lang][owner], "level": "HIGH", "contact": contact,
                    "ack_minutes": ack, "act_minutes": act, "deadline_label": deadline,
                    "escalation": T["esc_high"], "verify_first": False, "reasons": reasons,
                    "message": T["msg"].format(level=LEVEL_LABEL[lang]["HIGH"], who="SATIM", detail="", what=RULE_NAME[lang].get(prefix, prefix),
                                               when=T["span"].format(a=min(c["start_date"] for c in out if c["item_id"] in cids),
                                                                     b=max(c["end_date"] for c in out if c["item_id"] in cids)),
                                               action=action, deadline=deadline),
                    "resolved_when": T["res_rule"].format(k=RESOLVED_AFTER_DAYS), "status": "OPEN",
                    "normal_days_after": 0, "dzd_per_hour": 0, "similar": None, "merchant_ids": members,
                    "start_date": "", "end_date": "", "covers": cids})
    return out
