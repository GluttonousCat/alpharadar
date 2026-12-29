# -*- encoding: utf-8 -*-
"""tools/zsxq/overlays: marks are found by where they sit and what they look like, and
nothing of them is left in the file -- taken out of the page's own content, out of the text
layer, out of the picture itself. The channel here is one of the tests' own: its names are
given to the module, for the real ones are written nowhere in the repository."""
import json
import os

import fitz
import numpy as np
import pytest

from tools.zsxq import overlays
from tests.tools.zsxq.wording import AD, LABEL, NAMES, QR, SIGN, WECHAT

W, H = 612, 792                 # a letter page, one pixel per point at the detection resolution
AD_BOX = (252, 20, 355, 32)     # x0, y0, x1, y1 of the yellow patch
AD_LINE = (254, 9, 353, 17)     # the line of print right above it
NAME = (437, 758, 597, 773)     # the name in the white band at the bottom
YELLOW, RED, GREY, LINE, BLACK, NAVY, BLUE = (
    (255, 230, 0), (255, 0, 0), (128, 128, 128), (100, 100, 100), (20, 20, 20), (13, 26, 77), (33, 87, 196))
AD_TEXT = "PROMO LINE"
NAME_TEXT = LABEL


@pytest.fixture(autouse=True)
def channel(monkeypatch):
    monkeypatch.setattr(overlays, "WORDING", overlays.Wording(**NAMES))


@pytest.fixture(autouse=True)
def no_template_of_the_print(tmp_path, monkeypatch):
    """By default no template of the print set across the middle of the page is to be found:
    it is kept with a deployment and not in the repository. The tests of that print keep one
    of their own and say where, see ``diagonal``."""
    monkeypatch.setattr(overlays, "DIAGONAL", tmp_path / "none.png")
    overlays.diagonal_template.cache_clear()
    yield
    overlays.diagonal_template.cache_clear()


def _burn(a, box, colour):
    x0, y0, x1, y1 = box
    a[y0:y1, x0:x1] = colour


def _letters(a, box, colour, step=10, width=6):
    """Print as letters make it: bars with the page showing between them, from one end of
    the box to the other."""
    x0, y0, x1, y1 = box
    for x in sorted(set(range(x0, x1, step)) | {x1 - width}):
        _burn(a, (x, y0, min(x + width, x1), y1), colour)


def _scanned(path, a, size=None):
    """A page that is one image, holding an array as a scan would; ``size`` its width and
    height in points, the letter page by default."""
    with fitz.open() as doc:
        page = doc.new_page(width=size[0] if size else W, height=size[1] if size else H)
        page.insert_image(page.rect, pixmap=fitz.Pixmap(fitz.csRGB, a.shape[1], a.shape[0], a.astype("uint8").tobytes(), False))
        doc.save(str(path))


def _page(*, footer=False, crossed=False):
    """A white page with the report's own header on both sides of the top and lines of body
    text, all away from where marks go. ``footer`` puts a line of the report on the rows of
    the name, to its left with a gap; ``crossed`` runs it into the name."""
    a = np.full((H, W, 3), 255, dtype=np.uint8)
    _burn(a, (60, 22, 200, 34), BLACK)
    _burn(a, (440, 22, 560, 34), BLACK)
    a[100:700:12, 60:550:6] = BLACK
    if footer:
        _burn(a, (60, 760, 400, 771), BLACK)
    if crossed:
        _burn(a, (300, 762, 445, 770), BLACK)
    return a


# ---------- finding the marks ----------

def test_finds_both_marks_where_they_sit_and_takes_the_print_above_the_patch_with_it():
    a = _page()
    _burn(a, AD_BOX, YELLOW), _burn(a, AD_LINE, LINE), _burn(a, NAME, GREY)
    marks = {mark.kind: mark for mark in overlays.find_marks(a)}
    assert set(marks) == {"advertisement", "name"} and all(mark.cover for mark in marks.values())
    assert marks["advertisement"].box == (AD_BOX[0], AD_LINE[1], AD_BOX[2], AD_BOX[3])
    assert marks["name"].box == (437, 758, 597, 773)       # of one width, ending one way from the edge, its own print to the pixel


def test_the_report_s_own_footer_beside_the_name_does_not_keep_the_name():
    a = _page(footer=True)
    _burn(a, NAME, GREY)
    (mark,) = overlays.find_marks(a)
    assert (mark.kind, mark.cover) == ("name", True)


def test_a_name_over_the_report_s_own_text_is_found_and_told_apart():
    """What lies in or behind a mark decides how it is taken out, never whether: a name with
    the report's print in it is taken out pixel by pixel, see below."""
    a = _page(crossed=True)
    _letters(a, NAME, GREY)                                 # the report's line shows between the letters
    (mark,) = overlays.find_marks(a)
    assert (mark.kind, mark.cover) == ("name", False)


def test_the_report_s_own_footer_is_not_taken_for_a_name():
    a = _page()
    _burn(a, NAME, BLACK)                       # a black line of the report's own in that corner
    assert overlays.find_marks(a) == []
    a = _page()
    _burn(a, (540, 758, 590, 773), GREY)        # a page number: too small
    assert overlays.find_marks(a) == []


def test_the_name_is_found_under_a_rule_of_the_report_and_beside_its_footer():
    """The corner where the name lies may hold more of the report than the name: a rule
    above it, heavier than the name's own print, and a footer line. Each line of print on
    those rows is taken for the name in turn, the heaviest first; the rule is not of the
    name's height, and the name is found under it."""
    a = _page()
    _burn(a, (60, 730, 520, 732), BLACK)         # a rule of the report's, across the corner and past it
    _burn(a, (300, 716, 480, 724), BLACK)        # a footer line, ending inside the corner
    _burn(a, NAME, GREY)
    (mark,) = overlays.find_marks(a)
    assert (mark.kind, mark.cover, mark.box) == ("name", True, (437, 758, 597, 773))


def test_a_yellow_page_is_not_an_advertisement():
    a = _page()
    a[:60, 150:470] = YELLOW
    assert overlays.find_marks(a) == []


PHOTO = (220, 183, 4)           # the yellow of a photograph, a band of a report's own, under the advertisement
PATCH = (255, 255, 25)          # the patch as the page image holds it
HANDLE = (266, 21, 340, 29)     # where on the patch its line of contact is printed


def test_the_advertisement_is_found_by_its_red_line_where_the_page_is_yellow_about_it(tmp_path):
    """The page may be yellow about the patch too -- a photograph, a band of the report's
    own --, and the patch's yellow then does not set it apart. The line of contact, printed
    in red on the patch, does: what lies of the one yellow round it is the patch, and the
    page is painted back beside it as it goes on there."""
    a = _page()
    a[:60, 150:470] = PHOTO
    _burn(a, AD_BOX, PATCH), _letters(a, HANDLE, RED, step=8, width=3), _burn(a, AD_LINE, LINE)
    (mark,) = [mark for mark in overlays.find_marks(a) if mark.kind == "advertisement"]
    assert mark.box == (AD_BOX[0], AD_LINE[1], AD_BOX[2], AD_BOX[3]) and mark.cover
    path = tmp_path / "photo.pdf"
    _scanned(path, a)
    assert overlays.clean_pdf(str(path), apply=True)["advertisement"] == 1
    page = _pixels(path)
    assert abs(page[AD_LINE[1]:AD_BOX[3], AD_BOX[0] + 2:AD_BOX[2] - 2] - PHOTO).max() <= 12      # the photograph goes on
    assert not ((page[:60, :, 1] > 240) & (page[:60, :, 2] < 60)).any()                          # nothing of the patch's yellow is left


def test_red_print_of_the_report_s_own_without_a_patch_is_not_an_advertisement():
    a = _page()
    _letters(a, HANDLE, RED, step=8, width=3), _burn(a, AD_LINE, LINE)
    assert overlays.find_marks(a) == []
    a = _page()
    a[:60, 150:470] = PHOTO
    _letters(a, HANDLE, RED, step=8, width=3)                 # red print on the photograph, no patch under it
    assert overlays.find_marks(a) == []


def test_covered_gives_every_mark_of_a_page_for_a_reader_of_it_to_skip(tmp_path):
    path = tmp_path / "marks.pdf"
    _burnt(path, {"footer": True})                # here the name lies over the report's own text
    with fitz.open(str(path)) as doc:
        rects = overlays.covered(doc[0])
    assert len(rects) == 2
    assert any(rect.contains(fitz.Point(300, 26)) for rect in rects)        # the advertisement
    assert any(rect.contains(fitz.Point(500, 766)) for rect in rects)       # and the name as well


def test_a_page_without_marks_yields_none():
    assert overlays.find_marks(_page()) == []


# ---------- taking them off a file ----------

def _draw(page, *, navy=False, marks=True, footer=False, original=False):
    if navy:
        page.draw_rect(fitz.Rect(0, 0, W, 60), color=None, fill=tuple(c / 255 for c in NAVY))
    page.insert_text((60, 32), "Broker Research", fontsize=10)
    page.insert_text((440, 32), "Equity Research", fontsize=10)
    for y in range(120, 700, 14):
        page.insert_text((60, y), "Body line of the report %d" % y, fontsize=9)
    if footer:
        page.insert_text((60, 771), "See Appendix A-1 for analyst certification, important disclosures", fontsize=10)
        page.insert_text((300, 771), "and the status of non-US analysts", fontsize=10)
    if marks in (True, "advertisement"):
        page.draw_rect(fitz.Rect(*AD_BOX), color=None, fill=tuple(c / 255 for c in YELLOW))
        page.insert_text((AD_LINE[0], 16), AD_TEXT, fontsize=10, color=tuple(c / 255 for c in LINE))
    if marks in (True, "name"):
        page.insert_text((439, 771), NAME_TEXT, fontname="china-s", fontsize=14.4, color=tuple(c / 255 for c in GREY))
    if original:
        page.insert_text((300, 400), "Original disclosure", fontsize=10)


def _burnt(path, *pages):
    """Pages whose every mark is part of the page image, as a scan would have it."""
    source = fitz.open()
    target = fitz.open()
    for options in pages:
        _draw(source.new_page(width=W, height=H), **options)
        image = source[-1].get_pixmap(dpi=150)
        target.new_page(width=W, height=H).insert_image(target[-1].rect, pixmap=image)
    target.save(str(path))
    source.close(), target.close()


def _layered(path, footer=False, both=False):
    """A page image without marks, the marks in its text layer, and lines of the report's own
    there too; with ``footer`` one of them runs behind the name; with ``both`` the image
    carries burnt marks of its own under the text layer's."""
    path, source = str(path), fitz.open()
    _draw(source.new_page(width=W, height=H), marks=both)
    image = source[0].get_pixmap(dpi=150)
    target = fitz.open()
    page = target.new_page(width=W, height=H)
    page.insert_image(page.rect, pixmap=image)
    if footer:
        page.insert_text((300, 771), "and the status of non-US analysts", fontsize=10)
    _draw(page, original=True, footer=False)
    target.save(path), source.close(), target.close()


def _pixels(path, number=0):
    with fitz.open(str(path)) as doc:
        return overlays._render(doc[number]).astype(int)


def _flat(region):
    return int(np.abs(region - region[0, 0]).max()) <= 8


def test_marks_burnt_into_the_page_image_are_painted_out_of_the_picture_itself(tmp_path):
    """A page of these is one picture with the marks burnt into it. They are painted out of
    the picture -- not covered on the page --, so that nothing of them stays in the file for
    a tool to find under a rectangle, and the page holds no rectangle at all."""
    path = tmp_path / "burnt.pdf"
    _burnt(path, {}, {"navy": True})
    result = overlays.clean_pdf(str(path), apply=True)
    assert (result["pages"], result["advertisement"], result["name"], result["on_text"]) == (2, 2, 2, 0)
    white, navy = _pixels(path), _pixels(path, 1)
    for page in (white, navy):
        assert _flat(page[AD_LINE[1] - 2:AD_BOX[3] + 2, AD_BOX[0] - 2:AD_BOX[2] + 2])      # the advertisement
        assert _flat(page[NAME[1] - 2:NAME[3] + 2, NAME[0] - 2:NAME[2] + 2])               # the name
        assert page[120:130, 60:200].min() < 100 and page[770:780, 60:300].min() >= 250    # the report stays
    assert abs(white[26, 300] - 255).max() <= 3 and abs(navy[26, 300] - NAVY).max() <= 12
    with fitz.open(str(path)) as doc:
        assert doc[0].get_drawings() == [] and doc[1].get_drawings() == []                 # nothing painted over them
        (picture,) = doc[0].get_images(full=True)
        pixels = np.frombuffer(fitz.Pixmap(doc, picture[0]).samples, dtype=np.uint8).reshape(picture[3], picture[2], 3)
    assert pixels[int(NAME[1] * 2.083) + 2:int(NAME[3] * 2.083) - 2, NAME[0] * 2:NAME[2] * 2].min() >= 248   # gone from the picture


def test_marks_in_the_text_layer_are_taken_out_as_text_and_the_image_is_untouched(tmp_path):
    path = tmp_path / "layered.pdf"
    _layered(path)
    before = _pixels(path)
    result = overlays.clean_pdf(str(path), apply=True)
    assert (result["advertisement"], result["wording"]) == (1, 1)           # the patch as a mark, the name as wording
    assert not np.array_equal(before[22:34, AD_BOX[0]:AD_BOX[2]], _pixels(path)[22:34, AD_BOX[0]:AD_BOX[2]])
    with fitz.open(str(path)) as doc:
        text = doc[0].get_text()
        assert doc[0].get_images() and "Original disclosure" in text
    assert AD_TEXT not in text and NAME_TEXT not in text
    after = _pixels(path)
    assert _flat(after[AD_LINE[1] - 2:AD_BOX[3] + 2, AD_BOX[0] - 2:AD_BOX[2] + 2])
    assert _flat(after[NAME[1] - 2:NAME[3] + 2, NAME[0] - 2:NAME[2] + 2])
    assert np.array_equal(before[120:140, 60:250], after[120:140, 60:250])                  # the scan itself


def test_a_mark_the_text_layer_holds_and_the_page_image_holds_too_goes_out_of_both(tmp_path):
    """The text layer and the page image may each carry the mark, one under the other. The
    text goes as text, what is burnt goes out of the image, and the page shows no sign."""
    path = tmp_path / "twice.pdf"
    _layered(path, both=True)
    result = overlays.clean_pdf(str(path), apply=True)
    assert (result["advertisement"], result["name"], result["on_text"]) == (1, 1, 0)
    after = _pixels(path)
    assert _flat(after[AD_LINE[1] - 2:AD_BOX[3] + 2, AD_BOX[0] - 2:AD_BOX[2] + 2])
    assert _flat(after[NAME[1] - 2:NAME[3] + 2, NAME[0] - 2:NAME[2] + 2])
    with fitz.open(str(path)) as doc:
        assert AD_TEXT not in doc[0].get_text() and NAME_TEXT not in doc[0].get_text()
        (picture,) = doc[0].get_images(full=True)
        pixels = np.frombuffer(fitz.Pixmap(doc, picture[0]).samples, dtype=np.uint8).reshape(picture[3], picture[2], 3)
    scale = picture[3] / H
    top = int(NAME[1] * scale) + 2
    assert pixels[top:int(NAME[3] * scale) - 2, int(NAME[0] * scale):int(NAME[2] * scale)].min() >= 248    # out of the image
    assert pixels[2:int(AD_BOX[3] * scale) - 2, int(AD_BOX[0] * scale):int(AD_BOX[2] * scale)].min(axis=(1, 2)).min() >= 240


def _marks_as_pictures(path):
    """A page image without marks, and the marks on it as two small pictures of their own:
    what a tool draws over a page outside anything that marks them as its own."""
    source = fitz.open()
    _draw(source.new_page(width=W, height=H), marks=False)
    plain = source[0].get_pixmap(dpi=72)
    marked = fitz.open()
    _draw(marked.new_page(width=W, height=H), marks=True)
    with fitz.open() as doc:
        page = doc.new_page(width=W, height=H)
        page.insert_image(page.rect, pixmap=plain)
        for box in (AD_LINE, AD_BOX, NAME):
            x0, y0, x1, y1 = (int(v * 72 / 288) for v in marked[0].get_pixmap(dpi=288, clip=fitz.Rect(box)).irect)
            clip = marked[0].get_pixmap(dpi=288, clip=fitz.Rect(box))
            page.insert_image(fitz.Rect(box), pixmap=clip)
        doc.save(str(path))


def test_marks_drawn_as_pictures_of_their_own_are_taken_off_the_page(tmp_path):
    path = tmp_path / "loose.pdf"
    _marks_as_pictures(path)
    assert {mark.kind for mark in overlays.find_marks(_pixels(path))} == {"advertisement", "name"}
    result = overlays.clean_pdf(str(path), apply=True)
    assert (result["advertisement"], result["name"]) == (1, 1)
    after = _pixels(path)
    assert _flat(after[AD_LINE[1] - 2:AD_BOX[3] + 2, AD_BOX[0] - 2:AD_BOX[2] + 2])
    assert _flat(after[NAME[1] - 2:NAME[3] + 2, NAME[0] - 2:NAME[2] + 2])
    with fitz.open(str(path)) as doc:
        assert len(doc[0].get_images(full=True)) == 1                       # the page image alone is left in the file


def _picture(doc, colour):
    """A picture of one colour, twenty pixels square, made through a page that is let go of
    again; its xref."""
    scratch = doc.new_page()
    scratch.insert_image(fitz.Rect(0, 0, 20, 20), pixmap=fitz.Pixmap(fitz.csRGB, 20, 20, bytes(colour) * 400, False))
    xref = scratch.get_images(full=True)[0][0]
    doc.delete_page(scratch.number)
    return xref


def _content(doc, content, resources):
    """A page of a letter's size that draws what a stream of content says, with the resources given."""
    page = doc.new_page(width=W, height=H)
    doc.xref_set_key(page.xref, "Contents", f"{content} 0 R")
    doc.xref_set_key(page.xref, "Resources", resources)
    return page


def test_where_a_page_shows_its_pictures_is_read_off_its_content(tmp_path):
    """What a page's resources list is not what it draws: a report may list every picture of
    its own on every page. Asking of each picture on its own where the page shows it runs
    the page once for each, and a report of a hundred such pages took half an hour. The page
    is read once for where it shows pictures and its content for which each is, and the two
    have to agree. A picture one page draws, listed under every page all the same, is that
    page's own, and the marks are painted out of it."""
    path = tmp_path / "listed.pdf"
    pages = (_page(), _page(footer=True))
    for a in pages:
        _burn(a, AD_BOX, YELLOW), _burn(a, AD_LINE, LINE), _burn(a, NAME, GREY)
    with fitz.open() as doc:
        for a in pages:
            page = doc.new_page(width=W, height=H)
            page.insert_image(page.rect, pixmap=fitz.Pixmap(fitz.csRGB, W, H, a.tobytes(), False))
        one, first = doc[0].get_images(full=True)[0][0], doc[0].get_images(full=True)[0][7]
        two, name = doc[1].get_images(full=True)[0][0], doc[1].get_images(full=True)[0][7]
        stream = doc[1].get_contents()[0]
        doc.update_stream(stream, doc.xref_stream(stream).replace(f"/{name} Do".encode(), b"/Im1 Do"))
        for page in doc:                            # every page comes to list both pictures
            doc.xref_set_key(page.xref, "Resources", f"<< /XObject << /{first} {one} 0 R /Im1 {two} 0 R >> >>")
        doc.save(str(path))
    with fitz.open(str(path)) as doc:
        for page, xref in zip(doc, (one, two)):
            assert overlays._placed(page) == overlays._asked(page)
            assert [entry[0] for entry in overlays._placed(page)] == [xref]
    assert overlays.clean_pdf(str(path), apply=True)["changed"] == 2
    with fitz.open(str(path)) as doc:
        for page in doc:
            assert b" re" not in b"".join(doc.xref_stream(xref) or b"" for xref in page.get_contents())   # out of the picture
            assert overlays.find_marks(_pixels(path, page.number)) == []


def test_pictures_of_one_size_drawn_at_different_heights_are_told_apart(tmp_path):
    """Which picture a drawing puts where is read off the content as the reader sees the
    page: a picture lies bottom-up on the square the content puts it on, and the reader is
    handed it turned over onto that square from its top corner. Two of one size, one above
    the other, are not mixed up, on a page shown turned as on one shown as it lies."""
    with fitz.open() as doc:
        upper, lower = _picture(doc, (255, 0, 0)), _picture(doc, (0, 0, 255))
        content = _stream(doc, b"q 472.5 0 0 222.4 50.4 483.2 cm /Im0 Do Q\nq 472.5 0 0 222.4 50.4 248.8 cm /Im1 Do Q")
        page = _content(doc, content, f"<< /XObject << /Im0 {upper} 0 R /Im1 {lower} 0 R >> >>")
        for rotation in (0, 90, 180, 270):
            page.set_rotation(rotation)
            placed = overlays._placed(page)
            assert placed == overlays._asked(page) and [entry[0] for entry in placed] == [upper, lower]
        doc.save(str(tmp_path / "two.pdf"))
    with fitz.open(str(tmp_path / "two.pdf")) as doc:
        assert overlays._placed(doc[0]) == overlays._asked(doc[0])


def test_a_picture_a_form_draws_is_the_one_the_form_s_resources_name(tmp_path):
    """A form may bring resources of its own, naming a picture as the page's resources name
    another: what the page shows where the form draws is the form's picture, put where the
    matrices that enclose its drawing say, the form's own first."""
    with fitz.open() as doc:
        outer, inner = _picture(doc, (255, 0, 0)), _picture(doc, (0, 0, 255))
        form = _stream(doc, b"q 2 0 0 2 10 20 cm q 100 0 0 50 0 0 cm /Im0 Do Q Q", Type="/XObject", Subtype="/Form",
                       BBox=f"[0 0 {W} {H}]", Matrix="[1 0 0 1 5 0]", Resources=f"<< /XObject << /Im0 {inner} 0 R >> >>")
        content = _stream(doc, b"q 1 0 0 1 3 0 cm /Fm1 Do Q")
        page = _content(doc, content, f"<< /XObject << /Fm1 {form} 0 R /Im0 {outer} 0 R >> >>")
        placed = overlays._placed(page)
    assert [entry[0] for entry in placed] == [inner]
    assert all(abs(p - q) < 0.01 for p, q in zip(placed[0][2], (18, H - 120, 218, H - 20)))


def test_a_picture_the_content_does_not_name_is_asked_of_the_page_by_itself(tmp_path, monkeypatch):
    """A picture drawn inline is in no resources, and its data is not read as content: where
    the content does not say of every picture the page shows which it is, MuPDF is asked for
    each by itself -- slow, and right."""
    path = tmp_path / "inline.pdf"
    with fitz.open() as doc:
        picture = _picture(doc, (255, 0, 0))
        content = _stream(doc, b"q 100 0 0 50 50 700 cm /Im0 Do Q\nq 20 0 0 20 300 300 cm BI /W 2 /H 2 /CS /G /BPC 8 ID \x00\x00\xff\xff EI Q")
        _content(doc, content, f"<< /XObject << /Im0 {picture} 0 R >> >>")
        doc.save(str(path))
    asked, slow = overlays._asked, []
    monkeypatch.setattr(overlays, "_asked", lambda page: slow.append(page.number) or asked(page))
    with fitz.open(str(path)) as doc:
        placed, expected = overlays._placed(doc[0]), asked(doc[0])
    assert placed == expected and [entry[0] for entry in placed] == [picture]
    assert all(abs(p - q) < 0.01 for p, q in zip(placed[0][2], (50, H - 750, 150, H - 700)))


def test_the_handle_takes_its_own_digits_and_leaves_a_year_set_off_after_it():
    """The contact handle ends in its digits. A number set off by a space after it -- the
    date of the report -- is not the handle's, and stays: what the reader makes of the
    handle, a stray letter in it or its digits cut short or misread, goes all the same."""
    assert overlays.strip_marks("快评 加微信号：zxq1848 2026年8月14日") == "快评 2026年8月14日"
    assert overlays.strip_marks("加微值: zxqt848\n伯恩斯坦") == "伯恩斯坦"
    assert overlays.strip_marks("加微信: zxq 1848；评级 买入") == "；评级 买入"
    assert overlays.strip_marks("zxq1848\n2026年8月14日") == "2026年8月14日"                 # bare, with its digits
    assert overlays.strip_marks("zxq") == "zxq" and overlays.strip_marks("zxq 2026年") == "zxq 2026年"   # bare without its digits: a word of the report's
    assert overlays.strip_marks("快评 加微信号：zxq 2026年8月14日") == "快评 2026年8月14日"   # introduced, and cut short


def test_marks_are_sized_by_the_width_of_the_page_and_are_found_on_a_wide_page_too(tmp_path):
    """The advertisement and the name are scaled with the width of the page. On a page
    wider than it is tall they are larger, and lie further from the top and from the
    bottom edge; they are found all the same, and go all the same."""
    wide, tall = 1058, 576
    k = wide / W

    def scaled(box, from_end=False):
        x0, y0, x1, y1 = box
        if from_end:
            return (int(x0 * k), tall - int((H - y0) * k), int(x1 * k), tall - int((H - y1) * k))
        return tuple(int(value * k) for value in box)

    ad, line, name = scaled(AD_BOX), scaled(AD_LINE), scaled(NAME, from_end=True)
    a = np.full((tall, wide, 3), 255, dtype=np.uint8)
    _burn(a, line, LINE), _burn(a, ad, YELLOW), _burn(a, name, GREY)
    marks = {mark.kind: mark for mark in overlays.find_marks(a)}
    assert set(marks) == {"advertisement", "name"} and all(mark.cover for mark in marks.values())
    assert overlays._within(marks["name"].box, (name[0] - 3, name[1] - 3, name[2] + 3, name[3] + 3))
    path = tmp_path / "wide.pdf"
    _scanned(path, a, size=(wide, tall))
    result = overlays.clean_pdf(str(path), apply=True)
    assert (result["advertisement"], result["name"]) == (1, 1)
    page = _pixels(path)
    assert _flat(page[:ad[3] + 2, ad[0] - 2:ad[2] + 2]) and _flat(page[name[1] - 2:, name[0] - 2:name[2] + 2])


def test_a_name_over_the_report_s_own_print_goes_and_the_print_stays(tmp_path):
    """The name may lie over a line of the report. It goes all the same -- nobody who gets the
    file is to see it --, pixel by pixel: what is darker than the name's own print is the
    report's and stays, the rest takes the colour of the page."""
    path = tmp_path / "footer.pdf"
    _burnt(path, {"footer": True, "marks": "name"})
    result = overlays.clean_pdf(str(path), apply=True)
    assert (result["advertisement"], result["name"], result["on_text"]) == (0, 1, 1)
    page = _pixels(path)
    assert page[758:773, 470:597].min() >= 245                # the name, where nothing of the report lies under it
    assert page[762:771, 437:456].min() < 60                  # the report's line that ran under it
    assert overlays.find_marks(page) == []


def test_without_apply_the_file_is_only_read(tmp_path):
    path = tmp_path / "dry.pdf"
    _burnt(path, {})
    before = path.read_bytes()
    assert overlays.clean_pdf(str(path))["advertisement"] == 1
    assert path.read_bytes() == before


def test_a_cleaned_file_is_left_alone_by_the_next_run(tmp_path):
    path = tmp_path / "twice.pdf"
    _burnt(path, {})
    overlays.clean_pdf(str(path), apply=True)
    first = path.read_bytes()
    result = overlays.clean_pdf(str(path), apply=True)
    assert (result["changed"], result["advertisement"], result["name"]) == (0, 0, 0)
    assert path.read_bytes() == first


def test_what_the_forwarding_tool_added_to_a_page_is_taken_out_whole(tmp_path):
    """The tool may pass a report's page on as content of its own, wrapped whole and drawn
    first, and add after it, as blocks marked as watermarks: two pictures, and its name set
    across the page; a pass before this one then painted rectangles over the pictures. All
    of that goes out of the page's content, and what is no longer drawn is no longer held in
    the file: the report's page is left as it came."""
    path = tmp_path / "forwarded.pdf"
    _forwarded(path)
    result = overlays.clean_pdf(str(path), apply=True)
    assert (result["pages"], result["added"], result["changed"]) == (1, 2, 1)
    with fitz.open(str(path)) as doc:
        page = doc[0]
        stream = doc.xref_stream(page.get_contents()[0])
        assert "CHANNEL MARK" not in page.get_text() and page.get_images() == []
        assert [name for _, name, *_ in page.get_xobjects()] == ["Xf1"]
        assert page.get_contents() and b"/Artifact" not in stream and b"wspe" not in stream and b" re\n" not in stream
        assert overlays._depth(stream) == 0
        assert _pixels(path)[150, 150].tolist() == [0, 0, 255]                  # the report's page, as it was drawn
        assert "CHANNEL MARK" not in b" ".join(doc.xref_stream(xref) or b"" for xref in range(1, doc.xref_length())).decode("latin-1")


def _png():
    return fitz.Pixmap(fitz.csRGB, 20, 20, bytes(1200), False).tobytes("png")


def _stream(doc, data, **keys):
    """A stream object with keys of its own, as a file holds a form or a page's content."""
    xref = doc.get_new_xref()
    doc.update_object(xref, "<<>>")
    doc.update_stream(xref, data)
    for key, value in keys.items():
        doc.xref_set_key(xref, key, value)
    return xref


def _forwarded(path):
    doc = fitz.open()
    scratch = doc.new_page()                       # only to make a picture and a font of
    scratch.insert_image(fitz.Rect(0, 0, 20, 20), stream=_png())
    picture = scratch.get_images(full=True)[0][0]
    scratch.insert_text((10, 10), "x", fontname="helv")
    font = doc.xref_get_key(scratch.xref, "Resources/Font/helv")[1]
    doc.delete_page(scratch.number)
    page = doc.new_page(width=W, height=H)
    page.draw_rect(fitz.Rect(60, 100, 300, 200), color=None, fill=(0, 0, 1))        # the report's page
    form = _stream(doc, doc.xref_stream(page.get_contents()[0]),                       # wrapped whole
                   Type="/XObject", Subtype="/Form", BBox=f"[0 0 {W} {H}]")
    water = _stream(doc, b"BT /F1 15 Tf 0.6 0.6 0.6 rg 0 0 Td (CHANNEL MARK) Tj ET", Type="/XObject", Subtype="/Form",
                    BBox="[0 0 200 20]", Resources=f"<< /Font << /F1 {font} >> >>")
    block = (b"\nq\nq\nq\nq\nq\n1 0 0 1 0 0 cm\n/Xf1 Do\nQ\n"
             b"/Artifact <</Subtype/Watermark/Type/Pagination>> BDC\n/GS0 gs\nq\n1 0 0 1 250 760 cm\n/wspe_X1 Do\nQ\nEMC\n"
             b"Q\nq\nQ\nq\nQ\n"
             b"/Artifact <</Subtype/Watermark/Type/Pagination/AsposeTag(94e1dbc0)>> BDC\nq\n1 0 1 -1 0 300 400 cm\n/Fm3 Do\nQ\nEMC\n"
             b"Q\nq\nQ\nq\nQ\n")
    streams = [_stream(doc, text) for text in (
        b"q\n", block, b"\nQ\n", b"\nq\n247 757 112 28 re\nh\n1 1 1 rg f\nQ\n", b"\nq\n435 7 164 20 re\nh\n1 1 1 rg f\nQ\n")]
    doc.xref_set_key(page.xref, "Contents", "[" + " ".join(f"{xref} 0 R" for xref in streams) + "]")
    xobjects = doc.get_new_xref()                    # held through another object, as pages often hold them
    doc.update_object(xobjects, "<<>>")
    for name, xref in {"Xf1": form, "wspe_X1": picture, "Fm3": water}.items():
        doc.xref_set_key(xobjects, name, f"{xref} 0 R")
    doc.xref_set_key(page.xref, "Resources", f"<< /XObject {xobjects} 0 R /ExtGState << /GS0 << >> >> >>")
    doc.save(str(path))
    doc.close()


def _png_of(a):
    return fitz.Pixmap(fitz.csRGB, a.shape[1], a.shape[0], a.astype("uint8").tobytes(), False).tobytes("png")


def _finder(a, x0, y0, u=4):
    """The square a code to scan opens with: a dark ring in a light ring in a dark square."""
    a[y0:y0 + 7 * u, x0:x0 + 7 * u] = 0
    a[y0 + u:y0 + 6 * u, x0 + u:x0 + 6 * u] = 255
    a[y0 + 2 * u:y0 + 5 * u, x0 + 2 * u:x0 + 5 * u] = 0


def _card(corners=3):
    a = np.full((200, 200, 3), 255, dtype=np.uint8)
    for x, y in ((24, 24), (104, 24), (24, 104))[:corners]:
        _finder(a, x, y)
    return a


def _chart(band=True):
    """A chart as a picture: bars on white; with ``band``, along its bottom, the strip of
    one light colour on which the account captions the chart."""
    a = np.full((400, 600, 3), 255, dtype=np.uint8)
    for x in range(40, 560, 40):
        _burn(a, (x, 60 + x % 90, x + 20, 300), NAVY)
    if band:
        a[350:, :, :] = (248, 250, 252)
        a[362:376, 30:400:6] = BLUE                 # the caption's bold line, text as bars
        a[392:400, 30:300:4] = (190, 190, 190)      # and its grey line under it
    return a


def _written(path, own=True):
    """What the account writes itself: a cover with its signature and its card, a chart
    captioned on a band, and a page of text with its card set over the line that asks for
    readers and a figure of its own under that. Without ``own``: the same pages with
    nothing of the account's in the text layer."""
    doc = fitz.open()
    page = doc.new_page(width=W, height=H)
    page.insert_text((150, 150), "乙哥的资讯圈 · 财经晚报" if own else "A daily chart pack", fontsize=21, fontname="china-s")
    page.insert_text((240, 540), SIGN if own else "A picture follows", fontsize=12, fontname="china-s")
    page.insert_image(fitz.Rect(128, 322, 450, 475), stream=_png_of(_card()))
    page = doc.new_page(width=W, height=H)
    page.insert_text((60, 80), "Chart of the day", fontsize=14, fontname="china-s")
    page.insert_image(fitz.Rect(60, 120, 560, 450), stream=_png_of(_chart()))
    page = doc.new_page(width=W, height=H)
    for n in range(8):
        page.insert_text((60, 80 + 18 * n), f"Paragraph {n} of what the account makes of the chart.", fontsize=10)
    page.insert_text((240, 640), QR if own else "Read on", fontsize=12, fontname="china-s")
    page.insert_image(fitz.Rect(128, 470, 450, 625), stream=_png_of(_card()))
    page.insert_image(fitz.Rect(60, 660, 300, 760), stream=_png())
    doc.save(str(path))
    doc.close()


def test_a_code_to_scan_is_known_by_the_three_squares_it_opens_with():
    assert overlays._code(_card()) and not overlays._code(_card(corners=2)) and not overlays._code(_chart())
    bars = np.full((300, 300, 3), 255, dtype=np.uint8)            # a table: lines of one unit, a bar three wide
    bars[40:43, 20:280] = 0
    bars[30:200, 100:103] = bars[30:200, 110:113] = 0
    bars[30:200, 103:107] = bars[30:200, 113:130] = 0
    assert not overlays._code(bars)


def test_what_the_account_writes_loses_the_band_under_its_charts_and_its_card_on_any_page(tmp_path):
    """The account captions each chart on a strip of one light colour along the bottom of
    the picture, with where the chart comes from and with its name, and sets its card on
    whatever page it likes. In its own documents both go out of the pictures; the chart,
    the figure of its own and the text stay."""
    path = tmp_path / "written.pdf"
    _written(path)
    result = overlays.clean_pdf(str(path), apply=True)
    assert (result["pages"], result["brand"], result["band"]) == (3, 2, 1) and result["wording"] >= 2
    with fitz.open(str(path)) as doc:
        assert SIGN not in doc[0].get_text() and QR not in doc[2].get_text()
        assert "财经晚报" in doc[0].get_text() and "Paragraph 3" in doc[2].get_text()
        assert doc[0].get_images() == [] and len(doc[2].get_images()) == 1           # the cover's card and the one over the line went
        (picture,) = doc[1].get_images(full=True)
        pixels = np.frombuffer(fitz.Pixmap(doc, picture[0]).samples, dtype=np.uint8).reshape(picture[3], picture[2], 3)
        assert pixels[322:, :, :].min() >= 254 and pixels[70:290, 40:560].min() <= 20  # the band out, the bars as they were
    page = _pixels(path, 2)
    assert page[670:750, 70:290].max() < 200                                         # the figure under the line stays


def test_a_report_s_pages_are_not_read_as_the_account_s(tmp_path):
    """The same pictures in a document that neither signs itself nor asks for readers in
    its text layer are a report's own: no strip is taken off them, whatever its colour."""
    path = tmp_path / "report.pdf"
    _written(path, own=False)
    before = _pixels(path, 1)
    result = overlays.clean_pdf(str(path), apply=True)
    assert (result["changed"], result["brand"], result["band"], result["wording"]) == (0, 0, 0, 0)
    assert np.array_equal(before, _pixels(path, 1))


def test_the_account_s_card_on_the_first_page_of_what_it_writes_goes(tmp_path):
    """What the account writes itself opens with a title, its signature, and the card on
    which it asks for readers, with its name and a code to scan. The card goes; the title
    stays; the pages after are left as they are."""
    path = tmp_path / "digest.pdf"
    with fitz.open() as doc:
        page = doc.new_page(width=W, height=H)
        page.insert_text((150, 150), "A digest of the day", fontsize=21, fontname="china-s")
        page.insert_text((240, 540), SIGN, fontsize=12, fontname="china-s")
        page.insert_image(fitz.Rect(128, 322, 450, 475), stream=_png())            # the card
        doc.new_page(width=W, height=H).insert_image(fitz.Rect(60, 60, 300, 200), stream=_png())   # a picture of the digest's own
        doc.save(str(path))
    result = overlays.clean_pdf(str(path), apply=True)
    assert (result["brand"], result["wording"]) == (1, 1)
    page = _pixels(path)
    assert page[330:470, 140:440].min() == 255 and page[128:156, 150:300].min() < 128    # the card went, the title stayed
    with fitz.open(str(path)) as doc:
        assert SIGN not in doc[0].get_text() and doc[0].get_images() == []      # the card is held nowhere in the file
        assert len(doc[1].get_images()) == 1


def test_a_copy_is_written_as_the_file_was_before_rectangles_were_painted_over_the_marks(tmp_path):
    """A pass before this one hid the marks under rectangles and kept no copy of the file.
    The marks are still in the page under them: a copy of the file is written with those
    rectangles off, and nothing else off, for where the originals are kept."""
    path, back = tmp_path / "painted.pdf", tmp_path / "kept.pdf"
    a = _page()
    _burn(a, AD_LINE, LINE), _burn(a, AD_BOX, YELLOW), _burn(a, NAME, GREY)
    _scanned(path, a)
    with fitz.open(str(path)) as doc:
        page = doc[0]
        for box in (AD_LINE, AD_BOX, NAME):
            page.draw_rect(fitz.Rect(box), color=None, fill=(1, 1, 1))
        page.draw_rect(fitz.Rect(60, 400, 120, 420), color=None, fill=(1, 1, 1))     # a table cell of the report's own
        page.insert_text((60, 440), "A line of the report's own", fontsize=10)
        doc.save(str(path) + ".painted")
    os.replace(str(path) + ".painted", str(path))
    assert overlays.find_marks(_pixels(path)) == []
    assert overlays.uncover(str(path), str(back)) == 3 and path.read_bytes() != back.read_bytes()
    assert {mark.kind for mark in overlays.find_marks(_pixels(back))} == {"advertisement", "name"}
    with fitz.open(str(back)) as doc:
        page = _pixels(back)
        assert page[400:420, 60:120].min() == 255 and page[430:442, 60:200].min() < 128    # the report's own drawing and line stay
    assert overlays.clean_pdf(str(back), apply=True)["changed"] == 1                      # and the copy cleans like an original


def test_the_wording_is_taken_out_of_the_text_layer_wherever_it_lies(tmp_path):
    """Not only where a mark sits: a line the reader set the name into, a signature under a
    source, the invitation to join -- the characters that are the wording go, character by
    character, and no others."""
    path = tmp_path / "wording.pdf"
    lines = ["Status of non-US analysts  " + LABEL, "来源：高盛研报 · 2026-11-25  |  " + SIGN, QR, "Body of the report"]
    with fitz.open() as doc:
        page = doc.new_page(width=W, height=H)
        for index, line in enumerate(lines):
            page.insert_text((60, 100 + 40 * index), line, fontsize=12, fontname="china-s")
        doc.save(str(path))
    assert overlays.clean_pdf(str(path), apply=True)["wording"] == 1
    with fitz.open(str(path)) as doc:
        text = doc[0].get_text()
    assert "Status of non-US analysts" in text and "来源：高盛研报 · 2026-11-25" in text and "Body of the report" in text
    assert not any(word in text for word in ("乙哥", "甲方星球", "资讯圈", "星球"))


def test_the_margin_of_the_page_above_a_coloured_band_is_not_painted_with_the_band(tmp_path):
    """The line of print may sit at the very top of a coloured band, under a white margin of
    the page: the margin is not print on the band, and the band is not grown into it."""
    a = _page()
    _burn(a, (0, 8, W, 60), NAVY)
    _burn(a, AD_LINE, LINE), _burn(a, AD_BOX, YELLOW), _burn(a, NAME, GREY)
    (mark,) = [mark for mark in overlays.find_marks(a) if mark.kind == "advertisement"]
    assert mark.box == (AD_BOX[0], AD_LINE[1], AD_BOX[2], AD_BOX[3]) and mark.cover
    path = tmp_path / "band.pdf"
    _scanned(path, a)
    assert overlays.clean_pdf(str(path), apply=True)["advertisement"] == 1
    page = _pixels(path)
    assert page[3, 300].min() >= 250 and abs(page[12, 300] - NAVY).max() <= 10


def test_the_line_of_print_is_read_where_a_band_of_the_report_s_ends_behind_it(tmp_path):
    """A band of the report's may end behind the line of print above the patch: the rows of
    the line are the page's colour at their left end and the band's at their right. The
    band is not read as print, the line is taken with the patch, and the band goes on beside
    it."""
    a = _page()
    _burn(a, (312, 0, W, 12), (255, 192, 39))
    _burn(a, AD_BOX, YELLOW), _letters(a, HANDLE, RED, step=8, width=3), _burn(a, AD_LINE, LINE), _burn(a, NAME, GREY)
    (mark,) = [mark for mark in overlays.find_marks(a) if mark.kind == "advertisement"]
    assert mark.box == (AD_BOX[0], AD_LINE[1], AD_BOX[2], AD_BOX[3]) and mark.cover
    path = tmp_path / "band.pdf"
    _scanned(path, a)
    assert overlays.clean_pdf(str(path), apply=True)["advertisement"] == 1
    page = _pixels(path)
    assert page[2, 280].min() >= 250 and abs(page[2, 330] - (255, 192, 39)).max() <= 10     # above the line, both as they were
    assert abs(page[5, 400] - (255, 192, 39)).max() <= 10 and page[15:AD_BOX[3], AD_BOX[0]:AD_BOX[2]].min() >= 240


def test_text_passing_under_the_patch_goes_with_the_advertisement(tmp_path):
    """The patch lets a little of the page through: where a title of the report passes under
    it, its top can be made out in the original. That tells a mark with the report seen in
    it; it goes all the same, painted over as the rest."""
    a = _page()
    _letters(a, (230, 26, 380, 36), BLUE, step=6, width=3)             # a title running under the bottom of the patch
    under = a[AD_BOX[1]:AD_BOX[3], AD_BOX[0]:AD_BOX[2]].astype(float)
    a[AD_BOX[1]:AD_BOX[3], AD_BOX[0]:AD_BOX[2]] = 0.87 * np.array(YELLOW) + 0.13 * under
    _burn(a, (300, 22, 340, 30), RED)                                  # the line of contact on it, opaque
    _burn(a, AD_LINE, LINE), _burn(a, NAME, GREY)
    marks = {mark.kind: mark for mark in overlays.find_marks(a)}
    assert marks["advertisement"].cover is False and marks["name"].cover is True
    path = tmp_path / "through.pdf"
    _scanned(path, a)
    result = overlays.clean_pdf(str(path), apply=True)
    assert (result["advertisement"], result["name"], result["on_text"]) == (1, 1, 0)
    page = _pixels(path)
    assert page[6:27, 254:354].min() >= 225 and page[27:33, 254:354, 2].min() >= 170      # the patch over; under it what lies beside carried on
    assert abs(page[33:37, 254:354] - a[33:37, 254:354]).max() <= 24                           # the title's showing part as it was


def test_print_against_an_even_patch_does_not_keep_the_advertisement(tmp_path):
    """A title of the report may come right up to the patch. Where the patch is even it
    hides what lies under it as it is: the title stays as far as it shows, and the
    advertisement goes."""
    a = _page()
    _letters(a, (230, 30, 380, 40), BLUE, step=6, width=3)             # a title whose top rows lie under the patch
    _burn(a, AD_BOX, YELLOW), _burn(a, AD_LINE, LINE), _burn(a, NAME, GREY)
    (mark,) = [mark for mark in overlays.find_marks(a) if mark.kind == "advertisement"]
    assert mark.cover
    path = tmp_path / "under.pdf"
    _scanned(path, a)
    assert overlays.clean_pdf(str(path), apply=True)["advertisement"] == 1
    page = _pixels(path)
    assert page[26, 300].min() >= 250 and abs(page[35, 230:380:6] - BLUE).max() <= 14


def test_unevenness_of_the_patch_on_its_own_does_not_keep_the_advertisement():
    """What compression leaves about the edges of the patch and its red print can line up
    into runs. With nothing of the report against the patch, that is not the report seen
    through it."""
    a = _page()
    _burn(a, AD_BOX, YELLOW), _burn(a, AD_LINE, LINE), _burn(a, NAME, GREY), _burn(a, (300, 22, 340, 30), RED)
    a[AD_BOX[3] - 3, 262:272] = (253, 240, 15)                 # pixels off the yellow, in a run along the bottom of the patch
    a[AD_BOX[3] - 3, 344:350] = (251, 243, 15)
    (mark,) = [mark for mark in overlays.find_marks(a) if mark.kind == "advertisement"]
    assert mark.cover


def test_print_a_few_pixels_off_the_name_stays_and_the_name_goes(tmp_path):
    """A page number a few points above the name is print of the report near the name, not
    in it: the name goes, and the margin grown around the name stops short of the number."""
    a = _page()
    _burn(a, NAME, GREY), _burn(a, (584, 752, 591, 756), BLACK), _burn(a, AD_BOX, YELLOW), _burn(a, AD_LINE, LINE)
    marks = {mark.kind: mark for mark in overlays.find_marks(a)}
    assert all(mark.cover for mark in marks.values())
    path = tmp_path / "number.pdf"
    _scanned(path, a)
    result = overlays.clean_pdf(str(path), apply=True)
    assert (result["advertisement"], result["name"]) == (1, 1)
    page = _pixels(path)
    assert page[752:756, 584:591].max() < 60 and page[756:773, 437:597].min() >= 244      # the number stayed, the name went


def test_print_right_against_the_name_stays_and_the_name_goes(tmp_path):
    """A page number with no page left between it and the name. It is outside what is
    covered, and darker than the fading edge of the name: it stays as it is, the name goes,
    and what is light in the row between them is painted."""
    a = _page()
    _burn(a, NAME, GREY), _burn(a, (584, 754, 591, 758), BLACK), _burn(a, AD_BOX, YELLOW), _burn(a, AD_LINE, LINE)
    marks = {mark.kind: mark for mark in overlays.find_marks(a)}
    assert all(mark.cover for mark in marks.values())
    path = tmp_path / "against.pdf"
    _scanned(path, a)
    assert overlays.clean_pdf(str(path), apply=True)["name"] == 1
    page = _pixels(path)
    assert page[754:758, 584:591].max() < 60 and page[758:773, 437:597].min() >= 244       # the number stayed, the name went


def test_a_line_of_the_report_lying_over_the_name_stays():
    """A line of the report may lie right over the name, short of its ends: the page beside
    the name is of one colour there, but the line is read over the name's strokes. It is
    darker than the name's own print, and that is what tells it."""
    a = _page()
    _burn(a, NAME, GREY), _burn(a, (480, 759, 560, 764), BLACK)
    (mark,) = overlays.find_marks(a)
    assert (mark.kind, mark.cover) == ("name", False)


def test_the_fading_edge_of_the_name_goes_with_it(tmp_path):
    """Grey print fades out at its edge. The row under the name, lighter than its print and
    broken where the page shows between the strokes, is the name's own and is painted with it."""
    a = _page()
    _burn(a, NAME, GREY)
    a[773, 445:590:4] = 170
    path = tmp_path / "fade.pdf"
    _scanned(path, a)
    assert overlays.clean_pdf(str(path), apply=True)["name"] == 1
    page = _pixels(path)
    assert page[773, 445:590].min() >= 244 and page[758:773, 437:597].min() >= 244


def test_the_fading_edge_of_a_mark_is_painted_around_print_lying_in_it(tmp_path):
    """A header of the report may end right where the advertisement begins, and its last
    letter meet the soft edge of the patch. The header stays; the rest of that edge goes."""
    a = _page()
    _burn(a, AD_BOX, YELLOW), _burn(a, AD_LINE, LINE), _burn(a, NAME, GREY)
    _letters(a, (176, 9, AD_BOX[0] - 5, 17), BLACK)            # a header line ending a few pixels short of the patch
    a[AD_BOX[1]:AD_BOX[3] - 1, AD_BOX[0] - 1] = (250, 252, 120)  # the patch's soft edge, outside the box
    a[22:26, AD_BOX[0] - 1] = (190, 192, 80)                     # where the last letter's edge is mixed into it
    (mark,) = [mark for mark in overlays.find_marks(a) if mark.kind == "advertisement"]
    assert mark.box == (AD_BOX[0], AD_LINE[1], AD_BOX[2], AD_BOX[3]) and mark.cover
    path = tmp_path / "header.pdf"
    _scanned(path, a)
    assert overlays.clean_pdf(str(path), apply=True)["advertisement"] == 1
    page = _pixels(path)
    assert page[9:17, 176:247].min() < 60                           # the header stayed
    assert page[22:26, AD_BOX[0] - 1].min() < 120 and page[27:32, AD_BOX[0] - 1].min() >= 240


def test_a_band_of_the_page_passing_behind_the_advertisement_is_carried_on_behind_it(tmp_path):
    """The page may be of one colour beside the top of the advertisement and of another
    beside its bottom: a band of the header ends behind it. It is painted as if it went on."""
    a = _page()
    _burn(a, (0, 24, W, 40), NAVY)
    _burn(a, AD_BOX, YELLOW), _burn(a, AD_LINE, LINE), _burn(a, NAME, GREY)
    path = tmp_path / "band.pdf"
    _scanned(path, a)
    assert overlays.clean_pdf(str(path), apply=True)["advertisement"] == 1
    page = _pixels(path)
    assert page[9:22, 254:354].min() >= 250 and abs(page[24:32, 254:354] - NAVY).max() <= 12


def test_a_few_pixels_off_in_the_patch_do_not_keep_the_advertisement(tmp_path):
    """Compression leaves pixels about the red print on the patch a little off its yellow,
    each on its own. That is not a title of the report showing through the patch."""
    a = _page()
    _burn(a, AD_BOX, YELLOW), _burn(a, AD_LINE, LINE), _burn(a, NAME, GREY), _burn(a, (300, 22, 340, 30), RED)
    for x, y in ((262, 22), (270, 25), (284, 28), (292, 23), (346, 24), (350, 27)):
        a[y, x] = (253, 240, 15)
    (mark,) = [mark for mark in overlays.find_marks(a) if mark.kind == "advertisement"]
    assert mark.cover


def test_faint_show_through_counts_where_the_report_s_print_lies_against_the_patch():
    """What shows through the patch may be faint, little more off the yellow than compression
    leaves. Where the report's print passes under the patch it is that print that is seen;
    where nothing lies against the patch it is taken for compression."""

    def page(title):
        a = _page()
        _burn(a, AD_BOX, YELLOW), _burn(a, AD_LINE, LINE), _burn(a, NAME, GREY)
        _letters(a, (270, 24, 330, 30), (243, 224, 15), step=6, width=3)        # bars faintly off the yellow, in a run
        _burn(a, (270, 24, 272, 25), (255, 205, 25))                            # two of their pixels a little more off
        if title:
            _letters(a, (270, 32, 330, 36), BLUE, step=6, width=3)              # the title they come from, right under the patch
        return a

    (mark,) = [mark for mark in overlays.find_marks(page(True)) if mark.kind == "advertisement"]
    assert mark.cover is False
    (mark,) = [mark for mark in overlays.find_marks(page(False)) if mark.kind == "advertisement"]
    assert mark.cover is True


def test_something_of_the_page_ending_behind_the_name():
    """A coloured box of the report may end behind the name: the page beside the name is
    of one colour at its left and of another at its right. That is read, and the name is
    painted each half with what lies beside it."""
    a = _page()
    _burn(a, (300, 752, NAME[0], 780), NAVY)
    _burn(a, NAME, GREY)
    (mark,) = overlays.find_marks(a)
    assert (mark.kind, mark.cover) == ("name", False)


def test_a_rule_of_the_report_beside_the_name_on_its_own_rows_does_not_keep_it(tmp_path):
    """A thin rule of the report may run up to the name on the name's own rows. What lies
    beside the name is of one colour there, unlike print: the name is covered with it, and
    the rule stays as far as it ran."""
    a = _page()
    _burn(a, NAME, GREY), _burn(a, (60, 764, NAME[0], 766), (150, 150, 150))
    (mark,) = overlays.find_marks(a)
    assert (mark.kind, mark.cover) == ("name", True)
    path = tmp_path / "rule.pdf"
    _scanned(path, a)
    assert overlays.clean_pdf(str(path), apply=True)["name"] == 1
    page = _pixels(path)
    assert _flat(page[764:766, 60:436]) and page[764:766, 438:590].min() >= 244          # all but the pixel against the name


def test_text_of_the_report_in_the_text_layer_running_across_the_name_stays_there(tmp_path):
    """A line of the report may run across the name in the text layer. The name is taken out
    of the text layer by its characters; the report's line stays as far as it shows, for
    the characters that lay under the name are not to be told from it."""
    path = tmp_path / "across.pdf"
    _layered(path, footer=True)
    result = overlays.clean_pdf(str(path), apply=True)
    with fitz.open(str(path)) as doc:
        text = doc[0].get_text()
    assert "status of non-US analy" in text and NAME_TEXT not in text and result["wording"] == 1


# ---------- out of what was read off the pages ----------

def test_text_loses_the_marks_and_keeps_the_rest_of_what_was_on_their_lines():
    text = "\n".join([
        AD, WECHAT, SIGN, QR, "标题：" + LABEL,
        "Goldman Sachs | " + LABEL + " | Americas: Semiconductors", "Peter Weed +1 917 344 8390 " + LABEL,
        "Source: " + LABEL + "; see appendix.", "  Revenue grew 8%.", "   ",
        "说明与注释：图中包含水印文字“" + LABEL + "”。", "- 水印文字：" + LABEL,
        "说明与注释：底部标注Source: Nomura。右下角有水印文字“" + LABEL + "”。",
        "坐标轴·图例·标签：纵轴为 TWD；图中带有水印“" + LABEL + "”；横轴为月份。",
        "本研究讨论数字水印技术在图片版权保护中的应用。"])
    assert overlays.strip_marks(text) == "\n".join([
        "Goldman Sachs | | Americas: Semiconductors", "Peter Weed +1 917 344 8390",
        "Source: ; see appendix.", "  Revenue grew 8%.", "   ",
        "说明与注释：底部标注Source: Nomura。", "坐标轴·图例·标签：纵轴为 TWD；横轴为月份。",
        "本研究讨论数字水印技术在图片版权保护中的应用。"])
    assert overlays.strip_marks(None) == ""


def test_a_note_on_a_mark_goes_even_when_the_reader_got_its_name_wrong():
    """A reader of a figure notes the mark on it and may misread the name. What tells the
    note is where it starts and that it holds nothing of the report; a line of the report's
    own that mentions a watermark, a number it says was hidden by one, stays."""
    odd = "说明与注释：右下角有水印文字“见星球”。"
    hidden = "Portfolio59 | Accepted | -1.76% (数值被水印遮挡，根据可见部分推测) | 8.67%"
    own = "说明与注释：图中有一条位于约 -42bp 处的浅蓝色水平参考线，右侧带有水印文字。"
    text = "\n".join([odd, "微信：zxq1848", "加微信号：zxq1848", "说明与注释：乙哥的资讯圈", hidden, own])
    assert overlays.strip_marks(text) == "\n".join([hidden, own])


def test_a_block_loses_its_marks_its_cells_too_and_goes_when_nothing_is_left():
    table = {"kind": "table", "header_rows": 1,
             "text": "Goldman Sachs | " + LABEL + " | Americas\n2025 | 100 | 3.2x\n" + LABEL,
             "cells": [["Goldman Sachs", LABEL, "Americas"], ["2025", "100", "3.2x"], [LABEL]]}
    assert overlays.strip_block(table) is True
    assert table["cells"] == [["Goldman Sachs", "", "Americas"], ["2025", "100", "3.2x"]] and table["header_rows"] == 1
    assert table["text"] == "Goldman Sachs |  | Americas\n2025 | 100 | 3.2x"
    note = {"kind": "image", "text": "说明与注释：图中包含水印“" + LABEL + "”。", "missing": False}
    assert overlays.strip_block(note) is False and note["text"] == ""        # it said nothing else
    unread = {"kind": "text", "text": "[未识别：" + LABEL + "]", "missing": True}
    assert overlays.strip_block(unread) is True                               # a block a reader failed on stays due


def test_a_mark_cut_short_goes_too_and_the_platform_s_name_inside_the_report_s_text_stays():
    """A reader may take down only the beginning of the name, or the end of it: in a
    table cell, where a line of the text layer ends, in a note; and may get the name after
    the platform's wrong altogether, or the handle. What is left of the name goes. The
    platform's name on its own, with the report's text running on from it, is the
    report's and stays."""
    own = "甲方星球是腾讯投资的付费社区，用户规模持续增长。"
    text = "\n".join([
        "www.gs.com/research/hedge.html. 甲方星球·乙哥的资", "Investors should consider this report. 甲方星球。乙",
        "…estimates 加微信：zxq", "加微值: zxqt848", "说明与注释：甲方星球", "转写图中可见的全部文字：甲方星球",
        "坐标轴·图例·标签：甲方星球 资讯圈", "微信扫码加入星球 / 甲方星球", "甲方星球", "## 甲方星球：乙哥的资讯圈",
        "甲方星球：猿", "甲方星球·外资投行研报", "[图表: 甲方星球：我]",
        "|  |  | 甲方星球 |  |  |", "| 1 | AUD = USD (Australian $) | 甲方星球： | 0.7 | 0.7 | 0.4%",
        "Price Deck | 3Q26: Micro Narratives, But 方星球：Macro Matters | 08-Jul-26",
        "China Spodumene 6% | min CIF | 1,567 |  | 1,660 的资讯圈 | -5.6%", own, "  Revenue grew 8%.",
        "腾讯2026年三季度业绩点评：微信MAU同比增长，视频号广告收入超预期。"])
    assert overlays.strip_marks(text) == "\n".join([
        "www.gs.com/research/hedge.html.", "Investors should consider this report.",
        "…estimates", "| 1 | AUD = USD (Australian $) | | 0.7 | 0.7 | 0.4%",
        "Price Deck | 3Q26: Micro Narratives, But Macro Matters | 08-Jul-26",
        "China Spodumene 6% | min CIF | 1,567 |  | 1,660 | -5.6%", own, "  Revenue grew 8%.",
        "腾讯2026年三季度业绩点评：微信MAU同比增长，视频号广告收入超预期。"])


def test_cells_of_a_table_lose_the_pieces_of_a_mark_in_them():
    table = {"kind": "table", "cells": [
        ["SX/EW", "Mt", "3.4", "甲方星球：乙哥的资讯", "3.5"],
        ["公众号：乙哥读研报", "资讯圈 E (02/01/2024)", "$2.98"],
        ["Stock Rating", "", "的资讯圈 11/30/2026", "", "% of Rating"],
        ["乙姐的资讯圈", "丙哥的资讯圈", "方星球：乙哥的资讯"],
        ["China", "1,660 的资讯圈", "-5.6%"],
        ["Asia", "甲方星球是腾讯投资的付费社区", "2.1"]]}
    table["text"] = "\n".join(" | ".join(row) for row in table["cells"])
    assert overlays.strip_block(table) is True
    assert table["cells"] == [
        ["SX/EW", "Mt", "3.4", "", "3.5"],
        ["", "E (02/01/2024)", "$2.98"],
        ["Stock Rating", "", "11/30/2026", "", "% of Rating"],
        ["China", "1,660", "-5.6%"],
        ["Asia", "甲方星球是腾讯投资的付费社区", "2.1"]]


def test_the_names_come_from_the_environment_and_without_them_nothing_is_a_mark(monkeypatch):
    wording = overlays.Wording.from_env(json.dumps(NAMES))
    assert wording.sought == overlays.Wording(**NAMES).sought and wording.sign.search(SIGN)
    assert overlays.Wording.from_env("not json").sought == overlays.NEVER.pattern
    assert overlays.Wording.from_env(json.dumps({"account": "乙哥", "whoever": "x"})).account == "乙哥"
    monkeypatch.setattr(overlays, "WORDING", overlays.Wording())
    text = "\n".join([AD, WECHAT, SIGN, QR, LABEL, "Body of the report"])
    assert overlays.strip_marks(text) == text


# ---------- the print set across the middle of the page ----------
DIAGONAL_TEXT = "方星球：乙哥的资讯圈"      # the channel of the tests' own, set across the page
SCAN = 2.78                               # pixels to a point of a scan
LINES = [(60 + 17 * i, 68 + 17 * i, 60, 550) for i in range(40)]      # lines of the report: top, bottom, x0, x1


def _colour(given) -> tuple:
    """A colour as the page drawing takes it: three floats, or one grey three times."""
    return tuple(given) if isinstance(given, (tuple, list)) else (given,) * 3


def _scans(path, pages):
    """A file of scans, one page to each list in ``pages``, every page a picture of the whole
    page. What is drawn on a page, in points: ``("line", top, bottom, x0, x1[, colour])`` a
    line of the report's own print, in black or in a colour given as three floats; ``("box", x0, y0, x1, y1, colour)`` a shading of the
    report's own, grey or of a colour given as three floats; ``("print", dx, dy[, colour
   [, opacity]])`` the channel's name in grey across the middle of the page, reading up to
    the right, its middle so far from the page's."""
    with fitz.open() as out, fitz.open() as sheet:
        for drawn in pages:
            page = sheet.new_page(width=W, height=H)
            for item in drawn:
                if item[0] == "line":
                    page.draw_rect(fitz.Rect(item[3], item[1], item[4], item[2]), color=None, fill=_colour(item[5] if len(item) > 5 else 0))
                elif item[0] == "box":
                    page.draw_rect(fitz.Rect(*item[1:5]), color=None, fill=_colour(item[5]))
                else:
                    middle = fitz.Point(W / 2 + item[1], H / 2 + item[2])
                    start = middle + (-fitz.get_text_length(DIAGONAL_TEXT, fontname="china-s", fontsize=22) / 2, 7)
                    page.insert_text(start, DIAGONAL_TEXT, fontname="china-s", fontsize=22, color=_colour(item[3] if len(item) > 3 else 0.68),
                                     fill_opacity=item[4] if len(item) > 4 else 1, morph=(middle, fitz.Matrix(45)))
            pix = page.get_pixmap(matrix=fitz.Matrix(SCAN, SCAN), colorspace=fitz.csRGB)
            target = out.new_page(width=W, height=H)
            target.insert_image(target.rect, pixmap=pix)
        out.save(str(path))


def _scanned_pixels(path, number=0):
    """The pixels of the picture a page is, as the page was scanned."""
    with fitz.open(str(path)) as doc:
        return overlays._Page(doc[number], set()).pictures[0].pixels.astype(int).copy()


def _alike_of(path):
    """How like the template of the print the best place about the middle of the first page is."""
    with fitz.open(str(path)) as doc:
        return overlays._seek(doc[0])[5]


@pytest.fixture
def diagonal(tmp_path, monkeypatch):
    """The template of the print, kept from a file of the tests' own that has it on every
    page after the first and the report's own print on some of them; the module is told
    where it is kept."""
    source = tmp_path / "known.pdf"
    _scans(source, [[("line", *line) for line in LINES] + [("print", 0, 0)] if i % 2 == 0 else [("print", 0, 0)]
              for i in range(6)])
    kept = tmp_path / "diagonal.png"
    assert overlays.diagonal_template_from(str(source), str(kept)) is True
    monkeypatch.setattr(overlays, "DIAGONAL", kept)
    overlays.diagonal_template.cache_clear()
    return kept


def test_the_print_across_the_middle_of_the_page_goes_and_the_report_s_own_print_stays(tmp_path, diagonal):
    """Most of these pages are one scan, and the scan carries a third mark: the channel's
    name set across the middle of the page, diagonally, a thin grey line -- faint to the eye
    only because it is thin. It cannot be told from the fading edge of the report's own
    print by its colour, so it is found by its shape, a template of it looked for about the
    middle of the page turned to lay it flat, and taken out of the picture itself: in a zone
    about its strokes what stands out from the paper, in the paper's own colour, goes; the
    report's print, blacker than the mark ever is, stays to the pixel."""
    path = tmp_path / "report.pdf"
    _scans(path, [[("print", 0, 0)], [("line", *line) for line in LINES] + [("print", 0, 0)]])
    assert _alike_of(path) >= overlays.DIAGONAL_LEAST
    before = _scanned_pixels(path, 1)
    result = overlays.clean_pdf(str(path), apply=True)
    assert result["diagonal"] == 2
    after = _scanned_pixels(path, 1)
    black = before.max(axis=-1) < 60
    assert (after[black] == before[black]).all()                 # every pixel of the report's own print as it was
    grey = (before.mean(axis=-1) > 100) & (before.mean(axis=-1) < 250)
    away = ~overlays._widened(black, 3)                          # not the fading edge of the report's print
    assert grey[away].sum() > 1000                                # the print was there
    left = after.mean(axis=-1)[grey & away]
    assert left.min() >= 245 and (left < 250).sum() < 20           # and nothing of it is left that stands out
    assert _alike_of(path) < overlays.DIAGONAL_NEAR


def test_the_print_a_little_off_where_the_template_puts_it_goes_all_the_same(tmp_path, diagonal):
    path = tmp_path / "off.pdf"
    _scans(path, [[("print", 9, -7)]])
    before = _scanned_pixels(path)
    assert overlays.clean_pdf(str(path), apply=True)["diagonal"] == 1
    after = _scanned_pixels(path)
    grey = (before.mean(axis=-1) > 100) & (before.mean(axis=-1) < 250)
    assert grey.sum() > 1000 and after.mean(axis=-1)[grey].min() >= 250


def test_a_page_without_the_print_is_left_as_it_is(tmp_path, diagonal):
    path = tmp_path / "plain.pdf"
    _scans(path, [[("line", *line) for line in LINES]])
    was = path.read_bytes()
    assert overlays.clean_pdf(str(path), apply=True)["diagonal"] == 0
    assert path.read_bytes() == was


def test_without_the_template_nothing_is_looked_for(tmp_path):
    assert overlays.diagonal_template() is None
    path = tmp_path / "report.pdf"
    _scans(path, [[("line", *line) for line in LINES] + [("print", 0, 0)]])
    was = path.read_bytes()
    assert overlays.clean_pdf(str(path), apply=True)["diagonal"] == 0
    assert path.read_bytes() == was


def test_a_page_is_believed_on_what_the_other_pages_of_its_file_show(tmp_path, diagonal, monkeypatch):
    """On a page covered with the report's print little of the mark may show, too little to
    be known by itself. The mark is looked for on every page of a file before anything is
    done to any of them: where a page shows what it does show at the place the other pages
    have it, it is the mark all the same; what lies elsewhere is not."""
    monkeypatch.setattr(overlays, "DIAGONAL_LEAST", 0.6)        # a page covered with the report's print is not that like the template
    dense = [("line", *line) for line in LINES] + [("print", 0, 0)]
    path = tmp_path / "report.pdf"
    _scans(path, [[("print", 0, 0)], dense, [("line", *line) for line in LINES] + [("print", 40, 0)]])
    assert overlays.clean_pdf(str(path), apply=True)["diagonal"] == 2      # believed where the other pages have it; not elsewhere
    alone = tmp_path / "alone.pdf"
    _scans(alone, [dense])
    assert overlays.clean_pdf(str(alone), apply=True)["diagonal"] == 0     # on its own it is not known


def test_a_file_whose_pages_all_show_little_of_the_print_is_believed_where_a_few_read_like_it(tmp_path, diagonal, monkeypatch):
    """Where the report's print lies over the print on every page of a file, no page is like
    the template enough to be known by itself, and the file was left as it was. A page that
    reads like it a little is the print all the same where three pages at least of the file
    read like it a little at that place; where one or two do, nothing is done."""
    def dense(offset):                                         # the report's lines, and the print over them; pages differ
        return [("line", top + offset, bottom + offset, x0, x1) for top, bottom, x0, x1 in LINES] + [("print", 0, 0)]

    monkeypatch.setattr(overlays, "DIAGONAL_LEAST", 0.6)        # no page of these files is that like the template
    path = tmp_path / "three.pdf"
    _scans(path, [dense(5 * i) for i in range(3)])
    assert overlays.clean_pdf(str(path), apply=True)["diagonal"] == 3
    few = tmp_path / "two.pdf"
    _scans(few, [dense(0), dense(5), [("line", top, bottom, x0, x1) for top, bottom, x0, x1 in LINES]])
    was = few.read_bytes()
    assert overlays.clean_pdf(str(few), apply=True)["diagonal"] == 0 and few.read_bytes() == was


def test_the_print_over_a_shading_of_the_report_goes_and_the_shading_stays(tmp_path, diagonal):
    """Over a shading of the report's own the mark is of the shading's colour, darker; it is
    read against the ground it stands on, and the ground is left even."""
    box = (150, 250, 460, 540)
    path = tmp_path / "table.pdf"
    _scans(path, [[("box", *box, 0.9)] + [("line", *line) for line in LINES if box[1] < line[0] < box[3]] + [("print", 0, 0)]])
    before = _scanned_pixels(path)
    assert overlays.clean_pdf(str(path), apply=True)["diagonal"] == 1
    after = _scanned_pixels(path)
    black = before.max(axis=-1) < 60
    assert (after[black] == before[black]).all()
    x0, y0, x1, y1 = (int(value * SCAN) for value in box)
    shading = np.zeros(black.shape, dtype=bool)
    shading[y0 + 6:y1 - 6, x0 + 6:x1 - 6] = True
    shading &= ~overlays._widened(black, 3)                    # the shading itself, off its lines and their fading edge
    level = before.mean(axis=-1)
    even, print = shading & (level >= 229), shading & (level > 100) & (level < 215)       # the shading where it is drawn, 229; what is darker on it is the print's edge
    assert even.sum() > 1000 and print.sum() > 500
    assert (after[even] == before[even]).all()                      # the shading is left as it was
    assert (after.mean(axis=-1)[shading & (level >= 215)] == 229).all()      # and, a ground of one colour, nothing of the print's fading edge stays on it
    off = np.abs(after.mean(axis=-1)[print] - 230)                  # and the print over it is the shading now
    assert (off <= 2).mean() >= 0.98 and off.max() <= 30            # all but at the shading's edge and the lines' fading edge


def test_on_paper_of_one_colour_the_print_s_place_takes_the_paper_s_colour_and_not_the_specks_of_it(tmp_path, diagonal):
    """A page born digital has paper of one colour; what else a reading of the paper finds is
    the specks the compressing of the picture leaves about what is drawn. Filled at random
    with those, the strokes of the print would be a speckle where all about is one colour --
    seen by one who brings the contrast up. The place takes the paper's colour itself; the
    specks of the paper elsewhere stay as they were."""
    specks = ((170, 275, 250, 325), (362, 467, 442, 517))         # light patches of the page off the print's band, within what is read for the paper
    path = tmp_path / "digital.pdf"
    _scans(path, [[("box", *box, 0.96) for box in specks] + [("print", 0, 0)]])
    before = _scanned_pixels(path)
    assert overlays.clean_pdf(str(path), apply=True)["diagonal"] == 1
    after = _scanned_pixels(path)
    patches = np.zeros(before.shape[:2], dtype=bool)
    for box in specks:
        x0, y0, x1, y1 = (int(value * SCAN) - 2 for value in box)
        patches[y0:y1 + 4, x0:x1 + 4] = True
    grey = (before.mean(axis=-1) > 100) & (before.mean(axis=-1) < 250) & ~patches
    assert grey.sum() > 1000 and (after.mean(axis=-1)[grey] == 255).all()       # the print's place is the one colour of the paper
    speck = patches & (before.mean(axis=-1) < 252)
    assert speck.sum() > 1000 and (after[speck] == before[speck]).all()         # the specks of the paper stay as they were


def test_a_page_shown_turned_is_not_read_for_the_print(tmp_path, diagonal):
    path = tmp_path / "turned.pdf"
    _scans(path, [[("print", 0, 0)]])
    with fitz.open(str(path)) as doc:
        doc[0].set_rotation(90)
        doc.save(str(path), incremental=True, encryption=fitz.PDF_ENCRYPT_KEEP)
    assert overlays.clean_pdf(str(path), apply=True)["diagonal"] == 0


def test_nothing_is_kept_as_the_template_from_a_file_without_the_print(tmp_path):
    plain = tmp_path / "plain.pdf"
    _scans(plain, [[("line", top + 5 * i, bottom + 5 * i, x0, x1) for top, bottom, x0, x1 in LINES] for i in range(5)])
    assert overlays.diagonal_template_from(str(plain), str(tmp_path / "none.png")) is False


def test_a_place_of_one_colour_has_no_likeness_to_the_template(diagonal):
    """A page blank about its middle is not, by a division by next to nothing, very like the
    template after all."""
    template = overlays.diagonal_template()[1]
    assert overlays._alike(np.full((template.shape[0] + 40, template.shape[1] + 40), 255.0), template)[2] == 0.0


SHADING = (1.0, 1.0, 0.5)                 # the shading of a table's row
HEADING = (0.78, 0.16, 0.12)                 # the red of a table's heading band
LAID = 0.6                               # how much of the print there is of a pixel it lies on: the rest shows through


def test_the_print_over_a_table_s_shaded_rows_goes_and_the_rows_stay_their_colour(tmp_path, diagonal):
    """Tables shade their rows. Under the middle of the print -- a band some seventy pixels
    across -- a ring about a pixel reads nothing but the band, and the pixel was given the
    paper's colour for its ground: on a row's shading the print then stood out from paper by
    more than a shading does, passed for a line of the report's own crossing the zone, and
    stayed, readable. The ground is read along the row the pixel lies in; and on a ground of
    a decided colour the print is that colour darker, drawn toward grey, which is not the
    ground's hue: it is known by its chroma lying on the ground's own. The print goes; the
    rows stay their colour, and the report's black print on them stays to the pixel."""
    rows = [(60, 300 + 40 * i, 560, 336 + 40 * i) for i in range(6)]      # six shaded rows, the print across their middle
    path = tmp_path / "table.pdf"
    _scans(path, [[("box", *row, SHADING) for row in rows]
                  + [("line", top, bottom, x0, x1) for top, bottom, x0, x1 in LINES if 300 < top and bottom < 540]
                  + [("print", 0, 0, 0.68, LAID)]])
    before = _scanned_pixels(path)
    assert overlays.clean_pdf(str(path), apply=True)["diagonal"] == 1
    after = _scanned_pixels(path)
    black = before.max(axis=-1) < 60
    assert (after[black] == before[black]).all()
    shaded = np.zeros(black.shape, dtype=bool)
    for x0, y0, x1, y1 in rows:
        a, b, c, d = (int(value * SCAN) for value in (x0, y0, x1, y1))
        shaded[b + 3:d - 3, a + 3:c - 3] = True
    shaded &= ~overlays._widened(black, 2)
    yellow = (before[..., 0] - before[..., 2] > 40) & shaded               # the shading: not its fading edge, not the paper between the rows
    assert yellow.sum() > 2000
    assert (after[..., 0] - after[..., 2])[yellow].min() >= 30              # yellow still, wherever the rows were yellow
    assert _alike_of(path) < overlays.DIAGONAL_NEAR


def test_the_print_over_a_heading_band_goes_and_the_band_stays(tmp_path, diagonal):
    """A table's heading band is a dark red, darker than the report's black print has to be
    to be told from the print. The band was kept whole as the report's own print, the print
    on it with it. What is kept as the report's print is dark and grey; a dark colour is
    ground. On it the print is the red lighter, of the red's own chroma. It goes, and no
    pixel of the band comes out light."""
    band = (60, 402, 560, 440)                                           # the print crosses it and the paper above and below
    path = tmp_path / "band.pdf"
    _scans(path, [[("box", *band, HEADING)] + [("line", top + 200, bottom + 200, x0, x1) for top, bottom, x0, x1 in LINES[:12]]
                  + [("print", 0, 0, 0.68, LAID)]])
    before = _scanned_pixels(path)
    assert _alike_of(path) >= overlays.DIAGONAL_LEAST
    assert overlays.clean_pdf(str(path), apply=True)["diagonal"] == 1
    after = _scanned_pixels(path)
    black = before.max(axis=-1) < 60
    assert (after[black] == before[black]).all()
    red = (before[..., 0] - before[..., 1] > 60) & ~overlays._widened(black, 2)
    assert red.sum() > 2000
    assert (after[..., 0] - after[..., 1])[red].min() >= 60                 # red still, wherever the band was
    assert (after.min(axis=-1)[red] <= before.min(axis=-1)[red] + 10).all()      # and nothing of it comes out lighter
    assert _alike_of(path) < overlays.DIAGONAL_NEAR


def test_a_page_that_cannot_be_read_is_left_and_counted_and_the_rest_of_the_file_is_done(tmp_path, diagonal, monkeypatch):
    """A file cut short in its download: one page's content is not to be read. That page is
    left as it is and counted; the pages that can be read are done."""
    path = tmp_path / "cut.pdf"
    _scans(path, [[("print", 0, 0), ("line", *LINES[0])], [("print", 0, 0), ("line", *LINES[1])]])     # two pictures, not one shown twice
    read = overlays.clean_page

    def second_page_is_broken(page, *args, **kwargs):
        if page.number == 1:
            raise ValueError("bad xref")
        return read(page, *args, **kwargs)

    monkeypatch.setattr(overlays, "clean_page", second_page_is_broken)
    result = overlays.clean_pdf(str(path), apply=True)
    assert (result["unreadable"], result["pages"], result["diagonal"]) == (1, 1, 1)
    assert _alike_of(path) < overlays.DIAGONAL_NEAR                           # the first page was done


def test_the_report_s_own_print_of_a_dark_colour_is_kept_like_its_black(tmp_path, diagonal):
    """A scan's black type comes out of the compressing of the picture fringed with colour,
    and type may be of a dark colour to begin with. Darker than the print ever is on paper,
    it is the report's own, of whatever colour, and stays to the pixel: dots of a dark blue
    under the print, with nothing to carry them across the zone for the rule of lines."""
    dots = [("line", top, top + 1.2, x0, x0 + 1.2, (0.08, 0.04, 0.16))
            for top in range(300, 541, 7) for x0 in range(150, 451, 9)]
    path = tmp_path / "navy.pdf"
    _scans(path, [dots + [("print", 0, 0)]])
    before = _scanned_pixels(path)
    assert overlays.clean_pdf(str(path), apply=True)["diagonal"] == 1
    after = _scanned_pixels(path)
    dark = before.mean(axis=-1) < 60
    assert dark.sum() > 1000
    assert (after[dark] == before[dark]).all()
    assert _alike_of(path) < overlays.DIAGONAL_NEAR
