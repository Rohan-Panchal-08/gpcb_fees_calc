"""
Seeds Category / FeeSlab / ExistingFee / StateFactor from the constants
extracted out of Fee_calculator.xlsx and the three images you shared.

Safe to re-run any time — it upserts (update_or_create) rather than
duplicating rows, so if you tweak a number below you can just re-run:

    python manage.py seed_fee_data
"""
from decimal import Decimal

from django.core.management.base import BaseCommand

from calculator.models import Category, ExistingFee, FeeSlab, StateFactor

CTE = ExistingFee.CTE
CCA = ExistingFee.CCA

# ---------------------------------------------------------------------------
# 1. Categories + PIF  (Image 3 — CPCB Gazette table)
# ---------------------------------------------------------------------------
CATEGORIES = [
    # code,    label,     pif,    order
    ("green",  "Green",   "1.00", 1),
    ("orange", "Orange",  "1.50", 2),
    ("red",    "Red",     "2.00", 3),
    # Not present in the notification table you shared — seeded at 1.00
    # (same treatment as Green) as a placeholder. Update the moment you have
    # GPCB's real PIF for White category industries.
    ("white",  "White",   "1.00", 4),
]

# ---------------------------------------------------------------------------
# 2. Capital-investment slabs + SF (Image 2 — identical table used for both
#    CTE and CCA in your sheet: columns C3:C9 and C23:C29 match exactly)
# ---------------------------------------------------------------------------
SLABS = [
    # order, upper_bound (Rs, None = open-ended),  scale_factor,  label
    (1, "10000000",     "0.001",   "Rs. 1 Crore and below"),
    (2, "100000000",    "0.0008",  "Exceeding Rs. 1 Crore but not exceeding Rs. 10 Crores"),
    (3, "500000000",    "0.0006",  "Exceeding Rs. 10 Crores but not exceeding Rs. 50 Crores"),
    (4, "2500000000",   "0.0004",  "Exceeding Rs. 50 Crores but not exceeding Rs. 250 Crores"),
    (5, "5000000000",   "0.0003",  "Exceeding Rs. 250 Crores but not exceeding Rs. 500 Crores"),
    (6, "10000000000",  "0.0002",  "Exceeding Rs. 500 Crores but not exceeding Rs. 1000 Crores"),
    (7, None,           "0.0001",  "Exceeding Rs. 1000 Crores"),
]

# ---------------------------------------------------------------------------
# 3. Existing (pre-notification) GPCB fee schedule, by slab order.
#    CTE existing didn't vary by category in your sheet (P/Q/R identical on
#    every CTE row); CCA existing does vary by category.
# ---------------------------------------------------------------------------
CTE_EXISTING = {
    # slab_order: amount  (same for green/orange/red)
    1: "15000",
    2: "65000",
    3: "150000",
    4: "300000",
    5: "500000",
    6: "700000",
    7: "1000000",
}

CCA_EXISTING = {
    # slab_order: {category_code: amount}
    1: {"green": "5500",  "orange": "7800",  "red": "10000"},
    2: {"green": "5500",  "orange": "8700",  "red": "11000"},
    3: {"green": "20250", "orange": "26000", "red": "50000"},
    4: {"green": "32500", "orange": "41400", "red": "72500"},
    5: {"green": "33250", "orange": "44300", "red": "95000"},
    6: {"green": "34000", "orange": "49800", "red": "127500"},
    7: {"green": "37000", "orange": "62500", "red": "160000"},
}

# White category has no benchmark row in your sheet — seeded equal to Green
# as a placeholder (same caveat as the PIF above).
for _slab, _cats in CCA_EXISTING.items():
    _cats["white"] = _cats["green"]

# ---------------------------------------------------------------------------
# 4. State Factor — (existing_fee * 1.10) / cpcb_notification_fee, kept
#    PER SLAB exactly as it appears on each row of your sheet (columns
#    AE:AG on rows 3-9 for CTE, rows 23-29 for CCA — Green/Orange/Red).
#
#    This used to be flattened into a single average per category
#    (AE10:AG10 / AE30:AG30), which meant every investment amount was
#    charged the same multiplier regardless of which slab it actually fell
#    in. That was the core bug: the entered capital investment must first
#    be placed into its slab (0-1cr, 1-10cr, 10-50cr, 50-250cr, 250-500cr,
#    500-1000cr, >1000cr — column B of the sheet), and THAT slab's own
#    state factor is what gets applied. Fixed below: one row per slab.
# ---------------------------------------------------------------------------
CTE_STATE_FACTORS = {
    # slab_order: {category_code: factor}   (from AE:AG, rows 3-9)
    1: {"green": "0.4125",              "orange": "0.275",               "red": "0.20625"},
    2: {"green": "0.2179878048780488",  "orange": "0.14532520325203258", "red": "0.1089939024390244"},
    3: {"green": "0.12810559006211175", "orange": "0.0854037267080745",  "red": "0.06405279503105588"},
    4: {"green": "0.07352941176470584", "orange": "0.0490196078431373", "red": "0.03676470588235292"},
    5: {"green": "0.07345085470085466", "orange": "0.04896723646723644","red": "0.036725427350427386"},
    6: {"green": "0.06702646239554322", "orange": "0.044684308263695405","red": "0.03351323119777161"},
    7: {"green": "0.08155397390272834", "orange": "0.05436931593515226","red": "0.040776986951364225"},
}

CCA_STATE_FACTORS = {
    # slab_order: {category_code: factor}   (from AE:AG, rows 23-29)
    1: {"green": "0.3025",               "orange": "0.28600000000000003", "red": "0.275"},
    2: {"green": "0.036890243902439",    "orange": "0.03890243902439028", "red": "0.036890243902439"},
    3: {"green": "0.034588509316770155", "orange": "0.029606625258799202","red": "0.04270186335403725"},
    4: {"green": "0.015931372549019662", "orange": "0.013529411764705901","red": "0.017769607843137303"},
    5: {"green": "0.009768963675213627", "orange": "0.008676994301994312","red": "0.013955662393162371"},
    6: {"green": "0.006511142061281339", "orange": "0.00635793871866297", "red": "0.012208391364902482"},
    7: {"green": "0.006034994068801924", "orange": "0.006796164491894019","red": "0.013048635824436494"},
}

# White has no benchmark row in the sheet for either table — placeholder,
# same treatment as Green (same caveat as PIF/CTE-existing above).
for _table in (CTE_STATE_FACTORS, CCA_STATE_FACTORS):
    for _slab, _cats in _table.items():
        _cats["white"] = _cats["green"]

STATE_FACTORS = {CTE: CTE_STATE_FACTORS, CCA: CCA_STATE_FACTORS}


class Command(BaseCommand):
    help = "Seed Category / FeeSlab / ExistingFee / StateFactor reference data."

    def handle(self, *args, **options):
        categories = {}
        for code, label, pif, order in CATEGORIES:
            obj, created = Category.objects.update_or_create(
                code=code,
                defaults={"label": label, "pif": Decimal(pif), "order": order},
            )
            categories[code] = obj
            self.stdout.write(f"  {'created' if created else 'updated'} category {label}")

        slabs = {}
        for order, upper_bound, sf, label in SLABS:
            obj, created = FeeSlab.objects.update_or_create(
                order=order,
                defaults={
                    "upper_bound": Decimal(upper_bound) if upper_bound is not None else None,
                    "scale_factor": Decimal(sf),
                    "label": label,
                },
            )
            slabs[order] = obj
            self.stdout.write(f"  {'created' if created else 'updated'} slab {order}")

        for order, amount in CTE_EXISTING.items():
            for code, category in categories.items():
                if code == "white":
                    continue  # no CTE-existing benchmark for White; leave unset
                ExistingFee.objects.update_or_create(
                    slab=slabs[order], consent_type=CTE, category=category,
                    defaults={"amount": Decimal(amount)},
                )

        for order, by_cat in CCA_EXISTING.items():
            for code, amount in by_cat.items():
                ExistingFee.objects.update_or_create(
                    slab=slabs[order], consent_type=CCA, category=categories[code],
                    defaults={"amount": Decimal(amount)},
                )
        self.stdout.write("  existing-fee schedule seeded (CTE + CCA)")

        for consent_type, by_slab in STATE_FACTORS.items():
            for order, by_cat in by_slab.items():
                for code, factor in by_cat.items():
                    StateFactor.objects.update_or_create(
                        slab=slabs[order], consent_type=consent_type, category=categories[code],
                        defaults={"factor": Decimal(factor)},
                    )
        self.stdout.write("  state factors seeded per-slab (CTE + CCA)")

        self.stdout.write(self.style.SUCCESS("Fee data seeded successfully."))
