"""Nghiệp vụ xử lý ảnh: đổi định dạng (Pillow) và xoá nền (rembg)."""
from functools import lru_cache
from io import BytesIO

import rembg
from PIL import Image, ImageOps

from schemas.image import FileResultDto


# ======================= Đọc ảnh an toàn =======================

# Giới hạn số pixel (~40MP, vd 8000x5000) để chặn ảnh "decompression bomb":
# file nhỏ nhưng giải nén ra hàng GB RAM.
MAX_PIXELS = 40_000_000


def _open_image(img_bytes: bytes) -> Image.Image:
    """
    Mở ảnh, kiểm tra kích thước rồi xoay theo EXIF orientation.

    Ảnh chụp điện thoại thường lưu "xoay 90°" trong EXIF thay vì xoay pixel;
    khi lưu lại EXIF bị bỏ nên phải xoay trước, nếu không ảnh dọc sẽ thành ngang.

    Raises:
        ValueError: không phải ảnh, ảnh hỏng hoặc quá lớn.
    """
    try:
        im = Image.open(BytesIO(img_bytes))
    except Image.DecompressionBombError:
        raise ValueError(f"Image too large (max {MAX_PIXELS:,} pixels)")
    except Exception:
        raise ValueError("Invalid or unsupported image file")

    if im.width * im.height > MAX_PIXELS:
        raise ValueError(
            f"Image too large: {im.width}x{im.height} (max {MAX_PIXELS:,} pixels)"
        )

    try:
        # exif_transpose giải mã toàn bộ ảnh -> lỗi file cụt/hỏng lộ ra ở đây
        return ImageOps.exif_transpose(im)
    except (OSError, SyntaxError, ValueError):
        raise ValueError("Corrupted or truncated image file")


def _has_alpha(im: Image.Image) -> bool:
    return im.mode in ("RGBA", "LA", "PA") or (
        im.mode == "P" and "transparency" in im.info
    )


def _flatten(im: Image.Image, background: tuple[int, int, int] = (255, 255, 255)) -> Image.Image:
    """Bỏ kênh alpha bằng cách đặt ảnh lên nền màu (mặc định trắng)."""
    if not _has_alpha(im):
        return im.convert("RGB")
    rgba = im.convert("RGBA")
    canvas = Image.new("RGB", rgba.size, background)
    canvas.paste(rgba, mask=rgba.getchannel("A"))
    return canvas


# ======================= Convert format =======================

EXT_META = {
    "jpg": ("JPEG", "image/jpeg"),
    "jpeg": ("JPEG", "image/jpeg"),
    "png": ("PNG", "image/png"),
    "webp": ("WEBP", "image/webp"),
    "bmp": ("BMP", "image/bmp"),
    "tiff": ("TIFF", "image/tiff"),
}

# Định dạng không giữ được trong suốt (hoặc viewer hỗ trợ kém) -> làm phẳng trên nền trắng
NO_ALPHA_FORMATS = {"JPEG", "BMP"}


def _prepare_mode(im: Image.Image, pil_format: str) -> Image.Image:
    """Đưa ảnh về mode mà định dạng đích ghi được (CMYK, I;16, P... -> RGB/RGBA)."""
    if pil_format in NO_ALPHA_FORMATS:
        return _flatten(im)
    if im.mode in ("RGB", "RGBA", "L"):
        return im
    return im.convert("RGBA" if _has_alpha(im) else "RGB")


def convert_img(
    img_bytes: bytes, ext: str, filename: str = "image", quality: int = 90
) -> FileResultDto:
    """
    Đổi ảnh sang định dạng khác.

    Args:
        img_bytes (bytes): dữ liệu ảnh gốc
        ext (str): định dạng đích (jpg, jpeg, png, webp, bmp, tiff)
        filename (str): tên gốc của ảnh (không bắt buộc)
        quality (int): chất lượng cho JPEG/WEBP (1–100)

    Returns:
        FileResultDto: buffer, content_type, filename

    Raises:
        ValueError: định dạng đích sai hoặc ảnh không hợp lệ.
    """
    ext = ext.lower().strip()
    if ext not in EXT_META:
        raise ValueError(
            f"Unsupported extension: {ext}. Allowed: {list(EXT_META.keys())}"
        )

    pil_format, content_type = EXT_META[ext]
    im = _prepare_mode(_open_image(img_bytes), pil_format)

    save_kwargs: dict = {"format": pil_format}
    if pil_format in {"JPEG", "WEBP"}:
        q = max(1, min(100, int(quality)))
        save_kwargs.update({"quality": q, "optimize": True})
        if pil_format == "WEBP":
            save_kwargs.update({"method": 6})

    buf = BytesIO()
    try:
        im.save(buf, **save_kwargs)
    except (OSError, ValueError) as e:
        raise ValueError(f"Cannot save image as {ext}: {e}")
    buf.seek(0)

    out_ext = "jpg" if ext == "jpeg" else ext
    return FileResultDto(buf, content_type, f"{_stem(filename)}.{out_ext}")


def _stem(filename: str | None) -> str:
    """Tên file bỏ đuôi; rỗng -> "image"."""
    return (filename or "").rsplit(".", 1)[0] or "image"


# ======================= Remove background =======================

# Model mặc định: u2net (chất lượng tốt cho ảnh/người nói chung).
# Có thể đổi sang: "u2netp" (nhẹ hơn), "isnet-general-use", "birefnet-portrait"...
DEFAULT_MODEL = "u2net"


@lru_cache(maxsize=4)
def _get_session(model_name: str) -> rembg.sessions.BaseSession:
    """Tạo & cache session theo model để không phải load lại mỗi request."""
    return rembg.new_session(model_name)


def remove_bg(
    img_bytes: bytes,
    filename: str = "image",
    model: str = DEFAULT_MODEL,
    alpha_matting: bool = False,
    crop: bool = False,
) -> FileResultDto:
    """
    Xoá nền của ảnh, trả về ảnh PNG có nền trong suốt.

    Hàm chạy đồng bộ và tốn CPU (vài giây/ảnh) — tầng API phải gọi qua threadpool.

    Args:
        img_bytes (bytes): dữ liệu ảnh gốc
        filename (str): tên gốc của ảnh (không bắt buộc)
        model (str): tên model rembg (u2net, u2netp, isnet-general-use, ...)
        alpha_matting (bool): bật alpha matting cho viền mượt hơn (chậm hơn)
        crop (bool): cắt sát chủ thể — bỏ phần trong suốt thừa quanh 4 cạnh

    Returns:
        FileResultDto: buffer, content_type, filename

    Raises:
        ValueError: ảnh không hợp lệ.
    """
    src = _open_image(img_bytes)
    session = _get_session(model)

    # rembg.remove nhận PIL.Image và trả về PIL.Image (RGBA) khi input là PIL.
    out = rembg.remove(
        src,
        session=session,
        alpha_matting=alpha_matting,
        # các tham số alpha matting mặc định hợp lý; chỉ tác dụng khi bật
        alpha_matting_foreground_threshold=240,
        alpha_matting_background_threshold=10,
        alpha_matting_erode_size=10,
    )

    out = out.convert("RGBA")  # đảm bảo có kênh alpha (nền trong suốt)

    if crop:
        # Bounding box của vùng không trong suốt (alpha > 0) rồi cắt sát chủ thể.
        bbox = out.getchannel("A").getbbox()
        if bbox:
            out = out.crop(bbox)

    buf = BytesIO()
    out.save(buf, format="PNG")  # PNG để giữ nền trong suốt
    buf.seek(0)

    return FileResultDto(buf, "image/png", f"{_stem(filename)}_nobg.png")
