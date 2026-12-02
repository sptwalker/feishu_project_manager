"""个人头像上传：格式白名单 / 尺寸裁剪 / 文件替换"""
import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.api import v1 as _
from backend.api.v1 import users as users_api
from backend.api.deps import get_db
from backend.core.dependencies import get_current_user
from backend.db.base import Base
from backend.main import app
from backend.models.user import User, UserRole


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(autocommit=False, autoflush=False, bind=engine)()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def user(db_session):
    u = User(feishu_user_id="av_user", name="头像用户", role=UserRole.PROJECT_MANAGER)
    db_session.add(u)
    db_session.commit()
    db_session.refresh(u)
    return u


@pytest.fixture
def client(db_session, user, tmp_path, monkeypatch):
    monkeypatch.setattr(users_api, "_avatar_dir", lambda: tmp_path)

    def _db():
        yield db_session

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


def _img_bytes(fmt: str, size=(800, 400), animated: bool = False) -> bytes:
    buf = io.BytesIO()
    if animated:
        frames = [Image.new("P", size, i * 40) for i in range(3)]
        frames[0].save(buf, "GIF", save_all=True, append_images=frames[1:], duration=100, loop=0)
    else:
        Image.new("RGB", size, (200, 30, 30)).save(buf, fmt)
    return buf.getvalue()


def test_rejects_disallowed_types(client):
    for name in ("a.svg", "a.js", "a.pdf", "a.webp"):
        r = client.post("/api/v1/users/me/avatar",
                        files={"file": (name, b"xx", "image/png")})
        assert r.status_code == 400, name


def test_png_is_accepted_and_cropped(client, tmp_path):
    """PNG 走与 JPG 相同的居中裁剪路径（输出统一为 JPEG，透明底铺白）。"""
    buf = io.BytesIO()
    Image.new("RGBA", (600, 300), (0, 0, 0, 0)).save(buf, "PNG")
    r = client.post("/api/v1/users/me/avatar",
                    files={"file": ("a.png", buf.getvalue(), "image/png")})
    assert r.status_code == 200, r.text
    fname = r.json()["avatar_url"].rsplit("/", 1)[-1]
    with Image.open(tmp_path / fname) as im:
        assert im.size == (200, 200)
        assert im.format == "JPEG"
        assert im.getpixel((10, 10)) == (255, 255, 255)   # 透明区域铺白


def test_rejects_fake_content(client):
    r = client.post("/api/v1/users/me/avatar",
                    files={"file": ("a.jpg", b"<html>not an image</html>", "image/jpeg")})
    assert r.status_code == 400
    assert "格式不符" in r.json()["detail"]


def test_jpg_is_cropped_to_square(client, db_session, user, tmp_path):
    r = client.post("/api/v1/users/me/avatar",
                    files={"file": ("a.jpg", _img_bytes("JPEG"), "image/jpeg")})
    assert r.status_code == 200, r.text
    url = r.json()["avatar_url"]
    assert url.startswith("/api/v1/avatars/")

    fname = url.rsplit("/", 1)[-1]
    with Image.open(tmp_path / fname) as im:
        assert im.size == (200, 200)
        assert im.format == "JPEG"


def test_bmp_is_converted(client, tmp_path):
    r = client.post("/api/v1/users/me/avatar",
                    files={"file": ("a.bmp", _img_bytes("BMP"), "image/bmp")})
    assert r.status_code == 200, r.text
    fname = r.json()["avatar_url"].rsplit("/", 1)[-1]
    assert fname.endswith(".jpg")          # bmp 统一转 web 友好格式
    assert (tmp_path / fname).exists()


def test_gif_is_stored_unchanged(client, tmp_path):
    """GIF 原样落盘（不重编码），动画帧因此得以保留。"""
    raw = _img_bytes("GIF", (200, 200), animated=True)
    r = client.post("/api/v1/users/me/avatar",
                    files={"file": ("a.gif", raw, "image/gif")})
    assert r.status_code == 200, r.text
    fname = r.json()["avatar_url"].rsplit("/", 1)[-1]
    assert fname.endswith(".gif")
    assert (tmp_path / fname).read_bytes() == raw


def test_replacing_avatar_deletes_old_file(client, tmp_path):
    r1 = client.post("/api/v1/users/me/avatar",
                     files={"file": ("a.jpg", _img_bytes("JPEG"), "image/jpeg")})
    old = r1.json()["avatar_url"].rsplit("/", 1)[-1]
    assert (tmp_path / old).exists()

    r2 = client.post("/api/v1/users/me/avatar",
                     files={"file": ("b.jpg", _img_bytes("JPEG"), "image/jpeg")})
    assert r2.status_code == 200
    new = r2.json()["avatar_url"].rsplit("/", 1)[-1]
    assert new != old
    assert not (tmp_path / old).exists()       # 旧头像已清理
    assert (tmp_path / new).exists()


def test_avatar_is_served(client, tmp_path):
    r = client.post("/api/v1/users/me/avatar",
                    files={"file": ("a.jpg", _img_bytes("JPEG"), "image/jpeg")})
    url = r.json()["avatar_url"]
    got = client.get(url)
    assert got.status_code == 200
    assert got.headers["content-type"] == "image/jpeg"


def test_oversize_rejected(client, monkeypatch):
    from backend.core.config import get_settings
    monkeypatch.setattr(get_settings(), "AVATAR_MAX_MB", 0)
    r = client.post("/api/v1/users/me/avatar",
                    files={"file": ("a.jpg", _img_bytes("JPEG"), "image/jpeg")})
    assert r.status_code == 400
