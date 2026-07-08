from django import forms

from .models import Category, ExistingFee

CONSENT_TYPE_CHOICES = ExistingFee.CONSENT_CHOICES
ACT_CHOICES = [("water", "Under Water Act"), ("air", "Under Air Act")]


class FeeCalculatorForm(forms.Form):
    """Validates a calculation request. Used by the JSON API view — kept as a
    real Django form (rather than hand-rolled checks) so validation rules
    live in one obvious, familiar place."""

    category = forms.ChoiceField(choices=[])
    consent_type = forms.ChoiceField(choices=CONSENT_TYPE_CHOICES)
    acts = forms.MultipleChoiceField(choices=ACT_CHOICES)
    capital_investment = forms.DecimalField(min_value=0.01, max_digits=18, decimal_places=2)
    years = forms.IntegerField(min_value=1, max_value=30, required=False, initial=5)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Category choices are data-driven (admin-editable), not hard-coded.
        self.fields["category"].choices = list(Category.objects.values_list("code", "label"))
