from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from io import BytesIO
import math
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from typing import BinaryIO
from urllib.parse import urlsplit
from xml.etree import ElementTree

from PIL import Image, ImageOps, UnidentifiedImageError
from resvg_py import svg_to_bytes


TARGET_SIZE = 256
MAX_PIXELS = 16_000_000
RASTER_EXTENSIONS = {
    'PNG': '.png',
    'ICO': '.ico',
    'JPEG': '.jpg',
    'MPO': '.mpo',
    'WEBP': '.webp',
    'GIF': '.gif',
    'BMP': '.bmp',
    'TIFF': '.tiff',
    'PPM': '.ppm',
}
# Pillow's JPEG reader can return MPO, which has no independent reader.
RASTER_FORMATS = tuple(format_name for format_name in RASTER_EXTENSIONS if format_name != 'MPO')
PNM_EXTENSIONS = {b'P1': '.pbm', b'P2': '.pgm', b'P4': '.pbm', b'P5': '.pgm', b'Pf': '.pfm'}
SVG_NAMESPACE = 'http://www.w3.org/2000/svg'
SVG_TAG = f'{{{SVG_NAMESPACE}}}svg'
SVG_HREFS = ('href', '{http://www.w3.org/1999/xlink}href')
EMBEDDED_BITMAP = re.compile(r'^data:image/(?:png|jpeg|gif|webp);base64,', re.IGNORECASE)
LENGTH = re.compile(r'(\d+(?:\.\d*)?|\.\d+)(px|in|cm|mm|pt|pc|q)?', re.IGNORECASE)
CSS_UNITS = {'px': 1, 'in': 96, 'cm': 96 / 2.54, 'mm': 96 / 25.4, 'pt': 96 / 72, 'pc': 16, 'q': 96 / 101.6}


@dataclass(frozen=True)
class IconResult:
    image: Image.Image
    source: str
    source_size: tuple[int, int]
    is_vector: bool = False
    original_data: bytes = b''
    original_extension: str = ''

    @property
    def quality(self) -> int:
        return TARGET_SIZE if self.is_vector else min(self.source_size)

    def export_image(self, force_256: bool = False) -> Image.Image:
        if self.quality >= TARGET_SIZE or force_256:
            fitted = fit_image(self.image, TARGET_SIZE)
            if fitted.size == (TARGET_SIZE, TARGET_SIZE):
                return fitted
            canvas = Image.new('RGBA', (TARGET_SIZE, TARGET_SIZE))
            canvas.paste(fitted, ((TARGET_SIZE - fitted.width) // 2, (TARGET_SIZE - fitted.height) // 2))
            return canvas

        if max(self.source_size) > TARGET_SIZE:
            return fit_image(self.image, TARGET_SIZE)
        return self.image


def fit_image(image: Image.Image, edge: int) -> Image.Image:
    scale = edge / max(image.size)
    dimensions = tuple(max(1, round(length * scale)) for length in image.size)
    if image.size == dimensions:
        return image
    return image.resize(dimensions, Image.Resampling.LANCZOS)


def svg_length(value: str) -> float:
    match = LENGTH.fullmatch(value.strip())
    if match:
        number, units = match.groups()
        pixels = float(number) * CSS_UNITS[(units or 'px').lower()]
        if math.isfinite(pixels) and pixels > 0:
            return pixels
    return float(TARGET_SIZE)


def render_svg(data: bytes) -> bytes:
    original = ElementTree.fromstring(data)
    if original.tag == 'svg':
        original.set('xmlns', SVG_NAMESPACE)
    elif original.tag != SVG_TAG:
        raise ValueError('图片不是 SVG。')

    for element in original.iter():
        for attribute in SVG_HREFS:
            reference = element.get(attribute, '').strip()
            if reference and not reference.startswith('#') and not EMBEDDED_BITMAP.match(reference):
                del element.attrib[attribute]

    if not original.get('viewBox'):
        width = svg_length(original.get('width', ''))
        height = svg_length(original.get('height', ''))
        original.set('viewBox', f'0 0 {width} {height}')

    # A fixed outer viewport bounds the render even for source files with very tall viewboxes.
    size = str(TARGET_SIZE)
    original.attrib.update(width=size, height=size)
    viewport = ElementTree.Element(SVG_TAG, width=size, height=size)
    viewport.append(original)
    markup = ElementTree.tostring(viewport, encoding='unicode')
    return svg_to_bytes(svg_string=markup)


def decode_icon(data: bytes, source: str, url: str = '', content_type: str = '') -> IconResult:
    content_type = content_type.partition(';')[0].strip().lower()
    might_be_svg = (
        content_type == 'image/svg+xml'
        or urlsplit(url).path.lower().endswith('.svg')
        or b'<svg' in data[:4096].lower()
    )
    is_svg = False
    try:
        try:
            opened = Image.open(BytesIO(data), formats=RASTER_FORMATS)
        except UnidentifiedImageError:
            if not might_be_svg:
                raise
            opened = Image.open(BytesIO(render_svg(data)), formats=('PNG',))
            is_svg = True

        with opened as original:
            if original.width * original.height > MAX_PIXELS:
                raise ValueError('图标的原图尺寸过大。')
            image = ImageOps.exif_transpose(original).convert('RGBA')
            if is_svg:
                extension = '.svg'
            elif original.format == 'PPM':
                extension = PNM_EXTENSIONS.get(data[:2], '.ppm')
            else:
                extension = RASTER_EXTENSIONS[original.format]
    except (OSError, ValueError, SyntaxError, RecursionError, Image.DecompressionBombError) as error:
        raise ValueError('无法读取图标图片。') from error

    if not image.getbbox():
        raise ValueError('图标图片为空。')
    return IconResult(image, source, image.size, is_svg, data, extension)


@contextmanager
def _atomic_output(path: Path, *, overwrite: bool) -> Iterator[BinaryIO]:
    # On Windows rename fails if the destination exists, even if it appeared after a check.
    stream = NamedTemporaryFile(dir=path.parent, prefix='.qzz-ico-', suffix='.tmp', delete=False)
    temp_path = Path(stream.name)
    try:
        with stream:
            yield stream
        if overwrite:
            temp_path.replace(path)
        else:
            temp_path.rename(path)
    finally:
        temp_path.unlink(missing_ok=True)


def save_ico(image: Image.Image, path: Path, *, overwrite: bool = False) -> None:
    with _atomic_output(path, overwrite=overwrite) as stream:
        image.save(stream, format='ICO', sizes=[image.size])


def save_original(data: bytes, path: Path, *, overwrite: bool = False) -> None:
    with _atomic_output(path, overwrite=overwrite) as stream:
        stream.write(data)
