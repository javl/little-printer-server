"""Backend renderer for design-tool JSON blocks.

Produces a 384 px-wide RGBA PIL Image from a list of block dicts using the
same constants and layout rules as the JS canvas renderer in design_tool.html.
Pass the result to image_encoding.png_pipeline() to get a 1-bit printable image.
"""
import base64
import datetime
import io
import logging
import math
import os
from typing import Any, Optional, Union

from PIL import Image, ImageDraw, ImageFont, features

logger = logging.getLogger(__name__)

# RTL text needs Pillow built with libraqm; only pass an explicit `direction`
# to PIL when it is available, otherwise fall back to default (LTR) rendering.
_HAS_RAQM = features.check('raqm')

PRINT_WIDTH = 384
PAD = 8
FILL_GAP = 8
MAX_HEIGHT = 10000

_FONT_DIRS = [
    "/usr/share/fonts/truetype/liberation",
    "/usr/share/fonts/liberation",
    "/usr/share/fonts/truetype/dejavu",
    "/usr/share/fonts/dejavu",
    "/usr/share/fonts/truetype",
    "/usr/share/fonts",
    "/System/Library/Fonts",
    os.path.expanduser("~/.fonts"),
]

_FONT_NAMES: dict[tuple[str, bool], list[str]] = {
    ("sans-serif", False): ["LiberationSans-Regular.ttf", "DejaVuSans.ttf", "Arial.ttf"],
    ("sans-serif", True):  ["LiberationSans-Bold.ttf", "DejaVuSans-Bold.ttf", "Arial Bold.ttf"],
    ("serif", False):      ["LiberationSerif-Regular.ttf", "DejaVuSerif.ttf", "TimesNewRoman.ttf"],
    ("serif", True):       ["LiberationSerif-Bold.ttf", "DejaVuSerif-Bold.ttf", "TimesNewRomanBold.ttf"],
    ("monospace", False):  ["LiberationMono-Regular.ttf", "DejaVuSansMono.ttf", "cour.ttf"],
    ("monospace", True):   ["LiberationMono-Bold.ttf", "DejaVuSansMono-Bold.ttf", "courbd.ttf"],
}

_BUNDLED_FONT_DIR = os.path.normpath(os.path.join(os.path.dirname(__file__), '..', 'fonts'))

_BUNDLED_FONTS: dict[tuple[str, bool], str] = {
    ('roboto',       False): 'Roboto-Regular.woff',
    ('roboto',       True):  'Roboto-Bold.woff',
    ('playfair',     False): 'PlayfairDisplay-Regular.woff',
    ('playfair',     True):  'PlayfairDisplay-Bold.woff',
    ('jetbrains',    False): 'JetBrainsMono-Regular.woff',
    ('jetbrains',    True):  'JetBrainsMono-Bold.woff',
    # RTL scripts: the Latin fonts above have no Arabic/Hebrew glyphs, and PIL
    # does no automatic font fallback, so an RTL block is rendered with these.
    ('__rtl_arabic__', False): 'NotoSansArabic-Regular.ttf',
    ('__rtl_arabic__', True):  'NotoSansArabic-Bold.ttf',
    ('__rtl_hebrew__', False): 'NotoSansHebrew-Regular.ttf',
    ('__rtl_hebrew__', True):  'NotoSansHebrew-Bold.ttf',
    # CJK scripts: the Latin fonts above have no Han/Kana glyphs, and PIL does no
    # automatic font fallback, so a CJK block renders as tofu boxes without these.
    ('__cjk_jp__', False): 'NotoSansJP-Regular.woff2',
    ('__cjk_jp__', True):  'NotoSansJP-Bold.woff2',
    ('__cjk_sc__', False): 'NotoSansSC-Regular.woff2',
    ('__cjk_sc__', True):  'NotoSansSC-Bold.woff2',
    ('__cjk_kr__', False): 'NotoSansKR-Regular.woff2',
    ('__cjk_kr__', True):  'NotoSansKR-Bold.woff2',
}


def _rtl_font_name(text: str) -> str:
    """Pick a bundled RTL font key by script (Hebrew if any Hebrew chars, else Arabic)."""
    for ch in text:
        if '֐' <= ch <= '׿' or 'יִ' <= ch <= 'ﭏ':
            return '__rtl_hebrew__'
    return '__rtl_arabic__'


_han_cover_cache: dict[tuple[str, str], bool] = {}


def _font_covers(font_name: str, ch: str) -> bool:
    """True if the bundled font renders a non-empty glyph for ch (ink present).

    Han ideographs always have ink, so an empty bbox means the codepoint is absent
    from the font. Used to disambiguate Japanese vs Chinese for kanji-only text: the
    JP and SC fonts each cover only their own simplified/traditional variants.
    """
    key = (font_name, ch)
    cached = _han_cover_cache.get(key)
    if cached is None:
        font = _get_font('sans-serif', 32, False, font_name=font_name)
        box = font.getbbox(ch)
        cached = (box[3] - box[1]) > 0
        _han_cover_cache[key] = cached
    return cached


def _cjk_font_name(text: str) -> Optional[str]:
    """Pick a bundled CJK font key when text needs one, else None.

    Korean (Hangul present) uses the KR font and Japanese (Hiragana/Katakana) uses
    the JP font. Han-only (kanji/hanzi) text carries no script signal, so pick the
    JP or SC font by whichever actually covers more of the ideographs (JP and SC
    cover only their own traditional/simplified variants), preferring JP on a tie.
    One font per block, so a block mixing Latin + CJK renders entirely in the CJK
    font (which also carries Latin glyphs).
    """
    han_chars: list[str] = []
    for ch in text:
        if ('가' <= ch <= '힣'          # Hangul Syllables
                or 'ᄀ' <= ch <= 'ᇿ'   # Hangul Jamo
                or 'ㄱ' <= ch <= 'ㆎ'   # Hangul Compatibility Jamo
                or 'ﾠ' <= ch <= 'ￜ'): # Halfwidth Hangul
            return '__cjk_kr__'
        if '぀' <= ch <= 'ヿ':          # Hiragana + Katakana
            return '__cjk_jp__'
        if ('一' <= ch <= '鿿'          # CJK Unified Ideographs
                or '㐀' <= ch <= '䶿'   # CJK Extension A
                or '豈' <= ch <= '﫿'   # CJK Compatibility Ideographs
                or 'ｦ' <= ch <= 'ﾝ'): # Halfwidth Katakana
            han_chars.append(ch)
    if not han_chars:
        return None
    jp = sum(_font_covers('__cjk_jp__', ch) for ch in han_chars)
    sc = sum(_font_covers('__cjk_sc__', ch) for ch in han_chars)
    return '__cjk_jp__' if jp >= sc else '__cjk_sc__'

_font_cache: dict[tuple[str, int, bool], Union[ImageFont.FreeTypeFont, ImageFont.ImageFont]] = {}
_warned_fallback = False


def _find_font_path(names: list[str]) -> Optional[str]:
    for name in names:
        for d in _FONT_DIRS:
            path = os.path.join(d, name)
            if os.path.exists(path):
                return path
    return None


def _get_bundled_font_path(font_name: str, bold: bool) -> Optional[str]:
    filename = _BUNDLED_FONTS.get((font_name, bold)) or _BUNDLED_FONTS.get((font_name, False))
    if not filename:
        return None
    path = os.path.join(_BUNDLED_FONT_DIR, filename)
    return path if os.path.exists(path) else None


def _get_font(family: str, size: int, bold: bool = False, font_name: Optional[str] = None) -> Union[ImageFont.FreeTypeFont, ImageFont.ImageFont]:
    global _warned_fallback
    key = (font_name or family, size, bold)
    if key in _font_cache:
        return _font_cache[key]

    path: Optional[str] = None
    if font_name:
        path = _get_bundled_font_path(font_name, bold)

    if not path:
        names = _FONT_NAMES.get((family, bold)) or _FONT_NAMES.get((family, False)) or []
        path = _find_font_path(names)

    font: Union[ImageFont.FreeTypeFont, ImageFont.ImageFont]
    if path:
        try:
            font = ImageFont.truetype(path, size)
            _font_cache[key] = font
            return font
        except Exception:
            pass

    if not _warned_fallback:
        logger.warning(
            "TrueType fonts not found (install fonts-liberation). "
            "Falling back to bitmap default — layout may differ from preview."
        )
        _warned_fallback = True

    try:
        font = ImageFont.load_default(size=size)
    except TypeError:
        font = ImageFont.load_default()
    _font_cache[key] = font
    return font


def _dir_kwargs(direction: Optional[str]) -> dict:
    """Only forward `direction` to PIL when raqm is present and RTL is wanted."""
    if direction == 'rtl' and _HAS_RAQM:
        return {'direction': 'rtl'}
    return {}


def _text_width(draw: ImageDraw.ImageDraw, text: str, font: Any, direction: Optional[str] = None) -> float:
    return draw.textlength(text, font=font, **_dir_kwargs(direction))


def _wrap_words(draw: ImageDraw.ImageDraw, text: str, font: Any, max_width: int, direction: Optional[str] = None) -> list[str]:
    lines: list[str] = []
    for raw in text.split('\n'):
        if not raw:
            lines.append('')
            continue
        words = raw.split(' ')
        line = ''
        for word in words:
            test = (line + ' ' + word) if line else word
            if line and _text_width(draw, test, font, direction) > max_width:
                lines.append(line)
                line = word
            else:
                line = test
        lines.append(line)
    return lines


def _wrap_chars(draw: ImageDraw.ImageDraw, text: str, font: Any, max_width: int, direction: Optional[str] = None) -> list[str]:
    lines: list[str] = []
    for raw in text.split('\n'):
        if not raw:
            lines.append('')
            continue
        line = ''
        for ch in raw:
            test = line + ch
            if line and _text_width(draw, test, font, direction) > max_width:
                lines.append(line)
                line = ch
            else:
                line = test
        if line:
            lines.append(line)
    return lines


def _fill_font_size(draw: ImageDraw.ImageDraw, text: str, family: str, bold: bool, max_width: int, font_name: Optional[str] = None, direction: Optional[str] = None) -> int:
    if not text.strip():
        return 24
    lo, hi = 1, 800
    while lo < hi - 1:
        mid = (lo + hi) // 2
        font = _get_font(family, mid, bold, font_name=font_name)
        if _text_width(draw, text, font, direction) <= max_width:
            lo = mid
        else:
            hi = mid
    return lo


def _block_height(draw: ImageDraw.ImageDraw, block: dict) -> int:
    btype = block.get('type')
    max_w = PRINT_WIDTH - PAD * 2

    if btype == 'text':
        text = block.get('text', '')
        if not text.strip():
            return 0
        family = block.get('fontFamily', 'sans-serif')
        font_name = block.get('fontName')
        size = max(1, int(block.get('fontSize', 24)))
        bold = bool(block.get('bold', False))
        layout = block.get('layout', 'word')
        direction = 'rtl' if block.get('rtl') else None
        if direction == 'rtl':
            font_name = _rtl_font_name(text)
        else:
            font_name = _cjk_font_name(text) or font_name
        line_h = size * 1.25

        if layout == 'single':
            return math.ceil(line_h + PAD * 2)
        if layout == 'char':
            font = _get_font(family, size, bold, font_name=font_name)
            lines = _wrap_chars(draw, text, font, max_w, direction)
            return math.ceil(len(lines) * line_h + PAD * 2)
        if layout == 'fill':
            fs = _fill_font_size(draw, text, family, bold, max_w, font_name=font_name, direction=direction)
            return fs + PAD * 2
        if layout == 'fill-word':
            words = text.strip().split()
            total = PAD * 2 - FILL_GAP
            for word in words:
                fs = _fill_font_size(draw, word, family, bold, max_w, font_name=font_name, direction=direction)
                total += fs + FILL_GAP
            return total
        # default: 'word'
        font = _get_font(family, size, bold, font_name=font_name)
        lines = _wrap_words(draw, text, font, max_w, direction)
        return math.ceil(len(lines) * line_h + PAD * 2)

    if btype == 'image':
        img = block.get('_image')
        if img is None:
            return 0
        iw, ih = img.size
        return round(ih * PRINT_WIDTH / iw) if iw else 0

    if btype == 'border':
        thickness = max(1, int(block.get('thickness', 1)))
        return thickness + PAD * 2

    if btype == 'whitespace':
        return max(1, int(block.get('height', 16)))

    return 0


def _decode_data_url(src: str) -> Optional[Image.Image]:
    try:
        if ',' not in src:
            return None
        _, data = src.split(',', 1)
        return Image.open(io.BytesIO(base64.b64decode(data))).convert('RGBA')
    except Exception as exc:
        logger.warning("Failed to decode image data URL: %s", exc)
        return None


def substitute_vars(blocks: list[dict], username: str = "", display_name: str = "", printername: str = "", recovery_code: str = "") -> list[dict]:
    """Replace certain variabel placeholders in text blocks:
    {user}: user's display name (confusingly enough),
    {printername}: name of the printer,
    {time}: current (server) time
    {recovery_code}: recovery code for the user (if any)
    """
    now = datetime.datetime.now().strftime("%H:%M")
    result = []
    for block in blocks:
        b = dict(block)
        if b.get("type") == "text" and "text" in b:
            b["text"] = (
                b["text"]
                .replace("{username}", username)
                .replace("{user}", display_name)
                .replace("{printername}", printername)
                .replace("{time}", now)
                .replace("{recovery_code}", recovery_code)
            )
        result.append(b)
    return result


def render_blocks(blocks: list[dict], username: str ="", display_name: str = "", printername: str = "", recovery_code: str = "") -> Image.Image:
    """Render design-tool JSON blocks to a 384 px-wide RGBA PIL Image."""
    blocks = substitute_vars(blocks, username=username, display_name=display_name, printername=printername, recovery_code=recovery_code)
    prepared: list[dict] = []
    for block in blocks:
        b = dict(block)
        if b.get('type') == 'image':
            src = b.get('imageSrc', '')
            b['_image'] = _decode_data_url(src) if src.startswith('data:') else None
        prepared.append(b)

    scratch = Image.new('RGBA', (PRINT_WIDTH, 1))
    scratch_draw = ImageDraw.Draw(scratch)
    heights = [_block_height(scratch_draw, b) for b in prepared]

    total_h = max(sum(heights), 1)
    total_h = min(total_h, MAX_HEIGHT)

    out = Image.new('RGBA', (PRINT_WIDTH, total_h), (255, 255, 255, 255))
    draw = ImageDraw.Draw(out)

    y = 0
    for block, h in zip(prepared, heights):
        if h <= 0:
            y += h
            continue

        btype = block.get('type')

        if btype == 'text':
            text = block.get('text', '')
            if not text.strip():
                y += h
                continue

            family = block.get('fontFamily', 'sans-serif')
            font_name = block.get('fontName')
            size = max(1, int(block.get('fontSize', 24)))
            bold = bool(block.get('bold', False))
            align = block.get('align', 'left')
            layout = block.get('layout', 'word')
            direction = 'rtl' if block.get('rtl') else None
            if direction == 'rtl':
                font_name = _rtl_font_name(text)
            else:
                font_name = _cjk_font_name(text) or font_name
            dkw = _dir_kwargs(direction)
            max_w = PRINT_WIDTH - PAD * 2
            line_h = size * 1.25
            font = _get_font(family, size, bold, font_name=font_name)

            if align == 'center':
                tx, anchor = PRINT_WIDTH // 2, 'mt'
            elif align == 'right':
                tx, anchor = PRINT_WIDTH - PAD, 'rt'
            else:
                tx, anchor = PAD, 'lt'

            def _draw_lines(lines: list[str], fnt: Any, ty: int = y) -> None:
                for i, line in enumerate(lines):
                    draw.text((tx, ty + PAD + i * line_h), line, fill=(0, 0, 0, 255), font=fnt, anchor=anchor, **dkw)

            if layout == 'single':
                draw.text((tx, y + PAD), text, fill=(0, 0, 0, 255), font=font, anchor=anchor, **dkw)
            elif layout == 'char':
                _draw_lines(_wrap_chars(draw, text, font, max_w, direction), font)
            elif layout == 'fill':
                fs = _fill_font_size(draw, text, family, bold, max_w, font_name=font_name, direction=direction)
                draw.text((tx, y + PAD), text, fill=(0, 0, 0, 255), font=_get_font(family, fs, bold, font_name=font_name), anchor=anchor, **dkw)
            elif layout == 'fill-word':
                # RTL: hang words from the right edge instead of the left.
                wx, wanchor = (PRINT_WIDTH - PAD, 'rt') if direction == 'rtl' else (PAD, 'lt')
                wy = float(y + PAD)
                for word in text.strip().split():
                    fs = _fill_font_size(draw, word, family, bold, max_w, font_name=font_name, direction=direction)
                    draw.text((wx, wy), word, fill=(0, 0, 0, 255), font=_get_font(family, fs, bold, font_name=font_name), anchor=wanchor, **dkw)
                    wy += fs + FILL_GAP
            else:  # 'word' (default)
                _draw_lines(_wrap_words(draw, text, font, max_w, direction), font)

        elif btype == 'image':
            img = block.get('_image')
            if img:
                iw, ih = img.size
                new_h = round(ih * PRINT_WIDTH / iw)
                img_scaled = img.resize((PRINT_WIDTH, new_h), Image.LANCZOS)
                bg = Image.new('RGBA', img_scaled.size, (255, 255, 255, 255))
                bg.paste(img_scaled, mask=img_scaled.split()[3])
                paste_h = min(new_h, h, total_h - y)
                if paste_h > 0:
                    out.paste(bg.crop((0, 0, PRINT_WIDTH, paste_h)), (0, y))

        elif btype == 'border':
            thickness = max(1, int(block.get('thickness', 1)))
            stroke = block.get('stroke', 'solid')
            center_y = y + h // 2
            line_len = float(PRINT_WIDTH - PAD * 2)
            x0, x1 = PAD, PRINT_WIDTH - PAD
            half_t = thickness // 2
            r0 = center_y - half_t
            r1 = r0 + thickness - 1

            if stroke == 'solid':
                draw.rectangle([x0, r0, x1, r1], fill=(0, 0, 0, 255))
            elif stroke == 'dashed':
                dash = float(thickness * 4)
                n = max(2, round((line_len + thickness * 2) / (dash + thickness * 2)))
                gap = (line_len - n * dash) / (n - 1) if n > 1 else 0.0
                cx = float(x0)
                for _ in range(n):
                    ex = min(cx + dash, float(x1))
                    draw.rectangle([round(cx), r0, round(ex), r1], fill=(0, 0, 0, 255))
                    cx += dash + gap
            elif stroke == 'dots':
                n = max(2, round(line_len / (thickness * 2.5)) + 1)
                gap = line_len / (n - 1) if n > 1 else 0.0
                r = thickness / 2.0
                for i in range(n):
                    cx = x0 + i * gap
                    draw.ellipse([cx - r, center_y - r, cx + r, center_y + r], fill=(0, 0, 0, 255))

        y += h

    return out
