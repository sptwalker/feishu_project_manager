"""内部论坛 API

权限（角色决定，不再使用旧留言区的逐用户 discuss_perms）：
- 管理员 / 项目经理：读写、上传、关闭/删除自己的话题；管理员可删任意话题与回复
- 观察者：只读
- 成员：完全不可见（接口 403）

路由：
- GET  /forum/capabilities            当前用户能力
- GET  /forum/topics                  主题列表（分页/搜索）
- GET  /forum/topics/{id}             主题 + 楼层
- POST /forum/topics                  发主题
- POST /forum/topics/{id}/posts       回帖
- PATCH /forum/topics/{id}            关闭/重开/改标题
- DELETE /forum/topics/{id}           软删除话题
- DELETE /forum/posts/{id}            软删除回复
- POST /forum/upload                  上传图片/视频/文档（含视频首帧缩略图）
- GET  /forum/media/{filename}        图片/视频（uuid 防猜，<img>/<video> 无法带 JWT）
- GET  /forum/files/{filename}        文档下载（鉴权 + 强制 attachment）
- GET  /forum/projects                项目搜索（引用卡片）
"""
import os
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.api.deps import get_db
from backend.core.config import get_settings
from backend.core.dependencies import get_current_user
from backend.forum.models import ForumTopic, ForumPost, ForumMention
from backend.models.project import Project
from backend.models.user import User, UserRole, UserStatus
from backend.utils.images import make_thumb
from backend.discuss.db import get_discuss_db

router = APIRouter()

# ---------- 权限 ----------
READ_ROLES = {UserRole.ADMIN, UserRole.PROJECT_MANAGER, UserRole.OBSERVER}
WRITE_ROLES = {UserRole.ADMIN, UserRole.PROJECT_MANAGER}


def _require_read(user: User) -> None:
    if user.role not in READ_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权访问内部论坛")


def _require_write(user: User) -> None:
    if user.role not in WRITE_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="仅项目经理/管理员可发帖")


def _can_moderate(user: User) -> bool:
    return user.role == UserRole.ADMIN


# ---------- 文件类型 / 校验 ----------
_IMG_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp"}
_VID_EXT = {".mp4", ".mov", ".m4v", ".3gp", ".webm"}
_DOC_EXT = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
            ".md", ".txt", ".csv", ".zip"}
# 显式拒绝：可执行 / 可被浏览器渲染执行（html/svg/js）
_BLOCKED_EXT = {
    ".exe", ".bat", ".cmd", ".com", ".msi", ".scr", ".ps1", ".vbs", ".vbe",
    ".js", ".mjs", ".jsx", ".ts", ".sh", ".bash", ".py", ".jar", ".war",
    ".html", ".htm", ".xhtml", ".shtml", ".svg", ".xml", ".php", ".asp", ".jsp",
    ".dll", ".so", ".dylib", ".bin", ".iso",
}
_ISO_BOX = {b"ftyp", b"moov", b"mdat", b"free", b"skip", b"wide", b"pnot"}
_EBML_HEAD = b"\x1aE\xdf\xa3"
_CHUNK = 1024 * 1024


def _kind_of(ext: str) -> Optional[str]:
    if ext in _IMG_EXT:
        return "image"
    if ext in _VID_EXT:
        return "video"
    if ext in _DOC_EXT:
        return "doc"
    return None


def _check_magic(ext: str, head: bytes) -> bool:
    """文件头校验，防改扩展名伪装。"""
    if ext in (".jpg", ".jpeg"):
        return head.startswith(b"\xff\xd8\xff")
    if ext == ".png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == ".gif":
        return head[:6] in (b"GIF87a", b"GIF89a")
    if ext == ".webp":
        return head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    if ext in (".mp4", ".mov", ".m4v", ".3gp"):
        return len(head) >= 8 and head[4:8] in _ISO_BOX
    if ext == ".webm":
        return head.startswith(_EBML_HEAD)
    if ext == ".pdf":
        return head.startswith(b"%PDF")
    if ext in (".docx", ".xlsx", ".pptx", ".zip"):
        return head.startswith(b"PK\x03\x04")
    if ext in (".doc", ".xls", ".ppt"):
        return head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")
    if ext in (".md", ".txt", ".csv"):
        # 文本类：拒绝可执行/二进制头即可
        return not (head.startswith(b"MZ") or head.startswith(b"\x7fELF")
                    or head.startswith(b"#!") or b"\x00" in head)
    return False


def _forum_dir() -> Path:
    d = Path(get_settings().FORUM_UPLOAD_DIR)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe_name(name: str) -> str:
    if "/" in name or "\\" in name or ".." in name:
        raise HTTPException(status_code=400, detail="非法文件名")
    return name


# ---------- schemas ----------
class AttachmentIn(BaseModel):
    type: str = Field(..., max_length=10)
    name: Optional[str] = Field(None, max_length=300)
    size: Optional[int] = None
    url: str = Field(..., max_length=500)
    thumb_url: Optional[str] = Field(None, max_length=500)


class TopicCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    content: str = Field(..., min_length=1, max_length=20000)
    attachments: list[AttachmentIn] = Field(default_factory=list)
    project_refs: list[int] = Field(default_factory=list)
    mentions: list[int] = Field(default_factory=list, description="被 @ 的用户 id")
    mention_all: bool = Field(False, description="是否 @所有人")


class PostCreate(BaseModel):
    content: str = Field(..., min_length=1, max_length=20000)
    attachments: list[AttachmentIn] = Field(default_factory=list)
    project_refs: list[int] = Field(default_factory=list)
    quote_post_id: Optional[int] = None
    mentions: list[int] = Field(default_factory=list)
    mention_all: bool = False


class TopicPatch(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=200)
    status: Optional[str] = None   # open / closed


# ---------- 序列化 ----------
def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat(timespec="seconds") if dt else None


def _clean_attachments(items: list[AttachmentIn]) -> list[dict]:
    """只接受本站论坛媒体地址，杜绝塞入 javascript:/外部 URL。"""
    if len(items) > 20:
        raise HTTPException(status_code=400, detail="附件最多 20 个")
    out = []
    for a in items:
        if a.type not in ("image", "video", "doc"):
            continue
        if not (a.url.startswith("/api/v1/forum/media/") or a.url.startswith("/api/v1/forum/files/")):
            raise HTTPException(status_code=400, detail="附件地址非法")
        if ".." in a.url:
            raise HTTPException(status_code=400, detail="附件地址非法")
        if a.thumb_url and not a.thumb_url.startswith("/api/v1/forum/media/"):
            raise HTTPException(status_code=400, detail="缩略图地址非法")
        out.append({"type": a.type, "name": a.name, "size": a.size,
                    "url": a.url, "thumb_url": a.thumb_url})
    return out


def _clean_project_refs(db: Session, ids: list[int]) -> list[dict]:
    """校验项目存在并落库名称快照（展示时再补最新状态）。"""
    uniq = []
    for i in ids:
        if isinstance(i, int) and i not in uniq:
            uniq.append(i)
    uniq = uniq[:10]
    if not uniq:
        return []
    found = {p.id: p for p in db.query(Project).filter(Project.id.in_(uniq)).all()}
    return [{"id": i, "name": found[i].name} for i in uniq if i in found]


def _mention_targets(main_db: Session, ids: list[int], mention_all: bool,
                     exclude_id: int, content: str = "") -> list[int]:
    """解析 @ 目标。

    来源有两处，合并去重：
    1. 前端显式传来的用户 id（下拉选中）
    2. 正文里的 @姓名（手打同样生效）——按姓名精确匹配可见且启用的用户
    3. 正文含 @所有人 时展开为全部可见用户

    排除作者本人——自己发的帖子不需要提醒自己。
    """
    q = (main_db.query(User)
         .filter(User.role.in_(list(READ_ROLES)), User.status == UserStatus.ACTIVE))

    if mention_all or "@所有人" in (content or ""):
        rows = q.all()
        return [u.id for u in rows if u.id != exclude_id]

    wanted = []
    for i in ids:
        if isinstance(i, int) and i not in wanted:
            wanted.append(i)
    if wanted:
        for u in q.filter(User.id.in_(wanted[:20])).all():
            if u.id not in wanted:
                wanted.append(u.id)

    # 正文里手打的 @姓名（允许中英文、数字、下划线、连字符）
    names = {m for m in re.findall(r"@([\w\-一-鿿]+)", content or "")}
    names.discard("所有人")
    if names:
        for u in q.filter(User.name.in_(list(names)[:50])).all():
            if u.id not in wanted:
                wanted.append(u.id)

    # 只保留有效用户（防止传入不存在/无权限的 id）
    if not wanted:
        return []
    valid = {u.id for u in q.filter(User.id.in_(wanted)).all()}
    return [i for i in wanted if i in valid and i != exclude_id]


def _add_mentions(db: Session, topic_id: int, post_id: int, user_ids: list[int]) -> None:
    for uid in user_ids:
        db.add(ForumMention(topic_id=topic_id, post_id=post_id, user_id=uid))


def _load_ref_projects(main_db: Session, posts: list[ForumPost]) -> dict[int, Project]:
    """一次取出本页所有引用项目（主库），避免逐楼查询（N+1）。

    注意：项目数据在主库，讨论区模型在 discuss 库——两者不能混用 session。
    """
    ids: list[int] = []
    for p in posts:
        for r in (p.project_refs or []):
            if isinstance(r, dict) and r.get("id") and r["id"] not in ids:
                ids.append(r["id"])
    if not ids:
        return {}
    return {p.id: p for p in main_db.query(Project).filter(Project.id.in_(ids)).all()}


def _enrich_refs(projects: dict[int, Project], refs: list) -> list[dict]:
    """补项目最新状态，供前端渲染卡片（project 已批量加载）。"""
    out = []
    for r in refs or []:
        if not isinstance(r, dict):
            continue
        p = projects.get(r.get("id"))
        out.append({
            "id": r.get("id"),
            "name": p.name if p else r.get("name"),
            "status": p.status.value if p else None,
            "urgency": p.urgency.value if p else None,
            "completion": p.completion if p else None,
            "owner_name": p.owner_name if p else None,
            "is_group": bool(p.is_group) if p else False,
        })
    return out


def _attachments_out(items: list) -> list:
    return [a for a in (items or []) if isinstance(a, dict)]


def _topic_out(t: ForumTopic) -> dict:
    return {
        "id": t.id,
        "board_id": t.board_id,
        "title": t.title,
        "author_id": t.author_id,
        "author_name": t.author_name,
        "author_role": t.author_role,
        "status": t.status,
        "pinned": bool(t.pinned),
        "reply_count": t.reply_count,
        "view_count": t.view_count,
        "last_activity_at": _iso(t.last_activity_at),
        "created_at": _iso(t.created_at),
    }


def _post_out(projects: dict[int, Project], p: ForumPost, user: User,
              avatars: dict[int, str] | None = None) -> dict:
    avatars = avatars or {}
    return {
        "id": p.id,
        "topic_id": p.topic_id,
        "floor_no": p.floor_no,
        "author_id": p.author_id,
        "author_name": p.author_name,
        "author_role": p.author_role,
        "author_avatar": avatars.get(p.author_id),
        "content": p.content,
        "attachments": _attachments_out(p.attachments),
        "project_refs": _enrich_refs(projects, p.project_refs),
        "quote_post_id": p.quote_post_id,
        "created_at": _iso(p.created_at),
        "updated_at": _iso(p.updated_at),
        "can_delete": p.author_id == user.id or _can_moderate(user),
    }


def _get_topic(db: Session, topic_id: int) -> ForumTopic:
    t = db.query(ForumTopic).filter(ForumTopic.id == topic_id).first()
    if not t or t.status == "deleted":
        raise HTTPException(status_code=404, detail="话题不存在")
    return t


# ---------- 能力 ----------
@router.get("/forum/capabilities")
def capabilities(current_user: User = Depends(get_current_user)):
    _require_read(current_user)
    return {
        "role": current_user.role.value,
        "can_read": True,
        "can_write": current_user.role in WRITE_ROLES,
        "can_moderate": _can_moderate(current_user),
    }


# ---------- 提及 ----------
@router.get("/forum/mentions/candidates")
def mention_candidates(
    q: str = Query("", max_length=50),
    main_db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """@ 候选人：论坛可见范围内的在职用户。"""
    _require_read(current_user)
    query = (main_db.query(User)
             .filter(User.role.in_(list(READ_ROLES)), User.status == UserStatus.ACTIVE))
    if q.strip():
        query = query.filter(User.name.contains(q.strip()))
    rows = query.order_by(User.name).limit(20).all()
    return [{"id": u.id, "name": u.name, "name_en": u.name_en,
             "role": u.role.value} for u in rows]


@router.get("/forum/mentions/unread")
def unread_mentions(
    db: Session = Depends(get_discuss_db),
    current_user: User = Depends(get_current_user),
):
    """当前用户未读提及：总数 + 按话题分组（入口红点与论坛顶部统计）。"""
    _require_read(current_user)
    rows = (db.query(ForumMention.topic_id, func.count(ForumMention.id))
              .filter(ForumMention.user_id == current_user.id,
                      ForumMention.read_at.is_(None))
              .group_by(ForumMention.topic_id).all())
    topic_ids = [tid for tid, _ in rows]
    titles = {}
    if topic_ids:
        for t in (db.query(ForumTopic)
                    .filter(ForumTopic.id.in_(topic_ids),
                            ForumTopic.status != "deleted").all()):
            titles[t.id] = t.title
    topics = [{"id": tid, "title": titles.get(tid, ""), "count": cnt}
              for tid, cnt in rows if tid in titles]
    return {"count": sum(t["count"] for t in topics), "topics": topics}


# ---------- 列表 / 详情 ----------
@router.get("/forum/topics")
def list_topics(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    keyword: str = Query("", max_length=100),
    db: Session = Depends(get_discuss_db),
    current_user: User = Depends(get_current_user),
):
    _require_read(current_user)
    q = db.query(ForumTopic).filter(ForumTopic.status != "deleted")
    if keyword.strip():
        q = q.filter(ForumTopic.title.contains(keyword.strip()))
    total = q.count()
    rows = (q.order_by(ForumTopic.pinned.desc(), ForumTopic.last_activity_at.desc())
             .offset((page - 1) * size).limit(size).all())
    # 一次取回首楼摘要，避免 N+1
    ids = [t.id for t in rows]
    firsts = {}
    if ids:
        for p in (db.query(ForumPost)
                    .filter(ForumPost.topic_id.in_(ids), ForumPost.floor_no == 1)
                    .all()):
            firsts[p.topic_id] = p.content
    items = []
    # 每个话题的未读提及数（仅当前用户），供列表红点
    unread_map = {}
    if ids:
        for tid, cnt in (db.query(ForumMention.topic_id, func.count(ForumMention.id))
                           .filter(ForumMention.user_id == current_user.id,
                                   ForumMention.read_at.is_(None),
                                   ForumMention.topic_id.in_(ids))
                           .group_by(ForumMention.topic_id).all()):
            unread_map[tid] = cnt
    for t in rows:
        item = _topic_out(t)
        excerpt = (firsts.get(t.id) or "").strip().replace("\n", " ")
        item["excerpt"] = excerpt[:120] + ("…" if len(excerpt) > 120 else "")
        item["unread_mentions"] = unread_map.get(t.id, 0)
        items.append(item)
    return {"items": items, "total": total, "page": page, "size": size}


@router.get("/forum/topics/{topic_id}")
def get_topic(
    topic_id: int,
    page: int = Query(1, ge=1),
    size: int = Query(30, ge=1, le=100),
    db: Session = Depends(get_discuss_db),
    main_db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_read(current_user)
    t = _get_topic(db, topic_id)
    t.view_count = (t.view_count or 0) + 1
    db.commit()

    base = db.query(ForumPost).filter(ForumPost.topic_id == topic_id,
                                      ForumPost.status == "visible")
    # 树形回复：不分页（分页会截断子树）。论坛为内部轻量场景，单话题楼层量有限；
    # 上限 1000 兜底，避免异常话题把响应撑爆。
    total = base.count()
    posts = base.order_by(ForumPost.floor_no.asc()).limit(1000).all()
    projects = _load_ref_projects(main_db, posts)

    # 未读提及：先取出来用于展示红点，再把本次展示的楼层标记为已读
    unread_post_ids = set()
    mention_rows = (db.query(ForumMention)
                      .filter(ForumMention.topic_id == topic_id,
                              ForumMention.user_id == current_user.id).all())
    for m in mention_rows:
        if m.read_at is None:
            unread_post_ids.add(m.post_id)

    # 作者头像（主库）：一次取出，避免逐楼查询
    author_ids = {p.author_id for p in posts}
    avatars = {}
    if author_ids:
        avatars = {u.id: u.avatar_url for u in
                   main_db.query(User).filter(User.id.in_(author_ids)).all() if u.avatar_url}

    out_posts = []
    for p in posts:
        item = _post_out(projects, p, current_user, avatars)
        item["mention_unread"] = p.id in unread_post_ids
        out_posts.append(item)

    # 打开话题即把已展示楼层的提及标为已读
    now = datetime.now()
    page_post_ids = {p.id for p in posts}
    touched = False
    for m in mention_rows:
        if m.read_at is None and m.post_id in page_post_ids:
            m.read_at = now
            touched = True
    if touched:
        db.commit()

    return {
        "topic": _topic_out(t),
        "posts": out_posts,
        "total": total,
        "page": 1,
        "size": total,
        "can_write": current_user.role in WRITE_ROLES,
        "can_moderate": _can_moderate(current_user),
    }


# ---------- 发帖 / 回帖 ----------
@router.post("/forum/topics", status_code=201)
def create_topic(
    payload: TopicCreate,
    db: Session = Depends(get_discuss_db),
    main_db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_write(current_user)
    title = payload.title.strip()
    content = payload.content.strip()
    if not title or not content:
        raise HTTPException(status_code=400, detail="标题和正文不能为空")

    now = datetime.now()
    t = ForumTopic(
        board_id=1, title=title,
        author_id=current_user.id, author_name=current_user.name,
        author_role=current_user.role.value,
        status="open", reply_count=0, view_count=0,
        last_activity_at=now, created_at=now, updated_at=now,
    )
    db.add(t)
    db.flush()
    post = ForumPost(
        topic_id=t.id, floor_no=1,
        author_id=current_user.id, author_name=current_user.name,
        author_role=current_user.role.value,
        content=content,
        attachments=_clean_attachments(payload.attachments),
        project_refs=_clean_project_refs(main_db, payload.project_refs),
        status="visible", created_at=now, updated_at=now,
    )
    db.add(post)
    db.flush()
    _add_mentions(db, t.id, post.id,
                  _mention_targets(main_db, payload.mentions, payload.mention_all, current_user.id, content))
    db.commit()
    return {"id": t.id}


@router.post("/forum/topics/{topic_id}/posts", status_code=201)
def create_post(
    topic_id: int,
    payload: PostCreate,
    db: Session = Depends(get_discuss_db),
    main_db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_write(current_user)
    t = _get_topic(db, topic_id)
    if t.status == "closed":
        raise HTTPException(status_code=400, detail="话题已关闭，不能回复")
    content = payload.content.strip()
    if not content:
        raise HTTPException(status_code=400, detail="回复内容不能为空")

    max_floor = (db.query(ForumPost.floor_no)
                   .filter(ForumPost.topic_id == topic_id)
                   .order_by(ForumPost.floor_no.desc()).first())
    floor = (max_floor[0] + 1) if max_floor else 1

    # 树形回复：quote_post_id 即父楼层。校验父楼层确实属于本话题且可见，
    # 否则会被用来把节点挂到别的话题下。
    parent_id = payload.quote_post_id
    if parent_id is not None:
        parent = db.query(ForumPost).filter(ForumPost.id == parent_id).first()
        if not parent or parent.topic_id != topic_id or parent.status != "visible":
            raise HTTPException(status_code=400, detail="回复的目标楼层不存在")

    now = datetime.now()
    p = ForumPost(
        topic_id=topic_id, floor_no=floor,
        author_id=current_user.id, author_name=current_user.name,
        author_role=current_user.role.value,
        content=content,
        attachments=_clean_attachments(payload.attachments),
        project_refs=_clean_project_refs(main_db, payload.project_refs),
        quote_post_id=parent_id,
        status="visible", created_at=now, updated_at=now,
    )
    db.add(p)
    db.flush()
    _add_mentions(db, topic_id, p.id,
                  _mention_targets(main_db, payload.mentions, payload.mention_all, current_user.id, content))
    t.reply_count = (t.reply_count or 0) + 1
    t.last_activity_at = now
    t.updated_at = now
    db.commit()
    return {"id": p.id, "floor_no": floor}


# ---------- 关闭 / 删除 ----------
@router.patch("/forum/topics/{topic_id}")
def patch_topic(
    topic_id: int,
    payload: TopicPatch,
    db: Session = Depends(get_discuss_db),
    current_user: User = Depends(get_current_user),
):
    t = _get_topic(db, topic_id)
    # 作者本人或管理员可关闭/重开/改标题；项目经理不能动别人的话题
    if t.author_id != current_user.id and not _can_moderate(current_user):
        raise HTTPException(status_code=403, detail="只能操作自己的话题")
    if payload.status is not None:
        if payload.status not in ("open", "closed"):
            raise HTTPException(status_code=400, detail="状态只能是 open 或 closed")
        t.status = payload.status
    if payload.title is not None:
        title = payload.title.strip()
        if not title:
            raise HTTPException(status_code=400, detail="标题不能为空")
        t.title = title
    t.updated_at = datetime.now()
    db.commit()
    return _topic_out(t)


@router.delete("/forum/topics/{topic_id}")
def delete_topic(
    topic_id: int,
    db: Session = Depends(get_discuss_db),
    current_user: User = Depends(get_current_user),
):
    t = _get_topic(db, topic_id)
    if t.author_id != current_user.id and not _can_moderate(current_user):
        raise HTTPException(status_code=403, detail="只能删除自己的话题")
    t.status = "deleted"
    t.updated_at = datetime.now()
    db.commit()
    return {"ok": True}


@router.delete("/forum/posts/{post_id}")
def delete_post(
    post_id: int,
    db: Session = Depends(get_discuss_db),
    current_user: User = Depends(get_current_user),
):
    p = db.query(ForumPost).filter(ForumPost.id == post_id).first()
    if not p or p.status == "deleted":
        raise HTTPException(status_code=404, detail="回复不存在")
    if p.floor_no == 1:
        raise HTTPException(status_code=400, detail="主题正文不能单独删除，请删除整个话题")
    if p.author_id != current_user.id and not _can_moderate(current_user):
        raise HTTPException(status_code=403, detail="只能删除自己的回复")

    p.status = "deleted"
    p.updated_at = datetime.now()
    t = db.query(ForumTopic).filter(ForumTopic.id == p.topic_id).first()
    if t and (t.reply_count or 0) > 0:
        t.reply_count -= 1
        t.updated_at = datetime.now()
    db.commit()
    return {"ok": True}


# ---------- 上传 ----------
def _save_stream(file: UploadFile, path: Path, max_bytes: int) -> int:
    """流式落盘（300MB 文档不整包进内存），超限即中断并删除半成品。"""
    total = 0
    try:
        with open(path, "wb") as out:
            while True:
                chunk = file.file.read(_CHUNK)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise HTTPException(
                        status_code=400,
                        detail=f"文件不能超过 {max_bytes // (1024 * 1024)}MB")
                out.write(chunk)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return total


@router.post("/forum/upload")
def upload(
    file: UploadFile = File(...),
    thumb: Optional[UploadFile] = File(None),
    current_user: User = Depends(get_current_user),
):
    """上传图片/视频/文档。视频可附带浏览器抽取的首帧 thumb（JPEG）。"""
    _require_write(current_user)
    s = get_settings()
    ext = os.path.splitext(file.filename or "")[1].lower()

    if ext in _BLOCKED_EXT:
        raise HTTPException(status_code=400, detail="不允许上传该类型文件")
    kind = _kind_of(ext)
    if not kind:
        raise HTTPException(
            status_code=400,
            detail="支持图片(jpg/png/gif/webp)、视频(mp4/mov/m4v/3gp/webm)、"
                   "文档(pdf/doc/docx/xls/xlsx/ppt/pptx/md/txt/csv/zip)")
    max_bytes = {
        "image": s.FORUM_IMAGE_MAX_MB,
        "video": s.FORUM_VIDEO_MAX_MB,
        "doc": s.FORUM_DOC_MAX_MB,
    }[kind] * 1024 * 1024

    # 先读 16 字节做魔数校验，再把这部分写回，其余流式拷贝
    head = file.file.read(16)
    if not _check_magic(ext, head):
        raise HTTPException(status_code=400, detail="文件内容与格式不符")
    file.file.seek(0)

    fname = f"{uuid.uuid4().hex}{ext}"
    path = _forum_dir() / fname
    size = _save_stream(file, path, max_bytes)

    thumb_url = None
    stem = os.path.splitext(fname)[0]
    if kind == "image":
        # Pillow 生成缩略图（gif/webp/jpg/png）
        if make_thumb(path):
            thumb_url = f"/api/v1/forum/media/{stem}_thumb.jpg"
    elif kind == "video" and thumb is not None:
        # 浏览器端 canvas 抽帧；校验失败不影响视频本体
        tpath = _forum_dir() / f"{stem}_thumb.jpg"
        try:
            tdata = thumb.file.read(2 * 1024 * 1024 + 1)
            if len(tdata) > 2 * 1024 * 1024:
                raise ValueError("thumb too large")
            from PIL import Image
            import io
            with Image.open(io.BytesIO(tdata)) as im:
                im = im.convert("RGB")
                im.thumbnail((400, 400))
                im.save(tpath, "JPEG", quality=82, optimize=True, progressive=True)
            thumb_url = f"/api/v1/forum/media/{stem}_thumb.jpg"
        except Exception:
            tpath.unlink(missing_ok=True)
            thumb_url = None

    url = f"/api/v1/forum/files/{fname}" if kind == "doc" else f"/api/v1/forum/media/{fname}"
    return {"type": kind, "name": file.filename or fname, "size": size,
            "url": url, "thumb_url": thumb_url}


_MEDIA_CT = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    ".gif": "image/gif", ".webp": "image/webp",
    ".mp4": "video/mp4", ".mov": "video/quicktime", ".m4v": "video/x-m4v",
    ".3gp": "video/3gpp", ".webm": "video/webm",
}


@router.get("/forum/media/{filename}")
def get_media(filename: str):
    """图片/视频：uuid 文件名防猜（<img>/<video> 无法携带 JWT）。"""
    name = _safe_name(filename)
    path = _forum_dir() / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="文件不存在")
    ext = os.path.splitext(name)[1].lower()
    if ext not in _MEDIA_CT:
        raise HTTPException(status_code=404, detail="文件不存在")
    # uuid 文件名内容永不变：长缓存，避免论坛反复拉图
    return FileResponse(path, media_type=_MEDIA_CT[ext],
                        headers={"Cache-Control": "public, max-age=2592000, immutable"})


@router.get("/forum/files/{filename}")
def download_file(
    filename: str,
    current_user: User = Depends(get_current_user),
):
    """文档下载：鉴权 + 强制 attachment，浏览器不会内联执行。"""
    _require_read(current_user)
    name = _safe_name(filename)
    path = _forum_dir() / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="文件不存在")
    return FileResponse(
        path,
        media_type="application/octet-stream",
        filename=name,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


# ---------- 项目搜索（引用卡片）----------
@router.get("/forum/projects")
def search_projects(
    q: str = Query("", max_length=100),
    limit: int = Query(500, ge=1, le=2000),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_read(current_user)
    query = db.query(Project)
    if q.strip():
        query = query.filter(Project.name.contains(q.strip()))
    rows = query.order_by(Project.ceo_focus.desc(), Project.id.desc()).limit(limit).all()
    return [{
        "id": p.id, "name": p.name,
        "status": p.status.value, "urgency": p.urgency.value,
        "owner_name": p.owner_name, "completion": p.completion,
        "is_group": bool(p.is_group),
    } for p in rows]
