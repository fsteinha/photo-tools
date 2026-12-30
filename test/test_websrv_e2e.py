"""End-to-end test foundation for the Flask photo workflow."""


def test_authenticated_user_lists_profile_and_renders_real_date_tree(websrv_e2e):
    login = websrv_e2e.client.post(
        "/login",
        data={"username": "alice", "password": "test-password"},
    )
    assert login.status_code == 302

    profiles = websrv_e2e.client.get("/api/profiles")
    assert profiles.status_code == 200
    assert profiles.get_json()["data"]["profiles"] == [
        {"id": websrv_e2e.profile_id, "display_name": "Test Library"}
    ]

    page = websrv_e2e.client.get(f"/tree?profile={websrv_e2e.profile_id}")
    assert page.status_code == 200
    assert b"2023" in page.data


def test_websrv_fixture_keeps_application_data_in_temporary_workspace(websrv_e2e, tmp_path):
    assert websrv_e2e.config_path.is_relative_to(tmp_path)
    assert websrv_e2e.database_path.is_relative_to(tmp_path)
    assert websrv_e2e.photo_root.is_relative_to(tmp_path)
    assert list(websrv_e2e.photo_root.rglob("*.jpg"))
