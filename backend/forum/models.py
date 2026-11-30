"""内部论坛数据模型（与旧留言区同库不同表）

权限：管理员/项目经理可读写，观察者只读，成员不可见。
board_id 预留多版块：当前恒为 1，将来加版块无需迁移。
"""
from datetime import datetime

from sqlalchemy import Column, Integer, String, Text, DateTime, JSON, Index, UniqueConstraint

from backend.discuss.db import DiscussBase


class ForumTopic(DiscussBase):
    """主题（话题）。正文是 forum_posts 里 floor_no=1 的那一条。"""
    __tablename__ = "forum_topics"

    id = Column(Integer, primary_key=True, autoincrement=True)
    board_id = Column(Integer, nullable=False, default=1, server_default="1",
                      comment="版块 id（当前恒 1，预留多版块）")
    title = Column(String(200), nullable=False)
    author_id = Column(Integer, nullable=False, index=True, comment="作者 users.id")
    author_name = Column(String(100), nullable=False, comment="作者姓名快照")
    author_role = Column(String(30), nullable=False, comment="作者角色快照")
    status = Column(String(20), nullable=False, default="open", server_default="open",
                    comment="open 开放 / closed 已关闭（只读）/ deleted 已删除")
    pinned = Column(Integer, nullable=False, default=0, server_default="0", comment="置顶（预留）")
    reply_count = Column(Integer, nullable=False, default=0, server_default="0",
                         comment="回复数（不含主题正文）")
    view_count = Column(Integer, nullable=False, default=0, server_default="0")
    last_activity_at = Column(DateTime, nullable=False, default=datetime.now, index=True)
    created_at = Column(DateTime, nullable=False, default=datetime.now)
    updated_at = Column(DateTime, nullable=False, default=datetime.now, onupdate=datetime.now)

    __table_args__ = (
        Index("ix_forum_topic_board_status_activity", "board_id", "status", "last_activity_at"),
    )


class ForumPost(DiscussBase):
    """楼层。floor_no=1 是主题正文；>=2 是回复。"""
    __tablename__ = "forum_posts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    topic_id = Column(Integer, nullable=False, index=True)
    floor_no = Column(Integer, nullable=False, default=1, server_default="1")
    author_id = Column(Integer, nullable=False, index=True)
    author_name = Column(String(100), nullable=False)
    author_role = Column(String(30), nullable=False)
    content = Column(Text, nullable=False, default="", server_default="", comment="Markdown 源文")
    # [{type:'image'|'video'|'doc', name, size, url, thumb_url}]
    attachments = Column(JSON, nullable=False, default=list)
    # [{id, name}]，展示时补最新状态
    project_refs = Column(JSON, nullable=False, default=list)
    quote_post_id = Column(Integer, comment="引用的楼层（预留）")
    status = Column(String(20), nullable=False, default="visible", server_default="visible",
                    comment="visible / deleted")
    created_at = Column(DateTime, nullable=False, default=datetime.now)
    updated_at = Column(DateTime, nullable=False, default=datetime.now, onupdate=datetime.now)

    __table_args__ = (
        Index("ix_forum_post_topic_floor", "topic_id", "floor_no"),
    )


class ForumMention(DiscussBase):
    """@提及：一行 = 一个被提及用户在一个楼层上的未读/已读状态。

    @所有人 在创建楼层时展开为当时所有可见用户（管理员/项目经理/观察者）的各一行，
    查询未读数时无需再做特判。打开话题详情即把该话题下的提及标记为已读。
    """
    __tablename__ = "forum_mentions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    topic_id = Column(Integer, nullable=False, index=True)
    post_id = Column(Integer, nullable=False, index=True)
    user_id = Column(Integer, nullable=False, index=True)
    read_at = Column(DateTime, comment="已读时刻；NULL=未读")
    created_at = Column(DateTime, nullable=False, default=datetime.now)

    __table_args__ = (
        UniqueConstraint("post_id", "user_id", name="uq_forum_mention_post_user"),
        Index("ix_forum_mention_user_read", "user_id", "read_at"),
    )
