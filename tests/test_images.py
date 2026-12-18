from io import BytesIO
from unittest import TestCase

from PIL import Image

from images import decode_icon


class DecodeIconTests(TestCase):
    def test_renders_svg_after_raster_readers_decline(self):
        data = (
            b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
            b'<rect width="24" height="24" fill="red"/></svg>'
        )

        result = decode_icon(data, 'fixture')

        self.assertTrue(result.is_vector)
        self.assertEqual(result.image.size, (256, 256))
        self.assertEqual(result.original_extension, '.svg')
        self.assertEqual(result.original_data, data)

    def test_preserves_mpo_opened_by_jpeg_reader(self):
        buffer = BytesIO()
        first = Image.new('RGB', (16, 16), 'red')
        second = Image.new('RGB', (16, 16), 'blue')
        first.save(buffer, format='MPO', save_all=True, append_images=[second])
        data = buffer.getvalue()

        result = decode_icon(data, 'fixture')

        self.assertEqual(result.original_extension, '.mpo')
        self.assertEqual(result.original_data, data)
