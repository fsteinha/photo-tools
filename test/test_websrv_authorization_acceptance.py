"""Release acceptance tests for cross-user web authorization."""

import io
import json

from websrv.auth import SESSION_COOKIE
from websrv.csrf import issue_csrf_token


def _login(context, username):
    response = context.client.post(
        "/login",
        data={"username": username, "password": "test-password"},
    )
    assert response.status_code == 302


def _csrf_headers(context):
    cookie = context.client.get_cookie(SESSION_COOKIE)
    assert cookie is not None
    return {
        "X-CSRF-Token": issue_csrf_token(
            context.app.config["SECRET_KEY"],
            cookie.value,
        )
    }


def test_unauthenticated_profile_api_is_rejected(websrv_e2e):
    response = websrv_e2e.client.get(
        f"/api/tree?profile={websrv_e2e.profile_id}"
    )
    assert response.status_code == 401
    assert response.get_json()["error"]["code"] == "UNAUTHORIZED"


def test_disallowed_user_cannot_access_profile_or_its_data(websrv_e2e, tmp_path):
    _login(websrv_e2e, "bob")
    headers = _csrf_headers(websrv_e2e)
    profile_id = websrv_e2e.profile_id

    profile_list = websrv_e2e.client.get("/api/profiles")
    assert profile_list.status_code == 200
    assert profile_list.get_json()["data"]["profiles"] == []

    setup_response = websrv_e2e.client.post(
        "/api/profiles/setup",
        json={"profile_id": profile_id},
        headers=headers,
    )
    assert setup_response.status_code == 403

    collection_id = "alice-only"
    user_collection_dir = websrv_e2e.collections_root / "1000"
    user_collection_dir.mkdir()
    (user_collection_dir / f"{profile_id}.json").write_text(
        json.dumps({
            "schema_version": 1,
            "uid": 1000,
            "profile_id": profile_id,
            "collections": [{
                "id": collection_id,
                "name": "Private",
                "image_ids": [1],
            }],
        }),
        encoding="utf-8",
    )

    job_id = "20261228T070000Z-abcdef01"
    (websrv_e2e.jobs_dir / f"{job_id}.json").write_text(
        json.dumps({
            "schema_version": 1,
            "job_id": job_id,
            "status": "failed",
            "owner_uid": 1000,
            "profile_id": profile_id,
            "error": {"code": "PRIVATE", "message": "PRIVATE_JOB_DIAGNOSTIC"},
        }),
        encoding="utf-8",
    )

    restricted_gets = (
        f"/api/tree?profile={profile_id}",
        f"/api/images?profile={profile_id}",
        f"/api/collections?profile={profile_id}",
        f"/images/1?profile={profile_id}",
    )
    for path in restricted_gets:
        response = websrv_e2e.client.get(path)
        assert response.status_code == 403, path
        assert b"PRIVATE_JOB_DIAGNOSTIC" not in response.data
        assert str(tmp_path).encode() not in response.data

    create_collection_response = websrv_e2e.client.post(
        "/api/collections",
        json={"profile_id": profile_id, "name": "Unauthorized"},
        headers=headers,
    )
    assert create_collection_response.status_code == 403

    tag_response = websrv_e2e.client.post(
        "/api/tags",
        json={"profile_id": profile_id, "image_ids": [1], "tags": "private"},
        headers=headers,
    )
    assert tag_response.status_code == 403

    upload_response = websrv_e2e.client.post(
        "/api/uploads",
        data={
            "profile_id": profile_id,
            "file": (io.BytesIO(b"\x89PNG\r\n\x1a\n" + b"\x00" * 50), "private.png"),
        },
        content_type="multipart/form-data",
        headers=headers,
    )
    assert upload_response.status_code == 403
    assert list(websrv_e2e.staging_root.iterdir()) == []

    download_response = websrv_e2e.client.post(
        "/api/downloads",
        json={"profile_id": profile_id, "collection_id": collection_id},
        headers=headers,
    )
    assert download_response.status_code == 403

    delete_response = websrv_e2e.client.delete(
        f"/api/collections/{collection_id}?profile={profile_id}",
        headers=headers,
    )
    assert delete_response.status_code == 403

    member_response = websrv_e2e.client.post(
        f"/api/collections/{collection_id}/members",
        json={"profile_id": profile_id, "image_ids": [1]},
        headers=headers,
    )
    assert member_response.status_code == 403

    job_response = websrv_e2e.client.get(f"/api/jobs/{job_id}")
    assert job_response.status_code == 403
    assert b"PRIVATE_JOB_DIAGNOSTIC" not in job_response.data
    assert str(tmp_path).encode() not in job_response.data


def test_profile_allowlist_is_rechecked_for_each_request(websrv_e2e):
    _login(websrv_e2e, "alice")
    registry = websrv_e2e.app.extensions["profile_registry"]

    allowed_response = websrv_e2e.client.get("/api/profiles")
    assert allowed_response.status_code == 200
    assert allowed_response.get_json()["data"]["profiles"]

    registry.set_allowed_uids(websrv_e2e.profile_id, [2000])
    denied_response = websrv_e2e.client.get(
        f"/api/tree?profile={websrv_e2e.profile_id}"
    )
    assert denied_response.status_code == 403
