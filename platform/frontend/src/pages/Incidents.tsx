import { useState } from "react";
import { Link } from "react-router-dom";
import { query } from "../api";
import { Badge, Card, Empty, ErrorBox, Loading, PageHeader } from "../components/ui";
import { useFilters } from "../context";
import { fmtDate, fmtDzd, fmtPeriod } from "../format";
import { useApi } from "../hooks";
import { Incident, IncidentDetail, Page } from "../types";

export default function Incidents() {
  const { filters } = useFilters();
  const [open, setOpen] = useState<string | null>(null);
  const { data, error, reload } = useApi<Page<Incident>>(`/incidents${query({ start: filters.start, end: filters.end, page_size: 100 })}`);

  return (
    <div>
      <PageHeader title="What first: incident queue"
        subtitle="Alerts that share one cause are grouped into one incident, then ranked by the priority queue with the rule anomalies (contactless cap, food limit): priority score (0-100), then merchants affected, then payments at risk, then the most recent." />
      <Card>
        {error ? <ErrorBox message={error} onRetry={reload} /> : !data ? <Loading /> : (
          <>
            <table className="table table-hover">
              <thead>
                <tr><th className="num">#</th><th>Criticality</th><th>Incident</th><th>Period</th>
                  <th className="num">Merchants</th><th className="num">Severity</th><th className="num">Payments at risk</th></tr>
              </thead>
              <tbody>
                {data.items.map((i) => (
                  <tr key={i.id} onClick={() => setOpen(open === i.id ? null : i.id)}>
                    <td className="num">{i.rank}</td>
                    <td><Badge level={i.criticality} /></td>
                    <td>
                      {i.catalog_id && <span className="muted">{i.catalog_id} · </span>}<strong>{i.type_label}</strong>
                      <span className="muted"> · {i.shared ? `${i.merchants} merchants, one shared cause` : i.merchant_ids[0]}</span>
                    </td>
                    <td>{fmtPeriod(i.start_date, i.end_date)}</td>
                    <td className="num">{i.merchants}</td>
                    <td className="num">{i.severity}</td>
                    <td className="num">{i.impact_dzd > 0 ? fmtDzd(i.impact_dzd) : "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {data.items.length === 0 && <Empty text="No incident in this period." />}
          </>
        )}
      </Card>
      {open && <IncidentPanel id={open} />}
    </div>
  );
}

function IncidentPanel({ id }: { id: string }) {
  const { data: d, error, reload } = useApi<IncidentDetail>(`/incidents/${encodeURIComponent(id)}`);
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!d) return <Loading />;
  return (
    <Card title={`${d.type_label}: ${d.shared ? `${d.merchants} merchants` : d.merchant_ids[0]}, ${fmtPeriod(d.start_date, d.end_date)}`}>
      <p><strong>Do first: </strong>{d.first_action}</p>
      {d.root_cause && <p className="explanation"><strong>{d.rule ? "Rule: " : "Root cause: "}</strong>{d.root_cause}</p>}
      <table className="table">
        <thead><tr><th>Merchant</th><th>Date</th><th>Category</th><th>Sub-type</th><th>Level</th><th className="num">Severity</th><th>Explanation</th></tr></thead>
        <tbody>
          {d.members.map((m) => (
            <tr key={`${m.merchant_id}-${m.date}`}>
              <td><Link to={m.episode_id ? `/anomalies/${m.episode_id}` : `/merchants/${m.merchant_id}`}><strong>{m.merchant_id}</strong></Link></td>
              <td>{fmtDate(m.date)}</td>
              <td className="muted">{m.category}</td>
              <td className="small">{m.anomaly_subtype.replace(/_/g, " ").toLowerCase()}</td>
              <td><Badge level={m.criticality} /></td>
              <td className="num">{m.severity}</td>
              <td className="small">{m.explanation}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}
