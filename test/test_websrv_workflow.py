"""Authenticated acceptance coverage for the complete photo workflow."""

import io
import zipfile

from conftest import make_jpeg
from websrv.auth import SESSION_COOKIE
from websrv.csrf import issue_csrf_token


def _login(client):
    response = client.post(
        "/login",
        data={"username": "alice", "password": "test-password"},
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


def test_authenticated_photo_workflow_uses_real_tools_and_temporary_data(
    websrv_workflow,
    tmp_path,
):
    context = websrv_workflow
    _login(context.client)
    profile_id = context.register_profile()

    profile_list = context.client.get("/api/profiles")
    assert profile_list.status_code == 200
    assert profile_list.get_json()["data"]["profiles"] == [
        {"id": profile_id, "display_name": "Workflow Library"}
    ]

    tree = context.client.get(f"/api/tree?profile={profile_id}")
    assert tree.status_code == 200
    tree_data = tree.get_json()["data"]
    date_node = next(
        node for node in tree_data["nodes"] if node["label"] == "2023"
    )
    selector = date_node["query_selector"]
    images = context.client.get(
        f"/api/images?profile={profile_id}&node={selector}"
    )
    assert images.status_code == 200
    seeded_image_id = images.get_json()["data"]["items"][0]["id"]

    upload_source = tmp_path / "workflow-upload.jpg"
    make_jpeg(upload_source, "2024:06:07 12:30:45", "blue")
    upload = context.client.post(
        "/api/uploads",
        data={
            "profile_id": profile_id,
            "file": (io.BytesIO(upload_source.read_bytes()), "upload.jpg"),
        },
        headers=_csrf_headers(context),
        content_type="multipart/form-data",
    )
    assert upload.status_code == 200, upload.get_data(as_text=True)
    assert upload.get_json()["data"]["added"] == 1
    assert list(context.staging_root.iterdir()) == []

    image_list = context.client.get(f"/api/images?profile={profile_id}")
    assert image_list.status_code == 200
    image_ids = {
        item["id"] for item in image_list.get_json()["data"]["items"]
    }
    assert len(image_ids) == 2
    uploaded_image_id = next(image_id for image_id in image_ids if image_id != seeded_image_id)

    tags = context.client.post(
        "/api/tags",
        json={
            "profile_id": profile_id,
            "image_ids": [uploaded_image_id],
            "tags": "family,summer",
        },
        headers=_csrf_headers(context),
    )
    assert tags.status_code == 200
    assert tags.get_json()["data"]["updated"] == [
        {"image_id": uploaded_image_id, "ok": True}
    ]
    tagged_images = context.client.get(f"/api/images?profile={profile_id}")
    assert tagged_images.status_code == 200
    tagged_image = next(
        item
        for item in tagged_images.get_json()["data"]["items"]
        if item["id"] == uploaded_image_id
    )
    assert tagged_image["tags"] == ["family", "summer"]

    created = context.client.post(
        "/api/collections",
        json={"profile_id": profile_id, "name": "Summer"},
        headers=_csrf_headers(context),
    )
    assert created.status_code == 200
    collection_id = created.get_json()["data"]["collection"]["id"]
    members = context.client.post(
        f"/api/collections/{collection_id}/members",
        json={"profile_id": profile_id, "image_ids": [uploaded_image_id]},
        headers=_csrf_headers(context),
    )
    assert members.status_code == 200
    collection_list = context.client.get(f"/api/collections?profile={profile_id}")
    assert collection_list.status_code == 200
    assert collection_list.get_json()["data"]["collections"][0]["image_ids"] == [
        uploaded_image_id
    ]

    download = context.client.post(
        "/api/downloads",
        json={
            "profile_id": profile_id,
            "collection_id": collection_id,
            "defer": False,
        },
        headers=_csrf_headers(context),
    )
    assert download.status_code == 200
    assert download.mimetype == "application/zip"
    with zipfile.ZipFile(io.BytesIO(download.data)) as archive:
        entries = archive.namelist()
        assert len(entries) == 1
        assert entries[0].endswith("2024_06_07__12_30_45.jpg")
        assert archive.read(entries[0]) == upload_source.read_bytes()

    deleted = context.client.delete(
        f"/api/collections/{collection_id}?profile={profile_id}",
        headers=_csrf_headers(context),
    )
    assert deleted.status_code == 200
    remaining_collections = context.client.get(
        f"/api/collections?profile={profile_id}"
    )
    assert remaining_collections.status_code == 200
    assert remaining_collections.get_json()["data"]["collections"] == []
    after_delete = context.client.get(f"/api/images?profile={profile_id}")
    assert after_delete.status_code == 200
    assert uploaded_image_id in {
        item["id"] for item in after_delete.get_json()["data"]["items"]
    }
    photo_files = list(context.photo_mount_root.rglob("2024_06_07__12_30_45.jpg"))
    assert len(photo_files) == 1
