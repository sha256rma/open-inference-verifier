"""The scale as a picture. Where the pointer went between its two lines."""
import re

import pytest

from oiv.studio import chart


def part(trail, line=20.0, outcome=None):
    value = trail[-1] if trail else None
    found = outcome or ("match" if value is not None and value >= line else "differs" if value is not None and value <= -line else "not-enough")
    return {"method": "text-audit", "outcome": found, "value": value, "mark": line, "answers": len(trail), "detail": {"trail": trail}}


def points(path):
    return [(float(x), float(y)) for x, y in re.findall(r"[ML](-?[\d.]+),(-?[\d.]+)", path)]


def test_the_way_starts_on_the_middle_line_and_takes_one_step_for_each_answer():
    view = chart.scale(part([1.0, 2.5, 2.0, 4.0]))
    way = points(view["path"])
    assert len(way) == 5 and way[0] == (view["left"], view["zero"])
    assert [x for x, _ in way] == sorted(x for x, _ in way) and way[1][0] - way[0][0] == pytest.approx(view["step"], abs=0.11)
    assert way[1][1] < view["zero"] and way[3][1] > way[2][1], "up on the page is toward matches"


def test_the_two_lines_lie_as_far_from_the_middle_as_each_other():
    view = chart.scale(part([1.0], line=20.0))
    assert view["upper"] < view["zero"] < view["lower"]
    assert view["zero"] - view["upper"] == pytest.approx(view["lower"] - view["zero"], abs=0.11)
    assert view["names"] == {"upper": "Matches +20", "lower": "Differs \u221220"}
    far = chart.scale(part([1.0], line=37.5))
    assert far["names"] == {"upper": "Matches +37.5", "lower": "Differs \u221237.5"}
    assert (far["upper"], far["lower"]) == (view["upper"], view["lower"]), "the lines stay where they are, however far they are set"


def test_the_pointer_rests_where_the_last_answer_left_it_and_carries_its_number():
    up, down = chart.scale(part([5.0, 12.0, 20.4])), chart.scale(part([-6.0, -12.0, -24.2]))
    assert (up["dot"]["x"], up["dot"]["y"]) == points(up["path"])[-1] and up["dot"]["side"] == "up" and up["label"]["text"] == "+20.4"
    assert (down["dot"]["x"], down["dot"]["y"]) == points(down["path"])[-1] and down["dot"]["side"] == "down"
    assert down["label"]["text"] == "\u221224.2" and down["dot"]["y"] > down["lower"] > up["upper"] > up["dot"]["y"]
    assert chart.scale(part([0.0]))["dot"]["side"] == "none"


def test_nothing_is_drawn_outside_the_picture():
    view = chart.scale(part([-300.0, 900.0, -1e9]))
    for x, y in points(view["path"]):
        assert 0 <= x <= view["width"] and 0 <= y <= view["height"]
    assert 0 <= view["label"]["y"] <= view["height"]


def test_a_reading_of_a_few_answers_does_not_fill_the_picture_with_one_step():
    few, many = chart.scale(part([1.0] * 3)), chart.scale(part([1.0] * 200))
    assert few["step"] == pytest.approx((few["right"] - few["left"]) / chart.LEAST, abs=0.01)
    assert many["step"] == pytest.approx((many["right"] - many["left"]) / 200, abs=0.01)
    assert points(many["path"])[-1][0] == pytest.approx(many["right"], abs=0.11)
    assert few["count"]["text"] == "3 responses" and chart.scale(part([1.0]))["count"]["text"] == "1 response"


def test_a_report_has_room_for_a_wider_picture_with_the_same_lines():
    small, wide = chart.scale(part([5.0, 20.4])), chart.scale(part([5.0, 20.4]), *chart.WIDE)
    assert (wide["width"], wide["height"]) == chart.WIDE and wide["right"] - wide["left"] > small["right"] - small["left"]
    assert wide["names"] == small["names"] and wide["label"]["text"] == small["label"]["text"] and wide["reach"] == small["reach"] == 27.0
    for x, y in points(wide["path"]):
        assert 0 <= x <= wide["width"] and 0 <= y <= wide["height"]


def test_before_the_first_answer_there_are_two_lines_and_no_way():
    view = chart.scale(part([]))
    assert view["path"] == "" and view["dot"] is None and view["label"] is None and view["count"]["text"] == "0 responses"
    assert view["said"] == "OIV has read no response yet. The lines stand at +20 and \u221220 points."


def test_a_finding_that_read_nothing_has_no_picture():
    assert chart.scale({"method": "text-audit", "outcome": "cannot", "value": None, "mark": None, "answers": 0, "detail": {}}) is None
    assert chart.scale({"method": "token-count", "outcome": "same", "value": 0, "mark": 0, "answers": 5, "detail": {"compared": 5}}) is None
    assert chart.scale(None) is None


def test_it_says_in_words_what_it_shows():
    assert chart.scale(part([5.0, 20.4]))["said"] == "The pointer stands at +20.4 points after 2 responses. The lines stand at +20 and \u221220 points."


def test_the_numbers_a_page_gets_are_short():
    view = chart.scale(part([0.123456789 * n for n in range(1, 120)]))
    assert all(len(number.split(".")[-1]) <= 1 for number in re.findall(r"-?\d+\.\d+", view["path"] + view["area"]))
    assert view["trail"] == [round(0.123456789 * n, 2) for n in range(1, 120)]


def test_a_trail_somebody_wrote_by_hand_is_drawn_as_far_as_it_holds_numbers():
    odd = part([1.0, 2.0])
    odd["detail"]["trail"] = [1.0, "two", None, float("nan"), 3.0]
    assert len(points(chart.scale(odd)["path"])) == 2 and chart.scale(odd)["count"]["text"] == "1 response"
    odd["detail"]["trail"] = "none"
    assert chart.scale(odd) is None


def test_the_picture_names_the_unit_it_is_drawn_in():
    part = {"method": "text-audit", "mark": 20.0, "detail": {"trail": [1.0, 2.0]}}
    assert chart.scale(part)["said"].startswith("The pointer stands at +2.0 points after 2 responses.")
    assert chart.scale(part, unit="dB")["said"] == "The pointer stands at +2.0 dB after 2 responses. The lines stand at +20 and \u221220 dB."
