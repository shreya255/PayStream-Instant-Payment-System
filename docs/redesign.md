# Web app redesign

**Why:** PayStream is a portfolio project. It has to impress in the first seconds of a demo and still
hold up when someone uses it. The payment, fraud and assistant code keep their behaviour.

**Decided**
- Dark only: layered blacks (#050505 to #1A1A1A) with orange (#FF5500, #FF7A00) and amber (#FFB347).
  No purple or blue. Red is kept for critical risk and failures, green for money received.
- Space Grotesk for headings and amounts, Inter for text, aligned digits for money.
- Every figure comes from the API. Animations follow real events only: assistant tool calls,
  WebSocket notifications, confirmed payments.
- Savings goals are targets measured against what was really saved (money in minus money out since
  the goal was set). They don't move money. Alternatives considered: real pots (new ledger movements,
  a project of its own) and no goals at all.
- three.js only for the landing card and the assistant's orb, loaded on demand, with flat versions for
  phones and reduced motion. No GSAP: Framer Motion covers it.
- Regular users never see risk scores; the radar and gauges are for analysts and admins.

**Backend additions:** `GET /wallet/history`, `GET /wallet/activity`, `GET /wallet/health`, savings
goals (`/goals`, migration 0005).
