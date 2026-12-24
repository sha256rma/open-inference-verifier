from datetime import timezone

from oiv.naming import Display, host_label, titles

DISPLAY = Display(
    routers={"hub": "Hub"},
    hosts={"api.maker.example": "Maker API", "localhost": "Self-hosted"},
    providers={"quick": "Quick Inference"},
)


def test_router_prefix_becomes_provider_via_router():
    assert host_label("hub:Alpha", None, DISPLAY) == "Alpha via Hub"


def test_generic_host_uses_its_display_name():
    assert host_label("generic:api.maker.example", None, DISPLAY) == "Maker API"


def test_unknown_generic_host_shows_the_host():
    assert host_label("generic:other.example", None, DISPLAY) == "other.example"


def test_plain_provider_uses_the_provider_map_then_itself():
    assert host_label("quick", None, DISPLAY) == "Quick Inference"
    assert host_label("slow", None, DISPLAY) == "slow"


def test_a_source_level_router_applies_to_bare_providers():
    assert host_label("Gamma", "hub", DISPLAY) == "Gamma via Hub"


def test_missing_provider_reads_as_unknown_host():
    assert host_label(None, None, DISPLAY) == "Unknown host"


class _S:
    def __init__(self, id, provider, route, started, via=None):
        self.id, self.provider, self.route, self.started, self.via = id, provider, route, started, via


def test_titles_give_the_day_always_and_the_route_number_where_a_host_was_reached_over_several():
    day = 86400.0
    sessions = [
        _S("a", "hub:Alpha", "wl_n1_alpha", 20 * day), _S("b", "hub:Alpha", "wl_n2_alpha", 20 * day),
        _S("c", "hub:Alpha", "wl_n1_alpha", 21 * day), _S("d", "hub:Beta", "fp8_beta", 20 * day),
        _S("e", None, "odd", None),
    ]
    named = titles(sessions, Display(routers={"hub": "Hub"}, hosts={}, providers={}), tz=timezone.utc)
    assert named["d"] == ("Beta via Hub", "21 January 1970")
    assert named["a"] == ("Alpha via Hub", "21 January 1970, route 1 of 2")
    assert named["b"] == ("Alpha via Hub", "21 January 1970, route 2 of 2")
    assert named["c"] == ("Alpha via Hub", "22 January 1970, route 1 of 2")
    assert named["e"] == ("Unknown host", "")


def test_titles_add_the_time_when_day_and_route_still_repeat():
    day = 86400.0
    sessions = [_S("a", "generic:api.maker.example", "maker", 20 * day), _S("b", "generic:api.maker.example", "maker", 20 * day + 6 * 3600)]
    named = titles(sessions, Display(routers={}, hosts={"api.maker.example": "Maker API"}, providers={}), tz=timezone.utc)
    assert named == {"a": ("Maker API", "21 January 1970, 00:00"), "b": ("Maker API", "21 January 1970, 06:00")}


def test_a_router_this_program_knows_is_written_the_way_it_writes_itself():
    assert host_label("Alpha", "openrouter", Display()) == "Alpha via OpenRouter"
    assert Display(routers={"openrouter": "My router"}).router("openrouter") == "My router" and Display().router("hub") == "hub"
