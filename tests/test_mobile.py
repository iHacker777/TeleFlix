from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest

from app.config import Settings
from app.main import create_app
from app.services import phone_access as pa
from app.services import tailscale as ts
from app.services import win_shell

PROGRAM = r"C:\Python313\python.exe"

WIFI = {
    "index": 2,
    "alias": "Wi-Fi",
    "description": "Wi-Fi Network Adapter",
    "ip": "192.168.1.130",
    "prefix": 24,
    "gateway": "192.168.1.1",
    "up": True,
    "wireless": True,
    "hardware": True,
    "virtual": False,
    "network_name": "Home Wi-Fi",
    "category": 1,
}
WSL = {
    "index": 91,
    "alias": "vEthernet (WSL (Hyper-V firewall))",
    "description": "Hyper-V Virtual Ethernet Adapter",
    "ip": "172.27.144.1",
    "prefix": 20,
    "gateway": "",
    "up": True,
    "wireless": False,
    "hardware": False,
    "virtual": True,
    "network_name": "",
    "category": -1,
}
VPN_CONNECTED = {
    "index": 71,
    "alias": "WireGuard Tunnel",
    "description": "WireGuard Tunnel",
    "ip": "10.5.0.2",
    "prefix": 32,
    "gateway": "0.0.0.0",
    "up": True,
    "wireless": False,
    "hardware": False,
    "virtual": False,
    "network_name": "",
    "category": 0,
}
PROFILES = [
    {"name": "Domain", "enabled": 1, "default_inbound": 0, "allow_inbound_rules": 2},
    {"name": "Private", "enabled": 1, "default_inbound": 0, "allow_inbound_rules": 2},
    {"name": "Public", "enabled": 1, "default_inbound": 4, "allow_inbound_rules": 2},
]
PUBLIC_ONLY_RULE = {
    "name": "Python",
    "enabled": "True",
    "direction": "Inbound",
    "action": "Allow",
    "profile": "Public",
    "protocol": "TCP",
    "local_port": ["Any"],
    "group": "",
}


def diagnostics(adapters=None, rules=None, profiles=None) -> dict[str, Any]:
    return {
        "adapters": [WSL, WIFI] if adapters is None else adapters,
        "firewall_profiles": PROFILES if profiles is None else profiles,
        "app_rules": [PUBLIC_ONLY_RULE] if rules is None else rules,
        "firewall_products": [],
        "errors": [],
    }


def rule(**changes: Any) -> dict[str, Any]:
    return {**PUBLIC_ONLY_RULE, **changes}


# ---------------------------------------------------------------- choosing the address


def test_choose_lan_adapter_prefers_the_home_network_over_wsl_and_vpns() -> None:
    adapters = pa.parse_adapters(diagnostics(adapters=[WSL, VPN_CONNECTED, WIFI]))
    chosen = pa.choose_lan_adapter(adapters)
    assert chosen is not None
    assert chosen.ip == "192.168.1.130"
    assert chosen.category == "Private"
    assert chosen.network_name == "Home Wi-Fi"


def test_choose_lan_adapter_skips_down_link_local_and_tailscale_addresses() -> None:
    down_wifi = {**WIFI, "up": False}
    tailscale = {**WIFI, "alias": "Tailscale", "description": "Tailscale Tunnel", "ip": "100.101.102.103", "gateway": ""}
    link_local = {**WIFI, "ip": "169.254.10.20"}
    assert pa.choose_lan_adapter(pa.parse_adapters({"adapters": [down_wifi, tailscale, link_local]})) is None
    assert pa.choose_lan_adapter([]) is None


def test_choose_lan_adapter_uses_ethernet_when_there_is_no_wifi() -> None:
    ethernet = {**WIFI, "alias": "Ethernet", "description": "Realtek PCIe GbE", "wireless": False, "ip": "10.0.0.20", "gateway": "10.0.0.1"}
    chosen = pa.choose_lan_adapter(pa.parse_adapters({"adapters": [WSL, ethernet]}))
    assert chosen is not None and chosen.ip == "10.0.0.20"


def test_parse_adapters_tolerates_junk() -> None:
    assert pa.parse_adapters(None) == []
    assert pa.parse_adapters({"adapters": "nope"}) == []
    assert pa.parse_adapters({"adapters": [None, {"index": "x"}]}) == []
    single = pa.parse_adapters({"adapters": WIFI})  # PowerShell turns one-item lists into objects
    assert [a.ip for a in single] == ["192.168.1.130"]


# ---------------------------------------------------------------- Windows Firewall


def evaluate(profile: str, rules: list[dict[str, Any]], profiles=None, port: int = 8000) -> str:
    parsed = pa.parse_firewall_profiles({"firewall_profiles": PROFILES if profiles is None else profiles})
    return pa.evaluate_firewall(profile, parsed, rules, port)


def test_public_only_rule_does_not_let_phones_in_on_a_private_network() -> None:
    assert evaluate("Private", [PUBLIC_ONLY_RULE]) == "not_allowed"
    assert evaluate("Public", [PUBLIC_ONLY_RULE]) == "allowed"


def test_teleflix_rule_allows_its_port_on_private_networks() -> None:
    ours = rule(name=pa.FIREWALL_RULE_NAME, profile="Domain, Private", local_port=["8000"], group="TeleFlix")
    assert evaluate("Private", [ours]) == "allowed"
    assert evaluate("Domain", [ours]) == "allowed"
    assert evaluate("Public", [ours]) == "not_allowed"
    assert evaluate("Private", [ours], port=9000) == "not_allowed"


def test_block_rules_win_and_disabled_or_udp_rules_are_ignored() -> None:
    allow_any = rule(profile="Any")
    block_any = rule(profile="Any", action="Block")
    assert evaluate("Private", [allow_any, block_any]) == "blocked"
    assert evaluate("Private", [allow_any, {**block_any, "enabled": "False"}]) == "allowed"
    assert evaluate("Private", [rule(profile="Any", protocol="UDP")]) == "not_allowed"
    assert evaluate("Private", [rule(profile="Private", direction="Outbound")]) == "not_allowed"
    assert evaluate("Private", [rule(profile="Private", local_port=["7000-9000"])]) == "allowed"


def test_firewall_switches() -> None:
    off = [{**p, "enabled": 0} for p in PROFILES]
    shields_up = [{**p, "allow_inbound_rules": 0} for p in PROFILES]
    open_by_default = [{**p, "default_inbound": 2} for p in PROFILES]
    assert evaluate("Private", [], profiles=off) == "off"
    assert evaluate("Private", [rule(profile="Any")], profiles=shields_up) == "blocks_all"
    assert evaluate("Private", [], profiles=open_by_default) == "allowed"
    assert evaluate(None, []) == "unknown"
    assert evaluate("Private", [], profiles=[]) == "unknown"


def test_other_firewalls_lists_only_enabled_products() -> None:
    data = {"firewall_products": [{"name": "Norton Firewall", "state": 266240}, {"name": "Old AV", "state": 262144}]}
    assert pa.other_firewalls(data) == ["Norton Firewall"]
    assert pa.other_firewalls({}) == []


# ---------------------------------------------------------------- devices


@pytest.mark.parametrize(
    ("user_agent", "device"),
    [
        ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1", "iPhone"),
        ("Mozilla/5.0 (iPad; CPU OS 12_0 like Mac OS X)", "iPad"),
        ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Version/18.0 Safari/605.1.15", "Mac or iPad"),
        ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/131.0 Mobile Safari/537.36", "Android phone"),
        ("Mozilla/5.0 (Linux; Android 14; SM-X710) AppleWebKit/537.36 Chrome/131.0 Safari/537.36", "Android tablet"),
        ("Mozilla/5.0 (SMART-TV; Linux; Tizen 7.0) AppleWebKit/537.36", "TV"),
        ("VLC/3.0.21 LibVLC/3.0.21", "VLC"),
        ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0", "Windows PC"),
        ("", "Device"),
    ],
)
def test_describe_device(user_agent: str, device: str) -> None:
    assert pa.describe_device(user_agent) == device


def test_visitor_log_ignores_this_computer_and_keeps_the_best_name() -> None:
    now = [1000.0]
    log = pa.VisitorLog(max_devices=2, clock=lambda: now[0])
    iphone = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)"
    log.record("127.0.0.1", "127.0.0.1", iphone)
    log.record("::1", "::1", iphone)
    log.record("192.168.1.10", "192.168.1.10", iphone)  # this computer through its own address
    assert log.recent() == []

    log.record("192.168.1.20", "192.168.1.10", iphone)
    now[0] += 5
    log.record("::ffff:192.168.1.20", "192.168.1.10", "VLC/3.0.21 LibVLC/3.0.21")
    now[0] += 1
    log.record("100.64.0.7", "100.64.0.1", "Mozilla/5.0 (Linux; Android 14; Pixel 8) Mobile")
    recent = log.recent()
    assert [(d["device"], d["via"]) for d in recent] == [("Android phone", "tailscale"), ("iPhone", "wifi")]
    assert all("ip" not in d for d in recent)

    now[0] += 1
    log.record("192.168.1.30", "192.168.1.10", "Mozilla/5.0 (Windows NT 10.0)")  # over the limit of 2
    assert [d["device"] for d in log.recent()] == ["Windows PC", "Android phone"]


def test_listens_on_network() -> None:
    assert pa.listens_on_network("0.0.0.0")
    assert pa.listens_on_network("::")
    assert pa.listens_on_network("192.168.1.10")
    assert not pa.listens_on_network("127.0.0.1")
    assert not pa.listens_on_network("localhost")


def test_qr_svg_is_a_standalone_image() -> None:
    pytest.importorskip("segno")
    svg = pa.qr_svg("http://192.168.1.130:8000")
    assert svg is not None
    assert svg.startswith('<svg shape-rendering="crispEdges" xmlns="http://www.w3.org/2000/svg"')
    assert "viewBox" in svg and "<path" in svg


# ---------------------------------------------------------------- the API


def build_app(tmp_path: Path, data: dict[str, Any] | None = None, *, host: str = "0.0.0.0", platform: str = "win32"):
    settings = Settings(data_dir=tmp_path / "data", host=host)
    app = create_app(settings)
    access = pa.PhoneAccess(
        settings,
        platform=platform,
        program=PROGRAM,
        diagnostics=lambda program: data if data is not None else diagnostics(),
        fallback_ip=lambda: "192.168.1.99",
    )
    if platform == "win32":
        access.network_check.refresh_now()
    app.state.phone_access = access
    return app, access


def client_for(app, ip: str = "127.0.0.1", base_url: str = "http://127.0.0.1:8000") -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=(ip, 50000)), base_url=base_url)


SAME_ORIGIN = {"Origin": "http://127.0.0.1:8000"}


async def test_info_on_this_computer_offers_the_fix(tmp_path: Path) -> None:
    app, _ = build_app(tmp_path)
    async with client_for(app) as client:
        body = (await client.get("/api/mobile/info")).json()
    assert body["on_this_computer"] is True
    assert body["checking"] is False
    assert body["lan"] == {
        "ip": "192.168.1.130",
        "url": "http://192.168.1.130:8000",
        "network_name": "Home Wi-Fi",
        "wireless": True,
        "category": "Private",
    }
    assert body["firewall"]["state"] == "not_allowed"
    assert body["problem"] == "firewall"
    assert body["can_fix"] is True
    assert body["fix"]["phase"] == "idle"


async def test_info_from_a_phone_has_no_fix_and_the_phone_shows_up(tmp_path: Path) -> None:
    app, _ = build_app(tmp_path)
    iphone = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)"}
    async with client_for(app, ip="192.168.1.140", base_url="http://192.168.1.130:8000") as phone:
        body = (await phone.get("/api/mobile/info", headers=iphone)).json()
    assert body["on_this_computer"] is False
    assert body["can_fix"] is False
    async with client_for(app) as client:
        body = (await client.get("/api/mobile/info")).json()
    assert [(d["device"], d["via"]) for d in body["devices"]] == [("iPhone", "wifi")]


async def test_info_reports_public_network_and_this_computer_only(tmp_path: Path) -> None:
    public_wifi = {**WIFI, "category": 0}
    app, _ = build_app(tmp_path, diagnostics(adapters=[public_wifi], rules=[]))
    async with client_for(app) as client:
        body = (await client.get("/api/mobile/info")).json()
    assert body["problem"] == "public_network"
    assert body["can_fix"] is True

    app, _ = build_app(tmp_path, host="127.0.0.1")
    async with client_for(app) as client:
        body = (await client.get("/api/mobile/info")).json()
    assert body["problem"] == "this_computer_only"
    assert body["can_fix"] is False


async def test_info_without_windows_uses_the_route_address(tmp_path: Path) -> None:
    app, _ = build_app(tmp_path, platform="darwin")
    async with client_for(app) as client:
        body = (await client.get("/api/mobile/info")).json()
    assert body["lan"]["url"] == "http://192.168.1.99:8000"
    assert body["firewall"]["state"] == "not_windows"
    assert body["problem"] is None
    assert body["can_fix"] is False


async def test_other_websites_cannot_read_or_change_anything(tmp_path: Path) -> None:
    app, access = build_app(tmp_path)
    started: list[Any] = []
    access.fix.start = lambda *args: started.append(args) or True  # type: ignore[method-assign]
    evil = {"Origin": "https://evil.example"}
    async with client_for(app) as client:
        assert (await client.get("/api/mobile/info", headers=evil)).status_code == 403
        assert (await client.get("/api/mobile/qr.svg", headers=evil)).status_code == 403
        assert (await client.get("/api/mobile/tailscale", headers=evil)).status_code == 403
        assert (await client.post("/api/mobile/allow-phones", json={}, headers=evil)).status_code == 403
        # No Origin at all: not a page in a browser.
        assert (await client.post("/api/mobile/allow-phones", json={})).status_code == 403
        assert (await client.post("/api/mobile/tailscale/install")).status_code == 403
    # A look-alike domain that points at 127.0.0.1 (DNS rebinding).
    async with client_for(app, base_url="http://rebind.example:8000") as client:
        headers = {"Origin": "http://rebind.example:8000"}
        assert (await client.post("/api/mobile/allow-phones", json={}, headers=headers)).status_code == 403
    # Another device on the network.
    async with client_for(app, ip="192.168.1.140", base_url="http://192.168.1.130:8000") as phone:
        headers = {"Origin": "http://192.168.1.130:8000"}
        assert (await phone.post("/api/mobile/allow-phones", json={}, headers=headers)).status_code == 403
        assert (await phone.post("/api/mobile/tailscale/connect", headers=headers)).status_code == 403
        assert (await phone.get("/api/mobile/tailscale")).status_code == 403
    assert started == []


async def test_allow_phones_asks_before_making_a_public_network_private(tmp_path: Path) -> None:
    public_wifi = {**WIFI, "category": 0}
    app, access = build_app(tmp_path, diagnostics(adapters=[public_wifi], rules=[]))
    started: list[Any] = []

    def fake_start(program: str, port: int, interface: int | None) -> bool:
        started.append((program, port, interface))
        access.fix._set("waiting_for_permission")
        return True

    access.fix.start = fake_start  # type: ignore[method-assign]
    async with client_for(app) as client:
        refused = await client.post("/api/mobile/allow-phones", json={"home_network": False}, headers=SAME_ORIGIN)
        assert refused.status_code == 409
        assert started == []
        ok = await client.post("/api/mobile/allow-phones", json={"home_network": True}, headers=SAME_ORIGIN)
        assert ok.status_code == 200
        assert ok.json()["fix"]["phase"] == "waiting_for_permission"
    assert started == [(PROGRAM, 8000, 2)]


async def test_allow_phones_on_a_private_network_keeps_the_network_type(tmp_path: Path) -> None:
    app, access = build_app(tmp_path)
    started: list[Any] = []
    access.fix.start = lambda *args: started.append(args) or True  # type: ignore[method-assign]
    async with client_for(app) as client:
        ok = await client.post("/api/mobile/allow-phones", json={}, headers=SAME_ORIGIN)
    assert ok.status_code == 200
    assert started == [(PROGRAM, 8000, None)]


async def test_allow_phones_for_tailscale_leaves_a_public_network_alone(tmp_path: Path) -> None:
    public_wifi = {**WIFI, "category": 0}
    app, access = build_app(tmp_path, diagnostics(adapters=[public_wifi], rules=[]))
    started: list[Any] = []
    access.fix.start = lambda *args: started.append(args) or True  # type: ignore[method-assign]
    async with client_for(app) as client:
        ok = await client.post("/api/mobile/allow-phones", json={"tailscale_only": True}, headers=SAME_ORIGIN)
    assert ok.status_code == 200
    # Only the firewall rule: a café's Wi-Fi stays Public, without asking whether it's home.
    assert started == [(PROGRAM, 8000, None)]


def test_fix_says_rechecking_until_windows_is_checked_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = {"now": 1000.0}
    monkeypatch.setattr(pa.time, "monotonic", lambda: clock["now"])
    _, access = build_app(tmp_path)  # the network is checked at 1000
    clock["now"] = 1005.0
    access.fix._set("done")
    access.fix.finished_at = 1005.0
    assert access.describe(8000, on_this_computer=True)["fix"]["phase"] == "rechecking"
    clock["now"] = 1006.0
    access.network_check.refresh_now()
    assert access.describe(8000, on_this_computer=True)["fix"]["phase"] == "done"


async def test_qr_codes_only_hold_known_links(tmp_path: Path) -> None:
    pytest.importorskip("segno")
    app, _ = build_app(tmp_path)
    async with client_for(app) as client:
        lan = await client.get("/api/mobile/qr.svg", params={"target": "lan"})
        assert lan.status_code == 200
        assert lan.headers["content-type"] == "image/svg+xml"
        assert lan.headers["cache-control"] == "no-store"
        assert lan.text.startswith("<svg")
        assert (await client.get("/api/mobile/qr.svg", params={"target": "ios-app"})).status_code == 200
        assert (await client.get("/api/mobile/qr.svg", params={"target": "https://evil.example"})).status_code == 404


async def test_qr_code_without_the_library(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app, _ = build_app(tmp_path)
    monkeypatch.setattr(pa, "qr_svg", lambda text: None)
    async with client_for(app) as client:
        assert (await client.get("/api/mobile/qr.svg")).status_code == 503


# ---------------------------------------------------------------- the real fix script


def test_allow_phones_task_runs_the_script_as_administrator(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str]] = []
    scripts: list[str] = []

    def fake_run_elevated(program: str, parameters: str, **kwargs: Any) -> int:
        calls.append((program, parameters))
        path = parameters.split('-File "', 1)[1].rstrip('"')
        with open(path, encoding="utf-8-sig") as handle:
            scripts.append(handle.read())
        kwargs["on_started"]()
        return 0

    monkeypatch.setattr(win_shell, "run_elevated", fake_run_elevated)
    finished: list[bool] = []
    task = pa.AllowPhonesTask(on_finished=lambda: finished.append(True))
    task._run(r"C:\Users\O'Brien\Python\python.exe", 8000, 12)
    assert task.state()["phase"] == "done"
    assert finished == [True]
    assert calls[0][0].lower().endswith(r"windowspowershell\v1.0\powershell.exe")
    script = scripts[0]
    assert "$program = 'C:\\Users\\O''Brien\\Python\\python.exe'" in script
    assert "$port = 8000" in script
    assert "$interfaceIndex = 12" in script
    assert "-Group 'TeleFlix'" in script
    assert "-Profile Private,Domain" in script
    assert "__" not in script


def test_allow_phones_task_reports_no(monkeypatch: pytest.MonkeyPatch) -> None:
    def cancelled(*args: Any, **kwargs: Any) -> int:
        raise win_shell.ElevationCancelled()

    monkeypatch.setattr(win_shell, "run_elevated", cancelled)
    task = pa.AllowPhonesTask()
    task._run(PROGRAM, 8000, None)
    assert task.state()["phase"] == "cancelled"

    monkeypatch.setattr(win_shell, "run_elevated", lambda *a, **k: 2)
    task._run(PROGRAM, 8000, None)
    assert task.state()["phase"] == "failed"


# ---------------------------------------------------------------- Tailscale

STATUS_RUNNING = {
    "Version": "1.106.6",
    "BackendState": "Running",
    "AuthURL": "",
    "TailscaleIPs": ["100.121.112.23", "fd7a:115c:a1e0::1"],
    "Self": {
        "HostName": "laptop",
        "DNSName": "laptop.tail1234.ts.net.",
        "OS": "windows",
        "UserID": 123,
        "TailscaleIPs": ["100.121.112.23", "fd7a:115c:a1e0::1"],
        "Online": True,
    },
    "CurrentTailnet": {"Name": "someone@example.com", "MagicDNSSuffix": "tail1234.ts.net", "MagicDNSEnabled": True},
    "Peer": {
        "nodekey:a": {"HostName": "old-phone", "OS": "android", "Online": False},
        "nodekey:b": {"HostName": "Sam's iPhone", "OS": "iOS", "Online": True},
        "nodekey:c": {"HostName": "desktop", "OS": "linux", "Online": True},
    },
    "User": {"123": {"ID": 123, "LoginName": "someone@example.com", "DisplayName": "Someone"}},
}


def test_parse_status_running() -> None:
    status = ts.parse_status(STATUS_RUNNING)
    assert status["state"] == "Running"
    assert status["ip"] == "100.121.112.23"
    assert status["name"] == "laptop.tail1234.ts.net"
    assert status["account"] == "someone@example.com"
    assert status["phones"] == [
        {"name": "Sam's iPhone", "kind": "iPhone or iPad", "online": True},
        {"name": "old-phone", "kind": "Android phone", "online": False},
    ]


def test_parse_status_tolerates_missing_fields() -> None:
    assert ts.parse_status(None)["state"] == "NoState"
    needs_login = ts.parse_status({"BackendState": "NeedsLogin", "AuthURL": "https://login.tailscale.com/a/abc"})
    assert needs_login["state"] == "NeedsLogin"
    assert needs_login["auth_url"] == "https://login.tailscale.com/a/abc"
    assert ts.parse_status({"AuthURL": "javascript:alert(1)"})["auth_url"] is None


def test_signature_must_be_valid_and_from_tailscale() -> None:
    subject = "CN=Tailscale Inc., O=Tailscale Inc., L=Toronto, S=Ontario, C=CA"
    assert ts.signature_is_tailscale("Valid", subject)
    assert not ts.signature_is_tailscale("HashMismatch", subject)
    assert not ts.signature_is_tailscale("Valid", "CN=Tailscale Inc. Evil, O=Someone Else")
    assert not ts.signature_is_tailscale("Valid", "")


INDEX = {"Version": "1.106.6", "MSIs": {"amd64": "tailscale-setup-1.106.6-amd64.msi", "arm64": "tailscale-setup-1.106.6-arm64.msi", "x86": "tailscale-setup-1.106.6-x86.msi"}}


def make_installer(elevate_result: Any = 0, verify_ok: bool = True, index: dict[str, Any] | None = None, arch: str = "amd64"):
    record: dict[str, Any] = {"downloads": [], "elevated": [], "after": 0, "phases": []}

    def download(url: str, path: str, progress) -> None:
        record["downloads"].append(url)
        with open(path, "wb") as handle:
            handle.write(b"MSI")
        progress(50, 100)
        record["phases"].append(installer.state()["phase"])

    def elevate(path: str, on_started) -> int:
        record["elevated"].append(path)
        record["phases"].append(installer.state()["phase"])
        if isinstance(elevate_result, BaseException):
            raise elevate_result
        on_started()
        record["phases"].append(installer.state()["phase"])
        return elevate_result

    def after() -> None:
        record["after"] += 1

    installer = ts.TailscaleInstaller(
        fetch_index=lambda: INDEX if index is None else index,
        download=download,
        verify=lambda path: (verify_ok, "Valid: CN=Tailscale Inc."),
        elevate=elevate,
        architecture=lambda: arch,
        after_install=after,
        is_installed=lambda: False,
    )
    return installer, record


def run_install(installer: ts.TailscaleInstaller) -> dict[str, Any]:
    assert installer.start()
    installer.wait(10)
    return installer.state()


def test_installer_downloads_checks_and_installs() -> None:
    installer, record = make_installer()
    state = run_install(installer)
    assert state["phase"] == "done"
    assert record["downloads"] == ["https://pkgs.tailscale.com/stable/tailscale-setup-1.106.6-amd64.msi"]
    assert record["phases"] == ["downloading", "waiting_for_permission", "installing"]
    assert record["after"] == 1


def test_installer_picks_the_right_installer_for_arm() -> None:
    installer, record = make_installer(arch="arm64")
    run_install(installer)
    assert record["downloads"][0].endswith("-arm64.msi")


def test_installer_stops_when_the_signature_is_wrong() -> None:
    installer, record = make_installer(verify_ok=False)
    state = run_install(installer)
    assert state["phase"] == "failed"
    assert record["elevated"] == []


@pytest.mark.parametrize(
    ("result", "phase"),
    [
        (win_shell.ElevationCancelled(), "cancelled"),
        (1602, "cancelled"),
        (1618, "failed"),
        (1603, "failed"),
        (3010, "done"),
    ],
)
def test_installer_results(result: Any, phase: str) -> None:
    installer, _ = make_installer(elevate_result=result)
    assert run_install(installer)["phase"] == phase


def test_installer_refuses_odd_file_names() -> None:
    installer, record = make_installer(index={"MSIs": {"amd64": "../../evil.msi"}})
    assert run_install(installer)["phase"] == "failed"
    assert record["downloads"] == []


class FakeCompleted:
    def __init__(self, stdout: bytes, returncode: int = 0) -> None:
        self.stdout = stdout
        self.returncode = returncode


def test_service_status_when_missing_running_and_stopped() -> None:
    missing = ts.TailscaleService(platform="linux", cli_finder=lambda: None)
    assert missing.status()["state"] == "NotInstalled"
    assert missing.status()["installed"] is False

    import json

    running = ts.TailscaleService(
        platform="linux",
        cli_finder=lambda: "/usr/bin/tailscale",
        run=lambda args, timeout: FakeCompleted(json.dumps(STATUS_RUNNING).encode()),
    )
    status = running.status()
    assert status["installed"] is True
    assert status["state"] == "Running"
    assert status["ip"] == "100.121.112.23"

    not_running = ts.TailscaleService(
        platform="linux",
        cli_finder=lambda: "/usr/bin/tailscale",
        run=lambda args, timeout: FakeCompleted(b"failed to connect to local tailscaled", 1),
    )
    assert not_running.status()["state"] == "NotRunning"


class FakeProcess:
    def __init__(self, output: bytes) -> None:
        import io

        self.stdout = io.BytesIO(output)
        self._done = False

    def poll(self):
        return None

    def kill(self) -> None:
        self._done = True


def test_connect_returns_the_sign_in_page() -> None:
    import json

    launched: list[list[str]] = []

    def popen(args, **kwargs):
        launched.append(args)
        return FakeProcess(b"\nTo authenticate, visit:\n\n\thttps://login.tailscale.com/a/abc123\n\n")

    service = ts.TailscaleService(
        platform="linux",
        cli_finder=lambda: "/usr/bin/tailscale",
        run=lambda args, timeout: FakeCompleted(json.dumps({"BackendState": "NeedsLogin"}).encode()),
        popen=popen,
        sleep=lambda seconds: None,
    )
    result = service.connect()
    assert result["auth_url"] == "https://login.tailscale.com/a/abc123"
    assert launched == [["/usr/bin/tailscale", "up"]]


def test_connect_when_already_running_does_nothing() -> None:
    import json

    service = ts.TailscaleService(
        platform="linux",
        cli_finder=lambda: "/usr/bin/tailscale",
        run=lambda args, timeout: FakeCompleted(json.dumps(STATUS_RUNNING).encode()),
        popen=lambda *a, **k: pytest.fail("should not start a sign-in"),
    )
    assert service.connect() == {"state": "Running", "auth_url": None, "message": ""}


async def test_tailscale_endpoints(tmp_path: Path) -> None:
    import json

    app, _ = build_app(tmp_path)
    app.state.tailscale = ts.TailscaleService(
        platform="win32",
        cli_finder=lambda: r"C:\Program Files\Tailscale\tailscale.exe",
        run=lambda args, timeout: FakeCompleted(json.dumps(STATUS_RUNNING).encode()),
    )
    async with client_for(app) as client:
        status = (await client.get("/api/mobile/tailscale")).json()
        assert status["state"] == "Running"
        assert status["url"] == "http://100.121.112.23:8000"
        assert status["account"] == "someone@example.com"
        assert status["links"]["ios"] == ts.IOS_APP_URL
    pytest.importorskip("segno")
    async with client_for(app) as client:
        qr = await client.get("/api/mobile/qr.svg", params={"target": "tailscale"})
        assert qr.status_code == 200

