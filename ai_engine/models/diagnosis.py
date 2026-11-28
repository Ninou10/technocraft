"""Diagnosis (E3): the most likely CAUSE of a flagged merchant-day, learned, with its confidence and evidence.

Detection says *that* a day is abnormal (models/ensemble.py) and *how urgent* it is (models/priority.py). This layer says
*why*: a multinomial logistic regression trained on the injected training episodes, whose mechanism is known
(data/injection.py: interruption, stop during the day, volume drop, declines, terminal degraded = drop + declines,
channel failure, amount shift, abnormal surge, gradual decline) plus the injected ordinary variations (labelled normal:
the "nothing is broken" cause). It never changes is_anomaly, the score or the priority.

Each cause has an owner and two candidate actions; app/smart_recs.py picks the action from operator feedback.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

# injected mechanism -> cause
CAUSE_OF = {"INTERRUPTION": "merchant_offline", "PARTIAL_OUTAGE": "stopped_midday", "DROP_VOLUME": "partial_loss",
            "TREND_DECLINE": "gradual_decline", "SPIKE_DECLINED": "acceptance_problem", "COMPOUND": "terminal_degraded",
            "CHANNEL_OUTAGE": "channel_failure", "SPIKE_AMOUNT": "amount_shift", "ATYPICAL_SURGE": "abnormal_surge",
            "BENIGN": "normal_variation"}

# cause -> owner, candidate actions (first = default), labels. Business table (chosen, written in B1 / E3), not learned.
CAUSES = {
    "merchant_offline": ("acquiring_bank", ["D01", "D02"],
                         {"en": "The merchant is offline: no payments at all (power, connection or closed shop)",
                          "fr": "Le commerçant est hors ligne : aucun paiement (courant, connexion ou boutique fermée)"}),
    "stopped_midday": ("acquiring_bank", ["D03", "D01"],
                       {"en": "Payments stopped during the day: the terminal or its connection went down",
                        "fr": "Les paiements se sont arrêtés en cours de journée : le terminal ou sa connexion est tombé"}),
    "partial_loss": ("acquiring_bank", ["D04", "D05"],
                     {"en": "Part of the payments is missing: one terminal or one channel is not working",
                      "fr": "Une partie des paiements manque : un terminal ou un canal ne fonctionne pas"}),
    "gradual_decline": ("merchant_relations", ["D06", "D05"],
                        {"en": "Activity is declining over days: business slowdown or the merchant moving away",
                         "fr": "L'activité baisse jour après jour : ralentissement ou commerçant qui s'éloigne"}),
    "acceptance_problem": ("acquiring_bank", ["D07", "D08"],
                           {"en": "Payments reach the network but are refused: terminal or acquirer configuration",
                            "fr": "Les paiements arrivent mais sont refusés : configuration du terminal ou de l'acquéreur"}),
    "terminal_degraded": ("acquiring_bank", ["D09", "D07"],
                          {"en": "The terminal is failing: fewer payments and more refusals at the same time",
                           "fr": "Le terminal est défaillant : moins de paiements et plus de refus en même temps"}),
    "channel_failure": ("satim_ops", ["D10", "D04"],
                        {"en": "One payment channel is failing (gateway or channel service), the others work",
                         "fr": "Un canal de paiement est en panne (passerelle ou service du canal), les autres fonctionnent"}),
    "amount_shift": ("merchant_relations", ["D11", "D12"],
                     {"en": "Payment amounts changed: price change or amounts keyed in wrongly",
                      "fr": "Les montants ont changé : changement de prix ou montants mal saisis"}),
    "abnormal_surge": ("acquiring_bank", ["D13", "D14"],
                       {"en": "Unusual surge: repeated submissions or a terminal re-sending payments",
                        "fr": "Pic inhabituel : soumissions répétées ou terminal qui renvoie des paiements"}),
    "normal_variation": ("analyst", ["D15", "D14"],
                         {"en": "Probably an ordinary business variation (promotion, busy or quiet day), not a failure",
                          "fr": "Probablement une variation ordinaire (promotion, journée chargée ou calme), pas une panne"}),
}

ACTIONS = {
    "D01": {"en": "Call the merchant: is the shop open, is the terminal powered and connected?",
            "fr": "Appeler le commerçant : la boutique est-elle ouverte, le terminal alimenté et connecté ?"},
    "D02": {"en": "Send a technician to the terminal.", "fr": "Envoyer un technicien sur le terminal."},
    "D03": {"en": "Ask the merchant to restart the terminal and check its connection; technician if it does not come back.",
            "fr": "Demander au commerçant de redémarrer le terminal et de vérifier sa connexion ; technicien sinon."},
    "D04": {"en": "Check which terminal or channel is silent and test a payment on it.",
            "fr": "Vérifier quel terminal ou canal est silencieux et y tester un paiement."},
    "D05": {"en": "Call the merchant to confirm whether trade really dropped (closure, works, season).",
            "fr": "Appeler le commerçant pour confirmer si l'activité a vraiment baissé (fermeture, travaux, saison)."},
    "D06": {"en": "Commercial follow-up call: understand the slowdown before the merchant leaves.",
            "fr": "Appel de suivi commercial : comprendre la baisse avant que le commerçant parte."},
    "D07": {"en": "Check the terminal parameters and the acquirer's refusal codes for this merchant.",
            "fr": "Vérifier les paramètres du terminal et les codes de refus de l'acquéreur pour ce commerçant."},
    "D08": {"en": "Check whether the refusals come from one card scheme or issuer.",
            "fr": "Vérifier si les refus viennent d'un schéma ou d'un émetteur de cartes."},
    "D09": {"en": "Replace or reset the terminal (technician visit).", "fr": "Remplacer ou réinitialiser le terminal (visite technicien)."},
    "D10": {"en": "Open one ticket on the failing channel's gateway; link the merchants instead of calling each.",
            "fr": "Ouvrir un ticket sur la passerelle du canal en panne ; lier les commerçants au lieu de les appeler un par un."},
    "D11": {"en": "Confirm the new amounts with the merchant (price list, data entry).",
            "fr": "Confirmer les nouveaux montants avec le commerçant (tarifs, saisie)."},
    "D12": {"en": "Check for amounts keyed with extra zeros and refund if needed.",
            "fr": "Vérifier les montants saisis avec des zéros en trop et rembourser si besoin."},
    "D13": {"en": "Check for duplicated payments (same card, same amount, minutes apart) and reverse them.",
            "fr": "Rechercher les paiements en double (même carte, même montant, à quelques minutes) et les annuler."},
    "D14": {"en": "Confirm the surge with the merchant (event, promotion).", "fr": "Confirmer le pic avec le commerçant (événement, promotion)."},
    "D15": {"en": "Watch only: check it again tomorrow before contacting anyone.",
            "fr": "Surveiller seulement : revoir demain avant de contacter qui que ce soit."},
}

# features available on every merchant-day (data/daily_features.py), with how to say them
FEATURES = {
    "log_count_ratio": ("payments vs usual", "paiements par rapport à l'habitude", "ratio"),
    "count_ratio_3d": ("payments over 3 days vs usual", "paiements sur 3 jours par rapport à l'habitude", "ratio_raw"),
    "count_ratio_7d": ("payments over 7 days vs usual", "paiements sur 7 jours par rapport à l'habitude", "ratio_raw"),
    "zero_activity": ("no payment at all", "aucun paiement", "flag"),
    "zero_streak": ("days in a row without payments", "jours de suite sans paiement", "num"),
    "max_gap_hours": ("longest pause (hours)", "plus longue pause (heures)", "num"),
    "gap_excess_hours": ("pause longer than usual (hours)", "pause plus longue que d'habitude (heures)", "num"),
    "last_hour": ("last payment at (hour)", "dernier paiement à (heure)", "num"),
    "active_hours_ratio": ("active hours vs usual", "heures actives par rapport à l'habitude", "ratio_raw"),
    "declined_rate_excess": ("refusal rate above usual", "taux de refus au-dessus de l'habitude", "pct"),
    "declined_rate": ("refusal rate", "taux de refus", "pct"),
    "cancelled_rate_excess": ("cancellations above usual", "annulations au-dessus de l'habitude", "pct"),
    "refunded_rate_excess": ("refunds above usual", "remboursements au-dessus de l'habitude", "pct"),
    "log_amount_median_ratio": ("typical amount vs usual", "montant type par rapport à l'habitude", "ratio"),
    "share_above_ref_q75": ("share of payments above the usual range", "part des paiements au-dessus de la fourchette", "pct"),
    "new_card_share_excess": ("new customers above usual", "nouveaux clients au-dessus de l'habitude", "pct"),
    "cards_ratio": ("distinct cards vs usual", "cartes distinctes par rapport à l'habitude", "ratio_raw"),
    "surprise_channel_low_max": ("one channel far below usual (rarity)", "un canal très en dessous de l'habitude (rareté)", "num"),
    "surprise_channel_declined_max": ("refusals concentrated on one channel (rarity)", "refus concentrés sur un canal (rareté)", "num"),
    "net_channel_incident_max": ("same channel failing at other merchants", "même canal en panne chez d'autres commerçants", "num"),
    "net_share_merchants_low": ("share of merchants with low activity today", "part des commerçants à faible activité aujourd'hui", "pct"),
    "net_share_merchants_declined": ("share of merchants with refusals today", "part des commerçants avec des refus aujourd'hui", "pct"),
    "ch_pos_count_ratio": ("POS payments vs usual", "paiements TPE par rapport à l'habitude", "ratio_raw"),
    "ch_ecom_count_ratio": ("e-commerce payments vs usual", "paiements e-commerce par rapport à l'habitude", "ratio_raw"),
    "ch_nfc_count_ratio": ("contactless payments vs usual", "paiements sans contact par rapport à l'habitude", "ratio_raw"),
    "ch_app_count_ratio": ("mobile app payments vs usual", "paiements application mobile par rapport à l'habitude", "ratio_raw"),
    "n_retry": ("payments retried after a refusal", "paiements relancés après un refus", "num"),
    "trend_z_7v28": ("last 7 days vs last 28 (trend)", "7 derniers jours contre 28 (tendance)", "num"),
    "is_holiday": ("public holiday", "jour férié", "flag"),
}


def _fmt(kind: str, v: float, lang: str) -> str:
    if kind == "ratio":
        return f"x{np.exp(v):.2f}".replace(".", ",") if lang == "fr" else f"x{np.exp(v):.2f}"
    if kind == "ratio_raw":
        return f"x{v:.2f}".replace(".", ",") if lang == "fr" else f"x{v:.2f}"
    if kind == "pct":
        return f"{v * 100:.0f} %" if lang == "fr" else f"{v * 100:.0f}%"
    if kind == "flag":
        return ("oui" if v else "non") if lang == "fr" else ("yes" if v else "no")
    return f"{v:.1f}".replace(".", ",") if lang == "fr" else f"{v:.1f}"


def evidence_text(evidence: list, lang: str) -> list[str]:
    """[[feature, value], ...] -> plain sentences in `lang`."""
    out = []
    for f, v in evidence:
        en, fr, kind = FEATURES[f]
        out.append(f"{fr if lang == 'fr' else en}: {_fmt(kind, float(v), lang)}")
    return out


class DiagnosisModel:
    """Standardised features -> multinomial logistic regression over causes (class-balanced)."""

    def __init__(self, C: float = 0.5):
        self.C, self.features = C, list(FEATURES)

    def _x(self, df: pd.DataFrame) -> np.ndarray:
        x = df.reindex(columns=self.features).astype(float)
        x = x.replace([np.inf, -np.inf], np.nan)
        return x.fillna(self.fill_).to_numpy()

    def fit(self, df: pd.DataFrame, cause: pd.Series) -> "DiagnosisModel":
        x = df.reindex(columns=self.features).astype(float).replace([np.inf, -np.inf], np.nan)
        self.fill_ = x.median()
        filled = x.fillna(self.fill_).to_numpy()              # plain arrays: same numbers, no feature-name warnings
        self.scaler_ = StandardScaler().fit(filled)
        self.clf_ = LogisticRegression(C=self.C, max_iter=3000, class_weight="balanced")
        self.clf_.fit(self.scaler_.transform(filled), cause.to_numpy())
        self.classes_ = list(self.clf_.classes_)
        return self

    def proba(self, df: pd.DataFrame) -> np.ndarray:
        return self.clf_.predict_proba(self.scaler_.transform(self._x(df)))

    def diagnose(self, df: pd.DataFrame, top: int = 3) -> pd.DataFrame:
        """One row per input row: cause, confidence, alternatives (json), evidence (json [[feature, raw value]])."""
        if df.empty:
            return pd.DataFrame(columns=["diag_cause", "diag_conf", "diag_alt", "diag_evidence"], index=df.index)
        p = self.proba(df)
        z = self.scaler_.transform(self._x(df))
        raw = df.reindex(columns=self.features).astype(float).replace([np.inf, -np.inf], np.nan).fillna(self.fill_)
        rows = []
        for i in range(len(df)):
            order = np.argsort(-p[i])
            best = order[0]
            contrib = self.clf_.coef_[best] * z[i]
            # evidence = features that push towards the cause AND are clearly unusual (|z| > 1), at most 3
            feats = [self.features[j] for j in np.argsort(-contrib) if contrib[j] > 0 and abs(z[i][j]) > 1][:3]
            rows.append({"diag_cause": self.classes_[best], "diag_conf": round(float(p[i, best]), 3),
                         "diag_alt": json.dumps([[self.classes_[k], round(float(p[i, k]), 3)] for k in order[1:top]]),
                         "diag_evidence": json.dumps([[f, round(float(raw.iloc[i][f]), 4)] for f in feats])})
        return pd.DataFrame(rows, index=df.index)

    def apply(self, pred: pd.DataFrame) -> pd.DataFrame:
        """Add diag_* columns on flagged days (empty on normal days). Flags, scores and priority are unchanged."""
        out = pred.copy()
        for c in ("diag_cause", "diag_alt", "diag_evidence"):
            out[c] = ""
        out["diag_conf"] = 0.0
        flagged = out["is_anomaly"].eq(1)
        if flagged.any():
            d = self.diagnose(out[flagged])
            for c in d.columns:
                out.loc[flagged, c] = d[c].to_numpy()
        return out
