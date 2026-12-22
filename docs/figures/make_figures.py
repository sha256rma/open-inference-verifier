"""Draws the figures the README shows, as plain SVG with no outside fonts or files.

    python docs/figures/make_figures.py docs/figures
"""
import sys
from pathlib import Path

GROUND, SHEET, EDGE = "#E4E8E2", "#F6F7F3", "#C9D1C9"
INK, SOFT, VIOLET, LAMP, OK, DARK = "#1F2E29", "#56645E", "#5B3FA0", "#FFE9A8", "#2F7A55", "#1F2E29"
PALE, HUSH = "#F6F7F3", "#B7C3BC"
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'Noto Sans', Helvetica, Arial, sans-serif"
MONO = "ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, monospace"

W = 980
PAD = 28
GAP = 34
CARD_W = (W - 2 * PAD - 3 * GAP) / 4
CARD_H = 178


def esc(text):
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def text(x, y, s, size=16, fill=INK, weight=400, anchor="start", family=FONT):
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="{family}" font-size="{size}" font-weight="{weight}" '
            f'fill="{fill}" text-anchor="{anchor}">{esc(s)}</text>')


# icons: each draws inside a box 120 wide and 46 tall, at (x, y), with stroke color c and accent a
def icon_source(x, y, c, a):
    out = [f'<rect x="{x+2}" y="{y+3}" width="78" height="17" rx="3"/>', f'<rect x="{x+2}" y="{y+26}" width="78" height="17" rx="3"/>']
    for row in (11.5, 34.5):
        out.append(f'<path d="M{x+30} {y+row}h42"/>')
        out.append(f'<circle cx="{x+13}" cy="{y+row}" r="2.6" fill="{a}" stroke="none"/>')
        out.append(f'<circle cx="{x+21.5}" cy="{y+row}" r="2.6" fill="{c}" stroke="none"/>')
    return "".join(out)


def icon_asks(x, y, c, a):
    out = []
    for r in range(4):
        for k in range(11):
            lit = (r, k) not in {(0, 9), (0, 10), (2, 10), (3, 8), (3, 9), (3, 10)}
            out.append(f'<circle cx="{x+6+k*10.4:.1f}" cy="{y+6+r*11.3:.1f}" r="3.4" fill="{a if lit else "none"}" stroke="{c}" stroke-width="1.1"/>')
    return "".join(out)


def icon_honest(x, y, c, a):
    return (f'<path d="M{x+2} {y+42}c16 0 20 -36 34 -36s18 36 34 36" stroke="{c}"/>'
            f'<path d="M{x+22} {y+42}c16 0 20 -36 34 -36s18 36 34 36" stroke="{a}"/>'
            f'<path d="M{x+2} {y+42}h112" stroke="{c}"/>'
            f'<path d="M{x+36} {y+2}v-0M{x+36} {y+2}h20M{x+36} {y-1}v6M{x+56} {y-1}v6" stroke="{c}" stroke-width="1.2"/>')


def icon_folder(x, y, c, a):
    return (f'<path d="M{x+2} {y+10}a3 3 0 0 1 3 -3h22l7 7h43a3 3 0 0 1 3 3v24a3 3 0 0 1 -3 3h-72a3 3 0 0 1 -3 -3z"/>'
            f'<path d="M{x+13} {y+24}h30M{x+13} {y+32}h44" stroke="{a}"/>')


def icon_session(x, y, c, a):
    return (f'<rect x="{x+2}" y="{y+2}" width="112" height="42" rx="4"/>'
            f'<g stroke-width="3.4" stroke-linecap="round"><path d="M{x+10} {y+10}h26M{x+10} {y+18}h18M{x+10} {y+26}h32M{x+10} {y+34}h22"/>'
            f'<path d="M{x+43} {y+10}h56M{x+35} {y+18}h66M{x+49} {y+26}h44M{x+39} {y+34}h58" stroke="{a}"/></g>')


def icon_rules(x, y, c, a):
    out = [f'<path d="M{x+2} {y+8}h112M{x+2} {y+23}h112M{x+2} {y+38}h112" stroke="{c}" stroke-width="1" opacity=".45"/>']
    out.append(f'<path d="M{x+2} {y+8}h112" stroke="{a}" stroke-width="5"/>')
    for k in range(12):
        out.append(f'<path d="M{x+6+k*9.6:.1f} {y+18}v10" stroke="{a}" stroke-width="2"/>')
    for k in (38, 76, 112):
        out.append(f'<path d="M{x+k} {y+32}v12" stroke="{a}" stroke-width="2.4"/>')
    return "".join(out)


def icon_readings(x, y, c, a):
    return (f'<path d="M{x+2} {y+30}h112" stroke="{c}" stroke-dasharray="3 4" stroke-width="1.2"/>'
            f'<path d="M{x+2} {y+40}l16 -2l16 -4l16 -9l16 -5l16 -8l16 -3l14 -4" stroke="{a}" stroke-width="2.2" stroke-linejoin="round"/>'
            f'<circle cx="{x+112}" cy="{y+5}" r="3.6" fill="{a}" stroke="none"/>')


def icon_result(x, y, c, a):
    return (f'<circle cx="{x+12}" cy="{y+23}" r="9" fill="#7FD3A6" stroke="none"/>'
            f'<path d="M{x+52} {y+12}l11 11l-11 11l-11 -11z" fill="#B9A3EE" stroke="none"/>'
            f'<circle cx="{x+92}" cy="{y+23}" r="8" stroke="{a}" stroke-width="2.2" fill="none"/>')


def card(x, y, icon, title, lines, key=False):
    fill, edge = (DARK, DARK) if key else (SHEET, EDGE)
    ink, soft, stroke, accent = (PALE, HUSH, LAMP, LAMP) if key else (INK, SOFT, INK, VIOLET)
    out = [f'<rect x="{x:.1f}" y="{y:.1f}" width="{CARD_W:.1f}" height="{CARD_H}" rx="12" fill="{fill}" stroke="{edge}" stroke-width="1.5"/>']
    out.append(f'<g fill="none" stroke="{stroke}" stroke-width="1.6" stroke-linecap="round">{icon(x + 16, y + 18, stroke, accent)}</g>')
    out.append(text(x + 16, y + 92, title, 17.5, ink, 650))
    for i, line in enumerate(lines):
        out.append(text(x + 16, y + 116 + i * 21, line, 14.6, soft))
    return "".join(out)


def arrow(x, y):
    return (f'<path d="M{x+7:.1f} {y}h{GAP-17:.1f}" stroke="{SOFT}" stroke-width="1.8" stroke-linecap="round"/>'
            f'<path d="M{x+GAP-15:.1f} {y-5.5}l6.5 5.5l-6.5 5.5" fill="none" stroke="{SOFT}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>')


def lane(y, title, cards):
    out = [text(PAD, y, title, 18, VIOLET, 650)]
    top = y + 16
    for i, (icon, name, lines, key) in enumerate(cards):
        x = PAD + i * (CARD_W + GAP)
        out.append(card(x, top, icon, name, lines, key))
        if i < len(cards) - 1:
            out.append(arrow(x + CARD_W, top + CARD_H / 2))
    return "".join(out), top


def how_it_works():
    a, a_top = lane(46, "Once for each model, a reference", [
        (icon_source, "A source you trust", ["The maker's own service,", "or published weights on", "a machine you control"], False),
        (icon_asks, "The same questions", ["Each one is asked many", "times, so the answers", "form a distribution"], False),
        (icon_honest, "Honest runs", ["Second samples from the", "same source show how", "far honest answers vary"], False),
        (icon_folder, "Reference", ["A folder of answers,", "token counts and", "first-token probabilities"], True),
    ])
    b_y = a_top + CARD_H + 72
    b, b_top = lane(b_y, "For every session, a replay", [
        (icon_session, "Session", ["The prompts you sent and", "the answers a host", "returned, read in place"], False),
        (icon_rules, "Rules", ["Say which mechanism", "runs on which answers,", "and how often"], False),
        (icon_readings, "Readings", ["A measured distance", "from the reference,", "weighed in decibans"], False),
        (icon_result, "Result", ["Matches, differs by a", "measured distance, or", "not enough answers yet"], True),
    ])
    # the reference feeds the readings
    x_ref = PAD + 3 * (CARD_W + GAP) + CARD_W / 2
    x_read = PAD + 2 * (CARD_W + GAP) + CARD_W / 2
    y0, y1, ym = a_top + CARD_H, b_top, a_top + CARD_H + 30
    link = (f'<path d="M{x_ref:.1f} {y0+1}V{ym}H{x_read:.1f}V{y1-9}" fill="none" stroke="{INK}" stroke-width="1.8" stroke-linejoin="round"/>'
            f'<path d="M{x_read-6:.1f} {y1-12}l6 7l6 -7" fill="none" stroke="{INK}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
            + text(x_ref - 14, ym - 9, "every reading is measured against it", 14, INK, 500, "end"))
    H = b_top + CARD_H + PAD
    label = ("A reference is made once for each model, from a source you trust. Every session is then replayed through "
             "rules that fire mechanisms, each reading is measured against the reference, and the session gets a result.")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H:.0f}" width="{W}" height="{H:.0f}" role="img" aria-label="{esc(label)}">'
            f'<title>{esc(label)}</title><rect width="{W}" height="{H:.0f}" rx="16" fill="{GROUND}"/>{a}{b}{link}</svg>\n')


def scale():
    H = 268
    x0, x1 = 70, W - 70
    y = 118
    span = x1 - x0

    def at(db):
        return x0 + (db + 20) / 40 * span

    out = [f'<rect width="{W}" height="{H}" rx="16" fill="{GROUND}"/>']
    out.append(text(PAD, 46, "From a reading to a result", 18, VIOLET, 650))
    out.append(f'<rect x="{at(-20):.1f}" y="{y}" width="{at(-3)-at(-20):.1f}" height="34" rx="6" fill="{VIOLET}"/>')
    out.append(f'<rect x="{at(-3):.1f}" y="{y}" width="{at(3)-at(-3):.1f}" height="34" fill="#AEB9B1"/>')
    out.append(f'<rect x="{at(3):.1f}" y="{y}" width="{at(20)-at(3):.1f}" height="34" rx="6" fill="{OK}"/>')
    out.append(f'<rect x="{at(-3)-8:.1f}" y="{y}" width="8" height="34" fill="{VIOLET}"/><rect x="{at(3):.1f}" y="{y}" width="8" height="34" fill="{OK}"/>')
    out.append(text((at(-20) + at(-3)) / 2, y + 22.5, "Differs from the reference", 15.5, "#FFFFFF", 650, "middle"))
    out.append(text((at(3) + at(20)) / 2, y + 22.5, "Matches the reference", 15.5, "#FFFFFF", 650, "middle"))
    out.append(text(at(0), y - 30, "Not enough", 14.5, INK, 650, "middle"))
    out.append(text(at(0), y - 12, "answers yet", 14.5, INK, 650, "middle"))
    for db in (-20, -10, -3, 0, 3, 10, 20):
        out.append(f'<path d="M{at(db):.1f} {y+34}v9" stroke="{INK}" stroke-width="1.4"/>')
        out.append(text(at(db), y + 61, ("+" if db > 0 else "") + (f"{db} dB" if db else "0"), 14, INK, 500, "middle", MONO))
    out.append(text(at(-10), y + 88, "this outcome is 10 times as", 14.2, SOFT, 400, "middle"))
    out.append(text(at(-10), y + 107, "common on other hosts", 14.2, SOFT, 400, "middle"))
    out.append(text(at(10), y + 88, "this outcome is 10 times as common", 14.2, SOFT, 400, "middle"))
    out.append(text(at(10), y + 107, "on the reference's own service", 14.2, SOFT, 400, "middle"))
    out.append(text(at(-20), y + 88, "one reading", 13.4, SOFT, 400, "middle"))
    out.append(text(at(-20), y + 106, "counts for", 13.4, SOFT, 400, "middle"))
    out.append(text(at(-20), y + 124, "20 dB at most", 13.4, SOFT, 400, "middle"))
    out.append(text(at(20), y + 88, "one reading", 13.4, SOFT, 400, "middle"))
    out.append(text(at(20), y + 106, "counts for", 13.4, SOFT, 400, "middle"))
    out.append(text(at(20), y + 124, "20 dB at most", 13.4, SOFT, 400, "middle"))
    label = ("A reading is weighed in decibans. At minus 3 dB or lower the session differs from the reference, at plus 3 dB or "
             "higher it matches, and in between there are not enough answers yet. One reading counts for 20 dB at most.")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-label="{esc(label)}">'
            f'<title>{esc(label)}</title>{"".join(out)}</svg>\n')


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    (out / "how-it-works.svg").write_text(how_it_works(), encoding="utf-8")
    (out / "decibans.svg").write_text(scale(), encoding="utf-8")
    print("written", [p.name for p in sorted(out.glob("*.svg"))])
