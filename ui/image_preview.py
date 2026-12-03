"""Safe offline thumbnails for captured raster images."""

from __future__ import annotations

from io import BytesIO


def make_thumbnail(data: bytes, *, max_size: tuple[int, int] = (720, 520)):
    """Return a bounded Pillow image or a short explanation when unavailable."""
    if data.lstrip().startswith(b"<svg") or b"<svg" in data[:256].lower():
        return None, "SVG 벡터 이미지의 미리보기는 지원하지 않습니다."
    try:
        from PIL import Image
    except ImportError:
        return None, "이미지 미리보기에는 선택 패키지 Pillow가 필요합니다."
    try:
        with Image.open(BytesIO(data)) as image:
            if image.width * image.height > 25_000_000:
                return None, "이미지 픽셀 수가 커서 미리보기를 생략했습니다."
            image.thumbnail(max_size)
            return image.convert("RGBA").copy(), None
    except (OSError, ValueError, Image.DecompressionBombError):
        return None, "이미지 데이터를 미리보기 형식으로 열 수 없습니다."
