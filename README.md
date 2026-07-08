# GPCB Fees Calculator (Django)

A working Django project that calculates the GPCB consent fee: it runs the
CPCB "CF" slab formula, then applies a new **State Factor** on top of it —
the multiplier you asked to add so the fee GPCB actually charges lands close
to a modest increase over the old fee, instead of the much larger CPCB
increase.

## Quick start

```bash
python -m venv venv
source venv/bin/activate        # venv\Scripts\activate on Windows
pip install -r requirements.txt

python manage.py migrate
python manage.py seed_fee_data  # loads every constant below into the DB
python manage.py createsuperuser  # optional, for /admin/

python manage.py runserver
```

Open `http://127.0.0.1:8000/`. The calculator page posts to
`/api/calculate/` and renders the result — no page reload.

Open `http://127.0.0.1:8000/admin/` (after `createsuperuser`) to edit any
slab, existing fee, or state factor without touching code.

## How the fee is actually calculated

`calculator/engine.py` is the only file that does math — it's deliberately
kept separate from views/templates so you (or a teammate) can unit-test or
reuse it. Reading the docstring at the top of that file is the fastest way
to understand the whole pipeline; the short version:

1. **CF formula** (your Image 1), applied progressively across the CPCB slab
   table (your Image 2) — this is the same idea as income-tax slabs, so it
   works continuously for *any* capital investment amount, not just the 7
   sample points in your sheet:

   ```
   CF = Max fee of the preceding slab + (Diff. of CI) × SF × PIF
   ```

2. **PIF** (Image 3): Green = 1.00, Orange = 1.50, Red = 2.00.

3. **CTE vs CCA multiplier**, read off your spreadsheet:
   - Consent to Establish (CTE): fee per Act = `CF × 2`
   - Consent to Operate (CCA): fee per Act = `CF × 1`
   - "Total (Air + Water)" = sum of `CF-per-act` across whichever Act(s) the
     applicant selects — this is exactly the Water Act / Air Act checkboxes
     on the form.

4. **State Factor** — the new multiplier. `GPCB Final Fee = CPCB Notification
   Fee × State Factor`. CCA is additionally multiplied by the number of
   years applied for (user-entered, default 5). CTE ignores years.

## How the State Factor is derived (per-slab, not averaged)

Your spreadsheet computes, on every one of its 7 benchmark rows:

```
state_factor = (existing_fee × 1.10) / cpcb_notification_fee
```

i.e. "what multiplier turns today's CPCB fee back into roughly a 10% bump
over the old GPCB fee?" That ratio is *very* different at every
slab/category (e.g. for CTE it ranges from ~0.41 at the smallest slab down
to ~0.07 at the largest) — because "existing fee" is a flat step schedule
while the new CPCB fee grows continuously.

**Fixed bug:** an earlier version of this engine collapsed all 7 slabs into
one *averaged* state factor per Consent Type × Category (columns
`AE10:AG10` / `AE30:AG30` in your sheet), applied to every capital
investment amount regardless of size. That's wrong — a ₹1 Crore project and
a ₹1,500 Crore project were being charged the same multiplier.

The calculator now does what the sheet actually does: the entered capital
investment is first placed into its own slab (0-1cr, 1-10cr, 10-50cr,
50-250cr, 250-500cr, 500-1000cr, >1000cr — column B of your sheet, the same
boundaries already used for the CF formula), and that slab's own `AE`/`AF`/
`AG` value (Green/Orange/Red) is applied — not a blended figure. The
`StateFactor` model now has a `slab` foreign key, and `calculate_fee()`
looks up `StateFactor` filtered on that exact slab. Verified against every
one of the sheet's 7 benchmark rows (e.g. ₹1cr/Green/CTE → state factor
0.4125 → final fee ₹16,500, matching column `AH3` exactly).

All the per-slab numbers live in
`calculator/management/commands/seed_fee_data.py` (`CTE_STATE_FACTORS` /
`CCA_STATE_FACTORS`) and in the `StateFactor` table — edit either and
re-run `seed_fee_data`, or edit values straight from `/admin/`.

## Other things worth knowing

- **White category** has no benchmark row anywhere in your sheet (PIF,
  existing CCA fee, or state factor). It's seeded equal to Green's numbers
  as a placeholder so the calculator doesn't break — update
  `seed_fee_data.py` the moment you have GPCB's real figures for White.
- **CTE "existing fee"** doesn't vary by category in your sheet (same value
  for Green/Orange/Red on every CTE row) — that's carried through as-is.
- **Top slab is open-ended** ("exceeding Rs. 1000 Crore", no upper bound) —
  any investment above Rs. 1000 Cr uses that slab's SF (0.0001) continuously,
  and falls back to the Rs. 1500 Cr row's existing-fee/state-factor numbers
  for comparison purposes (your sheet's last defined row).
- **Years** is locked to 5 in the UI (per your earlier instruction on the
  frontend design) but is now wired into the real CCA calculation — if you
  want it editable so applicants can request fewer years, it's a two-line
  change in `calculator/templates/calculator/index.html` (swap the `.locked`
  div back to a number input, like the Total Capital Investment field).

## Project layout

```
gpcb_fees_calculator/
├── manage.py
├── requirements.txt
├── gpcb_project/          # Django settings/urls
└── calculator/
    ├── models.py          # Category, FeeSlab, ExistingFee, StateFactor
    ├── engine.py           # all the math — read this first
    ├── forms.py            # validates the calculate API payload
    ├── views.py             # index page + /api/calculate/ JSON endpoint
    ├── admin.py              # every model is admin-editable
    ├── management/commands/seed_fee_data.py   # loads the constants above
    └── templates/calculator/index.html         # the calculator UI
```

## Extending this

- Add a `Charge` / `Application` model if you want to persist every
  calculation (useful for an audit trail) — the `calculate_fee()` return
  dict already has everything you'd want to store.
- The API returns plain JSON, so it's straightforward to call from your
  existing `gpcb_ml_expi` Flask service or dashboard if you'd rather keep
  one calculation engine shared across both projects.

## Session management (new)

Launching the app now opens a **Welcome Screen** (`/`) instead of the
calculator directly:

- **Start a New Session** — creates a `Session` row (UUID id) and opens the
  calculator scoped to it at `/session/<id>/`.
- **Continue Previous Session** (`/sessions/`) — lists every saved session,
  most recently modified first, with its status (in progress / ended),
  created date, start time, last-modified time, and duration once ended.
  Clicking one reopens `/session/<id>/` with every field and the last
  calculation restored exactly as it was.
- **End Session** — small button, top-right of the calculator page. Saves
  the current fields, records the end time and duration, marks the session
  ended, and returns to the Welcome Screen. The app itself never closes.

All of this lives in the new `Session` model (`calculator/models.py`,
migration `0003_session.py`) plus a handful of new views in
`calculator/views.py` (`welcome`, `session_list`, `start_session`,
`session_app`, `end_session`, `calculate_fee_api_for_session`) and three new
templates (`welcome.html`, `sessions_list.html`, `session_app.html`).

**Nothing existing was removed or changed in behaviour.** The original,
session-less calculator page and its API are untouched and still reachable
at `/legacy/` and `/api/calculate/` — the new flow was added alongside them,
not in place of them. The one small settings change is `TIME_ZONE`, switched
from `UTC` to `Asia/Kolkata` so session timestamps display in local time.
