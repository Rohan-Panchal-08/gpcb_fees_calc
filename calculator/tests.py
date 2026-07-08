import json

from django.conf import settings
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook

from .models import Session


def _seed():
    call_command("seed_fee_data")


VALID_PAYLOAD = {
    "category": "green",
    "consent_type": "CTE",
    "acts": ["air", "water"],
    "capital_investment": 5000000,
    "years": 5,
}


class SessionFlowTests(TestCase):
    """Phase 1 regression coverage — kept green by Phase 2's changes."""

    def setUp(self):
        _seed()

    def test_welcome_screen_loads(self):
        resp = self.client.get(reverse("calculator:welcome"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Start a New Session")
        self.assertContains(resp, "Continue Previous Session")

    def test_empty_session_list(self):
        resp = self.client.get(reverse("calculator:session_list"))
        self.assertContains(resp, "No previous sessions found.")

    def test_start_session_then_calculate_then_restore(self):
        resp = self.client.post(reverse("calculator:start_session"))
        self.assertEqual(resp.status_code, 302)
        session = Session.objects.get()

        calc_url = reverse("calculator:calculate_fee_api_session", args=[session.id])
        resp = self.client.post(calc_url, data=json.dumps(VALID_PAYLOAD), content_type="application/json")
        self.assertEqual(resp.status_code, 200)

        session.refresh_from_db()
        self.assertEqual(session.state["inputs"]["category"], "green")
        self.assertIn("result", session.state)

        resp = self.client.get(reverse("calculator:session_app", args=[session.id]))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, str(session.short_id))

    def test_end_session_returns_to_welcome_and_records_duration(self):
        resp = self.client.post(reverse("calculator:start_session"))
        session = Session.objects.get()

        resp = self.client.post(
            reverse("calculator:end_session", args=[session.id]),
            data=json.dumps({"inputs": {"category": "green"}}),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        session.refresh_from_db()
        self.assertEqual(session.status, Session.ENDED)
        self.assertIsNotNone(session.ended_at)
        self.assertIsNotNone(session.duration_seconds)

    def test_legacy_page_and_api_untouched(self):
        resp = self.client.get(reverse("calculator:index"))
        self.assertEqual(resp.status_code, 200)

        resp = self.client.post(
            reverse("calculator:calculate_fee_api"),
            data=json.dumps(VALID_PAYLOAD),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("gpcb_final_fee", data)


class ExcelExportTests(TestCase):
    """Phase 2 — one workbook per session, a row per calculation."""

    def setUp(self):
        _seed()

    def tearDown(self):
        # Keep the real exports/ folder clean of test artefacts.
        for path in settings.EXPORTS_DIR.glob("Session_*.xlsx"):
            path.unlink(missing_ok=True)
        for path in settings.EXPORTS_DIR.glob("*.corrupted-*.xlsx"):
            path.unlink(missing_ok=True)

    def _start_session(self):
        existing_ids = set(Session.objects.values_list("id", flat=True))
        self.client.post(reverse("calculator:start_session"))
        return Session.objects.exclude(id__in=existing_ids).get()

    def test_workbook_created_on_session_start(self):
        session = self._start_session()
        self.assertTrue(session.excel_filename)
        path = settings.EXPORTS_DIR / session.excel_filename
        self.assertTrue(path.exists())

        wb = load_workbook(path)
        ws = wb.active
        header = [c.value for c in ws[2]]
        self.assertIn("Final Calculated Fee", header)
        self.assertIn("Category of Sector", header)

    def test_row_appended_on_each_calculation(self):
        session = self._start_session()
        calc_url = reverse("calculator:calculate_fee_api_session", args=[session.id])

        resp = self.client.post(calc_url, data=json.dumps(VALID_PAYLOAD), content_type="application/json")
        self.assertTrue(resp.json()["excel_logged"])

        payload_2 = dict(VALID_PAYLOAD, capital_investment=25000000)
        self.client.post(calc_url, data=json.dumps(payload_2), content_type="application/json")

        payload_3 = dict(VALID_PAYLOAD, consent_type="CCA", years=10)
        self.client.post(calc_url, data=json.dumps(payload_3), content_type="application/json")

        path = settings.EXPORTS_DIR / session.excel_filename
        wb = load_workbook(path)
        ws = wb.active
        # Row 1 = title, row 2 = header, rows 3-5 = the three calculations.
        data_rows = list(ws.iter_rows(min_row=3, values_only=True))
        self.assertEqual(len(data_rows), 3)
        for row in data_rows:
            self.assertEqual(row[1], str(session.id))
            self.assertIsNotNone(row[-1])

    def test_two_sessions_get_independent_workbooks(self):
        session_a = self._start_session()
        session_b = self._start_session()
        self.assertNotEqual(session_a.excel_filename, session_b.excel_filename)

        calc_url_a = reverse("calculator:calculate_fee_api_session", args=[session_a.id])
        self.client.post(calc_url_a, data=json.dumps(VALID_PAYLOAD), content_type="application/json")

        wb_a = load_workbook(settings.EXPORTS_DIR / session_a.excel_filename)
        wb_b = load_workbook(settings.EXPORTS_DIR / session_b.excel_filename)
        self.assertEqual(len(list(wb_a.active.iter_rows(min_row=3))), 1)
        self.assertEqual(len(list(wb_b.active.iter_rows(min_row=3))), 0)

    def test_download_view_streams_xlsx(self):
        session = self._start_session()
        resp = self.client.get(reverse("calculator:download_session_excel", args=[session.id]))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp["Content-Type"],
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    def test_download_recreates_missing_workbook(self):
        session = self._start_session()
        path = settings.EXPORTS_DIR / session.excel_filename
        path.unlink()
        self.assertFalse(path.exists())

        resp = self.client.get(reverse("calculator:download_session_excel", args=[session.id]))
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(path.exists())

    def test_corrupted_workbook_is_quarantined_and_recreated(self):
        session = self._start_session()
        path = settings.EXPORTS_DIR / session.excel_filename
        path.write_text("not a real xlsx file")

        calc_url = reverse("calculator:calculate_fee_api_session", args=[session.id])
        resp = self.client.post(calc_url, data=json.dumps(VALID_PAYLOAD), content_type="application/json")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["excel_logged"])

        wb = load_workbook(path)
        self.assertEqual(len(list(wb.active.iter_rows(min_row=3, values_only=True))), 1)

        quarantined = list(settings.EXPORTS_DIR.glob(f"*{session.short_id}*.corrupted-*.xlsx"))
        self.assertEqual(len(quarantined), 1)
