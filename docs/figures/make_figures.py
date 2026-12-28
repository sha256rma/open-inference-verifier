"""Draws the figures the docs show, as plain SVG with no outside fonts or files.

    python docs/figures/make_figures.py docs/figures

how-it-works.svg and scale.svg wear the look of the studio. That is ink on paper, with blue
toward "matches", orange toward "differs" and no other color. decibans.svg belongs to the
older reading and keeps the look it was drawn in.
"""
import sys
from pathlib import Path

PAPER, EDGE, STRONG = "#ffffff", "#e3e6ea", "#c9cdd4"  # the sheet a figure lies on, the sheet's border and a stronger line
INK, SECOND, THIRD = "#16191d", "#5b6270", "#8a909c"
TOWARD_MATCH, TOWARD_DIFFER = "#257de0", "#f47230"  # the only two colors. A word never wears one. A disc or a wash beside it does
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'Noto Sans', Helvetica, Arial, sans-serif"
MONO = "ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, monospace"
W = 980

# The scale as the studio draws it. tests/test_docs.py holds these numbers to src/oiv/evidence.py and src/oiv/studio/chart.py.
LINE = 20  # points to either line
OVER = 1.35  # a picture reaches this many times as far as a line, since the pointer can come to rest beyond one
LEAST = 10  # answers a picture is wide for at least
CHART = (470, 240)  # the size of one reading in scale.svg
LEFT, RIGHT, TOP, BOTTOM = 8, 48, 8, 26  # room around the plot. The pointer's number stands to the right and the count under it

# Two readings of made-up answers, as the scale itself worked them out. Each number is where the pointer stood after one more
# answer. tests/test_docs.py works both out again from the made-up sources of the tests.
MATCHES = [0.16, 0.5, 1.4, 0.76, 1.01, 1.88, 2.36, 0.39, 1.22, 1.62, 2.18, 2.71, 3.25, 0.79, 1.6, 1.43, 1.84, 1.52, 2.43, 2.7, 3.54, 2.98, 3.34, 4.28,
           0.59, 0.4, 1.2, 1.83, 2.6, 3.03, 2.99, 3.61, 4.33, 4.54, 4.15, 4.71, 4.76, 5.18, 5.7, 6.28, 7.19, 7.99, 8.4, 9.16, 9.94, 10.74, 4.74, 5.28,
           5.28, 6.18, 7.04, 5.63, 6.32, 6.98, 7.29, 4.64, 2.28, 2.64, 3.34, 4.21, 4.82, 4.87, 5.68, 6.55, 6.72, 7.63, 8.46, 8.99, 8.7, 8.99, 9.78,
           10.14, 10.89, 11.41, 10.07, 10.43, 11.08, 11.46, 11.08, 11.6, 12.35, 13.23, 9.28, 9.89, 10.75, 11.64, 11.91, 12.72, 13.65, 14.32, 13.79,
           14.7, 15.52, 15.39, 15.71, 16.48, 16.48, 17.23, 16.09, 17.01, 17.92, 18.5, 19.39, 13.62, 14.23, 15.07, 15.76, 15.22, 15.99, 16.86, 17.68,
           18.53, 19.45, 19.98, 20.4]
DIFFERS = [-5.86, -10.25, -14.06, -19.88, -24.24]
CANT_TELL = "Can\u2019t tell"  # as the studio writes it


def esc(text):
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def text(x, y, s, size=16, fill=INK, weight=400, anchor="start", family=FONT):
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="{family}" font-size="{size}" font-weight="{weight}" '
            f'fill="{fill}" text-anchor="{anchor}">{esc(s)}</text>')


def short(number):
    return f"{number:.1f}".rstrip("0").rstrip(".")


def points(value):
    """Where the pointer stands, with its sign and one digit after the point."""
    return f"{value:+.1f}".replace("-", "\u2212")


def stroke(d, color=INK, width=1.5, more=""):
    return f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round"{more}/>'


def sheet(height, label, body):
    """A figure on a paper sheet of its own, so that it reads on a light page and on a dark one."""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {height}" width="{W}" height="{height}" role="img" aria-label="{esc(label)}">'
            f'<title>{esc(label)}</title><rect x="0.5" y="0.5" width="{W - 1}" height="{height - 1}" rx="10" fill="{PAPER}" stroke="{EDGE}"/>'
            f'{"".join(body)}</svg>\n')


# the scale ----------------------------------------------------------------------------------
def way(trail, left, right, top, bottom):
    """Where a reading lies in a plot. The arithmetic is that of src/oiv/studio/chart.py, so a figure shows what the studio shows."""
    reach = LINE * OVER
    step = (right - left) / max(len(trail), LEAST)
    across = lambda count: round(left + count * step, 1)
    down = lambda position: round(top + (reach - min(reach, max(-reach, position))) / (2 * reach) * (bottom - top), 1)
    spots = [(left, down(0.0)), *((across(count), down(position)) for count, position in enumerate(trail, start=1))]
    path = "M" + " L".join(f"{short(x)},{short(y)}" for x, y in spots)
    return {"path": path, "area": f"{path} L{short(spots[-1][0])},{short(down(0.0))} Z", "end": spots[-1],
            "zero": down(0.0), "upper": down(LINE), "lower": down(-LINE), "over": max(trail) > 0, "under": min(trail) < 0}


def wash(left, top, width, height, color):
    """A faint wash of a side's color over the room beyond that side's line."""
    return f'<rect x="{short(left)}" y="{short(top)}" width="{short(width)}" height="{short(height)}" fill="{color}" fill-opacity=".07"/>'


def half(area, right, top, height, color):
    """The wash between the way and zero on one side of zero. A window of its own cuts off what lies on the other side."""
    window = f'x="0" y="{short(top)}" width="{short(right)}" height="{short(height)}" viewBox="0 {short(top)} {short(right)} {short(height)}"'
    return f'<svg {window}><path d="{area}" fill="{color}" fill-opacity=".16"/></svg>'


def ground(at, left, right, top, bottom):
    """What lies under the way. A wash beyond each line, the zero line, and a wash between the way and zero on the side it is on."""
    beyond = wash(left, top, right - left, at["upper"] - top, TOWARD_MATCH) + wash(left, at["lower"], right - left, bottom - at["lower"], TOWARD_DIFFER)
    over = half(at["area"], right, top, at["zero"] - top, TOWARD_MATCH) if at["over"] else ""
    under = half(at["area"], right, at["zero"], bottom - at["zero"], TOWARD_DIFFER) if at["under"] else ""
    return beyond + stroke(f"M{short(left)} {short(at['zero'])}H{short(right)}", STRONG, 1) + over + under


def lines(at, left, right):
    """The two dotted lines a reading stops at."""
    return "".join(stroke(f"M{short(left)} {short(at[one])}H{short(right)}", SECOND, 1.5, ' stroke-dasharray="1.5 4"') for one in ("upper", "lower"))


def pointer(at, trail):
    """The way the pointer took and the dot where it came to rest, which wears the color of its side."""
    x, y = at["end"]
    side = TOWARD_MATCH if trail[-1] > 0 else TOWARD_DIFFER if trail[-1] < 0 else INK
    return stroke(at["path"], INK, 2) + f'<circle cx="{short(x)}" cy="{short(y)}" r="4.5" fill="{side}" stroke="{PAPER}" stroke-width="2"/>'


def reading(trail, x, y):
    """One reading the way the studio draws it, in a box of the size CHART with its top left corner at (x, y)."""
    width, height = CHART
    left, right, top, bottom = LEFT, width - RIGHT, TOP, height - BOTTOM
    at = way(trail, left, right, top, bottom)
    end, rest = at["end"]
    count = f"{len(trail)} response{'' if len(trail) == 1 else 's'}"
    return (f'<g transform="translate({x} {y})">' + ground(at, left, right, top, bottom) + lines(at, left, right)
            + text(left + 5, at["upper"] - 6, f"Matches +{LINE}", 14, SECOND, 600) + text(left + 5, at["lower"] + 14, f"Differs \u2212{LINE}", 14, SECOND, 600)
            + pointer(at, trail) + text(end + 9, min(bottom, max(top + 9.0, rest + 4.0)), points(trail[-1]), 15.5, INK, 700)
            + text(end, height - 8, count, 14, SECOND, 400, "end" if end > (left + right) / 2 else "start") + "</g>")


def scale():
    """Two readings on the scale, one that ends at each line."""
    left, right, top = 32, W - 40 - (CHART[0] - RIGHT), 60
    out = []
    for x, name, color, trail in ((left, "Matches", TOWARD_MATCH, MATCHES), (right, "Differs", TOWARD_DIFFER, DIFFERS)):
        out.append(f'<circle cx="{x + LEFT + 5}" cy="{top - 18}" r="5" fill="{color}"/>' + text(x + LEFT + 17, top - 12, name, 17, INK, 700))
        out.append(reading(trail, x, top))
    out.append(text(left + LEFT, top + CHART[1] + 31, "Two readings of made-up responses. The pointer is measured in points.", 14, SECOND))
    label = (f"Two readings of made-up responses on the scale, each drawn as the way the pointer took between two dotted lines. "
             f"The first reaches the upper line, Matches +{LINE}, after {len(MATCHES)} responses. "
             f"The second reaches the lower line, Differs \u2212{LINE}, after {len(DIFFERS)} responses.")
    return sheet(top + CHART[1] + 58, label, out)


# how it works -------------------------------------------------------------------------------
MARGIN = 36
COLUMN = (W - 2 * MARGIN) / 4
CHIP, PITCH, ROWS, ACROSS = 14, 20, 5, 6  # a small square stands for one answer
STEPS = (("A reference is made once", "for each model, from a", "source you trust."),
         ("A session\u2019s responses", "are read against it,", "one at a time."),
         ("Each response moves a", "pointer on one scale."),
         ("The reading stops at the", "first of two lines, and the", "result goes into a report."))


def source(x, y):
    """A source of answers, as a machine of two shelves."""
    shelf = lambda top: (f'<rect x="{x}" y="{top}" width="36" height="17" rx="6" fill="none" stroke="{INK}" stroke-width="1.5"/>'
                         f'<circle cx="{x + 9}" cy="{top + 8.5}" r="1.8" fill="{INK}"/>' + stroke(f"M{x + 16} {top + 8.5}h11"))
    return shelf(y) + shelf(y + 23)


def arrow(x, y, length):
    """A short arrow to the right, with no word on it."""
    tip = x + length
    return stroke(f"M{x} {y}H{tip}M{tip - 4.5} {y - 4.5}l4.5 4.5l-4.5 4.5", SECOND)


def square(left, top, color=None):
    """One answer. Without a color it waits to be read."""
    if color:
        return f'<rect x="{left}" y="{top}" width="{CHIP}" height="{CHIP}" rx="4" fill="{color}"/>'
    return f'<rect x="{left + .75}" y="{top + .75}" width="{CHIP - 1.5}" height="{CHIP - 1.5}" rx="3.25" fill="none" stroke="{STRONG}" stroke-width="1.5"/>'


def reference(x, y):
    """The answers a reference holds."""
    return "".join(square(x + n % ACROSS * PITCH, y + n // ACROSS * PITCH, STRONG) for n in range(ROWS * ACROSS))


def session(x, y, now):
    """A session's answers. The ones before `now` were read, a frame lies around the one that is read now, and the rest wait."""
    left, top = x + now % ACROSS * PITCH, y + now // ACROSS * PITCH
    squares = "".join(square(x + n % ACROSS * PITCH, y + n // ACROSS * PITCH, INK if n == now else THIRD if n < now else None) for n in range(ROWS * ACROSS))
    return squares + f'<rect x="{left - 3}" y="{top - 3}" width="{CHIP + 6}" height="{CHIP + 6}" rx="6" fill="none" stroke="{INK}" stroke-width="1.5"/>'


def report(x, y, color):
    """A report, as a sheet with a folded corner. The disc on it is the result it keeps."""
    return (stroke(f"M{x} {y}h24l12 12v36h-36zM{x + 24} {y}v12h12") + f'<circle cx="{x + 10}" cy="{y + 22}" r="3.5" fill="{color}"/>'
            + stroke(f"M{x + 18} {y + 22}h10M{x + 8} {y + 31}h20M{x + 8} {y + 39}h12", STRONG, 2))


def how_it_works():
    """Four things in order, from the reference to the report."""
    columns = [MARGIN + n * COLUMN for n in range(4)]
    middle, tall = 110, 152  # the row of pictures lies around this line
    block = middle - ((ROWS - 1) * PITCH + CHIP) / 2
    wide_block = (ACROSS - 1) * PITCH + CHIP
    out = [source(columns[0], middle - 20), arrow(columns[0] + 44, middle, 14), reference(columns[0] + 68, block),
           session(columns[1], block, ROWS // 2 * ACROSS + 2), arrow(columns[1] + wide_block + 12, middle, columns[2] - columns[1] - wide_block - 24)]
    # the scale takes two columns, since the pointer moves on it and stops on it
    left, wide = columns[2], 376
    at = way(MATCHES, 0, wide, 0, tall)
    named = lambda y, color, name: f'<circle cx="10" cy="{short(y - 4.8)}" r="3.8" fill="{color}"/>' + text(20, y, name, 14, INK, 600)
    out.append(f'<g transform="translate({short(left)} {short(middle - tall / 2)})">' + ground(at, 0, wide, 0, tall) + lines(at, 0, wide)
               + named(at["upper"] - 6, TOWARD_MATCH, "Matches") + named(at["lower"] + 15, TOWARD_DIFFER, "Differs")
               + named(at["zero"] + 23, STRONG, CANT_TELL) + text(20, at["zero"] + 42, "when the responses run out between the lines", 14, SECOND)
               + pointer(at, MATCHES) + "</g>")
    end = middle - tall / 2 + at["end"][1]
    out += [arrow(left + wide + 11, end, 17), report(left + wide + 38, end - 22, TOWARD_MATCH)]
    for number, (x, sentence) in enumerate(zip(columns, STEPS), start=1):
        out.append(text(x, 228, str(number), 16, INK, 700))
        out += [text(x, 252 + 21 * row, words, 15, INK) for row, words in enumerate(sentence)]
    label = ("A reference is made once for each model, from a source you trust. A session's responses are read against it, one at a time, and each "
             "response moves a pointer on one scale. The reading stops at the first of two lines, Matches or Differs, and the result goes into a report. "
             "It reads Can't tell when the responses run out between the lines.")
    return sheet(326, label, out)


# the older reading --------------------------------------------------------------------------
def decibans():
    """How the older reading weighs what it finds, in the look that figure was drawn in. spec/reading.md shows it."""
    ground, ink, soft, violet, green = "#E4E8E2", "#1F2E29", "#56645E", "#5B3FA0", "#2F7A55"
    H = 268
    x0, x1 = 70, W - 70
    y = 118
    span = x1 - x0

    def at(db):
        return x0 + (db + 20) / 40 * span

    out = [f'<rect width="{W}" height="{H}" rx="16" fill="{ground}"/>']
    out.append(text(28, 46, "From a reading to a result", 18, violet, 650))
    out.append(f'<rect x="{at(-20):.1f}" y="{y}" width="{at(-3)-at(-20):.1f}" height="34" rx="6" fill="{violet}"/>')
    out.append(f'<rect x="{at(-3):.1f}" y="{y}" width="{at(3)-at(-3):.1f}" height="34" fill="#AEB9B1"/>')
    out.append(f'<rect x="{at(3):.1f}" y="{y}" width="{at(20)-at(3):.1f}" height="34" rx="6" fill="{green}"/>')
    out.append(f'<rect x="{at(-3)-8:.1f}" y="{y}" width="8" height="34" fill="{violet}"/><rect x="{at(3):.1f}" y="{y}" width="8" height="34" fill="{green}"/>')
    out.append(text((at(-20) + at(-3)) / 2, y + 22.5, "Differs from the reference", 15.5, "#FFFFFF", 650, "middle"))
    out.append(text((at(3) + at(20)) / 2, y + 22.5, "Matches the reference", 15.5, "#FFFFFF", 650, "middle"))
    out.append(text(at(0), y - 30, "Not enough", 14.5, ink, 650, "middle"))
    out.append(text(at(0), y - 12, "responses yet", 14.5, ink, 650, "middle"))
    for db in (-20, -10, -3, 0, 3, 10, 20):
        out.append(f'<path d="M{at(db):.1f} {y+34}v9" stroke="{ink}" stroke-width="1.4"/>')
        out.append(text(at(db), y + 61, ("+" if db > 0 else "") + (f"{db} dB" if db else "0"), 14, ink, 500, "middle", MONO))
    out.append(text(at(-10), y + 88, "this outcome is 10 times as", 14.2, soft, 400, "middle"))
    out.append(text(at(-10), y + 107, "common on other hosts", 14.2, soft, 400, "middle"))
    out.append(text(at(10), y + 88, "this outcome is 10 times as common", 14.2, soft, 400, "middle"))
    out.append(text(at(10), y + 107, "on the reference's own service", 14.2, soft, 400, "middle"))
    out.append(text(at(-20), y + 88, "one reading", 13.4, soft, 400, "middle"))
    out.append(text(at(-20), y + 106, "counts for", 13.4, soft, 400, "middle"))
    out.append(text(at(-20), y + 124, "20 dB at most", 13.4, soft, 400, "middle"))
    out.append(text(at(20), y + 88, "one reading", 13.4, soft, 400, "middle"))
    out.append(text(at(20), y + 106, "counts for", 13.4, soft, 400, "middle"))
    out.append(text(at(20), y + 124, "20 dB at most", 13.4, soft, 400, "middle"))
    label = ("A reading is weighed in decibans. At minus 3 dB or lower the session differs from the reference, at plus 3 dB or "
             "higher it matches, and in between there are not enough responses yet. One reading counts for 20 dB at most.")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-label="{esc(label)}">'
            f'<title>{esc(label)}</title>{"".join(out)}</svg>\n')


FIGURES = {"how-it-works.svg": how_it_works, "scale.svg": scale, "decibans.svg": decibans}

if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    for name, draw in FIGURES.items():
        (out / name).write_text(draw(), encoding="utf-8")
    print("written", sorted(FIGURES))
