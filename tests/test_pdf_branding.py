"""PDF logos are scaled down to their printed size before they are embedded."""
import io

from PIL import Image
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

from apps.core import pdf_branding


def _big_logo(tmp_path, size=(2400, 1600)):
    # noisy RGBA so it does not compress away: like a real photo-style logo
    im = Image.effect_noise(size, 80).convert('RGBA')
    path = tmp_path / 'logo.png'
    im.save(path)
    return str(path)


def _pdf_with_logo(path, draw):
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    draw(c, path)
    c.showPage()
    c.save()
    return buf.getvalue()


def test_big_logo_is_downscaled_on_the_canvas(tmp_path):
    path = _big_logo(tmp_path)
    pdf = _pdf_with_logo(path, lambda c, p: pdf_branding.draw_logo(c, p, 20, 700, 34 * mm, 16 * mm))
    assert len(pdf) < 200_000


def test_big_logo_is_downscaled_in_platypus_headers(tmp_path):
    from reportlab.platypus import SimpleDocTemplate
    path = _big_logo(tmp_path)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf)
    doc.build([pdf_branding.logo_image(path, 34 * mm, 16 * mm)])
    assert len(buf.getvalue()) < 200_000


def test_fit_keeps_aspect_and_draw_size(tmp_path):
    path = _big_logo(tmp_path, (1200, 600))
    reader, w, h = pdf_branding._fit(path, 40 * mm, 40 * mm)
    assert round(w / h, 2) == 2.0
    assert round(w, 1) == round(40 * mm, 1)
    px_w, _px_h = reader.getSize()
    assert px_w <= w / 72 * pdf_branding.LOGO_DPI + 1   # about 300 dpi at the printed size


def test_small_logo_is_not_upscaled(tmp_path):
    im = Image.new('RGBA', (40, 20), (200, 0, 0, 255))
    path = tmp_path / 'small.png'
    im.save(path)
    reader, w, _h = pdf_branding._fit(str(path), 40 * mm, 40 * mm)
    assert reader.getSize() == (40, 20)


def test_unreadable_logo_is_skipped(tmp_path):
    bad = tmp_path / 'bad.png'
    bad.write_bytes(b'not an image')
    assert pdf_branding._fit(str(bad), 10, 10) is None
    assert pdf_branding.logo_image(str(bad), 10, 10) is None
