import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication
    import netdeploy_gui
except ImportError as exc:
    raise unittest.SkipTest(f"GUI dependencies are not installed: {exc}")


class DesktopWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt_app = QApplication.instance() or QApplication([])

    def test_window_starts_in_vietnamese_and_switches_to_english(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp)
            with (
                patch.object(netdeploy_gui.backend, "APP_DATA_DIR", app_dir),
                patch.object(netdeploy_gui.backend, "DEFAULT_INVENTORY", app_dir / "inventory.json"),
                patch.object(netdeploy_gui.backend, "STATE_FILE", app_dir / "deployment_state.json"),
            ):
                window = netdeploy_gui.MainWindow()
                window.show()
                self.qt_app.processEvents()
                self.assertTrue(window.isVisible())
                self.assertFalse(window.windowIcon().isNull())
                self.assertEqual("NetDeploy Console", window.windowTitle())
                self.assertIn(f"v{netdeploy_gui.backend.APP_VERSION} · Viet Thang Dinh",
                              window.subtitle_label.text())
                self.assertEqual("vi", window.locale)
                self.assertEqual("Nhận diện switch", window.preflight_button.text())
                self.assertEqual("Kiểm tra đăng nhập SSH OOB", window.verify_ssh_button.text())
                window.cluster_list.setCurrentRow(2)
                self.qt_app.processEvents()
                self.assertTrue(window.preconfig_button.isVisible())
                self.assertFalse(window.preconfig_button.isEnabled())
                window.last_facts = netdeploy_gui.backend.DeviceFacts(
                    "C9300L-24P", ["FOC1234ABCD"], "17.12.04", ["Gi1/0/24"]
                )
                window.last_facts_cluster = window.selected_cluster["id"]
                window._update_action_visibility()
                self.assertEqual("Chưa bật triển khai", window.cluster_state.text())
                self.assertIn("enabled: false", window.cluster_state.toolTip())
                self.assertFalse(window.preconfig_button.isEnabled())
                self.assertFalse(window.deploy_button.isEnabled())
                self.assertTrue(window.preflight_button.isEnabled())
                self.assertTrue(window.plan_button.isEnabled())
                window.selected_cluster["enabled"] = True
                window._render_selected_cluster()
                window._update_action_visibility()
                self.assertTrue(window.preconfig_button.isEnabled())
                self.assertFalse(window.reload_member_button.isVisible())
                (app_dir / "deployment_state.json").write_text(
                    '{"version":1,"clusters":{"access-01":{"access_member_preconfig":'
                    '{"model":"C9300L-24P","serial":"FOC1234ABCD"}}}}',
                    encoding="utf-8",
                )
                window._update_action_visibility()
                self.assertTrue(window.reload_member_button.isVisible())
                self.assertTrue(window.reload_member_button.isEnabled())

                window.language_combo.setCurrentIndex(window.language_combo.findData("en"))
                self.qt_app.processEvents()
                self.assertEqual("en", window.locale)
                self.assertEqual("Identify switch", window.preflight_button.text())
                self.assertEqual("Test OOB SSH login", window.verify_ssh_button.text())
                self.assertEqual("P1 · Pre-config first member", window.preconfig_button.text())
                self.assertEqual("Reload and recheck member", window.reload_member_button.text())
                self.assertEqual(
                    "Both switches do not have both profile SVL ports Up/Ready.",
                    window._translate_backend_text(
                        "SVL chưa có đủ hai cổng profile ở trạng thái Up/Ready trên cả hai switch."
                    ),
                )
                self.assertEqual(
                    "Chassis FOC1234 was staged with a different IOS XE; synchronize the pair before staging this chassis.",
                    window._translate_backend_text(
                        "Chassis FOC1234 đã stage khác IOS XE; đồng bộ cặp trước khi stage chassis này."
                    ),
                )
                window.close()

    def test_inventory_picker_and_reload_use_selected_full_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp)
            default = app_dir / "inventory.json"
            with (
                patch.multiple(
                    netdeploy_gui.backend, APP_DATA_DIR=app_dir, DEFAULT_INVENTORY=default,
                    STATE_FILE=app_dir / "deployment_state.json",
                ),
                patch.object(netdeploy_gui.backend, "discover_ports", return_value=[]),
            ):
                window = netdeploy_gui.MainWindow()
                selected = app_dir / "vendor" / "pilot.json"
                selected.parent.mkdir()
                selected.write_bytes(default.read_bytes())
                with patch.object(
                    netdeploy_gui.QFileDialog, "getOpenFileName", return_value=(str(selected), "")
                ):
                    window.browse_button.click()

                self.assertEqual("pilot.json", window.inventory_path.text())
                self.assertEqual(str(selected), window.inventory_path.toolTip())
                with patch.object(netdeploy_gui.backend, "load_inventory", wraps=netdeploy_gui.backend.load_inventory) as load:
                    window.reload_button.click()
                    load.assert_called_once_with(selected)
                window.close()

    def test_appearance_switch_keeps_selected_cluster_and_console_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp)
            prefs = app_dir / "preferences.json"
            prefs.write_text('{"language": "en"}', encoding="utf-8")
            with (
                patch.multiple(
                    netdeploy_gui.backend, APP_DATA_DIR=app_dir, DEFAULT_INVENTORY=app_dir / "inventory.json",
                    STATE_FILE=app_dir / "deployment_state.json",
                ),
                patch.object(netdeploy_gui.backend, "discover_ports", return_value=["/dev/pilot"]),
            ):
                window = netdeploy_gui.MainWindow()
                window.cluster_list.setCurrentRow(2)
                window.output.setPlainText("P2 identification in progress")
                self.assertIn("P2", window.cluster_details.text())
                self.assertEqual(11, window.appearance_combo.count())
                for index in range(window.appearance_combo.count()):
                    window.appearance_combo.setCurrentIndex(index)
                    style = netdeploy_gui.APPEARANCES[window.appearance_combo.itemData(index)]
                    self.assertEqual(window.inventory_rail, window.splitter.widget(int(style.rail_right)))
                    self.assertEqual(window.panels[style.order[0]], window.deployment_layout.itemAt(0).widget())
                    self.assertEqual("access-01", window.selected_cluster["id"])
                    self.assertEqual("/dev/pilot", window.port_combo.currentText())
                    self.assertEqual("P2 identification in progress", window.output.toPlainText())
                window.close()
                reopened = netdeploy_gui.MainWindow()
                self.assertEqual("recovery", reopened.appearance)
                self.assertEqual("en", reopened.locale)
                reopened.close()

    def test_confirmation_dialog_uses_clear_button_and_defaults_to_cancel(self):
        for locale, confirm_label, cancel_label in (
            ("vi", "Xác nhận và gửi lệnh", "Hủy"),
            ("en", "Confirm and send", "Cancel"),
        ):
            dialog = netdeploy_gui.ConfirmationDialog(
                "Confirm", "Review the target and change.", locale
            )
            self.assertEqual(confirm_label, dialog.confirm_button.text())
            self.assertEqual(cancel_label, dialog.cancel_button.text())
            self.assertTrue(dialog.cancel_button.isDefault())
            dialog.close()

    def test_isp_workspace_offers_management_plan_without_stack_controls(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp)
            with (
                patch.multiple(
                    netdeploy_gui.backend, APP_DATA_DIR=app_dir, DEFAULT_INVENTORY=app_dir / "inventory.json",
                    STATE_FILE=app_dir / "deployment_state.json",
                ),
                patch.object(netdeploy_gui.backend, "discover_ports", return_value=[]),
            ):
                window = netdeploy_gui.MainWindow()
                window.resize(900, 650)
                window.show()
                window.cluster_list.setCurrentRow(window.cluster_list.count() - 1)
                self.qt_app.processEvents()
                self.assertIn("Gi0/0: 10.17.196.102/24", window.cluster_details.text())
                self.assertNotIn("VLAN 1000", window.cluster_details.text())
                self.assertFalse(window.preconfig_button.isVisible())
                self.assertTrue(window.deploy_button.isVisible())
                self.assertEqual("Cấu hình Gi0/0", window.deploy_button.text())
                with patch.object(netdeploy_gui, "PlanDialog") as preview:
                    window.plan_button.click()
                    self.assertIn("no shutdown", preview.call_args.args[1])
                    self.assertNotIn("interface Vlan1000", preview.call_args.args[1])
                window.close()

    def test_task_completion_enables_preconfig_after_storing_facts(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp)
            with (
                patch.object(netdeploy_gui.backend, "APP_DATA_DIR", app_dir),
                patch.object(netdeploy_gui.backend, "DEFAULT_INVENTORY", app_dir / "inventory.json"),
                patch.object(netdeploy_gui.backend, "STATE_FILE", app_dir / "deployment_state.json"),
            ):
                window = netdeploy_gui.MainWindow()
                window.cluster_list.setCurrentRow(2)
                window.selected_cluster["enabled"] = True
                window.busy = True
                window.active_worker = object()
                facts = netdeploy_gui.backend.DeviceFacts(
                    "C9300L-24P", ["FOC1234ABCD"], "17.12.04", ["Gi1/0/24"]
                )

                def store_facts(_result):
                    window.last_facts = facts
                    window.last_facts_cluster = window.selected_cluster["id"]

                window._task_finished(None, store_facts)

                self.assertFalse(window.busy)
                self.assertTrue(window.preconfig_button.isEnabled())
                window.close()


if __name__ == "__main__":
    unittest.main()
