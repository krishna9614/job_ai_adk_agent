import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, StorageUnavailableError
from app.core.files import PDF, clean_file_name
from app.models import Resume
from app.services.storage_provider import SupabaseStorageProvider
from tests.conftest import bearer

PHOTO = "/api/v1/users/me/profile/photo"
RESUMES = "/api/v1/users/me/resumes"
MB = 1024 * 1024

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
WEBP = b"RIFF\x40\x00\x00\x00WEBPVP8 " + b"\x00" * 64


def pdf(body: bytes = b"resume") -> bytes:
    return b"%PDF-1.7\n" + body + b"\n%%EOF\n"


@pytest.fixture()
def token(signup):
    return signup("ada@example.com")["session"]["access_token"]


@pytest.fixture()
def other_token(signup):
    return signup("grace@example.com", full_name="Grace Hopper")["session"]["access_token"]


def put_photo(client, token, data, name="me.png", ctype="image/png"):
    return client.put(PHOTO, headers=bearer(token), files={"file": (name, data, ctype)})


def post_resume(client, token, data, name="Ada CV.pdf", **form):
    return client.post(
        RESUMES, headers=bearer(token), files={"file": (name, data, "application/pdf")}, data=form
    )


def put_resume(client, token, resume_id, data, name="Ada CV v2.pdf", **form):
    return client.put(
        f"{RESUMES}/{resume_id}",
        headers=bearer(token),
        files={"file": (name, data, "application/pdf")},
        data=form,
    )


def rows(db_session_factory, sql, **params):
    with db_session_factory() as db:
        return db.execute(text(sql), params).all()


@pytest.mark.parametrize(
    "method,path",
    [
        ("put", PHOTO),
        ("get", PHOTO),
        ("delete", PHOTO),
        ("get", RESUMES),
        ("post", RESUMES),
        ("put", f"{RESUMES}/{uuid.uuid4()}"),
        ("get", f"{RESUMES}/{uuid.uuid4()}/download"),
        ("delete", f"{RESUMES}/{uuid.uuid4()}"),
    ],
)
@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer not-a-real-token"}])
def test_file_endpoints_require_authentication(client, storage, method, path, headers):
    kwargs = {"headers": headers}
    if method in ("put", "post"):
        kwargs["files"] = {"file": ("x.pdf", pdf(), "application/pdf")}
    assert getattr(client, method)(path, **kwargs).status_code == 401
    assert storage.objects == {}


# Profile photo ---------------------------------------------------------------------------------


@pytest.mark.parametrize("data,ext", [(PNG, "png"), (JPEG, "jpg"), (WEBP, "webp")])
def test_upload_photo(client, storage, token, data, ext):
    resp = put_photo(client, token, data, name="anything.bin", ctype="application/octet-stream")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["has_profile_photo"] is True
    assert "profile_photo_path" not in body
    [path] = storage.paths("profile-photos")
    assert path.startswith(f"{body['user_id']}/photo-") and path.endswith(f".{ext}")
    assert client.get("/api/v1/users/me/profile", headers=bearer(token)).json()["has_profile_photo"]


def test_replace_photo_deletes_previous_file(client, storage, token):
    put_photo(client, token, PNG)
    [first] = storage.paths("profile-photos")
    assert put_photo(client, token, JPEG, name="me.jpg", ctype="image/jpeg").status_code == 200
    [second] = storage.paths("profile-photos")
    assert second != first and second.endswith(".jpg")


def test_photo_signed_url_and_delete(client, storage, token):
    assert client.get(PHOTO, headers=bearer(token)).status_code == 404
    put_photo(client, token, PNG)
    resp = client.get(PHOTO, headers=bearer(token))
    assert resp.status_code == 200
    assert resp.json()["expires_in"] == 300 and "token=signed" in resp.json()["url"]

    assert client.delete(PHOTO, headers=bearer(token)).status_code == 204
    assert storage.paths("profile-photos") == set()
    assert client.get("/api/v1/users/me/profile", headers=bearer(token)).json()["has_profile_photo"] is False
    assert client.delete(PHOTO, headers=bearer(token)).status_code == 204


def test_photo_content_is_checked_not_the_name(client, storage, token):
    resp = put_photo(client, token, b"<svg onload=alert(1)>", name="evil.png", ctype="image/png")
    assert resp.status_code == 415 and resp.json()["code"] == "unsupported_file_type"
    assert put_photo(client, token, pdf(), name="cv.png").status_code == 415
    assert storage.objects == {}


def test_photo_size_limit(client, storage, token):
    assert put_photo(client, token, PNG + b"\x00" * (2 * MB)).status_code == 413
    assert put_photo(client, token, b"").status_code == 422
    assert put_photo(client, token, PNG.ljust(2 * MB, b"\x00")).status_code == 200


def test_photo_requires_profile(client, storage, token, db_session_factory):
    with db_session_factory() as db:
        db.execute(text("DELETE FROM jobai.user_profiles"))
        db.commit()
    assert put_photo(client, token, PNG).status_code == 404
    assert storage.objects == {}


def test_photo_delete_keeps_path_when_storage_fails(client, storage, token):
    put_photo(client, token, PNG)
    storage.failing.add("remove")
    assert client.delete(PHOTO, headers=bearer(token)).status_code == 503
    assert client.get("/api/v1/users/me/profile", headers=bearer(token)).json()["has_profile_photo"] is True
    storage.failing.clear()
    assert client.delete(PHOTO, headers=bearer(token)).status_code == 204
    assert storage.paths("profile-photos") == set()


def test_oversized_body_is_refused_before_parsing(client, storage):
    big = b"0" * (7 * MB)
    resp = client.post(RESUMES, files={"file": ("cv.pdf", big, "application/pdf")})
    assert resp.status_code == 413 and resp.json()["code"] == "file_too_large"

    def chunks():
        for _ in range(7):
            yield b"0" * MB

    resp = client.post(RESUMES, content=chunks(), headers={"Content-Type": "multipart/form-data; boundary=x"})
    assert resp.status_code == 413 and resp.json()["code"] == "file_too_large"
    assert storage.paths("resumes") == set()


def test_photo_storage_outage_changes_nothing(client, storage, token):
    put_photo(client, token, PNG)
    before = dict(storage.objects)
    storage.failing.add("upload")
    resp = put_photo(client, token, JPEG, ctype="image/jpeg")
    assert resp.status_code == 503 and resp.json()["code"] == "storage_unavailable"
    assert storage.objects == before
    assert client.get("/api/v1/users/me/profile", headers=bearer(token)).json()["has_profile_photo"]


def test_photos_are_per_user(client, storage, token, other_token):
    put_photo(client, token, PNG)
    assert client.get(PHOTO, headers=bearer(other_token)).status_code == 404
    assert client.delete(PHOTO, headers=bearer(other_token)).status_code == 204
    assert len(storage.paths("profile-photos")) == 1


# Resumes -------------------------------------------------------------------------------------


def test_upload_first_resume(client, storage, token):
    resp = post_resume(client, token, pdf(), title="Product designer")
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["is_primary"] is True and body["resume_version"] == 1 and body["deleted_at"] is None
    assert body["file_name"] == "Ada CV.pdf" and body["mime_type"] == "application/pdf"
    assert body["resume_title"] == "Product designer" and body["parsing_status"] == "pending"
    assert storage.paths("resumes") == {next(iter(storage.paths("resumes")))}
    [path] = storage.paths("resumes")
    assert path.endswith(f"/{body['id']}.pdf")

    resp = post_resume(client, token, pdf(b"another"))
    assert resp.status_code == 409
    assert len(storage.paths("resumes")) == 1


def test_replace_keeps_history(client, storage, token, db_session_factory):
    v1 = post_resume(client, token, pdf(b"v1"), title="Designer").json()
    resp = put_resume(client, token, v1["id"], pdf(b"v2"))
    assert resp.status_code == 200, resp.text
    v2 = resp.json()
    assert v2["resume_version"] == 2 and v2["is_primary"] and v2["resume_title"] == "Designer"
    assert v2["file_name"] == "Ada CV v2.pdf"
    assert len(storage.paths("resumes")) == 2  # the old file is kept

    [(primary, deleted, version)] = rows(
        db_session_factory,
        "SELECT is_primary, deleted_at IS NOT NULL, resume_version FROM jobai.resumes WHERE id = :id",
        id=v1["id"],
    )
    assert (primary, deleted, version) == (False, True, 1)

    current = client.get(RESUMES, headers=bearer(token)).json()
    assert [r["id"] for r in current] == [v2["id"]]
    history = client.get(RESUMES, params={"include_history": "true"}, headers=bearer(token)).json()
    assert [r["resume_version"] for r in history] == [2, 1]
    assert history[1]["deleted_at"] is not None

    v3 = put_resume(client, token, v2["id"], pdf(b"v3"), title="Engineer").json()
    assert v3["resume_version"] == 3 and v3["resume_title"] == "Engineer"


def test_replace_rules(client, storage, token):
    v1 = post_resume(client, token, pdf(b"v1")).json()
    assert put_resume(client, token, v1["id"], pdf(b"v1")).status_code == 409  # same file
    put_resume(client, token, v1["id"], pdf(b"v2"))
    assert put_resume(client, token, v1["id"], pdf(b"v3")).status_code == 409  # history row
    assert put_resume(client, token, uuid.uuid4(), pdf(b"v3")).status_code == 404


def test_list_is_empty_without_resumes(client, token):
    assert client.get(RESUMES, headers=bearer(token)).json() == []


def test_download_link(client, storage, token):
    v1 = post_resume(client, token, pdf(b"v1")).json()
    put_resume(client, token, v1["id"], pdf(b"v2"))
    resp = client.get(f"{RESUMES}/{v1['id']}/download", headers=bearer(token))
    assert resp.status_code == 200
    assert resp.json()["expires_in"] == 60
    assert resp.json()["url"].endswith("&download=Ada CV.pdf")


def test_delete_is_permanent(client, storage, token, db_session_factory):
    v1 = post_resume(client, token, pdf(b"v1")).json()
    v2 = put_resume(client, token, v1["id"], pdf(b"v2")).json()

    assert client.delete(f"{RESUMES}/{v1['id']}", headers=bearer(token)).status_code == 204
    assert rows(db_session_factory, "SELECT id FROM jobai.resumes WHERE id = :id", id=v1["id"]) == []
    assert len(storage.paths("resumes")) == 1
    assert client.delete(f"{RESUMES}/{v1['id']}", headers=bearer(token)).status_code == 404

    assert client.delete(f"{RESUMES}/{v2['id']}", headers=bearer(token)).status_code == 204
    assert storage.paths("resumes") == set()
    assert client.get(RESUMES, params={"include_history": "true"}, headers=bearer(token)).json() == []
    assert post_resume(client, token, pdf(b"new")).json()["resume_version"] == 1


def test_delete_keeps_row_when_storage_fails(client, storage, token, db_session_factory):
    v1 = post_resume(client, token, pdf()).json()
    storage.failing.add("remove")
    assert client.delete(f"{RESUMES}/{v1['id']}", headers=bearer(token)).status_code == 503
    assert len(rows(db_session_factory, "SELECT id FROM jobai.resumes WHERE id = :id", id=v1["id"])) == 1
    assert len(storage.paths("resumes")) == 1


def test_resumes_are_owned(client, storage, token, other_token):
    v1 = post_resume(client, token, pdf()).json()
    for call in (
        lambda: client.get(f"{RESUMES}/{v1['id']}/download", headers=bearer(other_token)),
        lambda: client.delete(f"{RESUMES}/{v1['id']}", headers=bearer(other_token)),
        lambda: put_resume(client, other_token, v1["id"], pdf(b"theirs")),
    ):
        assert call().status_code == 404
    assert client.get(RESUMES, params={"include_history": "true"}, headers=bearer(other_token)).json() == []
    assert len(storage.paths("resumes")) == 1
    assert client.get(RESUMES, headers=bearer(token)).json()[0]["id"] == v1["id"]


@pytest.mark.parametrize(
    "data,status",
    [
        (PNG, 415),
        (b"PK\x03\x04 word document", 415),
        (b"%PDF-1.7 truncated", 415),
        (pdf(b"\x00" * (5 * MB)), 413),
        (b"", 422),
    ],
)
def test_resume_validation(client, storage, token, data, status):
    assert post_resume(client, token, data).status_code == status
    assert storage.objects == {}


def test_resume_title_is_validated(client, token):
    assert post_resume(client, token, pdf(), title="x" * 151).status_code == 422


def test_file_name_is_sanitised(client, token):
    body = post_resume(client, token, pdf(), name="..\\..\\etc/passwd.pdf").json()
    assert body["file_name"] == "passwd.pdf"
    assert clean_file_name("cv\x07\n.pdf", PDF) == "cv.pdf"
    assert clean_file_name("  ", PDF) == "resume.pdf"


def test_uploaded_file_is_removed_when_the_database_fails(client, storage, token, monkeypatch):
    v1 = post_resume(client, token, pdf(b"v1")).json()
    commit = Session.commit

    def failing_commit(self):
        if any(isinstance(obj, Resume) for obj in self.new):
            raise OperationalError("INSERT", {}, Exception("database went away"))
        return commit(self)

    monkeypatch.setattr(Session, "commit", failing_commit)
    with pytest.raises(OperationalError):
        put_resume(client, token, v1["id"], pdf(b"v2"))
    monkeypatch.undo()

    assert len(storage.paths("resumes")) == 1
    [current] = client.get(RESUMES, headers=bearer(token)).json()
    assert current["id"] == v1["id"] and current["is_primary"]


def test_storage_outage_on_upload(client, storage, token):
    storage.failing.add("upload")
    resp = post_resume(client, token, pdf())
    assert resp.status_code == 503 and resp.json()["code"] == "storage_unavailable"
    assert client.get(RESUMES, headers=bearer(token)).json() == []


def _storage_error(message: str, code: str, status: int):
    from storage3.exceptions import StorageApiError

    def fail():
        raise StorageApiError(message, code, status)

    return fail


def test_missing_bucket_is_reported_as_storage_not_set_up(caplog):
    with pytest.raises(StorageUnavailableError) as err:
        SupabaseStorageProvider._call("upload", "profile-photos", _storage_error("Bucket not found", "Bucket not found", 404))
    assert err.value.message == "File storage isn't set up yet. Please try again later."
    assert "'profile-photos' does not exist" in caplog.text


def test_missing_object_is_still_not_found():
    with pytest.raises(NotFoundError):
        SupabaseStorageProvider._call("sign", "resumes", _storage_error("Object not found", "not_found", 404))
