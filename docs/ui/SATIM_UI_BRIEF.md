# SATIM UI / UX brief

Research for the UI phase: what SATIM's brand actually is, what comparable products do, and what that means for
each of our screens. Every brand value below was **read from SATIM's own website** (www.satim.dz, Joomla theme
"Red", fetched 28 Nov 2026), not guessed. Sources at the end.

---

## 1. SATIM's identity (measured)

**Logo.** Red disc with a white stylised **S**, wordmark **SATIM** in red underneath. Full lock-up on satim.dz adds
the Arabic name *شركة النقد الآلي و العلاقات التلقائية بين البنوك* and the French name *Société d'Automatisation des
Transactions Interbancaires et de Monétique* in dark grey. Our repo already has the mark (`public/satim-mark.png`)
and the vertical logo (`public/satim-logo.png`); sampled logo red = `#e83038`.

**Colours used by satim.dz** (counted in its theme stylesheet `red2.css`, the site's active skin):

| Role on satim.dz | Colour | Uses | Note |
|---|---|---|---|
| First colour (links, highlights, buttons) | `#d50000` | 228 | the site's real brand red |
| Header bar, hovers | `#a20000` | 31 | darker red |
| Second colour (highlights) | `#ffd600` | 34 | yellow; with `#c00f3c` on `.custom2` overlays |
| Base blue of the template (selection, loaders) | `#0069b0` / `#004b7d` | 209 / 31 | from the base template, secondary |
| Page header / panels background | `#f6f6fa` | 30 | very light grey-blue |
| Dark sections | `#171717` | 34 | near black |
| Body text | `#222` / `#333` | | |

**Font.** Open Sans (300, 400), from Google Fonts. **Shape.** Small radii (4-8 px), flat, white background, red
accents, photography of cards / terminals. **Language.** French first (menu: *Paiement en ligne, Paiement sur TPE,
Retraits sur DAB et GAB, Membres du RMI, Webmarchands certifiés, Carte CIB, Homologation, 3DSecure*), Arabic in the
logo. Use these exact terms in the FR interface (e.g. *TPE*, *DAB / GAB*, *webmarchand*, *RMI*), they are SATIM's
own vocabulary.

**Contrast (WCAG, on white).**

| Colour | Contrast | Verdict |
|---|---|---|
| `#e83038` logo red | 4.28 | **fails** for normal text: logo, stripes, large titles only |
| `#d50000` site red | 5.48 | passes AA: links, buttons (white text on it 5.48) |
| `#a20000` dark red | 8.28 | passes AAA: hover, pressed, critical badge |
| `#0069b0` blue | 5.76 | passes: info / "recovering" |
| `#ffd600` yellow | 1.41 | **never as text**; as a fill with `#171717` text = 12.7 |

---

## 2. Proposed design tokens (replaces the current `:root` in `styles.css`)

```css
:root {
  /* SATIM brand (satim.dz red2.css) */
  --brand: #e83038;          /* logo red: logo, 3px top stripe, active nav marker. Not for text. */
  --accent: #d50000;         /* satim.dz first colour: links, primary buttons (white text 5.48:1) */
  --accent-hover: #a20000;   /* satim.dz header / hover red */
  --accent-soft: #fdecec;
  --brand-yellow: #ffd600;   /* satim.dz second colour: fills only, always with dark text */
  --info: #0069b0;           /* satim.dz base blue */

  /* neutrals (satim.dz) */
  --bg: #f6f6fa; --surface: #ffffff; --border: #e4e7ec; --text: #222222; --muted: #5f6b7a; --dark: #171717;

  /* severity: text + icon + colour, never colour alone */
  --critical: #a20000; --critical-bg: #fdecec;   /* filled badge: white on #a20000 (8.28:1) + "!" icon */
  --high: #b54708;     --high-bg: #fff4e5;
  --medium: #171717;   --medium-bg: #ffd600;     /* SATIM yellow fill, dark text (12.7:1) */
  --low: #5f6b7a;      --low-bg: #f2f4f7;

  /* recovery status of a recommendation */
  --open: #5f6b7a; --recovering: #0069b0; --resolved: #067647; --still-failing: #a20000;

  font-family: "Open Sans", system-ui, -apple-system, "Segoe UI", Roboto, Arial, sans-serif;
  font-variant-numeric: tabular-nums;   /* KPIs and tables: digits line up */
}
```

**The one design rule that matters most: brand red is not alarm red.** SATIM's identity is red and so is
"critical". If buttons, headers and badges are all red, the operator cannot see what is urgent. So:

- brand red only on the logo, the 3 px top stripe, the active menu item and primary buttons;
- severity always as **text + icon + colour** (`! CRITIQUE`), critical as a *filled* dark-red badge, never a red
  border or red text alone;
- everything else neutral grey; colour only where it carries the takeaway (NN/g: start grey, add colour last).

**Font, privacy note.** satim.dz loads Open Sans from Google Fonts. Our platform must not call external services
(data residency, CSP): bundle it (`npm i @fontsource/open-sans`, import 400/600/700 in `main.tsx`) with `system-ui`
as fallback.

---

## 3. What comparable products do (and what we copy)

**Payment-operations monitoring (Anodot, Yuno, Glenbrook).**
1. Monitor anomalies, not dashboards: the landing view is "what is wrong now", not a wall of KPIs.
2. Every alert against its **baseline** ("0 payments vs about 40 usually"), plus how long it lasted.
3. Severity tied to **business impact** (money at risk, merchants affected).
4. Ratio metrics guarded by **volume** (a 50% rejection rate on 2 payments is not an incident).
5. Related anomalies **correlated into one incident** (our network incident: 29 merchants, one card).
6. Every alert carries **what to do** (our recommendation card: action, owner, deadline).
7. Drill-down in seconds: network → channel → merchant → transactions.

**Incident triage consoles (PagerDuty, Jira Service Management, Apache SkyWalking).**
1. Queue defaults to **active items only** (open + acknowledged); resolved items behind a filter.
2. Severity is the primary sort and **stays** after acknowledgement.
3. Repeats folded into one row with an **"N×" badge** (our grouped contactless cards: "12 days").
4. **Inline actions** on the row (Acknowledge / Done) and bulk actions with checkboxes.
5. Detail in a **side panel** so the list stays visible.
6. **Scope buttons**: "Mine / My team / All" (our owner filter on the Action list).
7. History: a **timeline** of firings, recoveries and operator actions.

**Dashboard rules (Nielsen Norman Group).**
1. Operational dashboards show unacceptable deviations **immediately**, at a glance, minimal interaction.
2. Never a number alone: value + comparison (previous period, usual level).
3. Lines with markers for time, bars for comparisons; **no pies, donuts, gauges, 3D**.
4. Direct labels instead of legends; **titles that state the takeaway** ("E-commerce rejections hit 43% on 5 Nov").
5. **Annotate** incidents on time series instead of explaining them verbally.
6. Colour as a secondary cue with icon / label (about 4.5% of users are colour-blind).

---

## 4. Screen by screen (mapped to B2: who opens it, what they decide)

| Screen | First 10 seconds must show | Concrete changes |
|---|---|---|
| **Overview** (SATIM network ops, analyst) | Is anything critical **now**, how much money, what first | 1) top band "**À traiter maintenant**": the top 3 recommendation cards (action, owner, deadline, DZD) above the KPIs; 2) KPI tiles = value + vs previous period + sparkline; 3) daily activity chart with **incident markers** (5 Nov flag) and a grey "usual" band; 4) channel / category as sorted bars, not pies |
| **What first** (queue) | The order to work in | active items by default; severity badge with icon; "N×" badge on grouped rows; inline *Prendre en charge* / *Fait*; detail in a side panel; "Décisions pour SATIM" strip on top (already built) |
| **Anomaly page** | Why, and what to do | recommendation card first; then **observed vs usual** chart with the baseline band and the anomalous days shaded; evidence line; day-by-day timeline incl. operator actions |
| **Action list** | My work | owner scope buttons (SATIM ops / banque / relations commerçants); escalations pinned at top with deadline countdown |
| **Merchant page** | Is this merchant healthy, fading, new | health status chip (life cycle), 28-day activity vs usual, open recommendations |
| **Login** | Trust | full SATIM lock-up (logo + Arabic + French name), product name "Payment Anomaly Intelligence", nothing else |

**Wording (B4).** Plain verbs, numbers with their usual value, SATIM terms in FR (*TPE*, *DAB/GAB*, *webmarchand*,
*paiement en ligne*), never "fraude / suspect" (already enforced by the backend and the build).

---

## 5. If we only have little time: do these first

1. Swap the tokens of §2 into `styles.css` (accent `#d50000`, hover `#a20000`, yellow MEDIUM badge, recovery chips):
   one file, whole app changes.
2. Severity badges with icon + text (`! CRITIQUE`, `▲ ÉLEVÉ`, `● MOYEN`, `○ FAIBLE`).
3. Overview: put the top 3 recommendation cards above the KPI tiles.
4. Incident markers on the daily activity chart (Recharts `ReferenceLine` / `ReferenceArea` on incident dates).
5. Bundle Open Sans locally.

---

## Sources

- SATIM: https://www.satim.dz/index.php/fr/ and its theme stylesheets (`red2.css`, `style.css`, `navigation.css`,
  `logo.png`), fetched 28 Nov 2026.
- Payment operations: Anodot, *Intelligent payment operations* (anodot.com/blog/intelligent-payment-operations-lgen);
  Yuno, *Monitoring and alerting best practices for production payment systems* (y.uno, 2026); Glenbrook,
  *Merchant payments operations: reporting and analytics* (glenbrook.com, 2020).
- Triage consoles: PagerDuty docs, *Operations Console* and *Navigate the Incidents page*; Atlassian, *Navigate the
  alerts list* (Jira Service Management); Apache SkyWalking, *Horizon UI: alarms and incident triage* (2026).
- Dashboards: Nielsen Norman Group, *Dashboards: making charts and graphs easier to understand* (preattentive),
  *Choosing chart types*, *Clutter in charts*, *Contrast in charts*.
