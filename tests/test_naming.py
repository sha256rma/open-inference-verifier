from oiv.naming import Display, Masker, host_label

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


def test_masker_gives_stable_letters_in_sorted_order():
    masker = Masker(["Beta via Hub", "Alpha via Hub", "Beta via Hub"])
    assert masker.label("Alpha via Hub") == "Host A"
    assert masker.label("Beta via Hub") == "Host B"


def test_masker_counts_past_z():
    masker = Masker([f"h{i:02d}" for i in range(28)])
    assert masker.label("h26") == "Host AA"
    assert masker.label("h27") == "Host AB"


def test_masker_hides_identifiers_inside_text():
    masker = Masker(["Alpha via Hub"], identifiers={"Alpha via Hub": ["hub:Alpha", "node-a.example", "wl_node-a_alpha"]})
    shown = masker.scrub("sent to https://node-a.example as hub:Alpha (wl_node-a_alpha)")
    assert shown == "sent to https://[hidden] as [hidden] ([hidden])"


def test_scrub_hides_the_host_of_any_address():
    masker = Masker(["Alpha via Hub"])
    assert masker.scrub('{"base_url": "https://node-a.example/v1", "note": "see http://10.0.0.7:8080/x"}') == (
        '{"base_url": "https://[hidden]/v1", "note": "see http://[hidden]/x"}')


def test_scrub_hides_longer_identifiers_first():
    masker = Masker(["Alpha via Hub"], {"s": ["node-a", "wl_node-a_alpha"]})
    assert masker.scrub("file wl_node-a_alpha on node-a") == "file [hidden] on [hidden]"


class _S:
    def __init__(self, id, provider, route, started, via=None):
        self.id, self.provider, self.route, self.started, self.via = id, provider, route, started, via


def test_titles_add_the_day_and_route_number_only_where_a_host_repeats():
    from oiv.naming import titles
    day = 86400.0
    sessions = [
        _S("a", "hub:Alpha", "wl_n1_alpha", 20 * day), _S("b", "hub:Alpha", "wl_n2_alpha", 20 * day),
        _S("c", "hub:Alpha", "wl_n1_alpha", 21 * day), _S("d", "hub:Beta", "fp8_beta", 20 * day),
        _S("e", None, "odd", None),
    ]
    from datetime import timezone
    named = titles(sessions, Display(routers={"hub": "Hub"}, hosts={}, providers={}), tz=timezone.utc)
    assert named["d"] == ("Beta via Hub", "")
    assert named["a"] == ("Alpha via Hub", "21 January 1970, route 1 of 2")
    assert named["b"] == ("Alpha via Hub", "21 January 1970, route 2 of 2")
    assert named["c"] == ("Alpha via Hub", "22 January 1970, route 1 of 2")
    assert named["e"] == ("Unknown host", "")


def test_titles_add_the_time_when_day_and_route_still_repeat():
    from datetime import timezone
    from oiv.naming import titles
    day = 86400.0
    sessions = [_S("a", "generic:api.maker.example", "maker", 20 * day), _S("b", "generic:api.maker.example", "maker", 20 * day + 6 * 3600)]
    named = titles(sessions, Display(routers={}, hosts={"api.maker.example": "Maker API"}, providers={}), tz=timezone.utc)
    assert named == {"a": ("Maker API", "21 January 1970, 00:00"), "b": ("Maker API", "21 January 1970, 06:00")}


def test_scrub_hides_an_identifier_in_any_case():
    masker = Masker(["Alpha via Hub"], {"s": ["Alpha"]})
    assert masker.scrub("accounts/alpha/models/x and ALPHA") == "accounts/[hidden]/models/x and [hidden]"
