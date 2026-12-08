#!/usr/bin/env python3
"""Offline console preflight and deployment helper for HYA switch clusters."""

from __future__ import annotations

import argparse
import ipaddress
import getpass
import json
import re
import shutil
import sys
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


ROOT = Path(__file__).resolve().parent
APP_DATA_DIR = (
    Path.home() / "Documents" / "HYA Switch Deploy"
    if getattr(sys, "frozen", False)
    else ROOT
)
DEFAULT_INVENTORY = APP_DATA_DIR / "inventory.json"
REPORT_DIR = APP_DATA_DIR / "reports"
STATE_FILE = APP_DATA_DIR / "deployment_state.json"
EXAMPLE_INVENTORY = Path(getattr(sys, "_MEIPASS", ROOT)) / "inventory.example.json"


def initialize_app_data() -> None:
    APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not DEFAULT_INVENTORY.exists() and EXAMPLE_INVENTORY.exists():
        shutil.copyfile(EXAMPLE_INVENTORY, DEFAULT_INVENTORY)

PROFILES: dict[str, dict[str, Any]] = {
    "C9500-48Y4C": {
        "role": "core",
        "svl_ports": (49, 50),
        "dad_port": 48,
    },
    "C9500-24Y4C": {
        "role": "server",
        "svl_ports": (25, 26),
        "dad_port": 24,
    },
    "C9300L-24P": {
        "role": "access",
        "uplinks": ("Gi1/0/24", "Gi2/0/24"),
    },
}

IOS_IFACE_RE = re.compile(
    r"^\s*((?:HundredGigE|Hu|TwentyFiveGigE|Twe|TenGigabitEthernet|Te|"
    r"GigabitEthernet|Gi)\d+(?:/\d+){1,2})\s+",
    re.IGNORECASE | re.MULTILINE,
)
PROMPT_RE = re.compile(r"(?m)(?:^|\r?\n)[^\r\n]{0,100}[>#]\s*$")
AUTH_RE = re.compile(r"(?i)(username|login|password)\s*:\s*$")
CLI_ERROR_RE = re.compile(
    r"(?im)^\s*(?:%\s*(?:invalid|incomplete|ambiguous|authorization|error)|"
    r"command rejected|error:)",
)


class AppError(Exception):
    pass


@dataclass
class DeviceFacts:
    pid: str | None
    serials: list[str]
    ios_xe: str | None
    interfaces: list[str]
    oob_ip: str | None = None
    oob_up_up: bool | None = None
    ssh_v2_enabled: bool | None = None
    port_observations: dict[str, dict[str, Any]] | None = None


def load_inventory(path: Path) -> list[dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise AppError(f"Không tìm thấy inventory: {path}") from exc
    except json.JSONDecodeError as exc:
        raise AppError(f"Inventory JSON không hợp lệ: {exc}") from exc

    if not isinstance(data, dict) or data.get("version") != 1:
        raise AppError("Inventory cần là object JSON có version: 1.")
    clusters = data.get("clusters")
    if not isinstance(clusters, list) or not clusters:
        raise AppError("Inventory cần có danh sách clusters không rỗng.")

    seen: set[str] = set()
    access_clusters: list[dict[str, Any]] = []
    for index, cluster in enumerate(clusters, start=1):
        if not isinstance(cluster, dict):
            raise AppError(f"clusters[{index}] phải là object.")
        for field in ("id", "name", "role", "model"):
            if not isinstance(cluster.get(field), str) or not cluster[field].strip():
                raise AppError(f"clusters[{index}] thiếu trường {field}.")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", cluster["id"]):
            raise AppError(f"Cụm tại vị trí {index}: id chỉ được gồm chữ, số, dấu chấm, gạch dưới hoặc gạch ngang.")
        cluster_id_key = cluster["id"].casefold()
        if cluster_id_key in seen:
            raise AppError(f"ID cụm bị trùng: {cluster['id']}.")
        seen.add(cluster_id_key)
        if "enabled" in cluster and not isinstance(cluster["enabled"], bool):
            raise AppError(f"Cụm {cluster['id']}: enabled phải là true hoặc false.")
        expected_serials = cluster.get("expected_serials", [])
        if (
            not isinstance(expected_serials, list)
            or any(not isinstance(serial, str) or not serial.strip() for serial in expected_serials)
            or len({serial.upper() for serial in expected_serials}) != len(expected_serials)
        ):
            raise AppError(f"Cụm {cluster['id']}: expected_serials phải là danh sách serial duy nhất dạng text.")
        profile = PROFILES.get(cluster["model"])
        if not profile:
            raise AppError(f"Model chưa có profile: {cluster['model']}.")
        if cluster["role"] != profile["role"]:
            raise AppError(
                f"Cụm {cluster['id']}: vai trò {cluster['role']} không khớp "
                f"model {cluster['model']} (vai trò {profile['role']})."
            )
        if cluster.get("enabled", True) is True and len(expected_serials) != 2:
            raise AppError(f"Cụm {cluster['id']}: cụm đang bật cần đúng hai serial thiết bị đã kiểm kê.")
        if cluster["model"] == "C9300L-24P":
            access_clusters.append(cluster)
            ip = cluster.get("vlan1000_ip")
            if not isinstance(ip, str) or not re.fullmatch(
                r"10\.17\.196\.(?:105|106|107)", ip
            ):
                raise AppError(
                    f"Cụm {cluster['id']}: vlan1000_ip phải thuộc dải đã duyệt "
                    "10.17.196.105–10.17.196.107."
                )
            vlans = cluster.get("approved_vlans", [1000])
            if (
                not isinstance(vlans, list)
                or 1000 not in vlans
                or any(not isinstance(v, int) or isinstance(v, bool) or not 1 <= v <= 4094 for v in vlans)
            ):
                raise AppError(
                    f"Cụm {cluster['id']}: approved_vlans phải là danh sách VLAN "
                    "số hợp lệ và luôn có VLAN 1000."
                )
    if len(access_clusters) > 3:
        raise AppError("Profile access hiện chỉ cấp tối đa ba IP trong dải HYA .105–.107.")
    for offset, cluster in enumerate(access_clusters, start=105):
        expected_ip = f"10.17.196.{offset}"
        if cluster["vlan1000_ip"] != expected_ip:
            raise AppError(
                f"Thứ tự inventory yêu cầu access #{offset - 104} dùng {expected_ip}; "
                f"cụm {cluster['id']} đang dùng {cluster['vlan1000_ip']}."
            )
    return clusters


def get_cluster(clusters: list[dict[str, Any]], cluster_id: str) -> dict[str, Any]:
    for cluster in clusters:
        if cluster["id"] == cluster_id:
            return cluster
    raise AppError(f"Không có cụm {cluster_id} trong inventory.")


def parse_facts(version_output: str, inventory_output: str, interfaces_output: str,
                oob_output: str = "", ssh_output: str = "",
                transceiver_outputs: dict[str, str] | None = None) -> DeviceFacts:
    combined = f"{version_output}\n{inventory_output}"
    pids = re.findall(r"\bPID:\s*([A-Z0-9][A-Z0-9-]+)", combined, re.IGNORECASE)
    if not pids:
        pids = re.findall(
            r"\b(C9500-(?:24Y4C|48Y4C)|C9300L-24P)\b", combined, re.IGNORECASE
        )
    device_pid = next((p.upper() for p in pids if p.upper() in PROFILES), None)

    blocks = re.split(r"(?=^NAME:)", inventory_output, flags=re.MULTILINE)
    serials: list[str] = []
    for block in blocks:
        name_match = re.search(r"(?im)^NAME:\s*[\"]?([^\",\r\n]+)", block)
        serial_match = re.search(r"\bSN:\s*([A-Z0-9]+)", block, re.IGNORECASE)
        if (
            name_match
            and serial_match
            and re.search(r"(?i)\b(?:chassis|switch(?:\s*\d+)?)\b", name_match.group(1))
        ):
            serials.append(serial_match.group(1))
    if not serials:
        serials = re.findall(
            r"(?im)^\s*Processor board ID\s+([A-Z0-9]+)\s*$", version_output
        )
    serials = list(dict.fromkeys(s.upper() for s in serials))

    version_match = re.search(
        r"(?i)\bVersion\s+([0-9]+\.[0-9]+(?:\.[0-9A-Za-z()._-]+)+)",
        version_output,
    )
    ios_xe = version_match.group(1) if version_match else None

    interfaces = list(dict.fromkeys(IOS_IFACE_RE.findall(interfaces_output)))
    oob_match = re.search(
        r"(?im)^\s*(?:GigabitEthernet|Gi)0/0\s+(\d{1,3}(?:\.\d{1,3}){3})\s+",
        oob_output,
    )
    oob_status = bool(re.search(
        r"(?im)^\s*(?:GigabitEthernet|Gi)0/0\s+\d{1,3}(?:\.\d{1,3}){3}\s+\S+\s+\S+\s+up\s+up\s*$",
        oob_output,
    ))
    ssh_enabled = bool(re.search(r"(?i)SSH Enabled\s*-\s*version 2(?:\.0)?", ssh_output))
    inventory_pids: dict[str, str] = {}
    for block in re.split(r"(?=^NAME:)", inventory_output, flags=re.MULTILINE):
        name_match = re.search(r"(?im)^NAME:\s*[\"]?([^\",\r\n]+)", block)
        pid_match = re.search(r"\bPID:\s*([A-Z0-9][A-Z0-9-]+)", block, re.IGNORECASE)
        if name_match and pid_match:
            iface_match = re.search(
                r"(?:HundredGigE|Hu|TwentyFiveGigE|Twe|TenGigabitEthernet|Te|"
                r"GigabitEthernet|Gi)\d+(?:/\d+){1,2}",
                name_match.group(1), re.IGNORECASE,
            )
            if iface_match:
                inventory_pids[normalize_iface(iface_match.group(0))] = pid_match.group(1).upper()
    observations: dict[str, dict[str, Any]] = {}
    for iface, output in (transceiver_outputs or {}).items():
        rate = re.search(
            r"(?i)(?:nominal\s*(?:bit\s*)?rate|nominal\s*bitrate)\s*(?:is|:)?\s*"
            r"([0-9]+(?:\.[0-9]+)?)\s*(Mbps|Mbit/s|Gbps|Gb/s)", output,
        )
        speed_gbps: float | None = None
        if rate:
            value = float(rate.group(1))
            speed_gbps = value / 1000 if rate.group(2).lower() in ("mbps", "mbit/s") else value
        part_match = re.search(r"(?im)^\s*(?:Vendor Part Number|Part Number)\s*(?:is|:)?\s*(\S+)", output)
        transceiver_pid = inventory_pids.get(normalize_iface(iface))
        observations[iface] = {
            "transceiver_pid": transceiver_pid or (part_match.group(1).upper() if part_match else None),
            "nominal_speed_gbps": speed_gbps,
        }
    return DeviceFacts(
        pid=device_pid,
        serials=serials,
        ios_xe=ios_xe,
        interfaces=interfaces,
        oob_ip=oob_match.group(1) if oob_match else None,
        oob_up_up=oob_status,
        ssh_v2_enabled=ssh_enabled,
        port_observations=observations,
    )


def validate_device(cluster: dict[str, Any], facts: DeviceFacts) -> list[str]:
    errors: list[str] = []
    expected_model = cluster["model"]
    profile = PROFILES[expected_model]
    if facts.pid is None:
        errors.append("Không đọc được PID đầy đủ từ show version/show inventory.")
    elif facts.pid != expected_model:
        errors.append(f"PID thực tế {facts.pid} khác model inventory {expected_model}.")
    if not facts.serials:
        errors.append("Không đọc được serial thiết bị.")
    expected_serials = cluster.get("expected_serials", [])
    # Each C9500 chassis is staged through its own console before the pair is formed.
    # For access, both stack members should appear in the inventory output.
    if expected_serials and expected_model == "C9300L-24P":
        actual = {serial.upper() for serial in facts.serials}
        wanted = {serial.upper() for serial in expected_serials}
        if wanted != actual:
            missing = sorted(wanted - actual)
            unexpected = sorted(actual - wanted)
            if missing:
                errors.append("Thiếu serial dự kiến: " + ", ".join(missing) + ".")
            if unexpected:
                errors.append("Có serial member không nằm trong inventory: " + ", ".join(unexpected) + ".")
    elif expected_serials and expected_model.startswith("C9500-"):
        actual = {serial.upper() for serial in facts.serials}
        if not actual.intersection(serial.upper() for serial in expected_serials):
            errors.append("Serial chassis thực tế không thuộc cặp C9500 trong inventory.")
    if not facts.ios_xe:
        errors.append("Không đọc được phiên bản IOS XE.")

    if expected_model.startswith("C9500-"):
        wanted = (*profile["svl_ports"], profile["dad_port"])
        resolved: dict[int, str] = {}
        for port_no in wanted:
            matches = [name for name in facts.interfaces if re.search(rf"/{port_no}$", name)]
            if not matches:
                errors.append(f"Thiếu interface vật lý có số cổng /{port_no} trong show interfaces status.")
            elif len(matches) == 1:
                resolved[port_no] = matches[0]
            else:
                errors.append(f"Có nhiều interface cùng số cổng /{port_no}; không phân giải được duy nhất.")
        for port_no in profile["svl_ports"]:
            iface = resolved.get(port_no, "")
            if not normalize_iface(iface).startswith("hu"):
                errors.append(f"Interface SVL {iface or f'/{port_no}'} không phải cổng HundredGigabitEthernet theo profile.")
        dad_iface = resolved.get(profile["dad_port"], "")
        if not normalize_iface(dad_iface).startswith("twe"):
            errors.append(f"Interface DAD {dad_iface or f'/{profile['dad_port']}'} không phải cổng TwentyFiveGigabitEthernet theo profile.")
        approved = cluster.get("approved_transceivers", {})
        port_observations = facts.port_observations or {}
        for port_no in wanted:
            allowed = approved.get(str(port_no), []) if isinstance(approved, dict) else []
            if not isinstance(allowed, list) or not allowed:
                errors.append(f"Inventory chưa có danh sách transceiver PID được duyệt cho cổng /{port_no}.")
                continue
            iface = resolved.get(port_no)
            observation = next(
                (value for name, value in port_observations.items()
                 if iface and normalize_iface(name) == normalize_iface(iface)),
                None,
            )
            if not observation:
                errors.append(f"Chưa đọc được transceiver trên interface {iface or f'/{port_no}'}.")
                continue
            transceiver_pid = observation.get("transceiver_pid")
            if not transceiver_pid:
                errors.append(f"Không đọc được transceiver PID trên interface {iface}.")
            elif transceiver_pid not in [str(item).upper() for item in allowed]:
                errors.append(
                    f"Transceiver {transceiver_pid} trên {iface} không thuộc danh sách được duyệt."
                )
            expected_speed = 25 if port_no == profile["dad_port"] else 100
            actual_speed = observation.get("nominal_speed_gbps")
            if actual_speed is None:
                errors.append(f"Không đọc được nominal speed của transceiver trên {iface}.")
            elif round(float(actual_speed)) != expected_speed:
                errors.append(
                    f"Transceiver trên {iface} có nominal speed {actual_speed:g}G; "
                    f"profile yêu cầu {expected_speed}G."
                )
    else:
        normalized = {normalize_iface(name) for name in facts.interfaces}
        for iface in profile["uplinks"]:
            if normalize_iface(iface) not in normalized:
                errors.append(f"Thiếu uplink bắt buộc {iface} trong show interfaces status.")
    return errors


def normalize_iface(name: str) -> str:
    aliases = {
        "gigabitethernet": "gi",
        "hundredgige": "hu",
        "twentyfivegige": "twe",
        "tengigabitethernet": "te",
    }
    lowered = name.lower()
    for long_name, short_name in aliases.items():
        if lowered.startswith(long_name):
            return short_name + lowered[len(long_name):]
    return lowered


def resolved_sv_interfaces(cluster: dict[str, Any], facts: DeviceFacts) -> tuple[str, str, str]:
    profile = PROFILES[cluster["model"]]
    by_number: dict[int, list[str]] = {}
    for name in facts.interfaces:
        match = re.search(r"/(\d+)$", name)
        if match:
            by_number.setdefault(int(match.group(1)), []).append(name)
    results: list[str] = []
    for number in (*profile["svl_ports"], profile["dad_port"]):
        candidates = by_number.get(number, [])
        if len(candidates) != 1:
            raise AppError(
                f"Không phân giải duy nhất được interface số {number}: {candidates or 'không có'}"
            )
        results.append(candidates[0])
    return results[0], results[1], results[2]


def access_config_plan(cluster: dict[str, Any]) -> list[str]:
    vlans = sorted(set(cluster.get("approved_vlans", [1000])))
    vlan_list = ",".join(str(v) for v in vlans)
    ip = cluster["vlan1000_ip"]
    return [
        "configure terminal",
        "ip default-gateway 10.17.196.1",
        "port-channel load-balance src-dst-ip",
        "vlan 1000",
        "exit",
        "interface Vlan1000",
        f"ip address {ip} 255.255.255.0",
        "no shutdown",
        "exit",
        "interface GigabitEthernet0/0",
        "vrf forwarding Mgmt-vrf",
        "ip address dhcp",
        "no shutdown",
        "exit",
        "ip ssh version 2",
        "line vty 0 15",
        "login local",
        "transport input ssh",
        "exit",
        "interface Gi1/0/24",
        "switchport mode trunk",
        f"switchport trunk allowed vlan {vlan_list}",
        "channel-group 1 mode active",
        "no shutdown",
        "exit",
        "interface Gi2/0/24",
        "switchport mode trunk",
        f"switchport trunk allowed vlan {vlan_list}",
        "channel-group 1 mode active",
        "no shutdown",
        "exit",
        "interface Port-channel1",
        "switchport mode trunk",
        f"switchport trunk allowed vlan {vlan_list}",
        "no shutdown",
        "end",
        "write memory",
    ]


def parse_trunk_allowed_vlans(output: str, port_channel: str = "Po1") -> set[int] | None:
    """Read the allowed-VLAN row from `show interfaces trunk`; return None if absent/invalid."""
    match = re.search(r"(?im)^\s*Port Vlans allowed on trunk\s*$", output)
    if not match:
        return None
    section = output[match.end():]
    active_header = re.search(r"(?im)^\s*Port Vlans allowed and active", section)
    if active_header:
        section = section[:active_header.start()]
    row = re.search(rf"(?im)^\s*{re.escape(port_channel)}\s+([0-9,-]+)\s*$", section)
    if not row:
        return None
    result: set[int] = set()
    for item in row.group(1).split(","):
        if not item:
            return None
        if "-" in item:
            parts = item.split("-")
            if len(parts) != 2 or not all(part.isdigit() for part in parts):
                return None
            start, end = map(int, parts)
            if start > end or start < 1 or end > 4094:
                return None
            result.update(range(start, end + 1))
        elif item.isdigit() and 1 <= int(item) <= 4094:
            result.add(int(item))
        else:
            return None
    return result


def svl_config_plan(cluster: dict[str, Any], facts: DeviceFacts) -> list[str]:
    domain = cluster.get("sv_domain_id")
    if not isinstance(domain, int) or isinstance(domain, bool) or not 1 <= domain <= 255:
        raise AppError(
            f"Cụm {cluster['id']} cần sv_domain_id đã được HYA duyệt (1–255) trước khi tạo plan."
        )
    svl1, svl2, dad = resolved_sv_interfaces(cluster, facts)
    return [
        "configure terminal",
        "stackwise-virtual",
        f"domain {domain}",
        "exit",
        f"interface {svl1}",
        "stackwise-virtual link 1",
        "exit",
        f"interface {svl2}",
        "stackwise-virtual link 2",
        "exit",
        f"interface {dad}",
        "stackwise-virtual dual-active-detection",
        "exit",
        "interface GigabitEthernet0/0",
        "vrf forwarding Mgmt-vrf",
        "ip address dhcp",
        "no shutdown",
        "exit",
        "ip ssh version 2",
        "line vty 0 15",
        "login local",
        "transport input ssh",
        "exit",
        "end",
        "write memory",
        "! Reboot this chassis only after both pair members have the matching staged configuration.",
    ]


class SerialConsole:
    """Minimal interactive console transport; credentials are requested but never persisted."""

    def __init__(
        self,
        port: str,
        baudrate: int = 9600,
        input_provider: Callable[[str, bool], str | None] | None = None,
        progress_callback: Callable[[str], None] | None = None,
    ):
        try:
            import serial  # type: ignore[import-not-found]
        except ImportError as exc:
            raise AppError("Thiếu pyserial. Cài dependencies bằng: python -m pip install -r requirements.txt") from exc
        try:
            self.serial = serial.Serial(port, baudrate=baudrate, timeout=0.2, write_timeout=2)
        except Exception as exc:  # pyserial raises platform-specific errors
            raise AppError(f"Không mở được cổng console {port}: {exc}") from exc
        self.port = port
        self.input_provider = input_provider
        self.progress_callback = progress_callback

    def _ask(self, prompt: str, password: bool = False) -> str:
        if self.input_provider:
            result = self.input_provider(prompt, password)
            if result is None:
                raise AppError("Đã hủy nhập thông tin console.")
            return result
        return getpass.getpass(prompt) if password else input(prompt)

    def close(self) -> None:
        self.serial.close()

    def _read_until_state(self, timeout: float = 15) -> tuple[str, str]:
        chunks = bytearray()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            waiting = max(1, min(4096, self.serial.in_waiting or 1))
            chunks.extend(self.serial.read(waiting))
            text = chunks.decode("utf-8", errors="replace").replace("\x00", "")
            if re.search(r"(?i)press\s+return\s+to\s+get\s+started", text):
                return text, "wake"
            if re.search(r"(?i)(?:username|login|password)\s*:\s*$", text):
                return text, "auth"
            if PROMPT_RE.search(text):
                return text, "prompt"
            if "--More--" in text:
                self.serial.write(b" ")
                chunks = bytearray(text.replace("--More--", "").encode("utf-8", errors="ignore"))
        raise AppError("Hết thời gian chờ phản hồi console; kiểm tra cáp, baud rate và trạng thái switch.")

    def connect_and_enable(self) -> None:
        self.serial.write(b"\r\n")
        for _ in range(4):
            response, state = self._read_until_state(timeout=12)
            if state == "wake":
                self.serial.write(b"\r\n")
                continue
            if state == "prompt":
                if re.search(r"(?m)[>#]\s*$", response) and not re.search(r"(?m)#\s*$", response):
                    self._enable()
                return
            if re.search(r"(?i)username|login\s*:\s*$", response):
                username = self._ask("Tên đăng nhập console:")
                self.serial.write(username.encode() + b"\r\n")
                response, state = self._read_until_state(timeout=12)
            if state == "auth" and re.search(r"(?i)password\s*:\s*$", response):
                password = self._ask("Mật khẩu console:", password=True)
                self.serial.write(password.encode() + b"\r\n")
                response, state = self._read_until_state(timeout=12)
                if state == "auth":
                    raise AppError("Đăng nhập console chưa thành công; xác thực lại bằng terminal ngoài app.")
                if re.search(r"(?m)>\s*$", response):
                    self._enable()
                return
        raise AppError("Không xác định được prompt CLI; hãy đăng nhập thủ công rồi chạy lại.")

    def _enable(self) -> None:
        self.serial.write(b"enable\r\n")
        response, state = self._read_until_state(timeout=10)
        if state == "auth" and re.search(r"(?i)password\s*:\s*$", response):
            password = self._ask("Enable password:", password=True)
            self.serial.write(password.encode() + b"\r\n")
            response, state = self._read_until_state(timeout=10)
        if state != "prompt" or not re.search(r"(?m)#\s*$", response):
            raise AppError("Không vào được privileged EXEC (#); không tiếp tục cấu hình.")

    def command(self, command: str, timeout: float = 20) -> str:
        if self.progress_callback:
            self.progress_callback(f"Đang chạy: {command}")
        self.serial.write(command.encode("ascii", errors="strict") + b"\r\n")
        response, state = self._read_until_state(timeout=timeout)
        if state != "prompt":
            raise AppError(f"Không nhận được prompt sau lệnh {command!r}.")
        if CLI_ERROR_RE.search(response):
            raise AppError(f"Switch báo lỗi CLI khi chạy lệnh: {command}")
        return response


def discover_ports() -> list[str]:
    try:
        from serial.tools import list_ports  # type: ignore[import-not-found]
    except ImportError as exc:
        raise AppError("Thiếu pyserial. Cài dependencies bằng: python -m pip install -r requirements.txt") from exc
    return sorted(port.device for port in list_ports.comports())


def choose_port(explicit: str | None) -> str:
    if explicit:
        return explicit
    ports = discover_ports()
    if not ports:
        raise AppError("Không phát hiện cổng serial. Kiểm tra adapter USB-console và driver.")
    if len(ports) == 1:
        print(f"Tự chọn cổng console duy nhất: {ports[0]}")
        return ports[0]
    print("Có nhiều cổng console; chọn thủ công:")
    for index, port in enumerate(ports, 1):
        print(f"  {index}. {port}")
    while True:
        choice = input("Số cổng: ").strip()
        if choice.isdigit() and 1 <= int(choice) <= len(ports):
            return ports[int(choice) - 1]
        print("Lựa chọn không hợp lệ.")


def collect_facts(console: SerialConsole, cluster: dict[str, Any]) -> DeviceFacts:
    console.command("terminal length 0")
    version = console.command("show version")
    inventory = console.command("show inventory")
    interfaces = console.command("show interfaces status")
    oob = console.command("show ip interface brief vrf Mgmt-vrf")
    ssh = console.command("show ip ssh")
    transceiver_outputs: dict[str, str] = {}
    if cluster["model"].startswith("C9500-"):
        facts = parse_facts(version, inventory, interfaces, oob, ssh)
        profile = PROFILES[cluster["model"]]
        for port_no in (*profile["svl_ports"], profile["dad_port"]):
            matches = [name for name in facts.interfaces if re.search(rf"/{port_no}$", name)]
            if len(matches) == 1:
                iface = matches[0]
                transceiver_outputs[iface] = console.command(
                    f"show interfaces {iface} transceiver detail"
                )
        return parse_facts(version, inventory, interfaces, oob, ssh, transceiver_outputs)
    return parse_facts(version, inventory, interfaces, oob, ssh)


def fact_summary(facts: DeviceFacts) -> dict[str, Any]:
    return asdict(facts)


def save_report(cluster: dict[str, Any], port: str, facts: DeviceFacts | None,
                errors: list[str], outcome: str, steps: list[str] | None = None) -> Path:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    record = {
        "timestamp_utc": now.isoformat(),
        "cluster_id": cluster["id"],
        "cluster_name": cluster["name"],
        "port": port,
        "outcome": outcome,
        "device": fact_summary(facts) if facts else None,
        "steps": steps or [],
        "errors": errors,
        "credentials_recorded": False,
    }
    path = REPORT_DIR / f"{now.strftime('%Y%m%dT%H%M%S%fZ')}_{cluster['id']}.json"
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def load_state() -> dict[str, Any]:
    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"version": 1, "clusters": {}}
    except json.JSONDecodeError as exc:
        raise AppError(f"deployment_state.json không hợp lệ: {exc}") from exc
    if not isinstance(state, dict) or state.get("version") != 1 or not isinstance(state.get("clusters"), dict):
        raise AppError("deployment_state.json có schema không hợp lệ.")
    for cluster_id, cluster_state in state["clusters"].items():
        if not isinstance(cluster_id, str) or not isinstance(cluster_state, dict):
            raise AppError("deployment_state.json có schema không hợp lệ.")
        staged = cluster_state.get("staged", {})
        if not isinstance(staged, dict) or any(
            not isinstance(serial, str) or not isinstance(row, dict)
            for serial, row in staged.items()
        ):
            raise AppError("deployment_state.json có schema không hợp lệ.")
    return state


def save_state(state: dict[str, Any]) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def verify_svl_output(
    cluster: dict[str, Any],
    state: dict[str, Any],
    facts: DeviceFacts,
    switch_output: str,
    sv_output: str,
    link_output: str,
    dad_output: str,
) -> list[str]:
    """Validate read-only post-reboot checks against Cisco IOS XE show output."""
    errors: list[str] = []
    expected = [str(serial).upper() for serial in cluster.get("expected_serials", [])]
    staged = state.get("clusters", {}).get(cluster["id"], {}).get("staged", {})
    staged_by_serial = {str(serial).upper(): item for serial, item in staged.items()}
    if len(expected) != 2 or not set(expected).issubset(staged_by_serial):
        errors.append("Cần stage đủ hai chassis trong inventory trước khi nghiệm thu SVL.")
    else:
        staged_rows = [staged_by_serial[serial] for serial in expected]
        versions = {row.get("ios_xe") for row in staged_rows}
        domains = {row.get("sv_domain_id") for row in staged_rows}
        models = {row.get("model") for row in staged_rows}
        if len(versions) != 1 or None in versions:
            errors.append("Hai chassis đã stage không ghi nhận cùng phiên bản IOS XE.")
        if domains != {cluster.get("sv_domain_id")}:
            errors.append("Domain ID trong trạng thái stage không khớp inventory.")
        if models != {cluster["model"]}:
            errors.append("Model trong trạng thái stage không khớp inventory.")
        if facts.ios_xe not in versions:
            errors.append("Phiên bản IOS XE sau reboot khác phiên bản đã stage.")

    if facts.pid != cluster["model"]:
        errors.append(f"PID thực tế {facts.pid or 'không đọc được'} không khớp {cluster['model']}.")
    actual_serials = {serial.upper() for serial in facts.serials}
    if set(expected) != actual_serials:
        errors.append("Serial sau reboot không khớp chính xác cặp chassis trong inventory.")

    domain = cluster.get("sv_domain_id")
    domain_match = re.search(r"(?im)^\s*Domain Number\s*:\s*(\d+)\s*$", sv_output)
    if not re.search(r"(?i)Stackwise Virtual\s*:\s*Enabled", sv_output):
        errors.append("show stackwise-virtual chưa xác nhận StackWise Virtual đang Enabled.")
    if not domain_match or int(domain_match.group(1)) != domain:
        errors.append("Domain Number trong show stackwise-virtual không khớp inventory.")

    switch_rows: dict[int, tuple[str, str]] = {}
    for line in switch_output.splitlines():
        match = re.match(r"^\s*\*?\s*([12])\s+(Active|Standby)\b.*?\b(Ready|Provisioned|Removed)\s*$", line, re.I)
        if match:
            switch_rows[int(match.group(1))] = (match.group(2).title(), match.group(3).title())
    if set(switch_rows) != {1, 2} or {row[0] for row in switch_rows.values()} != {"Active", "Standby"}:
        errors.append("show switch chưa xác nhận đủ switch 1/2 với một Active và một Standby.")
    elif any(row[1] != "Ready" for row in switch_rows.values()):
        errors.append("Một member trong show switch chưa ở trạng thái Ready.")

    profile = PROFILES[cluster["model"]]
    link_rows: dict[int, set[int]] = {1: set(), 2: set()}
    for line in link_output.splitlines():
        match = re.match(
            r"^\s*([12])\s+1\s+([A-Za-z][A-Za-z0-9/-]+)\s+([UD])\s+([A-Za-z])\s*$",
            line,
        )
        if not match:
            continue
        switch_no, interface, link_status, protocol_status = match.groups()
        normalized = normalize_iface(interface)
        port_match = re.search(r"/(\d+)$", normalized)
        member_match = re.search(r"(?:hu|twe|te|gi)([12])(?:/|$)", normalized)
        if (
            port_match
            and member_match
            and int(member_match.group(1)) == int(switch_no)
            and int(port_match.group(1)) in profile["svl_ports"]
            and link_status == "U"
            and protocol_status == "R"
        ):
            link_rows[int(switch_no)].add(int(port_match.group(1)))
    wanted_links = set(profile["svl_ports"])
    if any(link_rows[number] != wanted_links for number in (1, 2)):
        errors.append("SVL chưa có đủ hai cổng profile ở trạng thái Up/Ready trên cả hai switch.")

    dad_rows: dict[int, tuple[int, str]] = {}
    for line in dad_output.splitlines():
        match = re.match(r"^\s*([12])\s+([A-Za-z][A-Za-z0-9/-]+)\s+(up|down)\s*$", line, re.I)
        if not match:
            continue
        switch_no, interface, status = match.groups()
        normalized = normalize_iface(interface)
        port_match = re.search(r"/(\d+)$", normalized)
        member_match = re.search(r"(?:hu|twe|te|gi)([12])(?:/|$)", normalized)
        if port_match and member_match and int(member_match.group(1)) == int(switch_no):
            dad_rows[int(switch_no)] = (int(port_match.group(1)), status.lower())
    if set(dad_rows) != {1, 2} or any(
        port != profile["dad_port"] or status != "up" for port, status in dad_rows.values()
    ):
        errors.append("DAD chưa xác nhận đúng cổng profile ở trạng thái up trên cả hai switch.")
    if not facts.oob_ip:
        errors.append("Chưa đọc được IP DHCP trên GigabitEthernet0/0 trong Mgmt-vrf.")
    elif facts.oob_up_up is not True:
        errors.append("GigabitEthernet0/0 trong Mgmt-vrf chưa ở trạng thái up/up.")
    if not facts.ssh_v2_enabled:
        errors.append("SSH phiên bản 2 chưa được xác nhận trên thiết bị.")
    return errors


def verify_svl(
    cluster: dict[str, Any],
    port: str,
    input_provider: Callable[[str, bool], str | None] | None = None,
    progress_callback: Callable[[str], None] | None = None,
) -> tuple[DeviceFacts | None, list[str], Path]:
    """Run read-only StackWise Virtual and OOB checks after the vendor reboots the pair."""
    state = load_state()
    console = SerialConsole(port, input_provider=input_provider, progress_callback=progress_callback)
    facts: DeviceFacts | None = None
    steps: list[str] = []
    errors: list[str] = []
    try:
        console.connect_and_enable()
        console.command("terminal length 0")
        facts = collect_facts(console, cluster)
        for command in (
            "show switch",
            "show stackwise-virtual",
            "show stackwise-virtual link",
            "show stackwise-virtual dual-active-detection",
        ):
            if progress_callback:
                progress_callback(f"Đang chạy: {command}")
            output = console.command(command)
            steps.append(command)
            if command == "show switch":
                switch_output = output
            elif command == "show stackwise-virtual":
                sv_output = output
            elif command == "show stackwise-virtual link":
                link_output = output
            else:
                dad_output = output
        errors = verify_svl_output(cluster, state, facts, switch_output, sv_output, link_output, dad_output)
        outcome = "svl_verified" if not errors else "svl_needs_review"
    except AppError as exc:
        errors = [str(exc)]
        outcome = "svl_check_failed"
    finally:
        console.close()
    report = save_report(cluster, port, facts, errors, outcome, steps)
    return facts, errors, report


def verify_ssh_login(ip_address: str, username: str, password: str, client_factory=None) -> None:
    """Authenticate over SSH using the operating-system known_hosts trust store."""
    try:
        ipaddress.ip_address(ip_address)
    except ValueError as exc:
        raise AppError("Địa chỉ OOB không phải IP hợp lệ.") from exc
    if not username or not re.fullmatch(r"[A-Za-z0-9_.-]{1,32}", username):
        raise AppError("Tên tài khoản SSH không hợp lệ.")
    if not password:
        raise AppError("Mật khẩu SSH không được để trống.")
    try:
        import paramiko  # type: ignore[import-not-found]
    except ImportError as exc:
        raise AppError("Thiếu Paramiko. Cài dependencies bằng: python -m pip install -r requirements.txt") from exc

    client = client_factory() if client_factory else paramiko.SSHClient()
    try:
        client.load_system_host_keys()
        client.set_missing_host_key_policy(paramiko.RejectPolicy())
        client.connect(
            hostname=ip_address,
            username=username,
            password=password,
            timeout=8,
            banner_timeout=8,
            auth_timeout=8,
            allow_agent=False,
            look_for_keys=False,
        )
    except paramiko.ssh_exception.BadHostKeyException as exc:
        raise AppError("SSH host key không khớp với known_hosts của hệ điều hành.") from exc
    except paramiko.ssh_exception.SSHException as exc:
        raise AppError(
            "Không xác thực được SSH. Kiểm tra host key trong known_hosts, đường mạng OOB, username và password."
        ) from exc
    except OSError as exc:
        raise AppError("Không kết nối được SSH tới IP OOB; kiểm tra route, firewall và dịch vụ SSH.") from exc
    finally:
        client.close()


def verify_ssh_oob(
    cluster: dict[str, Any],
    port: str,
    username: str,
    password: str,
    input_provider: Callable[[str, bool], str | None] | None = None,
    progress_callback: Callable[[str], None] | None = None,
    client_factory=None,
) -> tuple[DeviceFacts | None, list[str], Path]:
    """Read the current OOB address over console and verify a trusted SSH login."""
    facts: DeviceFacts | None = None
    errors: list[str] = []
    steps: list[str] = ["show ip interface brief vrf Mgmt-vrf", "show ip ssh"]
    console = SerialConsole(port, input_provider=input_provider, progress_callback=progress_callback)
    try:
        console.connect_and_enable()
        facts = collect_facts(console, cluster)
    except AppError as exc:
        errors.append(str(exc))
    finally:
        console.close()
    if not errors and facts:
        if facts.pid != cluster["model"]:
            errors.append(f"PID thực tế {facts.pid or 'không đọc được'} không khớp {cluster['model']}.")
        expected = {str(serial).upper() for serial in cluster.get("expected_serials", [])}
        actual = {serial.upper() for serial in facts.serials}
        if cluster["model"] == "C9300L-24P" and expected != actual:
            errors.append("Serial thiết bị qua console không khớp chính xác stack trong inventory.")
        elif expected and not expected.intersection(actual):
            errors.append("Serial thiết bị qua console không khớp inventory.")
        if not facts.oob_ip:
            errors.append("Chưa có IP DHCP để kiểm tra SSH OOB.")
        elif facts.oob_up_up is not True:
            errors.append("GigabitEthernet0/0 trong Mgmt-vrf chưa ở trạng thái up/up.")
        if not facts.ssh_v2_enabled:
            errors.append("SSH phiên bản 2 chưa được xác nhận trên thiết bị.")
        if not errors:
            try:
                verify_ssh_login(facts.oob_ip or "", username, password, client_factory)
                if progress_callback:
                    progress_callback("Đăng nhập SSH OOB thành công; thông tin xác thực không được lưu.")
            except AppError as exc:
                errors.append(str(exc))
    outcome = "ssh_oob_verified" if not errors else "ssh_oob_failed"
    report = save_report(cluster, port, facts, errors, outcome, steps)
    return facts, errors, report


def stage_svl(
    cluster: dict[str, Any],
    port: str,
    target_serial: str,
    confirmation: str | None = None,
    input_provider: Callable[[str, bool], str | None] | None = None,
    progress_callback: Callable[[str], None] | None = None,
) -> Path:
    expected = cluster.get("expected_serials", [])
    if cluster.get("enabled", True) is not True:
        raise AppError(f"Cụm {cluster['id']} đang disabled trong inventory.")
    if not isinstance(expected, list) or len(expected) != 2 or len(set(expected)) != 2:
        raise AppError("C9500 cần đúng hai serial chassis trong expected_serials trước khi stage.")
    if target_serial.upper() not in {str(serial).upper() for serial in expected}:
        raise AppError(f"Serial {target_serial} không thuộc cặp chassis trong inventory.")
    domain = cluster.get("sv_domain_id")
    if not isinstance(domain, int) or isinstance(domain, bool) or not 1 <= domain <= 255:
        raise AppError("Cần điền sv_domain_id đã được HYA duyệt trước khi stage.")

    facts, errors, preflight_report = run_preflight(
        cluster, port, input_provider=input_provider, progress_callback=progress_callback
    )
    if errors:
        raise AppError("Không stage vì preflight không đạt:\n- " + "\n- ".join(errors))
    if target_serial.upper() not in {serial.upper() for serial in facts.serials}:
        raise AppError(
            f"Cổng {port} đang kết nối serial {', '.join(facts.serials) or 'không rõ'}, "
            f"không phải chassis {target_serial}."
        )
    prior_cluster = load_state().get("clusters", {}).get(cluster["id"], {})
    for staged_serial, staged_row in prior_cluster.get("staged", {}).items():
        if staged_serial.upper() == target_serial.upper():
            continue
        mismatches = []
        if staged_row.get("model") != cluster["model"]:
            mismatches.append("model")
        if staged_row.get("ios_xe") != facts.ios_xe:
            mismatches.append("IOS XE")
        if staged_row.get("sv_domain_id") != domain:
            mismatches.append("domain ID")
        if mismatches:
            raise AppError(
                f"Chassis {staged_serial} đã stage khác {', '.join(mismatches)}; "
                "đồng bộ cặp trước khi stage chassis này."
            )
    if progress_callback:
        progress_callback(f"Preflight report: {preflight_report}")
    else:
        print(f"Preflight report: {preflight_report}")
        print("Lệnh sẽ stage trên chassis này:")
    plan = svl_config_plan(cluster, facts)
    if not progress_callback:
        for command in plan:
            print(f"  {command}")
    supplied_confirmation = confirmation
    if supplied_confirmation is None:
        supplied_confirmation = input(f"Nhập STAGE {cluster['id']} {target_serial} để tiếp tục: ").strip()
    if supplied_confirmation != f"STAGE {cluster['id']} {target_serial}":
        raise AppError("Đã hủy; chưa gửi lệnh cấu hình.")

    console = SerialConsole(port, input_provider=input_provider, progress_callback=progress_callback)
    steps: list[str] = []
    try:
        console.connect_and_enable()
        console.command("terminal length 0")
        current = collect_facts(console, cluster)
        current_errors = validate_device(cluster, current)
        if target_serial.upper() not in {serial.upper() for serial in current.serials}:
            current_errors.append(f"Serial {target_serial} không còn ở cổng {port}.")
        if current_errors:
            raise AppError("Thiết bị thay đổi hoặc không còn khớp preflight:\n- " + "\n- ".join(current_errors))
        for command in plan:
            if command.startswith("!"):
                continue
            try:
                console.command(command, timeout=45 if command == "write memory" else 20)
                steps.append(command)
            except AppError as exc:
                report = save_report(cluster, port, current, [str(exc)], "svl_stage_failed", steps)
                raise AppError(f"Stage dừng tại {command!r}. Báo cáo: {report}") from exc
        state = load_state()
        cluster_state = state["clusters"].setdefault(cluster["id"], {"staged": {}})
        canonical_serial = next(serial for serial in expected if serial.upper() == target_serial.upper())
        cluster_state["staged"][canonical_serial] = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "model": cluster["model"],
            "ios_xe": current.ios_xe,
            "sv_domain_id": domain,
            "report": preflight_report.name,
        }
        save_state(state)
        staged = {serial.upper() for serial in cluster_state["staged"]}
        if {serial.upper() for serial in expected}.issubset(staged):
            message = "Cả hai chassis đã stage. Vendor có thể reboot theo runbook HYA sau khi rà soát cáp và cấu hình hai đầu."
        else:
            remaining = [serial for serial in expected if serial.upper() not in staged]
            message = "Chassis đã stage. Còn chờ: " + ", ".join(remaining)
        if progress_callback:
            progress_callback(message)
        else:
            print(message)
        report = save_report(cluster, port, current, [], "svl_staged", steps)
        return report
    finally:
        console.close()


def run_preflight(
    cluster: dict[str, Any],
    port: str,
    input_provider: Callable[[str, bool], str | None] | None = None,
    progress_callback: Callable[[str], None] | None = None,
) -> tuple[DeviceFacts, list[str], Path]:
    console = SerialConsole(port, input_provider=input_provider, progress_callback=progress_callback)
    try:
        console.connect_and_enable()
        facts = collect_facts(console, cluster)
        errors = validate_device(cluster, facts)
        outcome = "preflight_passed" if not errors else "preflight_failed"
        report = save_report(cluster, port, facts, errors, outcome)
        return facts, errors, report
    finally:
        console.close()


def apply_access(
    cluster: dict[str, Any],
    facts: DeviceFacts,
    port: str,
    confirmation: str | None = None,
    input_provider: Callable[[str, bool], str | None] | None = None,
    progress_callback: Callable[[str], None] | None = None,
) -> Path:
    errors = validate_device(cluster, facts)
    if errors:
        raise AppError("Không áp cấu hình vì preflight không đạt:\n- " + "\n- ".join(errors))
    if cluster["model"] != "C9300L-24P":
        raise AppError("Lệnh apply hiện chỉ hỗ trợ profile C9300L access; C9500 đang ở chế độ plan theo chassis.")
    if cluster.get("enabled", True) is not True:
        raise AppError(f"Cụm {cluster['id']} đang disabled trong inventory; chưa được phép apply.")

    plan = access_config_plan(cluster)
    if not progress_callback:
        print("\nCấu hình sẽ áp:")
        for command in plan:
            print(f"  {command}")
    supplied_confirmation = confirmation
    if supplied_confirmation is None:
        supplied_confirmation = input(f"\nĐể áp lên {cluster['id']}, nhập APPLY {cluster['id']}: ").strip()
    if supplied_confirmation != f"APPLY {cluster['id']}":
        raise AppError("Đã hủy; chưa gửi lệnh cấu hình.")

    console = SerialConsole(port, input_provider=input_provider, progress_callback=progress_callback)
    steps: list[str] = []
    try:
        console.connect_and_enable()
        console.command("terminal length 0")
        # Re-read identity immediately before applying; do not rely on a stale preflight.
        current = collect_facts(console, cluster)
        errors = validate_device(cluster, current)
        if errors:
            raise AppError("Thiết bị thay đổi hoặc không còn khớp preflight:\n- " + "\n- ".join(errors))
        for command in plan:
            try:
                console.command(command, timeout=45 if command == "write memory" else 20)
                steps.append(command)
            except AppError as exc:
                report = save_report(cluster, port, current, [str(exc)], "apply_failed", steps)
                raise AppError(f"Cấu hình dừng tại bước {command!r}. Báo cáo: {report}") from exc

        # Read-back checks are limited to CLI state; a real SSH login still needs the HYA account.
        checks = [
            ("show ip interface brief vrf Mgmt-vrf", r"(?im)^\s*GigabitEthernet0/0\s+\S+\s+\S+\s+\S+\s+up\s+up\s*$"),
            ("show ip ssh", r"(?i)SSH Enabled\s*-\s*version 2\.0|SSH Enabled - version 2"),
            ("show switch", r"(?ms)(?=.*^\s*\*?\s*1\s+(?:Active|Standby|Member)\b[^\n]*\bReady\s*$)(?=.*^\s*\*?\s*2\s+(?:Active|Standby|Member)\b[^\n]*\bReady\s*$)"),
            ("show etherchannel summary", r"(?m)^\s*1\s+Po1\(SU\)\s+.*\bGi1/0/24\(P\).*\bGi2/0/24\(P\)"),
            ("show etherchannel load-balance", r"(?i)src-dst-ip"),
            ("show ip interface brief", r"(?im)^\s*Vlan1000\s+" + re.escape(cluster["vlan1000_ip"]) + r"\s+\S+\s+\S+\s+up\s+up\s*$"),
            ("show running-config | include ^ip default-gateway", r"(?m)^ip default-gateway 10\.17\.196\.1\s*$"),
            ("show interfaces trunk", None),
        ]
        failed_checks: list[str] = []
        for command, pattern in checks:
            output = console.command(command)
            steps.append(command)
            if command == "show interfaces trunk":
                actual_vlans = parse_trunk_allowed_vlans(output)
                expected_vlans = set(cluster.get("approved_vlans", [1000]))
                check_passed = actual_vlans == expected_vlans
            else:
                check_passed = bool(pattern and re.search(pattern, output))
            if not check_passed:
                failed_checks.append(command)
        if not failed_checks:
            ping = console.command("ping 10.17.196.1 source Vlan1000", timeout=20)
            steps.append("ping 10.17.196.1 source Vlan1000")
            if not re.search(r"Success rate is\s+100 percent", ping, re.IGNORECASE):
                failed_checks.append("ping 10.17.196.1 source Vlan1000")
        outcome = "apply_completed" if not failed_checks else "apply_needs_review"
        report = save_report(cluster, port, current, failed_checks, outcome, steps)
        if failed_checks:
            message = "Cấu hình đã gửi và lưu, nhưng read-back chưa đạt: " + ", ".join(failed_checks)
            if progress_callback:
                progress_callback(message)
            else:
                print(message)
        else:
            if progress_callback:
                progress_callback("Cấu hình và kiểm tra CLI đã đạt. Tiếp tục kiểm tra đăng nhập SSH OOB.")
            else:
                print("Cấu hình và kiểm tra CLI đã đạt. Tiếp tục kiểm tra đăng nhập SSH OOB.")
        return report
    except AppError:
        raise
    finally:
        console.close()


def print_clusters(clusters: list[dict[str, Any]]) -> None:
    print("Cụm trong inventory:")
    for cluster in clusters:
        print(f"  {cluster['id']}: {cluster['name']} — {cluster['role']} / {cluster['model']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="HYA offline switch console deployment helper")
    parser.add_argument("--inventory", type=Path, default=DEFAULT_INVENTORY,
                        help=f"đường dẫn inventory JSON (mặc định: {DEFAULT_INVENTORY.name})")
    subparsers = parser.add_subparsers(dest="action", required=True)
    subparsers.add_parser("clusters", help="liệt kê và xác thực inventory")
    subparsers.add_parser("ports", help="liệt kê cổng console khả dụng")
    preflight_parser = subparsers.add_parser("preflight", help="nhận diện switch qua console và ghi báo cáo")
    preflight_parser.add_argument("cluster_id")
    preflight_parser.add_argument("--port", help="cổng console; nếu bỏ trống app tự chọn/dò")
    plan_parser = subparsers.add_parser("plan", help="in kế hoạch cấu hình theo profile")
    plan_parser.add_argument("cluster_id")
    plan_parser.add_argument("--port", help="cổng console để đọc interface; bắt buộc với C9500")
    plan_parser.add_argument("--output", type=Path, help="lưu plan dạng text")
    stage_parser = subparsers.add_parser(
        "stage-svl", help="stage cấu hình StackWise Virtual trên một chassis C9500",
    )
    stage_parser.add_argument("cluster_id")
    stage_parser.add_argument("--serial", required=True, help="serial chassis đang nối console")
    stage_parser.add_argument("--port", help="cổng console; nếu bỏ trống app tự chọn/dò")
    apply_parser = subparsers.add_parser("apply", help="áp profile access C9300L sau preflight")
    apply_parser.add_argument("cluster_id")
    apply_parser.add_argument("--port", help="cổng console; nếu bỏ trống app tự chọn/dò")
    subparsers.add_parser("wizard", help="chọn cụm và thao tác qua menu dòng lệnh")
    args = parser.parse_args(argv)

    try:
        clusters = load_inventory(args.inventory)
        if args.action == "clusters":
            print_clusters(clusters)
            print(f"\nInventory hợp lệ: {len(clusters)} cụm.")
            return 0
        if args.action == "ports":
            ports = discover_ports()
            print("\n".join(ports) if ports else "Không phát hiện cổng serial.")
            return 0
        if args.action == "wizard":
            print_clusters(clusters)
            selection = input("Nhập ID hoặc số thứ tự cụm: ").strip()
            selected = next(
                (item for item in clusters if item["id"] == selection),
                None,
            )
            if selected is None and selection.isdigit() and 1 <= int(selection) <= len(clusters):
                selected = clusters[int(selection) - 1]
            if selected is None:
                raise AppError("Không tìm thấy cụm đã chọn.")
            print(f"Đã chọn {selected['name']} — {selected['role']} / {selected['model']}")
            if selected["model"].startswith("C9500-"):
                action = input("Chọn thao tác: [p]reflight, [v]iew plan, [s]tage SVL: ").strip().lower()
                port = choose_port(selected.get("console_port"))
                if action == "p":
                    facts, errors, report = run_preflight(selected, port)
                    print(json.dumps(fact_summary(facts), ensure_ascii=False, indent=2))
                    print("Kết quả: " + ("đạt" if not errors else "KHÔNG ĐẠT"))
                    if errors:
                        print("\n- " + "\n- ".join(errors))
                    print(f"Báo cáo: {report}")
                    return 2 if errors else 0
                if action == "v":
                    facts, errors, report = run_preflight(selected, port)
                    if errors:
                        raise AppError("Không tạo plan vì preflight không đạt:\n- " + "\n- ".join(errors))
                    print(f"Preflight report: {report}")
                    print("\n".join(svl_config_plan(selected, facts)))
                    return 0
                if action == "s":
                    serial_choice = input("Serial chassis đang nối console: ").strip()
                    report = stage_svl(selected, port, serial_choice)
                    print(f"Báo cáo: {report}")
                    return 0
                raise AppError("Thao tác không hợp lệ.")
            action = input("Chọn thao tác: [p]reflight, [v]iew plan, [a]pply access: ").strip().lower()
            if action == "p":
                port = choose_port(selected.get("console_port"))
                facts, errors, report = run_preflight(selected, port)
                print(json.dumps(fact_summary(facts), ensure_ascii=False, indent=2))
                print("Kết quả: " + ("đạt" if not errors else "KHÔNG ĐẠT"))
                if errors:
                    print("\n- " + "\n- ".join(errors))
                print(f"Báo cáo: {report}")
                return 2 if errors else 0
            if action == "v":
                print("\n".join(access_config_plan(selected)))
                return 0
            if action == "a":
                if selected.get("enabled", True) is not True:
                    raise AppError(f"Cụm {selected['id']} đang disabled trong inventory.")
                port = choose_port(selected.get("console_port"))
                facts, errors, report = run_preflight(selected, port)
                print(f"Preflight report: {report}")
                if errors:
                    raise AppError("Không áp cấu hình vì preflight không đạt:\n- " + "\n- ".join(errors))
                report = apply_access(selected, facts, port)
                print(f"Báo cáo: {report}")
                return 0
            raise AppError("Thao tác không hợp lệ.")
        cluster = get_cluster(clusters, args.cluster_id)
        if args.action == "preflight":
            port = choose_port(args.port or cluster.get("console_port"))
            facts, errors, report = run_preflight(cluster, port)
            print(json.dumps(fact_summary(facts), ensure_ascii=False, indent=2))
            if errors:
                print("Preflight KHÔNG ĐẠT:\n- " + "\n- ".join(errors))
                print(f"Báo cáo: {report}")
                return 2
            print(f"Preflight đạt. Báo cáo: {report}")
            return 0
        if args.action == "plan":
            if cluster["model"] == "C9300L-24P":
                lines = access_config_plan(cluster)
            else:
                port = choose_port(args.port or cluster.get("console_port"))
                facts, errors, report = run_preflight(cluster, port)
                if errors:
                    raise AppError("Không tạo plan vì preflight không đạt:\n- " + "\n- ".join(errors))
                print(f"Đã lưu preflight: {report}")
                lines = svl_config_plan(cluster, facts)
            rendered = "\n".join(lines) + "\n"
            if args.output:
                args.output.write_text(rendered, encoding="utf-8")
                print(f"Đã lưu plan: {args.output}")
            else:
                print(rendered, end="")
            return 0
        if args.action == "stage-svl":
            if not cluster["model"].startswith("C9500-"):
                raise AppError("stage-svl chỉ dành cho C9500 StackWise Virtual.")
            port = choose_port(args.port or cluster.get("console_port"))
            report = stage_svl(cluster, port, args.serial)
            print(f"Báo cáo: {report}")
            return 0
        if args.action == "apply":
            if cluster["model"] != "C9300L-24P":
                raise AppError("Profile C9500 chưa hỗ trợ apply tự động; hãy dùng plan để rà soát từng chassis.")
            port = choose_port(args.port or cluster.get("console_port"))
            facts, errors, report = run_preflight(cluster, port)
            print(f"Preflight report: {report}")
            if errors:
                raise AppError("Không áp cấu hình vì preflight không đạt:\n- " + "\n- ".join(errors))
            report = apply_access(cluster, facts, port)
            print(f"Báo cáo: {report}")
            return 0
    except (AppError, OSError) as exc:
        print(f"Lỗi: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
