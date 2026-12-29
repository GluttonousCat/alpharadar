# -*- encoding: utf-8 -*-
"""The marks a forwarding channel prints over the reports it passes on: a small
advertisement at the top of every page and the channel's name at the bottom right.

Both are found by where they sit on the page and what they look like, never by their
wording: a page that does not match is left as it is. Nothing of a mark is left in the
file for anybody to find. What the forwarding tool added to a page's own content is taken
out of it; a mark in the text layer is taken out as text, character by character; one
burnt into the page image is painted out of the image itself. A name that lies over the
report's own print is taken out pixel by pixel, the print kept where it is darker than
the name. How the channel words its marks -- the names -- is not written here: it comes
from the environment, see ``Wording``.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import tempfile

import numpy as np

from core.config import get_config
from core.logger import get_logger
from core.paths import project_root
from tools.pdf.text import FITZ_LOCK

logger = get_logger(__name__)

DPI = 72                    # one pixel is one point: what is found is where it is painted
# Where the marks sit, as shares of the page's width and height: x0, x1, y0, y1.
ADVERTISEMENT = (0.25, 0.75, 0.0, 0.14)
NAME = (0.60, 1.0, 0.925, 1.0)
# The name is of one width and ends one way from the right edge of the page, as shares of
# the width: its left edge, its right edge, and where its right edge may fall.
NAME_LEFT, NAME_RIGHT, NAME_EDGE = 0.716, 0.9745, (0.965, 0.985)
# Pixels added around a mark before it is covered, so that the fading edge of its letters
# goes too; and how much wider than the patch the line of print above it may be taken to be.
GROW, WIDE = 3, 4
# How far two colours may lie apart to count as the one background, and how far the fading
# edge of a mark may lie from the page around it and still be the mark's: print of the
# report comes up to a mark when it lies further from the page than that.
ALIKE, FRINGE = 40, 70
# Stray pixels to a line beside a mark that are still its fading edge, and not print.
SPARSE = 2
# How dark (or how saturated) a pixel right against a mark has to be to be print of the
# report and not the fading edge of the mark; the share of the rows of a mark on which the
# page has to be of different colours at its two ends before something of the report is
# taken to end behind it; how many pixels well off the patch's yellow it takes, in a run,
# for something of the report to be seen through it without the report's print lying
# against it; and how many pixels of print darker than a name it takes inside it.
TOUCH, SHARE, STRONG, SEEN = 120, 0.5, 3, 30
# How much darker than a name's own print the report's print lying over it has to be to be
# kept when the name is taken out; and at what quality a page that was painted in is put back.
DARKER, QUALITY = 45, 92
WHITE = (1.0, 1.0, 1.0)
YELLOW, RED = (255.0, 230.0, 0.0), (255.0, 0.0, 0.0)      # the patch and the line of contact printed on it
PATCH = (YELLOW, RED)
# The red the line of contact is printed in: red above, green and blue below, and red above
# green by at least; and how far off the patch's own yellow, read round the line, a pixel
# may lie and still be the patch: a band of the report's or a photograph is further off it.
RED_INK, EVEN = (190, 160, 80, 70), 24


@dataclass(frozen=True)
class Mark:
    kind: str               # advertisement / name
    box: tuple              # x0, y0, x1, y1 in pixels of the render
    cover: bool = True      # whether nothing of the report is seen in or through it, so that covering it takes nothing of the report away


def _solid(mask, left=0, top=0, keep=0.3):
    """Box of the rows and columns holding most of a mask, and how full the box is. The
    columns are read on the rows chosen and the rows again on the columns chosen, so that
    print of another kind on the same rows does not widen the box. ``left`` and ``top`` put
    the box back on the page when the mask is a crop."""
    rows = mask.sum(axis=1)
    if rows.max() < 2:
        return None
    on = rows >= keep * rows.max()
    y0, y1 = int(np.argmax(on)), len(rows) - int(np.argmax(on[::-1]))
    cols = mask[y0:y1].sum(axis=0)
    if cols.max() < 2:
        return None
    on = cols >= keep * cols.max()
    x0, x1 = int(np.argmax(on)), len(cols) - int(np.argmax(on[::-1]))
    rows = mask[:, x0:x1].sum(axis=1)
    on = rows >= keep * rows.max()
    y0, y1 = int(np.argmax(on)), len(rows) - int(np.argmax(on[::-1]))
    return (x0 + left, y0 + top, x1 + left, y1 + top), float(mask[y0:y1, x0:x1].mean())


def _crop(pixels, where):
    h, w = pixels.shape[:2]
    x0, x1, y0, y1 = int(w * where[0]), int(w * where[1]), int(h * where[2]), int(h * where[3])
    return pixels[y0:y1, x0:x1], x0, y0


def _yellow(pixels):
    return (pixels[..., 0] > 200) & (pixels[..., 1] > 180) & (pixels[..., 2] < 110)


def _ink(pixels, limit=200):
    return pixels.max(axis=2) < limit


def _median(pixels):
    return np.median(pixels.reshape(-1, 3), axis=0) if pixels.size else np.full(3, 255.0)


def _unlike(pixels, gap=30):
    """Pixels unlike the colour at the two ends of their own row: print on any background.
    Read row by row, so that a margin of the page above a coloured band is not taken for
    print on the band; and against each end on its own, so that where a band of the report's
    ends behind what is read -- the page one colour at the left end of the rows and another
    at the right -- neither the band nor the page about it is taken for print."""
    if pixels.shape[0] == 0 or pixels.shape[1] < 8:
        return np.zeros(pixels.shape[:2], dtype=bool)
    print_ = np.ones(pixels.shape[:2], dtype=bool)
    for ends in (pixels[:, :3], pixels[:, -3:]):                          # three columns at each end of a row
        colour = np.median(ends, axis=1)                                  # the colour of that row's background there
        print_ &= np.abs(pixels - colour[:, None, :]).max(axis=2) > gap
    return print_


def _run(mask) -> int:
    """How many pixels the largest run of neighbours set in a mask holds."""
    seen = np.zeros(mask.shape, bool)
    largest = 0
    for y, x in np.argwhere(mask):
        if seen[y, x]:
            continue
        stack, size = [(int(y), int(x))], 0
        seen[y, x] = True
        while stack:
            cy, cx = stack.pop()
            size += 1
            for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                if 0 <= ny < mask.shape[0] and 0 <= nx < mask.shape[1] and mask[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    stack.append((ny, nx))
        largest = max(largest, size)
    return largest


def _shows(pixels, box) -> int:
    """How much something of the report shows through the yellow patch: the pixels, off the
    patch's own yellow by as much as text under it makes them, that lie in a run with other
    pixels off it. The patch lets a little of the page through, and where something of the
    report lies under it its yellow is no longer even. What compression leaves about the
    edges of the patch and its red print is less off than that, or lies each on its own:
    none of it is counted."""
    x0, y0, x1, y1 = box
    patch = pixels[y0:y1, x0:x1]
    if patch.size == 0:
        return 0
    mask = _yellow(patch)
    inner = mask.copy()
    for dy in range(-2, 3):                   # the patch well away from its edge and its red line
        for dx in range(-2, 3):
            inner &= np.roll(np.roll(mask, dy, axis=0), dx, axis=1)
    inner[:2], inner[-2:], inner[:, :2], inner[:, -2:] = False, False, False, False
    if inner.sum() < 12:
        return 0
    off = np.abs(patch - np.median(patch[inner], axis=0)).max(axis=2)
    uneven = inner & (off > 12)
    if int(uneven.sum()) < 6 or _run(uneven) < 4:
        return 0
    return int((uneven & (off >= 20)).sum())


def _print_above(pixels, box):
    """The box grown to take in the line of print centred right above it, when there is one.
    That line is about as wide as the patch: print of the report on the same rows, further
    out than a few pixels past the ends of the patch, is not taken for part of it."""
    h, w = pixels.shape[:2]
    x0, y0, x1, y1 = box
    height = y1 - y0
    lx0, lx1 = max(0, x0 - WIDE), min(w, x1 + WIDE)
    ly0, ly1 = max(0, y0 - int(2.4 * height)), max(1, y0 - max(1, height // 10))
    if ly1 - ly0 < 3 or lx1 - lx0 < 3:
        return box
    found = _solid(_unlike(pixels[ly0:ly1, lx0:lx1]), lx0, ly0, keep=0.1)
    if not found:
        return box
    px0, py0, px1, py1 = found[0]
    return (min(x0, px0), min(y0, py0), max(x1, px1), y1) if 0.4 * height <= py1 - py0 <= 2.0 * height else box


def _mode(pixels):
    """The colour most of the pixels are of, as the median of those near it: the page's own
    colour, where a line of the report crosses the patch read."""
    if pixels.size == 0:
        return np.full(3, 255.0)
    flat = pixels.reshape(-1, 3)
    level = (flat // 32).astype(int)
    bins = level[:, 0] * 64 + level[:, 1] * 8 + level[:, 2]
    return np.median(flat[bins == np.bincount(bins).argmax()], axis=0)


def _one_colour(pixels) -> bool:
    """Whether a patch beside a box is of one colour, each of its rows: all but two of the
    pixels of a row within ``ALIKE`` of the row's colour. A band or a line of the page
    passing through the patch leaves it so; print of the report on its rows does not."""
    if pixels.shape[0] == 0 or pixels.shape[1] == 0:
        return True
    return all(int((np.abs(row - _mode(row)).max(axis=1) <= ALIKE).sum()) >= row.shape[0] - 2 for row in pixels)


def _around(pixels, box) -> tuple:
    """The colour of the page beside each row of a box, at its left end and at its right,
    and for each row whether what was read at each end is of one colour. Where a line of
    the report crosses what was read, the most common colour is still that of the page,
    but what was read is not of one colour then: its colour is not to be leaned on."""
    h, w = pixels.shape[:2]
    x0, y0, x1, y1 = box
    gap = max(2, int(0.004 * w))
    left, right = slice(max(0, x0 - gap - 12), max(1, x0 - gap)), slice(min(w - 1, x1 + gap), min(w, x1 + gap + 12))
    around, mixed = [], []
    for y in range(y0, y1):
        ends = [pixels[max(0, y - 1):min(h, y + 2), end] for end in (left, right)]
        around.append((y, *(_mode(end) for end in ends)))
        mixed.append([not _one_colour(end) for end in ends])
    return around, np.array(mixed, dtype=bool).reshape(len(around), 2)


def _sides(around) -> tuple:
    lefts = np.array([left for _, left, _ in around]) if around else np.full((0, 3), 255.0)
    rights = np.array([right for _, _, right in around]) if around else lefts
    return lefts, rights


def _ends(pixels, box) -> tuple:
    """What the page is beside each row of a box: its colour at the left end and at the
    right, whether either end was read where print lies, and whether the two ends are of
    different colours where neither was."""
    around, mixed = _around(pixels, box)
    lefts, rights = _sides(around)
    apart = (np.abs(lefts - rights).max(axis=1) > ALIKE) & ~mixed.any(axis=1) if len(lefts) else np.zeros(0, dtype=bool)
    return lefts, rights, mixed, apart


def _rgb(colour):
    return tuple(float(c) / 255 for c in colour)


def _fill(pixels, box) -> list:
    """Rectangles in pixels that cover a box, each with the colour of the page beside it.
    The page is taken to go on behind the box as it is beside each of its rows: where a band
    or a line of it passes behind the box on some rows, seen alike at both ends of those
    rows, it is carried on behind it, and the rest is one rectangle. Where the page is of
    different colours at the two ends of most rows, each row is given half of each."""
    x0, y0, x1, y1 = box
    around, _ = _around(pixels, box)
    if not around:
        return [(x0, y0, x1, y1, WHITE)]
    lefts, rights = _sides(around)
    main = np.median(lefts, axis=0)
    if np.abs(main - np.median(rights, axis=0)).max() > ALIKE:
        out = []
        for y, left, right in around:
            row = ([(x0, x1, left)] if np.abs(left - right).max() <= ALIKE
                   else [(x0, (x0 + x1) // 2, left), ((x0 + x1) // 2, x1, right)])
            out += [(xa, y, xb, y + 1, _rgb(colour)) for xa, xb, colour in row]
        return out
    rows = [left if np.abs(left - right).max() <= ALIKE and np.abs(left - main).max() > ALIKE else None
            for left, right in zip(lefts, rights)]
    for index in np.flatnonzero([row is not None for row in rows]):
        if (index == 0 or rows[index - 1] is None) and (index == len(rows) - 1 or rows[index + 1] is None):
            rows[index] = None               # one row of another colour on its own is not a band or a line
    out, start = [], 0
    for index in range(1, len(rows) + 1):       # a strip ends where the rows beside the box are of another colour
        if index < len(rows) and (rows[index] is None) == (rows[start] is None) \
                and (rows[start] is None or np.abs(rows[index] - rows[start]).max() <= ALIKE):
            continue
        out.append((x0, y0 + start, x1, y0 + index, _rgb(main if rows[start] is None else rows[start])))
        start = index
    return out


def _expected(box, fill) -> np.ndarray:
    """The colour each pixel of a box will be painted, as ``fill`` gives it in pieces."""
    x0, y0, x1, y1 = box
    expected = np.zeros((y1 - y0, x1 - x0, 3))
    for xa, ya, xb, yb, colour in fill:
        expected[ya - y0:yb - y0, xa - x0:xb - x0] = np.array(colour) * 255
    return expected


def _blended(pixels, colours, beside) -> np.ndarray:
    """Whether each pixel lies on the way from one of a mark's colours to the colour of the
    page beside it: the fading edge of the patch into the page. ``beside`` broadcasts
    against ``pixels``."""
    out = np.zeros(pixels.shape[:-1], dtype=bool)
    for colour in colours:
        way = np.asarray(beside, dtype=float) - colour
        along = ((pixels - colour) * way).sum(axis=-1) / np.maximum((way * way).sum(axis=-1), 1.0)
        along = np.clip(along, 0, 1)[..., None]
        out |= np.abs(pixels - (colour + along * way)).max(axis=-1) <= 25
    return out


def _printed(line, beside) -> bool:
    """Whether a line beside a mark holds print of the report: more than a stray pixel or
    two unlike the page there by more than the fading edge of the patch into it. A line of
    one colour is the edge of a band of the page coming in soft, not print."""
    if np.abs(line - line[0]).max() <= ALIKE:
        return False
    return int(((np.abs(line - beside).max(axis=-1) > FRINGE) & ~_blended(line, PATCH, beside)).sum()) > SPARSE


def _page(lefts, rights, mixed, rows) -> np.ndarray:
    """The colour of the page beside the rows of a box: the median of what was read at its
    two ends where no print lies, and of all of it where print lies everywhere."""
    pure = ~mixed[rows].any(axis=1)
    read = np.concatenate([side[rows][pure] for side in (lefts, rights)])
    return np.median(read if len(read) else np.concatenate([lefts[rows], rights[rows]]), axis=0)


def _dark(line, page) -> np.ndarray:
    """Pixels of a line right against a mark that are print of the report: darker than the
    fading edge of a mark comes to be, and unlike the page beside it."""
    return (line.min(axis=-1) < TOUCH) & (np.abs(line - page).max(axis=-1) > FRINGE)


def _behind(pixels, box) -> bool:
    """Whether the page is not of one colour across a box on most of its rows, read where
    no print lies: something of the report ends behind it, and covering the box with what
    lies beside it would end that somewhere else."""
    return _ends(pixels, box)[3].mean() >= SHARE


def _against(pixels, box, sides=("left", "top", "right", "bottom")) -> bool:
    """Whether dark print of the report lies right against a box, on the sides named."""
    h, w = pixels.shape[:2]
    x0, y0, x1, y1 = box
    ys = max(0, y0 - GROW)
    lefts, rights, mixed, _ = _ends(pixels, (x0, ys, x1, min(h, y1 + GROW)))
    page = _page(lefts, rights, mixed, slice(y0 - ys, y1 - ys))
    lines = [pixels[y, x0:x1] for y, side in ((y0 - 1, "top"), (y1, "bottom")) if side in sides and 0 <= y < h]
    lines += [pixels[y0:y1, x] for x, side in ((x0 - 1, "left"), (x1, "right")) if side in sides and 0 <= x < w]
    return any(int(_dark(line, page).sum()) > SPARSE for line in lines)


def _seen_in(pixels, box, page) -> bool:
    """Whether print of the report is seen inside a box, over and between the strokes of a
    name: pixels darker than the name's own print and unlike the page, more of them than
    sharpening the image leaves about the strokes."""
    x0, y0, x1, y1 = box
    inside = pixels[y0:y1, x0:x1]
    ink = inside[_ink(inside)]
    if not len(ink):
        return False
    dark = (inside.max(axis=-1) < np.median(ink).mean() - 45) & (np.abs(inside - page).max(axis=-1) > FRINGE)
    return int(dark.sum()) >= SEEN


def _crowded(pixels, box) -> bool:
    """Whether print of the report is seen in a name or lies beside it, so that covering
    the name would take some of that print too. A name is grey print with nothing of its
    own behind it: a line of the report passing behind it is read between its strokes. So
    the name is taken out pixel by pixel there, the report's print kept, see
    ``_Picture.lift``: where the page beside it on its own rows is not of one colour, up to
    fifteen pixels off, where a line of the report comes up to it, or where print darker
    than the name is seen in it. Print right against it from above or below is left as it
    is when the name is covered: the margin grown around the name stops at what is dark,
    and what is light in it, the fading edge of the name, is painted."""
    h, w = pixels.shape[:2]
    x0, y0, x1, y1 = box
    ys = max(0, y0 - GROW)
    lefts, rights, mixed, apart = _ends(pixels, (x0, ys, x1, min(h, y1 + GROW)))
    rows = slice(y0 - ys, y1 - ys)
    if apart[rows].mean() >= SHARE or mixed[rows].any() or _seen_in(pixels, box, _page(lefts, rights, mixed, rows)):
        return True
    # The line right at the box is the fading edge of the name itself; the next two are read.
    for rings, colours in ((range(max(0, x0 - GROW), x0 - 1), lefts), (range(x1 + 1, min(w, x1 + GROW)), rights)):
        beside = colours[y0 - ys:y1 - ys][:, None, :]
        if any(_printed(pixels[y0:y1, x][:, None, :], beside) for x in rings):
            return True              # a line of the report comes up to the name on its own rows
    return False


def _sized(found, w) -> bool:
    """Whether what was found is of the patch's place and size. The advertisement is sized
    by the width of the page, and a page is not always as tall: both are read in widths."""
    (x0, y0, x1, y1), fill = found
    return (0.15 * w <= x1 - x0 <= 0.19 * w and 0.012 * w <= y1 - y0 <= 0.030 * w
            and 0.39 * w <= x0 <= 0.43 * w and 0.56 * w <= x1 <= 0.60 * w
            and 0.005 * w <= y0 <= 0.05 * w and y1 <= 0.09 * w and fill >= 0.6)


def _red(pixels):
    red, green, blue, apart = RED_INK
    return ((pixels[..., 0] > red) & (pixels[..., 1] < green) & (pixels[..., 2] < blue)
            & (pixels[..., 0] - pixels[..., 1] > apart))


def _by_red(pixels):
    """The patch found by the line of contact printed on it in red, for a page that is
    yellow about the patch as well -- a band of the report's own, a photograph --, where
    the patch's yellow does not set it apart. The line is red print of the patch's measure
    at the patch's place; what lies of the one yellow it is printed on, right round it, is
    the patch. None where there is no such line, or what lies round it is not of the
    patch's place and size."""
    h, w = pixels.shape[:2]
    left = int(ADVERTISEMENT[0] * w)
    crop = pixels[:min(h, int(0.11 * w)), left:int(ADVERTISEMENT[1] * w)]
    line = _solid(_red(crop), left, 0, keep=0.1)
    if not line:
        return None
    (x0, y0, x1, y1), _ = line
    if not (0.09 * w <= x1 - x0 <= 0.16 * w and 0.008 * w <= y1 - y0 <= 0.026 * w
            and 0.39 * w <= x0 <= 0.47 * w and 0.53 * w <= x1 <= 0.61 * w and 0.008 * w <= y0 <= 0.06 * w):
        return None
    inside = pixels[y0:y1, x0:x1]
    about = inside[~_red(inside)]                 # what the line is printed on, between its letters
    if len(about) < 0.4 * inside[..., 0].size:
        return None
    colour = _mode(about)                          # its most common colour: not the fading of the red into it
    if not bool(_yellow(colour.astype(int))):
        return None
    pad = int(0.04 * w)
    xa, ya = max(0, x0 - pad), max(0, y0 - pad)
    yb = min(h, y1 + pad)
    found = _solid(np.abs(pixels[ya:yb, xa:x1 + pad] - colour).max(axis=2) <= EVEN, xa, ya)
    if not found:
        return None
    (px0, py0, px1, py1), _ = found
    # The yellow ends round the line -- it is a patch, not a band of the page's that goes on
    # --, and the line lies whole within it.
    if not (xa < px0 <= x0 and x1 <= px1 < x1 + pad and ya < py0 <= y0 and y1 <= py1 < yb):
        return None
    return found if _sized(found, w) else None


def _advertisement(pixels):
    """The yellow patch at the top of the page together with the line of print above it.
    None when the top holds nothing of the patch's place and size. ``cover`` says whether
    nothing of the report is seen through the patch, where the report's print passes under
    it, or ends behind it. The patch is covered all the same -- nobody who gets the file is
    to see it --, and what it hides is not brought back; print of the report lying against
    the advertisement, or a few pixels off it, stays as it is when the advertisement is
    covered."""
    h, w = pixels.shape[:2]
    left = int(ADVERTISEMENT[0] * w)
    crop = pixels[:min(h, int(0.11 * w)), left:int(ADVERTISEMENT[1] * w)]
    found = _solid(_yellow(crop), left, 0)
    if not found or not _sized(found, w):
        found = _by_red(pixels)
    if not found:
        return None
    (x0, y0, x1, y1), fill = found
    box = _print_above(pixels, (x0, y0, x1, y1))
    patch = (x0, y0, x1, y1)
    # The patch lets a little of the page through where something of the report lies under
    # it. That is plain where the yellow is well off; faint, it counts where the report's
    # print lies against the patch, as compression alone leaves less than that.
    seen = _shows(pixels, patch)
    seen = _behind(pixels, box) or seen >= STRONG or bool(seen) and _against(pixels, patch, ("left", "right", "bottom"))
    return Mark("advertisement", box, cover=not seen)


def _name(pixels):
    """The name at the bottom right. None when the corner holds nothing of the kind. The
    name is of one width and ends one way from the right edge of the page, so it is taken
    to be there and checked: a heavy line of grey of its height, the last print on its rows.
    Every line of print on those rows is taken for it in turn, the heaviest first: a rule
    of the report's above the name, or its footer on other rows of the corner, is not the
    name, and does not hide it. A footer of the report on the same rows is thinner and does
    not move it."""
    h, w = pixels.shape[:2]
    ink = _ink(pixels)
    top = h - min(h, int(0.11 * w))        # the name lies as far from the end of the page as its width allows
    x0, x1 = int(NAME_LEFT * w), int(NAME_RIGHT * w)
    rows = ink[top:, x0:x1].sum(axis=1)
    lines, start = [], None                 # the runs of rows in the corner that hold print, each with its heaviest row
    for index in range(len(rows) + 1):
        if index < len(rows) and rows[index] >= 0.2 * (x1 - x0):
            if start is None:
                start = index
        elif start is not None:
            lines.append((start + int(np.argmax(rows[start:index])), start, index))
            start = None
    for peak, _, _ in sorted(lines, key=lambda line: -rows[line[0]]):
        on = rows >= 0.5 * rows[peak]
        start = end = peak
        while start and on[start - 1]:
            start -= 1
        while end + 1 < len(on) and on[end + 1]:
            end += 1
        y0, y1 = top + start, top + end + 1
        used = np.where(ink[y0:y1].any(axis=0))[0]
        if not (0.0155 * w <= y1 - y0 <= 0.041 * w and h - y0 <= 0.078 * w and 0.0065 * w <= h - y1 <= 0.036 * w
                and NAME_EDGE[0] * w <= used[-1] <= NAME_EDGE[1] * w):
            continue
        box = (x0, y0, x1, y1)
        inside = ink[y0:y1, x0:x1]
        colour = np.median(pixels[y0:y1, x0:x1][inside], axis=0)
        spans = inside[:, :4].any() and inside[:, -4:].any()      # print runs from one edge to the other
        if not spans or inside.mean() < 0.22 or colour.max() - colour.min() > 35 or not 100 <= colour.mean() <= 180:
            continue
        found = _name_line(pixels, box, colour, x0, x1)
        if found:
            return found
    return None


def _name_line(pixels, box, colour, x0, x1):
    """The name where its rows are found to hold it: its box cut to its own print, and
    whether nothing of the report is seen in or beside it."""
    y0, y1 = box[1], box[3]

    def own(x):
        column = pixels[y0:y1, x]
        dark = column[column.max(axis=1) < 200]
        return len(dark) >= 0.3 * (y1 - y0) and np.abs(_median(dark) - colour).max() <= ALIKE

    while x0 > 0 and own(x0 - 1):            # the name is of about one width: its own print
        x0 -= 1                               # says where it begins and ends
    while x1 < pixels.shape[1] and own(x1):
        x1 += 1
    return Mark("name", (x0, y0, x1, y1), cover=not _crowded(pixels, (x0, y0, x1, y1)))


def find_marks(pixels) -> list:
    """Marks on a page rendered at ``DPI``, given as a height x width x 3 array."""
    a = np.asarray(pixels)[:, :, :3].astype(int)
    return [mark for mark in (_advertisement(a), _name(a)) if mark]


def _render(page):
    import fitz
    pix = page.get_pixmap(dpi=DPI, colorspace=fitz.csRGB)
    return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, :3]


def _on_page(page, box):
    """A box of the render as a rectangle of the page."""
    import fitz
    k = 72 / DPI
    return fitz.Rect(box[0] * k + page.rect.x0, box[1] * k + page.rect.y0,
                     box[2] * k + page.rect.x0, box[3] * k + page.rect.y0)


def _rect(page, box):
    """A box of the render as a rectangle of the page, grown a little."""
    return _on_page(page, (box[0] - GROW, box[1] - GROW, box[2] + GROW, box[3] + GROW))


def _within(box, other) -> bool:
    """Whether a box lies within another, GROW apart at most."""
    return box[0] >= other[0] - GROW and box[1] >= other[1] - GROW and box[2] <= other[2] + GROW \
        and box[3] <= other[3] + GROW


def _under(sheet, page, mark) -> bool:
    """Whether a mark the text layer holds is burnt into the page image under it as well:
    the patch's yellow, or print where -- the mark being one nothing of the report is seen
    in -- the page has none of its own."""
    rect = _on_page(page, mark.box)
    for picture in sheet.pictures:
        if picture.holds(rect):
            x0, y0, x1, y1 = picture.box(rect)
            crop = picture.pixels[y0:y1, x0:x1]
            return bool(_yellow(crop).mean() > 0.05 if mark.kind == "advertisement" else _ink(crop, 160).mean() > 0.01)
    return False


_TOKEN = re.compile(
    rb"%[^\r\n]*"                                                   # a comment
    rb"|\((?:\\.|[^\\()]|\((?:\\.|[^\\)])*\))*\)"           # a string, a bracket of nesting within it
    rb"|<<|>>"                                                        # what a dictionary opens and closes with
    rb"|<[0-9A-Fa-f\s]*>"                                            # a string in hexadecimal
    rb"|/[^\s/\[\]<>()%]*"                                         # a name
    rb"|[-+]?(?:\.\d+|\d+\.?\d*)(?:[Ee][-+]?\d+)?"               # a number
    rb"|[^\s/\[\]<>()%]+"                                         # an operator
    rb"|\s+", re.S)
_NUMBER = re.compile(rb"^[-+]?(?:\.\d+|\d+\.?\d*)(?:[Ee][-+]?\d+)?$")
_IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
_FLIP = (1.0, 0.0, 0.0, -1.0, 0.0, -1.0)    # a picture turned over, its last row onto the top of the square it lies on


def _concat(one, other) -> tuple:
    """Two matrices as one: ``one`` applied first and then ``other``, as a content stream
    concatenates them."""
    a, b, c, d, e, f = one
    g, h, i, j, k, l = other
    return (a * g + b * i, a * h + b * j, c * g + d * i, c * h + d * j, e * g + f * i + k, e * h + f * j + l)


def _inverse(m):
    """The matrix that undoes one; None where none does."""
    a, b, c, d, e, f = m
    det = a * d - b * c
    if abs(det) < 1e-12:
        return None
    return (d / det, -b / det, -c / det, a / det, -(d * e - c * f) / det, -(a * f - b * e) / det)


def _close(one, other) -> bool:
    return all(abs(p - q) <= 1e-3 * max(1.0, abs(p), abs(q)) for p, q in zip(one, other))


def _xobject(doc, owners, name, ctm, depth) -> list:
    """What a content stream draws with ``Do`` under a name: a picture, with the matrix that
    puts it where the stream draws it; or a form, with what the form draws in its turn. It
    is looked for in the resources of the object whose stream draws it, then in those of the
    objects up from it; a form without resources of its own draws with those of the page.
    What is not found, or is neither, draws nothing."""
    for owner in owners:
        while owner:
            if doc.xref_get_key(owner, "Resources")[0] != "null":       # its own, and complete when it has any
                kind, value = doc.xref_get_key(owner, "Resources/XObject" + name.decode("latin-1"))
                if kind != "xref":
                    return []
                target = int(value.split()[0])
                if doc.xref_get_key(target, "Subtype")[1] != "/Form":
                    return [(target, name, ctm)]
                matrix = [found.group() for found in _NUMBER.finditer(doc.xref_get_key(target, "Matrix")[1].encode())]
                inside = _concat(tuple(float(value) for value in matrix), ctm) if len(matrix) == 6 else ctm
                return _content(doc, doc.xref_stream(target) or b"", [target] + owners, inside, depth + 1)
            kind, parent = doc.xref_get_key(owner, "Parent")
            owner = int(parent.split()[0]) if kind == "xref" else 0
    return []


def _content(doc, data, owners, ctm=_IDENTITY, depth=0) -> list:
    """The pictures a content stream draws, in the order in which it draws them: for each
    its xref, the name the stream draws it by, and the matrix that puts it on the page as
    the stream says, in the page's own space. What is read here is checked against what the
    page shows before it is leaned on, see ``_placed``."""
    out, operands, matrices, skipping = [], [], [ctm], False
    for found in _TOKEN.finditer(data):
        token = found.group()
        if skipping:                                  # the data of a picture drawn inline, up to its EI
            if token == b"EI":
                skipping = False
            continue
        if token[0] in b" \t\r\n\f\x00":
            continue
        if _NUMBER.match(token):
            operands.append(float(token))
            continue
        if token[0] in b"/(<[":
            operands.append(token)
            continue
        if token == b"q":
            matrices.append(matrices[-1])
        elif token == b"Q" and len(matrices) > 1:
            matrices.pop()
        elif token == b"cm" and all(isinstance(value, float) for value in operands[-6:]) and len(operands) >= 6:
            matrices[-1] = _concat(tuple(operands[-6:]), matrices[-1])
        elif token == b"Do" and operands and operands[-1][:1] == b"/" and depth < 16:
            out += _xobject(doc, owners, operands[-1], matrices[-1], depth)
        elif token == b"BI":
            skipping = True
        operands = []
    return out


def _drawn(page) -> list:
    """The pictures the content of a page draws, see ``_content``."""
    doc = page.parent
    return _content(doc, b"".join(doc.xref_stream(xref) or b"" for xref in page.get_contents()), [page.xref])


def _fit(doc, drawn, read) -> list:
    """For each picture read off a page as it shows it, which drawing in the page's content
    it is: the same drawings, seen through the one matrix that maps the page's space onto
    the reader's, and each a picture of the size the page shows. None where the two cannot
    be made to agree. A picture lies bottom-up on the square a content stream puts it on,
    and the reader is handed it turned over onto that square from its top corner; the
    drawing is turned the same way before the two are compared."""
    if not read:
        return []
    read = [(other, _concat(_FLIP, other["transform"])) for other in read]
    if len(drawn) == 1:
        order = [0]
    else:
        base = next((ctm for _, _, ctm in drawn if _inverse(ctm)), None)
        order = None
        for _, first in read:
            page = _concat(_inverse(base), first) if base else None    # were this the first drawing
            if page is None or not all(any(_close(_concat(ctm, page), turned) for _, _, ctm in drawn)
                                       for _, turned in read):
                continue
            order, taken = [], set()
            for _, turned in read:
                index = next((index for index, (_, _, ctm) in enumerate(drawn)
                              if index not in taken and _close(_concat(ctm, page), turned)), None)
                if index is None:
                    break
                taken.add(index)
                order.append(index)
            if len(order) == len(read):
                break
        if order is None:
            return None
    for index, (other, _) in zip(order, read):
        if (doc.xref_get_key(drawn[index][0], "Width")[1], doc.xref_get_key(drawn[index][0], "Height")[1]) \
                != (str(other["width"]), str(other["height"])):
            return None
    return order


def _asked(page) -> list:
    """Where a page shows its pictures, each asked of MuPDF by itself: right, and slow
    where the page's resources list many, as every one of them is read to answer."""
    import fitz
    names = {}
    for info in page.get_images(full=True):
        names.setdefault(info[0], info[7])
    out, seen = [], set()
    for image in page.get_image_info(xrefs=True):
        xref = image.get("xref") or 0
        if xref in seen or xref not in names:
            continue
        seen.add(xref)
        out.append((xref, names[xref], fitz.Rect(image["bbox"]), fitz.Matrix(image["transform"])))
    return out


def _placed(page) -> list:
    """Where a page shows its pictures: for each, its xref, the name it goes by in the
    page's resources, where the page shows it first as a rectangle, and the matrix that
    puts it there. Where the page shows them is read off the page in one pass; which
    picture each of them is, is read off the page's content, and the two have to agree.
    Where they do not, each is asked for by itself, see ``_asked``."""
    import fitz
    read = page.get_image_info(xrefs=False)
    if not read:
        return []
    drawn = _drawn(page)
    order = _fit(page.parent, drawn, read) if len(drawn) == len(read) else None
    if order is None:
        return _asked(page)
    out, seen = [], set()
    for index, other in zip(order, read):
        if drawn[index][0] not in seen:
            seen.add(drawn[index][0])
            out.append((drawn[index][0], drawn[index][1][1:].decode("latin-1"), fitz.Rect(other["bbox"]),
                        fitz.Matrix(other["transform"])))
    return out


def _loose(page, mark, shown) -> int:
    """A mark drawn as a picture of its own, small and lying whole within the mark's box:
    what the forwarding tool draws outside a block it marked, say. Taken off the page, so
    that nothing of it stays in the file. How many pictures went."""
    rect, gone = _rect(page, mark.box), 0
    for xref, name, placed, _ in shown:
        if rect.contains(placed) and placed.width < 0.5 * page.rect.width:
            _blank(page.parent, xref)
            _undraw(page.parent, page, name)
            if name not in _still_shown(page.parent, page):
                _set_key(page.parent, page.xref, f"Resources/XObject/{name}", "null")
            gone += 1
    return gone


def _blank(doc, xref) -> None:
    """Make a picture one white pixel, where it lies in the page's own content and cannot
    be taken out of it: nothing of what it showed stays in the file."""
    doc.update_stream(xref, b"\xff\xff\xff", compress=False)
    for key, value in (("Type", "/XObject"), ("Subtype", "/Image"), ("Width", "1"), ("Height", "1"),
                       ("ColorSpace", "/DeviceRGB"), ("BitsPerComponent", "8"), ("Filter", "null"),
                       ("DecodeParms", "null"), ("ImageMask", "null"), ("SMask", "null"), ("Mask", "null")):
        doc.xref_set_key(xref, key, value)


def _layered(page, rect) -> bool:
    """Whether the text layer holds a mark of its own inside a rectangle and nothing else:
    every span it holds there lies within it, all but a little. A span of the report's own
    running across the edge keeps the mark in the page image, to be covered like any other,
    as taking it out as text would take that span with it."""
    import fitz
    spans = [fitz.Rect(span["bbox"]) for block in page.get_text("dict")["blocks"] if block["type"] == 0
             for line in block["lines"] for span in line["spans"]]
    held = [box for box in spans if rect.intersects(box)]
    return bool(held) and all((box & rect).get_area() >= 0.8 * max(box.get_area(), 1.0) for box in held)


def _grows(pixels, box, expected) -> tuple:
    """How far a box may be grown on each side before it is covered: over the fading edge
    of the mark, and up to print of the report coming up to it. Left, top, right, bottom.
    With it, for each side, what may still be painted of the line right against the box
    where print lies in that line and keeps it from being painted whole: the fading edge
    of the mark there, as light pixels and pixels on the way from a colour of the mark to
    the page; None where there is no such line."""
    h, w = pixels.shape[:2]
    x0, y0, x1, y1 = box

    def side(edge, *rings):
        grown, spare = 0, None
        for index, ring in enumerate(rings):     # the page as it goes on from the box, a pixel at a time
            near = index == 0                    # the line right at the box
            if ring.size == 0:
                break
            unlike = (np.abs(ring - edge).max(axis=-1) > FRINGE) & ~_blended(ring, PATCH, edge)
            if near and unlike.any() and np.abs(ring - ring[0]).max() <= ALIKE:
                break                          # the line right at the box is of one colour: an edge of the page, not the mark
            # That line is the fading edge of the mark itself, all but where dark print lies in it.
            free = ~unlike | (ring.min(axis=-1) >= TOUCH) if near else ~unlike
            if not free.all():
                spare = free if near else None
                break
            grown += 1
        return grown, spare

    sides = [
        side(expected[:, 0], *[pixels[y0:y1, x] for x in range(x0 - 1, max(0, x0 - GROW) - 1, -1)]),
        side(expected[0], *[pixels[y, x0:x1] for y in range(y0 - 1, max(0, y0 - GROW) - 1, -1)]),
        side(expected[:, -1], *[pixels[y0:y1, x] for x in range(x1, min(w, x1 + GROW))]),
        side(expected[-1], *[pixels[y, x0:x1] for y in range(y1, min(h, y1 + GROW))]),
    ]
    return [grown for grown, _ in sides], [spare for _, spare in sides]


def _fringe(box, expected, spare) -> list:
    """Pieces of the lines right against a box, in pixels, each with the colour the box is
    painted beside it, that may be painted where dark print of the report lies in the same
    line: what is left of the fading edge of a mark between that print."""
    x0, y0, x1, y1 = box
    lines = ((x0 - 1, True, expected[:, 0]), (y0 - 1, False, expected[0]),      # place, whether a column, colours
             (x1, True, expected[:, -1]), (y1, False, expected[-1]))
    out = []
    for free, (place, column, colours) in zip(spare, lines):
        if free is None:
            continue
        start = None
        for index in range(len(free) + 1):      # a piece ends where the line is not to be painted, or changes colour
            if start is not None and (index == len(free) or not free[index] or np.abs(colours[index] - colours[start]).max() > 2):
                out.append((((place, y0 + start, place + 1, y0 + index), colours[start]) if column
                            else ((x0 + start, place, x0 + index, place + 1), colours[start])))
                start = None
            if index < len(free) and free[index] and start is None:
                start = index
    return out


def _strip(page, piece, box, grow):
    """A piece of a box as a rectangle of the page, with the margin on the outer edges only."""
    xa, ya, xb, yb, _ = piece
    return _on_page(page, (xa - grow[0] * (xa == box[0]), ya - grow[1] * (ya == box[1]),
                           xb + grow[2] * (xb == box[2]), yb + grow[3] * (yb == box[3])))


def covered(page) -> list:
    """Rectangles of a page, as PyMuPDF holds it open, where its marks are: every one of
    them, a name over the report's own text included, since a reader of the page is better
    off without the few words under a mark than with the mark itself."""
    return [_rect(page, mark.box) for mark in find_marks(_render(page))]


# ---------- what the file holds beyond what the page shows ----------
# Nobody who gets hold of a file is to find the channel in it, with whatever tool: so a mark
# is not hidden under a rectangle drawn over it, it is taken out of what the file holds.

# A block of content the forwarding tool marks as a watermark, and what tells the tool's
# blocks from any the report's own page may carry: it draws its pictures under names of its
# own, and tags what it adds.
_APPENDED = re.compile(rb"/Artifact\s*<<[^>]*>>\s*BDC.*?EMC", re.S)
_TOOL = re.compile(rb"/wspe_\w+\s+Do|AsposeTag")
# A stream of content that says nothing in itself: a q or a Q, or one painted rectangle.
_TRIVIAL = re.compile(rb"\s*(?:(?:q|Q)|q\s+[-\d.\s]+re\s+h\s+[-\d.\s]+rg\s+f\s+Q)?\s*")
_STRINGS = re.compile(rb"\((?:\\.|[^\\)])*\)|<[0-9A-Fa-f\s]*>")     # what a page says, where q and Q are no operators
_OPENED, _CLOSED = re.compile(rb"(?<!\S)q(?!\S)"), re.compile(rb"(?<!\S)Q(?!\S)")
_GLUED = re.compile(rb"(?<![A-Za-z0-9])qQ(?![A-Za-z])")       # a save and a restore written as one word: nothing


def _depth(text) -> int:
    """How many more graphics states a stream of content opens than it closes."""
    text = _STRINGS.sub(b"", text)
    return len(_OPENED.findall(text)) - len(_CLOSED.findall(text))


def _unappend(page) -> int:
    """Take out of a page what the forwarding tool added to the report's own content, which
    it wraps whole and draws first: the blocks in which it draws its pictures and its
    watermark, and what a pass before this one painted over them. What is left is the
    report's page as it came. How many blocks went; 0 where the page holds none."""
    doc = page.parent
    streams = page.get_contents()
    texts = [_stream(doc, xref) for xref in streams]
    glued = sum(len(_GLUED.findall(text)) for text in texts)
    if not glued and not any(_TOOL.search(text) for text in texts):
        return 0
    kept, taken = [], 0

    def out(match):
        nonlocal taken
        if _TOOL.search(match.group(0)):
            taken += 1
            return b""
        return match.group(0)

    for xref, text in zip(streams, texts):
        text = _GLUED.sub(b"", _APPENDED.sub(out, text))        # what a pass before this one left run together
        if _TRIVIAL.fullmatch(text):
            continue
        kept.append((xref, text))
    taken += glued
    if not taken or not kept:
        return 0
    # What went took saves and restores with it: what is left is balanced again, a restore
    # closed at the very end, a save opened at the very beginning.
    depth = _depth(b"".join(text for _, text in kept))
    if depth > 0:
        kept[-1] = (kept[-1][0], kept[-1][1] + b"\n" + b"Q\n" * depth)
    elif depth < 0:
        kept[0] = (kept[0][0], b"q\n" * -depth + kept[0][1])
    before = dict(zip(streams, texts))
    for xref, text in kept:
        if text != before[xref]:
            doc.update_stream(xref, text)
    if len(kept) == 1:
        page.set_contents(kept[0][0])
    else:
        doc.xref_set_key(page.xref, "Contents", "[" + " ".join(f"{xref} 0 R" for xref, _ in kept) + "]")
    # What went with the blocks -- their pictures and their watermark forms -- is no longer
    # held either, where nothing the page still shows draws them: the pictures stay in no
    # corner of the file.
    gone = set()
    for text in texts:
        for block in _APPENDED.findall(text):
            if _TOOL.search(block):
                gone |= _drawn_out(block)
    for name in sorted(gone - _still_shown(doc, page, [xref for xref, _ in kept])):
        _set_key(doc, page.xref, f"Resources/XObject/{name}", "null")
    return taken


def _stream(doc, xref) -> bytes:
    """What a stream object holds; nothing where the file points to what is not one."""
    try:
        return doc.xref_stream(xref) or b""
    except Exception:  # noqa: BLE001
        return b""


def _drawn_out(text) -> set:
    """Names of the objects a content draws."""
    return {name.decode() for name in re.findall(rb"/([^/\s\[\]<>()%]+)\s+Do(?!\S)", text)}


def _still_shown(doc, page, contents=None) -> set:
    """Names of the objects the page still draws with its own resources: from its content
    -- ``contents``, where it was just rewritten and the page does not know it yet --, and
    from the forms it shows that have no resources of their own: a form's content is not
    the page's content, and may draw most of what the page shows."""
    forms = {name: xref for xref, name, *_ in page.get_xobjects()}
    shown, seen = set(), set()
    pending = [_stream(doc, xref) for xref in (contents if contents is not None else page.get_contents())]
    while pending:
        text = pending.pop()
        for name in _drawn_out(text):
            if name in shown:
                continue
            shown.add(name)
            if name in forms and name not in seen and doc.xref_get_key(forms[name], "Resources")[0] == "null":
                seen.add(name)
                pending.append(_stream(doc, forms[name]))
    return shown


def _undraw(doc, page, name) -> None:
    """Take the instruction by which a page's content draws an object out of that content,
    so that nothing refers to it once it is let go of. Only the page's own content is
    looked at: where a form draws it, the object stays where it is, blanked."""
    for xref in page.get_contents():
        text = _stream(doc, xref)
        without = re.sub(rb"/" + re.escape(name.encode()) + rb"\s+Do(?![A-Za-z0-9])", b"", text)
        if text and without != text:
            doc.update_stream(xref, without)


def _set_key(doc, xref, path, value) -> None:
    """Set a value at a path of keys, going through such dictionaries as the object holds
    through another object: a page's resources are often not its own."""
    at = ""
    for name in path.split("/")[:-1]:
        at = f"{at}/{name}" if at else name
        kind, stored = doc.xref_get_key(xref, at)
        if kind == "xref":
            xref, at = int(stored.split()[0]), ""
    last = path.split("/")[-1]
    doc.xref_set_key(xref, f"{at}/{last}" if at else last, value)


def _drop(page, xref, name) -> None:
    """Take a picture off a page whole: blanked where its content draws it, the instruction
    that draws it taken out, and its entry let go of where nothing else shows it."""
    _blank(page.parent, xref)
    _undraw(page.parent, page, name)
    if name not in _still_shown(page.parent, page):
        _set_key(page.parent, page.xref, f"Resources/XObject/{name}", "null")


def _asks(page, own) -> list:
    """Where on a page of what the account writes itself its text asks for readers: the
    lines that do, as rectangles. Read before the text is taken out."""
    import fitz
    if not own:
        return []
    return [fitz.Rect(line["bbox"]) for block in page.get_text("dict")["blocks"] if block["type"] == 0
            for line in block["lines"] if WORDING.invite.search("".join(span["text"] for span in line["spans"]))]


def _cover(page, own, asks) -> bool:
    """Whether a page of what the account writes itself is no more than a cover: the first
    page under its signature, or a page that asks for readers, with little text on it. Its
    pictures are the card on which it asks for readers, with its name and a code to scan."""
    text = page.get_text()
    if not own or not (asks or not page.number and WORDING.sign.search(text)):
        return False
    if len([block for block in page.get_text("dict")["blocks"] if block["type"] == 0]) > 6:
        return False
    return bool(page.get_images(full=True))


def _codes(page, asks=()) -> int:
    """The pictures of a page of what the account writes itself that show a code to scan:
    the card, wherever the account set it. Taken off the page. How many went."""
    import fitz
    asks = [fitz.Rect(ask) for ask in asks]
    gone = 0
    for xref, name, placed, matrix in _placed(page):
        # the card is set right over the line that asks for readers
        over = any(-0.05 * page.rect.height <= ask.y0 - placed.y1 <= 0.06 * page.rect.height
                   and placed.x0 < ask.x1 and placed.x1 > ask.x0 for ask in asks)
        try:
            picture = _Picture(page.parent, xref, (placed, matrix))
        except Exception:  # noqa: BLE001 one that cannot be read is left as it is
            continue
        if picture.pixels is not None and (over or _code(picture.pixels)):
            _drop(page, xref, name)
            gone += 1
    return gone


def _code(pixels) -> bool:
    """Whether a picture shows a code to scan. Such a code opens with three squares at
    three corners of a square -- a dark ring in a light ring in a dark square, all of one
    size --, each found by the runs of one row through it and of the column through the
    same place. Two of them do not make a code: a table or a chart has such runs too."""
    dark = pixels[..., 0] * 0.299 + pixels[..., 1] * 0.587 + pixels[..., 2] * 0.114 < 190     # dark, or the green of a chat code
    height, width = dark.shape
    if min(height, width) < 60:
        return False
    step, found = max(1, min(height, width) // 150), []
    for y in range(step, height - step, step):
        row = dark[y]
        change = np.flatnonzero(np.diff(row.astype(np.int8))) + 1
        starts, ends = np.concatenate([[0], change]), np.concatenate([change, [width]])
        for i in range(2, len(starts) - 2):
            if not row[starts[i]]:
                continue
            unit = (ends[i] - starts[i]) / 3                   # the dark run in the middle, three modules wide
            if unit < 2 or any(abs((ends[j] - starts[j]) - unit) > 0.6 * unit for j in (i - 2, i - 1, i + 1, i + 2)):
                continue
            x = (starts[i] + ends[i]) // 2
            if _ring(dark[:, x], y) and all(abs(x - a) + abs(y - b) > 3 * unit for a, b, _ in found):
                found.append((x, y, unit))
    return any(abs(a[1] - b[1]) <= 0.8 * a[2] and abs(a[0] - c[0]) <= 0.8 * a[2] and b[0] > a[0] and c[1] > a[1]
               and abs(a[2] - b[2]) <= 0.25 * a[2] and abs(a[2] - c[2]) <= 0.25 * a[2]
               and abs((b[0] - a[0]) - (c[1] - a[1])) <= 2 * a[2]           # two along a row, two along a column, a square
               for a in found for b in found for c in found if a is not b and a is not c and b is not c)


def _ring(line, at) -> bool:
    """Whether a point of a line of pixels lies in the middle of a dark run three units
    wide, with a light run and a dark run of one unit on each side."""
    height = len(line)
    runs = []                                          # (start, value) from the one holding the point outward
    if not line[at]:
        return False
    start = at
    while start > 0 and line[start - 1]:
        start -= 1
    end = at
    while end < height - 1 and line[end + 1]:
        end += 1
    middle = end - start + 1
    sides = []
    for edge, way in ((start - 1, -1), (end + 1, 1)):
        lengths = [middle]
        pos, value = edge, False
        for _ in range(2):
            run = 0
            while 0 <= pos < height and line[pos] == value and (run < 3 * middle):
                run, pos = run + 1, pos + way
            lengths.append(run)
            value = not value
            if not (0 <= pos < height) or run == 0:
                break
        sides.append(lengths)
    return all(len(lengths) == 3 and all(abs(length - share * middle / 3) <= max(1.5, 0.6 * middle / 3)
                                         for length, share in zip(lengths, (3, 1, 1))) for lengths in sides)


def _band(picture) -> int:
    """Paint out, in a picture of what the account writes itself, the band along its bottom
    edge on which it captions a chart with where the chart comes from and with its own
    name: the last rows of the picture, of one colour a little off white. How many rows
    were painted; 0 where the picture ends in white, as a chart of a report's own does."""
    a = picture.pixels
    height, width = a.shape[:2]
    if min(height, width) < 60:
        return 0
    side = max(1, width // 10)
    median = np.median(a[:, side:width - side], axis=1)
    white = median.min(axis=1) >= 254
    if white[-1]:
        return 0
    top = height - 1
    while top > height * 0.55 and not white[top - 1]:
        top -= 1
    rows = np.arange(top, height)
    off = median[rows].max(axis=1) - median[rows].min(axis=1) <= 12
    light = (median[rows].min(axis=1) >= 236) & off
    while rows.size and light.mean() < 0.4:            # rows above the band are the chart's: off the top
        rows, light = rows[1:], light[1:]
    if rows.size < max(4, height // 60):
        return 0
    picture.pixels[rows[0]:, :, :] = 255
    picture.changed = True
    return int(rows.size)


def _unword(page) -> int:
    """Take the channel's wording out of the text layer of a page, wherever on the page it
    lies and whether or not it shows: line by line, the characters that are the wording and
    no others. 1 when anything was taken out."""
    import fitz
    boxes = []
    for block in page.get_text("dict")["blocks"]:
        if block["type"] != 0:
            continue
        for line in block["lines"]:
            text = "".join(span["text"] for span in line["spans"])
            at = 0
            for span in line["spans"]:
                end = at + len(span["text"])
                rect = fitz.Rect(span["bbox"])
                for start, stop in _runs(text):
                    if start < end and stop > at:
                        found = [hit.rect if isinstance(hit, fitz.Quad) else hit
                                 for hit in page.search_for(text[start:stop], clip=rect, quads=True)]
                        if found:
                            boxes += found
                        else:                      # not found as characters: the run is taken to be its share of the span
                            share = (min(stop, end) - max(start, at)) / max(len(span["text"]), 1)
                            left = rect.x0 + rect.width * (max(start, at) - (end - len(span["text"]))) / max(len(span["text"]), 1)
                            boxes.append(fitz.Rect(left, rect.y0, left + rect.width * share, rect.y1))
                at = end
    if not boxes:
        return 0
    for box in boxes:
        page.add_redact_annot(box, fill=False)
    page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
    return 1


class _Picture:
    """An image as a page shows it, that marks can be painted out of."""

    def __init__(self, doc, xref, placed):
        import fitz
        self.doc, self.xref = doc, xref
        self.on_page, self.back = placed[0], ~placed[1]     # where it lies; a point of the page to its unit square
        self.way = placed[1]                                # and a point of its unit square to the page
        self.origin = fitz.Pixmap(doc, xref)
        self.pixels = None
        self.changed = False
        self.encoded = "DCTDecode" in doc.xref_get_key(xref, "Filter")[1]      # it came as JPEG, or it did not
        if self.origin.colorspace is None or self.origin.colorspace != fitz.csRGB or self.origin.alpha:
            try:
                self.origin = fitz.Pixmap(fitz.csRGB, self.origin)      # a picture of another sort is put in RGB first
            except Exception:  # noqa: BLE001 one that cannot be is painted over on the page instead
                return
        self.height, self.width = self.origin.height, self.origin.width
        self.pixels = np.frombuffer(self.origin.samples, dtype=np.uint8).reshape(self.height, self.width, self.origin.n)[:, :, :3].copy()

    def holds(self, rect) -> bool:
        """Whether all of a rectangle of the page lies on the picture."""
        return self.pixels is not None and self.width >= 200 and self.height >= 200 \
            and self.on_page.contains(rect.tl) and self.on_page.contains(rect.br)

    def paper(self) -> tuple:
        """The paper of the picture, as it shows where nothing is drawn: its colour, and the
        colours it shows about that colour -- the paper of a scan is not even --, to fill
        with. Read of a sample of the picture, of the parts of it where nothing is drawn:
        by a line of the report's own, or by the print, for the compressing of the picture
        speckles the paper there, and that is not what the paper is like elsewhere."""
        step = max(1, self.width // 400)
        sample = self.pixels[::step, ::step].astype(int)
        near = _widened(sample.mean(axis=-1) < 200, 3)      # within three samples -- twelve pixels or so -- of anything drawn
        light = sample[~near]
        if len(light) < 64:
            bright = sample.max(axis=-1)
            light = sample.reshape(-1, 3)[bright >= np.percentile(bright, 85)]
        centre = np.median(light, axis=0)
        palette = light[np.abs(light - centre).max(axis=-1) <= SHADE]
        return centre, palette if len(palette) >= 16 else light

    def box(self, rect) -> tuple:
        """A rectangle of the page as pixels of the picture, taking in every pixel it
        touches. A point on the edge of a pixel names that pixel, not the one before it."""
        import fitz
        (left, top), (right, bottom) = fitz.Point(rect.x0, rect.y0) * self.back, fitz.Point(rect.x1, rect.y1) * self.back
        x0, x1 = sorted((left * self.width, right * self.width))
        y0, y1 = sorted((top * self.height, bottom * self.height))
        near = 1e-4
        return (max(0, int(np.floor(x0 + near))), max(0, int(np.floor(y0 + near))),
                min(self.width, int(np.ceil(x1 - near))), min(self.height, int(np.ceil(y1 - near))))

    def paint(self, rect, colour) -> None:
        x0, y0, x1, y1 = self.box(rect)
        if x1 > x0 and y1 > y0:
            self.pixels[y0:y1, x0:x1] = np.round(np.array(colour) * 255).astype(np.uint8)
            self.changed = True

    def lift(self, outer, inner, strips, limit) -> None:
        """Paint a name out where the report's own print lies in it: a pixel darker than the
        name's print by ``limit`` stays, with those like it round about it; every other takes
        the colour of the page beside its row, as ``strips`` give it, each a rectangle of the
        page with its colour, over ``inner``. ``outer`` is ``inner`` grown: both rectangles
        of the page."""
        x0, y0, x1, y1 = self.box(outer)
        a0, b0, a1, b1 = self.box(inner)
        region = self.pixels[y0:y1, x0:x1].astype(int)
        sheet = np.zeros((max(b1 - b0, 1), max(a1 - a0, 1), 3), dtype=np.uint8)
        for rect, colour in strips:
            sx0, sy0, sx1, sy1 = self.box(rect)
            sx0, sy0, sx1, sy1 = max(sx0, a0), max(sy0, b0), min(sx1, a1), min(sy1, b1)
            if sx1 > sx0 and sy1 > sy0:
                sheet[sy0 - b0:sy1 - b0, sx0 - a0:sx1 - a0] = np.round(np.array(colour) * 255).astype(np.uint8)
        sheet = np.pad(sheet, ((b0 - y0, y1 - b1), (a0 - x0, x1 - a1), (0, 0)), mode="edge")
        dark = _joined(region.max(axis=-1) < limit)
        self.pixels[y0:y1, x0:x1] = np.where(dark[..., None], region, sheet).astype(np.uint8)
        self.changed = True

    def fade(self, rect, matrix, origin, place, template) -> bool:
        """Take out of the picture a print that lies across ``rect`` of the page, set as the
        strokes of ``template`` say, see ``diagonal_template``. The page is read turned by
        ``matrix``, and ``origin`` with ``place`` -- where in that reading the template was
        found -- says where each pixel of the picture lies on the template. In the picture's
        own pixels the print is a thin line: on white paper a grey darker than the paper, on
        a dark ground lighter than it, always of the colour of the ground it stands on, and
        the compressing of the picture spreads it a little past itself. In a zone about its
        strokes -- REACH pixels either way, for it may lie a pixel or two from where the
        template puts it --, what stands out from the ground it stands on, in that ground's
        own colour, is the print and takes a colour of the ground, unless it is the report's
        own print: blacker than the print ever is on paper, with the fading edge of that;
        of another colour than its ground; or on something of its own colour that runs
        through the zone and out of it on both sides, which a line of the report's own does
        wherever it crosses, and the print, which lies along the zone, does not. Whether
        anything was taken out."""
        import fitz
        ink = template[0]
        x0, y0, x1, y1 = self.box(fitz.Rect(rect.x0 - 4, rect.y0 - 4, rect.x1 + 4, rect.y1 + 4))
        # Read a way past the print, that the ground under it may be looked for along rows and
        # columns out of the band it lies in, see _standing: out of the middle of the band that
        # is half the band's width, along a row.
        x0, y0, x1, y1 = max(x0 - BEYOND_BAND, 0), max(y0 - BEYOND_BAND, 0), min(x1 + BEYOND_BAND, self.width), min(y1 + BEYOND_BAND, self.height)
        if x1 <= x0 or y1 <= y0:
            return False
        rows, columns = np.mgrid[y0:y1, x0:x1]
        u, v = (columns + 0.5) / self.width, (rows + 0.5) / self.height        # each pixel's place on the unit square
        xp = self.way.a * u + self.way.c * v + self.way.e                      # on the page
        yp = self.way.b * u + self.way.d * v + self.way.f
        xd = matrix.a * xp + matrix.c * yp + matrix.e - origin.x - place[1]    # and on the reading, from the template's corner
        yd = matrix.b * xp + matrix.d * yp + matrix.f - origin.y - place[0]
        ti = np.rint(yd * DIAGONAL_ZOOM / DIAGONAL_READ).astype(int)            # on the template
        tj = np.rint(xd * DIAGONAL_ZOOM / DIAGONAL_READ).astype(int)
        inside = (ti >= 0) & (ti < ink.shape[0]) & (tj >= 0) & (tj < ink.shape[1])
        under = np.zeros(ti.shape, dtype=bool)
        under[inside] = ink[ti[inside], tj[inside]]
        region = self.pixels[y0:y1, x0:x1].astype(int)
        level = region.mean(axis=-1)
        # The report's own print, with the fading edge of it: everything darker than BLACK, of
        # whatever colour -- the compressing of a scan fringes black type with colour, and
        # type of a dark colour is type all the same. Dark and grey is print; a dark colour
        # may be that too or a heading band's ground, and only what is print has stubs peeled.
        ink = (level < BLACK) & (region.max(axis=-1) - region.min(axis=-1) <= TINT)
        own = _widened(level < BLACK, 1)
        zone = _widened(under, REACH)
        ys, xs = np.nonzero(zone & ~own)
        if not len(xs):
            return False
        # What each pixel stands on is the ground it lies on, see _standing -- not the print's
        # zone, not the report's print with a way about it. The print lies on a table row's
        # shading as it lies on paper, standing out from the row by as little: what it stands
        # on has to be read under the band it lies in, along the rows and the columns.
        centre, palette = _paper_of(region, ~_widened(zone, 8)) or self.paper()
        even = (np.abs(palette - centre).max(axis=-1) <= 0.5).mean() >= ONE_COLOUR     # the paper is of one colour, see ONE_COLOUR
        barred = _widened(zone, REACH) | _widened(ink, 3)      # skipped by the looks along rows and columns
        here = region[ys, xs]
        ground, unsure = _standing(region, barred, ys, xs, centre)
        # darker than the ground, or lighter
        off = np.abs(here.mean(axis=-1) - ground.mean(axis=-1))
        alike = _of_ground(here, ground)                 # of the colour of the ground it stands on
        # What the print stands out by: two levels on the strokes, where even the fading edge of
        # it lies -- all that the edge may differ by --, four in the zone about them. Where the
        # ground is doubtful -- a picture's --, only what stands out clearly is the print: the
        # fading edge of one of the report's own shadings stands out by little. One level where it
        # stands on paper of one colour: there
        # a level below the paper is the print's edge or the paper's own specks, and both take
        # the paper's colour -- left, the edge would outline the strokes.
        on_paper = np.abs(ground - centre).max(axis=-1) <= SHADE
        need = np.where(even & on_paper, 1, np.where(under[ys, xs], 2, 4))
        drawn = np.flatnonzero((off >= np.where(unsure, 2 * SHADE, need)) & alike)
        if not len(drawn):
            return False
        # What stands out as a line of its own may be the report's print crossing the print;
        # what differs from the ground by less is the fading edge of the print, or noise.
        strong = np.flatnonzero(off[drawn] >= SHADE)
        keep = np.ones(len(drawn), dtype=bool)
        if len(strong):
            keep[strong] = ~_crossing(region, zone, own, ys[drawn][strong], xs[drawn][strong], off[drawn][strong])
        take = drawn[keep]
        if len(take) < 8:
            return False
        taken = np.zeros(level.shape, dtype=bool)
        taken[ys[take], xs[take]] = True
        # The fading edge of the report's print was kept from the print, pixel by pixel, and the
        # print's own pixels touching that edge were kept with it. What was taken, and runs on
        # into one of those of its own colour, is the print still: it goes too.
        fringe = own & ~(level < BLACK) & _widened(ink, 1)     # the fading edge of the report's grey print, nothing else's
        peeled = np.zeros(level.shape, dtype=bool)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy or dx:
                    neighbour = np.roll(np.roll(taken, dy, axis=0), dx, axis=1)       # a pixel taken, next to this one
                    same = np.abs(region - np.roll(np.roll(region, dy, axis=0), dx, axis=1)).max(axis=-1) <= TINT
                    peeled |= fringe & neighbour & same
        pys, pxs = np.nonzero(peeled)
        # What takes the print's place is, on paper, not one colour for all -- the paper of a
        # scan is not even, and an even band would be a mark of its own --, but the colours
        # the paper of the place shows elsewhere, one of them to each pixel at random; on any
        # other ground, the colour of the ground. Where the paper is of one colour -- a page
        # born digital --, the place takes that colour itself: the colours read for the paper
        # there are the paper and the specks the compressing leaves about what is drawn, and
        # specks set along the strokes would show, to one who brings the contrast up, where
        # the print was.
        colour = np.concatenate([ground[take], _standing(region, barred, pys, pxs, centre)[0]])
        paper = np.abs(colour - centre).max(axis=-1) <= SHADE
        if paper.any():
            if even:
                colour[paper] = centre
            else:
                colour[paper] = palette[np.random.default_rng(self.xref).integers(0, len(palette), int(paper.sum()))]
        ys, xs = np.concatenate([ys[take], pys]), np.concatenate([xs[take], pxs])
        region[ys, xs] = np.rint(colour).astype(int)
        self.pixels[y0:y1, x0:x1] = region.astype(np.uint8)
        self.changed = True
        return True

    def store(self) -> None:
        """Put the picture back where it was, in place of the one that held the marks: the
        page goes on showing the same object, so no second picture is left in the file."""
        import fitz
        if self.changed:
            pixels = fitz.Pixmap(fitz.csRGB, self.width, self.height, self.pixels.tobytes(), False)
            keys = (("ColorSpace", "/DeviceRGB"), ("BitsPerComponent", "8"))
            if self.encoded:                     # one that came as JPEG goes back as JPEG; the rest without loss
                self.doc.update_stream(self.xref, pixels.tobytes("jpg", jpg_quality=QUALITY), compress=False)
                keys += (("Filter", "/DCTDecode"), ("DecodeParms", "null"))
            else:
                self.doc.update_stream(self.xref, pixels.samples, compress=True)
                keys += (("DecodeParms", "null"),)
            for key, value in keys:
                self.doc.xref_set_key(self.xref, key, value)
            self.changed = False


def _joined(dark) -> np.ndarray:
    """Dark pixels with dark pixels beside them: a stroke of print, not a speck a name leaves."""
    padded = np.pad(dark, 1)
    around = np.zeros(dark.shape, dtype=int)
    for dy in (0, 1, 2):
        for dx in (0, 1, 2):
            if dy != 1 or dx != 1:
                around += padded[dy:dy + dark.shape[0], dx:dx + dark.shape[1]]
    return dark & (around >= 2)


def _paper_of(region, where) -> tuple:
    """The paper of the place, read of the pixels of ``region`` at ``where`` -- away from
    the print, and from the speckle the compressing of the picture leaves about anything
    drawn -- that are not within three pixels of anything drawn themselves: the colour of
    the paper, and the colours it shows about that colour. None where the place shows too
    little paper to say."""
    light = region[where & ~_widened(region.mean(axis=-1) < 200, 3)]
    if len(light) < 400:
        return None
    centre = np.median(light, axis=0)
    palette = light[np.abs(light - centre).max(axis=-1) <= SHADE]
    return centre, palette if len(palette) >= 200 else light


def _ground(region, barred, ys, xs, block=3, reach=8) -> np.ndarray:
    """For pixels of ``region`` at ``ys`` and ``xs``, in ``barred``: the colour of the
    ground each stands on -- the middle colour over the pixels a ring of ``reach`` about it
    that are not ``barred`` -- the print's zone, and the report's own print with a way about
    it --, of those that do not stand out from that middle by SHADE or more.
    Read once for every square of ``block`` pixels, for a ground does not change so fast.
    NaN where all about a pixel is barred; and, with it, how much of the ring is of the
    colour read: little, and the ground about the pixel is of two colours and the reading
    is doubtful."""
    height, width = region.shape[:2]
    by, bx = ys // block, xs // block
    blocks = np.unique(np.stack([by, bx], axis=1), axis=0)
    gy, gx = blocks[:, 0] * block + block // 2, blocks[:, 1] * block + block // 2

    def about(gy, gx):
        return [(np.clip(gy + dy, 0, height - 1), np.clip(gx + dx, 0, width - 1),
                 (gy + dy >= 0) & (gy + dy < height) & (gx + dx >= 0) & (gx + dx < width))
                for dy in range(-reach, reach + 1) for dx in range(-reach, reach + 1) if reach - 1 <= max(abs(dy), abs(dx)) <= reach]

    colours = np.sort(np.stack([np.where((inside & ~barred[y, x])[:, None], region[y, x], np.nan)
                                for y, x, inside in about(gy, gx)], axis=1), axis=1)     # block, way about it, colour; NaN, last, where nothing is read
    seen = ~np.isnan(colours)
    rows = np.arange(len(blocks))[:, None]
    middle = colours[rows, np.maximum(seen.sum(axis=1), 1) // 2, np.arange(3)]
    far = np.abs(colours - middle[:, None, :]) > SHADE          # what stands out from the middle is not the ground
    clear = np.sort(np.where(far, np.nan, colours), axis=1)
    ground = clear[rows, np.maximum(((~far) & seen).sum(axis=1), 1) // 2, np.arange(3)]
    lookup = np.full((by.max() + 1, bx.max() + 1, 3), np.nan)
    lookup[blocks[:, 0], blocks[:, 1]] = ground
    sure = np.zeros(lookup.shape[:2])
    whole = seen.all(axis=-1)                                              # a pixel of the ring read in every colour
    sure[blocks[:, 0], blocks[:, 1]] = ((~far).all(axis=-1) & whole).sum(axis=1) / np.maximum(whole.sum(axis=1), 1)   # of the ring, how much is of the colour read
    return lookup[by, bx], sure[by, bx]


def _of_ground(here, ground) -> np.ndarray:
    """Whether each pixel in ``here`` is of the colour of the ``ground`` it stands on, as the
    print is: the print darkens paper, or lightens a dark ground, of the ground's own colour
    -- its hue, how far each of the ground's colours is from its own grey, kept to within
    TINT. On a ground of a decided colour -- a table row's yellow -- that fails the print,
    for a line as thin as it is keeps little of the ground's colour through the compressing
    of the picture: it is the ground's colour darker, drawn toward grey. So there a pixel is
    of the ground's colour also when its chroma -- what tells a colour from a grey of the
    same lightness -- lies on the ground's own, across by TINT at most, and no further from
    grey than the ground's, nor grey of its own: the print keeps some of the ground's chroma,
    and grey type on a heading band keeps none; and its lightness is the ground's own or the
    ink's, between the two: never lighter than the ink on a dark ground, never darker than it
    on paper."""
    hue = lambda c: c - c.mean(axis=-1, keepdims=True)
    near = np.abs(hue(here) - hue(ground)).max(axis=-1) <= TINT

    def parts(colour):
        red, green, blue = colour[..., 0], colour[..., 1], colour[..., 2]
        light = 0.299 * red + 0.587 * green + 0.114 * blue
        return light, np.stack([-0.169 * red - 0.331 * green + 0.5 * blue, 0.5 * red - 0.419 * green - 0.081 * blue], axis=-1)

    light, chroma = parts(here)
    ground_light, ground_chroma = parts(ground)
    reach = np.linalg.norm(ground_chroma, axis=-1)              # how decided a colour the ground is
    held = np.linalg.norm(chroma, axis=-1)                       # how far from grey the pixel is
    along = (held <= reach + TINT) & (held >= HELD * reach)        # no further from grey than the ground, and not grey of its own
    unit = ground_chroma / np.maximum(reach, 1e-6)[..., None]
    across = np.abs(chroma[..., 0] * unit[..., 1] - chroma[..., 1] * unit[..., 0]) <= TINT     # on the ground's chroma
    low, high = np.minimum(ground_light, INK) - TINT, np.maximum(ground_light, INK) + TINT
    between = (light >= low) & (light <= high)
    return near | ((reach > TINT) & along & across & between)


def _nearer(here, one, two) -> np.ndarray:
    """Of two colours of ground, ``one`` and ``two``, for each pixel in ``here`` the one it
    stands on: the print takes the colour of its ground, so it is the one of the pixel's own
    colour -- of its hue, how far each of its colours is from its own grey --; where both are
    of one hue, paper and a light grey, the one the pixel stands out from by less."""
    hue = lambda c: c - c.mean(axis=-1, keepdims=True)
    pair = np.stack([one, two], axis=1)
    away = np.abs(hue(here)[:, None, :] - hue(pair)).max(axis=-1)
    out = np.abs(here.mean(axis=-1)[:, None] - pair.mean(axis=-1))
    second = (away[:, 1] < away[:, 0] - TINT // 3) | ((np.abs(away[:, 1] - away[:, 0]) <= TINT // 3) & (out[:, 1] < out[:, 0]))
    return np.where(second[:, None], two, one)


def _standing(region, barred, ys, xs, centre, reach=130) -> tuple:     # across the band, out of it on both sides, see BEYOND_BAND
    """For pixels of ``region`` at ``ys`` and ``xs``, in ``barred`` -- the print's zone, and
    the report's own print with a way about it --, the colour of the ground each stands on.
    The print lies along a band some seventy pixels across, and under the middle of it there
    is nothing to read; what is under it is what the band ends in. Looked for along the row
    -- the first pixel each way that is not barred -- and along the column: where the left
    and the right of a pixel agree, the pixel stands on that, for the row is of one ground,
    a table's shading running in rows; where the pixel above and the pixel below agree, on
    that. Of both, the one of the pixel's own colour, see ``_nearer``: a rule of the
    report's own, running along the row, is of its own colour and does not stand out from
    itself. Where neither way agrees -- the ground about the pixel is a picture's --, the
    middle colour of a ring about it, see ``_ground``; ``centre`` where nothing is read.
    With the colours, for the one who takes the print out: whether each ground is one of
    those doubtful readings."""
    height, width = barred.shape
    count = len(ys)

    def each_way(dy, dx):
        colour = np.full((count, 3), np.nan)
        done = np.zeros(count, dtype=bool)
        for step in range(1, reach + 1):
            y, x = ys + dy * step, xs + dx * step
            inside = (y >= 0) & (y < height) & (x >= 0) & (x < width)
            y, x = np.clip(y, 0, height - 1), np.clip(x, 0, width - 1)
            first = inside & ~done & ~barred[y, x]
            colour[first] = region[y[first], x[first]]
            done |= ~inside | first
            if done.all():
                break
        return colour

    def agree(one, two):
        """Whether what was read each way is one ground: within SHADE, and more on a ground
        of a decided colour, whose colours the compressing of the picture moves the most."""
        read = ~np.isnan(one).any(axis=1) & ~np.isnan(two).any(axis=1)
        both = one + two
        decided = (both.max(axis=-1) - both.min(axis=-1)) / 8
        return read & (np.abs(one - two).max(axis=-1) <= SHADE + decided)

    left, right, above, below = (each_way(*way) for way in ((0, -1), (0, 1), (-1, 0), (1, 0)))
    row, column = agree(left, right), agree(above, below)
    ground = np.full((count, 3), np.nan)
    ground[column] = (above[column] + below[column]) / 2
    ground[row] = (left[row] + right[row]) / 2
    both = row & column
    if both.any():
        ground[both] = _nearer(region[ys[both], xs[both]], (left[both] + right[both]) / 2, (above[both] + below[both]) / 2)
    unsure = np.zeros(count, dtype=bool)
    doubtful = ~(row | column)
    if doubtful.any():
        ring, sure = _ground(region, barred, ys[doubtful], xs[doubtful])
        ground[doubtful] = np.where(np.isnan(ring), centre, ring)
        unsure[doubtful] = sure < SURE
    return ground, unsure


def _crossing(region, band, own, ys, xs, off) -> np.ndarray:
    """For pixels of a picture at ``ys`` and ``xs``, standing out from their ground by ``off``
    -- see ``_Picture.fade`` --, in ``band`` and not ``own`` -- the report's own print --,
    whether each lies on something drawn that runs through the band and out of it on both
    sides, which the report's own print does where it crosses the band, in any direction,
    and the print the band is drawn for does not, for that lies along the band. What is
    drawn has the pixel's own colour, give or take: half of what the pixel stands out from
    its ground by, at least six levels -- the ground itself stands out from the pixel by all
    of that, and so never passes for the thing drawn, be the ground white paper or a shading
    of the report's that the print lies on and stands out from by little. In the band the
    report's own print, ``own``, carries it on. Looked for in thirty-two directions, at every
    third of the way: a line two pixels wide is kept to along a straight path for ten
    pixels."""
    height, width = band.shape
    here = region[ys, xs]
    like = np.clip(off // 2, 6, TINT)           # how far from the pixel's own colour the same thing drawn may lie
    crossing = np.zeros(len(ys), dtype=bool)
    for step in range(32):
        if crossing.all():
            break
        angle = np.pi * step / 32
        sides = []
        for sign in (1, -1):
            side, live = np.zeros(len(ys), dtype=bool), ~crossing
            for k in (4, 7, BEYOND):
                y, x = ys + int(round(sign * k * np.sin(angle))), xs + int(round(sign * k * np.cos(angle)))
                inside = (y >= 0) & (y < height) & (x >= 0) & (x < width)
                y, x = np.clip(y, 0, height - 1), np.clip(x, 0, width - 1)
                alike = np.abs(region[y, x] - here).max(axis=-1) <= like
                out = inside & ~band[y, x]
                side |= live & out & alike                      # came out of the band onto the same thing
                live &= inside & ~out & (alike | own[y, x])     # still in the band, on it or on the report's own print
            sides.append(side)
        crossing |= sides[0] & sides[1]
    return crossing


class _Page:
    """Where the marks of a page are painted out. A page that is a picture, as most of
    these are, has them painted out of the picture itself, so that nothing of a mark stays
    in the file under what hides it; a page that is not has them painted on it."""

    def __init__(self, page, shared=(), pictures=True):
        self.page = page
        # A picture more than one page shows is not painted into: what is painted out of
        # it for one page would be painted out of it for all of them.
        self.pictures = [] if not pictures else [
            _Picture(page.parent, xref, (placed, matrix)) for xref, _, placed, matrix in _placed(page) if xref not in shared]
        self.on_page = 0

    def paint(self, rect, colour) -> None:
        picture = next((picture for picture in self.pictures if picture.holds(rect)), None)
        if picture is None:
            self.page.draw_rect(rect, color=None, fill=colour, width=0)
            self.on_page += 1
        else:
            picture.paint(rect, colour)

    def lift(self, box, grow, fill, limit) -> None:
        """A name over the report's own print, see _Picture.lift; on a page that is no
        picture it is painted over whole, as any other mark."""
        import fitz
        inner = _on_page(self.page, box)
        outer = fitz.Rect(inner.x0 - grow[0], inner.y0 - grow[1], inner.x1 + grow[2], inner.y1 + grow[3])
        picture = next((picture for picture in self.pictures if picture.holds(outer)), None)
        if picture is None:
            self.on_page += 1
            for piece in fill:
                self.paint(_strip(self.page, piece, box, grow), piece[4])
        else:
            picture.lift(outer, inner, [(_on_page(self.page, piece[:4]), piece[4]) for piece in fill], limit)

    def store(self) -> None:
        for picture in self.pictures:
            picture.store()


# ---------- the name set across the middle of the page ----------
# Most of these pages are one scan, and the scan carries a third mark: the channel's name
# set across the middle of the page, diagonally, as a thin grey line -- faint to the eye
# only because the line is thin. It cannot be found by what it looks like on its own -- the
# fading edge of the report's own print is the same grey, and there is more of that on a
# page than of the mark --, so it is found by its shape: a template of it is looked for
# about the middle of the page turned so that the print lies flat. The template is kept
# with the deployment and not in the repository, for it is a picture of the name; see
# ``diagonal_template_from`` for how it is made.
DIAGONAL = project_root() / "output" / "models" / "diagonal_mark.png"
DIAGONAL_ZOOM = 4                       # the template's pixels to a point
DIAGONAL_READ = 2                       # pixels to a point when a page is read for the print
DIAGONAL_SEEK = 64                      # how far, in pixels of the reading, the print may lie from the middle of the page
DIAGONAL_LEAST, DIAGONAL_NEAR, DIAGONAL_THERE = 0.3, 0.12, 3      # how like the template a page has to be where the print lies;
                                                                # how like is enough where the other pages of the file have it,
                                                                # within so many pixels of the place they have it -- on a page
                                                                # covered with the report's own print little of it may show
DIAGONAL_WEAK, DIAGONAL_PAGES = 0.2, 3  # where no page of a file shows enough of the print to be known by itself, this
                                        # many pages at least have to read like it this much at one place, for the print to be
                                        # looked for there on every page that reads like it a little
DIAGONAL_COVERED = 0.3                 # how much of the print has to show at a place for it to be the print
DIAGONAL_EDGE, DIAGONAL_SHARE = 235, 0.6         # in a page turned at the template's zoom: darker than EDGE is the print or the
                                                # report's print; on this share of the pages it is the print, for the report's own
                                                # print differs from page to page and does not pile up
PAPER = 246                             # lighter than this, a pixel of a reading is paper: it does not show the print
REACH, BEYOND = 5, 10                   # how far, in pixels of the picture, the band about the strokes reaches, for the print
                                        # may lie a pixel either way from where the template puts it; and how far ink is
                                        # looked for beyond the band on both sides of a pixel
BEYOND_BAND = 60                         # how far, in pixels of the picture, past the band the print lies in the picture is read:
                                        # half the band's width along a row, that a row be followed out of the band from its middle
SURE = 0.7                              # of the pixels of a ring a ground is read from, this many have to be of the colour read
HELD = 0.12                             # of the chroma of a ground of a decided colour, the print on it keeps at least this much
INK = 150                               # the lightness of the print's ink: on paper it darkens toward it, on a dark ground it
                                        # lightens toward it, and never past it
ONE_COLOUR = 0.6                        # of the colours read for the paper of a place, this many being the paper's colour itself
                                        # says the paper is of one colour, as a page born digital has it: the rest are the specks
                                        # the compressing leaves about what is drawn
BLACK, TINT, SHADE = 100, 24, 10        # in the picture's own pixels: darker than BLACK is the report's own print on paper, never
                                        # the print; a pixel whose colours differ from those of its ground by more than TINT is of
                                        # another colour than its ground, the report's own; one that differs from its ground by SHADE
                                        # in grey has something drawn on it


def _widened(mask, by=1) -> np.ndarray:
    """A mask grown ``by`` pixels every way."""
    wide = mask.copy()
    for dy in range(-by, by + 1):
        for dx in range(-by, by + 1):
            if dy or dx:
                wide |= np.roll(np.roll(mask, dy, axis=0), dx, axis=1)
    return wide


def _read(ink, zoom) -> np.ndarray:
    """A template read for a page at ``zoom`` pixels to a point: its strokes as greys, to a
    pixel what share of it they cover."""
    step = DIAGONAL_ZOOM // zoom
    h, w = ink.shape[0] // step * step, ink.shape[1] // step * step
    return ink[:h, :w].reshape(h // step, step, w // step, step).mean(axis=(1, 3))


@lru_cache(maxsize=1)
def diagonal_template() -> tuple:
    """The print set across the middle of the page, as pages that have it show it: its
    strokes as a boolean array of DIAGONAL_ZOOM pixels to a point; the strokes as the greys
    of a reading of DIAGONAL_READ pixels to a point, dark where they lie; and whether a
    pixel of that reading is on them. None where the file that keeps it cannot be read: no
    print is then looked for, or taken out."""
    import fitz
    try:
        with FITZ_LOCK:
            pix = fitz.Pixmap(str(DIAGONAL))
            a = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, 0]
    except Exception:  # noqa: BLE001 whatever is the matter with the file, nothing is looked for
        logger.warning("斜排署名的模板读不到, 页面正中的斜排署名这一遍不做: %s", DIAGONAL)
        return None
    ink = a < 128
    cover = _read(ink, DIAGONAL_READ)                  # how much of a pixel of the reading each stroke covers
    return ink, (255 * (1 - cover)).astype(np.float32), cover >= 0.25


def _turned(page, wide, high, zoom=DIAGONAL_READ, angle=45):
    """A part of a page about its middle, turned by ``angle`` degrees, so that print set
    diagonally on it, reading up to the right, lies flat: ``wide`` by ``high`` points once
    turned. The rendering in grey; the matrix that turns a point of the page into the turned
    space; and the point of that space that the rendering's first pixel stands for. None
    where the page is not shown as it lies."""
    import fitz
    if page.rotation or abs(page.rect.x0) > 0.01 or abs(page.rect.y0) > 0.01:
        return None
    matrix = fitz.Matrix(zoom, zoom).prerotate(angle)
    half = (wide ** 2 + high ** 2) ** 0.5 / 2 + 1           # a square of the page that holds the part, turned
    half = min(half, page.rect.width / 2, page.rect.height / 2)      # a clip is cut at the page's edges: stay within them
    r = page.rect
    clip = fitz.Rect(r.width / 2 - half, r.height / 2 - half, r.width / 2 + half, r.height / 2 + half)
    pix = page.get_pixmap(matrix=matrix, clip=clip, colorspace=fitz.csGRAY)
    a = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
    box = (clip * matrix).irect
    cy, cx = a.shape[0] // 2, a.shape[1] // 2                 # the middle of the rendering is the middle of the page
    pw, ph = int(round(wide * zoom)), int(round(high * zoom))
    x0, y0 = cx - pw // 2, cy - ph // 2
    # kept whole, not as it lay in the rendering's buffer: that goes with the rendering, and the
    # reading is used after _seek has returned
    return a[y0:y0 + ph, x0:x0 + pw].copy(), matrix, fitz.Point(box.x0 + x0, box.y0 + y0)


def _wiped(a, zoom) -> np.ndarray:
    """A reading as floats, with the dark print of the report -- and a little round it, its
    fading edge -- wiped off: the print looked for is light, and the darker print of the
    report on the same rows only hides it."""
    out = a.astype(np.float64)
    near = np.zeros(a.shape, dtype=bool)
    for dy in range(-zoom, zoom + 1):
        for dx in range(-zoom, zoom + 1):
            near |= np.roll(np.roll(a < 160, dy, axis=0), dx, axis=1)
    out[near] = 255
    return out


def _alike(image, template) -> tuple:
    """Where in ``image`` the ``template`` lies best, and how alike the two are there: the
    correlation of the two over the template's extent, each about its own mean and to its
    own measure -- 1 where they are the same drawing, 0 where they have nothing to do with
    each other. (Row, column, likeness.) Read at every place through a Fourier transform,
    so that a wide search costs little more than a narrow one."""
    image = image.astype(np.float64)
    t = (template - template.mean()).astype(np.float64)
    th, tw = t.shape
    ih, iw = image.shape
    size = (1 << (ih + th - 2).bit_length(), 1 << (iw + tw - 2).bit_length())     # powers of two, past what wraps round
    cross = np.fft.irfft2(np.fft.rfft2(image, size) * np.conj(np.fft.rfft2(t, size)), size)
    cross = cross[:ih - th + 1, :iw - tw + 1]

    def over_windows(square):
        summed = np.pad(square, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
        return summed[th:, tw:] - summed[:-th, tw:] - summed[th:, :-tw] + summed[:-th, :-tw]

    total, energy = over_windows(image), over_windows(image ** 2)
    spread = np.sqrt(np.maximum(energy - total ** 2 / t.size, 0) / t.size)
    alike = np.where(spread >= 2, cross / (spread * np.sqrt(t.size * (t ** 2).sum()) + 1e-6), 0.0)
    alike[~np.isfinite(alike)] = 0.0                     # a place of one colour has nothing to do with anything
    at = np.unravel_index(int(alike.argmax()), alike.shape)
    return int(at[0]), int(at[1]), float(alike[at])


def _seek(page) -> tuple:
    """The print looked for on a page: the reading it was read in, turned to lay the print
    flat -- the rendering, the matrix and the point of that space its first pixel stands
    for --; where in it the template fits best, and how like the page is to the template
    there. None where the page shows no picture, or cannot be read as it lies, or there
    is no template."""
    template = diagonal_template()
    if template is None or not page.get_images(full=True):
        return None
    read = template[1]
    turned = _turned(page, (read.shape[1] + 2 * DIAGONAL_SEEK) / DIAGONAL_READ, (read.shape[0] + 2 * DIAGONAL_SEEK) / DIAGONAL_READ)
    if turned is None:
        return None
    y, x, alike = _alike(_wiped(turned[0], DIAGONAL_READ), read)
    return *turned, y, x, alike


def _across(page, sheet, sought=None, least=DIAGONAL_LEAST) -> int:
    """The print set across the middle of the page, where one is: taken out of the picture
    of the page that holds it, see ``_Picture.fade``. ``sought`` is what ``_seek`` read of
    the page, taken again where it is not given; a page at least ``least`` like the
    template is one that shows the print. 1 where one was found and taken out."""
    import fitz
    sought = sought if sought is not None else _seek(page)
    if sought is None or not sheet.pictures:
        return 0
    a, matrix, origin, y, x, alike = sought
    read, strokes = diagonal_template()[1:]
    if alike < least:
        return 0
    if (a[y:y + read.shape[0], x:x + read.shape[1]][strokes] < PAPER).mean() < DIAGONAL_COVERED:
        return 0                      # of the shape, but with nothing shown there: not the print
    # the template's four corners back on the page: of two opposite ones alone the box would
    # miss a strip as wide again as the print at each end of it, the template lying turned
    wide, high = read.shape[1], read.shape[0]
    corners = [fitz.Point(origin.x + x + dx, origin.y + y + dy) * ~matrix for dx, dy in ((0, 0), (wide, 0), (0, high), (wide, high))]
    rect = fitz.Rect(min(p.x for p in corners), min(p.y for p in corners), max(p.x for p in corners), max(p.y for p in corners))
    picture = next((picture for picture in sheet.pictures if picture.holds(rect)), None)
    if picture is None:
        return 0
    return int(picture.fade(rect, matrix, origin, (y, x), diagonal_template()))


def diagonal_template_from(source, target) -> bool:
    """Keep, where ``diagonal_template`` reads, the print set across the middle of the pages
    of a file that has it on most of them. Every page after the first is turned to lay the
    print flat, at the template's zoom. What is light grey on most of the pages, where no
    dark print lies, is a first rough picture of it -- its fading edge, for its own darker
    line is wiped with the dark print of the report --; every page is then brought to where
    that picture shows the print on it, and what is darker than DIAGONAL_EDGE on
    DIAGONAL_SHARE of the pages is the print: the report's own print differs from page to
    page and does not pile up. Whether anything was kept.

    Run as ``python -m tools.zsxq.diagonal``.
    """
    import fitz
    wide, high = 280, 140                # a page's reading, in points once turned; the rough picture is looked for anywhere in it
    margin = 4 * DIAGONAL_ZOOM
    readings = []
    with FITZ_LOCK, fitz.open(source) as doc:
        for page in list(doc)[1:]:
            turned = _turned(page, wide, high, zoom=DIAGONAL_ZOOM)
            if turned is not None:
                readings.append(turned[0])
    light = clear = None
    for a in readings:
        h = a.shape[0]
        a = a[h // 2 - 30 * DIAGONAL_ZOOM:h // 2 + 30 * DIAGONAL_ZOOM]       # the rows about the middle of the page, the whole width
        near = _widened(a < 160, 2)
        grey = (a >= 150) & (a <= 242) & ~near          # light grey: the print, not the paper, not the fading edge of print
        light = grey.astype(np.int32) if light is None else light + grey
        clear = (~near).astype(np.int32) if clear is None else clear + (~near)
    if light is None:
        return False
    ink = light / np.maximum(clear, 1) >= DIAGONAL_SHARE
    ink &= _around_count(ink) >= 5                      # what lies with more of its own around it: not a speck
    ink = np.pad(ink, margin + 1)
    ys, xs = np.where(ink)
    if not len(xs):
        return False
    rough = ink[ys.min() - margin:ys.max() + margin + 1, xs.min() - margin:xs.max() + margin + 1]
    dark, used = None, 0
    for a in readings:
        y, x, alike = _alike(_wiped(a, DIAGONAL_ZOOM), np.where(rough, 0, 255).astype(np.float32))
        if alike < 0.25:
            continue                      # a page that does not show the print, or that shows little of it
        h, w = rough.shape
        found = a[y:y + h, x:x + w] < DIAGONAL_EDGE
        if found.shape != rough.shape:
            continue
        dark = found.astype(np.int32) if dark is None else dark + found
        used += 1
    if not used:
        return False
    ink = np.pad(dark / used >= DIAGONAL_SHARE, margin + 1)
    ink &= _around_count(ink) >= 4
    ys, xs = np.where(ink)
    if not len(xs):
        return False
    piece = np.where(ink[ys.min() - margin:ys.max() + margin + 1, xs.min() - margin:xs.max() + margin + 1], 0, 255).astype(np.uint8)
    Path(target).parent.mkdir(parents=True, exist_ok=True)
    with FITZ_LOCK:
        fitz.Pixmap(fitz.csGRAY, piece.shape[1], piece.shape[0], piece.tobytes(), False).save(str(target))
    return True


def _around_count(mask) -> np.ndarray:
    """For each pixel of ``mask``, how many of the pixels about it are set."""
    padded = np.pad(mask.astype(int), 1)
    around = np.zeros(mask.shape, dtype=int)
    for dy in (0, 1, 2):
        for dx in (0, 1, 2):
            if dy != 1 or dx != 1:
                around += padded[dy:dy + mask.shape[0], dx:dx + mask.shape[1]]
    return around


# ---------- how the channel words its marks ----------
# The names are not written here: nobody who reads the repository is to learn from it
# where the reports come from. They are given in the environment, as ZSXQ_WORDING, a JSON
# object of regular expressions -- a space may come between any two characters of a name,
# as a reader takes it down --; what is written here is only how a mark is built of them.
# A reader may get a character of a name wrong, so the names are not leaned on alone.
PARTS = ("account", "account_name", "account_start", "platform", "platform_short", "tail", "tail_start", "follow",
         "handle", "handle_digits", "slogan")
NEVER = re.compile(r"(?!)")                  # a pattern nothing matches: the names are not given
_NOTE = re.compile(r"水印|watermark", re.IGNORECASE)
# How a reader's note on a figure begins, and what the report's own text holds that such a
# note on a mark does not: a number or a word in Latin letters.
_LABELLED = re.compile(r"^[「『“\"'\-\s*·\[\(（【>]*(?:说明|注释|水印|标题|图[中上右左]|图片|坐标轴|转写图中可见的全部文字|右下角|右上角|左下角|左上角|底部|顶部)")
_OWN = re.compile(r"[A-Za-z0-9]")
# What a line is left with when it said nothing but a mark: punctuation, and the label a
# reader puts before what it goes on to say about a figure.
_NOTHING = re.compile(r"[\s|/#>:：•·\-—「」『』“”\"'【】\[\]()（）,，。.;；]|说明与注释|注释|说明|标题|图注|备注"
                      r"|坐标轴|图例|标签|图表|水印文字|转写图中可见的全部文字")
_CELL_END, _CELL_EDGE = re.compile(r"\|\s*$"), re.compile(r"\s*\|")   # what lies on either side of a cell
_LATIN = re.compile(r"[A-Za-z0-9]")


def _any(patterns) -> "re.Pattern":
    """One pattern of several, or one nothing matches where there is none."""
    return re.compile("|".join(f"(?:{pattern})" for pattern in patterns if pattern)) if any(patterns) else NEVER


class Wording:
    """The channel's marks as patterns, built of its names. ``account`` is the account's
    name, a character of it possibly misread; ``account_name`` the name as it is written;
    ``account_start`` the characters a misread name may begin with; ``platform`` the
    platform's name, its first character maybe lost, and ``platform_short`` the shorter
    name it goes by in an invitation to join; ``tail`` how the account's name ends and
    ``tail_start`` what may stand before the tail; ``follow`` what may come after the
    account's name, its characters in order; ``handle`` the contact handle and
    ``handle_digits`` the digits it ends in, a reader getting the first of them wrong;
    ``slogan`` the first line of the advertisement. Without the names nothing is a mark.
    With the names: ``marks`` the whole phrases, ``mark`` any of them, ``sign`` how the
    account signs what it writes itself, ``pieces`` a mark cut short and ``bits`` any of
    them, ``owned`` what a piece has that no text of the report's own has, and ``named``
    the names on their own, as a reader may put them anywhere."""

    def __init__(self, **names):
        names = {name: names.get(name) or "" for name in PARTS}
        account, self.account_name, start = (names[name] for name in PARTS[:3])
        platform, short, tail, tail_start, follow = (names[name] for name in PARTS[3:8])
        handle, digits, slogan = (names[name] for name in PARTS[8:])
        self.account, self.platform = account, platform
        after = "".join(rf"(?:\s*{char})?" for char in follow)      # any beginning of what follows the account's name
        self.owned = _any([account, tail])
        signature = rf"公\s*众\s*号\s*[:：·—\-|]*\s*{self.account_name}\s*读\s*研\s*报" if self.account_name else ""
        invitation = (rf"微\s*信\s*扫\s*码\s*加\s*入\s*[「『“\"]?\s*(?:{self.account_name}\s*的\s*{tail}\s*[」』”\"]?|{short})"
                      if short or self.account_name and tail else "")
        self.marks = [pattern for pattern in (
            slogan,
            # the contact handle: as WeChat introduces it, that introduction maybe misread
            # and the handle maybe cut short -- then the digits may be missing --; or bare,
            # with a stray letter a reader put in, and then known by its digits alone: a
            # number set off by a space after a bare handle -- a year -- is not them.
            rf"(?:加\s*)?微\s*信?\s*[号值]*\s*[:：]?\s*(?<![A-Za-z]){handle}(?:\s*[a-z]){{0,2}}\s*(?:{digits})?"
            if handle else "",
            rf"(?<![A-Za-z]){handle}(?:\s*[a-z]){{0,2}}\s*{digits}" if handle and digits else "",
            rf"(?:{platform}\s*[:：]?\s*)?(?:{account})\s*的?\s*{tail}" if account and tail else "",
            signature,                       # how the account signs what it writes itself
            invitation,
        ) if pattern]
        self.mark = _any(self.marks)
        self.sign, self.invite = _any([signature]), _any([invitation])
        # A mark cut short: a reader may take down only the beginning of the name, or the
        # end of it, in a table cell or where a line of the text layer ends. The pieces
        # follow the name's own order: the platform's name and any beginning of what follows
        # it, the account's name and any beginning of what follows it, and the tail.
        self.pieces = [pattern for pattern in (
            rf"{platform}[\s·:：。.…\-]*(?:{account}|{start})?\s*的?{after}" if platform else "",
            rf"(?:{account})\s*的?{after}" if account else "",
            rf"(?:{tail_start}\s*)?(?:的\s*)?{tail}" if tail else "",
        ) if pattern]
        self.bits = _any(self.pieces)
        self.gone_bits = re.compile(r"(?P<before>[ \t]*)(?:" + "|".join(self.pieces) + r")[ \t]*") if self.pieces else NEVER
        self.named = _any([account, platform, tail, handle])
        self.sought = self.named.pattern       # what a store looks for, wherever the names lie

    @classmethod
    def from_env(cls, source=None) -> "Wording":
        """The wording as the environment gives it, in ZSXQ_WORDING. Without it -- or where
        it is not given as it should be -- the names are not known and nothing is a mark."""
        get_config()                              # the environment file is read here, whatever was imported first
        try:
            names = json.loads(os.environ.get("ZSXQ_WORDING", "") if source is None else source or "{}")
        except ValueError:
            logger.warning("ZSXQ_WORDING 不是 JSON：文字里的标记不会被清理")
            return cls()
        if not isinstance(names, dict):
            return cls()
        return cls(**{name: value for name, value in names.items() if name in PARTS and isinstance(value, str)})


WORDING = Wording.from_env()


def _noted(clause) -> bool:
    """Whether a clause is a reader's note on a mark. It is when it says the page carries
    one and names the channel; or when it is a labelled note that says so and holds nothing
    of the report's own, so that a name a reader got wrong does not keep it."""
    if not _NOTE.search(clause):
        return False
    return bool(WORDING.named.search(clause)) or (bool(_LABELLED.search(clause)) and not _OWN.search(clause))


def _unnoted(line) -> str:
    """The line without the clauses in which a reader notes that the page carries a mark."""
    return "".join(part for part in re.split(r"(?<=[。；;])", line) if not _noted(part))


def _piece(line, match) -> bool:
    """Whether a piece of a mark found in a line is the mark: it carries the account's
    name or the tail of the mark's; the line is a reader's labelled note; nothing of the
    report comes after it (a line of the text layer, or a cell, cut it off there); or it
    is a whole cell of a table row written out as text. The platform's name on its own,
    with the report's text on both sides of it, is left."""
    if WORDING.owned.search(match.group(0)) or _LABELLED.match(line):
        return True
    if not _NOTHING.sub("", line[match.end():]):
        return True
    return bool(_CELL_END.search(line[:match.start()])) and bool(_CELL_EDGE.match(line[match.end():]))


def _whole(line) -> bool:
    """Whether a line is the platform's name and nothing else worth keeping: a label or
    punctuation before it, the name set off from what follows it or closing the line, and
    after it at most a few characters of the reader's own, as it gets the name after the
    colon wrong. The report's text -- in Latin letters or digits, at any length, or running
    straight on from the name -- makes the line the report's."""
    for match in WORDING.gone_bits.finditer(line):
        if not re.match(WORDING.platform, match.group(0).lstrip()):
            continue
        after = line[match.end():]
        set_off = bool(re.search(r"[:：·]", match.group(0))) or not _NOTHING.sub("", after)
        return bool(set_off and not _NOTHING.sub("", line[:match.start()])
                    and len(after.strip()) <= 12 and not _LATIN.search(after))
    return False


def _introduced(line, match) -> bool:
    """Whether a piece is the platform's name and its colon, set by a reader into a line of
    the report's own before a word in Latin letters: the colon says the name is not the
    report's, and the word after it says the rest of the line is."""
    return bool(re.match(WORDING.platform, match.group(0).lstrip()) and re.search(r"[:：·]", match.group(0))
                and _LATIN.match(line[match.end():] or " "))


_SEPARATOR, _SEPARATED = re.compile(r"[ 	]*[·•][ 	]*"), re.compile(r"[ 	]*[·•][ 	]*$")   # what sets a mark off


def _runs(line) -> list:
    """Where the channel's wording lies in a line of text: the start and end of each run of
    it, whole phrases, a line that is the platform's name, and what a reader cut short."""
    if _whole(line):
        return [(0, len(line))]
    runs = [(match.start(), match.end()) for match in WORDING.mark.finditer(line)]
    runs += [(match.start(), match.end()) for match in WORDING.gone_bits.finditer(line)
             if _piece(line, match) or _introduced(line, match)]
    runs = _merged(_trimmed(line, start, end) for start, end in runs)
    after = _SEPARATOR.match(line, runs[0][1]) if runs and runs[0][0] == 0 else None
    if after:                                     # a mark opening a line takes its separator with it
        runs[0][1] = after.end()
    before = _SEPARATED.search(line[:runs[-1][0]]) if runs and runs[-1][1] == len(line) else None
    if before:                                    # and one closing a line the one before it
        runs[-1][0] = before.start()
    return runs


def _trimmed(line, start, end) -> tuple:
    """A run of a line without the spaces at its ends: they are dealt with when it is taken out."""
    while start < end and line[start] in " \t":
        start += 1
    while end > start and line[end - 1] in " \t":
        end -= 1
    return start, end


def _merged(runs) -> list:
    out = []
    for start, end in sorted(runs):
        if start == end:
            continue
        if out and start <= out[-1][1]:
            out[-1][1] = max(out[-1][1], end)
        else:
            out.append([start, end])
    return out


def _without(line, runs) -> str:
    """A line without runs of characters, the spaces round a run kept from doubling."""
    for start, end in reversed(runs):
        left, right = start, end
        while left > 0 and line[left - 1] in " \t":
            left -= 1
        while right < len(line) and line[right] in " \t":
            right += 1
        line = line[:left] + (" " if left < start and right < len(line) else "") + line[right:]
    return line


def strip_marks(text) -> str:
    """Text as a reader took it off a page, without the channel's marks, whole or cut
    short. A line that is only a mark, or only a note that the page carries one, goes; a
    mark inside a line leaves the rest of the line."""
    kept = []
    for line in (text or "").split("\n"):
        left = _unnoted(line)
        runs = _runs(left)
        if not runs and left == line:
            kept.append(line)                     # no mark in it: kept as it is, spaces and all
            continue
        rest = re.sub(r"^[·•]\s*", "", _without(left, runs).strip())     # a dot that set the mark off what follows it
        if _NOTHING.sub("", rest):
            kept.append(rest)
    return "\n".join(kept)


def _rows(cells) -> str:
    return "\n".join(" | ".join(row) for row in cells)


def strip_block(block: dict) -> bool:
    """Take the marks off a parsed block, its table cells included. False when nothing of
    it is left and it is not one a reader failed on."""
    cells = block.get("cells")
    if isinstance(cells, list) and block.get("text") == _rows(cells):
        rows, gone = [], 0
        for index, row in enumerate(cells):
            cleaned = [_without(cell, _runs(cell)).strip() if isinstance(cell, str) and _runs(cell) else cell
                       for cell in row]
            if cleaned == row or any(cleaned):
                rows.append(cleaned)
            else:
                gone += index < block.get("header_rows", 0)
        block["cells"], block["text"] = rows, _rows(rows)
        if "header_rows" in block:
            block["header_rows"] -= gone
    else:
        block["text"] = strip_marks(block.get("text") or "")
    return bool(block["text"]) or bool(block.get("missing"))


def clean_page(page, shared=(), own=False, sought=None, least=DIAGONAL_LEAST) -> dict:
    """Take the marks off one page, out of what the file holds: what the forwarding tool
    added to the page's own content, the account's card, the channel's wording in the text
    layer, and the marks burnt into the page -- painted out of the picture where the page is
    one, so that nothing stays in the file under what hides them. A name that lies over the
    report's own print is taken out pixel by pixel, the print kept where it is darker than
    the name. With ``own``, the page is one of what the account writes itself: there the
    pictures lose the band it captions its charts with, and a picture that shows a code
    to scan goes. ``sought`` and ``least`` say where the print across the middle of the
    page was looked for and how like the page has to be there, see ``_across``. What went,
    by kind."""
    import fitz
    counts = {kind: 0 for kind in KINDS}
    added = _unappend(page)
    if added and hasattr(page.parent, "reload_page"):
        page = page.parent.reload_page(page)
    counts["added"] += added
    # What the page says of the account is read first: taking text out redraws the page,
    # and a picture blanked before that comes back.
    asks = _asks(page, own)
    cover = _cover(page, own, asks)
    counts["wording"] += _unword(page)
    if counts["wording"] and hasattr(page.parent, "reload_page"):
        page = page.parent.reload_page(page)
    if cover:
        for info in list(page.get_images(full=True)):
            _drop(page, info[0], info[7])
    if own:
        brand = int(cover) + int(bool(_codes(page, asks)))
    else:
        brand = 0
    if brand and hasattr(page.parent, "reload_page"):
        page = page.parent.reload_page(page)
    counts["brand"] += brand
    if own:
        sheet = _Page(page, shared)
        for picture in sheet.pictures:
            counts["band"] += bool(_band(picture))
        sheet.store()
    pixels = _render(page)
    found = find_marks(pixels)
    if sum(_loose(page, mark, _placed(page)) for mark in found if mark.cover) and hasattr(page.parent, "reload_page"):
        page = page.parent.reload_page(page)
        pixels, found = _render(page), find_marks(pixels)
    sheet = _Page(page, shared)
    # A mark that the text layer holds is taken out as text, where nothing of the report's
    # own runs across where it is. What that leaves -- the patch of its own a mark drew over
    # the page -- is covered over the page; a copy of it burnt into the page image under
    # that is painted out of the image as well.
    layered = [mark for mark in found if mark.cover and _layered(page, _rect(page, mark.box))]
    below = []
    if layered:
        for mark in layered:
            page.add_redact_annot(_rect(page, mark.box), fill=False)
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
        pixels = _render(page)
        below = [mark for mark in layered if _under(sheet, page, mark)]
        found = layered + [mark for mark in find_marks(pixels) if not any(_within(mark.box, kept.box) for kept in layered)]
    if found:
        over = _Page(page, shared, pictures=False)
        for mark in found:
            fill = _fill(pixels, mark.box)
            expected = _expected(mark.box, fill)
            grow, spare = _grows(pixels, mark.box, expected)
            if mark.kind == "name" and not mark.cover:
                counts["on_text"] += 1
                sheet.lift(mark.box, grow, fill, _darker(pixels, mark.box))
            else:
                for piece in fill:
                    rect = _strip(page, piece, mark.box, grow)
                    if mark not in layered or mark in below:
                        sheet.paint(rect, piece[4])
                    if mark in layered:
                        over.paint(rect, piece[4])
                for piece, colour in _fringe(mark.box, expected, spare):
                    rect = _on_page(page, piece)
                    if mark not in layered or mark in below:
                        sheet.paint(rect, _rgb(colour))
                    if mark in layered:
                        over.paint(rect, _rgb(colour))
            counts[mark.kind] += 1
    # The print across the middle of the page is read with the marks at the top and at the
    # bottom: none of them lies in the way of another, and the picture is put back once.
    counts["diagonal"] += _across(page, sheet, sought, least)
    sheet.store()
    # What is still to be seen -- a picture the page shows that is not its own, say -- is
    # covered on the page: nobody who gets the file is to see a mark.
    for mark in find_marks(_render(page)):
        fill = _fill(pixels, mark.box)
        grow, spare = _grows(pixels, mark.box, _expected(mark.box, fill))
        over = _Page(page, shared, pictures=False)
        for piece in fill:
            over.paint(_strip(page, piece, mark.box, grow), piece[4])
        for piece, colour in _fringe(mark.box, _expected(mark.box, fill), spare):
            over.paint(_on_page(page, piece), _rgb(colour))
        logger.debug("第 %d 页的标记画进了页面图片仍看得见，改在页面上盖住", page.number + 1)
    return counts


def _darker(pixels, box) -> int:
    """The grey a pixel of a name's box has to be under to be the report's print and not
    the name's own: the name's print, DARKER darker."""
    x0, y0, x1, y1 = box
    inside = pixels[y0:y1, x0:x1]
    ink = inside[_ink(inside)]
    return max(0, int(np.median(ink).mean()) - DARKER) if len(ink) else 0


KINDS = ("advertisement", "name", "on_text", "added", "wording", "brand", "band", "diagonal")



def clean_pdf(path, *, apply=False, target=None) -> dict:
    """Take the marks off every page of a PDF, see ``clean_page``. Without ``apply`` the
    file is only read and the result says what would be done; with it the cleaned file
    replaces the original -- or, given ``target``, the file at that path, the original
    being left as it is where somebody keeps it. ``changed`` is how many pages would change."""
    import fitz
    result = {"pages": 0, "changed": 0, "unreadable": 0, **{kind: 0 for kind in KINDS}}
    # Read in whole: a file held open cannot be replaced under Windows.
    with FITZ_LOCK, open(path, "rb") as handle:
        doc = fitz.open(stream=handle.read(), filetype="pdf")
    shown = {}
    for page in doc:                 # a picture that more than one page shows is left as it is, see _Page
        try:
            drawn = [xref for xref, _, _ in _drawn(page)]    # what the page draws, not what its resources list:
            listed = len(page.get_image_info(xrefs=False))
        except Exception:  # noqa: BLE001 a page whose content cannot be read: nothing of it is known
            continue
        if len(drawn) != listed:    # one report lists all of its pictures on every page
            drawn = [info[0] for info in page.get_images(full=True)]     # the content not saying: all that is listed
        for xref in drawn:
            shown[xref] = shown.get(xref, 0) + 1
    shared = {xref for xref, count in shown.items() if count > 1}
    # What the account writes itself signs itself, or asks for readers, in its text layer.
    own = any(WORDING.sign.search(page.get_text()) or WORDING.invite.search(page.get_text()) for page in doc)
    # The print is looked for on every page before anything is done to any of them: where
    # most pages of a file have it, a page that has little of it showing is believed too.
    # And where no page shows enough of it to be known by itself -- the report's print lies
    # over it on every page --, a page that has little of it showing is believed where a few
    # pages of the file read like it a little at that place; one or two prove nothing.
    sought = {}
    for page in doc:
        try:
            found = _seek(page)
        except Exception:  # noqa: BLE001 as above
            found = None
        if found is not None:
            sought[page.number] = found
    places = [(found[3], found[4]) for found in sought.values() if found[5] >= DIAGONAL_LEAST]
    where = np.median(places, axis=0) if places else None
    weak = [(found[3], found[4]) for found in sought.values() if found[5] >= DIAGONAL_WEAK]
    try:
        for page in doc:
            found, least = sought.get(page.number), DIAGONAL_LEAST
            if found is not None and found[5] >= DIAGONAL_NEAR:
                place = np.array(found[3:5])
                at = where is not None and np.abs(place - where).max() <= DIAGONAL_THERE
                together = sum(np.abs(np.array(other) - place).max() <= DIAGONAL_THERE for other in weak) >= DIAGONAL_PAGES
                if at or together:
                    least = DIAGONAL_NEAR
            try:
                counts = clean_page(page, shared, own, found, least)
            except Exception as e:  # noqa: BLE001 a page cut short with its file: it is left, the rest is done
                logger.warning("第 %d 页读不了，这一页不动: %s: %s", page.number + 1, type(e).__name__, e)
                result["unreadable"] += 1
                continue
            result["pages"] += 1
            result["changed"] += any(counts[kind] for kind in KINDS)
            for kind in KINDS:
                result[kind] += counts[kind]
        if apply and result["changed"]:
            _replace(doc, target or path)
    finally:
        doc.close()
    return result


_PAINTED = re.compile(rb"\s*q\s+[-\d.\s]+re\s+h\s+[-\d.\s]+rg\s+f\s+Q\s*")     # a rectangle painted over a page


def _over_mark(text, page) -> bool:
    """Whether a rectangle a stream paints lies where the marks sit: only such a one is
    what a pass painted over a mark, and not something of the report's own."""
    import fitz
    numbers = re.findall(rb"[-\d.]+", text.split(b"re")[0])
    if len(numbers) != 4:
        return False
    x0, y0, width, height = (float(number) for number in numbers)
    rect = fitz.Rect(x0, page.rect.height - y0 - height, x0 + width, page.rect.height - y0)
    return any(fitz.Rect(zone[0] * page.rect.width, zone[2] * page.rect.height, zone[1] * page.rect.width,
                         zone[3] * page.rect.height).contains(rect) for zone in (ADVERTISEMENT, NAME))


def uncover(path, target) -> int:
    """Write to ``target`` the file as it was before a pass before this one painted
    rectangles over the marks on its pages -- the pages as they came, marks and all -- for
    a copy that has to be kept of a file of which no other is left. How many streams went."""
    import fitz
    with FITZ_LOCK, open(path, "rb") as handle:
        doc = fitz.open(stream=handle.read(), filetype="pdf")
    gone = 0
    try:
        for page in doc:
            kept = []
            for xref in page.get_contents():
                text = _stream(doc, xref)
                if _PAINTED.fullmatch(text) and _over_mark(text, page):
                    gone += 1
                else:
                    kept.append(xref)
            if len(kept) != len(page.get_contents()):
                if not kept:
                    kept = [doc.get_new_xref()]
                    doc.update_object(kept[0], "<<>>")
                    doc.update_stream(kept[0], b"")
                page.set_contents(kept[0]) if len(kept) == 1 else doc.xref_set_key(
                    page.xref, "Contents", "[" + " ".join(f"{xref} 0 R" for xref in kept) + "]")
        _replace(doc, target)
    finally:
        doc.close()
    return gone


def _replace(doc, path):
    """Write the document over the file it was read from, through a file beside it, leaving
    out what nothing points to any more: a picture that held marks among it."""
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".", prefix=".clean-", suffix=".pdf")
    os.close(fd)
    try:
        doc.save(tmp, garbage=4, deflate=True)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
