"""View construction smoke test.

Builds every Flet screen against a fake page and a seeded database, asserting
each returns an ``ft.View`` without raising. This catches build-time breakage
(imports, helper signatures, shared-widget calls) that a display-less
environment otherwise can't verify. Event handlers are not exercised — they
require a live Flet runtime.
"""

import os
import tempfile

os.environ.setdefault("WISE_PMS_HOME",
                      tempfile.mkdtemp(prefix="wisepms_views_"))


def _seed():
    from app.config import paths
    from app.core.database import init_db
    from app.modules.attachments.service import add_attachment
    from app.modules.authentication.service import authenticate
    from app.modules.cases.service import create_case
    from app.modules.patients.service import create_patient
    from app.modules.visits.service import create_visit

    if os.path.exists(paths.DB_PATH):
        os.remove(paths.DB_PATH)
    init_db()

    uid = authenticate("admin", "admin123")["id"]
    patient = create_patient({"name": "Test Patient", "age": 40,
                              "gender": "Male", "phone": "9990001111",
                              "place": "Kochi"}, uid)
    case_id = create_case(patient["id"], {"case_title": "Migraine",
                                          "status": "Open"}, uid)
    visit_id = create_visit(patient["id"], {"case_id": case_id,
                                            "visit_notes": "Better",
                                            "prescription_notes": "Bell 200",
                                            "followup_date": "2020-01-01",
                                            "outcome": "Improving"}, uid)
    src = os.path.join(os.environ["WISE_PMS_HOME"], "lab.pdf")
    with open(src, "w") as fh:
        fh.write("x")
    add_attachment(patient["id"], patient["reg_no"], src, uid)
    return uid, patient["id"], case_id, visit_id


def _fake_page(uid):
    from unittest.mock import MagicMock
    page = MagicMock()
    page.session.get.return_value = {"id": uid, "full_name": "Administrator",
                                     "role": "Admin", "username": "admin"}
    page.client_storage.get.return_value = None
    page.overlay = []
    return page


def test_all_views_build():
    import flet as ft

    from app.modules.authentication.view import login_view
    from app.modules.cases.view import case_view
    from app.modules.consultation.view import workspace_view
    from app.modules.dashboard.view import dashboard_view
    from app.modules.patients.views.profile import edit_view, profile_view
    from app.modules.patients.views.search import search_view
    from app.modules.registration.view import registration_view
    from app.modules.settings.view import settings_view
    from app.modules.visits.view import visit_view

    from app.modules.consultation import service as cs

    uid, pid, cid, vid = _seed()

    # A completed consultation (read-only workspace scenario).
    draft = cs.open_or_create_draft(pid, cid, uid)
    cs.save_consultation(draft["id"], {"chief_complaint": "Ache"}, uid)
    cs.complete_consultation(draft["id"], uid)
    completed_vid = draft["visit_id"]

    def page():
        return _fake_page(uid)

    scenarios = [
        login_view(page()),
        dashboard_view(page()),
        registration_view(page()),
        search_view(page()),
        profile_view(page(), pid),
        profile_view(page(), 999999),          # not-found path
        edit_view(page(), pid),
        case_view(page(), pid, None),           # new case
        case_view(page(), pid, cid),            # existing case
        visit_view(page(), pid, None),          # new visit
        visit_view(page(), pid, None, preselected_case=cid),
        visit_view(page(), pid, vid),           # existing visit
        workspace_view(page(), pid, cid),               # new/open draft (editable)
        workspace_view(page(), pid, cid, vid),          # reopened visit
        workspace_view(page(), pid, cid, section="examination"),  # deep-link editor
        workspace_view(page(), pid, cid, completed_vid),  # completed -> read-only
        workspace_view(page(), pid, 999999),            # case not-found path
        settings_view(page()),
    ]
    for v in scenarios:
        assert isinstance(v, ft.View)


def test_settings_view_exposes_only_whitelisted_fields():
    """Guards Product Owner Revision 3/7: the Settings UI must never grow
    a database/storage/backup-destination/API-key/RBAC control."""
    import flet as ft

    from app.modules.settings.view import settings_view

    uid, _pid, _cid, _vid = _seed()
    view = settings_view(_fake_page(uid))

    def collect_text_field_labels(control):
        labels = []
        if isinstance(control, ft.TextField):
            labels.append((control.label or "").lower())
        for attr in ("controls", "content"):
            child = getattr(control, attr, None)
            if isinstance(child, list):
                for c in child:
                    labels.extend(collect_text_field_labels(c))
            elif child is not None:
                labels.extend(collect_text_field_labels(child))
        return labels

    labels = collect_text_field_labels(view)
    allowed_keywords = ("clinic name", "doctor name", "clinic address",
                       "phone", "email")
    for label in labels:
        assert any(k in label for k in allowed_keywords), (
            f"unexpected field on the Settings screen: {label!r}"
        )
    forbidden_keywords = ("database", "storage", "backup", "api key",
                         "credential", "role", "permission", "rbac",
                         "encryption")
    for label in labels:
        for banned in forbidden_keywords:
            assert banned not in label, (
                f"security-sensitive field leaked onto Settings: {label!r}"
            )


if __name__ == "__main__":
    test_all_views_build()
    print("[PASS] all views build")


def test_profile_tabs_have_bounded_height():
    """ft.Tabs renders blank inside a scrolling ancestor (unbounded height).

    The profile body must not scroll; each tab scrolls its own content instead,
    so long histories stay reachable.
    """
    import flet as ft

    from app.modules.patients.views.profile import profile_view

    uid, pid, _, _ = _seed()
    view = profile_view(_fake_page(uid), pid)

    def path_to_tabs(control, trail=()):
        if isinstance(control, ft.Tabs):
            return trail, control
        children = list(getattr(control, "controls", None) or [])
        content = getattr(control, "content", None)
        if isinstance(content, ft.Control):
            children.append(content)
        for child in children:
            found = path_to_tabs(child, trail + (control,))
            if found:
                return found
        return None

    ancestors, tabs = path_to_tabs(view)
    assert not [a for a in ancestors if getattr(a, "scroll", None)]
    assert len(tabs.tabs) == 4
    for tab in tabs.tabs:
        assert tab.content.content.scroll == ft.ScrollMode.AUTO, tab.text
