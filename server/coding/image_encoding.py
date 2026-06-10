from PIL import Image
from itertools import groupby
import struct
import io
import warnings

# Guard against decompression bombs: a small compressed file can decode to a huge
# bitmap. Prints are tiny (384 px wide), so cap well below PIL's default. Promote the
# warning to an error so anything over the cap raises instead of slipping through.
Image.MAX_IMAGE_PIXELS = 50_000_000  # ~50 MP
warnings.simplefilter("error", Image.DecompressionBombWarning)

WHITE = '\xff'
BLACK = '\x00'
THRESHOLD = 127
TRANSLATE = [(1536, 255), (1152, 254), (768, 253), (384, 252), (251, 251)]


def pixel_to_bw(p):
    if p == (0, 0, 0, 0):
        return WHITE
    if p[0] > THRESHOLD or p[1] > THRESHOLD or p[2] > THRESHOLD:
        return WHITE
    return BLACK


def _ilen(i):
    return sum(1 for _ in i)


def rle(lengths):
    for length in lengths:
        if length <= 251:
            yield length
        else:
            remainder = length
            done_first = False
            while remainder > 251:
                chunk, code = next(t for t in TRANSLATE if remainder >= t[0])
                remainder -= chunk
                if done_first:
                    yield 0
                else:
                    done_first = True
                yield code
            if remainder > 0:
                yield 0
                yield remainder


def resize_384(im):
    """ Resize the image to exactly 384 pixels wide, maintaining aspect ratio.

    Scale both up and down: if a narrower image is left unscaled, the later crop
    pads it to 384 on the right edge only, giving an uneven right margin.
    """
    w, h = im.size
    if w != 384:
        new_h = int(h * (384 / w))
        im = im.resize((384, new_h), resample=Image.LANCZOS)
    return im

def crop(im):
    """ Crop the image to be at most 384 pixels wide and 10000 pixels tall (multiple of 8) """
    w, h = im.size
    return im.crop((0, 0, 384, min(h, 10000)))



def convert_to_1bit(im, dither=True, threshold=128):
    if not dither:
        # Hard threshold: pixels darker than `threshold` become black.
        return im.convert('L').point(lambda p: 255 if p >= threshold else 0).convert('1')
    if threshold != 128:
        # PIL's Floyd-Steinberg uses a fixed 128 midpoint, so bias the
        # luminance to shift the effective cutoff before dithering.
        shift = 128 - threshold
        im = im.convert('L').point(lambda p: max(0, min(255, p + shift)))
    return im.convert('1', dither=Image.Dither.FLOYDSTEINBERG)


def rle_from_bw(bw_image):
    """
    :param bw_image: A mode "1" PIL image.
    :returns: (pixel_count, RLE-encoded bytes)
    """
    bw_image = bw_image.transpose(Image.ROTATE_180)
    pixels = list(bw_image.getdata())

    grouped = groupby(pixels)
    groups = [(k, _ilen(g)) for k, g in grouped]

    # getdata() on a mode "1" image yields ints (0/255), not WHITE/BLACK strs,
    # so compare against 0. Decoder assumes the first run is white; if the image
    # starts black, prepend a zero-length white run or the whole image inverts.
    if groups[0][0] == 0:
        groups.insert(0, (WHITE, 0))

    lengths = [g[1] for g in groups]
    x = bytearray(rle(lengths))
    compressed_data = struct.pack(f"<{len(x)}B", *x)

    output = struct.pack("<BL", 0x01, len(compressed_data)) + compressed_data
    return len(pixels), output


def pad_print_end(bw_image, rows):
    """Append `rows` blank (white) rows that are fed out of the printer last.

    rle_from_bw rotates the image 180 degrees, so the top rows of the PIL image
    print last. Padding the top therefore advances the paper *after* the
    content, pushing the receipt further out of the slot.

    :param bw_image: A mode "1" PIL image.
    :param rows: Number of blank rows to add (clamped to >= 0).
    """
    rows = max(0, int(rows))
    if rows == 0:
        return bw_image
    w, h = bw_image.size
    padded = Image.new("1", (w, h + rows), 255)  # white (mode "1" getdata yields 0/255)
    padded.paste(bw_image, (0, rows))
    return padded


def png_pipeline(png_data, dither=True, threshold=128) -> Image.Image:
    """Convert PNG bytes, file-like, or PIL Image to a cropped 1-bit PIL image."""
    if isinstance(png_data, Image.Image):
        image = png_data.convert("RGBA")
    else:
        if isinstance(png_data, (bytes, bytearray)):
            png_data = io.BytesIO(png_data)
        image = Image.open(png_data).convert("RGBA")
    image = resize_384(image)
    image = crop(image)
    # Composite onto a white background so transparent areas become white
    # rather than black when converting to 1-bit.
    bg = Image.new("RGBA", image.size, (255, 255, 255, 255))
    bg.paste(image, mask=image.split()[3])
    return convert_to_1bit(bg, dither=dither, threshold=threshold)
