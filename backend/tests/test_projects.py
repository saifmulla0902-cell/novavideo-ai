from datetime import datetime, timedelta, timezone
import uuid

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.models import GenerationJob, MediaAsset, Profile, Project, ProjectClip
from app.db.session import get_db
from app.main import create_app
from app.services.credit_service import seed_default_settings
from app.services.generation_service import get_session_factory, get_storage_service
from app.services.storage_service import StorageService

TEST_JWT_SECRET = "test-super-secret-hs256-key-with-at-least-32-bytes"
TEST_SUPABASE_URL = "https://exampleproject.supabase.co"


def make_test_jwt(user_id: uuid.UUID, email: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "aud": "authenticated",
        "iss": f"{TEST_SUPABASE_URL}/auth/v1",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=2)).timestamp()),
        "email": email,
        "app_metadata": {"provider": "google"},
        "user_metadata": {"full_name": email.split("@")[0]},
    }
    return jwt.encode(payload, TEST_JWT_SECRET, algorithm="HS256")


class FakeProjectStorageService(StorageService):
    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.deleted_paths: list[str] = []

    @property
    def bucket_name(self) -> str:
        return "novavideo-private"

    def is_configured(self) -> bool:
        return True

    def upload_bytes(self, object_path: str, content: bytes, content_type: str) -> str:
        clean_path = object_path.lstrip("/")
        self.objects[clean_path] = (content, content_type)
        return clean_path

    def create_signed_url(
        self,
        object_path: str,
        *,
        expires_in: int = 3600,
        download_filename: str | None = None,
    ) -> tuple[str, datetime]:
        suffix = f"&download={download_filename}" if download_filename else ""
        url = f"{TEST_SUPABASE_URL}/storage/v1/object/sign/{self.bucket_name}/{object_path}?token=fake{suffix}"
        return url, datetime.now(timezone.utc) + timedelta(seconds=expires_in)

    def delete_object(self, object_path: str) -> None:
        clean_path = object_path.lstrip("/")
        self.objects.pop(clean_path, None)
        self.deleted_paths.append(clean_path)


@pytest.fixture()
def project_ctx(tmp_path):
    db_file = tmp_path / "test_projects.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )

    @event.listens_for(engine, "connect")
    def _configure_sqlite(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )

    with TestingSessionLocal() as db:
        seed_default_settings(db)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    test_settings = Settings(
        _env_file=None,
        SUPABASE_URL=TEST_SUPABASE_URL,
        SUPABASE_PUBLISHABLE_KEY="sb_publishable_test",
        SUPABASE_SECRET_KEY="sb_secret_test",
        SUPABASE_JWT_SECRET=TEST_JWT_SECRET,
        DATABASE_URL=f"sqlite:///{db_file}",
    )
    fake_storage = FakeProjectStorageService()

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_session_factory] = lambda: TestingSessionLocal
    app.dependency_overrides[get_storage_service] = lambda: fake_storage

    client = TestClient(app)
    return client, TestingSessionLocal, fake_storage


def _sync_user(client: TestClient, email: str) -> tuple[uuid.UUID, str]:
    uid = uuid.uuid4()
    token = make_test_jwt(uid, email)
    resp = client.post("/api/v1/auth/sync", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    return uid, token


def _seed_existing_media(
    SessionLocal,
    fake_storage: FakeProjectStorageService,
    *,
    user_id: uuid.UUID,
    default_project_id: uuid.UUID,
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    """Seed one existing image, one existing video, and their jobs without invoking any AI provider."""
    now = datetime.now(timezone.utc)
    img_path = f"{user_id}/images/seed-img.png"
    vid_path = f"{user_id}/videos/seed-vid.mp4"
    fake_storage.upload_bytes(img_path, b"PNG_BYTES", "image/png")
    fake_storage.upload_bytes(vid_path, b"MP4_BYTES", "video/mp4")

    with SessionLocal() as db:
        img_job = GenerationJob(
            user_id=user_id,
            project_id=default_project_id,
            job_type="text_to_image",
            status="completed",
            original_prompt="Neon skyline in monsoon",
            normalized_prompt="Neon skyline in monsoon rain",
            detected_language="en",
            provider_name="cloudflare",
            model_name="@cf/black-forest-labs/flux-1-schnell",
            settings_json={"quality": "standard", "aspect_ratio": "1:1"},
            credit_cost=5,
            created_at=now,
            updated_at=now,
        )
        vid_job = GenerationJob(
            user_id=user_id,
            project_id=default_project_id,
            job_type="text_to_video",
            status="completed",
            original_prompt="Robot walking down rainy alley",
            normalized_prompt="Robot walking down rainy alley",
            detected_language="en",
            provider_name="huggingface",
            model_name="Upsampler/wan-2-2-14b-text-to-video",
            settings_json={"duration_seconds": 4, "resolution": "480p", "aspect_ratio": "16:9"},
            credit_cost=10,
            created_at=now,
            updated_at=now,
        )
        db.add_all([img_job, vid_job])
        db.flush()

        img_asset = MediaAsset(
            user_id=user_id,
            job_id=img_job.id,
            project_id=default_project_id,
            media_type="image",
            storage_bucket="novavideo-private",
            storage_path=img_path,
            mime_type="image/png",
            file_size_bytes=9,
            width=1024,
            height=1024,
            duration_seconds=None,
            aspect_ratio="1:1",
            prompt_snapshot="Neon skyline in monsoon",
            settings_snapshot={"aspect_ratio": "1:1"},
            created_at=now,
            updated_at=now,
        )
        vid_asset = MediaAsset(
            user_id=user_id,
            job_id=vid_job.id,
            project_id=default_project_id,
            media_type="video",
            storage_bucket="novavideo-private",
            storage_path=vid_path,
            mime_type="video/mp4",
            file_size_bytes=9,
            width=832,
            height=480,
            duration_seconds=4.0,
            aspect_ratio="16:9",
            prompt_snapshot="Robot walking down rainy alley",
            settings_snapshot={"resolution": "480p", "aspect_ratio": "16:9"},
            created_at=now + timedelta(seconds=1),
            updated_at=now + timedelta(seconds=1),
        )
        db.add_all([img_asset, vid_asset])
        profile = db.scalar(select(Profile).where(Profile.id == user_id))
        assert profile is not None
        profile.storage_used_bytes = 18
        db.commit()
        return img_asset.id, vid_asset.id, img_job.id


def test_create_rename_add_reorder_trim_and_remove_clips(project_ctx) -> None:
    client, SessionLocal, fake_storage = project_ctx
    user_id, token = _sync_user(client, "director@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    # Default project present
    listed = client.get("/api/v1/projects", headers=headers)
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    default_project = listed.json()["items"][0]
    assert default_project["title"] == "My First Project"
    assert default_project["is_default"] is True

    img_id, vid_id, _ = _seed_existing_media(
        SessionLocal,
        fake_storage,
        user_id=user_id,
        default_project_id=uuid.UUID(default_project["id"]),
    )

    # Create custom project
    created = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "Neon Reel", "description": "Storyboard from existing generations"},
    )
    assert created.status_code == 201
    proj_id = created.json()["project"]["id"]
    assert created.json()["project"]["title"] == "Neon Reel"
    assert created.json()["project"]["is_default"] is False
    assert created.json()["clips"] == []

    # Rename custom project
    renamed = client.patch(
        f"/api/v1/projects/{proj_id}",
        headers=headers,
        json={"title": "Neon Reel v2"},
    )
    assert renamed.status_code == 200
    assert renamed.json()["project"]["title"] == "Neon Reel v2"

    # Reject whitespace-only rename
    empty_rename = client.patch(
        f"/api/v1/projects/{proj_id}",
        headers=headers,
        json={"title": "   "},
    )
    assert empty_rename.status_code == 422

    # Add existing image clip (pos 0) and existing video clip (pos 1)
    add1 = client.post(
        f"/api/v1/projects/{proj_id}/clips",
        headers=headers,
        json={"media_asset_id": str(img_id)},
    )
    assert add1.status_code == 201
    clip1_id = add1.json()["clips"][0]["id"]

    add2 = client.post(
        f"/api/v1/projects/{proj_id}/clips",
        headers=headers,
        json={"media_asset_id": str(vid_id), "trim_start_seconds": 0.5, "trim_end_seconds": 3.5},
    )
    assert add2.status_code == 201
    assert len(add2.json()["clips"]) == 2
    clip2_id = add2.json()["clips"][1]["id"]
    assert add2.json()["clips"][0]["position"] == 0
    assert add2.json()["clips"][1]["position"] == 1
    assert add2.json()["clips"][1]["media"]["media_type"] == "video"
    assert "sign/novavideo-private" in add2.json()["clips"][1]["media"]["preview_url"]

    # Reorder clips: put video (clip2) first, image (clip1) second
    reordered = client.put(
        f"/api/v1/projects/{proj_id}/clips/reorder",
        headers=headers,
        json={"clip_ids": [clip2_id, clip1_id]},
    )
    assert reordered.status_code == 200
    assert [c["id"] for c in reordered.json()["clips"]] == [clip2_id, clip1_id]
    assert [c["position"] for c in reordered.json()["clips"]] == [0, 1]
    assert reordered.json()["project"]["cover_media_type"] == "video"

    # Reject invalid reorder payloads (missing clip or duplicate)
    bad_reorder = client.put(
        f"/api/v1/projects/{proj_id}/clips/reorder",
        headers=headers,
        json={"clip_ids": [clip2_id]},
    )
    assert bad_reorder.status_code == 400

    # Update trim bounds on video clip
    trimmed = client.patch(
        f"/api/v1/projects/{proj_id}/clips/{clip2_id}",
        headers=headers,
        json={"trim_start_seconds": 1.0, "trim_end_seconds": 4.0},
    )
    assert trimmed.status_code == 200
    assert trimmed.json()["clips"][0]["trim_start_seconds"] == 1.0
    assert trimmed.json()["clips"][0]["trim_end_seconds"] == 4.0

    bad_trim = client.patch(
        f"/api/v1/projects/{proj_id}/clips/{clip2_id}",
        headers=headers,
        json={"trim_start_seconds": 3.0, "trim_end_seconds": 1.0},
    )
    assert bad_trim.status_code == 422

    # Remove first clip -> remaining clip compacts cleanly to position 0, and MediaAsset stays!
    removed = client.delete(
        f"/api/v1/projects/{proj_id}/clips/{clip2_id}",
        headers=headers,
    )
    assert removed.status_code == 200
    assert [c["id"] for c in removed.json()["clips"]] == [clip1_id]
    assert removed.json()["clips"][0]["position"] == 0

    media_list = client.get("/api/v1/media", headers=headers)
    assert media_list.status_code == 200
    assert media_list.json()["total"] == 2
    assert len(fake_storage.deleted_paths) == 0


def test_delete_project_preserves_media_and_blocks_default_deletion(project_ctx) -> None:
    client, SessionLocal, fake_storage = project_ctx
    user_id, token = _sync_user(client, "safe-delete@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    projects_res = client.get("/api/v1/projects", headers=headers)
    default_id = projects_res.json()["items"][0]["id"]

    # Default project cannot be deleted
    del_default = client.delete(f"/api/v1/projects/{default_id}", headers=headers)
    assert del_default.status_code == 400
    assert "cannot be deleted" in del_default.json()["detail"]

    # Create a custom project and associate both clips & direct MediaAsset.project_id with it
    custom = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "Disposable Sequence"},
    )
    assert custom.status_code == 201
    custom_id = custom.json()["project"]["id"]

    img_id, vid_id, img_job_id = _seed_existing_media(
        SessionLocal,
        fake_storage,
        user_id=user_id,
        default_project_id=uuid.UUID(custom_id),
    )

    assert client.post(
        f"/api/v1/projects/{custom_id}/clips",
        headers=headers,
        json={"media_asset_id": str(img_id)},
    ).status_code == 201
    assert client.post(
        f"/api/v1/projects/{custom_id}/clips",
        headers=headers,
        json={"media_asset_id": str(vid_id)},
    ).status_code == 201

    # Delete custom project
    deleted = client.delete(f"/api/v1/projects/{custom_id}", headers=headers)
    assert deleted.status_code == 200
    body = deleted.json()
    assert body["deleted_project_id"] == custom_id
    assert body["detached_media_count"] == 2
    assert body["removed_clip_links_count"] == 2
    assert body["media_deleted"] is False

    # Project is gone, clips rows are gone, BUT saved media + storage + history remain 100% intact
    assert client.get(f"/api/v1/projects/{custom_id}", headers=headers).status_code == 404
    media_after = client.get("/api/v1/media", headers=headers)
    assert media_after.status_code == 200
    assert media_after.json()["total"] == 2
    assert client.get(f"/api/v1/media/{vid_id}/download", headers=headers).status_code == 200
    assert len(fake_storage.deleted_paths) == 0
    assert len(fake_storage.objects) == 2

    with SessionLocal() as db:
        assert db.scalar(select(Project).where(Project.id == uuid.UUID(custom_id))) is None
        assert db.scalar(select(ProjectClip).where(ProjectClip.project_id == uuid.UUID(custom_id))) is None
        detached_img = db.scalar(select(MediaAsset).where(MediaAsset.id == img_id))
        detached_job = db.scalar(select(GenerationJob).where(GenerationJob.id == img_job_id))
        assert detached_img is not None
        assert detached_img.project_id is None
        assert detached_job is not None
        assert detached_job.project_id is None


def test_cross_user_isolation_on_projects_and_clips(project_ctx) -> None:
    client, SessionLocal, fake_storage = project_ctx
    user_a, token_a = _sync_user(client, "alice-proj@example.com")
    user_b, token_b = _sync_user(client, "bob-proj@example.com")
    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    default_a = client.get("/api/v1/projects", headers=headers_a).json()["items"][0]["id"]
    img_a, vid_a, _ = _seed_existing_media(
        SessionLocal,
        fake_storage,
        user_id=user_a,
        default_project_id=uuid.UUID(default_a),
    )

    proj_a_res = client.post(
        "/api/v1/projects",
        headers=headers_a,
        json={"title": "Alice Private Project"},
    )
    assert proj_a_res.status_code == 201
    proj_a_id = proj_a_res.json()["project"]["id"]

    clip_a_res = client.post(
        f"/api/v1/projects/{proj_a_id}/clips",
        headers=headers_a,
        json={"media_asset_id": str(img_a)},
    )
    assert clip_a_res.status_code == 201
    clip_a_id = clip_a_res.json()["clips"][0]["id"]

    proj_b_res = client.post(
        "/api/v1/projects",
        headers=headers_b,
        json={"title": "Bob Project"},
    )
    assert proj_b_res.status_code == 201
    proj_b_id = proj_b_res.json()["project"]["id"]

    # Bob cannot read, rename, delete, or manipulate Alice's project or clips
    assert client.get(f"/api/v1/projects/{proj_a_id}", headers=headers_b).status_code == 404
    assert client.patch(
        f"/api/v1/projects/{proj_a_id}", headers=headers_b, json={"title": "Hijack"}
    ).status_code == 404
    assert client.delete(f"/api/v1/projects/{proj_a_id}", headers=headers_b).status_code == 404
    assert client.post(
        f"/api/v1/projects/{proj_a_id}/clips",
        headers=headers_b,
        json={"media_asset_id": str(vid_a)},
    ).status_code == 404
    assert client.put(
        f"/api/v1/projects/{proj_a_id}/clips/reorder",
        headers=headers_b,
        json={"clip_ids": [clip_a_id]},
    ).status_code == 404
    assert client.patch(
        f"/api/v1/projects/{proj_a_id}/clips/{clip_a_id}",
        headers=headers_b,
        json={"trim_start_seconds": 1.0},
    ).status_code == 404
    assert client.delete(
        f"/api/v1/projects/{proj_a_id}/clips/{clip_a_id}",
        headers=headers_b,
    ).status_code == 404

    # Bob also cannot attach Alice's media asset into Bob's own project
    cross_attach = client.post(
        f"/api/v1/projects/{proj_b_id}/clips",
        headers=headers_b,
        json={"media_asset_id": str(img_a)},
    )
    assert cross_attach.status_code == 404
