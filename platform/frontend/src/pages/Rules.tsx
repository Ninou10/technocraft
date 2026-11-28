// Anomaly types: a static reference of what the platform detects (docs/anomaly_types/README.md, B1 impact matrix).
// No data is loaded here: the detected cases themselves are on the Anomalies page.
import { Badge, Card, PageHeader } from "../components/ui";
import { t } from "../i18n";

type Row = { id: string; name: string; meaning: string; indicator: string; level: string; owner: string };

// Built at render time so the texts follow the language switch.
function detectedTypes(): Row[] {
  const own = t("Acquiring bank");
  return [
    { id: "S1", name: t("Drop in activity"), meaning: t("Far fewer payments than the merchant usually has."),
      indicator: t("Number of payments"), level: "MEDIUM", owner: own },
    { id: "N1", name: t("Sustained drop"), meaning: t("A moderate drop that lasts 3 to 10 days."),
      indicator: t("Number of payments over several days"), level: "MEDIUM", owner: own },
    { id: "S2", name: t("Unusual surge in activity"), meaning: t("Far more payments than usual (event, repeated postings)."),
      indicator: t("Number of payments"), level: "MEDIUM", owner: own },
    { id: "S2", name: t("Unusually high payment amounts"), meaning: t("Amounts far above usual: price change or entry error."),
      indicator: t("Typical payment amount, share of large payments"), level: "MEDIUM", owner: own },
    { id: "S3", name: t("Rise in declined payments"), meaning: t("Many more payments refused than usual."),
      indicator: t("Rejection rate"), level: "HIGH", owner: own },
    { id: "S4", name: t("Activity interruption"), meaning: t("No card payment at all during the day."),
      indicator: t("Number of payments (zero)"), level: "HIGH", owner: own },
    { id: "S4", name: t("Activity stopped during the day"), meaning: t("Payments stop at some hour and do not come back."),
      indicator: t("Time of the last payment, hours without payment"), level: "MEDIUM", owner: own },
    { id: "N4", name: t("One channel stopped"), meaning: t("One channel is silent at a merchant while the others work."),
      indicator: t("Payments per channel"), level: "LOW", owner: own },
    { id: "N5", name: t("Declines on one channel"), meaning: t("Refusals concentrated on one channel at a merchant."),
      indicator: t("Rejection rate per channel"), level: "MEDIUM", owner: own },
    { id: "N6", name: t("Channel outage (several merchants)"), meaning: t("The same channel fails at 3 or more merchants on the same day. Always critical."),
      indicator: t("Payments and rejections per channel, across merchants"), level: "CRITICAL", owner: t("SATIM operations") },
    { id: "N8", name: t("Rise in cancellations"), meaning: t("Many more payments cancelled than usual."),
      indicator: t("Cancellation rate"), level: "LOW", owner: own },
    { id: "N9", name: t("Rise in refunds"), meaning: t("Many more refunds than usual; high when refunds exceed the day's sales."),
      indicator: t("Refund rate, refunds vs sales"), level: "LOW", owner: own },
    { id: "X1", name: t("Payments at unusual hours"), meaning: t("Payments at hours this merchant and its shop type never use."),
      indicator: t("Hours of the payments"), level: "LOW", owner: t("Analyst (watch)") },
  ];
}

function ruleChecks(): Row[] {
  const own = t("Acquiring bank");
  return [
    { id: "R1", name: t("Contactless payment above 2,500 DZD"), meaning: t("An accepted contactless (NFC) payment above the cap."),
      indicator: t("Amount of each contactless payment"), level: "CRITICAL", owner: own },
    { id: "R2", name: t("Food payment above 25,000 DZD"), meaning: t("The further above the limit, the more critical."),
      indicator: t("Amount of each Food & Dining payment"), level: "LOW", owner: own },
    { id: "R3", name: t("Amount above the category limit"), meaning: t("A payment far above what the category usually sees."),
      indicator: t("Amount vs the category's usual range"), level: "LOW", owner: own },
    { id: "R4", name: t("Declined payment retried"), meaning: t("The same card retries right after a refusal."),
      indicator: t("Refusal followed by a new attempt"), level: "LOW", owner: own },
    { id: "R5", name: t("Zero or tiny amount"), meaning: t("A payment of zero or a few dinars (test or entry error)."),
      indicator: t("Amount of each payment"), level: "LOW", owner: own },
    { id: "N10", name: t("Payment recorded twice"), meaning: t("The same card pays the same merchant the same amount within 2 minutes."),
      indicator: t("Card, amount and time of each payment"), level: "LOW", owner: own },
  ];
}

function TypeTable({ rows }: { rows: Row[] }) {
  return (
    <table className="table">
      <thead>
        <tr><th>{t("ID")}</th><th>{t("Anomaly")}</th><th>{t("What it means")}</th><th>{t("Indicator watched")}</th>
          <th>{t("Importance")}</th><th>{t("Who acts")}</th></tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={`${r.id}-${r.name}`}>
            <td className="muted">{r.id}</td>
            <td><strong>{r.name}</strong></td>
            <td className="small">{r.meaning}</td>
            <td className="small">{r.indicator}</td>
            <td><Badge level={r.level} /></td>
            <td className="small">{r.owner}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export default function Rules() {
  return (
    <div>
      <PageHeader title={t("Anomaly types")}
        subtitle={t("What the platform detects and how. Every merchant is compared with its own previous 28 days, adjusted for the day of the week (similar shops while its history is short).")} />
      <Card title={t("Anomalies detected by the engine")}>
        <TypeTable rows={detectedTypes()} />
        <p className="muted small">{t("Importance is the starting level of the type. The final level of each case comes from its priority score (0-100): 20-40 low, 40-60 medium, 60-80 high, 80-100 critical.")}</p>
      </Card>
      <Card title={t("Payment rules also checked")}>
        <TypeTable rows={ruleChecks()} />
        <p className="muted small">{t("Checks on single payments. They are shown beside the anomalies and never change the anomaly predictions.")}</p>
      </Card>
    </div>
  );
}
