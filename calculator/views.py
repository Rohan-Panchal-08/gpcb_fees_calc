import json
from decimal import Decimal, InvalidOperation

from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import excel_export
from .engine import FeeCalculationError, calculate_fee
from .forms import FeeCalculatorForm
from .models import Category, Session


def index(request):
    """Render the calculator page. Category cards are built from the DB so
    adding/renaming a category (or changing its PIF) never needs a template
    edit.

    This is the original, session-less calculator page. It's kept fully
    intact and reachable at /legacy/ for backward compatibility — the new
    Welcome Screen / session flow lives alongside it, not in place of it.
    """
    categories = Category.objects.order_by("order")
    return render(request, "calculator/index.html", {"categories": categories})


def _decimal_or_none(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {k: _decimal_or_none(v) for k, v in value.items()}
    return value


def _process_calculation_payload(payload):
    """Shared calculation core used by both the original session-less API
    and the new per-session API, so the validation/calculation logic lives
    in exactly one place. Returns (result_dict, None) on success, or
    (None, JsonResponse) if validation/calculation failed."""
    # QueryDict-style data so Django's MultipleChoiceField works cleanly.
    form_data = {
        "category": payload.get("category", ""),
        "consent_type": payload.get("consent_type", ""),
        "acts": payload.get("acts", []),
        "capital_investment": payload.get("capital_investment", ""),
        "years": payload.get("years", 5),
    }
    form = FeeCalculatorForm(form_data)
    if not form.is_valid():
        return None, JsonResponse({"error": form.errors.get_json_data()}, status=400)

    cleaned = form.cleaned_data
    try:
        result = calculate_fee(
            capital_investment=cleaned["capital_investment"],
            category_code=cleaned["category"],
            consent_type=cleaned["consent_type"],
            acts=cleaned["acts"],
            years=cleaned.get("years") or 5,
        )
    except FeeCalculationError as exc:
        return None, JsonResponse({"error": str(exc)}, status=400)
    except (InvalidOperation, ValueError) as exc:
        return None, JsonResponse({"error": f"Invalid input: {exc}"}, status=400)

    return result, None


@require_POST
def calculate_fee_api(request):
    """POST JSON: {category, consent_type, acts: [...], capital_investment, years}
    Returns the full breakdown, including which State Factor was applied —
    this is the field the frontend highlights for the user.

    Original, session-less endpoint — behaviour is unchanged from before;
    it now simply delegates to `_process_calculation_payload` internally.
    """
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"error": "Malformed request body."}, status=400)

    result, error_response = _process_calculation_payload(payload)
    if error_response is not None:
        return error_response

    return JsonResponse({k: _decimal_or_none(v) for k, v in result.items()})


# ---------------------------------------------------------------------------
# Session management
# ---------------------------------------------------------------------------

def welcome(request):
    """Landing screen shown whenever the app is launched: "Start a New
    Session" or "Continue Previous Session"."""
    return render(request, "calculator/welcome.html")


def session_list(request):
    """"Continue Previous Session" screen — every saved session, most
    recently modified first."""
    sessions = Session.objects.all()  # Meta.ordering already does -last_modified
    return render(request, "calculator/sessions_list.html", {"sessions": sessions})


@require_POST
def start_session(request):
    """Creates a brand new session and opens the main calculator app for
    it. Session ids are UUIDs (astronomically unlikely to collide), but we
    still guard against a duplicate primary key explicitly rather than
    assuming it can never happen."""
    from django.db import IntegrityError

    session = None
    for _ in range(5):
        try:
            session = Session.objects.create()
            break
        except IntegrityError:
            continue

    if session is None:
        return redirect("calculator:welcome")

    # Every session gets its own Excel workbook the moment it's created —
    # failure here must never stop the user from starting the session.
    excel_export.ensure_workbook(session)

    return redirect("calculator:session_app", session_id=session.id)


def session_app(request, session_id):
    """The main calculator app, scoped to one session. Restores whatever
    state (inputs + last calculation) was saved for this session."""
    try:
        session = Session.objects.get(id=session_id)
    except Session.DoesNotExist:
        return redirect("calculator:welcome")

    categories = Category.objects.order_by("order")
    state = session.state or {}
    # Guard against "</script>" prematurely closing the inline JSON block.
    state_json = json.dumps(state).replace("</", "<\\/")

    return render(request, "calculator/session_app.html", {
        "categories": categories,
        "session": session,
        "state_json": state_json,
    })


@require_POST
def end_session(request, session_id):
    """Saves the final state, records End Time + Duration, and marks the
    session ended. The app itself never closes — the browser is sent back
    to the Welcome Screen."""
    try:
        session = Session.objects.get(id=session_id)
    except Session.DoesNotExist:
        return JsonResponse(
            {"error": "Session not found. It may have already been removed."}, status=404
        )

    try:
        payload = json.loads(request.body.decode("utf-8")) if request.body else {}
    except (json.JSONDecodeError, UnicodeDecodeError):
        payload = {}

    inputs = payload.get("inputs")
    if isinstance(inputs, dict):
        state = session.state or {}
        state["inputs"] = inputs
        session.state = state

    now = timezone.now()
    session.ended_at = now
    session.status = Session.ENDED
    session.duration_seconds = max(int((now - session.created_at).total_seconds()), 0)
    session.save()

    return JsonResponse({"ok": True, "redirect": reverse("calculator:welcome")})


@require_POST
def calculate_fee_api_for_session(request, session_id):
    """Same calculation as `calculate_fee_api`, but also persists the
    inputs + result onto the session so they can be restored later, and
    (see the Excel export feature) logs a row to the session's workbook."""
    try:
        session = Session.objects.get(id=session_id)
    except Session.DoesNotExist:
        return JsonResponse(
            {"error": "Session not found. It may have already been removed."}, status=404
        )

    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"error": "Malformed request body."}, status=400)

    result, error_response = _process_calculation_payload(payload)
    if error_response is not None:
        return error_response

    serializable_result = {k: _decimal_or_none(v) for k, v in result.items()}

    state = session.state or {}
    state["inputs"] = {
        "category": payload.get("category", ""),
        "consent_type": payload.get("consent_type", ""),
        "acts": payload.get("acts", []),
        "capital_investment": payload.get("capital_investment", ""),
        "years": payload.get("years", 5),
    }
    state["result"] = serializable_result
    session.state = state
    session.save()

    # Log this calculation to the session's Excel workbook. Excel problems
    # must never break the calculation response the frontend is waiting
    # on, so this can't raise — it only reports back whether it worked.
    excel_ok, excel_error = excel_export.log_calculation(
        session, state["inputs"], result
    )
    serializable_result["excel_logged"] = excel_ok
    if not excel_ok:
        serializable_result["excel_error"] = excel_error

    return JsonResponse(serializable_result)


def download_session_excel(request, session_id):
    """Streams this session's Excel workbook as a download. If the file is
    somehow missing (never generated yet, or was moved/deleted), a fresh
    workbook with just the header row is created on the fly rather than
    404ing — a resumed session should never lose access to its export."""
    try:
        session = Session.objects.get(id=session_id)
    except Session.DoesNotExist:
        raise Http404("Session not found.")

    ok, error = excel_export.ensure_workbook(session)
    if not ok:
        return JsonResponse(
            {"error": f"Could not prepare the Excel export: {error}"}, status=500
        )

    path = excel_export.workbook_path(session)
    response = FileResponse(
        open(path, "rb"),
        as_attachment=True,
        filename=session.excel_filename or path.name,
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    return response
