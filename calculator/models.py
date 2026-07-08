import uuid

from django.db import models


class Category(models.Model):
    """Category of Industrial Sector — Green / Orange / Red / White.

    Each category carries a Pollution Index Factor (PIF), the multiplier used
    directly inside the CPCB 'CF' formula (see Image 3 / the Gazette table you
    supplied: Green=1.00, Orange=1.50, Red=2.00). White is not covered by the
    notification table you shared, so it is seeded at 1.00 (same as Green) —
    change it in the admin the moment you have the real figure.
    """

    GREEN = "green"
    ORANGE = "orange"
    RED = "red"
    WHITE = "white"
    CODE_CHOICES = [
        (GREEN, "Green"),
        (ORANGE, "Orange"),
        (RED, "Red"),
        (WHITE, "White"),
    ]

    code = models.CharField(max_length=10, choices=CODE_CHOICES, unique=True)
    label = models.CharField(max_length=30)
    pif = models.DecimalField(
        max_digits=6, decimal_places=3,
        help_text="Pollution Index Factor used in the CPCB CF formula.",
    )
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order"]
        verbose_name_plural = "Categories"

    def __str__(self):
        return f"{self.label} (PIF {self.pif})"


class FeeSlab(models.Model):
    """One capital-investment slab of the CPCB scale used in the CF formula.

    `upper_bound` is left blank/NULL for the final, open-ended slab
    ("exceeding Rs. 1000 Crore" in the notification table).
    """

    order = models.PositiveSmallIntegerField(unique=True)
    label = models.CharField(max_length=120, blank=True)
    upper_bound = models.DecimalField(
        max_digits=18, decimal_places=2, null=True, blank=True,
        help_text="Rupees. Leave blank for the open-ended top slab.",
    )
    scale_factor = models.DecimalField(
        max_digits=10, decimal_places=6,
        help_text="SF for this slab, e.g. 0.001 represents 0.100%.",
    )

    class Meta:
        ordering = ["order"]

    def __str__(self):
        bound = f"up to Rs. {self.upper_bound:,.0f}" if self.upper_bound else "above the last defined slab"
        return f"Slab {self.order} ({bound}) — SF {self.scale_factor}"


class ExistingFee(models.Model):
    """GPCB's pre-notification ('old') fee schedule.

    Used two ways in the calculator: (1) shown to the applicant for
    comparison, and (2) it's the benchmark the State Factor was derived
    against — see StateFactor below and the README for the full derivation.
    """

    CTE = "CTE"
    CCA = "CCA"
    CONSENT_CHOICES = [
        (CTE, "Consent to Establish"),
        (CCA, "Consent to Operate"),
    ]

    slab = models.ForeignKey(FeeSlab, on_delete=models.CASCADE, related_name="existing_fees")
    consent_type = models.CharField(max_length=3, choices=CONSENT_CHOICES)
    category = models.ForeignKey(Category, on_delete=models.CASCADE)
    amount = models.DecimalField(max_digits=14, decimal_places=2)

    class Meta:
        unique_together = ("slab", "consent_type", "category")
        ordering = ["consent_type", "slab__order", "category__order"]

    def __str__(self):
        return f"{self.consent_type} / {self.category.label} / slab {self.slab.order}: Rs.{self.amount}"


class StateFactor(models.Model):
    """The new GPCB multiplier applied on top of the CPCB-notification fee.

    This is the number your spreadsheet was solving for on each row:
        state_factor = (existing_fee * 1.10) / cpcb_notification_fee

    That ratio is different at every slab (columns AE:AG on each row of your
    sheet, e.g. AE3:AG9 for CTE and AE23:AG29 for CCA), so this table stores
    **one factor per FeeSlab x Consent Type x Category** — the exact value
    from that slab's row — rather than a single average across every slab.
    The calculator looks up the row matching whichever slab the entered
    capital investment falls into (the same slab used for the CF formula),
    so the multiplier always corresponds to the correct 0-1cr / 1-10cr /
    10-50cr / ... bracket instead of a blended figure. Swap in a different
    figure any time straight from the admin; the calculator re-reads this
    table on every request.
    """

    slab = models.ForeignKey(FeeSlab, on_delete=models.CASCADE, related_name="state_factors")
    consent_type = models.CharField(max_length=3, choices=ExistingFee.CONSENT_CHOICES)
    category = models.ForeignKey(Category, on_delete=models.CASCADE)
    factor = models.DecimalField(max_digits=9, decimal_places=6)

    class Meta:
        unique_together = ("slab", "consent_type", "category")
        ordering = ["consent_type", "slab__order", "category__order"]

    def __str__(self):
        return f"{self.consent_type} / {self.category.label} / slab {self.slab.order}: x{self.factor}"


class Session(models.Model):
    """A resumable working session of the fee calculator.

    Everything needed to pause and later restore a user's work lives here:
    every input field they've entered, the last fee calculation shown on
    screen, and timing metadata for the "Continue Previous Session" list.

    The primary key IS the session id shown to the user (a UUID) — there's
    no separate id column to keep in sync, and the database's own primary
    key constraint is what guarantees no two sessions can ever collide.
    """

    ACTIVE = "active"
    ENDED = "ended"
    STATUS_CHOICES = [
        (ACTIVE, "Active"),
        (ENDED, "Ended"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    last_modified = models.DateTimeField(auto_now=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    duration_seconds = models.PositiveIntegerField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=ACTIVE)

    # Full application state as of the last calculation or the last time
    # "End Session" was pressed — every input field plus the last fee
    # breakdown, so the screen can be rebuilt exactly as it was.
    state = models.JSONField(default=dict, blank=True)

    # Name of this session's dedicated Excel workbook (exports/<this>.xlsx).
    # Set once, at session creation, so the filename never changes even
    # though `created_at` is used to build it — see calculator/excel_export.py.
    excel_filename = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-last_modified"]

    def __str__(self):
        return f"Session {self.short_id} ({self.status})"

    @property
    def short_id(self):
        return str(self.id)[:8]

    @property
    def duration_display(self):
        """Human-readable duration for the session list, e.g. '12m 4s'."""
        if self.duration_seconds is None:
            return None
        total = int(self.duration_seconds)
        hours, remainder = divmod(total, 3600)
        minutes, seconds = divmod(remainder, 60)
        if hours:
            return f"{hours}h {minutes}m {seconds}s"
        if minutes:
            return f"{minutes}m {seconds}s"
        return f"{seconds}s"
