"""内部论坛：权限矩阵 / 关闭话题 / 文件类型校验

覆盖需求里最容易回归的规则：
- 成员完全不可见；观察者只读；项目经理可写；管理员可删任意
- 关闭话题后不能回帖但可阅读
- 作者可关/删自己的话题，项目经理不能动别人的，管理员可以
- 上传拒绝 html/svg/js 等可执行/可渲染类型，拒绝伪装扩展名
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.main import app
from backend.api.deps import get_db
from backend.core.dependencies import get_current_user
from backend.db.base import Base
from backend.discuss.db import DiscussBase, get_discuss_db
from backend.forum import api as forum_api
from backend.forum.models import ForumTopic, ForumPost  # noqa: F401  注册建表
from backend.models.user import User, UserRole


@pytest.fixture
def main_db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(autocommit=False, autoflush=False, bind=engine)()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def forum_db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    DiscussBase.metadata.create_all(bind=engine)
    db = sessionmaker(autocommit=False, autoflush=False, bind=engine)()
    try:
        yield db
    finally:
        db.close()


def _mkuser(db, uid, name, role):
    u = User(feishu_user_id=uid, name=name, role=role)
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


@pytest.fixture
def users(main_db):
    return {
        "admin": _mkuser(main_db, "f_admin", "管理员", UserRole.ADMIN),
        "pm": _mkuser(main_db, "f_pm", "项目经理", UserRole.PROJECT_MANAGER),
        "pm2": _mkuser(main_db, "f_pm2", "另一个项目经理", UserRole.PROJECT_MANAGER),
        "observer": _mkuser(main_db, "f_obs", "观察者", UserRole.OBSERVER),
        "member": _mkuser(main_db, "f_mem", "成员", UserRole.MEMBER),
    }


def _client(main_db, forum_db, user):
    def _main():
        yield main_db

    def _forum():
        yield forum_db

    app.dependency_overrides[get_db] = _main
    app.dependency_overrides[get_discuss_db] = _forum
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


def _create_topic(client, title="标题", content="正文"):
    r = client.post("/api/v1/forum/topics", json={"title": title, "content": content})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_member_has_no_access(main_db, forum_db, users):
    c = _client(main_db, forum_db, users["member"])
    assert c.get("/api/v1/forum/topics").status_code == 403
    assert c.post("/api/v1/forum/topics",
                  json={"title": "x", "content": "y"}).status_code == 403


def test_observer_can_read_but_not_write(main_db, forum_db, users):
    pm = _client(main_db, forum_db, users["pm"])
    tid = _create_topic(pm)

    obs = _client(main_db, forum_db, users["observer"])
    assert obs.get("/api/v1/forum/topics").status_code == 200
    assert obs.get(f"/api/v1/forum/topics/{tid}").status_code == 200
    assert obs.post("/api/v1/forum/topics",
                    json={"title": "x", "content": "y"}).status_code == 403
    assert obs.post(f"/api/v1/forum/topics/{tid}/posts",
                    json={"content": "回复"}).status_code == 403


def test_pm_can_post_and_reply(main_db, forum_db, users):
    c = _client(main_db, forum_db, users["pm"])
    tid = _create_topic(c)
    r = c.post(f"/api/v1/forum/topics/{tid}/posts", json={"content": "第一条回复"})
    assert r.status_code == 201
    assert r.json()["floor_no"] == 2

    detail = c.get(f"/api/v1/forum/topics/{tid}").json()
    assert detail["topic"]["reply_count"] == 1
    assert [p["floor_no"] for p in detail["posts"]] == [1, 2]


def test_closed_topic_readable_but_no_reply(main_db, forum_db, users):
    c = _client(main_db, forum_db, users["pm"])
    tid = _create_topic(c)
    assert c.patch(f"/api/v1/forum/topics/{tid}", json={"status": "closed"}).status_code == 200

    assert c.get(f"/api/v1/forum/topics/{tid}").status_code == 200
    r = c.post(f"/api/v1/forum/topics/{tid}/posts", json={"content": "还能回吗"})
    assert r.status_code == 400
    assert "关闭" in r.json()["detail"]


def test_pm_cannot_touch_others_admin_can(main_db, forum_db, users):
    owner = _client(main_db, forum_db, users["pm"])
    tid = _create_topic(owner)

    other_pm = _client(main_db, forum_db, users["pm2"])
    assert other_pm.patch(f"/api/v1/forum/topics/{tid}",
                          json={"status": "closed"}).status_code == 403
    assert other_pm.delete(f"/api/v1/forum/topics/{tid}").status_code == 403

    admin = _client(main_db, forum_db, users["admin"])
    assert admin.delete(f"/api/v1/forum/topics/{tid}").status_code == 200
    assert admin.get(f"/api/v1/forum/topics/{tid}").status_code == 404


def test_reply_delete_rules(main_db, forum_db, users):
    pm = _client(main_db, forum_db, users["pm"])
    tid = _create_topic(pm)
    pid = pm.post(f"/api/v1/forum/topics/{tid}/posts", json={"content": "回复"}).json()["id"]

    other_pm = _client(main_db, forum_db, users["pm2"])
    assert other_pm.delete(f"/api/v1/forum/posts/{pid}").status_code == 403

    # dependency_overrides 是全局的：验证完他人后需重新切回作者身份
    pm = _client(main_db, forum_db, users["pm"])
    assert pm.delete(f"/api/v1/forum/posts/{pid}").status_code == 200
    assert pm.get(f"/api/v1/forum/topics/{tid}").json()["topic"]["reply_count"] == 0


def test_first_post_cannot_be_deleted_alone(main_db, forum_db, users):
    c = _client(main_db, forum_db, users["pm"])
    tid = _create_topic(c)
    detail = c.get(f"/api/v1/forum/topics/{tid}").json()
    first_id = detail["posts"][0]["id"]
    assert c.delete(f"/api/v1/forum/posts/{first_id}").status_code == 400


@pytest.mark.parametrize("filename", ["x.html", "x.svg", "x.js", "x.exe", "x.ps1"])
def test_upload_blocks_dangerous_types(main_db, forum_db, users, filename):
    c = _client(main_db, forum_db, users["pm"])
    r = c.post("/api/v1/forum/upload",
               files={"file": (filename, b"<html>alert(1)</html>", "text/plain")})
    assert r.status_code == 400


def test_upload_rejects_disguised_extension(main_db, forum_db, users):
    c = _client(main_db, forum_db, users["pm"])
    # 扩展名是 pdf，内容不是 PDF
    r = c.post("/api/v1/forum/upload",
               files={"file": ("fake.pdf", b"<html>not a pdf</html>", "application/pdf")})
    assert r.status_code == 400
    assert "格式不符" in r.json()["detail"]


def test_upload_accepts_pdf(main_db, forum_db, users, tmp_path, monkeypatch):
    monkeypatch.setattr(forum_api, "_forum_dir", lambda: tmp_path)
    c = _client(main_db, forum_db, users["pm"])
    r = c.post("/api/v1/forum/upload",
               files={"file": ("doc.pdf", b"%PDF-1.4\n%test", "application/pdf")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["type"] == "doc"
    assert body["url"].startswith("/api/v1/forum/files/")


def test_attachment_url_must_be_internal(main_db, forum_db, users):
    c = _client(main_db, forum_db, users["pm"])
    r = c.post("/api/v1/forum/topics", json={
        "title": "带恶意附件",
        "content": "正文",
        "attachments": [{"type": "image", "url": "javascript:alert(1)"}],
    })
    assert r.status_code == 400


def test_project_refs_load_from_main_db(main_db, forum_db, users):
    """回归：项目在主库、帖子在 discuss 库。曾把 discuss session 传给项目查询，
    导致带项目引用的帖子打开即 500（前端显示「加载话题失败」）。"""
    from backend.models.project import Project, ProjectStatus, ProjectUrgency

    proj = Project(
        name="被引用的项目", record_date=__import__("datetime").date.today(),
        status=ProjectStatus.IN_PROGRESS, urgency=ProjectUrgency.HIGH,
        owner_name="张三", completion=40,
    )
    main_db.add(proj)
    main_db.commit()
    main_db.refresh(proj)

    c = _client(main_db, forum_db, users["pm"])
    r = c.post("/api/v1/forum/topics", json={
        "title": "引用了一个项目",
        "content": "正文",
        "project_refs": [proj.id],
    })
    assert r.status_code == 201, r.text
    tid = r.json()["id"]

    detail = c.get(f"/api/v1/forum/topics/{tid}")
    assert detail.status_code == 200, detail.text
    refs = detail.json()["posts"][0]["project_refs"]
    assert len(refs) == 1
    assert refs[0]["id"] == proj.id
    # 展示的是「最新状态」，不是发帖时的快照
    assert refs[0]["name"] == "被引用的项目"
    assert refs[0]["status"] == "in_progress"
    assert refs[0]["completion"] == 40
    assert refs[0]["owner_name"] == "张三"


def test_mention_creates_unread_then_marked_read(main_db, forum_db, users):
    pm = _client(main_db, forum_db, users["pm"])
    target = users["pm2"]
    r = pm.post("/api/v1/forum/topics", json={
        "title": "提醒一下", "content": f"@{target.name} 请看下",
        "mentions": [target.id],
    })
    assert r.status_code == 201, r.text
    tid = r.json()["id"]

    # 被提及者：1 条未读
    c2 = _client(main_db, forum_db, target)
    un = c2.get("/api/v1/forum/mentions/unread").json()
    assert un["count"] == 1
    assert un["topics"][0]["id"] == tid

    # 列表行带未读提及数
    row = c2.get("/api/v1/forum/topics").json()["items"][0]
    assert row["unread_mentions"] == 1

    # 打开话题：响应里标出红点，随后标记已读
    detail = c2.get(f"/api/v1/forum/topics/{tid}")
    assert detail.status_code == 200
    assert detail.json()["posts"][0]["mention_unread"] is True
    assert c2.get("/api/v1/forum/mentions/unread").json()["count"] == 0

    # 作者本人不应被提醒
    assert pm.get("/api/v1/forum/mentions/unread").json()["count"] == 0


def test_mention_all_expands_and_excludes_author(main_db, forum_db, users):
    pm = _client(main_db, forum_db, users["pm"])
    r = pm.post("/api/v1/forum/topics", json={
        "title": "全体通知", "content": "@所有人 周知", "mention_all": True,
    })
    assert r.status_code == 201, r.text

    # 观察者与另一个项目经理都应收到；成员不在论坛范围内
    for key in ("pm2", "observer"):
        c = _client(main_db, forum_db, users[key])
        assert c.get("/api/v1/forum/mentions/unread").json()["count"] == 1, key
    # 作者自己不应收到（先切回作者身份）
    pm = _client(main_db, forum_db, users["pm"])
    assert pm.get("/api/v1/forum/mentions/unread").json()["count"] == 0


def test_mentions_ignore_invalid_and_member_ids(main_db, forum_db, users):
    pm = _client(main_db, forum_db, users["pm"])
    r = pm.post("/api/v1/forum/topics", json={
        "title": "非法提及", "content": "正文",
        "mentions": [users["member"].id, 999999],
    })
    assert r.status_code == 201
    # 成员与不存在的 id 都不产生未读提及
    assert pm.get("/api/v1/forum/mentions/unread").json()["count"] == 0


def test_mention_candidates_scope(main_db, forum_db, users):
    c = _client(main_db, forum_db, users["pm"])
    names = {u["name"] for u in c.get("/api/v1/forum/mentions/candidates").json()}
    assert "项目经理" in names
    assert "观察者" in names
    assert "管理员" in names
    assert "成员" not in names      # 成员不可见论坛，不能作为 @ 对象


def test_mention_from_typed_text(main_db, forum_db, users):
    """正文里手打的 @姓名 也应产生提及（不依赖前端下拉选中）。"""
    pm = _client(main_db, forum_db, users["pm"])
    r = pm.post("/api/v1/forum/topics", json={
        "title": "手打提及", "content": f"麻烦 @{users['pm2'].name} 看一下",
        # 注意：不传 mentions
    })
    assert r.status_code == 201, r.text

    c2 = _client(main_db, forum_db, users["pm2"])
    assert c2.get("/api/v1/forum/mentions/unread").json()["count"] == 1


def test_mention_all_in_typed_text(main_db, forum_db, users):
    """正文包含 @所有人 时，即使前端未标记 mention_all 也展开。"""
    pm = _client(main_db, forum_db, users["pm"])
    r = pm.post("/api/v1/forum/topics", json={
        "title": "手打全体", "content": "@所有人 周知一下",
    })
    assert r.status_code == 201, r.text

    c2 = _client(main_db, forum_db, users["observer"])
    assert c2.get("/api/v1/forum/mentions/unread").json()["count"] == 1


def test_typed_mention_of_unknown_name_is_ignored(main_db, forum_db, users):
    pm = _client(main_db, forum_db, users["pm"])
    r = pm.post("/api/v1/forum/topics", json={
        "title": "不存在的名字", "content": "@根本不存在的人 你好",
    })
    assert r.status_code == 201
    # 不应产生任何提及（也不能因此报错）
    assert pm.get("/api/v1/forum/mentions/unread").json()["count"] == 0


def test_project_search_returns_all_projects(main_db, forum_db, users):
    """项目选择框曾只返回 20 条，导致选项不全。"""
    from datetime import date
    from backend.models.project import Project, ProjectStatus, ProjectUrgency

    for i in range(30):
        main_db.add(Project(
            name=f"项目{i:02d}", record_date=date.today(),
            status=ProjectStatus.IN_PROGRESS, urgency=ProjectUrgency.MEDIUM,
        ))
    main_db.commit()

    c = _client(main_db, forum_db, users["pm"])
    got = c.get("/api/v1/forum/projects").json()
    assert len(got) == 30

    # 关键词搜索同样不受 20 条限制
    hit = c.get("/api/v1/forum/projects", params={"q": "项目0"}).json()
    assert len(hit) == 10        # 项目00..项目09



def test_tree_reply_parent_is_recorded(main_db, forum_db, users):
    """树形回复：quote_post_id 作为父楼层返回，前端据此建树。"""
    c = _client(main_db, forum_db, users["pm"])
    tid = _create_topic(c)
    first = c.post(f"/api/v1/forum/topics/{tid}/posts", json={"content": "一层回复"}).json()
    second = c.post(f"/api/v1/forum/topics/{tid}/posts", json={
        "content": "针对一层的分支回复", "quote_post_id": first["id"],
    }).json()

    detail = c.get(f"/api/v1/forum/topics/{tid}").json()
    by_id = {p["id"]: p for p in detail["posts"]}
    assert by_id[first["id"]]["quote_post_id"] is None     # 挂在主题下
    assert by_id[second["id"]]["quote_post_id"] == first["id"]  # 挂在分支下
    assert detail["topic"]["reply_count"] == 2


def test_tree_reply_rejects_foreign_parent(main_db, forum_db, users):
    """不能把回复挂到别的话题的楼层下。"""
    c = _client(main_db, forum_db, users["pm"])
    t1 = _create_topic(c, "话题一")
    t2 = _create_topic(c, "话题二")
    p_other = c.post(f"/api/v1/forum/topics/{t1}/posts", json={"content": "别处的回复"}).json()

    r = c.post(f"/api/v1/forum/topics/{t2}/posts", json={
        "content": "非法挂载", "quote_post_id": p_other["id"],
    })
    assert r.status_code == 400
    assert "不存在" in r.json()["detail"]


def test_tree_reply_detail_returns_all_floors(main_db, forum_db, users):
    """树形结构不能分页截断：详情一次返回全部楼层。"""
    c = _client(main_db, forum_db, users["pm"])
    tid = _create_topic(c)
    for i in range(35):
        c.post(f"/api/v1/forum/topics/{tid}/posts", json={"content": f"回复{i}"})
    detail = c.get(f"/api/v1/forum/topics/{tid}").json()
    assert len(detail["posts"]) == 36       # 正文 + 35 条回复
    assert detail["total"] == 36


