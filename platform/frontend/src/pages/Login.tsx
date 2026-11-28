import { FormEvent, useState } from "react";
import { useAuth } from "../context";
import { LangSwitch, t } from "../i18n";

export default function Login() {
  const { signIn } = useAuth();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await signIn(username.trim(), password);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login">
      <div className="login-lang"><LangSwitch /></div>
      <form className="login-card" onSubmit={submit}>
        <div className="lockup">
          <img className="lockup-mark" src="/satim-mark.png" alt="" />
          <div className="lockup-word">SATIM</div>
          <div className="lockup-ar" lang="ar" dir="rtl">شركة النقد الآلي و العلاقات التلقائية بين البنوك</div>
          <div className="lockup-fr" lang="fr">Société d'Automatisation des Transactions Interbancaires et de Monétique</div>
        </div>
        <div className="login-product">{t("Payment Anomaly Intelligence")}</div>
        <label htmlFor="u">{t("Username")}</label>
        <input id="u" autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required autoFocus />
        <label htmlFor="p">{t("Password")}</label>
        <input id="p" type="password" autoComplete="current-password" value={password}
          onChange={(e) => setPassword(e.target.value)} required maxLength={72} />
        {error && <div className="form-error">{error}</div>}
        <button className="btn btn-primary btn-block" disabled={busy || !username || !password}>
          {busy ? t("Signing in…") : t("Sign in")}
        </button>
      </form>
      <p className="login-foot">{t("Internal tool. Operational anomalies only.")}</p>
    </div>
  );
}
