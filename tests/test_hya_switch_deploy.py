import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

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
    def test_example_inventory_is_valid(self):
        clusters = app.load_inventory(Path("inventory.example.json"))
        self.assertEqual(5, len(clusters))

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

    def test_trunk_vlan_parser_handles_ranges_and_rejects_invalid_output(self):
        output = """Port Vlans allowed on trunk
Po1 1000-1002,1200
Port Vlans allowed and active in management domain
Po1 1000-1002,1200
"""
        self.assertEqual({1000, 1001, 1002, 1200}, app.parse_trunk_allowed_vlans(output))
        self.assertIsNone(app.parse_trunk_allowed_vlans("Port Vlans allowed on trunk\nPo1 all\n"))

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
            "show ip interface brief vrf Mgmt-vrf": "GigabitEthernet0/0 192.0.2.25 YES DHCP up up",
            "show ip ssh": "SSH Enabled - version 2.0",
            "show switch": "*1 Active 0000.0000.0001 5 V02 Ready\n 2 Standby 0000.0000.0002 1 V02 Ready",
            "show etherchannel summary": "1 Po1(SU) LACP Gi1/0/24(P) Gi2/0/24(P)",
            "show etherchannel load-balance": "EtherChannel Load-Balancing Method: src-dst-ip",
            "show ip interface brief": "Vlan1000 10.17.196.105 YES manual up up",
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
        self.assertIn("write memory", FakeConsole.commands)
        self.assertIn("show switch", FakeConsole.commands)
        self.assertIn("show etherchannel load-balance", FakeConsole.commands)
        self.assertIn("ping 10.17.196.1 source Vlan1000", FakeConsole.commands)


if __name__ == "__main__":
    unittest.main()
