import pytest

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


def test_masker_gives_each_name_one_letter_and_uses_the_first_letters():
    masker = Masker(["Beta via Hub", "Alpha via Hub", "Beta via Hub"])
    assert sorted([masker.label("Alpha via Hub"), masker.label("Beta via Hub")]) == ["Host A", "Host B"]
    assert masker.label("Never seen") == "Host"


def test_masker_deals_letters_in_an_order_that_cannot_be_read_back_from_the_names():
    names = [f"h{i:02d}" for i in range(8)]
    dealt = set()
    for _ in range(20):
        masker = Masker(names)
        dealt.add(tuple(masker.label(name) for name in names))
    assert len(dealt) > 1
    assert all(sorted(letters) == [f"Host {letter}" for letter in "ABCDEFGH"] for letters in dealt)


def test_masker_keeps_the_letters_given_before_and_deals_new_names_the_next_free_ones():
    before = Masker(["Alpha via Hub", "Beta via Hub", "Gamma via Hub"])
    later = Masker(["Aardvark via Hub", "Gamma via Hub", "Alpha via Hub", "Zeta via Hub", "Beta via Hub"], given=before.letters)
    for name in ("Alpha via Hub", "Beta via Hub", "Gamma via Hub"):
        assert later.label(name) == before.label(name), name
    assert sorted([later.label("Aardvark via Hub"), later.label("Zeta via Hub")]) == ["Host D", "Host E"]
    assert set(later.letters) == set(before.letters) | {"Aardvark via Hub", "Zeta via Hub"}
    assert sorted(later.letters.values()) == [0, 1, 2, 3, 4]


def test_masker_keeps_the_letter_of_a_name_that_is_away_and_fills_the_gaps():
    masker = Masker(["new one", "new two"], given={"away": 0, "stays": 2})
    assert sorted([masker.label("new one"), masker.label("new two")]) == ["Host B", "Host D"]
    assert masker.letters["away"] == 0 and Masker(["away"], given=masker.letters).label("away") == "Host A"


def test_masker_deals_again_what_was_kept_wrongly():
    masker = Masker(["one", "two", "three"], given={"one": "zero", "two": 0, "three": 0, "four": -1, "five": True})
    assert masker.label("two") == "Host A"
    assert sorted([masker.label("one"), masker.label("three")]) == ["Host B", "Host C"]
    assert set(masker.letters) == {"one", "two", "three"}


def test_masker_counts_past_z():
    names = [f"h{i:02d}" for i in range(28)]
    masker = Masker(names)
    assert {masker.label(name) for name in names} == {f"Host {letter}" for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"} | {"Host AA", "Host AB"}
    assert Masker(["late"], given=masker.letters).label("late") == "Host AC"


class Kept:
    """The two calls a store answers, over a dict."""

    def __init__(self):
        self.rows, self.puts = {}, 0

    def get(self, kind, key, fingerprint):
        return self.rows.get((kind, key, fingerprint))

    def put(self, kind, key, fingerprint, value):
        self.rows[(kind, key, fingerprint)], self.puts = value, self.puts + 1


def test_a_kept_masker_remembers_its_letters_in_the_store_under_a_kind_of_its_own():
    store = Kept()
    first = Masker.kept(store, ["Alpha via Hub", "Beta via Hub"])
    assert list(store.rows) == [("letters", "hosts", "1")] and store.rows[("letters", "hosts", "1")] == first.letters
    again = Masker.kept(store, ["Beta via Hub", "Alpha via Hub"], {"s": ["node-a"]})
    assert again.letters == first.letters and store.puts == 1 and again.scrub("on node-a") == "on [hidden]"
    more = Masker.kept(store, ["Aardvark via Hub", "Alpha via Hub"])
    assert more.label("Aardvark via Hub") == "Host C" and more.label("Alpha via Hub") == first.label("Alpha via Hub")
    assert store.puts == 2 and store.rows[("letters", "hosts", "1")] == more.letters


def test_masker_hides_identifiers_inside_text():
    masker = Masker(["Alpha via Hub"], identifiers={"Alpha via Hub": ["hub:Alpha", "node-a.example", "wl_node-a_alpha"]})
    shown = masker.scrub("sent to https://node-a.example as hub:Alpha (wl_node-a_alpha)")
    assert shown == "sent to https://[hidden] as [hidden] ([hidden])"


def test_scrub_hides_any_address_from_its_host_to_its_end():
    """The path of an address can name its host as surely as the host does, since services lay their paths out their own way."""
    masker = Masker(["Alpha via Hub"])
    assert masker.scrub('{"base_url": "https://node-a.example/inference/v1", "note": "see http://10.0.0.7:8080/x?key=1#top"}') == (
        '{"base_url": "https://[hidden]", "note": "see http://[hidden]"}')
    assert masker.scrub("upstream https://hub.example/api/v1 answered 502") == "upstream https://[hidden] answered 502"
    assert masker.scrub("<a href=https://hub.example/a/b>link</a>") == "<a href=https://[hidden]>link</a>"


def test_scrub_hides_an_address_after_any_scheme():
    masker = Masker(["Alpha via Hub"])
    assert masker.scrub("wss://relay.node.example/socket then grpc://10.0.0.7:50051 and ftp://user@files.node.example/x") == (
        "wss://[hidden] then grpc://[hidden] and ftp://[hidden]")
    assert masker.scrub("no address: a ratio of 3:4, a path /usr/lib and file:///usr/lib") == (
        "no address: a ratio of 3:4, a path /usr/lib and file:///usr/lib")


def test_scrub_hides_the_host_of_an_address_that_json_wrote_with_escapes():
    masker = Masker(["Alpha via Hub"])
    assert masker.scrub('{"url": "https:\\/\\/node-a.example\\/v1"}') == '{"url": "https:\\/\\/[hidden]"}'
    assert masker.scrub('{"data": "{\\"url\\": \\"https://node-a.example/a/b\\"}"}') == '{"data": "{\\"url\\": \\"https://[hidden]\\"}"}'
    assert masker.scrub('{"data": "{\\"url\\": \\"https://node-a.example\\"}"}') == '{"data": "{\\"url\\": \\"https://[hidden]\\"}"}'


def test_scrub_leaves_text_scrubbed_once_as_it_is():
    masker = Masker(["Alpha via Hub"], {"s": ["node.example"]})
    once = masker.scrub("host='node.example' at wss://relay.node.example/x and https:\\/\\/node.example\\/v1")
    assert once == "host='[hidden]' at wss://[hidden] and https:\\/\\/[hidden]" and masker.scrub(once) == once


ADDRESSES = [
    ("https://node.example", "node.example"), ("https://hub.example/api/v1", "hub.example"),
    ("http://user:word@10.0.0.7:8080/x?y=1", "10.0.0.7"), ("node.example:8080", "node.example"),
    ("node.example/v1", "node.example"), ("wss://relay.node.example", "relay.node.example"),
    ("//node.example/x", "node.example"), ("http://[fe80::1]:8080/x", "fe80::1"), ("https://Node.Example:443", "Node.Example"),
    ("node-a", "node-a"), ("", ""), ("not set", ""), ("https://", ""), (None, ""), (True, ""), (8080, ""),
]


@pytest.mark.parametrize("address, host", ADDRESSES)
def test_host_reads_the_host_name_out_of_an_address(address, host):
    assert Masker.host(address) == host


def test_a_column_that_names_a_host_is_hidden_whole_and_any_other_is_scrubbed():
    masker = Masker(["Alpha via Hub"], {"s": ["node-a.example"]})
    for name, value in [("base_url", "https://node-b.example/v1"), ("final_base_url", "node-b.example:8080"),
                        ("model_path", "wl:node-b:beta"), ("provider", "hub:Beta")]:
        assert masker.column(name, value) == "[hidden]", name
        assert masker.column(name, "") == "", name
    assert masker.column("error_message", "node-a.example said no") == "[hidden] said no"
    assert masker.column("model_id", "model-x") == "model-x" and masker.column("http_status", "502") == "502"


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
