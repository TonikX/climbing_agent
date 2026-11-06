"""Private S3 objects and bounded, metadata-free image normalization."""
from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO
import warnings

import boto3
from botocore.config import Config
from fastapi import HTTPException
from PIL import Image, ImageOps, UnidentifiedImageError

from app.config import get_settings

MAX_UPLOAD_BYTES = 12 * 1024 * 1024
MAX_PIXELS = 40_000_000
MAX_PHOTOS = 20
MAX_USER_BYTES = 1024 ** 3
PREFIX = "training-media/"


@dataclass
class PreparedPhoto:
    full: bytes
    thumbnail: bytes
    width: int
    height: int


def prepare_photo(raw: bytes) -> PreparedPhoto:
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Фотография больше 12 МБ")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(raw)) as source:
                if source.format not in ("JPEG", "PNG", "WEBP") or getattr(source, "is_animated", False):
                    raise HTTPException(422, "Нужна фотография JPEG, PNG или WebP")
                if source.width * source.height > MAX_PIXELS:
                    raise HTTPException(413, "Фотография больше 40 мегапикселей")
                source.load()
                oriented = ImageOps.exif_transpose(source).convert("RGBA")
                clean = Image.new("RGB", oriented.size, "white")
                clean.paste(oriented, mask=oriented.getchannel("A"))
                clean.thumbnail((4096, 4096), Image.Resampling.LANCZOS)
                full = BytesIO()
                clean.save(full, "JPEG", quality=88)
                width, height = clean.size
                clean.thumbnail((480, 480), Image.Resampling.LANCZOS)
                thumb = BytesIO()
                clean.save(thumb, "JPEG", quality=80)
                return PreparedPhoto(full.getvalue(), thumb.getvalue(), width, height)
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise HTTPException(413, "Слишком большое изображение") from None
    except (UnidentifiedImageError, OSError, ValueError):
        raise HTTPException(422, "Не удалось прочитать фотографию") from None


def telegram_photo(raw: bytes) -> bytes:
    with Image.open(BytesIO(raw)) as source:
        image = source.convert("RGB")
    image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
    width, height = image.size
    size = (max(width, (height + 19) // 20), max(height, (width + 19) // 20))
    if size != image.size:
        canvas = Image.new("RGB", size, "white")
        canvas.paste(image, ((size[0] - width) // 2, (size[1] - height) // 2))
        image = canvas
    out = BytesIO()
    image.save(out, "JPEG", quality=85)
    return out.getvalue()


class S3Store:
    def __init__(self, cfg):
        if not cfg.s3_enabled or not all((cfg.s3_endpoint_url.startswith("https://"), cfg.s3_bucket,
                cfg.s3_access_key_id.get_secret_value(), cfg.s3_secret_access_key.get_secret_value())):
            raise HTTPException(503, "Хранилище фотографий пока не настроено")
        self.bucket = cfg.s3_bucket
        self.client = boto3.client("s3", endpoint_url=cfg.s3_endpoint_url, region_name=cfg.s3_region,
            aws_access_key_id=cfg.s3_access_key_id.get_secret_value(),
            aws_secret_access_key=cfg.s3_secret_access_key.get_secret_value(),
            config=Config(signature_version="s3v4", connect_timeout=5, read_timeout=15,
                          request_checksum_calculation="when_required", response_checksum_validation="when_required",
                          retries={"total_max_attempts": 2}, s3={"addressing_style": "path"}))

    def put(self, key, data):
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType="image/jpeg")

    def get(self, key):
        response = self.client.get_object(Bucket=self.bucket, Key=key)
        with response["Body"] as body:
            return body.read()

    def delete(self, keys):
        if keys:
            result = self.client.delete_objects(Bucket=self.bucket, Delete={"Objects": [{"Key": k} for k in keys]})
            if result.get("Errors"):
                raise RuntimeError("Object deletion failed")


@lru_cache
def get_store():
    return S3Store(get_settings())
