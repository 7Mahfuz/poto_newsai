"""A magazine issue as a Word document (python-docx): cover, contents, then one story per page with its photo,
text, inline pictures, links and a "Read online" link back to potomac24.com."""

from __future__ import annotations

import io

from bs4 import BeautifulSoup
from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor

from app.services.magazine import FONTS, TEXT_SCALE, THEMES, Issue, fetch_images, image_urls, is_tag, is_text, long_date, qr_png, safe_text, short_date

MUTED = RGBColor(0x6E, 0x68, 0x60)
SANS = "Arial"
TEXT_WIDTH_MM = 170  # A4 (210mm) minus 20mm margins each side


def _rgb(hex_color: str) -> RGBColor:
    return RGBColor.from_string(hex_color[1:].upper())


def _style_doc(doc, o) -> None:
    serif, k, ink = FONTS[o.font_family][0], TEXT_SCALE[o.text_size], _rgb(THEMES[o.design_theme]["ink"])
    sec = doc.sections[0]
    sec.orientation = WD_ORIENT.PORTRAIT
    sec.page_width, sec.page_height = Mm(210), Mm(297)
    sec.left_margin = sec.right_margin = Mm(20)
    sec.top_margin, sec.bottom_margin = Mm(18), Mm(18)
    normal = doc.styles["Normal"]
    normal.font.name = serif
    normal.font.size = Pt(round(11 * k, 1))
    normal.font.color.rgb = ink
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.line_spacing = 1.15
    for name, size in (("Title", 34), ("Heading 1", 22), ("Heading 2", 14), ("Heading 3", 12)):
        st = doc.styles[name]
        st.font.name = serif
        st.font.size = Pt(round(size * k, 1))
        st.font.bold = True
        st.font.color.rgb = ink
        # Theme fonts would override the name for East Asian / complex scripts; pin them too.
        rfonts = st.element.get_or_add_rPr().get_or_add_rFonts()
        for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
            rfonts.set(qn(attr), serif)
        for attr in ("w:asciiTheme", "w:hAnsiTheme", "w:cstheme", "w:eastAsiaTheme"):
            rfonts.attrib.pop(qn(attr), None)


def _page_number_footer(doc, accent: RGBColor, muted: RGBColor) -> None:
    p = doc.sections[0].footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    brand = p.add_run("POTOMAC24    ")
    _sans(brand, 7.5, accent, bold=True)
    run = p.add_run()
    _sans(run, 8, muted)
    for kind, text in (("begin", None), (None, "PAGE"), ("end", None)):
        if kind:
            el = OxmlElement("w:fldChar")
            el.set(qn("w:fldCharType"), kind)
        else:
            el = OxmlElement("w:instrText")
            el.set(qn("xml:space"), "preserve")
            el.text = text
        run._r.append(el)


def _sans(run, size: float, color: RGBColor | None = None, bold: bool = False) -> None:
    run.font.name = SANS
    run.font.size = Pt(size)
    run.font.bold = bold
    if color is not None:
        run.font.color.rgb = color


def add_hyperlink(paragraph, url: str, label: str, bold: bool = False, italic: bool = False, color: str = "B24A26"):
    r_id = paragraph.part.relate_to(url, RT.HYPERLINK, is_external=True)
    link = OxmlElement("w:hyperlink")
    link.set(qn("r:id"), r_id)
    run = OxmlElement("w:r")
    rpr = OxmlElement("w:rPr")
    color_el = OxmlElement("w:color")
    color_el.set(qn("w:val"), color)
    rpr.append(color_el)
    underline = OxmlElement("w:u")
    underline.set(qn("w:val"), "single")
    rpr.append(underline)
    if bold:
        rpr.append(OxmlElement("w:b"))
    if italic:
        rpr.append(OxmlElement("w:i"))
    run.append(rpr)
    t = OxmlElement("w:t")
    t.set(qn("xml:space"), "preserve")
    t.text = safe_text(label)
    run.append(t)
    link.append(run)
    paragraph._p.append(link)


class _Writer:
    def __init__(self, doc, images: dict[str, tuple[bytes, str]], link_color: str = "B24A26"):
        self.doc = doc
        self.images = images
        self.link_color = link_color

    def picture(self, url: str | None, width_mm: float = TEXT_WIDTH_MM, paragraph=None) -> bool:
        """Add a picture: in its own centred paragraph, or inline in `paragraph`."""
        hit = self.images.get(url or "")
        if not hit:
            return False
        p = paragraph
        if p is None:
            p = self.doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        try:
            from PIL import Image

            w_px = Image.open(io.BytesIO(hit[0])).width
            width = min(width_mm, w_px * 25.4 / 96 * 1.4)  # small inline icons stay small
            p.add_run().add_picture(io.BytesIO(hit[0]), width=Mm(width))
        except Exception:  # noqa: BLE001  (an unreadable picture is skipped, not fatal)
            return False
        return True

    def inline(self, paragraph, node, bold=False, italic=False, link: str | None = None) -> None:
        for child in node.children:
            if is_text(child):
                s = safe_text(str(child))
                if not s:
                    continue
                if link:
                    add_hyperlink(paragraph, link, s, bold, italic, self.link_color)
                else:
                    run = paragraph.add_run(s)
                    run.bold = bold or None
                    run.italic = italic or None
            elif is_tag(child):
                name = child.name
                if name == "br":
                    paragraph.add_run().add_break()
                elif name == "img":
                    self.picture(child.get("src"), paragraph=paragraph)
                elif name in ("strong", "b"):
                    self.inline(paragraph, child, True, italic, link)
                elif name in ("em", "i"):
                    self.inline(paragraph, child, bold, True, link)
                elif name == "a":
                    self.inline(paragraph, child, bold, italic, child.get("href") or link)
                elif name in ("sup", "sub"):
                    for s in child.stripped_strings:
                        run = paragraph.add_run(safe_text(s))
                        run.font.superscript = name == "sup"
                        run.font.subscript = name == "sub"
                else:
                    self.inline(paragraph, child, bold, italic, link)

    def block(self, node) -> None:
        if is_text(node):
            if str(node).strip():
                self.doc.add_paragraph(safe_text(str(node).strip()))
            return
        if not is_tag(node):
            return
        name = node.name
        if name == "p":
            imgs_only = not node.get_text(strip=True) and node.find("img")
            if imgs_only:
                for img in node.find_all("img"):
                    self.picture(img.get("src"))
                return
            self.inline(self.doc.add_paragraph(), node)
        elif name in ("h2", "h3", "h4", "h5", "h6"):
            self.doc.add_heading(safe_text(node.get_text(" ", strip=True)), level=2 if name == "h2" else 3)
        elif name in ("ul", "ol"):
            style = "List Number" if name == "ol" else "List Bullet"
            for li in node.find_all("li", recursive=False):
                self.inline(self.doc.add_paragraph(style=style), li)
        elif name == "blockquote":
            inner = [c for c in node.children if is_tag(c) and c.name == "p"] or [node]
            for part in inner:
                p = self.doc.add_paragraph(style="Quote")
                self.inline(p, part, italic=True)
        elif name == "figure":
            for img in node.find_all("img"):
                self.picture(img.get("src"))
            cap = node.find("figcaption")
            if cap and cap.get_text(strip=True):
                p = self.doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                _sans(p.add_run(safe_text(cap.get_text(" ", strip=True))), 8.5, MUTED)
        elif name == "img":
            self.picture(node.get("src"))
        elif name == "table":
            rows = node.find_all("tr")
            cols = max((len(r.find_all(["td", "th"])) for r in rows), default=0)
            if not rows or not cols:
                return
            table = self.doc.add_table(rows=len(rows), cols=cols)
            table.style = "Table Grid"
            for ri, r in enumerate(rows):
                for ci, cell in enumerate(r.find_all(["td", "th"])[:cols]):
                    table.cell(ri, ci).text = safe_text(cell.get_text(" ", strip=True))
        elif name == "li":
            self.inline(self.doc.add_paragraph(style="List Bullet"), node)
        else:
            for child in node.children:
                self.block(child)


def _cover(doc, w: _Writer, issue: Issue, images: dict[str, tuple[bytes, str]]) -> None:
    """Word can't reproduce the HTML cover designs, so it gets a clean branded cover: the Potomac24 logo top left,
    the cover label, photo, title, subtitle and cover lines. An uploaded cover image fills the first page instead."""
    from app.services.magazine_covers import MAX_LINES, logo_bytes

    o = issue.options
    accent = _rgb(o.cover_color) if o.cover_color else _rgb(THEMES[o.design_theme]["accent"])
    upload = images.get(issue.cover_upload_url or "") if o.cover_style == "upload" else None
    if upload:
        from PIL import Image

        try:
            im = Image.open(io.BytesIO(upload[0]))
            # The page's text area is 170 × 261 mm: as large as fits without spilling onto a second page.
            width = min(TEXT_WIDTH_MM, 255 * im.width / max(1, im.height))
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.add_run().add_picture(io.BytesIO(upload[0]), width=Mm(width))
            return
        except Exception:  # noqa: BLE001  (unreadable upload: fall back to the branded cover)
            pass

    p = doc.add_paragraph()
    p.add_run().add_picture(io.BytesIO(logo_bytes("color")), width=Mm(58))
    d = issue.issue_date
    _sans(doc.add_paragraph().add_run((o.cover_kicker.strip() or f"{d:%B} {d.year}").upper()), 9, accent, bold=True)
    w.picture(issue.cover_image)
    doc.add_paragraph(safe_text(o.title), style="Title")
    if o.subtitle:
        _sans(doc.add_paragraph().add_run(safe_text(o.subtitle)), 14, MUTED)
    n = len(issue.articles)
    _sans(doc.add_paragraph().add_run(f"{long_date(d)}  ·  {n} {'story' if n == 1 else 'stories'}".upper()), 9, MUTED)
    if o.cover_lines:
        for a in issue.articles[:MAX_LINES]:
            p = doc.add_paragraph()
            p.paragraph_format.space_after = Pt(2)
            _sans(p.add_run(f"{a.section.upper()}   "), 7.5, accent, bold=True)
            p.add_run(safe_text(a.title)).bold = True


QR_SIZE_MM = 20


def _float_qr(paragraph, png: bytes) -> None:
    """The QR code as a picture anchored in `paragraph`, pinned to the right margin with the text wrapping around it
    (a picture 'in line with text' would take a whole row)."""
    shape = paragraph.add_run().add_picture(io.BytesIO(png), width=Mm(QR_SIZE_MM))
    inline = shape._inline  # noqa: SLF001  (python-docx offers no floating pictures; rebuild the inline as an anchor)
    anchor = OxmlElement("wp:anchor")
    for name, value in (
        ("distT", "0"), ("distB", str(Mm(2))), ("distL", str(Mm(4))), ("distR", "0"), ("simplePos", "0"),
        ("relativeHeight", "251658240"), ("behindDoc", "0"), ("locked", "0"), ("layoutInCell", "1"), ("allowOverlap", "0"),
    ):
        anchor.set(name, value)
    simple = OxmlElement("wp:simplePos")
    simple.set("x", "0")
    simple.set("y", "0")
    pos_h = OxmlElement("wp:positionH")
    pos_h.set("relativeFrom", "margin")
    align = OxmlElement("wp:align")
    align.text = "right"
    pos_h.append(align)
    pos_v = OxmlElement("wp:positionV")
    pos_v.set("relativeFrom", "paragraph")
    offset = OxmlElement("wp:posOffset")
    offset.text = "0"
    pos_v.append(offset)
    effect = OxmlElement("wp:effectExtent")
    for edge in ("l", "t", "r", "b"):
        effect.set(edge, "0")
    wrap = OxmlElement("wp:wrapSquare")
    wrap.set("wrapText", "bothSides")
    parts = [simple, pos_h, pos_v, inline.find(qn("wp:extent")), effect, wrap, inline.find(qn("wp:docPr"))]
    frame = inline.find(qn("wp:cNvGraphicFramePr"))
    if frame is not None:
        parts.append(frame)
    parts.append(inline.find(qn("a:graphic")))
    for part in parts:
        anchor.append(part)
    inline.getparent().replace(inline, anchor)


def _place_qr(issue: Issue, link: str, body_paragraphs: list, fallback) -> None:
    """Set the story's QR code into its first (top right) or last (bottom right) paragraph of text."""
    o = issue.options
    png = qr_png(link) if o.qr_code and link else None
    if not png:
        return
    plain = [p for p in body_paragraphs if p.text.strip() and p.style.name == "Normal"]
    target = (plain[0] if o.qr_position == "top-right" else plain[-1]) if plain else fallback
    _float_qr(target, png)


def render_docx(issue: Issue) -> bytes:
    o = issue.options
    images = fetch_images(image_urls(issue))
    images.update(issue.preloaded_images())
    doc = Document()
    theme = THEMES[o.design_theme]
    accent, muted = _rgb(theme["accent"]), _rgb(theme["muted"])
    _style_doc(doc, o)
    _page_number_footer(doc, accent, muted)
    w = _Writer(doc, images, theme["accent"][1:].upper())
    doc.core_properties.title = o.title
    doc.core_properties.subject = o.subtitle or "Potomac24 magazine"
    doc.core_properties.author = "Potomac24"

    _cover(doc, w, issue, images)
    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    # Contents
    doc.add_heading("In this issue", level=1)
    if o.intro.strip():
        for line in o.intro.strip().splitlines():
            if line.strip():
                doc.add_paragraph(safe_text(line.strip())).runs[0].italic = True
    for section, arts in issue.sections():
        if o.group_by_section:
            _sans(doc.add_paragraph().add_run(section.upper()), 8.5, accent, bold=True)
        for a in arts:
            p = doc.add_paragraph()
            p.paragraph_format.space_after = Pt(3)
            p.add_run(safe_text(a.title)).bold = True
            label = short_date(a.date) if o.group_by_section else f"{a.section} · {short_date(a.date)}"
            _sans(p.add_run(f"   {label}"), 8.5, MUTED)

    # Stories
    for section, arts in issue.sections():
        for i, a in enumerate(arts):
            doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
            kicker = section if (o.group_by_section and i == 0) else a.section
            _sans(doc.add_paragraph().add_run(kicker.upper()), 8.5, accent, bold=True)
            doc.add_heading(safe_text(a.title), level=1)
            _sans(doc.add_paragraph().add_run(long_date(a.date)), 9, MUTED)
            w.picture(a.image)
            first_body = len(doc.paragraphs)
            soup = BeautifulSoup(a.body_html, "lxml")
            for node in list((soup.body or soup).children):
                w.block(node)
            body_paragraphs = doc.paragraphs[first_body:]
            read_online = None
            if a.link:
                read_online = doc.add_paragraph()
                _sans(read_online.add_run("Read online: "), 9, MUTED)
                add_hyperlink(read_online, a.link, a.link, color=theme["accent"][1:].upper())
            _place_qr(issue, a.link, body_paragraphs, read_online)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
