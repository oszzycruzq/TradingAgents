"""Phone notifications: encrypted as the standard says, sent once per watch, never in the watcher's way."""

import json
from types import SimpleNamespace
from unittest import mock

import pytest
import requests
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from fastapi import HTTPException

from webapp import push, server, trading, tradingview, watcher

# The worked example in RFC 8291, section 5.
P256DH = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
AUTH = "BTBZMqHH6r4Tts7J_aSIgg"
SENDER = "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"
SALT = "DGv6ra1nlYgDCS1FRnbzlw"
BODY = ("DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6Tlz"
        "AC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")
PHONE = "https://web.push.apple.com/abc"
ROW = {"result": "logged_only", "ticker": "PFE", "action": "buy", "level": 26.45, "seen_price": 26.46,
       "alert_id": "watch-1"}


@pytest.fixture(autouse=True)
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(trading, "STATE_DIR", tmp_path)
    monkeypatch.setattr(push.time, "sleep", lambda s: None)


@pytest.fixture
def post(monkeypatch):
    fake = mock.Mock(return_value=SimpleNamespace(status_code=201, text=""))
    monkeypatch.setattr(requests, "post", fake)
    return fake


def test_encryption_matches_the_published_example():
    sender = ec.derive_private_key(int.from_bytes(push._unb64(SENDER), "big"), ec.SECP256R1())
    body = push.encrypt(b"When I grow up, I want to be a watermelon", P256DH, AUTH, sender, push._unb64(SALT))
    assert push._b64(body) == BODY


def test_each_message_uses_a_new_key_and_salt():
    assert push.encrypt(b"x", P256DH, AUTH)[:86] != push.encrypt(b"x", P256DH, AUTH)[:86]


def test_authorization_is_signed_for_that_service_only():
    token, key = push._authorization(PHONE).removeprefix("vapid t=").split(", k=")
    head, claims, sig = token.split(".")
    assert key == push.public_key()  # and the key stays the same between calls
    body = json.loads(push._unb64(claims))
    assert body["aud"] == "https://web.push.apple.com"
    assert 0 < body["exp"] - push.time.time() <= 24 * 3600
    raw = push._unb64(sig)
    der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
    public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), push._unb64(key))
    public.verify(der, f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))


def test_key_making_leaves_one_file(tmp_path):
    push.public_key()
    assert [p.name for p in tmp_path.iterdir()] == ["push_key.pem"]


def test_devices_turn_on_and_off():
    push.add(PHONE, P256DH, AUTH)
    push.add(PHONE, P256DH, AUTH)
    push.add("https://fcm.googleapis.com/fcm/send/x", P256DH, AUTH)
    assert [d["endpoint"] for d in push.devices()] == [PHONE, "https://fcm.googleapis.com/fcm/send/x"]
    push.remove(PHONE)
    push.remove("https://web.push.apple.com/never-added")
    assert len(push.devices()) == 1


@pytest.mark.parametrize("endpoint", [
    "http://web.push.apple.com/x", "https://127.0.0.1/x", "https://evil.example/x", "https://evilpush.apple.com/x",
    "https://push.apple.com.evil.example/x", "https://web.push.apple.com:8000/x", "https://a@web.push.apple.com/x",
    "https://web.push.apple.com:bad/x", "", "https://[",
])
def test_only_real_push_services_are_accepted(endpoint):
    with pytest.raises(push.PushError):
        push.add(endpoint, P256DH, AUTH)


@pytest.mark.parametrize("p256dh,auth", [("AAAA", AUTH), ("", AUTH), (P256DH, "AAAA"), (P256DH, "a")])
def test_bad_keys_are_refused(p256dh, auth):
    with pytest.raises(push.PushError):
        push.add(PHONE, p256dh, auth)


def test_device_limit():
    for i in range(push.MAX_DEVICES):
        push.add(f"{PHONE}{i}", P256DH, AUTH)
    with pytest.raises(push.PushError):
        push.add(f"{PHONE}-more", P256DH, AUTH)
    push.add(f"{PHONE}0", P256DH, "A" * 22)  # a known device may still renew its keys


def test_sending(post):
    push.add(PHONE, P256DH, AUTH)
    push._send_all(push.watch_note(ROW))
    assert post.call_count == 1
    assert post.call_args.args == (PHONE,)
    assert post.call_args.kwargs["allow_redirects"] is False
    assert b"PFE" not in post.call_args.kwargs["data"]


def test_expired_device_is_dropped(post):
    push.add(PHONE, P256DH, AUTH)
    post.return_value.status_code = 410
    assert "expired" in push.test(PHONE)
    assert push.devices() == []
    assert "off" in push.test(PHONE)


def test_passing_trouble_is_retried_and_a_refusal_is_not(post, capsys):
    push.add(PHONE, P256DH, AUTH)
    ok = SimpleNamespace(status_code=201, text="")
    post.side_effect = [requests.ConnectionError(), SimpleNamespace(status_code=503, text=""), ok]
    push._send_all({"title": "x"})
    assert (post.call_count, capsys.readouterr().out) == (3, "")
    post.reset_mock()
    post.side_effect = [SimpleNamespace(status_code=403, text="BadJwtToken")]
    push._send_all({"title": "x"})
    assert post.call_count == 1
    assert "BadJwtToken" in capsys.readouterr().out
    assert len(push.devices()) == 1


def test_one_broken_device_does_not_stop_the_others(post):
    push.add(PHONE, P256DH, AUTH)
    push.add(PHONE + "2", P256DH, AUTH)
    post.side_effect = [SimpleNamespace(status_code=400, text=""), SimpleNamespace(status_code=201, text="")]
    push._send_all({"title": "x"})
    assert post.call_count == 2


@pytest.mark.parametrize("extra,says", [
    ({}, "No order placed: ordering is off."),
    ({"result": "submitted", "qty": "7"}, "Paper order sent: buy 7."),
    ({"result": "blocked", "reason": "Daily limit reached"}, "No order placed: Daily limit reached"),
    ({"result": "error", "reason": "Timed out"}, "may not have gone through: Timed out"),
])
def test_wording(extra, says):
    note = push.watch_note({**ROW, **extra})
    assert note["title"] == "PFE hit your buy price of $26.45"
    assert note["body"].startswith("$26.46 at ")
    assert says in note["body"]


def test_a_watch_that_goes_off_notifies_once(tmp_path, monkeypatch):
    monkeypatch.setattr(watcher, "WATCH_LOG", tmp_path / "watches.jsonl")
    monkeypatch.setattr(tradingview, "ALERT_LOG", tmp_path / "alerts.jsonl")
    monkeypatch.setattr(tradingview, "act", lambda *a: ("blocked", {"reason": "Market closed"}))
    told = mock.Mock()
    monkeypatch.setattr(push, "watch_fired", told)
    watcher.Watcher()._fire({"id": "1", "ticker": "PFE", "action": "buy", "price": 26.45}, 26.46)
    assert told.call_count == 1
    assert "Market closed" in push.watch_note(told.call_args.args[0])["body"]


def test_web_api(post):
    sub = server.PushSubscription(endpoint=PHONE, keys={"p256dh": P256DH, "auth": AUTH})
    assert len(push._unb64(server.push_key()["key"])) == 65
    server.push_on(sub)
    assert server.push_test(sub) == {"sent": True}
    server.push_off(sub)
    with pytest.raises(HTTPException) as err:
        server.push_test(sub)
    assert err.value.status_code == 502
    with pytest.raises(HTTPException) as err:
        server.push_on(server.PushSubscription(endpoint="https://evil.example", keys={"p256dh": P256DH, "auth": AUTH}))
    assert err.value.status_code == 400
