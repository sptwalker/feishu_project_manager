"""缩略图生成：上传原图时顺带存一张小图。

时间线里图片最大只显示 220px（2x 屏也够 400px），却要下载平均 1.5MB、最大 8MB 的原图；
缩略图约 30-80KB，页面上只加载它，点开预览才加载原图。

命名约定：原图 `<uuid>.jpg` → 缩略图 `<uuid>_thumb.jpg`（同目录）。
**不改数据库结构**：ImageItem 仍只存原图 url，前端按约定推导缩略图地址；
缩略图缺失时（历史图片回填前）前端自动回落到原图，不会 404。

回填历史图片（容器内执行）：
    python -m backend.utils.images
自检：
    python -m backend.utils.images --check
"""
import os
import sys
from pathlib import Path

THUMB_MAX = 400        # 长边像素：前端最大显示 220px，2x 屏留余量
THUMB_QUALITY = 82
THUMB_SUFFIX = "_thumb"
_SUFFIXES = (".jpg", ".jpeg", ".png")


def thumb_name(filename: str) -> str:
    """由原图文件名推导缩略图文件名：a.jpg → a_thumb.jpg（总是 jpg，体积小）。"""
    return f"{os.path.splitext(filename)[0]}{THUMB_SUFFIX}.jpg"


def _fit(size: tuple[int, int], max_side: int) -> tuple[int, int]:
    """等比缩放到长边不超过 max_side；已足够小则保持原尺寸。"""
    w, h = size
    scale = min(1.0, max_side / max(w, h))
    return max(1, round(w * scale)), max(1, round(h * scale))


def make_thumb(src: Path) -> Path | None:
    """生成 src 的缩略图，返回路径；Pillow 未装或解码失败返回 None。

    上传流程**不因缩略图失败而失败**——原图才是用户要的东西，缩略图只是加速。
    """
    try:
        from PIL import Image, ImageOps
    except ImportError:
        return None
    dst = src.with_name(thumb_name(src.name))
    try:
        with Image.open(src) as im:
            im = ImageOps.exif_transpose(im)          # 手机照片的旋转信息
            if im.mode in ("RGBA", "LA", "P"):
                # 透明底转白底，否则 PNG 透明区域变黑
                im = im.convert("RGBA")
                bg = Image.new("RGB", im.size, (255, 255, 255))
                bg.paste(im, mask=im.split()[-1])
                im = bg
            else:
                im = im.convert("RGB")
            im = im.resize(_fit(im.size, THUMB_MAX), Image.LANCZOS)
            im.save(dst, "JPEG", quality=THUMB_QUALITY, optimize=True, progressive=True)
        return dst
    except Exception:
        # 损坏图 / 磁盘满等：不给用户添堵，前端回落原图
        return None


def backfill(upload_dir: Path) -> tuple[int, int]:
    """为目录下所有原图补生成缩略图，返回 (生成数, 跳过数)。已存在的不重做。"""
    made = skipped = 0
    for p in sorted(upload_dir.iterdir()):
        if not p.is_file() or p.suffix.lower() not in _SUFFIXES:
            continue
        if THUMB_SUFFIX in p.stem:               # 已是缩略图
            continue
        dst = p.with_name(thumb_name(p.name))
        if dst.exists():
            skipped += 1
            continue
        if make_thumb(p):
            made += 1
        else:
            skipped += 1
    return made, skipped


if __name__ == "__main__":
    from backend.core.config import get_settings

    d = Path(get_settings().UPLOAD_DIR)
    if "--check" in sys.argv:
        # 自检：缩放计算 + 真实生成一张（不依赖任何素材文件）
        assert _fit((1600, 900), 400) == (400, 225)
        assert _fit((300, 200), 400) == (300, 200)      # 已够小不放大
        assert _fit((1000, 4000), 400) == (100, 400)    # 竖图按长边
        assert thumb_name("abc.png") == "abc_thumb.jpg"
        from PIL import Image
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "t.png"
            Image.new("RGBA", (1600, 900), (255, 0, 0, 128)).save(src)
            out = make_thumb(src)
            assert out and out.exists(), "缩略图未生成"
            with Image.open(out) as im:
                assert max(im.size) == 400 and im.mode == "RGB", im.size
            assert out.stat().st_size < src.stat().st_size
        print("self-check OK")
    else:
        d.mkdir(parents=True, exist_ok=True)
        made, skipped = backfill(d)
        print(f"回填完成：生成 {made}，跳过 {skipped}（目录 {d}）")
