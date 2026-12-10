import json
import base64
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

import hya_switch_deploy as app


VERSION = """Cisco IOS XE Software, Version 17.12.04
Cisco IOS Software [Cupertino], Catalyst L3 Switch Software
Processor board ID FOC1234ABCD
"""

INVENTORY = '''NAME: "Chassis", DESCR: "Cisco Catalyst 9300L"
PID: C9300L-24P, VID: V02, SN: FOC1234ABCD
'''

INTERFACES = """Port      Name               Status       Vlan       Duplex  Speed Type
Gi1/0/24                     notconnect   1          auto    auto  10/100/1000BaseTX
Gi2/0/24                     notconnect   1          auto    auto  10/100/1000BaseTX
Gi1/0/1                      connected    1          a-full  a-100 10/100/1000BaseTX
"""


class InventoryTests(unittest.TestCase):
    def test_packaged_app_uses_existing_data_under_previous_product_name(self):
        with tempfile.TemporaryDirectory() as temp:
            documents = Path(temp)
            current = documents / "Network Deploy"
            previous = documents / "HYA Switch Deploy"
            self.assertEqual(current, app.packaged_app_data_dir(documents))
            current.mkdir()
            previous.mkdir()
            (previous / "deployment_state.json").write_text("{}", encoding="utf-8")
            self.assertEqual(previous, app.packaged_app_data_dir(documents))
            (current / "inventory.json").write_text("{}", encoding="utf-8")
            self.assertEqual(current, app.packaged_app_data_dir(documents))

    def test_example_inventory_is_valid(self):
        clusters = app.load_inventory(Path("inventory.example.json"))
        self.assertEqual(6, len(clusters))
        self.assertEqual("10.17.196.102", app.get_cluster(clusters, "isp-01")["vlan1000_ip"])

    def test_isp_management_ip_defaults_independently_of_access_slot_order(self):
        inventory = json.loads(Path("inventory.example.json").read_text(encoding="utf-8"))
        isp = inventory["clusters"].pop()
        del isp["vlan1000_ip"]
        inventory["clusters"].insert(2, isp)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "inventory.json"
            path.write_text(json.dumps(inventory), encoding="utf-8")
            clusters = app.load_inventory(path)
            self.assertEqual("10.17.196.102", app.get_cluster(clusters, "isp-01")["vlan1000_ip"])
            self.assertEqual("10.17.196.105", app.get_cluster(clusters, "access-01")["vlan1000_ip"])
            isp["vlan1000_ip"] = "10.17.196.105"
            path.write_text(json.dumps(inventory), encoding="utf-8")
            with self.assertRaisesRegex(app.AppError, r"ISP.*10\.17\.196\.102"):
                app.load_inventory(path)
            isp["vlan1000_ip"] = "10.17.196.102"
            inventory["clusters"].append(dict(isp, id="isp-02"))
            path.write_text(json.dumps(inventory), encoding="utf-8")
            with self.assertRaisesRegex(app.AppError, r"10\.17\.196\.102 đã được cấp"):
                app.load_inventory(path)

    def test_disabled_24t_4x_access_pilot_inventory_is_valid(self):
        data = {"version": 1, "clusters": [{
            "id": "macbook-pilot", "name": "MacBook pilot", "role": "access",
            "model": "C9300L-24T-4X", "enabled": False,
            "vlan1000_ip": "10.17.196.105", "expected_serials": [],
        }]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "inventory.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            clusters = app.load_inventory(path)
        self.assertEqual("C9300L-24T-4X", clusters[0]["model"])

    def test_duplicate_id_is_rejected(self):
        data = {
            "version": 1,
            "clusters": [
                {"id": "same", "name": "A", "role": "access", "model": "C9300L-24P",
                 "enabled": False, "expected_serials": [], "vlan1000_ip": "10.17.196.105"},
                {"id": "same", "name": "B", "role": "access", "model": "C9300L-24P",
                 "enabled": False, "expected_serials": [], "vlan1000_ip": "10.17.196.106"},
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "inventory.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(app.AppError):
                app.load_inventory(path)

    def test_enabled_cluster_requires_exactly_two_expected_serials(self):
        data = {
            "version": 1,
            "clusters": [{
                "id": "access-01", "name": "Access 01", "role": "access",
                "model": "C9300L-24P", "enabled": True,
                "vlan1000_ip": "10.17.196.105", "expected_serials": ["FOC1234ABCD"],
            }],
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "inventory.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(app.AppError, "đúng hai serial"):
                app.load_inventory(path)

    def test_cluster_id_cannot_escape_report_directory(self):
        data = {"version": 1, "clusters": [{
            "id": "../outside", "name": "Unsafe", "role": "access",
            "model": "C9300L-24P", "enabled": False,
            "vlan1000_ip": "10.17.196.105", "expected_serials": [],
        }]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "inventory.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(app.AppError, "id chỉ được gồm"):
                app.load_inventory(path)


class RecognitionTests(unittest.TestCase):
    def test_isp_recognition_requires_exact_chassis_and_ten_gigabit_uplinks(self):
        version = "Cisco IOS XE Software, Version 17.12.04\n"
        inventory = (
            'NAME: "Switch 1", DESCR: "Chassis"\n'
            'PID: C9300-24T, VID: V01, SN: FOCISP00001\n'
            'NAME: "Switch 1 FRU Uplink Module 1", DESCR: "8x10G uplink module"\n'
            'PID: C9300-NM-8X, VID: V01, SN: FOCMODULE01\n'
            'NAME: "Switch 2", DESCR: "Chassis"\n'
            'PID: C9300-24T, VID: V01, SN: FOCISP00002\n'
        )
        interfaces = "Te1/1/8 connected\nTe2/1/8 connected\nTe2/1/4 connected\n"
        cluster = {"role": "access", "model": "C9300-24T", "expected_serials": ["FOCISP00001", "FOCISP00002"]}
        facts = app.parse_facts(version, inventory, interfaces)
        self.assertEqual("C9300-24T", facts.pid)
        self.assertEqual([], app.validate_device(cluster, facts))
        wrong_ports = app.parse_facts(version, inventory, interfaces.replace("Te2/1/8", "Gi2/1/8"))
        self.assertTrue(any("TenGigabitEthernet2/1/8" in error for error in app.validate_device(cluster, wrong_ports)))
        mixed_inventory = inventory.replace("C9300-24T, VID: V01, SN: FOCISP00002", "C9300L-24T-4X, VID: V01, SN: FOCISP00002")
        self.assertIsNone(app.parse_facts(version, mixed_inventory, interfaces).pid)
        self.assertIsNone(app.parse_facts(version + "Model Number: C9300-24T-UNSUPPORTED", "", interfaces).pid)
        self.assertEqual("C9300-24T", app.parse_facts(version + "Model Number: C9300-24T", "", interfaces).pid)

    def test_disabled_access_cluster_rejects_preconfig_and_reload_before_opening_console(self):
        cluster = {"role": "access", "model": "C9300L-24P", "enabled": False}
        facts = app.DeviceFacts("C9300L-24P", ["FOC1234ABCD"], "17.12.04", ["Gi1/0/24"])
        with patch.object(app, "SerialConsole") as console:
            with self.assertRaisesRegex(app.AppError, "enabled: false"):
                app.preconfigure_access_member(cluster, facts, "/dev/demo", "vendor", "example.net", "")
            with self.assertRaisesRegex(app.AppError, "enabled: false"):
                app.reload_and_verify_access_member(cluster, "/dev/demo", facts.serials[0])
        console.assert_not_called()

    def test_identifies_full_24t_4x_pid_and_ignores_power_supply_serial(self):
        inventory = '''NAME: "c93xxL Stack", DESCR: "Cisco Catalyst 9300L"
PID: C9300L-24T-4X, VID: V01, SN: STACKVIRTUAL
NAME: "Switch 1", DESCR: "Cisco Catalyst 9300L"
PID: C9300L-24T-4X, VID: V01, SN: FOCREALCHASSIS
NAME: "StackAdapter1/1", DESCR: "Stack Adapter"
PID: C9300L-STACK-A, VID: V01, SN: STACKADAPTER
NAME: "Switch 1 - Power Supply B", DESCR: "350W AC Power Supply"
PID: PWR-C1-350WAC-P, VID: V01, SN: POWERSUPPLY
'''
        facts = app.parse_facts(
            "Cisco IOS XE Software, Version 17.12.04\n",
            inventory,
            "Gi1/0/24 connected 1 a-full a-1000 10/100/1000BaseTX\n",
        )
        self.assertEqual("C9300L-24T-4X", facts.pid)
        self.assertEqual(["FOCREALCHASSIS"], facts.serials)

    def test_preconfig_accepts_exact_24t_4x_access_profile(self):
        cluster = {"role": "access", "model": "C9300L-24T-4X", "expected_serials": []}
        facts = app.DeviceFacts(
            "C9300L-24T-4X", ["FOC1234ABCD"], "17.12.04", ["Te1/1/4"],
        )
        self.assertEqual([], app.validate_access_member_preconfig(cluster, facts))

    def test_collect_facts_uses_catalyst_supported_oob_interface_command(self):
        class FakeConsole:
            def __init__(self):
                self.commands = []

            def command(self, command, **_kwargs):
                self.commands.append(command)
                return {
                    "show version": VERSION,
                    "show inventory": INVENTORY,
                    "show interfaces status": INTERFACES,
                    "show ip interface brief": "GigabitEthernet0/0 192.0.2.33 YES DHCP up up\n",
                    "show ip ssh": "SSH Enabled - version 2.0\n",
                }.get(command, "")

        console = FakeConsole()
        facts = app.collect_facts(console, {"model": "C9300L-24P"})

        self.assertIn("show ip interface brief", console.commands)
        self.assertNotIn("show ip interface brief vrf Mgmt-vrf", console.commands)
        self.assertEqual("192.0.2.33", facts.oob_ip)
        self.assertTrue(facts.oob_up_up)

    def test_collect_facts_continues_when_terminal_length_is_rejected(self):
        class FakeConsole:
            def __init__(self):
                self.commands = []
                self.progress_callback = None

            def command(self, command, **_kwargs):
                self.commands.append(command)
                if command == "terminal length 0":
                    raise app.AppError(
                        "Switch báo lỗi CLI khi chạy lệnh: terminal length 0 — "
                        "% Invalid input detected at '^' marker."
                    )
                return {
                    "show version": VERSION,
                    "show inventory": INVENTORY,
                    "show interfaces status": INTERFACES,
                    "show ip interface brief": "GigabitEthernet0/0 192.0.2.33 YES DHCP up up\n",
                    "show ip ssh": "SSH Enabled - version 2.0\n",
                }.get(command, "")

        console = FakeConsole()
        facts = app.collect_facts(console, {"model": "C9300L-24P"})

        self.assertEqual("C9300L-24P", facts.pid)
        self.assertIn("show version", console.commands)
        self.assertIn("show ip ssh", console.commands)

    def test_collect_facts_does_not_hide_other_paging_command_errors(self):
        class FakeConsole:
            progress_callback = None

            def command(self, command, **_kwargs):
                if command == "terminal length 0":
                    raise app.AppError("console transport timed out")
                return ""

        with self.assertRaisesRegex(app.AppError, "timed out"):
            app.collect_facts(FakeConsole(), {"model": "C9300L-24P"})

    def test_reads_model_serial_ios_and_ports(self):
        facts = app.parse_facts(
            VERSION, INVENTORY, INTERFACES,
            "GigabitEthernet0/0 192.0.2.33 YES DHCP up up\n",
            "SSH Enabled - version 2.0\n",
        )
        self.assertEqual("C9300L-24P", facts.pid)
        self.assertEqual(["FOC1234ABCD"], facts.serials)
        self.assertEqual("17.12.04", facts.ios_xe)
        self.assertIn("Gi1/0/24", facts.interfaces)
        self.assertEqual("192.0.2.33", facts.oob_ip)
        self.assertTrue(facts.ssh_v2_enabled)
        self.assertTrue(facts.oob_up_up)

    def test_access_preflight_passes_with_expected_profile(self):
        facts = app.parse_facts(VERSION, INVENTORY, INTERFACES)
        cluster = {
            "id": "access-01", "name": "Access 01", "role": "access",
            "model": "C9300L-24P", "vlan1000_ip": "10.17.196.105",
        }
        self.assertEqual([], app.validate_device(cluster, facts))

    def test_mismatched_pid_blocks_preflight(self):
        facts = app.parse_facts(VERSION, INVENTORY.replace("C9300L-24P", "C9300L-48P"), INTERFACES)
        cluster = {
            "id": "access-01", "name": "Access 01", "role": "access",
            "model": "C9300L-24P", "vlan1000_ip": "10.17.196.105",
        }
        self.assertTrue(any("PID" in error for error in app.validate_device(cluster, facts)))

    def test_c9500_preflight_checks_approved_optic_pid_and_rate(self):
        inventory = '''NAME: "Chassis", DESCR: "Cisco Catalyst 9500"
PID: C9500-48Y4C, VID: V01, SN: FOC9500ABCD
NAME: "Hu1/0/49", DESCR: "100G optic", PID: QSFP-100G-SR4-S, VID: V01, SN: OPTIC49
NAME: "Hu1/0/50", DESCR: "100G optic", PID: QSFP-100G-SR4-S, VID: V01, SN: OPTIC50
NAME: "Twe1/0/48", DESCR: "25G optic", PID: SFP-25G-SR-S, VID: V01, SN: OPTIC48
'''
        interfaces = """Hu1/0/49 up 1 full 100G QSFP-100G-SR4-S
Hu1/0/50 up 1 full 100G QSFP-100G-SR4-S
Twe1/0/48 up 1 full 25G SFP-25G-SR-S
"""
        rates = {
            "Hu1/0/49": "Nominal bit rate is 100000 Mbps",
            "Hu1/0/50": "Nominal bit rate is 100000 Mbps",
            "Twe1/0/48": "Nominal bit rate is 25000 Mbps",
        }
        facts = app.parse_facts(VERSION, inventory, interfaces, transceiver_outputs=rates)
        cluster = {
            "id": "core-01", "name": "Core 01", "role": "core",
            "model": "C9500-48Y4C", "expected_serials": ["FOC9500ABCD"],
            "approved_transceivers": {
                "49": ["QSFP-100G-SR4-S"], "50": ["QSFP-100G-SR4-S"],
                "48": ["SFP-25G-SR-S"],
            },
        }
        self.assertEqual([], app.validate_device(cluster, facts))

    def test_c9500_preflight_blocks_unapproved_optics(self):
        facts = app.DeviceFacts(
            "C9500-48Y4C", ["FOC9500ABCD"], "17.12.04",
            ["Hu1/0/48", "Hu1/0/49", "Hu1/0/50"],
        )
        cluster = {
            "id": "core-01", "name": "Core 01", "role": "core",
            "model": "C9500-48Y4C", "approved_transceivers": {},
        }
        errors = app.validate_device(cluster, facts)
        self.assertTrue(any("transceiver PID được duyệt" in error for error in errors))


class PlanTests(unittest.TestCase):
    def test_access_plan_keeps_vlan1000_and_ip(self):
        cluster = {
            "id": "access-01", "name": "Access 01", "role": "access",
            "model": "C9300L-24P", "vlan1000_ip": "10.17.196.105",
            "approved_vlans": [1000, 1200],
        }
        plan = app.access_config_plan(cluster)
        self.assertIn("ip address 10.17.196.105 255.255.255.0", plan)
        self.assertIn("switchport trunk allowed vlan 1000,1200", plan)
        self.assertIn("port-channel load-balance src-dst-ip", plan)
        self.assertIn("spanning-tree mode rapid-pvst", plan)
        self.assertNotIn("vtp mode off", plan)
        self.assertNotIn("vlan 1000", plan)
        self.assertIn("no ip routing", plan)
        self.assertFalse(any(command.startswith(("aaa ", "radius ", "tacacs ")) for command in plan))
        self.assertNotIn("write memory", plan)
        self.assertIn("interface Gi2/0/24", plan)
        self.assertNotIn("interface Gi1/0/24", plan)
        self.assertNotIn("interface Port-channel1", plan)

    def test_trunk_vlan_parser_handles_ranges_and_rejects_invalid_output(self):
        output = """Port Vlans allowed on trunk
Po1 1000-1002,1200
Port Vlans allowed and active in management domain
Po1 1000-1002,1200
"""
        self.assertEqual({1000, 1001, 1002, 1200}, app.parse_trunk_allowed_vlans(output))
        self.assertIsNone(app.parse_trunk_allowed_vlans("Port Vlans allowed on trunk\nPo1 all\n"))
        self.assertEqual({1000}, app.parse_trunk_allowed_vlans(
            "Port           Vlans allowed on trunk\nPo1            1000\n\n"
            "Port           Vlans allowed and active in management domain\nPo1            1000\n"
        ))

    def test_optical_access_profile_uses_only_the_two_ten_gigabit_uplinks(self):
        cluster = {"model": "C9300L-24T-4X", "vlan1000_ip": "10.17.196.105"}
        phase_one = app.access_first_uplink_plan(cluster)
        phase_two = app.access_config_plan(cluster)
        self.assertIn("interface TenGigabitEthernet1/1/4", phase_one)
        self.assertIn("interface TenGigabitEthernet2/1/4", phase_two)
        self.assertIn("interface Vlan1000", phase_one)
        self.assertEqual(1, phase_one.count("vlan 1000"))
        self.assertNotIn("vlan 100", phase_one)
        self.assertIn("ip address 10.17.196.105 255.255.255.0", phase_one)
        self.assertIn("ip default-gateway 10.17.196.1", phase_one)
        self.assertIn("switchport trunk allowed vlan 1000", phase_one)
        self.assertNotIn("interface Vlan1000", phase_two)
        self.assertNotIn("interface Gi1/0/24", phase_one)
        self.assertNotIn("interface Gi2/0/24", phase_two)
        self.assertTrue(app.access_uplinks_bundled(
            "1 Po1(SU) LACP Te2/1/4(P)\n              Te1/1/4(P)", cluster
        ))
        self.assertFalse(app.access_uplinks_bundled(
            "1 Po1(SU) LACP Te1/1/4(P) Te2/1/4(P) Gi1/0/24(D)", cluster
        ))

    def test_isp_phases_configure_vlan1000_once_and_only_port_eight_on_each_member(self):
        cluster = app.get_cluster(app.load_inventory(Path("inventory.example.json")), "isp-01")
        first = app.access_first_uplink_plan(cluster)
        second = app.access_config_plan(cluster)
        self.assertIn("ip address 10.17.196.102 255.255.255.0", first)
        self.assertIn("ip default-gateway 10.17.196.1", first)
        self.assertIn("interface TenGigabitEthernet1/1/8", first)
        self.assertIn("interface TenGigabitEthernet2/1/8", second)
        self.assertNotIn("interface TenGigabitEthernet2/1/8", first)
        self.assertNotIn("interface TenGigabitEthernet1/1/8", second)
        self.assertNotIn("interface Vlan1000", second)
        self.assertIn("switchport trunk allowed vlan 1000", second)
        self.assertTrue(app.access_uplinks_bundled("1 Po1(SU) LACP Te1/1/8(P) Te2/1/8(P)", cluster))
        self.assertFalse(app.access_uplinks_bundled("1 Po1(SU) LACP Te1/1/8(P) Te2/1/4(P)", cluster))

    def test_svl_plan_refuses_unapproved_domain(self):
        cluster = {"id": "core", "model": "C9500-48Y4C"}
        facts = app.DeviceFacts("C9500-48Y4C", ["ABC"], "17.12.4",
                                ["Hu1/0/48", "Hu1/0/49", "Hu1/0/50"])
        with self.assertRaises(app.AppError):
            app.svl_config_plan(cluster, facts)

    def test_svl_plan_uses_interfaces_read_from_device(self):
        cluster = {"id": "core", "model": "C9500-48Y4C", "sv_domain_id": 77}
        facts = app.DeviceFacts(
            "C9500-48Y4C", ["ABC"], "17.12.4",
            ["Hu1/0/48", "Hu1/0/49", "Hu1/0/50"],
        )
        plan = app.svl_config_plan(cluster, facts)
        self.assertIn("interface Hu1/0/49", plan)
        self.assertIn("interface Hu1/0/50", plan)
        self.assertIn("interface Hu1/0/48", plan)
        self.assertIn("interface GigabitEthernet0/0", plan)
        self.assertIn("ip address dhcp", plan)
        self.assertIn("login local", plan)

    def test_member_preconfig_plan_redacts_public_key_and_password_slots(self):
        key_blob = lambda value: len(value).to_bytes(4, "big") + value
        key = "ssh-ed25519 " + base64.b64encode(
            key_blob(b"ssh-ed25519") + key_blob(b"x" * 32)
        ).decode() + " hya-mac"
        cluster = {"id": "access-01", "model": "C9300L-24P", "role": "access"}
        plan = app.access_member_preconfig_plan(cluster, "hya-admin", "hya.local", key, "17.16.1")
        self.assertEqual("Switch# switch 1 priority 15", plan[0])
        self.assertEqual("configure terminal", plan[1])
        self.assertIn("switch 1 priority 15", plan[0])
        self.assertIn("line console 0", plan)
        self.assertIn("interface Gi1/0/24", plan)
        self.assertIn("interface Port-channel1", plan)
        self.assertLess(plan.index("vtp mode off"), plan.index("vlan 1000"))
        self.assertLess(plan.index("vlan 1000"), plan.index("interface Port-channel1"))
        self.assertNotIn("interface Gi2/0/24", plan)
        self.assertIn("login local", plan)
        self.assertIn("crypto key generate rsa", plan)
        self.assertIn("Nếu hỏi modulus, app nhập 2048; nếu hỏi thay key, app trả lời no.", plan)
        self.assertNotIn(key, "\n".join(plan))
        self.assertIn("secret <nhập trong cửa sổ bảo mật>", "\n".join(plan))

    def test_public_key_validation_rejects_type_mismatch_and_malformed_blob(self):
        key_blob = lambda value: len(value).to_bytes(4, "big") + value
        wrong_type = "ssh-ed25519 " + base64.b64encode(
            key_blob(b"ssh-rsa") + key_blob(b"x" * 32)
        ).decode()
        with self.assertRaises(app.AppError):
            app.validate_ssh_public_key(wrong_type)
        with self.assertRaises(app.AppError):
            app.validate_ssh_public_key("ssh-ed25519 not-base64")

    def test_ed25519_requires_supported_ios_xe_release(self):
        key_blob = lambda value: len(value).to_bytes(4, "big") + value
        key = "ssh-ed25519 " + base64.b64encode(
            key_blob(b"ssh-ed25519") + key_blob(b"x" * 32)
        ).decode()
        with self.assertRaisesRegex(app.AppError, "17.16.1"):
            app.validate_ssh_public_key(key, "17.12.04")
        self.assertEqual(key, app.validate_ssh_public_key(key, "17.16.1"))

    def test_parse_ssh_key_input_accepts_cisco_key_hash_and_requires_algorithm(self):
        fingerprint = "1337F6D8571153F88DA8CDA2A86C8716"
        expected = {
            "mode": "key-hash",
            "algorithm": "ssh-ed25519",
            "fingerprint": fingerprint,
        }
        self.assertEqual(
            expected,
            app.parse_ssh_key_input(f"ssh-ed25519 {fingerprint}", "17.18.03"),
        )
        self.assertEqual(
            expected,
            app.parse_ssh_key_input(f"key-hash ssh-ed25519 {fingerprint}", "17.18.03"),
        )
        with self.assertRaisesRegex(app.AppError, "thiếu loại key"):
            app.parse_ssh_key_input(fingerprint, "17.18.03")
        with self.assertRaisesRegex(app.AppError, "17.16.1"):
            app.parse_ssh_key_input(f"ssh-ed25519 {fingerprint}", "17.12.04")

    def test_hash_key_preview_redacts_fingerprint(self):
        fingerprint = "1337F6D8571153F88DA8CDA2A86C8716"
        plan = app.access_member_preconfig_plan(
            {"id": "pilot", "model": "C9300L-24T-4X", "role": "access", "vlan1000_ip": "10.17.196.105"},
            "vietthang.dinh.adm", "hya.local",
            f"ssh-ed25519 {fingerprint}", "17.18.03",
        )
        self.assertIn("key-hash ssh-ed25519 <fingerprint được che khỏi log>", plan)
        self.assertNotIn(fingerprint, "\n".join(plan))

    def test_ssh_key_readback_requires_fingerprint_under_selected_username(self):
        fingerprint = "1337F6D8571153F88DA8CDA2A86C8716"
        spec = {
            "mode": "key-hash", "algorithm": "ssh-ed25519", "fingerprint": fingerprint,
        }
        self.assertTrue(app.ssh_key_configured(
            f"username vietthang.dinh.adm\n key-hash ssh-ed25519 {fingerprint}",
            "vietthang.dinh.adm", spec,
        ))
        self.assertFalse(app.ssh_key_configured(
            f"username vietthang.dinh\n key-hash ssh-ed25519 {fingerprint}",
            "vietthang.dinh.adm", spec,
        ))

    def test_vty_readback_accepts_ios_split_ranges_and_requires_all_lines(self):
        self.assertTrue(app.vty_local_ssh_configured(
            "line vty 0 4\n login local\n transport input ssh\n"
            "line vty 5 15\n login local\n transport input ssh\n"
        ))
        self.assertFalse(app.vty_local_ssh_configured(
            "line vty 0 4\n login local\n transport input ssh\n"
            "line vty 5 15\n login local\n transport input telnet ssh\n"
        ))


class SerialConsoleTests(unittest.TestCase):
    def test_prompt_mode_distinguishes_config_submodes_from_privileged_exec(self):
        for prompt, expected in (
            ("Switch#", "privileged"),
            ("Switch>", "user"),
            ("Switch(config)#", "config"),
            ("Switch(config-if)#", "config"),
            ("Switch(config-line)#", "config"),
            ("Switch(config-ssh-pubkey-user)#", "config"),
            ("Switch(conf-ssh-pubkey)#", "config"),
            ("Switch(conf-ssh-pubkey-user)#", "config"),
            ("##############", None),
            ("Switch#   Role    Mac Address     Priority", None),
        ):
            with self.subTest(prompt=prompt):
                self.assertEqual(expected, app.SerialConsole._prompt_mode(prompt))

    def test_connect_exits_interrupted_config_mode_before_returning(self):
        class FakeSerial:
            def __init__(self):
                self.writes = []

            def write(self, value):
                self.writes.append(value)

        console = object.__new__(app.SerialConsole)
        console.serial = FakeSerial()
        console.progress_callback = None
        console._read_until_state = Mock(side_effect=[
            ("Switch(config-line)#", "prompt"),
            ("Switch#", "prompt"),
        ])

        console.connect_and_enable()

        self.assertEqual([b"\r", b"end\r"], console.serial.writes)

    def test_connect_stops_if_end_does_not_leave_config_mode(self):
        class FakeSerial:
            def __init__(self):
                self.writes = []

            def write(self, value):
                self.writes.append(value)

        console = object.__new__(app.SerialConsole)
        console.serial = FakeSerial()
        console.progress_callback = None
        console._read_until_state = Mock(side_effect=[
            ("Switch(config-if)#", "prompt"),
            ("Switch(config-if)#", "prompt"),
        ])

        with self.assertRaisesRegex(app.AppError, "vẫn ở config mode"):
            console.connect_and_enable()

        self.assertEqual([b"\r", b"end\r"], console.serial.writes)

    def test_command_discards_stale_input_before_sending(self):
        class FakeSerial:
            def __init__(self):
                self.events = []

            def reset_input_buffer(self):
                self.events.append("reset")

            def write(self, value):
                self.events.append(("write", value))

        console = object.__new__(app.SerialConsole)
        console.serial = FakeSerial()
        console.progress_callback = None
        console._read_until_state = Mock(return_value=("Switch#", "prompt"))

        console.command("show ip ssh")

        self.assertEqual(
            ["reset", ("write", b"show ip ssh\r")],
            console.serial.events,
        )

    def test_command_includes_safe_cisco_cli_error_detail(self):
        class FakeSerial:
            def reset_input_buffer(self):
                pass

            def write(self, _value):
                pass

        console = object.__new__(app.SerialConsole)
        console.serial = FakeSerial()
        console.progress_callback = None
        console._read_until_state = Mock(return_value=(
            "Switch#show ip ssh\n% Invalid input detected at '^' marker.\nSwitch#",
            "prompt",
        ))

        with self.assertRaisesRegex(
            app.AppError,
            r"show ip ssh — % Invalid input detected at '\^' marker\.",
        ):
            console.command("show ip ssh")

    def test_sensitive_command_hides_cisco_cli_error_detail(self):
        class FakeSerial:
            def reset_input_buffer(self):
                pass

            def write(self, _value):
                pass

        console = object.__new__(app.SerialConsole)
        console.serial = FakeSerial()
        console.progress_callback = None
        console._read_until_state = Mock(return_value=(
            "Switch#username hya-admin secret 0 value\n% Invalid input\nSwitch#",
            "prompt",
        ))

        with self.assertRaisesRegex(app.AppError, "thông tin bảo mật") as caught:
            console.command("username hya-admin secret 0 value", sensitive=True)
        self.assertNotIn("Invalid input", str(caught.exception))

    def test_run_preflight_saves_report_when_console_command_fails(self):
        class FakeConsole:
            def __init__(self, *_args, **_kwargs):
                pass

            def connect_and_enable(self):
                pass

            def command(self, command, **_kwargs):
                raise app.AppError(
                    f"Switch báo lỗi CLI khi chạy lệnh: {command} — % Invalid input"
                )

            def close(self):
                pass

        cluster = {
            "id": "access-01", "name": "Access 01", "role": "access",
            "model": "C9300L-24P", "enabled": True,
        }
        with tempfile.TemporaryDirectory() as tmp:
            with (
                patch.object(app, "REPORT_DIR", Path(tmp)),
                patch.object(app, "SerialConsole", FakeConsole),
            ):
                with self.assertRaisesRegex(app.AppError, "Báo cáo:") as caught:
                    app.run_preflight(cluster, "/dev/fake")
            report_path = Path(str(caught.exception).split("Báo cáo: ", 1)[1])
            report = json.loads(report_path.read_text(encoding="utf-8"))

        self.assertEqual("preflight_error", report["outcome"])
        self.assertIn("% Invalid input", report["errors"][0])
        self.assertIsNone(report["device"])

    def test_normalizes_ansi_and_carriage_return_around_console_prompts(self):
        class FakeSerial:
            def __init__(self, data):
                self.data = bytearray(data)

            @property
            def in_waiting(self):
                return len(self.data)

            def read(self, count):
                result = self.data[:count]
                del self.data[:count]
                return bytes(result)

        for raw, expected in (
            (b"\x1b[?25lWould you like to enter the initial configuration dialog? [yes/no]: \x1b[0m", "initial_config"),
            (b"\r\nSwitch#\x1b[0m", "prompt"),
            (b"Enter enable secret:\r", "setup_enable_secret"),
        ):
            console = object.__new__(app.SerialConsole)
            console.serial = FakeSerial(raw)
            _, state = console._read_until_state(timeout=1)
            self.assertEqual(expected, state)

    def test_console_timeout_distinguishes_no_bytes_from_unrecognized_text(self):
        class FakeSerial:
            def __init__(self, data=b""):
                self.data = bytearray(data)

            @property
            def in_waiting(self):
                return len(self.data)

            def read(self, count):
                result = self.data[:count]
                del self.data[:count]
                return bytes(result)

        silent = object.__new__(app.SerialConsole)
        silent.serial = FakeSerial()
        with self.assertRaisesRegex(app.AppError, "không nhận được byte nào"):
            silent._read_until_state(timeout=0.01)

        noisy = object.__new__(app.SerialConsole)
        noisy.serial = FakeSerial(b"unrecognized boot output")
        with self.assertRaisesRegex(app.AppError, "đã nhận dữ liệu") as raised:
            noisy._read_until_state(timeout=0.01)
        self.assertNotIn("unrecognized boot output", str(raised.exception))

    def test_identifies_initial_configuration_dialog(self):
        class FakeSerial:
            def __init__(self):
                self.data = bytearray(b"Would you like to enter the initial configuration dialog? [yes/no]: ")

            @property
            def in_waiting(self):
                return len(self.data)

            def read(self, count):
                result = self.data[:count]
                del self.data[:count]
                return bytes(result)

        console = object.__new__(app.SerialConsole)
        console.serial = FakeSerial()
        _, state = console._read_until_state(timeout=1)
        self.assertEqual("initial_config", state)

    def test_identifies_reload_confirmation_prompt(self):
        class FakeSerial:
            def __init__(self):
                self.data = bytearray(b"Proceed with reload? [confirm]")

            @property
            def in_waiting(self):
                return len(self.data)

            def read(self, count):
                result = self.data[:count]
                del self.data[:count]
                return bytes(result)

        console = object.__new__(app.SerialConsole)
        console.serial = FakeSerial()
        _, state = console._read_until_state(timeout=1)
        self.assertEqual("reload_confirm", state)

    def test_identifies_switch_priority_confirmation_prompt(self):
        class FakeSerial:
            def __init__(self):
                self.data = bytearray(
                    b"Changing the Switch Priority of Switch Number 1 to 15\r\n"
                    b"Do you want to continue?[confirm]"
                )

            @property
            def in_waiting(self):
                return len(self.data)

            def read(self, count):
                result = self.data[:count]
                del self.data[:count]
                return bytes(result)

        console = object.__new__(app.SerialConsole)
        console.serial = FakeSerial()
        _, state = console._read_until_state(timeout=0.01)

        self.assertEqual("switch_priority_confirm", state)

    def test_switch_priority_exec_command_answers_its_confirm_prompt(self):
        class FakeSerial:
            def __init__(self):
                self.writes = []

            def reset_input_buffer(self):
                pass

            def write(self, value):
                self.writes.append(value)

        console = object.__new__(app.SerialConsole)
        console.serial = FakeSerial()
        console.progress_callback = None
        console._read_until_state = Mock(side_effect=[
            (
                "Changing the Switch Priority of Switch Number 1 to 15\n"
                "Do you want to continue?[confirm]",
                "switch_priority_confirm",
            ),
            ("Switch#", "prompt"),
        ])

        console.command("switch 1 priority 15", prompt_responses={"switch_priority_confirm": ""})

        self.assertEqual([b"switch 1 priority 15\r", b"\r"], console.serial.writes)

    def test_identifies_autoinstall_confirmation_prompt(self):
        class FakeSerial:
            def __init__(self, prompt):
                self.data = bytearray(prompt.encode())

            @property
            def in_waiting(self):
                return len(self.data)

            def read(self, count):
                result = self.data[:count]
                del self.data[:count]
                return bytes(result)

        for prompt in (
            "Would you like to terminate autoinstall? [yes]: ",
            "Would you like to terminate autoinstall? [yes/no]: ",
        ):
            console = object.__new__(app.SerialConsole)
            console.serial = FakeSerial(prompt)
            _, state = console._read_until_state(timeout=1)
            self.assertEqual("autoinstall_confirm", state)

    def test_identifies_rsa_modulus_prompt(self):
        class FakeSerial:
            def __init__(self, text):
                self.data = bytearray(text.encode())

            @property
            def in_waiting(self):
                return len(self.data)

            def read(self, count):
                result = self.data[:count]
                del self.data[:count]
                return bytes(result)

        for prompt in (
            "How many bits in the modulus [512]: ",
            "Do you really want to replace them? [yes/no]: ",
        ):
            console = object.__new__(app.SerialConsole)
            console.serial = FakeSerial(prompt)
            _text, state = console._read_until_state(timeout=1)
            self.assertEqual(
                "rsa_modulus" if "modulus" in prompt else "rsa_replace_confirm",
                state,
            )

    def test_rsa_key_command_sets_2048_bits_and_preserves_existing_keys(self):
        class FakeSerial:
            def __init__(self):
                self.writes = []

            def write(self, value):
                self.writes.append(value)

        console = object.__new__(app.SerialConsole)
        console.serial = FakeSerial()
        console.progress_callback = None
        console._read_until_state = Mock(side_effect=[
            ("How many bits in the modulus [512]:", "rsa_modulus"),
            ("Do you really want to replace them? [yes/no]:", "rsa_replace_confirm"),
            ("Switch(config)#", "prompt"),
        ])
        console.command(
            "crypto key generate rsa", timeout=120,
            prompt_responses={"rsa_modulus": "2048", "rsa_replace_confirm": "no"},
        )
        self.assertEqual(
            [b"crypto key generate rsa\r", b"2048\r", b"no\r"],
            console.serial.writes,
        )

    def test_declines_wizard_before_entering_privileged_prompt(self):
        class FakeSerial:
            def __init__(self):
                self.writes = []

            def write(self, value):
                self.writes.append(value)

        console = object.__new__(app.SerialConsole)
        console.serial = FakeSerial()
        console._read_until_state = Mock(side_effect=[
            ("Would you like to enter the initial configuration dialog? [yes/no]: ", "initial_config"),
            ("Switch#", "prompt"),
        ])
        console.connect_and_enable()
        self.assertEqual([b"\r", b"no\r"], console.serial.writes)

    def test_first_boot_enable_secret_is_confirmed_before_it_is_sent(self):
        class FakeSerial:
            def __init__(self):
                self.writes = []

            def write(self, value):
                self.writes.append(value)

        console = object.__new__(app.SerialConsole)
        console.serial = FakeSerial()
        console.input_provider = Mock(side_effect=["new-secret", "new-secret"])
        console.progress_callback = None
        console._read_until_state = Mock(return_value=("Enter enable secret:", "setup_enable_secret"))
        # Replace the second read so the simulated switch accepts the new secret.
        console._read_until_state = Mock(side_effect=[
            ("Enter enable secret:", "setup_enable_secret"),
            ("Switch#", "prompt"),
        ])

        console.connect_and_enable()

        self.assertEqual([b"\r", b"new-secret\r"], console.serial.writes)
        self.assertEqual(2, console.input_provider.call_count)

    def test_first_boot_redraws_prompt_after_enable_confirmation_timeout(self):
        console = object.__new__(app.SerialConsole)
        console.serial = Mock()
        console.input_provider = Mock(side_effect=["PilotSecret1!", "PilotSecret1!"])
        console.progress_callback = None
        console._read_until_state = Mock(side_effect=[
            ("Enter enable secret:", "setup_enable_secret"),
            ("Confirm enable secret:", "setup_enable_secret_confirm"),
            app.ConsoleReadTimeout("No recognized prompt"),
            ("Switch>", "prompt"),
            ("Password:", "auth"),
            ("Switch#", "prompt"),
        ])
        console.connect_and_enable()
        self.assertEqual(
            [b"\r", b"PilotSecret1!\r", b"PilotSecret1!\r", b"\x03\r", b"enable\r", b"PilotSecret1!\r"],
            [call.args[0] for call in console.serial.write.call_args_list],
        )
        self.assertEqual(2, console.input_provider.call_count)

    def test_console_accepts_prompt_followed_by_asynchronous_ios_syslog(self):
        raw = (
            b"show version\r\nModel number: C9300L-24T-4X\r\nSwitch#\r\n"
            b"*Dec 10 08:59:01.123: %SYS-5-CONFIG_I: Configured from console by console\r\n"
        )
        console = object.__new__(app.SerialConsole)
        console.serial = Mock(in_waiting=0)
        console.serial.read.side_effect = [raw, b""]
        response, state = console._read_until_state(timeout=1)
        self.assertEqual("prompt", state)
        self.assertEqual("privileged", console._prompt_mode(response))
        self.assertIn("Model number: C9300L-24T-4X", response)

    def test_first_boot_secret_mismatch_sends_no_secret(self):
        class FakeSerial:
            def __init__(self):
                self.writes = []

            def write(self, value):
                self.writes.append(value)

        console = object.__new__(app.SerialConsole)
        console.serial = FakeSerial()
        console.input_provider = Mock(side_effect=["secret-one", "secret-two"] * 3)
        console.progress_callback = None
        console._read_until_state = Mock(return_value=("Enter enable secret:", "setup_enable_secret"))

        with self.assertRaisesRegex(app.AppError, "chưa gửi giá trị cuối"):
            console.connect_and_enable()

        self.assertEqual([b"\r"], console.serial.writes)
        self.assertEqual(6, console.input_provider.call_count)

    def test_first_boot_feedback_is_actionable_and_never_echoes_console_text(self):
        mismatch = app.firstboot_enable_secret_feedback(
            "% Passwords do not match.\nEnter enable secret:"
        )
        policy = app.firstboot_enable_secret_feedback(
            "% Password must have minimum length and contain a number.\nEnter enable secret:"
        )
        self.assertIn("không khớp", mismatch)
        self.assertIn("10–32", policy)
        self.assertNotIn("Enter enable secret", mismatch)
        self.assertNotIn("Enter enable secret", policy)

    def test_first_boot_secret_mismatch_retries_before_sending(self):
        class FakeSerial:
            def __init__(self):
                self.writes = []

            def write(self, value):
                self.writes.append(value)

        console = object.__new__(app.SerialConsole)
        console.serial = FakeSerial()
        console.input_provider = Mock(side_effect=[
            "first-entry", "mismatched-entry", "AcceptedSecret1!", "AcceptedSecret1!",
        ])
        console.progress_callback = None
        console._read_until_state = Mock(side_effect=[
            ("Enter enable secret:", "setup_enable_secret"),
            ("Confirm enable secret:", "setup_enable_secret_confirm"),
            ("Switch#", "prompt"),
        ])
        console.connect_and_enable()
        self.assertEqual(
            [b"\r", b"AcceptedSecret1!\r", b"AcceptedSecret1!\r"],
            console.serial.writes,
        )

    def test_resumes_when_switch_is_waiting_for_enable_secret_confirmation(self):
        class FakeSerial:
            def __init__(self):
                self.writes = []

            def write(self, value):
                self.writes.append(value)

        console = object.__new__(app.SerialConsole)
        console.serial = FakeSerial()
        console.input_provider = Mock(side_effect=["AcceptedSecret1!"])
        console.progress_callback = None
        console._read_until_state = Mock(side_effect=[
            ("Confirm enable secret:", "setup_enable_secret_confirm"),
            ("Would you like to enter the initial configuration dialog? [yes/no]:", "initial_config"),
            ("Would you like to terminate autoinstall? [yes]:", "autoinstall_confirm"),
            ("Switch#", "prompt"),
        ])

        console.connect_and_enable()

        self.assertEqual(
            [b"\r", b"AcceptedSecret1!\r", b"no\r", b"yes\r"],
            console.serial.writes,
        )
        console.input_provider.assert_called_once_with(
            "Switch đang chờ xác nhận enable secret:", True
        )

    def test_wakes_cli_when_first_boot_shows_press_return_after_secret(self):
        class FakeSerial:
            def __init__(self):
                self.writes = []

            def write(self, value):
                self.writes.append(value)

        console = object.__new__(app.SerialConsole)
        console.serial = FakeSerial()
        console.input_provider = Mock(side_effect=["AcceptedSecret1!"])
        console.progress_callback = None
        console._read_until_state = Mock(side_effect=[
            ("Confirm enable secret:", "setup_enable_secret_confirm"),
            ("Press RETURN to get started!", "wake"),
            ("Switch>", "prompt"),
            ("Password:", "auth"),
            ("Switch#", "prompt"),
        ])

        console.connect_and_enable()

        self.assertEqual(
            [
                b"\r", b"AcceptedSecret1!\r", b"\r",
                b"enable\r", b"AcceptedSecret1!\r",
            ],
            console.serial.writes,
        )
        console.input_provider.assert_called_once_with(
            "Switch đang chờ xác nhận enable secret:", True
        )

    def test_enable_retries_after_switch_returns_to_user_exec(self):
        class FakeSerial:
            def __init__(self):
                self.writes = []

            def write(self, value):
                self.writes.append(value)

        console = object.__new__(app.SerialConsole)
        console.serial = FakeSerial()
        console.input_provider = Mock(side_effect=["wrong-value", "AcceptedSecret1!"])
        console._read_until_state = Mock(side_effect=[
            ("Password:", "auth"),
            ("Switch>", "prompt"),
            ("Password:", "auth"),
            ("Switch#", "prompt"),
        ])

        console._enable()

        self.assertEqual(
            [b"enable\r", b"wrong-value\r", b"enable\r", b"AcceptedSecret1!\r"],
            console.serial.writes,
        )
        console.input_provider.assert_has_calls([
            call("Enable secret (giá trị đã đặt trong bước khởi tạo):", True),
            call("Switch từ chối; nhập lại enable secret đã đặt lúc khởi tạo:", True),
        ])

    def test_enable_stops_after_three_rejected_attempts_without_config_commands(self):
        class FakeSerial:
            def __init__(self):
                self.writes = []

            def write(self, value):
                self.writes.append(value)

        console = object.__new__(app.SerialConsole)
        console.serial = FakeSerial()
        console.input_provider = Mock(side_effect=["wrong-one", "wrong-two", "wrong-three"])
        console._read_until_state = Mock(side_effect=[
            ("Password:", "auth"),
            ("Switch>", "prompt"),
            ("Password:", "auth"),
            ("Switch>", "prompt"),
            ("Password:", "auth"),
            ("Switch>", "prompt"),
        ])

        with self.assertRaisesRegex(app.AppError, "không chấp nhận enable secret sau 3 lần"):
            console._enable()

        self.assertEqual(
            [
                b"enable\r", b"wrong-one\r", b"enable\r", b"wrong-two\r",
                b"enable\r", b"wrong-three\r",
            ],
            console.serial.writes,
        )

    def test_first_boot_terminates_autoinstall_after_confirming_secret(self):
        class FakeSerial:
            def __init__(self):
                self.writes = []

            def write(self, value):
                self.writes.append(value)

        console = object.__new__(app.SerialConsole)
        console.serial = FakeSerial()
        console.input_provider = Mock(side_effect=["AcceptedSecret1!", "AcceptedSecret1!"])
        console.progress_callback = None
        console._read_until_state = Mock(side_effect=[
            ("Enter enable secret:", "setup_enable_secret"),
            ("Confirm enable secret:", "setup_enable_secret_confirm"),
            ("Would you like to terminate autoinstall? [yes]:", "autoinstall_confirm"),
            ("Switch#", "prompt"),
        ])
        console.connect_and_enable()
        self.assertEqual(
            [b"\r", b"AcceptedSecret1!\r", b"AcceptedSecret1!\r", b"yes\r"],
            console.serial.writes,
        )

    def test_first_boot_handles_setup_dialog_and_autoinstall_after_secret(self):
        class FakeSerial:
            def __init__(self):
                self.writes = []

            def write(self, value):
                self.writes.append(value)

        console = object.__new__(app.SerialConsole)
        console.serial = FakeSerial()
        console.input_provider = Mock(side_effect=["TestSecret123", "TestSecret123"])
        console.progress_callback = None
        console._read_until_state = Mock(side_effect=[
            ("Enter enable secret:", "setup_enable_secret"),
            ("Confirm enable secret:", "setup_enable_secret_confirm"),
            ("Would you like to enter the initial configuration dialog? [yes/no]:", "initial_config"),
            ("Would you like to terminate autoinstall? [yes]:", "autoinstall_confirm"),
            ("Switch#", "prompt"),
        ])

        console.connect_and_enable()

        self.assertEqual(
            [b"\r", b"TestSecret123\r", b"TestSecret123\r", b"no\r", b"yes\r"],
            console.serial.writes,
        )

    def test_first_boot_reprompts_when_switch_rejects_secret(self):
        class FakeSerial:
            def __init__(self):
                self.writes = []

            def write(self, value):
                self.writes.append(value)

        console = object.__new__(app.SerialConsole)
        console.serial = FakeSerial()
        console.input_provider = Mock(side_effect=[
            "RejectedSecret1!", "RejectedSecret1!", "AcceptedSecret2!", "AcceptedSecret2!",
        ])
        console.progress_callback = None
        console._read_until_state = Mock(side_effect=[
            ("Enter enable secret:", "setup_enable_secret"),
            ("Confirm enable secret:", "setup_enable_secret_confirm"),
            ("Enter enable secret:", "setup_enable_secret"),
            ("Confirm enable secret:", "setup_enable_secret_confirm"),
            ("Switch#", "prompt"),
        ])
        console.connect_and_enable()
        self.assertEqual(
            [
                b"\r", b"RejectedSecret1!\r", b"RejectedSecret1!\r",
                b"AcceptedSecret2!\r", b"AcceptedSecret2!\r",
            ],
            console.serial.writes,
        )

    def test_first_boot_secret_confirmation_prompt_reuses_confirmed_value(self):
        class FakeSerial:
            def __init__(self):
                self.writes = []

            def write(self, value):
                self.writes.append(value)

        console = object.__new__(app.SerialConsole)
        console.serial = FakeSerial()
        console.input_provider = Mock(side_effect=["new-secret", "new-secret"])
        console.progress_callback = None
        console._read_until_state = Mock(side_effect=[
            ("Enter enable secret:", "setup_enable_secret"),
            ("Confirm enable secret:", "setup_enable_secret_confirm"),
            ("Switch#", "prompt"),
        ])

        console.connect_and_enable()

        self.assertEqual(
            [b"\r", b"new-secret\r", b"new-secret\r"],
            console.serial.writes,
        )


class SvlVerificationTests(unittest.TestCase):
    def setUp(self):
        self.cluster = {
            "id": "core-01", "name": "Core 01", "role": "core",
            "model": "C9500-48Y4C", "sv_domain_id": 77,
            "expected_serials": ["FOC9500A", "FOC9500B"],
        }
        self.state = {"version": 1, "clusters": {"core-01": {"staged": {
            "FOC9500A": {"model": "C9500-48Y4C", "ios_xe": "17.12.04", "sv_domain_id": 77},
            "FOC9500B": {"model": "C9500-48Y4C", "ios_xe": "17.12.04", "sv_domain_id": 77},
        }}}}
        self.facts = app.DeviceFacts(
            pid="C9500-48Y4C", serials=["FOC9500A", "FOC9500B"], ios_xe="17.12.04",
            interfaces=["Hu1/0/49", "Hu1/0/50", "Twe1/0/48", "Hu2/0/49", "Hu2/0/50", "Twe2/0/48"],
            oob_ip="192.0.2.55", oob_up_up=True, ssh_v2_enabled=True,
        )
        self.switch = """Switch/Stack Mac Address : 0000.0000.0001
*1 Active 0000.0000.0001 5 V02 Ready
 2 Standby 0000.0000.0002 1 V02 Ready
"""
        self.sv = """Stackwise Virtual Configuration:
Stackwise Virtual : Enabled
Domain Number : 77
"""
        self.links = """Switch SVL Ports Link-Status Protocol-Status
1 1 HundredGigE1/0/49 U R
1 1 HundredGigE1/0/50 U R
2 1 HundredGigE2/0/49 U R
2 1 HundredGigE2/0/50 U R
"""
        self.dad = """Switch Dad port Status
1 TwentyFiveGigE1/0/48 up
2 TwentyFiveGigE2/0/48 up
"""

    def test_accepts_active_standby_svl_dad_oob_and_staged_pair(self):
        errors = app.verify_svl_output(
            self.cluster, self.state, self.facts, self.switch, self.sv, self.links, self.dad,
        )
        self.assertEqual([], errors)

    def test_rejects_down_svl_and_missing_staged_chassis(self):
        errors = app.verify_svl_output(
            self.cluster, {"version": 1, "clusters": {}}, self.facts,
            self.switch, self.sv, self.links.replace("U R", "D R", 1), self.dad,
        )
        self.assertTrue(any("stage đủ hai chassis" in error for error in errors))
        self.assertTrue(any("SVL" in error for error in errors))

    def test_post_reboot_workflow_runs_read_only_checks_and_writes_report(self):
        outputs = {
            "show switch": self.switch,
            "show stackwise-virtual": self.sv,
            "show stackwise-virtual link": self.links,
            "show stackwise-virtual dual-active-detection": self.dad,
        }

        class FakeConsole:
            commands = []

            def __init__(self, *args, **kwargs):
                self.commands = []

            def connect_and_enable(self):
                pass

            def command(self, command, timeout=20):
                self.commands.append(command)
                self.__class__.commands.append(command)
                return outputs.get(command, "OK")

            def close(self):
                self.closed = True

        FakeConsole.commands = []
        with tempfile.TemporaryDirectory() as tmp:
            with (
                patch.object(app, "REPORT_DIR", Path(tmp)),
                patch.object(app, "STATE_FILE", Path(tmp) / "deployment_state.json"),
                patch.object(app, "SerialConsole", FakeConsole),
                patch.object(app, "load_state", return_value=self.state),
                patch.object(app, "collect_facts", return_value=self.facts),
            ):
                facts, errors, report_path = app.verify_svl(self.cluster, "/dev/fake")
            report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual([], errors)
        self.assertIs(facts, self.facts)
        self.assertEqual("svl_verified", report["outcome"])
        self.assertIn("show switch", FakeConsole.commands)
        self.assertIn("show stackwise-virtual link", FakeConsole.commands)
        self.assertIn("show stackwise-virtual dual-active-detection", FakeConsole.commands)


class SshVerificationTests(unittest.TestCase):
    def test_ssh_login_uses_known_hosts_and_disables_agent_fallback(self):
        import paramiko

        client = Mock()
        with patch.object(app.paramiko if hasattr(app, "paramiko") else paramiko, "SSHClient", return_value=client):
            app.verify_ssh_login("192.0.2.10", "hya-admin", "not-recorded")
        client.load_system_host_keys.assert_called_once_with()
        policy = client.set_missing_host_key_policy.call_args.args[0]
        self.assertIsInstance(policy, paramiko.RejectPolicy)
        self.assertEqual("192.0.2.10", client.connect.call_args.kwargs["hostname"])
        self.assertFalse(client.connect.call_args.kwargs["allow_agent"])
        self.assertFalse(client.connect.call_args.kwargs["look_for_keys"])
        client.close.assert_called_once_with()

    def test_ssh_failure_message_does_not_expose_password(self):
        import paramiko

        client = Mock()
        client.connect.side_effect = paramiko.SSHException("sensitive-auth-detail")
        with patch.object(paramiko, "SSHClient", return_value=client):
            with self.assertRaises(app.AppError) as raised:
                app.verify_ssh_login("192.0.2.10", "hya-admin", "sensitive-auth-detail")
        self.assertNotIn("sensitive-auth-detail", str(raised.exception))
        client.close.assert_called_once_with()

    def test_ssh_report_does_not_contain_credentials(self):
        facts = app.DeviceFacts(
            pid="C9300L-24P", serials=["FOC1234ABCD", "FOC1234WXYZ"],
            ios_xe="17.12.04", interfaces=["Gi1/0/24", "Gi2/0/24"],
            oob_ip="192.0.2.25", oob_up_up=True, ssh_v2_enabled=True,
        )
        console = Mock()
        cluster = {
            "id": "access-01", "name": "Access 01", "model": "C9300L-24P",
            "expected_serials": facts.serials,
        }
        with tempfile.TemporaryDirectory() as tmp:
            with (
                patch.object(app, "REPORT_DIR", Path(tmp)),
                patch.object(app, "SerialConsole", return_value=console),
                patch.object(app, "collect_facts", return_value=facts),
                patch.object(app, "verify_ssh_login") as login,
            ):
                result, errors, report_path = app.verify_ssh_oob(
                    cluster, "/dev/fake", "hya-admin", "secret-value",
                )
            self.assertIs(result, facts)
            self.assertEqual([], errors)
            login.assert_called_once_with("192.0.2.25", "hya-admin", "secret-value", None)
            report = report_path.read_text(encoding="utf-8")
            self.assertNotIn("hya-admin", report)
            self.assertNotIn("secret-value", report)
            self.assertIn('"credentials_recorded": false', report)


class AccessApplyTests(unittest.TestCase):
    def test_apply_configures_and_checks_access_stack(self):
        facts = app.DeviceFacts(
            pid="C9300L-24P", serials=["FOC1234ABCD", "FOC1234WXYZ"],
            ios_xe="17.12.04", interfaces=["Gi1/0/24", "Gi2/0/24"],
        )
        cluster = {
            "id": "access-01", "name": "Access 01", "role": "access",
            "model": "C9300L-24P", "enabled": True,
            "vlan1000_ip": "10.17.196.105", "expected_serials": facts.serials,
            "approved_vlans": [1000],
        }
        outputs = {
            **FIRST_UPLINK_OUTPUTS,
            "show ip ssh": "SSH Enabled - version 2.0",
            "show switch": "*1 Active 0000.0000.0001 5 V02 Ready\n 2 Standby 0000.0000.0002 1 V02 Ready",
            "show etherchannel summary": "1 Po1(SU) LACP Gi1/0/24(P) Gi2/0/24(P)",
            "show etherchannel load-balance": "EtherChannel Load-Balancing Method: src-dst-ip",
            "show vtp status": "VTP Operating Mode                : Off",
            "show spanning-tree summary": "Switch is in rapid-pvst mode",
            app.ACCESS_PHASE_TWO_READBACK: "\n".join(app.ACCESS_PHASE_TWO_DEFAULTS),
            "show ip interface brief": (
                "GigabitEthernet0/0 192.0.2.25 YES DHCP up up\n"
                "Vlan1000 10.17.196.105 YES manual up up"
            ),
            "show running-config | include ^ip default-gateway": "ip default-gateway 10.17.196.1",
            "show interfaces trunk": "Port Vlans allowed on trunk\nPo1 1000\nPort Vlans allowed and active in management domain\nPo1 1000",
            "ping 10.17.196.1 source Vlan1000": "Success rate is 100 percent (5/5)",
        }

        class FakeConsole:
            commands = []

            def __init__(self, *args, **kwargs):
                self.commands = []

            def connect_and_enable(self):
                pass

            def command(self, command, timeout=20):
                self.commands.append(command)
                self.__class__.commands.append(command)
                return outputs.get(command, "OK")

            def close(self):
                pass

        FakeConsole.commands = []
        with tempfile.TemporaryDirectory() as tmp:
            with (
                patch.object(app, "REPORT_DIR", Path(tmp)),
                patch.object(app, "STATE_FILE", Path(tmp) / "deployment_state.json"),
                patch.object(app, "SerialConsole", FakeConsole),
                patch.object(app, "collect_facts", return_value=facts),
            ):
                report_path = app.apply_access(
                    cluster, facts, "/dev/fake", confirmation="APPLY access-01",
                    progress_callback=lambda _message: None,
                )
            report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual("apply_completed", report["outcome"])
        self.assertEqual([], report["errors"])
        self.assertIn("channel-group 1 mode active", FakeConsole.commands)
        self.assertIn("lldp run", FakeConsole.commands)
        self.assertIn("no ip http secure-server", FakeConsole.commands)
        self.assertIn(app.ACCESS_PHASE_TWO_READBACK, FakeConsole.commands)
        self.assertIn("write memory", FakeConsole.commands)
        self.assertIn("show switch", FakeConsole.commands)
        self.assertIn("show etherchannel load-balance", FakeConsole.commands)
        self.assertIn("ping 10.17.196.1 source Vlan1000", FakeConsole.commands)
        self.assertEqual("write memory", FakeConsole.commands[-1])

    def test_optical_phase_two_requires_bundled_uplinks_and_vlan1000_gateway(self):
        facts = app.DeviceFacts(
            "C9300L-24T-4X", ["FOC1234ABCD", "FOC1234WXYZ"], "17.18.03", ["Te1/1/4", "Te2/1/4"],
        )
        cluster = {
            "id": "pilot", "name": "Pilot", "role": "access", "model": facts.pid,
            "expected_serials": facts.serials, "vlan1000_ip": "10.17.196.105",
        }
        for members, svi, omitted_default, expected_outcome in (
            ("Te1/1/4(P) Te2/1/4(P)", "Vlan1000", None, "apply_completed"),
            ("Te1/1/4(P) Te2/1/4(P)", "Vlan100", None, "apply_needs_review"),
            ("Te1/1/4(P) Te2/1/4(D)", "Vlan1000", None, "apply_needs_review"),
            ("Te1/1/4(P) Te2/1/4(P)", "Vlan1000", "lldp run", "apply_needs_review"),
        ):
            with self.subTest(members=members, svi=svi, omitted_default=omitted_default), tempfile.TemporaryDirectory() as tmp:
                outputs = {
                    "show switch": "*1 Active aaaa.aaaa.aaaa 15 V12 Ready\n 2 Standby bbbb.bbbb.bbbb 1 V12 Ready",
                    "show ip interface brief": (
                        "GigabitEthernet0/0 192.0.2.25 YES DHCP up up\n"
                        f"{svi} 10.17.196.105 YES manual up up"
                    ),
                    "show ip ssh": "SSH Enabled - version 2.0",
                    "show etherchannel summary": f"1 Po1(SU) LACP {members}",
                    "show etherchannel load-balance": "src-dst-ip",
                    "show vtp status": "VTP Operating Mode : Off",
                    "show spanning-tree summary": "Switch is in rapid-pvst mode",
                    app.ACCESS_PHASE_TWO_READBACK: "\n".join(
                        setting for setting in app.ACCESS_PHASE_TWO_DEFAULTS if setting != omitted_default
                    ),
                    "show running-config | include ^ip default-gateway": "ip default-gateway 10.17.196.1",
                    "show interfaces trunk": "Port Vlans allowed on trunk\nPo1 1000",
                    "ping 10.17.196.1 source Vlan1000": "Success rate is 100 percent (5/5)",
                }
                console = Mock()
                console.command.side_effect = lambda command, **kwargs: outputs.get(command, "")
                with (
                    patch.object(app, "REPORT_DIR", Path(tmp)),
                    patch.object(app, "SerialConsole", return_value=console),
                    patch.object(app, "collect_facts", return_value=facts),
                    patch.object(app, "check_access_first_uplink", return_value=[]),
                    patch.object(app.time, "sleep"),
                ):
                    report_path = app.apply_access(
                        cluster, facts, "/dev/fake", confirmation="APPLY pilot",
                        progress_callback=lambda _message: None,
                    )
                report = json.loads(report_path.read_text(encoding="utf-8"))
                self.assertEqual(expected_outcome, report["outcome"])
                if omitted_default:
                    self.assertIn(f"P2: {omitted_default}", report["errors"])
                commands = [call.args[0] for call in console.command.call_args_list]
                self.assertIn("interface TenGigabitEthernet2/1/4", commands)
                self.assertNotIn("interface TenGigabitEthernet1/1/4", commands)
                self.assertNotIn("interface Vlan1000", commands)
                self.assertEqual(expected_outcome == "apply_completed", "write memory" in commands)

    def test_isp_phase_two_verifies_102_and_saves_after_readback(self):
        cluster = app.get_cluster(app.load_inventory(Path("inventory.example.json")), "isp-01")
        facts = app.DeviceFacts("C9300-24T", ["FOCISP00001", "FOCISP00002"], "17.12.04",
                                ["Te1/1/8", "Te2/1/8"])
        cluster.update(enabled=True, expected_serials=facts.serials)
        gateway = "ip default-gateway 10.17.196.1"
        outputs = {
            "show switch": "*1 Active aaaa.aaaa.aaaa 15 V01 Ready\n 2 Standby bbbb.bbbb.bbbb 1 V01 Ready",
            "show vtp status": "VTP Operating Mode : Off",
            "show vlan id 1000": "1000 VLAN1000 active",
            "show running-config | section ^interface Vlan1000$":
                "interface Vlan1000\n ip address 10.17.196.102 255.255.255.0",
            "show running-config | include ^ip default-gateway": gateway,
            "show running-config | section ^interface Port-channel1$":
                "interface Port-channel1\n switchport mode trunk\n switchport trunk allowed vlan 1000",
            "show running-config | section ^interface TenGigabitEthernet1/1/8$":
                "interface TenGigabitEthernet1/1/8\n switchport mode trunk\n switchport trunk allowed vlan 1000"
                "\n channel-group 1 mode active",
            "show ip interface brief":
                "GigabitEthernet0/0 192.0.2.10 YES DHCP up up\nVlan1000 10.17.196.102 YES manual up up",
            "show ip ssh": "SSH Enabled - version 2.0",
            "show etherchannel summary": "1 Po1(SU) LACP Te1/1/8(P) Te2/1/8(P)",
            "show etherchannel load-balance": "src-dst-ip",
            "show spanning-tree summary": "Switch is in rapid-pvst mode",
            "show interfaces trunk": "Port Vlans allowed on trunk\nPo1 1000",
            app.ACCESS_PHASE_TWO_READBACK: "\n".join(app.ACCESS_PHASE_TWO_DEFAULTS),
            "ping 10.17.196.1 source Vlan1000": "Success rate is 100 percent (5/5)",
        }
        console = Mock()
        console.command.side_effect = lambda command, **kwargs: outputs.get(command, "")
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(app, "SerialConsole", return_value=console),
            patch.object(app, "collect_facts", return_value=facts),
        ):
            with patch.object(app, "REPORT_DIR", Path(tmp)):
                path = app.apply_access(cluster, facts, "/dev/demo", confirmation="APPLY isp-01",
                                        progress_callback=lambda _message: None)
                report = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual("apply_completed", report["outcome"])
        self.assertEqual("write memory", console.command.call_args.args[0])
        self.assertIn(call("interface TenGigabitEthernet2/1/8"), console.command.call_args_list)
        self.assertNotIn(call("interface TenGigabitEthernet1/1/8"), console.command.call_args_list)


FIRST_UPLINK_OUTPUTS = {
    "show vtp status": "VTP Operating Mode                : Off",
    "show vlan id 1000": "1000 VLAN1000                         active",
    "show running-config | section ^interface Port-channel1$":
        "interface Port-channel1\n switchport mode trunk\n switchport trunk allowed vlan 1000",
    "show running-config | section ^interface GigabitEthernet1/0/24$":
        "interface GigabitEthernet1/0/24\n switchport mode trunk\n switchport trunk allowed vlan 1000"
        "\n channel-group 1 mode active",
}

class AccessMemberPreconfigTests(unittest.TestCase):
    def _key(self):
        def ssh_string(value):
            return len(value).to_bytes(4, "big") + value
        return "ssh-rsa " + base64.b64encode(
            ssh_string(b"ssh-rsa") + ssh_string(b"\x01\x00\x01")
            + ssh_string(b"\x80" + b"k" * 127)
        ).decode() + " test-key"

    def test_preconfig_checks_reads_back_and_saves_without_reporting_secrets(self):
        facts = app.DeviceFacts(
            pid="C9300L-24P", serials=["FOC1234ABCD"], ios_xe="17.12.04",
            interfaces=["Gi1/0/24"], oob_ip="192.0.2.25", oob_up_up=True,
            ssh_v2_enabled=True,
        )
        cluster = {
            "id": "access-01", "name": "Access 01", "role": "access",
            "model": "C9300L-24P", "expected_serials": [],
        }
        public_key = self._key()
        key_data = public_key.split()[1]

        class FakeConsole:
            all_commands = []

            def __init__(self, *args, **kwargs):
                self.calls = 0

            def connect_and_enable(self):
                pass

            def command(self, command, timeout=20, **kwargs):
                self.calls += 1
                self.all_commands.append((command, kwargs))
                if command == "show crypto key mypubkey rsa":
                    return "No RSA key pair is present" if self.calls < 30 else "Key name: Switch.hya.local\nKey Data: 123"
                if command == "show ip ssh":
                    return "SSH Enabled - version 2.0"
                if command == "show switch":
                    return "*1 Active 0000.0000.0001 15 V12 Ready"
                if command.startswith("show running-config | include ^username"):
                    return "username hya-admin privilege 15 secret 9 HASHED"
                if command == "show running-config | section line vty":
                    return "line vty 0 15\n login local\n transport input ssh"
                if command == "show running-config | section line con 0":
                    return "line con 0\n login local"
                if command == "show running-config | section ip ssh pubkey-chain":
                    return f"username hya-admin\n key-string {key_data}"
                if command == "show running-config interface GigabitEthernet0/0":
                    return "interface GigabitEthernet0/0\n vrf forwarding Mgmt-vrf\n ip address dhcp"
                return FIRST_UPLINK_OUTPUTS.get(command, "OK")

            def close(self):
                pass

        FakeConsole.all_commands = []
        with tempfile.TemporaryDirectory() as tmp:
            with (
                patch.object(app, "REPORT_DIR", Path(tmp)),
                patch.object(app, "STATE_FILE", Path(tmp) / "deployment_state.json"),
                patch.object(app, "SerialConsole", FakeConsole),
                patch.object(app, "collect_facts", return_value=facts),
            ):
                report_path = app.preconfigure_access_member(
                    cluster, facts, "/dev/fake", "hya-admin", "hya.local", public_key,
                    confirmation="PRECONFIGURE access-01 FOC1234ABCD",
                    input_provider=Mock(side_effect=["account-secret1", "account-secret1"]),
                    progress_callback=lambda _message: None,
                )
            report = json.loads(report_path.read_text(encoding="utf-8"))
            deployment_state = json.loads((Path(tmp) / "deployment_state.json").read_text(encoding="utf-8"))

        self.assertEqual("preconfig_completed", report["outcome"])
        self.assertEqual([], report["errors"])
        self.assertEqual(
            "FOC1234ABCD",
            deployment_state["clusters"]["access-01"]["access_member_preconfig"]["serial"],
        )
        serialized = json.dumps(report)
        self.assertNotIn("account-secret1", serialized)
        self.assertNotIn(key_data, serialized)
        commands = [command for command, _ in FakeConsole.all_commands]
        self.assertIn("switch 1 priority 15", commands)
        self.assertLess(commands.index("switch 1 priority 15"), commands.index("configure terminal"))
        self.assertIn("line console 0", commands)
        self.assertIn("transport input ssh", commands)
        self.assertIn("crypto key generate rsa", commands)
        rsa_call = next(item for item in FakeConsole.all_commands if item[0] == "crypto key generate rsa")
        self.assertEqual(
            {"rsa_modulus": "2048", "rsa_replace_confirm": "no"},
            rsa_call[1]["prompt_responses"],
        )
        priority_call = next(item for item in FakeConsole.all_commands if item[0] == "switch 1 priority 15")
        self.assertEqual({"switch_priority_confirm": ""}, priority_call[1]["prompt_responses"])
        secret_command, secret_kwargs = next(
            item for item in FakeConsole.all_commands if item[0].startswith("username hya-admin privilege")
        )
        self.assertIn("account-secret1", secret_command)
        self.assertTrue(secret_kwargs["sensitive"])
        key_command, key_kwargs = next(
            item for item in FakeConsole.all_commands if item[0] == public_key
        )
        self.assertEqual(public_key, key_command)
        self.assertTrue(key_kwargs["sensitive"])
        self.assertEqual("write memory", commands[-1])

    def test_preconfig_applies_and_reads_back_cisco_ed25519_key_hash(self):
        fingerprint = "1337F6D8571153F88DA8CDA2A86C8716"
        username = "vietthang.dinh.adm"
        key_input = f"ssh-ed25519 {fingerprint}"
        facts = app.DeviceFacts(
            pid="C9300L-24T-4X", serials=["FVH3026M4T2"], ios_xe="17.18.03",
            interfaces=["Te1/1/4"], oob_ip="192.0.2.36", oob_up_up=True,
            ssh_v2_enabled=True,
        )
        cluster = {
            "id": "macbook-c9300l-pilot", "name": "MacBook pilot", "role": "access",
            "model": "C9300L-24T-4X", "expected_serials": [], "vlan1000_ip": "10.17.196.105",
        }

        class FakeConsole:
            commands = []

            def __init__(self, *args, **kwargs):
                pass

            def connect_and_enable(self):
                pass

            def command(self, command, **_kwargs):
                self.commands.append(command)
                if command == "show crypto key mypubkey rsa":
                    return "Key name: Switch.hya.local"
                if command == "show ip ssh":
                    return "SSH Enabled - version 2.0"
                if command == "show switch":
                    return "*1 Active 0000.0000.0001 15 V12 Ready"
                if command.startswith("show running-config | include ^username"):
                    return f"username {username} privilege 15 secret 9 HASHED"
                if command == "show running-config | section line vty":
                    return "line vty 0 15\n login local\n transport input ssh"
                if command == "show running-config | section line con 0":
                    return "line con 0\n login local"
                if command == "show running-config | section ip ssh pubkey-chain":
                    return f"username {username}\n key-hash ssh-ed25519 {fingerprint}"
                if command == "show running-config interface GigabitEthernet0/0":
                    return "interface GigabitEthernet0/0\n vrf forwarding Mgmt-vrf\n ip address dhcp"
                if command == "show running-config | section ^interface TenGigabitEthernet1/1/4$":
                    return ("interface TenGigabitEthernet1/1/4\n switchport mode trunk"
                            "\n switchport trunk allowed vlan 1000\n channel-group 1 mode active")
                if command == "show running-config | section ^interface Port-channel1$":
                    return "interface Port-channel1\n switchport mode trunk\n switchport trunk allowed vlan 1000"
                if command == "show running-config | section ^interface Vlan1000$":
                    return "interface Vlan1000\n ip address 10.17.196.105 255.255.255.0"
                if command == "show running-config | include ^ip default-gateway":
                    return "ip default-gateway 10.17.196.1"
                return FIRST_UPLINK_OUTPUTS.get(command, "OK")

            def close(self):
                pass

        FakeConsole.commands = []
        with tempfile.TemporaryDirectory() as tmp:
            with (
                patch.object(app, "REPORT_DIR", Path(tmp)),
                patch.object(app, "STATE_FILE", Path(tmp) / "deployment_state.json"),
                patch.object(app, "SerialConsole", FakeConsole),
                patch.object(app, "collect_facts", return_value=facts),
            ):
                report_path = app.preconfigure_access_member(
                    cluster, facts, "/dev/fake", username, "hya.local", key_input,
                    confirmation=f"PRECONFIGURE {cluster['id']} {facts.serials[0]}",
                    input_provider=Mock(side_effect=["account-secret1", "account-secret1"]),
                    progress_callback=lambda _message: None,
                )
            report = json.loads(report_path.read_text(encoding="utf-8"))

        self.assertEqual("preconfig_completed", report["outcome"])
        self.assertIn(f"key-hash ssh-ed25519 {fingerprint}", FakeConsole.commands)
        self.assertNotIn("key-string", FakeConsole.commands)
        self.assertNotIn(fingerprint, json.dumps(report))

    def test_reload_is_confirmed_then_post_boot_configuration_is_read_back(self):
        facts = app.DeviceFacts(
            pid="C9300L-24P", serials=["FOC1234ABCD"], ios_xe="17.12.04",
            interfaces=["Gi1/0/24"], oob_ip="192.0.2.25", oob_up_up=True,
            ssh_v2_enabled=True,
        )
        cluster = {"id": "access-01", "name": "Access 01", "role": "access", "model": "C9300L-24P"}

        class FakeSerial:
            def __init__(self):
                self.writes = []

            def write(self, data):
                self.writes.append(data)

        class FakeConsole:
            instance = None

            def __init__(self, *args, **kwargs):
                self.serial = FakeSerial()
                self.read_states = [("Proceed with reload? [confirm]", "reload_confirm"), ("Press RETURN to get started", "wake")]
                self.commands = []
                FakeConsole.instance = self

            def connect_and_enable(self):
                pass

            def command(self, command, timeout=20, **kwargs):
                self.commands.append(command)
                return {
                    "show switch": "*1 Active 0000.0000.0001 15 V02 Ready",
                    "show ip ssh": "SSH Enabled - version 2.0",
                    "show running-config | section line vty": "line vty 0 15\n login local\n transport input ssh",
                    "show running-config | section line con 0": "line con 0\n login local",
                    "show running-config | section ip ssh pubkey-chain": "username hya-admin\n key-string AAAA",
                }.get(command, "OK")

            def _read_until_state(self, timeout=15):
                return self.read_states.pop(0)

            def close(self):
                pass

        with tempfile.TemporaryDirectory() as tmp:
            with (
                patch.object(app, "REPORT_DIR", Path(tmp)),
                patch.object(app, "SerialConsole", FakeConsole),
                patch.object(app, "collect_facts", return_value=facts),
            ):
                returned_facts, errors, report_path = app.reload_and_verify_access_member(
                    cluster, "/dev/fake", "FOC1234ABCD", confirmation="RELOAD FOC1234ABCD",
                )
            report = json.loads(report_path.read_text(encoding="utf-8"))

        self.assertIs(returned_facts, facts)
        self.assertEqual([], errors)
        self.assertEqual("post_reload_verified", report["outcome"])
        self.assertIn(b"reload\r", FakeConsole.instance.serial.writes)
        self.assertIn(b"\r", FakeConsole.instance.serial.writes)

    def test_reload_wrong_confirmation_does_not_open_console(self):
        cluster = {"id": "access-01", "model": "C9300L-24P"}
        with patch.object(app, "SerialConsole") as console:
            with self.assertRaises(app.AppError):
                app.reload_and_verify_access_member(
                    cluster, "/dev/fake", "FOC1234ABCD", confirmation="RELOAD wrong",
                )
        console.assert_not_called()


if __name__ == "__main__":
    unittest.main()
