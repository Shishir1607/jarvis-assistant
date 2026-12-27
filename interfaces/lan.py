# interfaces/lan.py — the phone finds and reaches the laptop on any shared Wi-Fi.
#
#
# How the phone finds the laptop with no fixed address:
#   - it broadcasts "JARVIS?" on UDP port 47801; this module answers, and
#   - this module also announces itself every few seconds on every network the
#     laptop is on (a hotspot's subnet included), in case broadcasts one way are
#     filtered.
# The answer carries the HTTPS port, the laptop's name, its Wi-Fi name, and the
# SHA-256 fingerprint of its certificate.
#
# Why HTTPS with a self-signed certificate: on college or café Wi-Fi anyone on
# the network could read plain HTTP, including the access token. The phone
# learns this certificate's fingerprint when it is paired and afterwards talks
# only to a server presenting exactly that certificate (pinning), so nobody on
# the network can read or impersonate Jarvis. No certificate authority is
# involved and nothing leaves the local network.
import datetime
import hashlib
import ipaddress
import json
import os
import re
import socket
import subprocess
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TLS_DIR = os.path.join(ROOT, "data", "tls")
CERT = os.path.join(TLS_DIR, "jarvis-cert.pem")
KEY = os.path.join(TLS_DIR, "jarvis-key.pem")

LAN_PORT = int(os.getenv("JARVIS_LAN_PORT", "8443"))
DISCOVERY_PORT = 47801
PROBE = b"JARVIS?"
BEACON_EVERY = 3.0


# ── certificate ───────────────────────────────────────────────────────────────
def ensure_cert() -> tuple[str, str]:
    """Create the laptop's self-signed certificate once; return (cert, key) paths."""
    if os.path.exists(CERT) and os.path.exists(KEY):
        return CERT, KEY
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    os.makedirs(TLS_DIR, exist_ok=True)
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "jarvis-laptop")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(name).issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=3650))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("jarvis-laptop")]),
                           critical=False)
            .sign(key, hashes.SHA256()))
    with open(KEY, "wb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM,
                                  serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption()))
    with open(CERT, "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))
    return CERT, KEY


_fp = []


def fingerprint() -> str:
    """SHA-256 of the certificate (DER), lowercase hex: what the phone pins."""
    if _fp:
        return _fp[0]
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization
    ensure_cert()
    with open(CERT, "rb") as f:
        der = x509.load_pem_x509_certificate(f.read()).public_bytes(serialization.Encoding.DER)
    _fp.append(hashlib.sha256(der).hexdigest())
    return _fp[0]


# ── which network the laptop is on ────────────────────────────────────────────
_wifi_cache = {"at": 0.0, "name": ""}


def wifi_name() -> str:
    """The Wi-Fi network (SSID) the laptop is connected to, or '' if none."""
    if time.time() - _wifi_cache["at"] < 20:
        return _wifi_cache["name"]
    name = ""
    try:
        out = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True,
                             text=True, timeout=5, creationflags=0x08000000).stdout
        m = re.search(r"^\s*SSID\s*:\s*(.+?)\s*$", out, re.M)
        name = m.group(1) if m else ""
    except (OSError, subprocess.SubprocessError):
        pass
    _wifi_cache.update(at=time.time(), name=name)
    return name


def local_networks() -> list:
    """(address, broadcast) for each IPv4 network the laptop is on, loopback excluded."""
    nets = []
    try:
        import psutil
        stats = psutil.net_if_stats()
        for ifname, addrs in psutil.net_if_addrs().items():
            if ifname in stats and not stats[ifname].isup:
                continue
            for a in addrs:
                if a.family != socket.AF_INET or a.address.startswith(("127.", "169.254.")):
                    continue
                try:
                    net = ipaddress.IPv4Network(f"{a.address}/{a.netmask}", strict=False)
                    nets.append((a.address, str(net.broadcast_address)))
                except ValueError:
                    nets.append((a.address, "255.255.255.255"))
    except Exception:
        pass
    return nets


def announcement() -> bytes:
    return json.dumps({"jarvis": 1, "port": LAN_PORT, "name": socket.gethostname(),
                       "wifi": wifi_name(), "fp": fingerprint()}).encode()


# ── discovery ─────────────────────────────────────────────────────────────────
def _responder(stop: threading.Event) -> None:
    """Answer the phone's broadcast "JARVIS?" with our announcement."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("0.0.0.0", DISCOVERY_PORT))
    s.settimeout(1.0)
    while not stop.is_set():
        try:
            data, addr = s.recvfrom(256)
        except socket.timeout:
            continue
        except OSError:
            time.sleep(1)
            continue
        if data.strip() == PROBE:
            try:
                s.sendto(announcement(), addr)
            except OSError:
                pass


def _beacon(stop: threading.Event) -> None:
    """Announce ourselves on every local network, so a phone that is listening
    finds the laptop even where its own broadcast does not get through."""
    while not stop.is_set():
        msg = announcement()
        for addr, bcast in local_networks():
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                    s.bind((addr, 0))
                    s.sendto(msg, (bcast, DISCOVERY_PORT))
            except OSError:
                pass
        stop.wait(BEACON_EVERY)


_stop = threading.Event()


def start_discovery() -> None:
    for fn in (_responder, _beacon):
        threading.Thread(target=fn, args=(_stop,), daemon=True, name=fn.__name__).start()


def stop_discovery() -> None:
    _stop.set()
