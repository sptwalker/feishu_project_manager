"""用户管理 API

- 当前登录用户信息
- 用户列表（任意登录用户可见）
- 修改用户角色（仅管理员）
- 个人头像上传 / 读取
"""
import io
import os
import uuid
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from backend.api.deps import get_db
from backend.core.config import get_settings
from backend.core.dependencies import get_current_user, get_current_admin
from backend.models.user import User, UserRole, UserStatus
from backend.schemas.user import UserResponse, UserRoleUpdate, UserUpdate, UserStatusUpdate
from backend.services.user_service import UserService

router = APIRouter()

# 头像允许的格式：jpg / png / gif / bmp（gif 保留动画；其余裁剪为方形 JPEG）
_AVATAR_EXT = {".jpg", ".jpeg", ".png", ".gif", ".bmp"}
_AVATAR_MAGIC = {
    ".jpg": (b"\xff\xd8\xff",), ".jpeg": (b"\xff\xd8\xff",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".gif": (b"GIF87a", b"GIF89a"),
    ".bmp": (b"BM",),
}
_AVATAR_CT = {".jpg": "image/jpeg", ".gif": "image/gif", ".png": "image/png"}


def _avatar_dir() -> Path:
    d = Path(get_settings().AVATAR_UPLOAD_DIR)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _process_avatar(ext: str, data: bytes) -> tuple[bytes, str]:
    """按格式处理：jpg/bmp 裁剪成方形 N×N；gif 保留动画原样存储。

    返回 (文件内容, 保存扩展名)。
    """
    from PIL import Image, ImageOps

    size = get_settings().AVATAR_SIZE

    if ext == ".gif":
        # 保留动图：只校验像素尺寸，不做缩放（缩放会丢帧）
        with Image.open(io.BytesIO(data)) as im:
            if max(im.size) > size * 2:
                raise HTTPException(status_code=400,
                                    detail=f"GIF 头像尺寸过大，请控制在 {size * 2}px 以内")
        return data, ".gif"

    with Image.open(io.BytesIO(data)) as im:
        im = ImageOps.exif_transpose(im)
        im = im.convert("RGBA")
        # 居中裁成正方形，统一缩放到 N×N
        w, h = im.size
        side = min(w, h)
        im = im.crop(((w - side) // 2, (h - side) // 2,
                      (w - side) // 2 + side, (h - side) // 2 + side))
        im = im.resize((size, size), Image.LANCZOS)
        # 透明底铺白，避免存成 jpg 后变黑
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im, mask=im.split()[-1])
        buf = io.BytesIO()
        bg.save(buf, "JPEG", quality=88, optimize=True, progressive=True)
        return buf.getvalue(), ".jpg"


@router.post("/users/me/avatar", response_model=UserResponse)
async def upload_avatar(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """上传个人头像（jpg/png/gif/bmp，≤2MB）。非 GIF 自动居中裁剪为 200×200。"""
    s = get_settings()
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in _AVATAR_EXT:
        raise HTTPException(status_code=400, detail="仅支持 JPG / PNG / GIF / BMP 格式头像")

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="空文件")
    if len(data) > s.AVATAR_MAX_MB * 1024 * 1024:
        raise HTTPException(status_code=400, detail=f"头像不能超过 {s.AVATAR_MAX_MB}MB")
    if not any(data.startswith(m) for m in _AVATAR_MAGIC.get(ext, ())):
        raise HTTPException(status_code=400, detail="文件内容与格式不符")

    try:
        content, save_ext = _process_avatar(ext, data)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=400, detail="图片无法解析，请更换文件")

    fname = f"{uuid.uuid4().hex}{save_ext}"
    (_avatar_dir() / fname).write_bytes(content)

    old = current_user.avatar_url or ""
    current_user.avatar_url = f"/api/v1/avatars/{fname}"
    db.commit()
    db.refresh(current_user)

    # 清理旧的自定义头像文件（飞书外链不动）
    if old.startswith("/api/v1/avatars/"):
        (_avatar_dir() / os.path.basename(old)).unlink(missing_ok=True)

    return current_user


@router.get("/avatars/{filename}")
def get_avatar(filename: str):
    """头像文件（公开：论坛楼层需要直接展示）。"""
    if "/" in filename or "\\" in filename or ".." in filename:
        raise HTTPException(status_code=400, detail="非法文件名")
    path = _avatar_dir() / filename
    if not path.is_file():
        raise HTTPException(status_code=404, detail="头像不存在")
    ext = os.path.splitext(filename)[1].lower()
    return FileResponse(path, media_type=_AVATAR_CT.get(ext, "application/octet-stream"),
                        headers={"Cache-Control": "public, max-age=2592000, immutable"})


@router.get("/users/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)):
    """获取当前登录用户信息"""
    return current_user


@router.get("/users", response_model=List[UserResponse])
def list_users(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    role: Optional[UserRole] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """获取用户列表"""
    return UserService.get_list(db, skip=skip, limit=limit, role=role)


@router.patch("/users/{user_id}/role", response_model=UserResponse)
def update_user_role(
    user_id: int,
    payload: UserRoleUpdate,
    db: Session = Depends(get_db),
    current_admin: User = Depends(get_current_admin),
):
    """修改用户角色（仅管理员）"""
    user = UserService.update_role(db, user_id, payload.role)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user


@router.patch("/users/{user_id}/status", response_model=UserResponse)
def update_user_status(
    user_id: int,
    payload: UserStatusUpdate,
    db: Session = Depends(get_db),
    current_admin: User = Depends(get_current_admin),
):
    """审批用户准入状态（仅管理员）：pending/active/disabled。
    防自锁：管理员不能把自己改成非启用状态。"""
    if user_id == current_admin.id and payload.status != UserStatus.ACTIVE:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="不能禁用/挂起自己的账号")
    user = UserService.set_status(db, user_id, payload.status)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user


@router.put("/users/{user_id}", response_model=UserResponse)
def update_user(
    user_id: int,
    payload: UserUpdate,
    db: Session = Depends(get_db),
    current_admin: User = Depends(get_current_admin),
):
    """编辑用户资料与权限（仅管理员）：角色/职位/中英文名/部门"""
    user = UserService.update(db, user_id, payload)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user
