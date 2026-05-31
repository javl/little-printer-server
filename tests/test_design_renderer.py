"""Tests for server/coding/design_renderer.py."""
import base64
import io

import pytest
from PIL import Image

from server.coding.design_renderer import render_blocks, PRINT_WIDTH


def _tiny_png_b64() -> str:
    """Return a base64-encoded 4x4 red PNG data URL."""
    img = Image.new('RGBA', (4, 4), (255, 0, 0, 255))
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode()


class TestEmptyBlocks:
    def test_returns_image(self):
        result = render_blocks([])
        assert isinstance(result, Image.Image)

    def test_width_is_print_width(self):
        result = render_blocks([])
        assert result.size[0] == PRINT_WIDTH

    def test_minimum_height_one(self):
        result = render_blocks([])
        assert result.size[1] >= 1


class TestTextBlock:
    def _block(self, **kwargs):
        return {
            'type': 'text',
            'text': 'Hello world',
            'fontFamily': 'sans-serif',
            'fontSize': 24,
            'bold': False,
            'align': 'left',
            'layout': 'word',
            **kwargs,
        }

    def test_produces_image(self):
        result = render_blocks([self._block()])
        assert isinstance(result, Image.Image)

    def test_width_is_384(self):
        result = render_blocks([self._block()])
        assert result.size[0] == PRINT_WIDTH

    def test_has_nonzero_height(self):
        result = render_blocks([self._block()])
        assert result.size[1] > 0

    def test_empty_text_produces_minimal_image(self):
        result = render_blocks([self._block(text='   ')])
        assert result.size[1] == 1

    def test_bold(self):
        result = render_blocks([self._block(bold=True)])
        assert isinstance(result, Image.Image)

    def test_align_center(self):
        result = render_blocks([self._block(align='center')])
        assert isinstance(result, Image.Image)

    def test_align_right(self):
        result = render_blocks([self._block(align='right')])
        assert isinstance(result, Image.Image)

    def test_layout_single(self):
        result = render_blocks([self._block(layout='single')])
        assert isinstance(result, Image.Image)

    def test_layout_char(self):
        result = render_blocks([self._block(layout='char')])
        assert isinstance(result, Image.Image)

    def test_layout_fill(self):
        result = render_blocks([self._block(text='BIG', layout='fill')])
        assert isinstance(result, Image.Image)

    def test_layout_fill_word(self):
        result = render_blocks([self._block(text='ONE TWO THREE', layout='fill-word')])
        assert isinstance(result, Image.Image)

    def test_serif_font(self):
        result = render_blocks([self._block(fontFamily='serif')])
        assert isinstance(result, Image.Image)

    def test_monospace_font(self):
        result = render_blocks([self._block(fontFamily='monospace')])
        assert isinstance(result, Image.Image)

    def test_long_text_wraps(self):
        long_text = 'This is a long text that should wrap across multiple lines in the layout'
        single = render_blocks([self._block(text='Hi', layout='single')])
        wrapped = render_blocks([self._block(text=long_text, layout='word')])
        assert wrapped.size[1] >= single.size[1]

    def test_multiple_text_blocks_taller(self):
        one = render_blocks([self._block()])
        two = render_blocks([self._block(), self._block()])
        assert two.size[1] > one.size[1]


class TestBorderBlock:
    def _block(self, **kwargs):
        return {'type': 'border', 'thickness': 2, 'stroke': 'solid', **kwargs}

    def test_solid(self):
        result = render_blocks([self._block(stroke='solid')])
        assert isinstance(result, Image.Image)
        assert result.size[1] > 0

    def test_dashed(self):
        result = render_blocks([self._block(stroke='dashed')])
        assert isinstance(result, Image.Image)

    def test_dots(self):
        result = render_blocks([self._block(stroke='dots')])
        assert isinstance(result, Image.Image)

    def test_height_includes_padding(self):
        from server.coding.design_renderer import PAD
        result = render_blocks([self._block(thickness=4)])
        assert result.size[1] == 4 + PAD * 2

    def test_thick_border(self):
        result = render_blocks([self._block(thickness=10, stroke='solid')])
        assert isinstance(result, Image.Image)


class TestImageBlock:
    def _block(self, **kwargs):
        return {'type': 'image', 'imageSrc': _tiny_png_b64(), **kwargs}

    def test_produces_image(self):
        result = render_blocks([self._block()])
        assert isinstance(result, Image.Image)

    def test_width_is_384(self):
        result = render_blocks([self._block()])
        assert result.size[0] == PRINT_WIDTH

    def test_missing_src_skipped(self):
        result = render_blocks([{'type': 'image', 'imageSrc': ''}])
        assert result.size[1] == 1

    def test_invalid_data_url_skipped(self):
        result = render_blocks([{'type': 'image', 'imageSrc': 'data:image/png;base64,notvalidbase64!!!'}])
        assert result.size[1] == 1


class TestMixedBlocks:
    def test_text_then_border(self):
        blocks = [
            {'type': 'text', 'text': 'Hello', 'fontFamily': 'sans-serif', 'fontSize': 20, 'bold': False, 'align': 'left', 'layout': 'word'},
            {'type': 'border', 'thickness': 1, 'stroke': 'solid'},
        ]
        result = render_blocks(blocks)
        assert isinstance(result, Image.Image)
        assert result.size[1] > 0

    def test_unknown_block_type_ignored(self):
        result = render_blocks([{'type': 'unknown', 'data': 'ignored'}])
        assert result.size[1] == 1
