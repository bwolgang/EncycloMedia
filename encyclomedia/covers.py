"""
Cover images uploaded from your computer or phone.

Uploaded files are checked to be real images (by their content, not their name),
turned upright using the photo's EXIF orientation, shrunk to a sensible size,
and saved in a folder next to the catalog database:

    ~/.encyclomedia.db  ->  ~/.encyclomedia_covers/
    demo.db             ->  demo_covers/

An item's cover_url is then "/covers/<file name>", which the web app serves.
Resizing needs Pillow (pip install pillow); without it, images are stored as-is.
"""
from __future__ import annotations

import io
import re
from pathlib import Path

URL_PREFIX = "/covers/"
MAX_UPLOAD_BYTES = 20 * 1024 * 1024        # reject anything bigger than 20 MB
MAX_SIZE = (1200, 1800)                    # longest edges after resizing (px)
_SAFE_NAME = re.compile(r"^[A-Za-z0-9_-]+\.(jpg|png|gif|webp)$")


class CoverError(ValueError):
    """The upload isn't a usable image."""


class NotAPicture(CoverError):
    """A dropped link that leads to something other than a picture (a web page, say)."""


def covers_dir_for(db_path) -> Path | None:
    """Folder that holds a database's uploaded covers (None for in-memory databases)."""
    if not db_path or str(db_path) == ":memory:":
        return None
    db = Path(db_path).expanduser()
    return db.with_name(f"{db.stem}_covers")


def detect_type(data: bytes) -> str | None:
    """Image type from the file's first bytes: jpg, png, gif, webp, or None."""
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def prepare(data: bytes) -> tuple[bytes, str]:
    """Validate an upload and return (image bytes to store, file extension)."""
    if not data:
        raise CoverError("The file was empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise CoverError(f"Images must be under {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
    kind = detect_type(data)
    if kind is None:
        raise CoverError("That file isn't a supported image. Use JPG, PNG, WebP or GIF.")
    if kind == "gif":
        return data, kind  # keep animation intact

    try:
        from PIL import Image, ImageOps
    except ImportError:
        return data, kind  # Pillow not installed: store the original

    try:
        with Image.open(io.BytesIO(data)) as opened:
            img = ImageOps.exif_transpose(opened)  # phone photos: rotate to how they were taken
            img.thumbnail(MAX_SIZE)
            out = io.BytesIO()
            if img.mode in ("RGBA", "LA", "P") and kind in ("png", "webp"):
                img.save(out, "PNG", optimize=True)
                return out.getvalue(), "png"
            img.convert("RGB").save(out, "JPEG", quality=88, optimize=True)
            return out.getvalue(), "jpg"
    except Exception as e:  # corrupt or truncated file
        raise CoverError("That image couldn't be read; it may be damaged.") from e


def download(url: str, timeout=15) -> bytes:
    """Fetch a picture from the web (one dragged from a web page), so it can be kept as an uploaded
    cover rather than a link that may stop working. Raises CoverError if that isn't possible."""
    import urllib.error
    import urllib.request

    from . import metadata
    if not re.match(r"https?://", str(url or ""), re.I):
        raise NotAPicture("that isn't a link to a picture on the web")
    host = re.sub(r"^https?://([^/:?#]+).*$", r"\1", url, flags=re.I)
    request = urllib.request.Request(url, headers={"User-Agent": metadata.USER_AGENT, "Accept": "image/*"})
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=metadata.ssl_context()) as response:
            data = response.read(MAX_UPLOAD_BYTES + 1)
    except urllib.error.HTTPError as e:
        raise CoverError(f"{host} wouldn't share it: HTTP {e.code}") from e
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise CoverError(f"couldn't reach {host}") from e
    if len(data) > MAX_UPLOAD_BYTES:
        raise CoverError(f"Images must be under {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
    if detect_type(data) is None:
        raise NotAPicture(f"what {host} sent back isn't a JPG, PNG, WebP or GIF picture")
    return data


def filename_from_url(url) -> str | None:
    """'/covers/12-ab34.jpg' -> '12-ab34.jpg' for uploaded covers, else None."""
    if isinstance(url, str) and url.startswith(URL_PREFIX):
        name = url[len(URL_PREFIX):]
        if _SAFE_NAME.match(name):
            return name
    return None
