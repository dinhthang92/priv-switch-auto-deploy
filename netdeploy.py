#!/usr/bin/env python3
"""Offline console preflight and deployment helper for switch clusters."""

from __future__ import annotations

import argparse
import ipaddress
import base64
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
APP_NAME = "NetDeploy Console"
APP_AUTHOR = "Viet Thang Dinh"
APP_VERSION = "1.0.2"


def packaged_app_data_dir(documents: Path) -> Path:
    current = documents / APP_NAME
    for folder in (current, documents / "Network Deploy", documents / "HYA Switch Deploy"):
        if any((folder / name).exists() for name in
               ("inventory.json", "preferences.json", "deployment_state.json", "reports")):
            return folder
    return current


APP_DATA_DIR = packaged_app_data_dir(Path.home() / "Documents") if getattr(sys, "frozen", False) else ROOT
DEFAULT_INVENTORY = APP_DATA_DIR / "inventory.json"
REPORT_DIR = APP_DATA_DIR / "reports"
STATE_FILE = APP_DATA_DIR / "deployment_state.json"
RESOURCES_DIR = Path(getattr(sys, "_MEIPASS", ROOT))
EXAMPLE_INVENTORY = RESOURCES_DIR / "inventory.example.json"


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
    "C9300L-24T-4X": {
        "role": "access",
        "uplinks": ("TenGigabitEthernet1/1/4", "TenGigabitEthernet2/1/4"),
        "management_in_phase_one": True,
    },
    "C9300-24T": {
        "role": "isp",
        "oob_ip": "10.17.196.102",
    },
}


def is_access_model(model: str | None) -> bool:
    return bool(model and PROFILES.get(model, {}).get("role") == "access")


def is_isp_model(model: str | None) -> bool:
    return bool(model and PROFILES.get(model, {}).get("role") == "isp")


PROFILE_PID_RE = re.compile(
    r"(?<![A-Z0-9-])(" + "|".join(map(re.escape, PROFILES)) + r")(?![A-Z0-9-])",
    re.IGNORECASE,
)

IOS_IFACE_RE = re.compile(
    r"^\s*((?:HundredGigE|Hu|TwentyFiveGigE|Twe|TenGigabitEthernet|Te|"
    r"GigabitEthernet|Gi)\d+(?:/\d+){1,2})\s+",
    re.IGNORECASE | re.MULTILINE,
)
PROMPT_RE = re.compile(
    r"(?:^|\n)[ \t]*[A-Za-z0-9][A-Za-z0-9_.-]{0,99}"
    r"(?P<mode>\((?:config(?:-[\w.-]+)?|conf-ssh-pubkey(?:-[\w.-]+)?)\))?"
    r"(?P<mark>[>#])[ \t\n]*\Z",
    re.I,
)
IOS_SYSLOG_LINE_RE = re.compile(
    r"[ \t]*(?:\*?(?:[A-Za-z]{3}[ \t]+\d{1,2}[ \t]+)?"
    r"\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[ \t]+[A-Za-z0-9+_-]+)?\s*:[ \t]*)?"
    r"%[A-Z][A-Z0-9_-]*-[0-7]-[A-Z0-9_]+:[^\n]*"
)
ANSI_ESCAPE_RE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\))")
AUTH_RE = re.compile(r"(?i)(username|login|password)\s*:\s*$")
CLI_ERROR_RE = re.compile(
    r"(?im)^\s*(?:%\s*(?:invalid|incomplete|ambiguous|authorization|error)|"
    r"command rejected|error:)",
)
SERIAL_LINE_ENDING = b"\r"


class AppError(Exception):
    pass


class ConsoleReadTimeout(AppError):
    pass


def firstboot_enable_secret_feedback(output: str) -> str:
    """Return only a safe, actionable hint; never surface raw first-boot console text."""
    lowered = output.casefold()
    if re.search(r"(?:passwords?|secrets?)\s+(?:do not|don't|did not)\s+match|mismatch", lowered):
        return (
            "IOS XE báo hai lần enable secret không khớp. Hãy nhập lại cùng một giá trị vào hai ô; "
            "app không ghi secret vào log."
        )
    return (
        "IOS XE vẫn hỏi enable secret. Kiểm tra hai ô nhập trùng khớp; Catalyst 9300 IOS XE 17.7+ "
        "yêu cầu 10–32 ký tự, có chữ hoa, chữ thường và chữ số, đồng thời không chứa từ cisco. "
        "App chưa gửi lệnh cấu hình."
    )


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
    reserved_ips: set[str] = set()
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
        isp = is_isp_model(cluster["model"])
        if isp and cluster["role"] == "access":
            # Accept the previous C9300-24T inventory format without running its old plan.
            cluster["role"] = "isp"
        if cluster["role"] != profile["role"]:
            raise AppError(
                f"Cụm {cluster['id']}: vai trò {cluster['role']} không khớp "
                f"model {cluster['model']} (vai trò {profile['role']})."
            )
        if isp:
            if len(expected_serials) > 2 or (cluster.get("enabled", True) is True and not expected_serials):
                raise AppError(f"Cụm {cluster['id']}: profile ISP cần một hoặc hai serial thiết bị đã kiểm kê.")
            ip = profile["oob_ip"]
            if cluster.get("oob_ip", ip) != ip or cluster.get("vlan1000_ip", ip) != ip:
                raise AppError(f"Cụm {cluster['id']}: profile ISP yêu cầu IP Gi0/0 là {ip}.")
            if ip in reserved_ips:
                raise AppError(f"Cụm {cluster['id']}: IP quản trị ISP {ip} đã được cấp trong inventory.")
            reserved_ips.add(ip)
            cluster.pop("vlan1000_ip", None)
            cluster["oob_ip"] = ip
        elif cluster.get("enabled", True) is True and len(expected_serials) != 2:
            raise AppError(f"Cụm {cluster['id']}: cụm đang bật cần đúng hai serial thiết bị đã kiểm kê.")
        if is_access_model(cluster["model"]):
            ip = cluster.get("vlan1000_ip")
            if not isinstance(ip, str) or not re.fullmatch(r"10\.17\.196\.(?:105|106|107)", ip):
                raise AppError(
                    f"Cụm {cluster['id']}: vlan1000_ip phải thuộc dải đã duyệt "
                    "10.17.196.105–10.17.196.107."
                )
            access_clusters.append(cluster)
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
        raise AppError("Profile access hiện chỉ cấp tối đa ba IP trong dải .105–.107.")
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
        pids = PROFILE_PID_RE.findall(combined)
    blocks = re.split(r"(?=^NAME:)", inventory_output, flags=re.MULTILINE)
    serials: list[str] = []
    chassis_pids: set[str] = set()
    for block in blocks:
        name_match = re.search(r"(?im)^NAME:\s*[\"]?([^\",\r\n]+)", block)
        if not name_match or not re.fullmatch(r"(?i)(?:chassis|switch\s*\d*)", name_match.group(1).strip()):
            continue
        serial_match = re.search(r"\bSN:\s*([A-Z0-9]+)", block, re.IGNORECASE)
        if serial_match:
            serials.append(serial_match.group(1))
        pid_match = re.search(r"\bPID:\s*([A-Z0-9][A-Z0-9-]+)", block, re.IGNORECASE)
        if pid_match:
            chassis_pids.add(pid_match.group(1).upper())
    if chassis_pids:
        device_pid = next(iter(chassis_pids & PROFILES.keys()), None) if len(chassis_pids) == 1 else None
    else:
        device_pid = next((p.upper() for p in pids if p.upper() in PROFILES), None)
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
    if is_isp_model(device_pid):
        management = re.search(r"(?im)^[ \t]*(GigabitEthernet0/0|Gi0/0)[ \t]+", oob_output)
        if management and not any(normalize_iface(name) == "gi0/0" for name in interfaces):
            interfaces.append(management.group(1))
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
    if expected_serials and (is_access_model(expected_model) or is_isp_model(expected_model)):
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
    elif is_isp_model(expected_model):
        if "gi0/0" not in {normalize_iface(name) for name in facts.interfaces}:
            errors.append("Thiếu interface quản trị Gi0/0.")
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


def access_trunk_vlans(cluster: dict[str, Any]) -> set[int]:
    return set(cluster.get("approved_vlans", [1000]))


def access_management_plan(cluster: dict[str, Any]) -> list[str]:
    return [
        "no ip routing",
        "ip default-gateway 10.17.196.1",
        "interface Vlan1000",
        f"ip address {cluster['vlan1000_ip']} 255.255.255.0",
        "no shutdown",
        "exit",
    ]


def access_first_uplink_plan(cluster: dict[str, Any]) -> list[str]:
    vlan_list = ",".join(map(str, sorted(access_trunk_vlans(cluster))))
    profile = PROFILES[cluster["model"]]
    first_uplink = profile["uplinks"][0]
    return [
        "vtp mode off",
        "vlan 1000",
        "exit",
        *(access_management_plan(cluster) if profile.get("management_in_phase_one") else []),
        "interface Port-channel1",
        "switchport mode trunk",
        f"switchport trunk allowed vlan {vlan_list}",
        "no shutdown",
        "exit",
        f"interface {first_uplink}",
        "switchport mode trunk",
        f"switchport trunk allowed vlan {vlan_list}",
        "channel-group 1 mode active",
        "no shutdown",
        "exit",
    ]


# Global access defaults read from sw5d. Site addresses and access policies are not part of this template.
ACCESS_PHASE_TWO_DEFAULTS = (
    "clock timezone VIE 7 0",
    "service timestamps debug datetime msec",
    "service timestamps log datetime localtime show-timezone",
    "logging buffered 819200",
    "no ip domain lookup",
    "lldp run",
    "no ip http server",
    "no ip http secure-server",
)
ACCESS_PHASE_TWO_READBACK = (
    "show running-config | include ^(clock timezone|service timestamps|logging buffered|"
    "no ip domain lookup|lldp run|no ip http)"
)


def access_config_plan(cluster: dict[str, Any]) -> list[str]:
    vlan_list = ",".join(map(str, sorted(access_trunk_vlans(cluster))))
    profile = PROFILES[cluster["model"]]
    second_uplink = profile["uplinks"][1]
    return [
        "configure terminal",
        *([] if profile.get("management_in_phase_one") else access_management_plan(cluster)),
        "spanning-tree mode rapid-pvst",
        "port-channel load-balance src-dst-ip",
        *ACCESS_PHASE_TWO_DEFAULTS,
        f"interface {second_uplink}",
        "switchport mode trunk",
        f"switchport trunk allowed vlan {vlan_list}",
        "channel-group 1 mode active",
        "no shutdown",
        "exit",
        "end",
    ]


def isp_config_plan(cluster: dict[str, Any]) -> list[str]:
    ip = PROFILES[cluster["model"]]["oob_ip"]
    return [
        "configure terminal",
        "interface GigabitEthernet0/0",
        "vrf forwarding Mgmt-vrf",
        f"ip address {ip} 255.255.255.0",
        "no shutdown",
        "end",
    ]


def validate_access_member_preconfig(cluster: dict[str, Any], facts: DeviceFacts) -> list[str]:
    """Validate a single, identified Catalyst 9300 access member before a second stack member is added."""
    errors: list[str] = []
    if not is_access_model(cluster.get("model")) or cluster.get("role") != "access":
        return ["Pre-config member chỉ hỗ trợ profile access Catalyst 9300."]
    if cluster.get("enabled", True) is not True:
        return ["Cụm chưa bật triển khai trong inventory (enabled: false)."]
    if facts.pid != cluster["model"]:
        errors.append(
            f"PID thực tế {facts.pid or 'không đọc được'} khác model {cluster['model']}."
        )
    if len(facts.serials) != 1:
        errors.append("Pre-config member yêu cầu console chỉ nhận diện đúng một chassis serial.")
    elif cluster.get("expected_serials"):
        allowed = {str(serial).upper() for serial in cluster["expected_serials"]}
        if facts.serials[0].upper() not in allowed:
            errors.append("Serial chassis qua console không nằm trong expected_serials của inventory.")
    if not facts.ios_xe:
        errors.append("Không đọc được phiên bản IOS XE.")
    interfaces = {normalize_iface(name) for name in facts.interfaces}
    first_uplink = PROFILES[cluster["model"]]["uplinks"][0]
    if normalize_iface(first_uplink) not in interfaces:
        errors.append(f"Thiếu interface {first_uplink} của member access đang nối console.")
    return errors


def validate_ssh_public_key(public_key: str, ios_xe: str | None = None) -> str:
    """Accept one OpenSSH public-key line only; never accept private-key material."""
    value = public_key.strip()
    if "\n" in value or "\r" in value or len(value) > 8192:
        raise AppError("SSH public key phải là một dòng OpenSSH duy nhất.")
    parts = value.split()
    if len(parts) < 2 or parts[0] not in {"ssh-ed25519", "ssh-rsa"}:
        raise AppError(
            "SSH key cần là một dòng OpenSSH .pub, hoặc `ssh-ed25519 <fingerprint>` / "
            "`ssh-rsa <fingerprint>` dạng Cisco key-hash."
        )
    try:
        value.encode("ascii")
    except UnicodeEncodeError as exc:
        raise AppError("SSH public key cần là text ASCII một dòng.") from exc
    if parts[0] == "ssh-ed25519":
        version = re.match(r"^(\d+)\.(\d+)\.(\d+)", ios_xe or "")
        if not version or tuple(int(part) for part in version.groups()) < (17, 16, 1):
            raise AppError("SSH Ed25519 cần IOS XE 17.16.1 trở lên trên Catalyst 9300; dùng RSA key nếu IOS XE cũ hơn.")
    try:
        decoded = base64.b64decode(parts[1], validate=True)
    except Exception as exc:
        raise AppError("Phần base64 của SSH public key không hợp lệ.") from exc
    def read_ssh_string(data: bytes, offset: int) -> tuple[bytes, int]:
        if offset + 4 > len(data):
            raise ValueError("SSH string thiếu length")
        size = int.from_bytes(data[offset:offset + 4], "big")
        start, end = offset + 4, offset + 4 + size
        if size == 0 or end > len(data):
            raise ValueError("SSH string thiếu data")
        return data[start:end], end
    try:
        key_type, offset = read_ssh_string(decoded, 0)
        if key_type.decode("ascii") != parts[0]:
            raise ValueError("key type không khớp")
        if parts[0] == "ssh-ed25519":
            key_bytes, offset = read_ssh_string(decoded, offset)
            if len(key_bytes) != 32:
                raise ValueError("ed25519 key cần đúng 32 byte")
        else:
            _exponent, offset = read_ssh_string(decoded, offset)
            modulus, offset = read_ssh_string(decoded, offset)
            if len(modulus) < 128:
                raise ValueError("RSA key dưới 1024 bit")
        if offset != len(decoded):
            raise ValueError("có dữ liệu thừa")
    except (ValueError, UnicodeDecodeError) as exc:
        raise AppError("Cấu trúc binary SSH public key không hợp lệ hoặc không khớp loại key.") from exc
    return value


def parse_ssh_key_input(key_input: str, ios_xe: str | None = None) -> dict[str, str]:
    """Accept one OpenSSH .pub line or a Cisco key-hash algorithm/fingerprint pair."""
    value = key_input.strip()
    if "\n" in value or "\r" in value or len(value) > 8192:
        raise AppError("Nhập một dòng: OpenSSH .pub hoặc ssh-ed25519/ssh-rsa kèm fingerprint Cisco.")
    try:
        value.encode("ascii")
    except UnicodeEncodeError as exc:
        raise AppError("SSH key cần là text ASCII một dòng.") from exc

    parts = value.split()
    if parts and parts[0] == "key-hash":
        parts = parts[1:]
    if len(parts) == 1 and re.fullmatch(r"[0-9A-Fa-f]{32}", parts[0]):
        raise AppError(
            "Fingerprint thiếu loại key; nhập `ssh-ed25519 "
            "<fingerprint>` hoặc `ssh-rsa <fingerprint>` theo tài khoản đã cấp."
        )
    if (
        len(parts) == 2
        and parts[0] in {"ssh-ed25519", "ssh-rsa"}
        and re.fullmatch(r"[0-9A-Fa-f]{32}", parts[1])
    ):
        if parts[0] == "ssh-ed25519":
            version = re.match(r"^(\d+)\.(\d+)\.(\d+)", ios_xe or "")
            if not version or tuple(int(part) for part in version.groups()) < (17, 16, 1):
                raise AppError(
                    "SSH Ed25519 cần IOS XE 17.16.1 trở lên trên Catalyst 9300; "
                    "dùng fingerprint ssh-rsa nếu IOS XE cũ hơn."
                )
        return {
            "mode": "key-hash",
            "algorithm": parts[0],
            "fingerprint": parts[1].upper(),
        }

    public_key = validate_ssh_public_key(value, ios_xe)
    return {
        "mode": "key-string",
        "algorithm": public_key.split()[0],
        "public_key": public_key,
    }


def ssh_key_configured(output: str, username: str, key_spec: dict[str, str]) -> bool:
    """Confirm the selected key entry is under the exact local username stanza."""
    selected_user = False
    for line in output.splitlines():
        user_match = re.match(r"^\s*username\s+(\S+)\s*$", line, re.I)
        if user_match:
            selected_user = user_match.group(1) == username
            continue
        if not selected_user:
            continue
        if key_spec["mode"] == "key-hash":
            if re.match(
                rf"^\s*key-hash\s+{re.escape(key_spec['algorithm'])}\s+"
                rf"{re.escape(key_spec['fingerprint'])}\s*$",
                line,
                re.I,
            ):
                return True
        elif key_spec["public_key"].split()[1] in line:
            return True
    return False


def access_member_preconfig_plan(
    cluster: dict[str, Any], username: str, domain_name: str, public_key: str,
    ios_xe: str | None = None,
) -> list[str]:
    """Return a display-safe preview; credential and public-key material stay redacted."""
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,32}", username):
        raise AppError("Tên tài khoản local chỉ được gồm chữ, số, dấu chấm, gạch dưới hoặc gạch ngang.")
    domain = domain_name.strip().lower()
    if len(domain) > 253 or not re.fullmatch(
        r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)(?:\.(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?))*",
        domain,
    ):
        raise AppError("Domain name SSH không hợp lệ.")
    key_spec = parse_ssh_key_input(public_key, ios_xe)
    if not is_access_model(cluster.get("model")):
        raise AppError("Pre-config member chỉ hỗ trợ profile access Catalyst 9300.")
    return [
        "Switch# switch 1 priority 15",
        "configure terminal",
        f"ip domain name {domain}",
        "crypto key generate rsa",
        "Nếu hỏi modulus, app nhập 2048; nếu hỏi thay key, app trả lời no.",
        f"username {username} privilege 15 secret <nhập trong cửa sổ bảo mật>",
        "ip ssh version 2",
        "ip ssh pubkey-chain",
        f"username {username}",
        (
            "key-string <public key được che khỏi log>"
            if key_spec["mode"] == "key-string"
            else f"key-hash {key_spec['algorithm']} <fingerprint được che khỏi log>"
        ),
        "end",
        "configure terminal",
        "line vty 0 15",
        "login local",
        "transport input ssh",
        "exit",
        "line console 0",
        "login local",
        "exit",
        "interface GigabitEthernet0/0",
        "vrf forwarding Mgmt-vrf",
        "ip address dhcp",
        "no shutdown",
        "exit",
        *access_first_uplink_plan(cluster),
        "end",
        "write memory (after read-back checks)",
    ]


MEMBER_ONE_PRIORITY_15 = r"(?im)^[ \t]*\*?[ \t]*1[ \t]+Active[ \t]+[\da-f.]+[ \t]+15[ \t]+\S+[ \t]+Ready[ \t]*$"


def oob_dhcp_configured(output: str) -> bool:
    return (
        bool(re.search(r"(?im)^interface GigabitEthernet0/0[ \t]*$", output))
        and bool(re.search(r"(?im)^[ \t]+vrf forwarding Mgmt-vrf[ \t]*$", output))
        and bool(re.search(r"(?im)^[ \t]+ip address dhcp[ \t]*$", output))
        and not re.search(r"(?im)^[ \t]+shutdown[ \t]*$", output)
    )


def vty_local_ssh_configured(output: str) -> bool:
    """Require local SSH login on every VTY from 0 through 15, including split IOS blocks."""
    headers = list(re.finditer(r"(?im)^\s*line\s+vty\s+(\d+)\s+(\d+)\s*$", output))
    if not headers:
        return False
    covered: set[int] = set()
    for index, match in enumerate(headers):
        start, end = int(match.group(1)), int(match.group(2))
        if start > end or start < 0 or end > 15:
            continue
        block_end = headers[index + 1].start() if index + 1 < len(headers) else len(output)
        block = output[match.end():block_end]
        if not re.search(r"(?im)^\s*login local\s*$", block):
            return False
        if not re.search(r"(?im)^\s*transport input ssh\s*$", block):
            return False
        covered.update(range(start, end + 1))
    return set(range(16)).issubset(covered)


def parse_trunk_allowed_vlans(output: str, port_channel: str = "Po1") -> set[int] | None:
    """Read the allowed-VLAN row from `show interfaces trunk`; return None if absent/invalid."""
    match = re.search(r"(?im)^[ \t]*Port[ \t]+Vlans allowed on trunk[ \t]*$", output)
    if not match:
        return None
    section = output[match.end():]
    active_header = re.search(r"(?im)^[ \t]*Port[ \t]+Vlans allowed and active\b", section)
    if active_header:
        section = section[:active_header.start()]
    row = re.search(rf"(?im)^\s*{re.escape(port_channel)}\s+([0-9,-]+)\s*$", section)
    if not row:
        return None
    return parse_vlan_ranges(row.group(1))


def parse_vlan_ranges(vlans: str) -> set[int] | None:
    result: set[int] = set()
    for item in vlans.split(","):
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
            f"Cụm {cluster['id']} cần sv_domain_id đã được dự án duyệt (1–255) trước khi tạo plan."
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

    @staticmethod
    def _normalize_console_text(data: bytes | bytearray) -> str:
        """Remove terminal control sequences that can hide an otherwise valid CLI prompt."""
        text = bytes(data).decode("utf-8", errors="replace")
        text = ANSI_ESCAPE_RE.sub("", text).replace("\x00", "").replace("\x08", "")
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        return re.sub(r"[\x01-\x09\x0b-\x1f\x7f]", "", text)

    @staticmethod
    def _prompt_mode(response: str) -> str | None:
        """Classify the final IOS prompt so config submodes are never mistaken for EXEC."""
        prompt = PROMPT_RE.search(response.replace("\r", "\n"))
        if not prompt:
            return None
        if prompt.group("mode"):
            return "config"
        return "privileged" if prompt.group("mark") == "#" else "user"

    def _read_until_state(self, timeout: float = 15) -> tuple[str, str]:
        chunks = bytearray()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            waiting = max(1, min(4096, self.serial.in_waiting or 1))
            chunk = self.serial.read(waiting)
            chunks.extend(chunk)
            text = self._normalize_console_text(chunks).rstrip()
            if not chunk:
                # Asynchronous IOS syslog can arrive after a valid CLI prompt.
                lines = text.split("\n")
                while lines and IOS_SYSLOG_LINE_RE.fullmatch(lines[-1]):
                    lines.pop()
                    while lines and not lines[-1].strip():
                        lines.pop()
                text = "\n".join(lines).rstrip()
            if re.search(r"(?i)press\s+return\s+to\s+get\s+started", text):
                return text, "wake"
            if re.search(
                r"(?i)would you like to enter the initial configuration dialog\?\s*\[yes/no\]:\s*$",
                text,
            ):
                return text, "initial_config"
            if re.search(r"(?i)enter enable secret\s*:\s*$", text):
                return text, "setup_enable_secret"
            if re.search(r"(?i)confirm enable secret\s*:\s*$", text):
                return text, "setup_enable_secret_confirm"
            if re.search(r"(?i)would you like to terminate autoinstall\?\s*\[yes(?:/no)?\]\s*:\s*$", text):
                return text, "autoinstall_confirm"
            if re.search(r"(?i)how many bits in the modulus\s*\[[^\]]+\]\s*:\s*$", text):
                return text, "rsa_modulus"
            if re.search(r"(?i)do you really want to replace them\?\s*\[yes/no\]\s*:\s*$", text):
                return text, "rsa_replace_confirm"
            if re.search(
                r"(?is)changing the switch priority.*do you want to continue\?\s*\[confirm\]\s*$",
                text,
            ):
                return text, "switch_priority_confirm"
            if re.search(r"(?i)(?:proceed with reload|system configuration has been modified).*\[confirm\]\s*$", text):
                return text, "reload_confirm"
            if re.search(r"(?i)(?:username|login|password)\s*:\s*$", text):
                return text, "auth"
            # Wait for the serial read timeout so a fragment like "Switch#"
            # from the heading of show switch cannot end the response.
            if not chunk and PROMPT_RE.search(text):
                return text, "prompt"
            if "--More--" in text:
                self.serial.write(b" ")
                chunks = bytearray(text.replace("--More--", "").encode("utf-8", errors="ignore"))
        if chunks:
            raise ConsoleReadTimeout(
                "Hết thời gian chờ phản hồi console; đã nhận dữ liệu nhưng không khớp prompt được hỗ trợ. "
                "App không hiển thị nội dung thô để tránh lộ thông tin console. Kiểm tra baud rate/trạng thái switch."
            )
        raise ConsoleReadTimeout(
            "Hết thời gian chờ phản hồi console; không nhận được byte nào từ cổng đã chọn. "
            "Kiểm tra cáp, cổng USB console, baud rate và trạng thái switch."
        )

    def _read_after_enable_confirmation(self) -> tuple[str, str]:
        try:
            return self._read_until_state(timeout=30)
        except ConsoleReadTimeout:
            # IOS can finish setup without leaving a clean prompt on the wire.
            # Cancel any unrecognized input before asking IOS to redraw its prompt.
            self.serial.write(b"\x03" + SERIAL_LINE_ENDING)
            return self._read_until_state(timeout=12)

    def connect_and_enable(self) -> None:
        secret_for_enable = ""
        self.serial.write(SERIAL_LINE_ENDING)
        for _ in range(4):
            response, state = self._read_until_state(timeout=12)
            if state == "wake":
                self.serial.write(SERIAL_LINE_ENDING)
                continue
            if state == "initial_config":
                # Keep this read-only: decline the setup wizard and let IOS XE reach its CLI.
                self.serial.write(b"no" + SERIAL_LINE_ENDING)
                continue
            if state == "autoinstall_confirm":
                self.serial.write(b"yes" + SERIAL_LINE_ENDING)
                continue
            if state == "setup_enable_secret_confirm":
                # A prior app run may have stopped after IOS XE accepted the first entry.
                # Resume only the pending confirmation, requested through the masked dialog.
                for attempt in range(3):
                    confirmation = self._ask(
                        "Switch đang chờ xác nhận enable secret:", password=True
                    )
                    if not confirmation:
                        raise AppError("Enable secret xác nhận không được để trống; app chưa gửi giá trị.")
                    secret_for_enable = confirmation
                    self.serial.write(confirmation.encode() + SERIAL_LINE_ENDING)
                    confirmation = ""
                    response, state = self._read_after_enable_confirmation()
                    if state != "setup_enable_secret_confirm":
                        break
                    if attempt == 2:
                        secret_for_enable = ""
                        raise AppError(
                            "Switch vẫn chờ xác nhận enable secret sau 3 lần; app chưa gửi lệnh cấu hình."
                        )
                if state == "setup_enable_secret":
                    secret_for_enable = ""
                    continue
                response, state = self._continue_known_boot_prompts(response, state)
                if state == "prompt":
                    self._ensure_privileged_exec(response, state, secret_for_enable or None)
                    secret_for_enable = ""
                    return
                if state == "setup_enable_secret":
                    secret_for_enable = ""
                    continue
                secret_for_enable = ""
                raise AppError(
                    "Switch không trở về CLI sau bước xác nhận enable secret; "
                    "app dừng trước khi gửi lệnh cấu hình."
                )
            if state == "setup_enable_secret":
                for attempt in range(3):
                    secret = self._ask("Enable secret mới cho switch:", password=True)
                    confirmation = self._ask("Nhập lại enable secret để xác nhận:", password=True)
                    if not secret or secret != confirmation:
                        secret_for_enable = ""
                        secret = confirmation = ""
                        if attempt < 2:
                            continue
                        raise AppError(
                            "Enable secret trống hoặc nhập không khớp sau 3 lần; app chưa gửi giá trị cuối."
                        )

                    secret_for_enable = secret
                    self.serial.write(secret.encode() + SERIAL_LINE_ENDING)
                    response, state = self._read_until_state(timeout=12)
                    if state == "setup_enable_secret_confirm":
                        self.serial.write(confirmation.encode() + SERIAL_LINE_ENDING)
                        response, state = self._read_after_enable_confirmation()
                    secret = confirmation = ""

                    if state == "setup_enable_secret":
                        # IOS XE may reject a weak/mismatched first-boot value and ask again.
                        secret_for_enable = ""
                        if attempt < 2:
                            continue
                        raise AppError(firstboot_enable_secret_feedback(response))
                    response, state = self._continue_known_boot_prompts(response, state)
                    if state == "prompt":
                        self._ensure_privileged_exec(response, state, secret_for_enable or None)
                        secret_for_enable = ""
                        return
                    raise AppError(
                        "Switch không trở về CLI sau khi nhận enable secret; app dừng để không trả lời nhầm prompt khởi tạo."
                    )
            if state == "prompt":
                self._ensure_privileged_exec(response, state)
                return
            if re.search(r"(?i)username|login\s*:\s*$", response):
                username = self._ask("Tên đăng nhập console:")
                self.serial.write(username.encode() + SERIAL_LINE_ENDING)
                response, state = self._read_until_state(timeout=12)
            if state == "auth" and re.search(r"(?i)password\s*:\s*$", response):
                password = self._ask("Mật khẩu console:", password=True)
                self.serial.write(password.encode() + SERIAL_LINE_ENDING)
                response, state = self._read_until_state(timeout=12)
                if state == "auth":
                    raise AppError("Đăng nhập console chưa thành công; xác thực lại bằng terminal ngoài app.")
                self._ensure_privileged_exec(response, state)
                return
        raise AppError("Không xác định được prompt CLI; hãy đăng nhập thủ công rồi chạy lại.")

    def _ensure_privileged_exec(
        self, response: str, state: str, known_password: str | None = None,
    ) -> None:
        """Exit any interrupted config context and require a real privileged EXEC prompt."""
        if state != "prompt":
            raise AppError("Không nhận được prompt CLI sau đăng nhập console.")
        mode = self._prompt_mode(response)
        if mode == "config":
            if self.progress_callback:
                self.progress_callback("Đang thoát config mode về privileged EXEC")
            self.serial.write(b"end" + SERIAL_LINE_ENDING)
            response, state = self._read_until_state(timeout=10)
            mode = self._prompt_mode(response) if state == "prompt" else None
            if mode != "privileged":
                raise AppError(
                    "Switch vẫn ở config mode sau lệnh end; app dừng trước khi gửi lệnh đọc hoặc cấu hình."
                )
            return
        if mode == "user":
            self._enable(known_password)
            return
        if mode != "privileged":
            raise AppError(
                "Không xác nhận được privileged EXEC prompt (#); app dừng trước khi gửi lệnh."
            )

    def _continue_known_boot_prompts(self, response: str, state: str) -> tuple[str, str]:
        """Advance only through known, non-configuration first-boot prompts."""
        for _ in range(4):
            if state == "wake":
                self.serial.write(SERIAL_LINE_ENDING)
            elif state == "initial_config":
                self.serial.write(b"no" + SERIAL_LINE_ENDING)
            elif state == "autoinstall_confirm":
                self.serial.write(b"yes" + SERIAL_LINE_ENDING)
            else:
                return response, state
            response, state = self._read_until_state(timeout=60)
        raise AppError("Switch lặp lại prompt khởi tạo; app dừng trước khi gửi lệnh cấu hình.")

    def _enable(self, known_password: str | None = None) -> None:
        self.serial.write(b"enable" + SERIAL_LINE_ENDING)
        response, state = self._read_until_state(timeout=10)
        if state == "prompt" and self._prompt_mode(response) == "privileged":
            return
        for attempt in range(3):
            returned_to_user_exec = state == "prompt" and self._prompt_mode(response) == "user"
            if returned_to_user_exec:
                # A rejected enable password returns to Switch>; issue enable again
                # before asking the next masked password entry.
                self.serial.write(b"enable" + SERIAL_LINE_ENDING)
                response, state = self._read_until_state(timeout=10)
                if state == "prompt" and self._prompt_mode(response) == "privileged":
                    return
            waiting_for_password = state == "auth" and re.search(
                r"(?i)password\s*:\s*$", response
            )
            if not waiting_for_password:
                raise AppError("Không nhận được prompt enable password; app dừng trước khi cấu hình.")
            if attempt == 0 and known_password:
                password = known_password
            else:
                prompt = (
                    "Enable secret (giá trị đã đặt trong bước khởi tạo):"
                    if attempt == 0
                    else "Switch từ chối; nhập lại enable secret đã đặt lúc khởi tạo:"
                )
                password = self._ask(prompt, password=True)
            self.serial.write(password.encode() + SERIAL_LINE_ENDING)
            password = ""
            response, state = self._read_until_state(timeout=10)
            if state == "prompt" and self._prompt_mode(response) == "privileged":
                return
        raise AppError(
            "Switch không chấp nhận enable secret sau 3 lần; app dừng và chưa gửi lệnh cấu hình."
        )

    def command(
        self, command: str, timeout: float = 20, *, sensitive: bool = False,
        progress_label: str | None = None,
        prompt_responses: dict[str, str] | None = None,
    ) -> str:
        if self.progress_callback:
            self.progress_callback(f"Đang chạy: {progress_label or command}")
        # A previous command's final prompt or line ending can arrive just after
        # _read_until_state() returns. Discard any such tail before sending the
        # next command so it cannot be mistaken for that command's response.
        reset_input_buffer = getattr(self.serial, "reset_input_buffer", None)
        if callable(reset_input_buffer):
            reset_input_buffer()
        self.serial.write(command.encode("ascii", errors="strict") + SERIAL_LINE_ENDING)
        response, state = self._read_until_state(timeout=timeout)
        remaining_responses = dict(prompt_responses or {})
        while state in remaining_responses:
            answer = remaining_responses.pop(state)
            self.serial.write(answer.encode("ascii", errors="strict") + SERIAL_LINE_ENDING)
            response, state = self._read_until_state(timeout=timeout)
        if state != "prompt":
            if sensitive:
                raise AppError("Không nhận được prompt sau lệnh chứa thông tin bảo mật.")
            raise AppError(f"Không nhận được prompt sau lệnh {command!r}.")
        if CLI_ERROR_RE.search(response):
            if sensitive:
                raise AppError("Switch báo lỗi khi nhận lệnh chứa thông tin bảo mật; giá trị không được ghi lại.")
            error_line = next(
                (line.strip()[:180] for line in response.splitlines() if CLI_ERROR_RE.match(line)),
                "",
            )
            detail = f" — {error_line}" if error_line else ""
            raise AppError(f"Switch báo lỗi CLI khi chạy lệnh: {command}{detail}")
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
    try:
        console.command("terminal length 0")
    except AppError as exc:
        # Pagination is optional: some IOS XE prompts reject this convenience
        # command. SerialConsole already advances through --More-- safely.
        if not (
            str(exc).startswith("Switch báo lỗi CLI khi chạy lệnh: terminal length 0")
            and "% Invalid input detected" in str(exc)
        ):
            raise
        progress = getattr(console, "progress_callback", None)
        if progress:
            progress("Switch từ chối terminal length 0; app sẽ xử lý --More-- khi đọc output.")
    version = console.command("show version")
    inventory = console.command("show inventory")
    interfaces = console.command("show interfaces status")
    # IOS XE on Catalyst 9300 does not accept a VRF suffix for this command.
    # The supported brief form includes all interfaces, including Gi0/0 in Mgmt-vrf.
    oob = console.command("show ip interface brief")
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
    steps: list[str] = ["show ip interface brief", "show ip ssh"]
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
        isp = is_isp_model(cluster["model"])
        if (is_access_model(cluster["model"]) or isp) and expected != actual:
            errors.append("Serial thiết bị qua console không khớp chính xác inventory.")
        elif expected and not expected.intersection(actual):
            errors.append("Serial thiết bị qua console không khớp inventory.")
        if isp and facts.oob_ip != PROFILES[cluster["model"]]["oob_ip"]:
            errors.append("Gi0/0 chưa có đúng IP tĩnh của profile ISP.")
        elif not facts.oob_ip:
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
        raise AppError("Cần điền sv_domain_id đã được dự án duyệt trước khi stage.")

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
            message = "Cả hai chassis đã stage. Vendor có thể reboot theo runbook của dự án sau khi rà soát cáp và cấu hình hai đầu."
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
    facts: DeviceFacts | None = None
    try:
        console.connect_and_enable()
        facts = collect_facts(console, cluster)
        errors = validate_device(cluster, facts)
        outcome = "preflight_passed" if not errors else "preflight_failed"
        report = save_report(cluster, port, facts, errors, outcome)
        return facts, errors, report
    except AppError as exc:
        report = save_report(cluster, port, facts, [str(exc)], "preflight_error")
        raise AppError(f"{exc}\nBáo cáo: {report}") from exc
    finally:
        console.close()


VTP_OFF_RE = r"(?im)^VTP Operating Mode[ \t]*:[ \t]*Off[ \t]*$"
ACCESS_STACK_READY_RE = (
    r"(?im)^[ \t]*\*?[ \t]*([12])[ \t]+(Active|Standby)\b[^\n]*\bReady[ \t]*$"
)


def access_stack_ready(output: str) -> bool:
    return {(member, role.lower()) for member, role in re.findall(ACCESS_STACK_READY_RE, output)} == {
        ("1", "active"), ("2", "standby"),
    }


def check_access_first_uplink(console: SerialConsole, cluster: dict[str, Any]) -> list[str]:
    vlans = access_trunk_vlans(cluster)
    failures = []
    if not re.search(VTP_OFF_RE, console.command("show vtp status")):
        failures.append("VTP mode off")
    if not re.search(r"(?im)^[ \t]*1000[ \t]+.+?[ \t]+active(?:[ \t]|$)", console.command("show vlan id 1000")):
        failures.append("VLAN 1000 active")
    profile = PROFILES[cluster["model"]]
    if profile.get("management_in_phase_one"):
        output = console.command("show running-config | section ^interface Vlan1000$")
        lines = {line.strip() for line in output.splitlines()}
        requested = {"interface Vlan1000", f"ip address {cluster['vlan1000_ip']} 255.255.255.0"}
        if not requested <= lines or "shutdown" in lines:
            failures.append("Vlan1000")
        gateway = console.command("show running-config | include ^ip default-gateway")
        if not re.search(r"(?m)^ip default-gateway 10\.17\.196\.1\s*$", gateway):
            failures.append("gateway 10.17.196.1")
    first_uplink = profile["uplinks"][0]
    if first_uplink.startswith("Gi") and first_uplink[2].isdigit():
        first_uplink = "GigabitEthernet" + first_uplink[2:]
    for interface, membership in (("Port-channel1", None), (first_uplink, "channel-group 1 mode active")):
        output = console.command(f"show running-config | section ^interface {interface}$")
        lines = {line.strip() for line in output.splitlines()}
        expected = {f"interface {interface}", "switchport mode trunk"}
        allowed = re.search(r"(?m)^[ \t]+switchport trunk allowed vlan ([0-9,-]+)[ \t]*$", output)
        if membership:
            expected.add(membership)
        if not expected <= lines or "shutdown" in lines or not allowed or parse_vlan_ranges(allowed[1]) != vlans:
            failures.append(interface)
    return failures


def access_uplinks_bundled(output: str, cluster: dict[str, Any]) -> bool:
    row = re.search(r"(?im)^[ \t]*1[ \t]+Po1\(SU\)[ \t]+LACP\b(.*(?:\n[ \t]+[A-Za-z].*)*)", output)
    if not row:
        return False
    members = {
        normalize_iface(port): status.upper()
        for port, status in re.findall(r"([A-Za-z]+\d+(?:/\d+){1,2})\(([A-Za-z]+)\)", row[1])
    }
    return members == {normalize_iface(port): "P" for port in PROFILES[cluster["model"]]["uplinks"]}


def wait_for_access_uplinks(console: SerialConsole, cluster: dict[str, Any]) -> bool:
    for attempt in range(6):
        if access_uplinks_bundled(console.command("show etherchannel summary"), cluster):
            return True
        if attempt < 5:
            time.sleep(2)
    return False


def check_access_member_config(
    console: SerialConsole, username: str, key_spec: dict[str, str], steps: list[str],
) -> list[str]:
    """Verify the running configuration before saving it."""
    checks = [
        ("show ip ssh", lambda out: bool(re.search(r"(?i)SSH Enabled\s*-\s*version 2(?:\.0)?", out)), "SSHv2"),
        ("show switch", lambda out: bool(re.search(MEMBER_ONE_PRIORITY_15, out)), "switch priority 15"),
        (f"show running-config | include ^username {re.escape(username)} ", lambda out: bool(re.search(rf"(?m)^username {re.escape(username)} privilege 15 (?:secret|password)\b", out)), "local user privilege 15"),
        ("show running-config | section line vty", vty_local_ssh_configured, "VTY local/SSH"),
        ("show running-config | section line con 0", lambda out: bool(re.search(r"(?im)^line con(?:sole)? 0\s*$", out) and re.search(r"(?im)^\s*login local\s*$", out)), "console local login"),
        (
            "show running-config | section ip ssh pubkey-chain",
            lambda out: ssh_key_configured(out, username, key_spec),
            "SSH public key",
        ),
        ("show running-config interface GigabitEthernet0/0", oob_dhcp_configured, "OOB DHCP configuration"),
        ("show crypto key mypubkey rsa", lambda out: bool(re.search(r"(?i)(?:Key name\s*:|Key label\s*:|Key pair was generated|Key Data\s*:)", out)), "RSA host key"),
    ]
    failed_checks: list[str] = []
    for command, validate, label in checks:
        output = console.command(command)
        steps.append(f"Đọc lại: {label}")
        if not validate(output):
            failed_checks.append(label)
    return failed_checks


def save_verified_access_member(
    console: SerialConsole, cluster: dict[str, Any], port: str,
    current: DeviceFacts, steps: list[str],
    progress_callback: Callable[[str], None] | None = None,
) -> Path:
    console.command("write memory", timeout=60, progress_label="Lưu cấu hình đã kiểm tra")
    steps.append("Lưu running-config vào startup-config")
    state = load_state()
    cluster_state = state["clusters"].setdefault(cluster["id"], {})
    cluster_state["access_member_preconfig"] = {
        "serial": current.serials[0],
        "model": current.pid,
        "ios_xe": current.ios_xe,
        "saved_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    save_state(state)
    outcome = "preconfig_completed"
    report_errors: list[str] = []
    # The OOB link may not be connected yet. Report this clearly without exposing secrets.
    refreshed = collect_facts(console, cluster)
    if not refreshed.oob_ip or refreshed.oob_up_up is not True:
        outcome = "preconfig_saved_oob_pending"
        report_errors.append("Đã lưu cấu hình; cổng OOB chưa nhận IP DHCP up/up để thử SSH từ mạng.")
    report = save_report(cluster, port, refreshed, report_errors, outcome, steps)
    if progress_callback:
        progress_callback("Pre-config member đã được đọc lại và lưu; báo cáo không chứa mật khẩu hay public key.")
    return report


def preconfigure_access_member(
    cluster: dict[str, Any], facts: DeviceFacts, port: str, username: str,
    domain_name: str, public_key: str, confirmation: str | None = None,
    input_provider: Callable[[str, bool], str | None] | None = None,
    progress_callback: Callable[[str], None] | None = None,
) -> Path:
    """Prepare the first Catalyst 9300 stack member, without applying two-member uplinks/SVI."""
    errors = validate_access_member_preconfig(cluster, facts)
    if errors:
        raise AppError("Không pre-config vì nhận diện chưa đạt:\n- " + "\n- ".join(errors))
    preview = access_member_preconfig_plan(cluster, username, domain_name, public_key, facts.ios_xe)
    key_spec = parse_ssh_key_input(public_key, facts.ios_xe)
    expected_confirmation = f"PRECONFIGURE {cluster['id']} {facts.serials[0]}"
    if confirmation != expected_confirmation:
        raise AppError("Xác nhận pre-config không khớp; switch chưa nhận cấu hình.")

    def ask_secret(label: str) -> str:
        if input_provider:
            result = input_provider(label, True)
        else:
            result = getpass.getpass(label)
        if result is None:
            raise AppError("Đã hủy nhập mật khẩu tài khoản; chưa áp cấu hình.")
        if not re.fullmatch(r"[A-Za-z0-9!#$%&()*+,./:;=@\[\]^_{}~-]{8,128}", result):
            raise AppError("Mật khẩu tài khoản cần dài 8–128 ký tự ASCII, không có khoảng trắng hoặc ký tự lệnh.")
        return result

    account_secret = ask_secret("Mật khẩu tài khoản local mới:")
    account_secret_confirm = ask_secret("Nhập lại mật khẩu tài khoản để xác nhận:")
    if account_secret != account_secret_confirm:
        account_secret = account_secret_confirm = ""
        raise AppError("Hai lần nhập mật khẩu tài khoản không khớp; app chưa gửi mật khẩu.")

    safe_steps: list[str] = []
    configuration: list[tuple[str, str, bool]] = []
    current: DeviceFacts | None = None
    console = SerialConsole(port, input_provider=input_provider, progress_callback=progress_callback)
    try:
        console.connect_and_enable()
        current = collect_facts(console, cluster)
        errors = validate_access_member_preconfig(cluster, current)
        if errors or current.serials != facts.serials or current.pid != facts.pid:
            raise AppError(
                "Switch không còn khớp lần nhận diện vừa duyệt:\n- " +
                "\n- ".join(errors or ["PID/serial đã thay đổi."])
            )

        host_keys_before = console.command("show crypto key mypubkey rsa")
        has_rsa_host_key = bool(re.search(
            r"(?i)(?:Key name\s*:|Key label\s*:|Key pair was generated|Key Data\s*:)",
            host_keys_before,
        ))

        priority_command = "switch 1 priority 15"
        priority_label = "Đặt switch priority 15 trong privileged EXEC"
        console.command(
            priority_command,
            progress_label=priority_label,
            prompt_responses={"switch_priority_confirm": ""},
        )
        safe_steps.append(priority_label)

        configuration: list[tuple[str, str, bool]] = [
            ("configure terminal", "Vào chế độ cấu hình", False),
            (f"ip domain name {domain_name.strip().lower()}", "Đặt domain cho SSH", False),
        ]
        if not has_rsa_host_key:
            configuration.append(("crypto key generate rsa", "Tạo RSA host key 2048-bit", False))
        configuration.extend([
            (f"username {username} privilege 15 secret 0 {account_secret}", "Tạo tài khoản local (đã che)", True),
            ("ip ssh version 2", "Bật SSHv2", False),
            ("ip ssh pubkey-chain", "Mở cấu hình SSH public key", False),
            (f"username {username}", "Gắn public key vào tài khoản", False),
        ])
        if key_spec["mode"] == "key-hash":
            configuration.append((
                f"key-hash {key_spec['algorithm']} {key_spec['fingerprint']}",
                "Gắn Cisco key-hash vào tài khoản",
                False,
            ))
        else:
            configuration.extend([
                ("key-string", "Mở chế độ nhập public key", False),
                (key_spec["public_key"], "Gửi public key (đã che)", True),
                ("exit", "Thoát chế độ nhập public key", False),
            ])
        configuration.extend([
            ("end", "Kết thúc cấu hình public key", False),
            ("configure terminal", "Tiếp tục cấu hình quản trị", False),
            ("line vty 0 15", "Mở line VTY", False),
            ("login local", "Bật local login cho VTY", False),
            ("transport input ssh", "Chỉ cho SSH trên VTY", False),
            ("exit", "Thoát cấu hình VTY", False),
            ("line console 0", "Mở line console", False),
            ("login local", "Bật local login cho console", False),
            ("exit", "Thoát cấu hình console", False),
            ("interface GigabitEthernet0/0", "Cấu hình cổng OOB", False),
            ("vrf forwarding Mgmt-vrf", "Gắn cổng vào Mgmt-vrf", False),
            ("ip address dhcp", "Nhận IP DHCP cho OOB", False),
            ("no shutdown", "Bật cổng OOB", False),
            ("exit", "Thoát cấu hình OOB", False),
            *((command, command, False) for command in access_first_uplink_plan(cluster)),
            ("end", "Kết thúc cấu hình", False),
        ])

        for command, label, sensitive in configuration:
            console.command(
                command, sensitive=sensitive, progress_label=label,
                timeout=120 if command == "crypto key generate rsa" else 20,
                prompt_responses=(
                    {"rsa_modulus": "2048", "rsa_replace_confirm": "no"}
                    if command == "crypto key generate rsa" else None
                ),
            )
            safe_steps.append(label)

        failed_checks = check_access_member_config(console, username, key_spec, safe_steps)
        failed_checks.extend(check_access_first_uplink(console, cluster))
        safe_steps.append(f"Đọc lại VTP, VLAN 1000, Po1 và {PROFILES[cluster['model']]['uplinks'][0]}")
        if failed_checks:
            report = save_report(
                cluster, port, current, ["Read-back chưa xác nhận: " + ", ".join(failed_checks)],
                "preconfig_needs_review", safe_steps,
            )
            return report

        return save_verified_access_member(console, cluster, port, current, safe_steps, progress_callback)
    except AppError as exc:
        report = save_report(cluster, port, current or facts, [str(exc)], "preconfig_failed", safe_steps)
        raise AppError(f"{exc}\nBáo cáo: {report}") from exc
    finally:
        account_secret = account_secret_confirm = ""
        configuration.clear()
        public_key = ""
        console.close()


def reload_and_verify_access_member(
    cluster: dict[str, Any], port: str, serial: str,
    confirmation: str | None = None,
    input_provider: Callable[[str, bool], str | None] | None = None,
    progress_callback: Callable[[str], None] | None = None,
) -> tuple[DeviceFacts | None, list[str], Path]:
    """Reload a saved single access member and verify local access over its console."""
    if cluster.get("enabled", True) is not True:
        raise AppError("Cụm chưa bật triển khai trong inventory (enabled: false).")
    expected_confirmation = f"RELOAD {serial}"
    if not is_access_model(cluster.get("model")) or confirmation != expected_confirmation:
        raise AppError("Reload bị hủy: cần đúng cụm Catalyst 9300 và xác nhận RELOAD <serial>.")
    console = SerialConsole(port, input_provider=input_provider, progress_callback=progress_callback)
    facts: DeviceFacts | None = None
    steps: list[str] = []
    errors: list[str] = []
    try:
        console.connect_and_enable()
        before = collect_facts(console, cluster)
        validation = validate_access_member_preconfig(cluster, before)
        if validation or before.serials != [serial]:
            raise AppError("Không reload vì serial/model hiện tại không khớp pre-config đã lưu.")
        checks = (
            ("show switch", MEMBER_ONE_PRIORITY_15, "Switch 1 Active/Ready, priority 15"),
            ("show ip ssh", r"(?i)SSH Enabled\s*-\s*version 2(?:\.0)?", "SSHv2"),
            ("show running-config | section line vty", None, "VTY local/SSH"),
            ("show running-config | section line con 0", r"(?im)^line con(?:sole)? 0\s*$.*?^\s*login local\s*$", "Console local login"),
            ("show running-config | section ip ssh pubkey-chain", r"(?im)^\s*username\s+\S+\s*$.*?^\s*(?:key-string|key-hash)\s+\S+", "SSH public key present"),
        )
        failed: list[str] = []
        for command, pattern, label in checks:
            output = console.command(command)
            steps.append(f"Pre-reload read-back: {label}")
            check_passed = (
                vty_local_ssh_configured(output)
                if label == "VTY local/SSH" else bool(pattern and re.search(pattern, output, re.MULTILINE | re.DOTALL))
            )
            if not check_passed:
                failed.append(label)
        if failed:
            raise AppError("Không reload vì pre-reload read-back chưa đạt: " + ", ".join(failed))

        if progress_callback:
            progress_callback("Đã lưu cấu hình trước đó; gửi lệnh reload cho switch đã xác nhận.")
        console.serial.write(b"reload" + SERIAL_LINE_ENDING)
        response, state = console._read_until_state(timeout=30)
        steps.append("Gửi reload sau xác nhận người dùng")
        if state != "reload_confirm":
            raise AppError("Switch không đưa ra prompt xác nhận reload; app không gửi xác nhận tự động.")
        console.serial.write(SERIAL_LINE_ENDING)
        response, state = console._read_until_state(timeout=240)
        if state not in {"wake", "auth", "prompt", "initial_config", "setup_enable_secret"}:
            raise AppError("Console chưa trở về trạng thái khởi động có thể nhận diện sau reload.")
        # Re-run the standard login/enable flow. Local credentials are requested in masked UI dialogs.
        console.connect_and_enable()
        facts = collect_facts(console, cluster)
        validation = validate_access_member_preconfig(cluster, facts)
        if validation or facts.serials != [serial]:
            errors.extend(validation or ["Serial sau reboot khác serial đã xác nhận."])
        for command, pattern, label in checks:
            output = console.command(command)
            steps.append(f"Post-reload read-back: {label}")
            check_passed = (
                vty_local_ssh_configured(output)
                if label == "VTY local/SSH" else bool(pattern and re.search(pattern, output, re.MULTILINE | re.DOTALL))
            )
            if not check_passed:
                errors.append("Sau reload chưa xác nhận " + label + ".")
        outcome = "post_reload_verified" if not errors else "post_reload_needs_review"
        if not facts.oob_ip or facts.oob_up_up is not True:
            errors.append("OOB chưa có IP DHCP up/up nên chưa thể thử SSH từ mạng.")
            if outcome == "post_reload_verified":
                outcome = "post_reload_oob_pending"
        report = save_report(cluster, port, facts, errors, outcome, steps)
        return facts, errors, report
    except AppError as exc:
        errors.append(str(exc))
        report = save_report(cluster, port, facts, errors, "post_reload_failed", steps)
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
    if not is_access_model(cluster["model"]):
        raise AppError("Lệnh apply hiện chỉ hỗ trợ profile Catalyst 9300 access; C9500 đang ở chế độ plan theo chassis.")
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
        # Re-read identity immediately before applying; do not rely on a stale preflight.
        current = collect_facts(console, cluster)
        errors = validate_device(cluster, current)
        if errors:
            raise AppError("Thiết bị thay đổi hoặc không còn khớp preflight:\n- " + "\n- ".join(errors))
        if not access_stack_ready(console.command("show switch")):
            raise AppError("P2 cần member 1 Active và member 2 Standby, cả hai ở trạng thái Ready.")
        missing_phase_one = check_access_first_uplink(console, cluster)
        if missing_phase_one:
            raise AppError("P1 chưa đủ cấu hình: " + ", ".join(missing_phase_one))
        for command in plan:
            try:
                console.command(command)
                steps.append(command)
            except AppError as exc:
                report = save_report(cluster, port, current, [str(exc)], "apply_failed", steps)
                raise AppError(f"Cấu hình dừng tại bước {command!r}. Báo cáo: {report}") from exc

        # Read-back checks are limited to CLI state; a real SSH login still needs the provisioned account.
        checks = [
            ("show ip interface brief", r"(?im)^\s*GigabitEthernet0/0\s+\S+\s+\S+\s+\S+\s+up\s+up\s*$"),
            ("show ip ssh", r"(?i)SSH Enabled\s*-\s*version 2\.0|SSH Enabled - version 2"),
            ("show switch", None),
            ("show etherchannel summary", None),
            ("show etherchannel load-balance", r"(?i)src-dst-ip"),
            ("show vtp status", VTP_OFF_RE),
            ("show spanning-tree summary", r"(?im)^Switch is in rapid-pvst mode[ \t]*$"),
            ("show running-config | include ^ip default-gateway", r"(?m)^ip default-gateway 10\.17\.196\.1\s*$"),
            ("show interfaces trunk", None),
            (ACCESS_PHASE_TWO_READBACK, None),
        ]
        failed_checks: list[str] = []
        for command, pattern in checks:
            steps.append(command)
            if command == "show etherchannel summary":
                if not wait_for_access_uplinks(console, cluster):
                    failed_checks.append("Po1 chưa bundle đủ hai uplink LACP.")
                continue
            output = console.command(command)
            if command == "show interfaces trunk":
                actual_vlans = parse_trunk_allowed_vlans(output)
                expected_vlans = access_trunk_vlans(cluster)
                check_passed = actual_vlans == expected_vlans
            elif command == ACCESS_PHASE_TWO_READBACK:
                lines = {" ".join(line.split()) for line in output.splitlines()}
                failed_checks.extend(
                    f"P2: {setting}" for setting in ACCESS_PHASE_TWO_DEFAULTS if setting not in lines
                )
                continue
            elif command == "show switch":
                check_passed = access_stack_ready(output)
            else:
                check_passed = bool(pattern and re.search(pattern, output))
            if not check_passed:
                failed_checks.append(command)
        if not failed_checks:
            brief = console.command("show ip interface brief")
            svi_row = r"(?im)^[ \t]*Vlan1000[ \t]+" + re.escape(cluster["vlan1000_ip"])
            steps.append("Kiểm tra trạng thái Vlan1000")
            if not re.search(svi_row + r"[ \t]+\S+[ \t]+\S+[ \t]+up[ \t]+up[ \t]*$", brief):
                failed_checks.append("Vlan1000 chưa up/up với IP quản trị.")
            else:
                ping_command = "ping 10.17.196.1 source Vlan1000"
                steps.append(ping_command)
                ping = console.command(ping_command, timeout=20)
                if not re.search(r"Success rate is\s+100 percent", ping, re.IGNORECASE):
                    failed_checks.append("Vlan1000 chưa tới được gateway 10.17.196.1.")
        outcome = "apply_needs_review" if failed_checks else "apply_completed"
        if not failed_checks:
            try:
                console.command("write memory", timeout=45)
                steps.append("write memory")
            except AppError as exc:
                report = save_report(cluster, port, current, [str(exc)], "apply_failed", steps)
                raise AppError(f"{exc}\nBáo cáo: {report}") from exc
        report = save_report(cluster, port, current, failed_checks, outcome, steps)
        if failed_checks:
            message = "Cấu hình đã gửi; read-back chưa đạt nên chưa lưu: " + ", ".join(failed_checks)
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


def apply_isp(
    cluster: dict[str, Any], facts: DeviceFacts, port: str,
    confirmation: str | None = None,
    input_provider: Callable[[str, bool], str | None] | None = None,
    progress_callback: Callable[[str], None] | None = None,
) -> Path:
    if not is_isp_model(cluster["model"]) or cluster.get("enabled", True) is not True:
        raise AppError("Cần profile ISP đã bật triển khai để cấu hình Gi0/0.")
    if not 1 <= len(cluster.get("expected_serials", [])) <= 2:
        raise AppError("Profile ISP cần một hoặc hai serial thiết bị đã kiểm kê.")
    errors = validate_device(cluster, facts)
    if errors:
        raise AppError("Không áp cấu hình vì preflight không đạt:\n- " + "\n- ".join(errors))
    commands = isp_config_plan(cluster)
    expected_confirmation = f"APPLY {cluster['id']}"
    if confirmation is None:
        print("\nCấu hình sẽ áp:\n" + "\n".join(commands))
        confirmation = input(f"Để áp lên {cluster['id']}, nhập {expected_confirmation}: ").strip()
    if confirmation != expected_confirmation:
        raise AppError("Đã hủy; chưa gửi lệnh cấu hình.")

    console = SerialConsole(port, input_provider=input_provider, progress_callback=progress_callback)
    steps: list[str] = []
    current = facts
    try:
        console.connect_and_enable()
        current = collect_facts(console, cluster)
        errors = validate_device(cluster, current)
        if errors:
            raise AppError("Thiết bị thay đổi hoặc không còn khớp preflight:\n- " + "\n- ".join(errors))
        for command in commands:
            console.command(command)
            steps.append(command)

        config_check = "show running-config | section ^interface GigabitEthernet0/0$"
        lines = {" ".join(line.split()) for line in console.command(config_check).splitlines()}
        steps.append(config_check)
        ip = PROFILES[cluster["model"]]["oob_ip"]
        expected_config = {
            "interface GigabitEthernet0/0", "vrf forwarding Mgmt-vrf",
            f"ip address {ip} 255.255.255.0",
        }
        brief_check = "show ip interface brief"
        brief = console.command(brief_check)
        steps.append(brief_check)
        oob_status = re.search(
            rf"(?im)^[ \t]*(?:GigabitEthernet|Gi)0/0[ \t]+{re.escape(ip)}"
            r"[ \t]+\S+[ \t]+\S+[ \t]+(up|down)[ \t]+(up|down)[ \t]*$",
            brief,
        )
        if not expected_config <= lines or "shutdown" in lines or not oob_status:
            errors = ["Đọc lại Gi0/0 chưa đúng IP tĩnh, Mgmt-vrf hoặc no shutdown. Chưa lưu cấu hình."]
            return save_report(cluster, port, current, errors, "apply_needs_review", steps)
        console.command("write memory", timeout=45)
        steps.append("write memory")
        current.oob_ip = ip
        current.oob_up_up = all(status.lower() == "up" for status in oob_status.groups())
        return save_report(cluster, port, current, [], "apply_completed", steps)
    except AppError as exc:
        report = save_report(cluster, port, current, [str(exc)], "apply_failed", steps)
        raise AppError(f"{exc}\nBáo cáo: {report}") from exc
    finally:
        console.close()


def print_clusters(clusters: list[dict[str, Any]]) -> None:
    print("Cụm trong inventory:")
    for cluster in clusters:
        print(f"  {cluster['id']}: {cluster['name']} — {cluster['role']} / {cluster['model']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {APP_VERSION} · {APP_AUTHOR}")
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
    apply_parser = subparsers.add_parser("apply", help="áp profile access hoặc ISP sau preflight")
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
                plan = isp_config_plan if is_isp_model(selected["model"]) else access_config_plan
                print("\n".join(plan(selected)))
                return 0
            if action == "a":
                if selected.get("enabled", True) is not True:
                    raise AppError(f"Cụm {selected['id']} đang disabled trong inventory.")
                port = choose_port(selected.get("console_port"))
                facts, errors, report = run_preflight(selected, port)
                print(f"Preflight report: {report}")
                if errors:
                    raise AppError("Không áp cấu hình vì preflight không đạt:\n- " + "\n- ".join(errors))
                apply = apply_isp if is_isp_model(selected["model"]) else apply_access
                report = apply(selected, facts, port)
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
            if is_isp_model(cluster["model"]):
                lines = isp_config_plan(cluster)
            elif is_access_model(cluster["model"]):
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
            if not (is_access_model(cluster["model"]) or is_isp_model(cluster["model"])):
                raise AppError("Profile C9500 chưa hỗ trợ apply tự động; hãy dùng plan để rà soát từng chassis.")
            port = choose_port(args.port or cluster.get("console_port"))
            facts, errors, report = run_preflight(cluster, port)
            print(f"Preflight report: {report}")
            if errors:
                raise AppError("Không áp cấu hình vì preflight không đạt:\n- " + "\n- ".join(errors))
            apply = apply_isp if is_isp_model(cluster["model"]) else apply_access
            report = apply(cluster, facts, port)
            print(f"Báo cáo: {report}")
            return 0
    except (AppError, OSError) as exc:
        print(f"Lỗi: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
