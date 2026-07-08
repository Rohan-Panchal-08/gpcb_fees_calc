from django.urls import path

from . import views

app_name = "calculator"

urlpatterns = [
    # New session-driven flow
    path("", views.welcome, name="welcome"),
    path("sessions/", views.session_list, name="session_list"),
    path("session/new/", views.start_session, name="start_session"),
    path("session/<uuid:session_id>/", views.session_app, name="session_app"),
    path("session/<uuid:session_id>/end/", views.end_session, name="end_session"),
    path(
        "session/<uuid:session_id>/api/calculate/",
        views.calculate_fee_api_for_session,
        name="calculate_fee_api_session",
    ),
    path(
        "session/<uuid:session_id>/excel/",
        views.download_session_excel,
        name="download_session_excel",
    ),

    # Original, session-less calculator page and API — unchanged, kept at
    # these URLs for backward compatibility.
    path("legacy/", views.index, name="index"),
    path("api/calculate/", views.calculate_fee_api, name="calculate_fee_api"),
]
