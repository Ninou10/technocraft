"""Platform wording in English and French: labels, formats, report templates, engine explanations, API errors."""
import re
from datetime import date

from fastapi import Request

LANGS = ("en", "fr")

MONTHS = {"en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
          "fr": ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]}

CHANNELS = {
    "en": {"ecom": "E-commerce (CIB / Edahabia)", "pos": "TPE / POS Terminal", "app": "Mobile App", "nfc": "Contactless / NFC",
           "all": "all channels"},
    "fr": {"ecom": "E-commerce (CIB / Edahabia)", "pos": "TPE (terminal de paiement)", "app": "Application mobile",
           "nfc": "Sans contact / NFC", "all": "tous les canaux"},
}
CATEGORIES_FR = {
    "Digital Services & Telecom": "Services numériques & télécoms", "Electronics & Tech": "Électronique & high-tech",
    "Food & Dining": "Restauration", "Groceries & Supermarkets": "Épiceries & supermarchés",
    "Healthcare & Pharmacy": "Santé & pharmacie", "Retail & Apparel": "Commerce & habillement",
    "Travel & Hospitality": "Voyage & hôtellerie",
}
FAMILY = {
    "en": {"low_activity": "drop in activity", "declines": "rise in rejected payments", "high_activity": "surge in activity",
           "amounts": "unusual payment amounts", "cancellations_refunds": "rise in cancellations / refunds"},
    "fr": {"low_activity": "baisse d'activité", "declines": "hausse des paiements refusés", "high_activity": "pic d'activité",
           "amounts": "montants de paiement inhabituels", "cancellations_refunds": "hausse des annulations / remboursements"},
}
TYPES = {
    "en": {"INTERRUPTION": "Activity interruption", "CHANNEL_OUTAGE": "Channel outage (several merchants)", "SPIKE_DECLINED": "Rise in declined payments",
           "DROP_VOLUME": "Drop in activity", "ATYPICAL_SURGE": "Unusual surge in activity",
           "SPIKE_AMOUNT": "Unusually high payment amounts", "PARTIAL_OUTAGE": "Activity stopped during the day",
           "CHANNEL_DECLINED": "Declines on one channel", "CHANNEL_DROP": "One channel stopped",
           "CANCELLATION_SPIKE": "Rise in cancellations", "REFUND_SPIKE": "Rise in refunds",
           "AMOUNT_DROP": "Unusually low payment amounts", "UNUSUAL_HOURS": "Payments at unusual hours"},
    "fr": {"INTERRUPTION": "Interruption d'activité", "CHANNEL_OUTAGE": "Panne d'un canal (plusieurs commerçants)",
           "SPIKE_DECLINED": "Hausse des paiements refusés", "DROP_VOLUME": "Baisse d'activité",
           "ATYPICAL_SURGE": "Pic d'activité inhabituel", "SPIKE_AMOUNT": "Montants de paiement anormalement élevés",
           "PARTIAL_OUTAGE": "Arrêt de l'activité en cours de journée", "CHANNEL_DECLINED": "Refus sur un canal",
           "CHANNEL_DROP": "Arrêt d'un canal", "CANCELLATION_SPIKE": "Hausse des annulations",
           "REFUND_SPIKE": "Hausse des remboursements", "AMOUNT_DROP": "Montants de paiement anormalement bas",
           "UNUSUAL_HOURS": "Paiements à des heures inhabituelles"},
}
OWNERS = {"en": {"tech": "Technical operations", "support": "Merchant support", "relations": "Merchant relations"},
          "fr": {"tech": "Opérations techniques", "support": "Support commerçants", "relations": "Relation commerçants"}}
STEPS = {
    "en": {
        "channel_declines": "Check the {ch} gateway / processor (error logs, recent changes): one ticket covers every affected merchant.",
        "channel_volume": "Check {ch} availability (connectivity, gateway, terminal / app fleet).",
        "category": "Look for a sector-wide cause in {cat} (supplier, calendar, promotion) before contacting merchants one by one.",
        "network": "Check network-wide systems (switch, authorisation servers) and the calendar.",
        "low_activity": "Call the merchant: payment terminal, connection, opening hours.",
        "declines": "Call the merchant and check the terminal / acquirer configuration.",
        "high_activity": "Confirm the surge with the merchant (event, promotion, repeated submissions).",
        "amounts": "Confirm the unusual amounts with the merchant (price change, data entry).",
        "cancellations_refunds": "Ask the merchant about the cancellations / refunds (returns, service issue).",
    },
    "fr": {
        "channel_declines": "Vérifier la passerelle / le processeur {ch} (journaux d'erreurs, changements récents) : un seul ticket couvre tous les commerçants touchés.",
        "channel_volume": "Vérifier la disponibilité du canal {ch} (connectivité, passerelle, parc de terminaux / application).",
        "category": "Rechercher une cause commune au secteur {cat} (fournisseur, calendrier, promotion) avant de contacter les commerçants un par un.",
        "network": "Vérifier les systèmes communs du réseau (switch, serveurs d'autorisation) et le calendrier.",
        "low_activity": "Appeler le commerçant : terminal de paiement, connexion, horaires d'ouverture.",
        "declines": "Appeler le commerçant et vérifier la configuration du terminal / de l'acquéreur.",
        "high_activity": "Confirmer le pic avec le commerçant (événement, promotion, envois répétés).",
        "amounts": "Confirmer les montants inhabituels avec le commerçant (changement de prix, erreur de saisie).",
        "cancellations_refunds": "Interroger le commerçant sur les annulations / remboursements (retours, problème de service).",
    },
}
LEVELS = {"en": {"CRITICAL": "Critical", "HIGH": "High", "MEDIUM": "Medium", "LOW": "Low"},
          "fr": {"CRITICAL": "Critique", "HIGH": "Élevée", "MEDIUM": "Moyenne", "LOW": "Faible"}}

T = {
    "en": {
        "report_period": "Payment activity and incident report · {span}",
        "report_incident": "Incident report · {title} · {span}",
        "t_channel_declines": "{ch} rejections at {n} merchants",
        "t_channel_volume": "{ch} activity drop at {n} merchants",
        "t_category": "{Family} in {cat} ({n} merchants)",
        "t_network": "Network-wide {family} ({n} merchants)",
        "t_isolated": "{type} at {merchant}",
        "type_channel_declines": "{ch} rejections", "type_channel_volume": "{ch} activity drop",
        "feature_channel": "payment channel", "feature_category": "merchant category", "feature_network": "anomaly type",
        "on": "On {day}", "from_to": "From {a} to {b}", "between": "between {a} and {b}", "on_low": "on {day}",
        "what_channel_declines": "{when}, {n} merchants using {ch} saw rejections on this channel at the same time.",
        "what_channel_volume": "{when}, {n} merchants using {ch} saw a drop in activity on this channel at the same time.",
        "what_group": "{when}, {n} merchants were affected at the same time ({family}).",
        "others": " vs {k} of the {n} other merchants",
        "pattern": ("Shared factor: {feature} = {value}. {k} of its {n} merchants were affected ({rate}){others}, while on a "
                    "normal day about {base} of merchants show an anomaly. A concentration like this happens by chance "
                    "{chance}: the merchants share a common cause and should be handled as one incident."),
        "pattern_isolated": "No other merchant showed the same problem at the same time: the cause is specific to this merchant.",
        "channel_line": ("Network-wide, {ch} rejected {rate} of its {n} payments on {day}, against {usual} usually "
                         "({per_day} payments per day)."),
        "impact": "Impact over {n} merchant-day(s): {parts}.",
        "at_risk": "estimated payments at risk: {v}", "unusual": "unusual value to confirm: {v}",
        "near": ("{n} more merchant-day(s) show the same pattern below the alert threshold ({ids}): "
                 "include them when checking the cause."),
        "action": "Recommended owner: {owner}. First step: {step}",
        "sum_1": ("{n} incident(s) {span}: {g} affecting several merchants at once and {i} specific to one merchant, "
                  "covering {a} of the {d} merchant-days monitored."),
        "sum_2": "Highest priority: {title} ({span}), owner: {owner}.",
        "sum_3": "Estimated payments at risk: {risk}. Rejection rate {rate} ({delta} pts vs the previous period).",
        "sum_3_alone": "Estimated payments at risk: {risk}. Rejection rate over the period: {rate}.",
        "odds_tiny": "less than 1 in a billion", "odds": "about 1 in {n}", "odds_m": "about 1 in {n} million",
    },
    "fr": {
        "report_period": "Rapport d'activité de paiement et d'incidents · {span}",
        "report_incident": "Rapport d'incident · {title} · {span}",
        "t_channel_declines": "Refus sur {ch} chez {n} commerçants",
        "t_channel_volume": "Baisse d'activité sur {ch} chez {n} commerçants",
        "t_category": "{Family} – {cat} ({n} commerçants)",
        "t_network": "{Family} sur tout le réseau ({n} commerçants)",
        "t_isolated": "{type} – {merchant}",
        "type_channel_declines": "Refus sur {ch}", "type_channel_volume": "Baisse d'activité sur {ch}",
        "feature_channel": "canal de paiement", "feature_category": "catégorie de commerçant", "feature_network": "type d'anomalie",
        "on": "Le {day}", "from_to": "Du {a} au {b}", "between": "du {a} au {b}", "on_low": "le {day}",
        "what_channel_declines": "{when}, {n} commerçants utilisant {ch} ont subi en même temps des refus sur ce canal.",
        "what_channel_volume": "{when}, {n} commerçants utilisant {ch} ont subi en même temps une baisse d'activité sur ce canal.",
        "what_group": "{when}, {n} commerçants ont été touchés en même temps ({family}).",
        "others": ", contre {k} des {n} autres commerçants",
        "pattern": ("Facteur commun : {feature} = {value}. {k} de ses {n} commerçants ont été touchés ({rate}){others}, alors "
                    "qu'un jour normal environ {base} des commerçants présentent une anomalie. Une telle concentration se "
                    "produit par hasard {chance} : les commerçants partagent une cause commune et doivent être traités comme "
                    "un seul incident."),
        "pattern_isolated": ("Aucun autre commerçant n'a présenté le même problème au même moment : la cause est propre à "
                             "ce commerçant."),
        "channel_line": ("Sur l'ensemble du réseau, {ch} a refusé {rate} de ses {n} paiements le {day}, contre {usual} "
                         "habituellement ({per_day} paiements par jour)."),
        "impact": "Impact sur {n} jour(s)-commerçant : {parts}.",
        "at_risk": "paiements à risque estimés : {v}", "unusual": "valeur inhabituelle à confirmer : {v}",
        "near": ("{n} autre(s) jour(s)-commerçant présentent le même schéma sous le seuil d'alerte ({ids}) : "
                 "les inclure lors de la recherche de la cause."),
        "action": "Responsable recommandé : {owner}. Première action : {step}",
        "sum_1": ("{n} incident(s) {span} : {g} touchant plusieurs commerçants à la fois et {i} propre(s) à un seul "
                  "commerçant, soit {a} des {d} jours-commerçant surveillés."),
        "sum_2": "Priorité la plus haute : {title} ({span}), responsable : {owner}.",
        "sum_3": "Paiements à risque estimés : {risk}. Taux de refus {rate} ({delta} pts par rapport à la période précédente).",
        "sum_3_alone": "Paiements à risque estimés : {risk}. Taux de refus sur la période : {rate}.",
        "odds_tiny": "moins de 1 fois sur un milliard", "odds": "environ 1 fois sur {n}", "odds_m": "environ 1 fois sur {n} millions",
    },
}

METHOD = {
    "en": [
        "Each merchant-day is scored by the platform's anomaly model against the merchant's own history.",
        "Anomalies of the same days are compared with ALL merchants active those days: a shared factor (payment channel, "
        "merchant category or anomaly type) is retained only when at least 3 merchants share it, it is at least twice as "
        "frequent among them as on a normal day, and such a concentration would happen by chance less than once in 1,000 times.",
        "Each anomaly belongs to one incident: the strongest shared factor first; consecutive days of the same factor are "
        "merged; anomalies without a shared factor are reported as merchant-specific incidents.",
        "Payments at risk = payments missing or rejected compared with the merchant's usual level; unusual value = extra value "
        "of surges / high amounts, to be confirmed with the merchant.",
    ],
    "fr": [
        "Chaque jour-commerçant est évalué par le modèle d'anomalies de la plateforme par rapport à l'historique propre du commerçant.",
        "Les anomalies d'un même jour sont comparées à TOUS les commerçants actifs ce jour-là : un facteur commun (canal de "
        "paiement, catégorie de commerçant ou type d'anomalie) n'est retenu que s'il est partagé par au moins 3 commerçants, "
        "s'il est au moins deux fois plus fréquent chez eux qu'un jour normal, et si une telle concentration se produirait par "
        "hasard moins d'une fois sur 1 000.",
        "Chaque anomalie appartient à un seul incident : le facteur commun le plus fort d'abord ; les jours consécutifs d'un "
        "même facteur sont regroupés ; les anomalies sans facteur commun sont présentées comme des incidents propres à un commerçant.",
        "Paiements à risque = paiements manquants ou refusés par rapport au niveau habituel du commerçant ; valeur inhabituelle "
        "= valeur supplémentaire des pics / montants élevés, à confirmer avec le commerçant.",
    ],
}
LIMITS = {
    "en": [
        "Figures are estimates computed from the transaction files received; they do not replace the merchant's own records.",
        "The acquiring bank of each merchant is not part of the data: grouping uses channel, category and anomaly type.",
        "A small share of alerts can be normal days that look unusual by chance.",
    ],
    "fr": [
        "Les chiffres sont des estimations calculées à partir des fichiers de transactions reçus ; ils ne remplacent pas les "
        "relevés du commerçant.",
        "La banque acquéreuse de chaque commerçant ne figure pas dans les données : le regroupement utilise le canal, la "
        "catégorie et le type d'anomalie.",
        "Une petite partie des alertes peut correspondre à des jours normaux qui paraissent inhabituels par hasard.",
    ],
}
EXCEL = {
    "en": {"sheets": ("Key figures", "Incidents", "Merchants"), "item": "item", "value": "value",
           "cols": ["rank", "incident", "type", "start", "end", "merchants", "merchant_days", "criticality",
                    "payments_at_risk_dzd", "unusual_value_dzd", "owner", "first_step"],
           "mcols": ["incident", "merchant", "category", "dates", "anomaly", "criticality", "payments_at_risk_dzd",
                     "unusual_value_dzd", "explanation"],
           "multi": "multi-merchant", "isolated": "merchant-specific",
           "figures": {"transactions": "payments", "accepted_value": "accepted value (DZD)", "rejection_rate": "rejection rate",
                       "previous_rejection_rate": "rejection rate, previous period", "active_merchants": "active merchants",
                       "merchant_days": "merchant-days monitored", "anomalous_merchant_days": "anomalous merchant-days",
                       "incidents": "incidents", "multi_merchant_incidents": "multi-merchant incidents",
                       "isolated_incidents": "merchant-specific incidents", "payments_at_risk": "payments at risk (DZD)"}},
    "fr": {"sheets": ("Chiffres clés", "Incidents", "Commerçants"), "item": "indicateur", "value": "valeur",
           "cols": ["rang", "incident", "type", "début", "fin", "commerçants", "jours_commerçant", "criticité",
                    "paiements_a_risque_dzd", "valeur_inhabituelle_dzd", "responsable", "premiere_action"],
           "mcols": ["incident", "commerçant", "catégorie", "dates", "anomalie", "criticité", "paiements_a_risque_dzd",
                     "valeur_inhabituelle_dzd", "explication"],
           "multi": "plusieurs commerçants", "isolated": "propre à un commerçant",
           "figures": {"transactions": "paiements", "accepted_value": "valeur acceptée (DZD)", "rejection_rate": "taux de refus",
                       "previous_rejection_rate": "taux de refus, période précédente", "active_merchants": "commerçants actifs",
                       "merchant_days": "jours-commerçant surveillés", "anomalous_merchant_days": "jours-commerçant anormaux",
                       "incidents": "incidents", "multi_merchant_incidents": "incidents multi-commerçants",
                       "isolated_incidents": "incidents propres à un commerçant", "payments_at_risk": "paiements à risque (DZD)"}},
}


def t(lang: str, key: str, **kw) -> str:
    """Return the template `key` in `lang`, filled with `kw`."""
    return T[lang][key].format(**kw)


def number(x: float, lang: str, digits: int = 0) -> str:
    s = f"{x:,.{digits}f}"
    return s.replace(",", " ").replace(".", ",") if lang == "fr" else s


def pct(x: float | None, lang: str, digits: int = 1) -> str:
    if x is None:
        return "–"
    s = f"{x * 100:.{digits}f}"
    return f"{s.replace('.', ',')} %" if lang == "fr" else f"{s}%"


def dzd(x: float | None, lang: str) -> str:
    return "–" if x is None else f"{x:,.0f} DZD".replace(",", " ")


def day(iso: str, lang: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day:02d} {MONTHS[lang][d.month - 1]} {d.year}"


def span(a: str, b: str, lang: str) -> str:
    return day(a, lang) if a == b else f"{day(a, lang)} – {day(b, lang)}"


def when(a: str, b: str, lang: str) -> str:
    """Return 'On <day>' / 'From <a> to <b>' (sentence start)."""
    return t(lang, "on", day=day(a, lang)) if a == b else t(lang, "from_to", a=day(a, lang), b=day(b, lang))


def between(a: str, b: str, lang: str) -> str:
    """Return 'between <a> and <b>' / 'du <a> au <b>' (inside a sentence)."""
    return t(lang, "on_low", day=day(a, lang)) if a == b else t(lang, "between", a=day(a, lang), b=day(b, lang))


def odds(p: float, lang: str) -> str:
    if p <= 1e-9:
        return T[lang]["odds_tiny"]
    n = 1 / p
    return t(lang, "odds", n=number(n, lang)) if n < 1e6 else t(lang, "odds_m", n=number(n / 1e6, lang))


def channel(key: str | None, lang: str) -> str:
    return CHANNELS[lang].get(key or "", key or "")


def category(name: str, lang: str) -> str:
    return CATEGORIES_FR.get(name, name) if lang == "fr" else name


def family(key: str, lang: str) -> str:
    return FAMILY[lang].get(key, key)


def type_label(code: str, ch: str, mode: str, lang: str) -> str:
    """Return the anomaly type label; a network-type alert at one merchant is named after its failing channel."""
    if code == "CHANNEL_OUTAGE" and ch in CHANNELS[lang] and ch != "all":
        return t(lang, "type_channel_declines" if str(mode).startswith("declines") else "type_channel_volume", ch=channel(ch, lang))
    return TYPES[lang].get(code, code)


def level(code: str, lang: str) -> str:
    return LEVELS[lang].get(code, code)


def owner_and_step(kind: str, key: list, fam: str, lang: str) -> tuple[str, str]:
    """Return (owner, first step) of an incident."""
    if kind == "channel":
        return OWNERS[lang]["tech"], STEPS[lang][f"channel_{'declines' if key[1] == 'declines' else 'volume'}"].format(ch=channel(key[0], lang))
    if kind == "category":
        return OWNERS[lang]["relations"], STEPS[lang]["category"].format(cat=category(key[0], lang))
    if kind == "network":
        return OWNERS[lang]["tech"], STEPS[lang]["network"]
    who = "support" if fam in ("low_activity", "declines") else "relations"
    return OWNERS[lang][who], STEPS[lang].get(fam, STEPS[lang]["low_activity"])


def title(inc: dict, lang: str) -> str:
    kind, key, n = inc["kind"], inc["key"], inc["n_merchants"]
    if kind == "channel":
        return t(lang, f"t_channel_{'declines' if key[1] == 'declines' else 'volume'}", ch=channel(key[0], lang), n=n)
    if kind == "category":
        fam = family(key[1], lang)
        return t(lang, "t_category", Family=fam[:1].upper() + fam[1:], cat=category(key[0], lang), n=n)
    if kind == "network":
        fam = family(key[0], lang)
        return t(lang, "t_network", Family=fam[:1].upper() + fam[1:], family=fam, n=n)
    m = inc["merchants"][0]
    code, ch, mode = m["facts"]["type"], m["facts"]["channel"], m["facts"]["mode"]
    return t(lang, "t_isolated", type=type_label(code, ch, mode, lang), merchant=m["merchant_id"])


def get_lang(request: Request) -> str:
    """Return the platform language of the request ('fr' when Accept-Language starts with fr, else 'en')."""
    return "fr" if request.headers.get("accept-language", "").strip().lower().startswith("fr") else "en"


def type_name(code: str, lang: str) -> str:
    return TYPES[lang].get(code, code)


INDICATORS = {
    "en": {"transactions": "Transactions", "rejection_rate": "Rejection rate", "cancellation_rate": "Cancellation rate",
           "refund_rate": "Refund rate", "median_amount": "Median payment", "longest_pause": "Longest pause without payments"},
    "fr": {"transactions": "Transactions", "rejection_rate": "Taux de refus", "cancellation_rate": "Taux d'annulation",
           "refund_rate": "Taux de remboursement", "median_amount": "Paiement médian",
           "longest_pause": "Plus longue pause sans paiement"},
}

# --- AI engine explanations: the engine writes them from a fixed set of English templates
# (ai_engine/models/statistical.py: factor_text, add_explanations); each template has an exact French counterpart.
WEEKDAYS_FR = {"Monday": "lundi", "Tuesday": "mardi", "Wednesday": "mercredi", "Thursday": "jeudi", "Friday": "vendredi",
               "Saturday": "samedi", "Sunday": "dimanche"}
_CH_EN_FR = {CHANNELS["en"][k]: CHANNELS["fr"][k] for k in CHANNELS["en"]} | {"TPE / POS terminal": CHANNELS["fr"]["pos"]}  # engine spelling
_CH = "(?P<ch>" + "|".join(re.escape(n) for n in sorted(_CH_EN_FR, key=len, reverse=True)) + r"|\S+)"
_TYPE_EN_FR = {TYPES["en"][k]: TYPES["fr"][k] for k in TYPES["en"]}
_REF_FR = {"its own previous 28 days, adjusted for the day of the week":
           "ses propres 28 jours précédents, ajustés selon le jour de la semaine",
           "similar merchants in the same category (not enough history yet)":
           "des commerçants similaires de la même catégorie (historique encore insuffisant)"}


def _n(s: str) -> str:
    return s.replace(",", " ").replace(".", ",")


def _ch(m: re.Match) -> str:
    return _CH_EN_FR.get(m.group("ch"), m.group("ch"))


_FACTORS_FR = [
    (r"no transactions at all \(usually about (\d+)\)", lambda m: f"aucune transaction (habituellement environ {m[1]})"),
    (r"no transactions for (\d+) hours \(last payment at (\d{2}):00\); the longest pause is usually about (\d+) hours",
     lambda m: f"aucune transaction pendant {m[1]} heures (dernier paiement à {m[2]}h00) ; la plus longue pause dure "
               f"habituellement environ {m[3]} heures"),
    (r"(\d+) transactions instead of about (\d+) \(([+-]?\d+)%\)",
     lambda m: f"{m[1]} transactions au lieu d'environ {m[2]} ({m[3]} %)"),
    (r"(\d+) transactions instead of about (\d+) \(x([\d.]+)\)",
     lambda m: f"{m[1]} transactions au lieu d'environ {m[2]} (x{_n(m[3])})"),
    (r"; activity has stayed low over the last 3 days", lambda m: " ; l'activité est restée faible sur les 3 derniers jours"),
    (r"(\d+) of (\d+) payments declined \((\d+)% vs (\d+)% usually\)",
     lambda m: f"{m[1]} paiements refusés sur {m[2]} ({m[3]} % contre {m[4]} % habituellement)"),
    (r"(\d+)% of payments cancelled \(usually (\d+)%\)", lambda m: f"{m[1]} % des paiements annulés (habituellement {m[2]} %)"),
    (r"(\d+)% of payments refunded \(usually (\d+)%\)", lambda m: f"{m[1]} % des paiements remboursés (habituellement {m[2]} %)"),
    (r"typical payment ([\d ]+ DZD) vs ([\d ]+ DZD) usually( \(about x([\d.]+)\))?; (\d+)% of payments above the usual "
     r"high range \(normally 25%\)",
     lambda m: f"paiement type {m[1]} contre {m[2]} habituellement{f' (environ x{_n(m[4])})' if m[3] else ''} ; {m[5]} % "
               f"des paiements au-dessus de la fourchette haute habituelle (normalement 25 %)"),
    (r"payments spread over the day unlike both its type of shop and its own usual hours \(shops of this type are "
     r"busiest around (\d{2}):00\)",
     lambda m: f"paiements répartis sur la journée, contrairement à son type de commerce et à ses propres horaires "
               f"habituels (les commerces de ce type sont les plus actifs vers {m[1]}h00)"),
    (r"declines concentrated on " + _CH + r" \((\d+) of (\d+)\)",
     lambda m: f"refus concentrés sur {_ch(m)} ({m.group(m.lastindex - 1)} sur {m.group(m.lastindex)})"),
    (_CH + r" payments: (\d+) instead of about (\d+)",
     lambda m: f"paiements {_ch(m)} : {m.group(m.lastindex - 1)} au lieu d'environ {m.group(m.lastindex)}"),
    (_CH + r" problems at (\d+) merchants on the same day",
     lambda m: f"problèmes sur {_ch(m)} chez {m.group(m.lastindex)} commerçants le même jour"),
    (r"; here (\d+) of (\d+) " + _CH + r" payments were declined",
     lambda m: f" ; ici {m[1]} paiements {_ch(m)} refusés sur {m[2]}"),
]
_FACTORS_FR = [(re.compile(p), r) for p, r in _FACTORS_FR]
_HEAD = re.compile(r"^(?P<type>.+?) at (?P<m>\S+) on (?P<wd>[A-Z][a-z]+day) (?P<d>\d{2}) (?P<mon>[A-Z][a-z]{2}): ")
_HOLIDAY = re.compile(r"(.+?) is a public holiday; this was judged against the whole network's activity that day\. ")
_HOLIDAY_PEERS = re.compile(r"(.+?) is a public holiday; this was judged against what similar merchants did that day\. ")
_QUIET = ("The whole network was much quieter than usual (no public holiday listed); this was judged against what similar "
          "merchants did that day. ")
_TAIL = re.compile(r"A day like this would happen by chance (?P<odds>.+?) for this merchant \(compared with "
                   r"(?P<ref>.+?)\)\.(?= Checked: |$)")
_WIDE = re.compile(r"A failure this wide would happen by chance (?P<odds>.+?) \(the other merchants' payments on this "
                   r"channel that day were compared with their usual decline rates\)\.")
_CHECKED = re.compile(r" Checked: (?P<c>.+)\.$")
# trap layer notes (ai_engine/models/traps.py), joined with "; " in trap_checks
_CHECKS_FR = [(re.compile(p), r) for p, r in [
    (r"holiday checked: judged against its category that day \((\d+)% of a usual day for its category\)",
     lambda m: f"jour férié vérifié : jugé par rapport à sa catégorie ce jour-là ({m[1]} % d'une journée habituelle "
               f"pour sa catégorie)"),
    (r"holiday checked: judged against its category that day", lambda m: "jour férié vérifié : jugé par rapport à sa "
                                                                          "catégorie ce jour-là"),
    (r"new merchant checked: compared with similar merchants",
     lambda m: "nouveau commerçant vérifié : comparé à des commerçants similaires"),
    (r"shared cause: the same channel failed at (\d+) merchants that day",
     lambda m: f"cause commune : le même canal a échoué chez {m[1]} commerçants ce jour-là"),
    (r"usual level still includes the incident of (\d{2}) ([A-Z][a-z]{2})",
     lambda m: f"le niveau habituel inclut encore l'incident du {m[1]} "
               f"{MONTHS['fr'][MONTHS['en'].index(m[2])] if m[2] in MONTHS['en'] else m[2]}"),
    (r"data checked: ", lambda m: "données vérifiées : "),
    (r"(\d+) payment\(s\) recorded twice counted once", lambda m: f"{m[1]} paiement(s) enregistré(s) deux fois comptés une fois"),
    (r"(\d+) payment\(s\) without a valid amount", lambda m: f"{m[1]} paiement(s) sans montant valide"),
    (r"raised by the learned layers; the statistical test alone is weaker",
     lambda m: "signalé par les couches apprises, le test statistique seul est plus faible"),
]]


def checks(text: str, lang: str) -> str:
    """Return the trap layer notes of a day (trap_checks) in `lang`."""
    if lang == "en" or not text:
        return text
    for p, r in _CHECKS_FR:
        text = p.sub(r, text)
    return text


def factor(text: str, lang: str) -> str:
    """Return one engine factor phrase (or a ' | ' list of them) in `lang`."""
    if lang == "en" or not text:
        return text
    for p, r in _FACTORS_FR:
        text = p.sub(r, text)
    return re.sub(r"(?<! );", " ;", text)


def _odds_fr(s: str) -> str:
    if s == "less than once in 10,000 normal days":
        return "moins d'une fois sur 10 000 jours normaux"
    m = re.fullmatch(r"about once in ([\d,]+) normal days", s)
    return f"environ une fois sur {_n(m[1])} jours normaux" if m else s


def explanation(text: str, lang: str) -> str:
    """Return an engine explanation in `lang` (exact template-by-template translation)."""
    if lang == "en" or not text:
        return text

    def head(m: re.Match) -> str:
        mon = MONTHS["fr"][MONTHS["en"].index(m["mon"])] if m["mon"] in MONTHS["en"] else m["mon"]
        return f"{_TYPE_EN_FR.get(m['type'], m['type'])} chez {m['m']} le {WEEKDAYS_FR.get(m['wd'], m['wd'])} {m['d']} {mon} : "

    text = _HEAD.sub(head, text, count=1)
    text = text.replace(". Also: ", ". Également : ")
    text = _HOLIDAY.sub(lambda m: f"{m[1]} est un jour férié ; cette journée a été jugée par rapport à l'activité de tout "
                                  "le réseau ce jour-là. ", text)
    text = _HOLIDAY_PEERS.sub(lambda m: f"{m[1]} est un jour férié ; cette journée a été jugée par rapport à ce qu'ont "
                                        "fait des commerçants similaires ce jour-là. ", text)
    text = text.replace(_QUIET, "Tout le réseau a été bien plus calme que d'habitude (aucun jour férié répertorié) ; cette "
                                "journée a été jugée par rapport à ce qu'ont fait des commerçants similaires ce jour-là. ")
    text = _TAIL.sub(lambda m: f"Une journée comme celle-ci se produirait par hasard {_odds_fr(m['odds'])} pour ce "
                               f"commerçant (par rapport à {_REF_FR.get(m['ref'], m['ref'])}).", text)
    text = _WIDE.sub(lambda m: f"Une panne aussi étendue se produirait par hasard {_odds_fr(m['odds'])} (les paiements "
                               "des autres commerçants sur ce canal ce jour-là ont été comparés à leurs taux de refus "
                               "habituels).", text)
    text = _CHECKED.sub(lambda m: f" Vérifié : {checks(m['c'], lang)}.", text)
    return factor(text, lang)


# --- API error messages
ERRORS_FR = {
    "Not authenticated": "Non authentifié",
    "Admin role required": "Rôle administrateur requis",
    "A pipeline run is already in progress": "Un traitement est déjà en cours",
    "No monitored data to export": "Aucune donnée surveillée à exporter",
    "Username already exists": "Ce nom d'utilisateur existe déjà",
    "User not found": "Utilisateur introuvable",
    "You cannot deactivate or demote your own account": "Vous ne pouvez pas désactiver ni rétrograder votre propre compte",
    "Anomaly not found": "Anomalie introuvable",
    "Missing X-Requested-With header": "En-tête X-Requested-With manquant",
    "Too many failed attempts. Try again later.": "Trop de tentatives échouées. Réessayez plus tard.",
    "Invalid username or password": "Nom d'utilisateur ou mot de passe incorrect",
    "Data not loaded yet: the pipeline is preparing it": "Données pas encore chargées : le traitement est en cours",
    "start must be on or before end": "La date de début doit précéder la date de fin",
    "The file has no rows": "Le fichier ne contient aucune ligne",
    "merchant_id values must look like MER-1234": "Les valeurs merchant_id doivent ressembler à MER-1234",
    "A pipeline run is in progress; try again in a few seconds": "Un traitement est en cours ; réessayez dans quelques secondes",
    "Only .csv and .xlsx files are accepted (save older .xls files as .xlsx)":
        "Seuls les fichiers .csv et .xlsx sont acceptés (enregistrez les anciens fichiers .xls en .xlsx)",
    "File larger than 50 MB": "Fichier de plus de 50 Mo",
    "Dataset not found": "Jeu de données introuvable",
    "Merchant not found": "Commerçant introuvable",
    "Incident not found in this period": "Incident introuvable sur cette période",
    "incident_id is required for an incident report": "incident_id est obligatoire pour un rapport d'incident",
    "Report not found": "Rapport introuvable",
    "Internal server error": "Erreur interne du serveur",
    "Not found": "Introuvable",
    "The file is not a readable CSV": "Le fichier n'est pas un CSV lisible",
    "The file is not a readable Excel workbook": "Le fichier n'est pas un classeur Excel lisible",
    # real-time analysis (app/live.py, routers/live.py)
    "Invalid table name": "Nom de table invalide",
    "Enter the path of the SQLite database file": "Indiquez le chemin du fichier de base SQLite",
    "This is the platform's own database: choose the bank's database":
        "C'est la base de la plateforme : choisissez la base de la banque",
    "Unknown database type": "Type de base inconnu",
    "Enter the host and the database name": "Indiquez l'hôte et le nom de la base",
    "The saved database password cannot be read (the server secret key changed): enter it again":
        "Le mot de passe enregistré est illisible (la clé secrète du serveur a changé) : saisissez-le à nouveau",
    "Configure the bank database first": "Configurez d'abord la base de la banque",
    "No day in progress": "Aucune journée en cours",
    "The platform is busy; try again in a few seconds": "La plateforme est occupée ; réessayez dans quelques secondes",
    "day closed": "journée clôturée",
    "Live analysis is off: switch it on first": "L'analyse en temps réel est arrêtée : activez-la d'abord",
}
_ERRORS_FR_RE = [
    (re.compile(r"^SQLite file not found: (.+)$"), lambda m: f"Fichier SQLite introuvable : {m[1]}"),
    (re.compile(r"^The (.+) driver is not installed on the server \(pip install (.+)\)$"),
     lambda m: f"Le pilote {m[1]} n'est pas installé sur le serveur (pip install {m[2]})"),
    (re.compile(r"^Cannot read the bank database: (.*)$", re.S), lambda m: f"Lecture de la base de la banque impossible : {m[1]}"),
    (re.compile(r"^Table not found: (.+)$"), lambda m: f"Table introuvable : {m[1]}"),
    (re.compile(r"^Missing column\(s\) in (.+?): (.+)$"), lambda m: f"Colonne(s) manquante(s) dans {m[1]} : {m[2]}"),
    (re.compile(r"^Refresh failed: (.+)$", re.S), lambda m: f"Échec de l'actualisation : {m[1]}"),
    (re.compile(r"^Missing column\(s\): (.+)\. Expected: (.+)$"), lambda m: f"Colonne(s) manquante(s) : {m[1]}. Attendu : {m[2]}"),
    (re.compile(r"^(\d+) of (\d+) transaction dates cannot be read \(expected YYYY-MM-DD HH:MM:SS\)$"),
     lambda m: f"{m[1]} des {m[2]} dates de transaction sont illisibles (format attendu AAAA-MM-JJ HH:MM:SS)"),
    (re.compile(r"^Unknown transaction_status value\(s\): (.+)$"), lambda m: f"Valeur(s) de transaction_status inconnue(s) : {m[1]}"),
]


def error(detail, lang: str):
    """Return an API error message in `lang` (unknown messages are returned unchanged)."""
    if lang == "en" or not isinstance(detail, str):
        return detail
    if detail in ERRORS_FR:
        return ERRORS_FR[detail]
    for p, r in _ERRORS_FR_RE:
        if p.match(detail):
            return p.sub(r, detail)
    return detail