#!/usr/bin/env python3
"""
WoL Relay - accende i PC di casa con Wake-on-LAN su richiesta HTTP.

Va installato su un dispositivo sempre acceso nella stessa rete del PC
(Raspberry Pi, NAS, mini-PC, router con OpenWrt...). Riceve il comando
dall'app "Accendi PC" per iPhone, dal browser o da Comandi Rapidi e invia il
"magic packet" in broadcast sulla rete locale, dove nessun router lo blocca.

Perché serve: il magic packet e' un pacchetto broadcast di rete locale, quindi
non attraversa Internet; iOS inoltre vieta alle app di inviare broadcast senza
un'autorizzazione speciale di Apple. Il relay risolve entrambe le cose e,
raggiunto via Tailscale, non risente dei cambi di IP pubblico del modem.

Usa solo la libreria standard di Python 3.9 o successivo.

    python3 wol_relay.py --init          crea config.json con un token casuale
    python3 wol_relay.py --networks      mostra reti e indirizzi di broadcast
    python3 wol_relay.py --wake pc       prova: accende il dispositivo "pc"
    python3 wol_relay.py --status pc     prova: il dispositivo "pc" e' acceso?
    python3 wol_relay.py                 avvia il server
"""
from __future__ import annotations

import argparse
import concurrent.futures
import functools
import hmac
import ipaddress
import json
import logging
import math
import re
import secrets
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

VERSION = "1.0.0"
DEFAULT_PORT = 8765
DEFAULT_CONFIG_PATH = Path(__file__).resolve().with_name("config.json")

DEFAULTS = {
    "listen": "0.0.0.0",
    "port": DEFAULT_PORT,
    "token": "",
    "broadcast": ["auto"],
    "wol_ports": [9, 7],
    "repeat": 3,
    "check_ports": [3389, 445, 22, 5900],
    "devices": [],
    "ddns": None,
}

# Interfacce da ignorare quando si cercano le reti locali (VPN, container...).
SKIP_IFACES = ("lo", "tailscale", "docker", "br-", "veth", "virbr", "wg", "tun", "tap", "zt", "utun")

log = logging.getLogger("wol-relay")


class NotFound(Exception):
    """Dispositivo richiesto non presente nella configurazione."""


# ---------------------------------------------------------------- MAC e magic packet

def normalize_mac(value) -> str:
    """Restituisce il MAC nel formato AA:BB:CC:DD:EE:FF o solleva ValueError."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Indirizzo MAC mancante.")
    hexs = re.sub(r"[\s:.\-]", "", value)
    if not re.fullmatch(r"[0-9A-Fa-f]{12}", hexs):
        raise ValueError(f"Indirizzo MAC non valido: {value!r}.")
    return ":".join(hexs[i:i + 2] for i in range(0, 12, 2)).upper()


def magic_packet(mac: str) -> bytes:
    """6 byte 0xFF seguiti dal MAC ripetuto 16 volte (102 byte in tutto)."""
    raw = bytes.fromhex(normalize_mac(mac).replace(":", ""))
    return b"\xff" * 6 + raw * 16


def lan_ip(value) -> str | None:
    """Valida un IP della rete di casa (privato). Restituisce None se vuoto."""
    if value is None or str(value).strip() == "":
        return None
    try:
        ip = ipaddress.IPv4Address(str(value).strip())
    except ValueError:
        raise ValueError(f"IP non valido: {value!r}.") from None
    if ip.is_loopback or not (ip.is_private or ip.is_link_local):
        raise ValueError(f"L'IP {ip} non appartiene a una rete locale.")
    return str(ip)


# ---------------------------------------------------------------- Reti locali

def local_networks() -> list[ipaddress.IPv4Interface]:
    """Indirizzi IPv4 di questo dispositivo sulle reti locali (es. 192.168.1.20/24)."""
    found: list[ipaddress.IPv4Interface] = []
    try:
        out = subprocess.run(["ip", "-o", "-4", "addr", "show"],
                             capture_output=True, text=True, timeout=3).stdout
        for line in out.splitlines():
            parts = line.split()
            match = re.search(r"\binet (\d+\.\d+\.\d+\.\d+/\d+)", line)
            if len(parts) < 2 or not match or parts[1].rstrip(":").startswith(SKIP_IFACES):
                continue
            found.append(ipaddress.IPv4Interface(match.group(1)))
    except (OSError, subprocess.SubprocessError):
        # macOS / BSD: niente comando "ip", si usa ifconfig (netmask in esadecimale)
        try:
            out = subprocess.run(["ifconfig"], capture_output=True, text=True, timeout=3).stdout
            for addr, mask in re.findall(r"inet (\d+\.\d+\.\d+\.\d+) netmask (0x[0-9a-fA-F]{8})", out):
                prefix = bin(int(mask, 16)).count("1")
                found.append(ipaddress.IPv4Interface(f"{addr}/{prefix}"))
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    return [i for i in found if not i.ip.is_loopback and i.network.prefixlen < 31]


def detect_broadcasts() -> list[str]:
    """Indirizzi di broadcast delle reti locali, piu' 255.255.255.255."""
    found = [str(i.network.broadcast_address) for i in local_networks()]
    found.append("255.255.255.255")
    return list(dict.fromkeys(found))


def resolve_targets(setting) -> list[str]:
    items = setting if isinstance(setting, list) else [setting]
    targets: list[str] = []
    for item in items:
        if str(item).lower() == "auto":
            targets += detect_broadcasts()
        else:
            targets.append(str(item))
    return list(dict.fromkeys(targets))


def send_magic_packet(mac: str, targets: list[str], ports: list[int], repeat: int = 3) -> list[str]:
    """Invia il magic packet a ogni indirizzo/porta, ripetendolo per sicurezza."""
    packet = magic_packet(mac)
    sent: list[str] = []
    errors: list[str] = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for attempt in range(max(1, repeat)):
            for host in targets:
                for port in ports:
                    try:
                        sock.sendto(packet, (host, int(port)))
                        if attempt == 0:
                            sent.append(f"{host}:{port}")
                    except OSError as exc:
                        if attempt == 0:
                            errors.append(f"{host}:{port} ({exc.strerror or exc})")
            if attempt + 1 < repeat:
                time.sleep(0.15)
    for err in errors:
        log.warning("Invio non riuscito verso %s", err)
    if not sent:
        raise OSError("nessun pacchetto inviato: " + "; ".join(errors))
    return sent


# ---------------------------------------------------------------- Stato del PC

def _loose_mac(token: str) -> str | None:
    sep = ":" if ":" in token else "-"
    parts = token.split(sep)
    if len(parts) != 6 or not all(1 <= len(p) <= 2 and re.fullmatch(r"[0-9a-fA-F]+", p) for p in parts):
        return None
    return ":".join(p.zfill(2) for p in parts).upper()


def neighbors() -> dict[str, tuple[str, str]]:
    """Tabella ARP: IP -> (MAC, stato). Lo stato REACHABLE indica un host che ha appena risposto."""
    table: dict[str, tuple[str, str]] = {}
    try:
        out = subprocess.run(["ip", "-4", "neigh", "show"], capture_output=True, text=True, timeout=3).stdout
        for line in out.splitlines():
            parts = line.split()
            if "lladdr" in parts and parts.index("lladdr") + 1 < len(parts):
                mac = _loose_mac(parts[parts.index("lladdr") + 1])
                if mac:
                    table[parts[0]] = (mac, parts[-1].upper())
        return table
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        with open("/proc/net/arp", encoding="ascii", errors="ignore") as fh:
            next(fh, None)
            for line in fh:
                parts = line.split()
                if len(parts) >= 4 and parts[2] != "0x0" and parts[3] != "00:00:00:00:00:00":
                    table[parts[0]] = (parts[3].upper(), "UNKNOWN")
        return table
    except OSError:
        pass
    for cmd in (["arp", "-an"], ["arp", "-a"]):
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=3).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        for line in out.splitlines():
            ip_match = re.search(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b", line)
            mac = next((m for m in (_loose_mac(t.strip("()")) for t in line.split()) if m), None)
            if ip_match and mac:
                table[ip_match.group(1)] = (mac, "UNKNOWN")
        if table:
            break
    return table


_sweep_lock = threading.Lock()
_last_sweep = 0.0


def sweep_neighbors(min_interval: float = 20.0) -> dict[str, tuple[str, str]]:
    """Interroga via ARP tutta la LAN per ritrovare un PC che ha cambiato IP.

    Basta inviare un datagramma vuoto a ogni indirizzo della rete: il sistema
    chiede chi ha quell'IP e i PC accesi rispondono, anche con il firewall attivo.
    """
    global _last_sweep
    with _sweep_lock:
        if time.monotonic() - _last_sweep >= min_interval:
            _last_sweep = time.monotonic()
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                for iface in local_networks():
                    if iface.network.num_addresses > 1024:
                        continue
                    for n, host in enumerate(iface.network.hosts()):
                        if host == iface.ip:
                            continue
                        try:
                            sock.sendto(b"", (str(host), 33434))
                        except OSError:
                            pass
                        if n % 64 == 63:
                            time.sleep(0.02)
            time.sleep(1.5)
    return neighbors()


def _ping(ip: str) -> bool:
    if sys.platform.startswith("win"):
        cmd = ["ping", "-n", "1", "-w", "1000", ip]
    elif sys.platform == "darwin":
        cmd = ["ping", "-c", "1", "-t", "1", ip]
    else:
        cmd = ["ping", "-c", "1", "-W", "1", ip]
    try:
        return subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _tcp(ip: str, port: int, refused_means_up: bool) -> bool:
    try:
        with socket.create_connection((ip, port), timeout=1.0):
            return True
    except ConnectionRefusedError:
        # Porta chiusa: se il PC e' nella stessa rete del relay il rifiuto arriva
        # per forza da lui, quindi e' acceso. Oltre un router non e' affidabile.
        return refused_means_up
    except OSError:
        return False


def host_responds(ip: str, ports: list[int]) -> bool:
    address = ipaddress.IPv4Address(ip)
    same_lan = any(address in iface.network for iface in local_networks())
    checks = [functools.partial(_ping, ip)] + [functools.partial(_tcp, ip, p, same_lan) for p in ports]
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=len(checks))
    try:
        futures = [pool.submit(check) for check in checks]
        for fut in concurrent.futures.as_completed(futures, timeout=4):
            if fut.result():
                return True
    except concurrent.futures.TimeoutError:
        pass
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return False


def _probe(ip: str, mac: str, ports: list[int]) -> bool:
    """True se all'IP risponde proprio il PC con quel MAC."""
    if host_responds(ip, ports):
        owner = neighbors().get(ip, (None, ""))[0]
        if owner and owner != mac:
            log.info("L'IP %s ora appartiene a un altro dispositivo (%s)", ip, owner)
            return False
        return True
    # Firewall di Windows: niente ping, ma la risposta ARP arriva comunque.
    entry = neighbors().get(ip)
    return bool(entry and entry[0] == mac and entry[1] == "REACHABLE")


def check_status(mac: str, ip_hint: str | None, ports: list[int]) -> dict:
    mac = normalize_mac(mac)
    candidates = [ip_hint] if ip_hint else []
    candidates += [ip for ip, (m, _s) in neighbors().items() if m == mac and ip not in candidates]
    for ip in candidates:
        if _probe(ip, mac, ports):
            return {"online": True, "ip": ip}
    # Non trovato agli IP noti: forse il router gli ha assegnato un IP nuovo.
    for ip, (m, state) in sweep_neighbors().items():
        if m == mac and ip not in candidates and (state == "REACHABLE" or _probe(ip, mac, ports)):
            log.info("%s trovato al nuovo IP %s", mac, ip)
            return {"online": True, "ip": ip}
    last = next((ip for ip, (m, _s) in neighbors().items() if m == mac), None)
    return {"online": False, "ip": last or ip_hint}


# ---------------------------------------------------------------- Configurazione

def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "pc"


def load_config(path: Path) -> dict:
    if not path.exists():
        raise SystemExit(f"File di configurazione non trovato: {path}\n"
                         f"Crealo con:  python3 {Path(sys.argv[0]).name} --init")
    try:
        user = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"{path.name} non e' un JSON valido (riga {exc.lineno}, colonna {exc.colno}): {exc.msg}")
    if not isinstance(user, dict):
        raise SystemExit(f"{path.name} deve contenere un oggetto JSON.")
    cfg = {**DEFAULTS, **user}

    token = str(cfg.get("token") or "")
    if len(token) < 16:
        raise SystemExit("Imposta in config.json un token di almeno 16 caratteri "
                         "(python3 wol_relay.py --init ne genera uno casuale).")
    cfg["token"] = token

    devices, seen = [], set()
    for n, raw in enumerate(cfg.get("devices") or [], start=1):
        if not isinstance(raw, dict):
            raise SystemExit(f"Dispositivo n. {n}: formato non valido.")
        try:
            mac = normalize_mac(raw.get("mac", ""))
            ip = lan_ip(raw.get("ip"))
        except ValueError as exc:
            raise SystemExit(f"Dispositivo n. {n}: {exc}")
        name = str(raw.get("name") or mac)
        ident = str(raw.get("id") or slugify(name))
        if ident in seen:
            raise SystemExit(f"Id dispositivo duplicato: {ident}")
        seen.add(ident)
        devices.append({
            "id": ident,
            "name": name,
            "mac": mac,
            "ip": ip,
            "check_ports": [int(p) for p in raw.get("check_ports") or []],
            "broadcast": raw.get("broadcast"),
        })
    cfg["devices"] = devices
    cfg["port"] = int(cfg["port"])
    cfg["wol_ports"] = [int(p) for p in cfg["wol_ports"]]
    cfg["check_ports"] = [int(p) for p in cfg["check_ports"]]
    cfg["repeat"] = max(1, min(int(cfg["repeat"]), 10))
    return cfg


def init_config(path: Path) -> None:
    if path.exists():
        raise SystemExit(f"{path} esiste gia': non lo sovrascrivo.")
    sample = {
        "port": DEFAULT_PORT,
        "token": secrets.token_urlsafe(24),
        "broadcast": ["auto"],
        "devices": [
            {"id": "pc", "name": "PC Studio", "mac": "AA:BB:CC:DD:EE:FF", "ip": "192.168.1.50"}
        ],
        "ddns": None,
    }
    path.write_text(json.dumps(sample, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    print(f"Creato {path}")
    print(f"Token di accesso (copialo nell'app):\n\n    {sample['token']}\n")
    print("Ora apri config.json e sostituisci MAC e IP di esempio con quelli del tuo PC.")
    print_networks()


def print_networks() -> None:
    nets = local_networks()
    if nets:
        print("Reti locali rilevate:")
        for iface in nets:
            print(f"  {iface.with_prefixlen:<20} broadcast {iface.network.broadcast_address}")
    else:
        print("Nessuna rete locale rilevata: verra' usato solo 255.255.255.255.")


# ---------------------------------------------------------------- DDNS (facoltativo)

def start_ddns(conf, stop: threading.Event):
    """Aggiorna periodicamente un nome DDNS con l'IP pubblico attuale di casa."""
    if not conf:
        return None
    provider = str(conf.get("provider") or "duckdns").lower()
    interval = max(60, int(conf.get("interval", 300)))
    if provider == "duckdns":
        domain = str(conf.get("domain") or "").replace(".duckdns.org", "")
        if not domain or not conf.get("token"):
            raise SystemExit("ddns: per DuckDNS servono 'domain' e 'token'.")
        url = "https://www.duckdns.org/update?" + urllib.parse.urlencode(
            {"domains": domain, "token": conf["token"], "ip": ""})
        label = f"{domain}.duckdns.org"
        is_ok = lambda status, body: body.startswith("OK")  # noqa: E731
    elif provider == "url":
        url = str(conf.get("url") or "")
        if not url.startswith(("https://", "http://")):
            raise SystemExit("ddns: con provider 'url' serve un indirizzo http(s) di aggiornamento.")
        label = urllib.parse.urlsplit(url).hostname or "DDNS"
        is_ok = lambda status, body: 200 <= status < 300  # noqa: E731
    else:
        raise SystemExit("ddns.provider deve essere 'duckdns' oppure 'url'.")

    def loop() -> None:
        healthy = None
        while not stop.is_set():
            try:
                req = urllib.request.Request(url, headers={"User-Agent": f"wol-relay/{VERSION}"})
                with urllib.request.urlopen(req, timeout=20) as resp:
                    body = resp.read(512).decode("utf-8", "replace").strip()
                    good = is_ok(resp.status, body)
            except Exception as exc:  # rete assente, DNS, HTTP 4xx/5xx...
                good, body = False, str(exc)
            if good and healthy is not True:
                log.info("DDNS aggiornato: %s punta all'IP pubblico attuale", label)
            elif not good:
                log.warning("Aggiornamento DDNS di %s non riuscito: %s", label, body[:200])
            healthy = good
            stop.wait(interval)

    thread = threading.Thread(target=loop, name="ddns", daemon=True)
    thread.start()
    return thread


# ---------------------------------------------------------------- Icona (PNG generato al volo)

@functools.lru_cache(maxsize=4)
def render_icon(size: int = 256) -> bytes:
    """Icona con il simbolo di accensione, disegnata senza librerie esterne."""
    s = float(size)
    cx, cy = s * 0.5, s * 0.53
    radius, half = s * 0.24, s * 0.036
    bar_top, bar_bottom = cy - s * 0.30, cy - s * 0.04
    gap = math.radians(38)
    ends = [(cx + radius * math.cos(a), cy + radius * math.sin(a))
            for a in (-math.pi / 2 - gap, -math.pi / 2 + gap)]
    top, bottom = (0x2F, 0x8B, 0xFF), (0x00, 0x4F, 0xD6)
    rows = []
    for y in range(size):
        t = y / max(1, size - 1)
        bg = [round(top[i] + (bottom[i] - top[i]) * t) for i in range(3)]
        row = bytearray()
        py = y + 0.5
        for x in range(size):
            px = x + 0.5
            dx, dy = px - cx, py - cy
            angle = math.atan2(dy, dx)
            if abs(angle + math.pi / 2) <= gap:
                d_ring = min(math.hypot(px - ex, py - ey) for ex, ey in ends)
            else:
                d_ring = abs(math.hypot(dx, dy) - radius)
            clamped = min(max(py, bar_top), bar_bottom)
            d_bar = math.hypot(px - cx, py - clamped)
            cover = min(1.0, max(0.0, half - min(d_ring, d_bar) + 0.5))
            row += bytes(round(c + (255 - c) * cover) for c in bg)
        rows.append(bytes(row))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + r for r in rows)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9))
            + chunk(b"IEND", b""))


# ---------------------------------------------------------------- Logica del relay

class Relay:
    MAX_FAILURES = 10        # tentativi con token errato...
    FAILURE_WINDOW = 900     # ...in 15 minuti, poi blocco temporaneo

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.token = cfg["token"]
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    # dispositivi
    def public_devices(self) -> list[dict]:
        return [{"id": d["id"], "name": d["name"], "mac": d["mac"], "ip": d["ip"]} for d in self.cfg["devices"]]

    def lookup(self, ident_or_mac: str) -> dict:
        for d in self.cfg["devices"]:
            if d["id"] == ident_or_mac:
                return dict(d)
        try:
            return self.by_mac(normalize_mac(ident_or_mac))
        except ValueError:
            raise NotFound(f"Nessun dispositivo con id {ident_or_mac!r}.") from None

    def by_mac(self, mac: str, ip: str | None = None) -> dict:
        found = next((dict(d) for d in self.cfg["devices"] if d["mac"] == mac), None)
        device = found or {"id": None, "name": mac, "mac": mac, "ip": None, "check_ports": [], "broadcast": None}
        if ip:
            device["ip"] = ip
        return device

    def target(self, data: dict) -> dict:
        ident = data.get("id") or data.get("device")
        if ident:
            return self.lookup(str(ident))
        if data.get("mac"):
            return self.by_mac(normalize_mac(str(data["mac"])), lan_ip(data.get("ip")))
        raise ValueError("Indica l'id del dispositivo oppure il suo MAC.")

    # azioni
    def wake(self, device: dict) -> dict:
        targets = resolve_targets(device.get("broadcast") or self.cfg["broadcast"])
        sent = send_magic_packet(device["mac"], targets, self.cfg["wol_ports"], self.cfg["repeat"])
        log.info("Accensione di %s (%s): magic packet inviato a %s", device["name"], device["mac"], ", ".join(sent))
        return {"ok": True, "device": device["name"], "mac": device["mac"], "sent_to": sent}

    def status(self, device: dict) -> dict:
        ports = device.get("check_ports") or self.cfg["check_ports"]
        result = check_status(device["mac"], device.get("ip"), ports)
        return {"device": device["name"], "mac": device["mac"], **result}

    # protezione dai tentativi ripetuti
    def _recent(self, client: str) -> list[float]:
        now = time.monotonic()
        hits = [t for t in self._failures.get(client, []) if now - t < self.FAILURE_WINDOW]
        if hits:
            self._failures[client] = hits
        else:
            self._failures.pop(client, None)
        return hits

    def is_locked(self, client: str) -> bool:
        with self._lock:
            return len(self._recent(client)) >= self.MAX_FAILURES

    def record_failure(self, client: str) -> None:
        with self._lock:
            self._failures[client] = self._recent(client) + [time.monotonic()]


# ---------------------------------------------------------------- Server HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = f"WoLRelay/{VERSION}"
    sys_version = ""
    relay: Relay

    def log_message(self, fmt, *args):  # noqa: N802 - firma di BaseHTTPRequestHandler
        log.debug("%s %s", self._client(), fmt % args)

    def _client(self) -> str:
        peer = self.client_address[0]
        if peer in ("127.0.0.1", "::1"):  # dietro "tailscale serve" o un reverse proxy
            forwarded = self.headers.get("X-Forwarded-For", "")
            if forwarded:
                return forwarded.split(",")[0].strip()
        return peer

    def _send(self, status: int, body: bytes, ctype: str, cache: str = "no-store") -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload: dict) -> None:
        self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _authorized(self) -> bool:
        client = self._client()
        if self.relay.is_locked(client):
            self._json(429, {"error": "Troppi tentativi con token errato: riprova tra qualche minuto."})
            return False
        auth = self.headers.get("Authorization", "")
        supplied = auth[7:].strip() if auth.lower().startswith("bearer ") else self.headers.get("X-Token", "").strip()
        if supplied and hmac.compare_digest(supplied.encode(), self.relay.token.encode()):
            return True
        self.relay.record_failure(client)
        log.warning("Token non valido da %s", client)
        self._json(401, {"error": "Token non valido."})
        return False

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length > 4096:
            raise ValueError("Richiesta troppo grande.")
        raw = self.rfile.read(length) if length > 0 else b""
        if not raw.strip():
            return {}
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            raise ValueError("Il corpo della richiesta non e' un JSON valido.") from None
        if not isinstance(data, dict):
            raise ValueError("Il corpo della richiesta deve essere un oggetto JSON.")
        return data

    def do_GET(self):  # noqa: N802
        self._route("GET")

    def do_POST(self):  # noqa: N802
        self._route("POST")

    def _route(self, method: str) -> None:
        url = urllib.parse.urlsplit(self.path)
        path = url.path.rstrip("/") or "/"
        try:
            if method == "GET" and path in ("/", "/index.html"):
                return self._send(200, WEB_APP.encode("utf-8"), "text/html; charset=utf-8")
            if method == "GET" and path == "/manifest.webmanifest":
                return self._send(200, MANIFEST.encode("utf-8"), "application/manifest+json")
            if method == "GET" and path in ("/icon.png", "/apple-touch-icon.png", "/apple-touch-icon-precomposed.png"):
                return self._send(200, render_icon(256), "image/png", cache="public, max-age=604800")
            if not path.startswith("/api/"):
                return self._json(404, {"error": "Pagina non trovata."})
            if not self._authorized():
                return

            query = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
            if method == "GET" and path == "/api/ping":
                return self._json(200, {"ok": True, "version": VERSION, "name": socket.gethostname()})
            if method == "GET" and path == "/api/devices":
                return self._json(200, {"devices": self.relay.public_devices()})
            if method == "GET" and path == "/api/status":
                return self._json(200, self.relay.status(self.relay.target(query)))
            if method == "POST" and path == "/api/wake":
                return self._json(200, self.relay.wake(self.relay.target(self._read_json())))
            return self._json(404, {"error": "Operazione non disponibile."})
        except NotFound as exc:
            self._json(404, {"error": str(exc)})
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
        except OSError as exc:
            log.error("Errore di rete: %s", exc)
            self._json(502, {"error": f"Invio non riuscito: {exc}"})


def serve(relay: Relay) -> None:
    Handler.relay = relay
    stop = threading.Event()
    start_ddns(relay.cfg.get("ddns"), stop)
    server = ThreadingHTTPServer((relay.cfg["listen"], relay.cfg["port"]), Handler)
    server.daemon_threads = True
    log.info("WoL Relay %s in ascolto su %s:%d", VERSION, relay.cfg["listen"], relay.cfg["port"])
    names = ", ".join(f"{d['name']} ({d['mac']})" for d in relay.cfg["devices"]) or "nessuno in config.json"
    log.info("Dispositivi: %s", names)
    log.info("Broadcast: %s", ", ".join(resolve_targets(relay.cfg["broadcast"])))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()
        log.info("Relay arrestato.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Relay Wake-on-LAN per l'app Accendi PC.")
    parser.add_argument("-c", "--config", type=Path, default=DEFAULT_CONFIG_PATH, help="percorso di config.json")
    parser.add_argument("--init", action="store_true", help="crea config.json con un token casuale")
    parser.add_argument("--networks", action="store_true", help="mostra reti locali e broadcast")
    parser.add_argument("--wake", metavar="ID_O_MAC", help="invia subito il magic packet ed esce")
    parser.add_argument("--status", metavar="ID_O_MAC", help="controlla se il PC e' acceso ed esce")
    parser.add_argument("-v", "--verbose", action="store_true", help="log dettagliati")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    if args.init:
        init_config(args.config)
        return 0
    if args.networks:
        print_networks()
        print("Broadcast usati con \"auto\":", ", ".join(detect_broadcasts()))
        return 0

    relay = Relay(load_config(args.config))
    try:
        if args.wake:
            print(json.dumps(relay.wake(relay.lookup(args.wake)), indent=2, ensure_ascii=False))
            return 0
        if args.status:
            print(json.dumps(relay.status(relay.lookup(args.status)), indent=2, ensure_ascii=False))
            return 0
    except (NotFound, ValueError, OSError) as exc:
        print(f"Errore: {exc}", file=sys.stderr)
        return 1
    serve(relay)
    return 0


# ---------------------------------------------------------------- Web app (installabile su iPhone)

MANIFEST = json.dumps({
    "name": "Accendi PC",
    "short_name": "Accendi PC",
    "start_url": "/",
    "display": "standalone",
    "background_color": "#f2f2f7",
    "theme_color": "#0a6cff",
    "icons": [{"src": "/icon.png", "sizes": "256x256", "type": "image/png"}],
})

WEB_APP = r"""<!doctype html>
<html lang="it">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="Accendi PC">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<meta name="theme-color" content="#f2f2f7" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#000000" media="(prefers-color-scheme: dark)">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="icon" href="/icon.png">
<link rel="manifest" href="/manifest.webmanifest">
<title>Accendi PC</title>
<style>
:root{color-scheme:light dark;--bg:#f2f2f7;--card:#fff;--text:#000;--muted:#6e6e73;--line:rgba(60,60,67,.18);
--accent:#0a6cff;--green:#1f9d55;--orange:#c76b00;--red:#d70015}
@media (prefers-color-scheme:dark){:root{--bg:#000;--card:#1c1c1e;--text:#fff;--muted:#98989f;--line:rgba(84,84,88,.6);
--accent:#2f8bff;--green:#30d158;--orange:#ff9f0a;--red:#ff453a}}
*{box-sizing:border-box}
[hidden]{display:none!important}
body{margin:0;background:var(--bg);color:var(--text);font:17px/1.4 -apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif;-webkit-font-smoothing:antialiased}
main{max-width:560px;margin:0 auto;padding:calc(env(safe-area-inset-top) + 12px) 16px calc(env(safe-area-inset-bottom) + 24px)}
header{display:flex;align-items:center;justify-content:space-between;margin:8px 4px 16px}
h1{font-size:34px;line-height:1.15;font-weight:700;letter-spacing:-.02em;margin:0}
.icon-btn{width:44px;height:44px;border:0;border-radius:22px;background:transparent;color:var(--accent);display:grid;place-items:center;cursor:pointer}
.list,.card{background:var(--card);border-radius:12px;overflow:hidden}
.card{padding:20px}
.row{display:flex;align-items:center;gap:12px;padding:12px 16px;min-height:68px}
.row+.row{border-top:1px solid var(--line)}
.dot{width:10px;height:10px;border-radius:50%;background:var(--muted);flex:none;opacity:.6}
.dot.on{background:var(--green);opacity:1}.dot.waking{background:var(--orange);opacity:1;animation:pulse 1.2s ease-in-out infinite}
.dot.err{background:var(--red);opacity:1}
@keyframes pulse{50%{opacity:.3}}
@media (prefers-reduced-motion:reduce){.dot.waking{animation:none}}
.info{flex:1;min-width:0}
.name{font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.state{color:var(--muted);font-size:15px}.state.err{color:var(--red)}
.wake{min-height:44px;min-width:96px;padding:0 18px;border:0;border-radius:22px;background:var(--accent);color:#fff;font:inherit;font-weight:600;cursor:pointer;flex:none}
.wake:disabled{opacity:.55;cursor:default}
button:focus-visible,input:focus-visible{outline:3px solid var(--accent);outline-offset:2px}
label{display:block;font-weight:600;margin-bottom:8px}
input{width:100%;min-height:44px;font:inherit;padding:0 12px;border-radius:10px;border:1px solid var(--line);background:var(--bg);color:var(--text)}
.hint{color:var(--muted);font-size:15px;margin:8px 0 16px}
.primary{width:100%;min-height:50px;border:0;border-radius:12px;background:var(--accent);color:#fff;font:inherit;font-weight:600;cursor:pointer}
.msg{color:var(--red);font-size:15px;margin:12px 0 0}
.msg:empty{display:none}
.link{border:0;background:none;color:var(--accent);font:inherit;font-size:15px;min-height:44px;padding:0 8px;cursor:pointer}
footer{text-align:center;margin-top:16px}
.empty{padding:20px}.empty strong{display:block;margin-bottom:4px}
</style>
</head>
<body>
<main>
  <header>
    <h1>Accendi PC</h1>
    <button class="icon-btn" id="refresh" type="button" title="Aggiorna lo stato" aria-label="Aggiorna lo stato" hidden>
      <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 4v7h-7"/></svg>
    </button>
  </header>

  <section id="login" hidden>
    <form class="card" id="login-form" autocomplete="off">
      <label for="token">Token di accesso</label>
      <input id="token" type="password" autocapitalize="off" autocorrect="off" spellcheck="false" required>
      <p class="hint">Lo trovi nel file config.json del relay. Resta salvato solo su questo dispositivo.</p>
      <button class="primary" type="submit">Salva token</button>
      <p class="msg" id="login-msg" role="alert"></p>
    </form>
  </section>

  <section id="app" hidden>
    <div class="list" id="devices" aria-live="polite"></div>
    <footer><button class="link" id="logout" type="button">Cambia token</button></footer>
  </section>
</main>
<script>
(() => {
  'use strict';
  const KEY = 'wolRelayToken';
  const saved = {
    get() { try { return localStorage.getItem(KEY) || ''; } catch (e) { return ''; } },
    set(v) { try { v ? localStorage.setItem(KEY, v) : localStorage.removeItem(KEY); } catch (e) {} }
  };
  const $ = (id) => document.getElementById(id);
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const BUSY = ['sending', 'waking'];
  let token = saved.get();
  let devices = [];
  let loadError = '';
  const state = new Map();

  async function api(path, options = {}) {
    let res;
    try {
      res = await fetch(path, Object.assign({}, options, {
        cache: 'no-store',
        headers: { 'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json' }
      }));
    } catch (e) { throw new Error('Relay non raggiungibile.'); }
    let data = {};
    try { data = await res.json(); } catch (e) {}
    if (res.status === 401) { const err = new Error(data.error || 'Token non valido.'); err.auth = true; throw err; }
    if (!res.ok) throw new Error(data.error || ('Errore ' + res.status + '.'));
    return data;
  }

  function showLogin(message) {
    $('app').hidden = true; $('refresh').hidden = true; $('login').hidden = false;
    $('login-msg').textContent = message || '';
    $('token').value = '';
    $('token').focus();
  }
  function authFailed(err) { token = ''; saved.set(''); showLogin(err.message); }

  function setState(id, s) { state.set(id, s); render(); }

  function label(s) {
    switch (s.status) {
      case 'checking': return 'Verifico lo stato…';
      case 'on': return 'Acceso' + (s.ip ? ' · ' + s.ip : '');
      case 'off': return 'Spento';
      case 'sending': return 'Invio del comando…';
      case 'waking': return 'In accensione · ' + Math.round((Date.now() - s.since) / 1000) + ' s';
      case 'timeout': return 'Nessuna risposta: controlla le impostazioni Wake-on-LAN del PC';
      case 'error': return s.error;
      default: return 'Stato sconosciuto';
    }
  }
  const dotClass = (st) => ({ on: 'on', waking: 'waking', sending: 'waking', error: 'err', timeout: 'err' })[st] || '';

  function render() {
    const list = $('devices');
    list.replaceChildren();
    if (loadError || !devices.length) {
      const box = document.createElement('div'); box.className = 'empty';
      const title = document.createElement('strong');
      const hint = document.createElement('p'); hint.className = 'hint';
      if (loadError) {
        title.textContent = loadError;
        hint.textContent = 'Controlla che il relay sia acceso e, se usi Tailscale, che sia attivo su questo dispositivo.';
        const retry = document.createElement('button'); retry.type = 'button'; retry.className = 'primary';
        retry.textContent = 'Riprova'; retry.addEventListener('click', load);
        box.append(title, hint, retry);
      } else {
        title.textContent = 'Nessun PC configurato';
        hint.textContent = 'Aggiungi i tuoi PC nella sezione "devices" di config.json e riavvia il relay.';
        box.append(title, hint);
      }
      list.append(box);
      return;
    }
    for (const d of devices) {
      const s = state.get(d.id) || { status: 'unknown' };
      const row = document.createElement('div'); row.className = 'row';
      const dot = document.createElement('span'); dot.className = 'dot ' + dotClass(s.status); dot.setAttribute('aria-hidden', 'true');
      const info = document.createElement('div'); info.className = 'info';
      const name = document.createElement('div'); name.className = 'name'; name.textContent = d.name;
      const st = document.createElement('div'); st.className = 'state' + (['error', 'timeout'].includes(s.status) ? ' err' : '');
      st.textContent = label(s);
      info.append(name, st);
      const btn = document.createElement('button'); btn.type = 'button'; btn.className = 'wake';
      btn.textContent = s.status === 'sending' ? 'Invio…' : 'Accendi';
      btn.disabled = s.status === 'sending';
      btn.setAttribute('aria-label', 'Accendi ' + d.name);
      btn.addEventListener('click', () => wake(d));
      row.append(dot, info, btn);
      list.append(row);
    }
  }

  async function refreshOne(d) {
    const cur = state.get(d.id);
    if (cur && BUSY.includes(cur.status)) return;
    if (!cur || cur.status === 'unknown') setState(d.id, { status: 'checking' });
    try {
      const r = await api('/api/status?id=' + encodeURIComponent(d.id));
      const now = state.get(d.id);
      if (now && BUSY.includes(now.status)) return;
      setState(d.id, { status: r.online ? 'on' : 'off', ip: r.ip });
    } catch (e) {
      if (e.auth) return authFailed(e);
      setState(d.id, { status: 'error', error: e.message });
    }
  }
  const refreshAll = () => devices.forEach(refreshOne);

  async function wake(d) {
    setState(d.id, { status: 'sending' });
    try {
      await api('/api/wake', { method: 'POST', body: JSON.stringify({ id: d.id }) });
    } catch (e) {
      if (e.auth) return authFailed(e);
      return setState(d.id, { status: 'error', error: e.message });
    }
    const since = Date.now();
    setState(d.id, { status: 'waking', since });
    if (navigator.vibrate) navigator.vibrate(30);
    while (Date.now() - since < 150000) {
      await sleep(4000);
      const s = state.get(d.id);
      if (!s || s.status !== 'waking' || s.since !== since) return;
      try {
        const r = await api('/api/status?id=' + encodeURIComponent(d.id));
        if (r.online) return setState(d.id, { status: 'on', ip: r.ip });
      } catch (e) { if (e.auth) return authFailed(e); }
    }
    const s = state.get(d.id);
    if (s && s.status === 'waking' && s.since === since) setState(d.id, { status: 'timeout' });
  }

  async function load() {
    try {
      const data = await api('/api/devices');
      devices = data.devices || []; loadError = '';
    } catch (e) {
      if (e.auth) return authFailed(e);
      loadError = e.message;
    }
    $('login').hidden = true; $('app').hidden = false; $('refresh').hidden = !!loadError;
    render();
    if (!loadError) refreshAll();
  }

  $('login-form').addEventListener('submit', (ev) => {
    ev.preventDefault();
    token = $('token').value.trim();
    if (!token) return;
    saved.set(token);
    load();
  });
  $('logout').addEventListener('click', () => { token = ''; saved.set(''); state.clear(); showLogin(''); });
  $('refresh').addEventListener('click', () => { state.forEach((s, id) => { if (!BUSY.includes(s.status)) state.delete(id); }); refreshAll(); });
  document.addEventListener('visibilitychange', () => { if (!document.hidden && token && devices.length) refreshAll(); });
  setInterval(() => { for (const s of state.values()) if (s.status === 'waking') return render(); }, 1000);

  if (token) load(); else showLogin('');
})();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    sys.exit(main())
