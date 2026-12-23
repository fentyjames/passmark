"""One look for every generated PDF: fonts, colours, tables, headers and footers.

ReportLab's built-in Helvetica only has Western European letters, so ₦, Krio
letters (ɔ ɛ ŋ) and subscripts (H₂O) printed as black boxes. DejaVu Sans
Condensed (apps/core/fonts, free licence) has them and the maths signs exam
questions use; only the characters a PDF uses are embedded.

* Reports (tables over several pages): ``report_header``, ``section``,
  ``stat_grid``, ``data_table`` and ``build_report``.
* One-page documents (receipts, invoices): ``letterhead``, ``title_row``,
  ``meta_boxes``, ``detail_rows``, ``total_box`` and ``fit_text``.

Text from people or the database goes through ``para`` (which escapes it),
never straight into a ``Paragraph``.
"""
import html
import io
import os

from django.utils import timezone
from django.utils.translation import gettext as _
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    BaseDocTemplate, CondPageBreak, Frame, HRFlowable, PageTemplate, Paragraph, Spacer, Table, TableStyle,
)

from .pdf_branding import draw_logo, institution_logo_path, logo_header, passmark_logo_path

FONT, FONT_BOLD, FONT_ITALIC, FONT_BOLD_ITALIC = 'PMSans', 'PMSans-Bold', 'PMSans-Italic', 'PMSans-BoldItalic'
_FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fonts')
for _name, _file in ((FONT, 'DejaVuSansCondensed.ttf'), (FONT_BOLD, 'DejaVuSansCondensed-Bold.ttf'),
                     (FONT_ITALIC, 'DejaVuSansCondensed-Oblique.ttf'),
                     (FONT_BOLD_ITALIC, 'DejaVuSansCondensed-BoldOblique.ttf')):
    pdfmetrics.registerFont(TTFont(_name, os.path.join(_FONT_DIR, _file)))
pdfmetrics.registerFontFamily(FONT, normal=FONT, bold=FONT_BOLD, italic=FONT_ITALIC, boldItalic=FONT_BOLD_ITALIC)

INK = colors.HexColor('#0f172a')
TEXT = colors.HexColor('#334155')
MUTED = colors.HexColor('#64748b')
LINE = colors.HexColor('#e2e8f0')
BORDER = colors.HexColor('#cbd5e1')
ZEBRA = colors.HexColor('#f8fafc')
HEADER_BG = colors.HexColor('#eef2f7')
TOTAL_BG = colors.HexColor('#e2e8f0')
BRAND = colors.HexColor('#1d4ed8')
OK, OK_BG = colors.HexColor('#15803d'), colors.HexColor('#dcfce7')
WARN, WARN_BG = colors.HexColor('#b45309'), colors.HexColor('#fef3c7')
BAD, BAD_BG = colors.HexColor('#b91c1c'), colors.HexColor('#fee2e2')

BASE = ParagraphStyle('pm_base', fontName=FONT, fontSize=8.5, leading=11.5, textColor=INK)
BOLD = ParagraphStyle('pm_bold', parent=BASE, fontName=FONT_BOLD)
SMALL = ParagraphStyle('pm_small', parent=BASE, fontSize=7.5, leading=10.5, textColor=MUTED)
HEAD = ParagraphStyle('pm_head', parent=BOLD, fontSize=8, leading=10.5, textColor=TEXT)
KICKER = ParagraphStyle('pm_kicker', parent=BOLD, fontSize=7.5, leading=10, textColor=BRAND)
H1 = ParagraphStyle('pm_h1', parent=BOLD, fontSize=15, leading=19)
H2 = ParagraphStyle('pm_h2', parent=BOLD, fontSize=11, leading=14)
GOOD = ParagraphStyle('pm_good', parent=BOLD, textColor=OK)
POOR = ParagraphStyle('pm_poor', parent=BOLD, textColor=BAD)
QUIET = ParagraphStyle('pm_quiet', parent=BASE, textColor=MUTED)

_BRAND_PREFIX = 'PassMark Online — '
MARGIN = 15 * mm
CONTENT_W = A4[0] - 2 * MARGIN      # width of a portrait report


# ── Text ──────────────────────────────────────────────────────────────

def esc(text) -> str:
    """Plain text as Paragraph markup: '<PQR' stays text, new lines stay new lines.
    U+F0B7 is the bullet Word pastes from its Symbol font; no other font has it."""
    text = str(text if text is not None else '').strip().replace('\uf0b7', '•')
    return html.escape(text, quote=False).replace('\n', '<br/>')


def para(text, style=BASE):
    return Paragraph(esc(text) or '<font color="#94a3b8">–</font>', style)


def fit_text(text, font, size, max_w, min_size=None):
    """(text, size) that fits max_w: smaller first, down to min_size, then cut with '…'."""
    text = ' '.join(str(text if text is not None else '').split())
    min_size = min_size or size
    width = pdfmetrics.stringWidth(text, font, size)
    if width <= max_w:
        return text, size
    size = max(min_size, size * max_w / width)
    if pdfmetrics.stringWidth(text, font, size) <= max_w + 0.01:
        return text, size
    while text and pdfmetrics.stringWidth(text + '…', font, size) > max_w:
        text = text[:-1]
    return text.rstrip() + '…', size


def draw_fit(c, x, y, text, font, size, max_w, *, min_size=None, align='left'):
    text, size = fit_text(text, font, size, max_w, min_size)
    c.setFont(font, size)
    {'left': c.drawString, 'right': c.drawRightString, 'center': c.drawCentredString}[align](x, y, text)


# ── Reports ───────────────────────────────────────────────────────────

def report_header(org, title, lines=(), *, width=CONTENT_W):
    """Logos, title and a brand rule, then the ``lines`` (text or (text, style))."""
    title = str(title)
    if title.startswith(_BRAND_PREFIX):
        title = title[len(_BRAND_PREFIX):]
    out = [logo_header(org, [Paragraph('PASSMARK ONLINE', KICKER), para(title, H1)], width=width, height=14 * mm,
                       logo_w=30 * mm),
           HRFlowable(width='100%', thickness=1.6, color=BRAND, spaceBefore=3 * mm, spaceAfter=2.5 * mm)]
    for line in lines:
        if line:
            text, style = line if isinstance(line, tuple) else (line, SMALL)
            out.append(para(text, style))
    out.append(Spacer(1, 4 * mm))
    return out


def section(title):
    """A heading that is never left alone at the bottom of a page."""
    return [Spacer(1, 5 * mm), CondPageBreak(32 * mm), para(title, H2), Spacer(1, 1.5 * mm)]


def stat_grid(items, *, width=CONTENT_W, per_row=4):
    """Summary tiles: a small label over its value."""
    items = [(str(k), v) for k, v in items if str(k)]
    per_row = max(1, min(per_row, len(items) or 1))
    label = ParagraphStyle('pm_tile_l', parent=BASE, fontSize=7, leading=9, textColor=MUTED)
    rows = []
    for i in range(0, len(items), per_row):
        row = []
        for k, v in items[i:i + per_row]:
            text = str(v if v not in (None, '') else '–')
            size = 11.5 if len(text) <= 18 else 8.5
            row.append([para(k, label), para(text, ParagraphStyle('pm_tile_v', parent=BOLD, fontSize=size,
                                                                  leading=size + 3.5))])
        rows.append(row + [''] * (per_row - len(row)))
    t = Table(rows, colWidths=[width / per_row] * per_row)
    t.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), ZEBRA), ('BOX', (0, 0), (-1, -1), 0.6, BORDER),
        ('INNERGRID', (0, 0), (-1, -1), 0.5, LINE), ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 7), ('RIGHTPADDING', (0, 0), (-1, -1), 5),
        ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 6)]))
    return t


def data_table(rows, widths, *, pad=4, total_rows=()):
    """A table of cells whose first row is the heading, repeated on every page."""
    t = Table(rows, colWidths=widths, repeatRows=1, splitInRow=1)
    style = [
        ('BACKGROUND', (0, 0), (-1, 0), HEADER_BG), ('LINEBELOW', (0, 0), (-1, 0), 0.9, BRAND),
        ('LINEBELOW', (0, 1), (-1, -1), 0.4, LINE), ('BOX', (0, 0), (-1, -1), 0.5, BORDER),
        ('VALIGN', (0, 0), (-1, 0), 'MIDDLE'), ('VALIGN', (0, 1), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), pad), ('RIGHTPADDING', (0, 0), (-1, -1), pad),
        ('TOPPADDING', (0, 0), (-1, -1), pad * 0.75), ('BOTTOMPADDING', (0, 0), (-1, -1), pad)]
    for i in range(1, len(rows)):
        if i in total_rows:
            style += [('BACKGROUND', (0, i), (-1, i), TOTAL_BG), ('LINEABOVE', (0, i), (-1, i), 0.7, INK)]
        elif i % 2 == 0:
            style.append(('BACKGROUND', (0, i), (-1, i), ZEBRA))
    t.setStyle(TableStyle(style))
    return t


def _counting_canvas(footer):
    """A canvas that draws ``footer(canvas, page, pages)`` once the page count is known."""
    class CountingCanvas(Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._pm_pages = []

        def showPage(self):
            self._pm_pages.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            pages = self._pm_pages
            for n, state in enumerate(pages, start=1):
                self.__dict__.update(state)
                self.saveState()
                footer(self, n, len(pages))
                self.restoreState()
                super().showPage()
            super().save()
    return CountingCanvas


def build_report(story, *, title, pagesize=A4, margin=MARGIN) -> bytes:
    """PDF bytes of a report, with title, date and "Page X of Y" at the foot of each page."""
    when = timezone.localtime().strftime('%d %b %Y %H:%M')
    w, h = pagesize
    short = title[len(_BRAND_PREFIX):] if title.startswith(_BRAND_PREFIX) else title

    def footer(c, page, pages):
        c.setStrokeColor(LINE)
        c.setLineWidth(0.6)
        c.line(margin, 13 * mm, w - margin, 13 * mm)
        c.setFillColor(MUTED)
        right = _('Page %(page)s of %(pages)s') % {'page': page, 'pages': pages}
        draw_fit(c, margin, 9 * mm, f'{_BRAND_PREFIX}{short} · {when}', FONT, 7.5, w - 2 * margin - 32 * mm)
        c.setFont(FONT, 7.5)
        c.drawRightString(w - margin, 9 * mm, right)

    buf = io.BytesIO()
    top, bottom = 13 * mm, 17 * mm
    doc = BaseDocTemplate(buf, pagesize=pagesize, leftMargin=margin, rightMargin=margin, topMargin=top,
                          bottomMargin=bottom, title=str(title), author='PassMark Online')
    # No frame padding, so headings line up with the edges of the tables.
    frame = Frame(margin, bottom, w - 2 * margin, h - top - bottom, leftPadding=0, rightPadding=0, topPadding=0,
                  bottomPadding=0)
    doc.addPageTemplates([PageTemplate(frames=[frame])])
    doc.build(story, canvasmaker=_counting_canvas(footer))
    return buf.getvalue()


# ── One-page documents (A4) ───────────────────────────────────────────

LEFT, RIGHT = 18 * mm, A4[0] - 18 * mm
WIDTH = RIGHT - LEFT


def letterhead(c, org, subtitle, tagline=''):
    """Platform logo and name, the institution's logo, a brand bar. Returns y below it."""
    top, logo_h = A4[1] - 16 * mm, 18 * mm
    lw = draw_logo(c, passmark_logo_path(), LEFT, top - logo_h, 46 * mm, logo_h, 'left')
    rw = draw_logo(c, institution_logo_path(org), RIGHT - 34 * mm, top - logo_h, 34 * mm, logo_h, 'right')
    x = LEFT + (lw + 5 * mm if lw else 0)
    c.setFillColor(INK)
    c.setFont(FONT_BOLD, 17)
    c.drawString(x, top - 7 * mm, 'PassMark Online')
    c.setFillColor(MUTED)
    c.setFont(FONT, 9.5)
    c.drawString(x, top - 12.5 * mm, subtitle)
    c.setFont(FONT, 8)
    if tagline:
        c.drawString(x, top - 17 * mm, tagline)
    if not rw:
        c.drawRightString(RIGHT, top - 7 * mm, 'passmark.online')
    y = top - logo_h - 5 * mm
    c.setFillColor(BRAND)
    c.rect(LEFT, y, WIDTH, 1.2 * mm, stroke=0, fill=1)
    return y


def title_row(c, y, title, badge='', tone=(OK, OK_BG)):
    y -= 13 * mm
    c.setFillColor(INK)
    c.setFont(FONT_BOLD, 19)
    c.drawString(LEFT, y, title)
    if badge:
        fg, bg = tone
        bw = max(26 * mm, pdfmetrics.stringWidth(badge, FONT_BOLD, 9.5) + 10 * mm)
        c.setFillColor(bg)
        c.setStrokeColor(fg)
        c.setLineWidth(0.8)
        c.roundRect(RIGHT - bw, y - 1.5 * mm, bw, 8 * mm, 2 * mm, stroke=1, fill=1)
        c.setFillColor(fg)
        c.setFont(FONT_BOLD, 9.5)
        c.drawCentredString(RIGHT - bw / 2, y + 1.3 * mm, badge)
    return y - 9 * mm


def meta_boxes(c, y, items):
    """A row of boxes with a small label and a value each."""
    gap, box_h = 4 * mm, 15 * mm
    box_w = (WIDTH - gap * (len(items) - 1)) / len(items)
    for i, (label, value) in enumerate(items):
        x = LEFT + i * (box_w + gap)
        c.setFillColor(ZEBRA)
        c.setStrokeColor(LINE)
        c.setLineWidth(0.6)
        c.roundRect(x, y - box_h, box_w, box_h, 1.6 * mm, stroke=1, fill=1)
        c.setFillColor(MUTED)
        c.setFont(FONT_BOLD, 7)
        c.drawString(x + 3.5 * mm, y - 5 * mm, label)
        c.setFillColor(INK)
        draw_fit(c, x + 3.5 * mm, y - 11 * mm, value or '—', FONT_BOLD, 10, box_w - 7 * mm, min_size=7.5)
    return y - box_h - 10 * mm


def detail_rows(c, y, heading, rows):
    """A heading and striped label / value rows; long values wrap."""
    c.setFillColor(INK)
    c.setFont(FONT_BOLD, 11)
    c.drawString(LEFT, y, heading)
    y -= 4 * mm
    label_w = 44 * mm
    for i, (label, value) in enumerate(rows):
        lines = simpleSplit(str(value or '—'), FONT, 9.5, WIDTH - label_w - 3 * mm) or ['—']
        row_h = max(8 * mm, (len(lines) * 4.4 + 3.6) * mm)
        if i % 2 == 0:
            c.setFillColor(ZEBRA)
            c.rect(LEFT, y - row_h, WIDTH, row_h, stroke=0, fill=1)
        c.setFillColor(MUTED)
        c.setFont(FONT_BOLD, 9)
        c.drawString(LEFT + 3 * mm, y - 5.3 * mm, str(label))
        c.setFillColor(INK)
        c.setFont(FONT, 9.5)
        for j, line in enumerate(lines):
            c.drawString(LEFT + label_w, y - 5.3 * mm - j * 4.4 * mm, line)
        y -= row_h
    c.setStrokeColor(LINE)
    c.setLineWidth(0.6)
    c.line(LEFT, y, RIGHT, y)
    return y


def total_box(c, y, label, amount, note=''):
    """The amount in a dark box on the right, with a note beside it."""
    y -= 6 * mm
    box_w, box_h = 80 * mm, 17 * mm
    c.setFillColor(INK)
    c.roundRect(RIGHT - box_w, y - box_h, box_w, box_h, 2 * mm, stroke=0, fill=1)
    c.setFillColor(BORDER)
    c.setFont(FONT_BOLD, 8)
    c.drawString(RIGHT - box_w + 5 * mm, y - 6 * mm, label)
    c.setFillColor(colors.white)
    draw_fit(c, RIGHT - 5 * mm, y - 13 * mm, amount, FONT_BOLD, 16, box_w - 10 * mm, min_size=9, align='right')
    c.setFillColor(MUTED)
    c.setFont(FONT, 8.5)
    for j, line in enumerate(simpleSplit(note, FONT, 8.5, WIDTH - box_w - 8 * mm)):
        c.drawString(LEFT, y - 5 * mm - j * 4.2 * mm, line)
    return y - box_h


def page_foot(c):
    c.setFillColor(MUTED)
    c.setFont(FONT_ITALIC, 7.5)
    c.drawString(LEFT, 12 * mm, 'PassMark Online — Sierra Leone & West Africa examination practice platform')
    c.drawRightString(RIGHT, 12 * mm, f'Generated {timezone.now().strftime("%d %b %Y, %H:%M UTC")}')
