"""Report templates for clusters of anomalies (Reports page). EDIT HERE to change what a report says.

A report is assembled from SECTIONS, in order. Each section has:
  - `when`: the condition, on the cluster's facts, for the section to appear (so a channel outage, a sector-wide drop and
    a network-wide rise in refusals each get a different report);
  - texts per language with {placeholders}, filled with numbers computed from the data (no free text, no AI-written text).
Placeholders available: see cluster_report.facts(). A forbidden-wording check runs on every generated report.
"""

# section key -> condition on the facts (f) of the cluster
WHEN = {
    "summary": lambda f: True,
    "shared": lambda f: True,
    "channel": lambda f: f["has_channel"],
    "category": lambda f: f["has_category"] and not f["has_channel"],
    "network": lambda f: not f["has_channel"] and not f["has_category"],
    "declines": lambda f: f["family"] == "declines" and f["declined_rate"] is not None,
    "low_activity": lambda f: f["family"] == "low_activity" and f["payments"] is not None,
    "high_activity": lambda f: f["family"] == "high_activity" and f["payments"] is not None,
    "amounts": lambda f: f["family"] == "amounts",
    "reversals": lambda f: f["family"] == "reversals",
    "timing_day": lambda f: f["same_day"],
    "timing_weekday": lambda f: not f["same_day"] and f["same_weekday"] and f["window_days"] > 7,
    "timing_spread": lambda f: not f["same_day"] and not (f["same_weekday"] and f["window_days"] > 7),
    "impact": lambda f: f["payments_at_risk"] > 0 or f["unusual_value"] > 0,
    "action": lambda f: True,
    "merchants": lambda f: True,
    "method": lambda f: True,
}
SECTIONS = list(WHEN)

TEMPLATES = {
    "en": {
        # titles of the clusters
        "title_channel_declines": "{channel}: payments refused at {n} merchants",
        "title_channel_volume": "{channel}: payments stopped at {n} merchants",
        "title_category": "{family_cap} in {category} ({n} merchants)",
        "title_network": "Network-wide {family} ({n} merchants)",
        "report_title": "Root cause report: {title}, {span}",
        # section headings
        "h_summary": "Summary", "h_shared": "What these anomalies have in common", "h_channel": "The {channel} channel",
        "h_category": "One sector: {category}", "h_network": "Several sectors and channels at once",
        "h_declines": "Refused payments", "h_low_activity": "Missing payments", "h_high_activity": "Extra payments",
        "h_amounts": "Payment amounts", "h_reversals": "Cancellations and refunds", "h_timing_day": "When",
        "h_timing_weekday": "When", "h_timing_spread": "When", "h_impact": "Impact", "h_action": "What to do",
        "h_merchants": "Merchants affected ({n})", "h_method": "How this cluster was found",
        # sections
        "summary": "{when}, {n} merchants showed the same problem: {family}. {anomalies} anomalies, {merchant_days} merchant-day(s). "
                   "Such a concentration would happen by chance {chance}: this is one shared cause, not {n} separate problems.",
        "short": "{n} merchants, {family}, {span}. Shared: {shared_short}. Chance of a coincidence: {chance}.",
        "shared_item": "{label}: {value} ({count} of {total} anomalies)",
        "shared_test": "{k} of the {exposed} merchants exposed were affected, {lift}× more than usual for this kind of problem "
                       "(usual chance per merchant over these {window} day(s): {base}).",
        "channel_declines": "Payments still reach the {channel} channel but are refused: look at the gateway / processor "
                            "(error logs, certificates, recent changes) before contacting any merchant.",
        "channel_volume": "Payments stop arriving on the {channel} channel: check its availability (connection, gateway, "
                          "terminal or app fleet).",
        "channel_line": "Across all merchants, on {day} the {channel} channel refused {rate} of its {count} payments, against "
                        "{usual} usually ({per_day} payments a day over the previous 28 days).",
        "category": "Every affected merchant is in {category}. Look for a cause common to the sector (supplier, sector "
                    "system, calendar, promotion) before contacting merchants one by one.",
        "network": "The affected merchants are in {n_categories} categories and use different channels: the cause is most "
                   "likely shared infrastructure (switch, authorisation servers) or a calendar effect.",
        "declines": "Refusal rate at the affected merchants: {declined_rate} on average, against {usual_declined_rate} usually.",
        "low_activity": "Payments at the affected merchants: {payments} a day on average, against {usual_payments} usually.",
        "low_activity_long": "The longest stop lasted {longest} days.",
        "high_activity": "Payments at the affected merchants: {payments} a day on average, against {usual_payments} usually. "
                         "Check for repeated postings or a terminal replaying payments.",
        "amounts": "Amounts far from usual at {n} merchants at the same time: check a shared price list, currency or "
                   "data-entry change.",
        "reversals": "More cancellations or refunds than usual at {n} merchants at the same time: check a shared service "
                     "issue or a reversal batch.",
        "timing_day": "Every anomaly happened on the same day, {day} ({weekday}): a single event.",
        "timing_weekday": "The anomalies repeat on {weekday}s between {span}: look for a weekly cycle (batch job, "
                          "maintenance window, market day).",
        "timing_spread": "The anomalies spread over {window} days ({span}): a cause that lasted, or came back.",
        "impact_risk": "Payments at risk: {payments_at_risk} ({per_merchant} per merchant on average).",
        "impact_unusual": "Unusual value to confirm: {unusual_value}.",
        "owner": "Owner: {owner}.",
        "method": "The {period_anomalies} detected anomalies of the period were compared two by two (problem, type, channel, "
                  "category, time, size) and grouped by hierarchical clustering. A group is reported only when at least "
                  "3 merchants share it and it would happen by chance less than once in 1,000.",
        # owners and steps by scope
        "owner_tech": "Technical operations", "owner_relations": "Merchant relations",
        "steps_channel_declines": ["Open ONE ticket on the {channel} gateway / processor for all {n} merchants.",
                                   "Read the error codes of the refused payments on {day}.",
                                   "Confirm recovery: the refusal rate must be back near {usual_declined_rate}."],
        "steps_channel_volume": ["Open ONE ticket on {channel} availability for all {n} merchants.",
                                 "Check connectivity, gateway and the terminal / app fleet on {day}.",
                                 "Confirm recovery: payments back near their usual level."],
        "steps_category": ["Look for a sector-wide cause in {category} (supplier, sector system, calendar).",
                           "Contact one or two of the largest merchants first, then the others if needed."],
        "steps_network": ["Check network-wide systems (switch, authorisation servers) for {span}.",
                          "Check the calendar (holiday, event) before contacting merchants."],
        # labels
        "f_family": "Problem", "f_type": "Type", "f_channel": "Payment channel", "f_category": "Merchant category",
        "f_day": "Same day", "f_weekday": "Same weekday",
        "c_merchant": "Merchant", "c_category": "Category", "c_dates": "Dates", "c_types": "Anomaly", "c_level": "Level",
        "c_risk": "Payments at risk", "c_unusual": "Unusual value",
    },
    "fr": {
        "title_channel_declines": "{channel} : paiements refusés chez {n} commerçants",
        "title_channel_volume": "{channel} : paiements arrêtés chez {n} commerçants",
        "title_category": "{family_cap} dans {category} ({n} commerçants)",
        "title_network": "{family_cap} sur tout le réseau ({n} commerçants)",
        "report_title": "Rapport de cause : {title}, {span}",
        "h_summary": "Synthèse", "h_shared": "Ce que ces anomalies ont en commun", "h_channel": "Le canal {channel}",
        "h_category": "Un seul secteur : {category}", "h_network": "Plusieurs secteurs et canaux en même temps",
        "h_declines": "Paiements refusés", "h_low_activity": "Paiements manquants", "h_high_activity": "Paiements en plus",
        "h_amounts": "Montants des paiements", "h_reversals": "Annulations et remboursements", "h_timing_day": "Quand",
        "h_timing_weekday": "Quand", "h_timing_spread": "Quand", "h_impact": "Impact", "h_action": "Que faire",
        "h_merchants": "Commerçants touchés ({n})", "h_method": "Comment ce groupe a été trouvé",
        "summary": "{when}, {n} commerçants ont eu le même problème : {family}. {anomalies} anomalies, {merchant_days} "
                   "jour(s)-commerçant. Une telle concentration arriverait par hasard {chance} : c'est une cause commune, "
                   "pas {n} problèmes séparés.",
        "short": "{n} commerçants, {family}, {span}. En commun : {shared_short}. Probabilité d'une coïncidence : {chance}.",
        "shared_item": "{label} : {value} ({count} anomalies sur {total})",
        "shared_test": "{k} des {exposed} commerçants exposés ont été touchés, {lift} fois plus que d'habitude pour ce type "
                       "de problème (probabilité habituelle par commerçant sur ces {window} jour(s) : {base}).",
        "channel_declines": "Les paiements arrivent sur le canal {channel} mais sont refusés : examiner la passerelle / le "
                            "processeur (journaux d'erreurs, certificats, changements récents) avant de contacter un commerçant.",
        "channel_volume": "Les paiements n'arrivent plus sur le canal {channel} : vérifier sa disponibilité (connexion, "
                          "passerelle, parc de terminaux ou application).",
        "channel_line": "Sur l'ensemble des commerçants, le {day} le canal {channel} a refusé {rate} de ses {count} paiements, "
                        "contre {usual} d'habitude ({per_day} paiements par jour sur les 28 jours précédents).",
        "category": "Tous les commerçants touchés sont dans {category}. Chercher une cause commune au secteur (fournisseur, "
                    "système du secteur, calendrier, promotion) avant de contacter les commerçants un par un.",
        "network": "Les commerçants touchés sont dans {n_categories} catégories et utilisent des canaux différents : la cause "
                   "est très probablement une infrastructure commune (commutateur, serveurs d'autorisation) ou un effet "
                   "de calendrier.",
        "declines": "Taux de refus chez les commerçants touchés : {declined_rate} en moyenne, contre {usual_declined_rate} "
                    "d'habitude.",
        "low_activity": "Paiements chez les commerçants touchés : {payments} par jour en moyenne, contre {usual_payments} "
                        "d'habitude.",
        "low_activity_long": "L'arrêt le plus long a duré {longest} jours.",
        "high_activity": "Paiements chez les commerçants touchés : {payments} par jour en moyenne, contre {usual_payments} "
                         "d'habitude. Vérifier des enregistrements répétés ou un terminal qui rejoue des paiements.",
        "amounts": "Montants éloignés de l'habitude chez {n} commerçants en même temps : vérifier un changement commun de "
                   "liste de prix, de devise ou de saisie.",
        "reversals": "Plus d'annulations ou de remboursements que d'habitude chez {n} commerçants en même temps : vérifier "
                     "un problème de service commun ou un lot d'annulations.",
        "timing_day": "Toutes les anomalies ont eu lieu le même jour, le {day} ({weekday}) : un seul événement.",
        "timing_weekday": "Les anomalies se répètent le {weekday}, {span} : chercher un cycle hebdomadaire (traitement par "
                          "lots, fenêtre de maintenance, jour de marché).",
        "timing_spread": "Les anomalies s'étalent sur {window} jours ({span}) : une cause qui a duré ou qui est revenue.",
        "impact_risk": "Paiements à risque : {payments_at_risk} ({per_merchant} par commerçant en moyenne).",
        "impact_unusual": "Valeur inhabituelle à confirmer : {unusual_value}.",
        "owner": "Responsable : {owner}.",
        "method": "Les {period_anomalies} anomalies détectées sur la période ont été comparées deux à deux (problème, type, canal, "
                  "catégorie, date, ampleur) et regroupées par classification hiérarchique. Un groupe n'est signalé que si "
                  "au moins 3 commerçants le partagent et qu'il arriverait par hasard moins d'une fois sur 1 000.",
        "owner_tech": "Opérations techniques", "owner_relations": "Relations commerçants",
        "steps_channel_declines": ["Ouvrir UN seul ticket sur la passerelle / le processeur {channel} pour les {n} commerçants.",
                                   "Lire les codes d'erreur des paiements refusés le {day}.",
                                   "Confirmer le retour à la normale : le taux de refus doit revenir près de {usual_declined_rate}."],
        "steps_channel_volume": ["Ouvrir UN seul ticket sur la disponibilité de {channel} pour les {n} commerçants.",
                                 "Vérifier la connectivité, la passerelle et le parc de terminaux / l'application le {day}.",
                                 "Confirmer le retour à la normale : les paiements reviennent près de leur niveau habituel."],
        "steps_category": ["Chercher une cause commune au secteur {category} (fournisseur, système du secteur, calendrier).",
                           "Contacter d'abord un ou deux des plus grands commerçants, puis les autres si nécessaire."],
        "steps_network": ["Vérifier les systèmes du réseau (commutateur, serveurs d'autorisation) pour {span}.",
                          "Vérifier le calendrier (jour férié, événement) avant de contacter les commerçants."],
        "f_family": "Problème", "f_type": "Type", "f_channel": "Canal de paiement", "f_category": "Catégorie de commerçant",
        "f_day": "Même jour", "f_weekday": "Même jour de la semaine",
        "c_merchant": "Commerçant", "c_category": "Catégorie", "c_dates": "Dates", "c_types": "Anomalie", "c_level": "Niveau",
        "c_risk": "Paiements à risque", "c_unusual": "Valeur inhabituelle",
    },
}

FAMILY = {
    "en": {"low_activity": "drop in activity", "declines": "rise in refused payments", "high_activity": "surge in activity",
           "amounts": "unusual payment amounts", "reversals": "rise in cancellations / refunds", "hours": "payments at unusual hours"},
    "fr": {"low_activity": "baisse d'activité", "declines": "hausse des paiements refusés", "high_activity": "pic d'activité",
           "amounts": "montants de paiement inhabituels", "reversals": "hausse des annulations / remboursements",
           "hours": "paiements à des heures inhabituelles"},
}
WEEKDAY = {"en": {}, "fr": {"Monday": "lundi", "Tuesday": "mardi", "Wednesday": "mercredi", "Thursday": "jeudi",
                            "Friday": "vendredi", "Saturday": "samedi", "Sunday": "dimanche"}}
