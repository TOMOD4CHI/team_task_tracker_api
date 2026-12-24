from io import BytesIO
from uuid import uuid4

from django.core.files.base import ContentFile
from PIL import Image, ImageOps
from rest_framework import serializers

FORMATS = ['PNG', 'JPEG', 'WEBP']
MAX_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 50_000_000  # a small file can decode to gigabytes
MAX_SIDE = 1024


class ProfilePictureField(serializers.ImageField):
    """Re-encodes uploads, so only the picture itself is ever stored.

    That drops scripts hidden in the file, metadata such as GPS coordinates, and
    the original file name.
    """

    default_error_messages = {
        'too_big': 'The picture must be 5 MB or smaller.',
        'too_many_pixels': 'The picture has too many pixels.',
        'invalid_image': 'Upload a valid PNG, JPEG or WebP image.',
    }

    def to_internal_value(self, data):
        # Skips ImageField's own check, which tries every format Pillow knows.
        file = super(serializers.ImageField, self).to_internal_value(data)
        if file.size > MAX_BYTES:
            self.fail('too_big')
        try:
            image = Image.open(file, formats=FORMATS)
            pixels = image.width * image.height
        except Exception:  # Pillow raises many kinds of error for broken files
            self.fail('invalid_image')
        if pixels > MAX_PIXELS:
            self.fail('too_many_pixels')
        try:
            image = ImageOps.exif_transpose(image)
            image = image.convert('RGBA' if image.has_transparency_data else 'RGB')
            image.thumbnail((MAX_SIDE, MAX_SIDE))
            image.info.clear()
            output = BytesIO()
            image.save(output, 'WEBP', exif=b'')
        except Exception:
            self.fail('invalid_image')
        return ContentFile(output.getvalue(), name=f'{uuid4().hex}.webp')
