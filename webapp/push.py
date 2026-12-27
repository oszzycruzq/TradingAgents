"""Phone notifications for price watches, using standard web push (RFC 8291 encryption, RFC 8292 keys).

The phone's browser gives us an address at Apple, Google, Mozilla or Microsoft plus a key. Each
notification is encrypted for that phone, so the company passing it on can't read it. The web UI
turns devices on and off; the listener (python -m webapp.tradingview) sends when a watch goes off.
"""

import base64
import contextlib
import json
import os
import threading
import time
from datetime import datetime
from urllib.parse import urlsplit

import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from . import trading

# We post to the address a browser hands us, so only accept the real push services.
SERVICES = ("push.apple.com", "fcm.googleapis.com", "push.services.mozilla.com", "notify.windows.com")
CONTACT = "mailto:tradingagents@example.com"  # push services require one; deliberately not the user's
MAX_DEVICES = 10
KEEP_SEC = 12 * 3600  # how long the push service holds a message for a phone that is off
RETRY_SEC = (2, 10)
TIMEOUT = 10


class PushError(ValueError):
    pass


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _point(key) -> bytes:
    return key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


# ---------- this app's key ----------

def _app_key():
    """Made once. Devices are tied to it, so losing the file means turning notifications on again."""
    path = trading.STATE_DIR / "push_key.pem"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        pem = ec.generate_private_key(ec.SECP256R1()).private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        draft = path.with_name(f"push_key.{os.getpid()}.{threading.get_ident()}.tmp")
        draft.write_bytes(pem)
        try:
            draft.rename(path) if os.name == "nt" else os.link(draft, path)  # neither replaces a key made meanwhile
        except FileExistsError:
            pass
        finally:
            draft.unlink(missing_ok=True)
    return serialization.load_pem_private_key(path.read_bytes(), password=None)


def public_key() -> str:
    return _b64(_point(_app_key()))


def _authorization(endpoint: str) -> str:
    url = urlsplit(endpoint)
    claims = {"aud": f"{url.scheme}://{url.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": CONTACT}
    token = ".".join(_b64(json.dumps(part, separators=(",", ":")).encode())
                     for part in ({"typ": "JWT", "alg": "ES256"}, claims))
    key = _app_key()
    r, s = decode_dss_signature(key.sign(token.encode(), ec.ECDSA(hashes.SHA256())))
    return f"vapid t={token}.{_b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={_b64(_point(key))}"


# ---------- devices ----------

def _log(entry: dict):
    path = trading.STATE_DIR / "push_devices.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": datetime.now().isoformat(timespec="seconds"), **entry}) + "\n")


def devices() -> list[dict]:
    """Devices with notifications on. Whole lines are only ever added, as with price watches, so the
    web UI and the listener can both write to the file."""
    path, rows = trading.STATE_DIR / "push_devices.jsonl", {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            with contextlib.suppress(ValueError, KeyError):
                e = json.loads(line)
                if e["event"] == "add":
                    rows[e["endpoint"]] = {k: e[k] for k in ("endpoint", "p256dh", "auth")}
                elif e["event"] == "remove":
                    rows.pop(e["endpoint"], None)
    return list(rows.values())


def add(endpoint: str, p256dh: str, auth: str):
    try:
        url = urlsplit(endpoint)
        host, port = url.hostname or "", url.port
    except ValueError:
        host, port, url = "", None, urlsplit("")
    if url.scheme != "https" or port or url.username is not None \
            or not any(host == s or host.endswith("." + s) for s in SERVICES):
        raise PushError("This browser's notification service isn't supported")
    try:
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), _unb64(p256dh))
        if len(_unb64(auth)) != 16:
            raise ValueError
    except ValueError:
        raise PushError("The browser sent an unusable notification key") from None
    device = {"endpoint": endpoint, "p256dh": p256dh, "auth": auth}
    current = devices()
    if device in current:
        return
    if len(current) >= MAX_DEVICES and all(d["endpoint"] != endpoint for d in current):
        raise PushError(f"At most {MAX_DEVICES} devices. Turn notifications off on one first.")
    _log({"event": "add", **device})


def remove(endpoint: str):
    if any(d["endpoint"] == endpoint for d in devices()):
        _log({"event": "remove", "endpoint": endpoint})


# ---------- sending ----------

def encrypt(message: bytes, p256dh: str, auth: str, sender=None, salt: bytes | None = None) -> bytes:
    """RFC 8291: only the browser holding the matching private key can read the result."""
    sender = sender or ec.generate_private_key(ec.SECP256R1())
    salt = salt or os.urandom(16)
    theirs, ours = _unb64(p256dh), _point(sender)
    shared = sender.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), theirs))

    def derive(secret, salt, info, length):
        return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(secret)

    secret = derive(shared, _unb64(auth), b"WebPush: info\0" + theirs + ours, 32)
    key = derive(secret, salt, b"Content-Encoding: aes128gcm\0", 16)
    nonce = derive(secret, salt, b"Content-Encoding: nonce\0", 12)
    header = salt + (4096).to_bytes(4, "big") + bytes([len(ours)]) + ours
    return header + AESGCM(key).encrypt(nonce, message + b"\x02", None)


def _send(device: dict, note: dict, waits=()) -> str | None:
    """Send to one device. Returns None when the push service took it, else what went wrong."""
    for wait in (*waits, None):
        try:
            res = requests.post(
                device["endpoint"], data=encrypt(json.dumps(note).encode(), device["p256dh"], device["auth"]),
                headers={"Authorization": _authorization(device["endpoint"]), "Content-Encoding": "aes128gcm",
                         "Content-Type": "application/octet-stream", "TTL": str(KEEP_SEC), "Urgency": "high"},
                timeout=TIMEOUT, allow_redirects=False)
        except requests.RequestException as exc:
            error = f"Couldn't reach the notification service ({type(exc).__name__})"
        else:
            if 200 <= res.status_code < 300:
                return None
            if res.status_code in (404, 410):
                remove(device["endpoint"])
                return "This device's notifications have expired. Turn them on again."
            error = f"The notification service refused it ({res.status_code}: {res.text[:120]})"
            if res.status_code != 429 and res.status_code < 500:
                return error
        if wait is not None:
            time.sleep(wait)
    return error


def test(endpoint: str) -> str | None:
    device = next((d for d in devices() if d["endpoint"] == endpoint), None)
    if not device:
        return "Notifications are off for this device. Turn them on again."
    return _send(device, {"title": "Notifications work", "body": "You'll hear from here when a price watch goes off.",
                          "tag": "test"})


def watch_note(row: dict) -> dict:
    """What the phone shows for a watch that went off. It can appear on a locked screen."""
    result, reason = row["result"], row.get("reason") or "unknown reason"
    outcome = {
        "submitted": f"Paper order sent: {row['action']} {row.get('qty')}.",
        "logged_only": "No order placed: ordering is off.",
        "blocked": f"No order placed: {reason}",
    }.get(result, f"The {row['action']} order may not have gone through: {reason}")
    at = datetime.now().strftime("%I:%M %p").lstrip("0")
    return {"title": f"{row['ticker']} hit your {row['action']} price of ${row['level']:,.2f}",
            "body": f"${row['seen_price']:,.2f} at {at}. {outcome}"[:500], "tag": row["alert_id"]}


def _send_all(note: dict):
    try:
        for i, device in enumerate(devices(), 1):
            if error := _send(device, note, RETRY_SEC):
                print(f"  phone notification to device {i} failed: {error}", flush=True)
    except Exception as exc:
        print(f"  phone notification failed: {exc or type(exc).__name__}", flush=True)


def watch_fired(row: dict):
    """Tell every device, in the background: a slow phone network must not hold up price checks."""
    threading.Thread(target=_send_all, args=(watch_note(row),), daemon=True).start()
