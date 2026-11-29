"""0.43.2 (owner): ShopDeck greys out Save in Edit Logistics while Street/Area/Colony/Locality has under 20
characters. The label stops at once in state "address" with a suggestion (the street plus town/state, then pincode);
a person confirms it (Use this), the job starts again and the helper types exactly that text before Save."""
from snapstl import labels

from .test_0362 import _order, _pdf, lb  # noqa: F401  (lb is a fixture)
from .test_033 import job_of, nxt, seen, setup, step  # noqa: F401  (setup: fixture)
from .test_flow import client, wait_for  # noqa: F401  (client is a fixture)

FIELDS = [
    {"label": "House No/Building Name", "value": "Bethestha hospital 138/11 anna street", "error": ""},
    {"label": "Street/Area/Colony/Locality", "value": "Thiruvallur", "error": "At least 20 characters required"},
    {"label": "Landmark", "value": "", "error": ""},
    {"label": "Pincode", "value": "602024", "error": ""},
    {"label": "Town/City, State", "value": "Tiruvallur, Tamil Nadu", "error": ""},
    {"label": "Alternate Phone Number", "value": "", "error": ""},
]


def _to_saving(c, oid):
    j = _order(c, oid)
    g = dict(ids=[oid], skus=["Magicians_35"])
    assert seen(c, j["id"], **g, awb="80204499001", partner="DELHIVERY SURFACE") == {"do": "logistic"}
    assert step(c, j["id"], "saving", courier="BLUEDART_AIR", offered=["BLUEDART_AIR"]) == {"do": "go"}
    return j, g


def test_the_suggestion_only_adds_words_already_in_the_address():
    assert labels.street_suggestion(FIELDS, 20) == "Thiruvallur, Tiruvallur, Tamil Nadu"
    short = [{"label": "Street/Area", "value": "MG Rd", "error": ""}, {"label": "Town/City, State", "value": "Ooty, TN"},
             {"label": "Pincode", "value": "643001"}]
    assert labels.street_suggestion([{**f, "error": f.get("error", "")} for f in short], 20) == "MG Rd, Ooty, TN, 643001"


def test_a_short_street_stops_at_once_then_use_this_types_it_and_the_label_is_printed(client, lb):  # noqa: F811
    j, g = _to_saving(client, "AZ1")
    a = step(client, j["id"], "address", fields=FIELDS, save_disabled=True)
    assert a["do"] == "stop"
    jb = job_of(client, "AZ1")
    assert jb["state"] == "address" and jb["address"]["need"] == 20
    assert jb["address"]["suggestion"] == "Thiruvallur, Tiruvallur, Tamil Nadu"
    assert nxt(client)["job"] is None  # waits for a person; doesn't hold up other labels
    r = client.post(f"/api/labels/{j['id']}/address", json={"street": "Thiruvallur TN"})
    assert r.status_code == 409 and "At least 20" in r.json()["detail"]
    r = client.post(f"/api/labels/{j['id']}/address", json={"street": "Some other place entirely, Chennai"})
    assert r.status_code == 409 and "only add words" in r.json()["detail"]
    r = client.post(f"/api/labels/{j['id']}/address", json={"street": " Thiruvallur,  Tiruvallur, Tamil Nadu ",
                                                            "staff": "Asha"})
    assert r.status_code == 200, r.text
    job = nxt(client)["job"]
    assert job["step"] == "find" and job["street_fix"] == "Thiruvallur, Tiruvallur, Tamil Nadu"
    assert seen(client, j["id"], **g, awb="80204499001", partner="DELHIVERY SURFACE") == {"do": "logistic"}
    assert step(client, j["id"], "saving", courier="BLUEDART_AIR", offered=["BLUEDART_AIR"]) == {"do": "go"}
    assert step(client, j["id"], "filled", street="Thiruvallur, Tiruvallur, Tamil Nadu") == {"do": "go"}
    assert step(client, j["id"], "saved", awb="80204499002", courier="BLUEDART AIR")["do"] == "wait"
    assert seen(client, j["id"], **g, awb="80204499002", partner="BLUEDART AIR") == {"do": "label"}
    step(client, j["id"], "pressing")
    _pdf(lb, "AZ1", "80204499002", "Riya")
    step(client, j["id"], "pressed")
    wait_for(lambda: (job_of(client, "AZ1") or {}).get("state") == "done")


def test_the_box_must_read_exactly_what_was_confirmed(client, lb):  # noqa: F811
    j, _ = _to_saving(client, "AZ2")
    step(client, j["id"], "address", fields=FIELDS, save_disabled=True)
    client.post(f"/api/labels/{j['id']}/address", json={"street": "Thiruvallur, Tiruvallur, Tamil Nadu"})
    assert nxt(client)["job"]["street_fix"]
    g = dict(ids=["AZ2"], skus=["Magicians_35"])
    seen(client, j["id"], **g, awb="80204499011", partner="DELHIVERY SURFACE")
    step(client, j["id"], "saving", courier="BLUEDART_AIR", offered=["BLUEDART_AIR"])
    a = step(client, j["id"], "filled", street="Thiruvallur, Tiruvallur")
    assert a["do"] == "stop" and "not the confirmed" in a["error"]


def test_still_refused_after_the_fix_stops_for_a_person(client, lb):  # noqa: F811
    j, g = _to_saving(client, "AZ3")
    step(client, j["id"], "address", fields=FIELDS, save_disabled=True)
    client.post(f"/api/labels/{j['id']}/address", json={"street": "Thiruvallur, Tiruvallur, Tamil Nadu"})
    assert nxt(client)["job"]["street_fix"]
    seen(client, j["id"], **g, awb="80204499021", partner="DELHIVERY SURFACE")
    step(client, j["id"], "saving", courier="BLUEDART_AIR", offered=["BLUEDART_AIR"])
    step(client, j["id"], "filled", street="Thiruvallur, Tiruvallur, Tamil Nadu")
    a = step(client, j["id"], "address", fields=FIELDS, save_disabled=True)
    assert a["do"] == "stop" and "still won't save" in a["error"]
    assert job_of(client, "AZ3")["state"] == "failed"


def test_other_address_errors_and_a_silent_grey_save_stop_with_the_reason(client, lb):  # noqa: F811
    j, _ = _to_saving(client, "AZ4")
    bad = [dict(f) for f in FIELDS]
    bad[3]["error"] = "Enter a valid pincode"
    bad[1]["error"] = ""
    a = step(client, j["id"], "address", fields=bad, save_disabled=True)
    assert a["do"] == "stop" and "Pincode: Enter a valid pincode" in a["error"]
    assert job_of(client, "AZ4")["state"] == "failed"
    j, _ = _to_saving(client, "AZ5")
    a = step(client, j["id"], "address", fields=[dict(f, error="") for f in FIELDS], save_disabled=True)
    assert a["do"] == "stop" and "greyed out" in a["error"]


def test_the_same_check_in_pack(client, lb):  # noqa: F811
    j = _order(client, "AZ6", "PACK")
    seen(client, j["id"], where="pack", ids=["AZ6"], skus=["Magicians_35"], awb="347911102399001", partner="XPRESSBEES")
    assert step(client, j["id"], "pack_offered", offered=["BLUEDART_AIR"])["do"] == "change"
    assert step(client, j["id"], "address", fields=FIELDS, save_disabled=True)["do"] == "stop"
    assert job_of(client, "AZ6")["state"] == "address"


def test_filled_without_a_confirmed_address_stops(client, lb):  # noqa: F811
    j, _ = _to_saving(client, "AZ7")
    a = step(client, j["id"], "filled", street="anything")
    assert a["do"] == "stop" and "without a confirmed address" in a["error"]


def test_the_helper_reads_the_address_boxes_before_save():
    js = open("helper/shopdeck.js", encoding="utf-8").read()
    assert "addressStop" in js and "fillStreet" in js and '"address"' in js and '"filled"' in js
    i = js.index("async function logistic(")
    body = js[i:js.index("async function pressLabel(")]
    assert body.index("addressStop") < body.index("save.click()")


# ---- a courier that refuses the change (ClickPost "unprocessable", or no new AWB) ----
OFFERED = ["XPRESSBEES", "BLUEDART_SURFACE", "BLUEDART_AIR"]
CLICKPOST = ("Error From ClickPost while reassigning logistic partner: Error: Courier partner response is "
             "unprocessable Reference Number: NS0TEST")


def _print_to_saving(c, oid, awb, courier="BLUEDART_AIR"):
    j = _order(c, oid)
    g = dict(ids=[oid], skus=["Magicians_35"])
    assert seen(c, j["id"], **g, awb=awb, partner="XPRESSBEES SURFACE") == {"do": "logistic"}
    assert step(c, j["id"], "saving", courier=courier, offered=OFFERED) == {"do": "go"}
    return j, g


def test_a_refused_courier_moves_on_to_the_next_in_settings_order(client, lb):  # noqa: F811
    j, g = _print_to_saving(client, "AZ8", "153799464755001")
    assert step(client, j["id"], "refused", courier="BLUEDART_AIR", message=CLICKPOST) == {"do": "find"}
    job = nxt(client)["job"]
    assert job["step"] == "find" and job["refused"] == ["BLUEDART_AIR"] and "BLUEDART_AIR" not in job["couriers"]
    assert seen(client, j["id"], **g, awb="153799464755001", partner="XPRESSBEES SURFACE") == {"do": "logistic"}
    a = step(client, j["id"], "saving", courier="BLUEDART_AIR", offered=OFFERED)
    assert a["do"] == "stop" and "already refused" in a["error"]


def test_the_next_courier_then_gets_the_label(client, lb):  # noqa: F811
    j, g = _print_to_saving(client, "AZ9", "153799464755002")
    step(client, j["id"], "refused", courier="BLUEDART_AIR", message=CLICKPOST)
    nxt(client)
    seen(client, j["id"], **g, awb="153799464755002", partner="XPRESSBEES SURFACE")
    a = step(client, j["id"], "saving", courier="XPRESSBEES", offered=OFFERED)  # Bluedart Surface comes first
    assert a["do"] == "stop" and "BLUEDART_SURFACE comes first" in a["error"]


def test_the_next_courier_saves_and_prints(client, lb):  # noqa: F811
    j, g = _print_to_saving(client, "AY1", "153799464755003")
    step(client, j["id"], "refused", courier="BLUEDART_AIR", message=CLICKPOST)
    nxt(client)
    seen(client, j["id"], **g, awb="153799464755003", partner="XPRESSBEES SURFACE")
    assert step(client, j["id"], "saving", courier="BLUEDART_SURFACE", offered=OFFERED) == {"do": "go"}
    assert step(client, j["id"], "saved", awb="80204488001", courier="BLUEDART SURFACE")["do"] == "wait"
    assert seen(client, j["id"], **g, awb="80204488001", partner="BLUEDART SURFACE") == {"do": "label"}
    step(client, j["id"], "pressing")
    _pdf(lb, "AY1", "80204488001", "Riya")
    step(client, j["id"], "pressed")
    wait_for(lambda: (job_of(client, "AY1") or {}).get("state") == "done")


def test_every_courier_refused_stops_for_a_person(client, lb):  # noqa: F811
    from snapstl import server
    from snapstl.settings import save_settings

    old = list(server.SETTINGS.labels.couriers)
    server.SETTINGS.labels.couriers = ["BLUEDART_AIR", "BLUEDART_SURFACE"]
    save_settings(server.SETTINGS)
    try:
        j, g = _print_to_saving(client, "AY2", "153799464755004")
        step(client, j["id"], "refused", courier="BLUEDART_AIR", message=CLICKPOST)
        nxt(client)
        seen(client, j["id"], **g, awb="153799464755004", partner="XPRESSBEES SURFACE")
        step(client, j["id"], "saving", courier="BLUEDART_SURFACE", offered=OFFERED)
        a = step(client, j["id"], "refused", courier="BLUEDART_SURFACE", message=CLICKPOST)
        assert a["do"] == "stop" and "Every courier in Settings refused" in a["error"]
        assert job_of(client, "AY2")["state"] == "failed"
    finally:
        server.SETTINGS.labels.couriers = old
        save_settings(server.SETTINGS)


def test_no_new_awb_looks_again_a_late_awb_is_used(client, lb):  # noqa: F811
    j, g = _print_to_saving(client, "AY3", "153799464755005")
    assert step(client, j["id"], "no_awb", courier="BLUEDART_AIR") == {"do": "find"}
    assert nxt(client)["job"]["step"] == "recheck"
    assert seen(client, j["id"], **g, awb="80204488002", partner="BLUEDART AIR")["do"] == "wait"  # it went through
    assert job_of(client, "AY3")["awb"] == "80204488002"


def test_no_new_awb_and_unchanged_counts_as_refused(client, lb):  # noqa: F811
    j, g = _print_to_saving(client, "AY4", "153799464755006")
    step(client, j["id"], "no_awb", courier="BLUEDART_AIR")
    nxt(client)
    assert seen(client, j["id"], **g, awb="153799464755006", partner="XPRESSBEES SURFACE") == {"do": "find"}
    job = nxt(client)["job"]
    assert job["step"] == "find" and job["refused"] == ["BLUEDART_AIR"]


def test_refused_in_pack_keeps_the_courier_it_has(client, lb):  # noqa: F811
    j = _order(client, "AY5", "PACK")
    g = dict(ids=["AY5"], skus=["Magicians_35"])
    seen(client, j["id"], where="pack", **g, awb="347911102399101", partner="XPRESSBEES")
    assert step(client, j["id"], "pack_offered", offered=["BLUEDART_AIR", "XPRESSBEES"])["do"] == "change"
    assert step(client, j["id"], "refused", courier="BLUEDART_AIR", message=CLICKPOST) == {"do": "find"}
    assert nxt(client)["job"]["step"] == "packlogistic"
    assert seen(client, j["id"], where="pack", **g, awb="347911102399101", partner="XPRESSBEES") == {"do": "packlogistic"}
    assert step(client, j["id"], "pack_offered", offered=["BLUEDART_AIR", "XPRESSBEES"]) == {"do": "keep"}


def test_the_helper_reads_the_clickpost_box():
    js = open("helper/shopdeck.js", encoding="utf-8").read()
    assert "ClickPost" in js and 'step: out ? "refused" : "no_awb"' in js
