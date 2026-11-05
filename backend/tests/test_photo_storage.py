import importlib
from io import BytesIO
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from PIL import Image


def image_bytes(kind="JPEG", size=(120, 80), orientation=None):
    image = Image.new("RGB", size, "green")
    data = BytesIO()
    exif = Image.Exif()
    if orientation:
        exif[274] = orientation
        exif[270] = "private camera metadata"
    image.save(data, format=kind, exif=exif)
    return data.getvalue()


class PhotoStorageTest(unittest.TestCase):
    def storage(self):
        try:
            return importlib.import_module("app.photo_storage")
        except ImportError:
            self.fail("Photo validation is not implemented")

    def test_orientation_and_metadata_are_normalized(self):
        result = self.storage().prepare_photo(image_bytes(orientation=6))
        self.assertEqual((result.width, result.height), (80, 120))
        for raw in (result.full, result.thumbnail):
            with Image.open(BytesIO(raw)) as image:
                self.assertEqual(image.format, "JPEG")
                self.assertFalse(image.getexif())

    def test_fake_or_animated_images_are_rejected(self):
        prepare = self.storage().prepare_photo
        for raw in (b"not an image", image_bytes("GIF")):
            with self.assertRaises(HTTPException) as caught:
                prepare(raw)
            self.assertEqual(caught.exception.status_code, 422)

    def test_upload_size_and_decoded_dimensions_are_bounded(self):
        storage = self.storage()
        with patch.object(storage, "MAX_UPLOAD_BYTES", 8):
            with self.assertRaises(HTTPException) as caught:
                storage.prepare_photo(b"x" * 9)
            self.assertEqual(caught.exception.status_code, 413)
        with patch.object(storage, "MAX_PIXELS", 100):
            with self.assertRaises(HTTPException) as caught:
                storage.prepare_photo(image_bytes())
            self.assertEqual(caught.exception.status_code, 413)
