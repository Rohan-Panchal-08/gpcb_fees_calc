"""
GPCB Fees calculation engine.

This module has exactly one job: turn (capital investment, category, consent
type, acts, years) into a full fee breakdown. It's kept free of
request/response/view concerns so it can be unit tested and re-used (e.g. from
the admin, a management command, or a future API version) on its own.

--------------------------------------------------------------------------
Where every number/formula comes from
--------------------------------------------------------------------------

1. CPCB "CF" formula (the image you sent):

       CF = Max fee of the preceding slab + (Diff. of CI) * SF * PIF

   This is a *progressive* slab formula — same idea as income tax slabs.
   `compute_cf()` below implements it generically for any capital investment,
   not just the 7 benchmark points in your sheet.

2. CPCB slab / SF table — the 7 rows in your second image, reproduced in the
   FeeSlab table (seeded by calculator/management/commands/seed_fee_data.py).

3. PIF (Pollution Index Factor) — your third image: Green=1.00, Orange=1.50,
   Red=2.00. Stored on Category.pif.

4. CTE vs CCA multiplier — from your spreadsheet:
       CTE (Consent to Establish) fee per Act = CF x 2
       CCA (Consent to Operate)   fee per Act = CF x 1
   "Total (Air + Water)" in the sheet = CF-per-act summed across whichever
   Act(s) apply. That maps directly onto the "Consent Under: Water Act / Air
   Act" checkboxes in the form — select one or both.

5. State Factor / GPCB fee — the multiplier on top of the CPCB fee. In
   your sheet, columns AE:AG on every row solve:

       state_factor = 1 - rebate
       rebate       = (Total CTE - CTE existing) / Total CTE
                     = (cpcb_notification_fee - existing_fee * 1.10) / cpcb_notification_fee

   which algebraically is just state_factor = (existing_fee * 1.10) /
   cpcb_notification_fee, solved once per slab at that slab's own
   benchmark investment amount (Rs. 1cr, 10cr, 50cr, 250cr, 500cr, 1000cr,
   1500cr) and stored per-slab in StateFactor (seeded from CTE_STATE_FACTORS
   / CCA_STATE_FACTORS in seed_fee_data.py).

   Whichever slab the entered capital investment falls into
   (get_slab_for_investment), the multiplier applied to that investment's
   CPCB notification fee is no longer a flat per-slab lookup — it's a
   linear interpolation *of the state factor itself* between the previous
   slab's own calibrated factor and this slab's own calibrated factor,
   based on where the investment sits between this slab's lower and upper
   bound:

       fraction = (capital_investment - slab.lower_bound) /
                  (slab.upper_bound - slab.lower_bound)
       state_factor = prev_slab_factor +
                      (this_slab_factor - prev_slab_factor) * fraction

   This uses only the two factors that were already seeded (no new ratio
   is solved) — it just blends between them:

     - At the bottom edge of the slab (fraction = 0) it equals the
       *previous* slab's factor, i.e. the value that was in force on the
       last rupee before the boundary. That removes the jump: crossing a
       slab boundary no longer causes a sudden change in fee.
     - At the top edge of the slab (fraction = 1) it equals this slab's
       own calibrated factor, so the 7 benchmark points still match
       exactly.
     - Green / Orange / Red each interpolate along their own two factors,
       so category differentiation is preserved throughout the slab.

   The first slab (order 1) has no preceding slab to anchor to, and the
   last, open-ended slab has no upper bound to interpolate towards — both
   fall back to their own flat calibrated factor, same as before. See
   `get_state_factor()` below.

6. Years — only CCA (Consent to Operate) is a recurring/annual charge, so
   the final CCA fee is multiplied by "years applied for" (your sheet does
   this too, e.g. `=M23*5`). CTE is a one-time fee and ignores years.

7. White category — not covered by the CPCB notification table or by any
   existing-fee benchmark in your sheet, so the calculator refuses to
   quote a fee for it rather than silently guessing.

--------------------------------------------------------------------------
"""
from decimal import Decimal

from .models import Category, ExistingFee, FeeSlab, StateFactor


def get_slabs():
    return list(FeeSlab.objects.order_by("order"))


def compute_cf(capital_investment: Decimal, pif: Decimal, slabs=None) -> Decimal:
    """CF = Max fee of preceding slab + (Diff. of CI) * SF * PIF, applied
    progressively across every slab boundary below the investment amount."""
    slabs = slabs or get_slabs()
    cf = Decimal("0")
    lower = Decimal("0")

    for slab in slabs:
        upper = slab.upper_bound
        if upper is None or capital_investment <= upper:
            width = capital_investment - lower
            cf += width * slab.scale_factor * pif
            return cf
        width = upper - lower
        cf += width * slab.scale_factor * pif
        lower = upper

    return cf


def get_slab_for_investment(capital_investment: Decimal, slabs=None) -> FeeSlab:
    slabs = slabs or get_slabs()
    for slab in slabs:
        if slab.upper_bound is None or capital_investment <= slab.upper_bound:
            return slab
    return slabs[-1]


def get_previous_slab(slab, slabs=None):
    """The slab immediately below this one in `order`, or None if `slab`
    is the first slab. Used to find the lower boundary of `slab` (=
    previous slab's upper_bound) and the factor to interpolate from."""
    slabs = slabs or get_slabs()
    for candidate in slabs:
        if candidate.order == slab.order - 1:
            return candidate
    return None


class FeeCalculationError(ValueError):
    pass


def _calibrated_total(slab, consent_type, category):
    """The GPCB fee benchmark (existing fee * 1.10, for BOTH Acts combined —
    exactly column V / AH in your sheet) at this slab's own upper boundary.
    Returns None if there's no existing-fee row for this combination."""
    existing = ExistingFee.objects.filter(
        slab=slab, consent_type=consent_type, category=category
    ).first()
    if existing is None:
        return None
    return existing.amount * Decimal("1.10")


def _lookup_factor(slab, consent_type, category):
    obj = StateFactor.objects.filter(
        slab=slab, consent_type=consent_type, category=category
    ).first()
    if obj is None:
        raise FeeCalculationError(
            f"Missing state factor for slab {slab.order} "
            f"({consent_type} / {category.label}) — add it in the admin."
        )
    return obj.factor


def get_state_factor(slab, consent_type, category, capital_investment, slabs=None):
    """The GPCB state factor for the entered capital investment.

    Rather than applying this slab's own calibrated factor flat across the
    whole slab, the factor itself is linearly interpolated between the
    *previous* slab's factor (at this slab's lower bound) and *this*
    slab's own factor (at this slab's upper bound), based on where
    `capital_investment` sits inside the slab. See the module docstring
    (section 5) for the full explanation. No new ratio is solved — this
    only blends the two already-seeded StateFactor rows.

    Falls back to the flat, un-interpolated factor (old behaviour) for the
    first slab (nothing to anchor to below it) and the open-ended last
    slab (no upper bound to interpolate towards).
    """
    slabs = slabs or get_slabs()
    this_factor = _lookup_factor(slab, consent_type, category)

    prev_slab = get_previous_slab(slab, slabs)
    if prev_slab is None or slab.upper_bound is None:
        return this_factor

    prev_factor = _lookup_factor(prev_slab, consent_type, category)
    lower_bound = prev_slab.upper_bound
    upper_bound = slab.upper_bound

    fraction = (capital_investment - lower_bound) / (upper_bound - lower_bound)
    # Defensive clamp — capital_investment should already be inside
    # (lower_bound, upper_bound] given get_slab_for_investment placed it
    # in this slab, but guard against edge-case rounding anyway.
    fraction = max(Decimal("0"), min(Decimal("1"), fraction))

    return prev_factor + (this_factor - prev_factor) * fraction


def calculate_fee(capital_investment: Decimal, category_code: str, consent_type: str,
                   acts: list, years: int = 5) -> dict:
    """
    acts: any non-empty subset of {"water", "air"}
    consent_type: "CTE" or "CCA"
    """
    try:
        category = Category.objects.get(code=category_code)
    except Category.DoesNotExist:
        raise FeeCalculationError(f"Unknown category '{category_code}'.")

    if category.code == Category.WHITE:
        raise FeeCalculationError(
            "Fee calculation is not applicable for industries under the White category."
        )

    if consent_type not in (ExistingFee.CTE, ExistingFee.CCA):
        raise FeeCalculationError(f"Unknown consent type '{consent_type}'.")

    acts = [a for a in acts if a in ("water", "air")]
    if not acts:
        raise FeeCalculationError("Select at least one Act (Water and/or Air).")

    if capital_investment <= 0:
        raise FeeCalculationError("Capital investment must be greater than zero.")

    slabs = get_slabs()
    cf = compute_cf(capital_investment, category.pif, slabs)

    per_act_multiplier = Decimal("2") if consent_type == ExistingFee.CTE else Decimal("1")
    fee_per_act = cf * per_act_multiplier

    # Sheet columns G (Air) and J (Water): each selected Act's own
    # notification fee is CF x multiplier, computed individually, then
    # Total = Air + Water (M = G+J) — not a collapsed CF x multiplier x
    # count shortcut.
    notification_fee_by_act = {
        "air": fee_per_act if "air" in acts else Decimal("0"),
        "water": fee_per_act if "water" in acts else Decimal("0"),
    }
    cpcb_notification_fee = notification_fee_by_act["air"] + notification_fee_by_act["water"]

    slab = get_slab_for_investment(capital_investment, slabs)

    existing_fee_obj = ExistingFee.objects.filter(
        slab=slab, consent_type=consent_type, category=category
    ).first()
    existing_fee = existing_fee_obj.amount if existing_fee_obj else None

    # Interpolated lookup: whichever slab the entered investment falls
    # into, blend that slab's own state factor with the previous slab's
    # factor based on position within the slab (see get_state_factor),
    # then apply it onto the CPCB notification fee computed for the
    # actual entered investment.
    state_factor = get_state_factor(slab, consent_type, category, capital_investment, slabs)
    gpcb_annual_fee = cpcb_notification_fee * state_factor

    if consent_type == ExistingFee.CCA:
        years = max(int(years or 1), 1)
        gpcb_final_fee = gpcb_annual_fee * years
    else:
        years = 1
        gpcb_final_fee = gpcb_annual_fee

    # Per-act breakdown (Air / Water) for the results UI — the CF formula is
    # identical for both acts (your sheet: J = G on every row), so the final
    # fee simply splits evenly across whichever act(s) were selected.
    act_final_fee = gpcb_final_fee / len(acts)
    fee_by_act = {
        "air": act_final_fee if "air" in acts else Decimal("0"),
        "water": act_final_fee if "water" in acts else Decimal("0"),
    }

    return {
        "category_code": category.code,
        "category_label": category.label,
        "pif": category.pif,
        "consent_type": consent_type,
        "acts": acts,
        "capital_investment": capital_investment,
        "capital_investment_lakh": capital_investment / Decimal("100000"),
        "slab_order": slab.order,
        "slab_label": str(slab),
        "cf_per_act": cf,
        "fee_per_act": fee_per_act,
        "notification_fee_by_act": notification_fee_by_act,
        "cpcb_notification_fee": cpcb_notification_fee,
        "existing_fee": existing_fee,
        "state_factor": state_factor,
        "gpcb_annual_fee": gpcb_annual_fee,
        "years": years,
        "gpcb_final_fee": gpcb_final_fee,
        "fee_by_act": fee_by_act,
    }
