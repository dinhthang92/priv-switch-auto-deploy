#!/usr/bin/env python3
"""Windowed desktop interface for NetDeploy Console."""

from __future__ import annotations

import sys
import threading
import json
import re
from string import Template
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, QPoint, QRunnable, QThreadPool, QUrl, Qt, Signal, Slot
from PySide6.QtGui import QDesktopServices, QFontDatabase, QPainter, QPalette, QPen, QPolygon
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QFileDialog,
    QFrame,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QStyle,
    QStyleOptionComboBox,
    QVBoxLayout,
    QWidget,
    QInputDialog,
)

import netdeploy as backend
from netdeploy_appearance import APPEARANCES, colors


LANG = {
    "vi": {
        "title": backend.APP_NAME,
        "subtitle": "Triển khai thiết bị mạng qua console",
        "inventory": "Tệp inventory",
        "choose_file": "Chọn file…",
        "reload": "Tải lại",
        "choose_cluster": "Cụm switch",
        "no_cluster": "Chưa chọn cụm",
        "cluster_hint": "Chọn một cụm trong inventory để xem model và địa chỉ được cấp.",
        "console": "Cổng console",
        "scan_ports": "Quét cổng",
        "identify": "Nhận diện switch",
        "port_hint": "Nếu chỉ có một cổng, app tự chọn. Khi có nhiều cổng, chọn đúng adapter console.",
        "actions": "Cấu hình",
        "view_config": "Xem cấu hình",
        "view_access_config": "Xem cấu hình P2",
        "apply_access": "P2 · Áp cấu hình stack",
        "apply_isp": "Cấu hình Gi0/0",
        "view_isp_config": "Xem lệnh Gi0/0",
        "isp_detail": "IP quản trị Gi0/0: {ip}/24 (Mgmt-vrf)",
        "confirm_isp_prompt": "Sắp đặt Gi0/0 của {name} ({model}) thành {ip}/24 trong Mgmt-vrf và bật cổng. App chỉ lưu khi đọc lại đúng. Tiếp tục?",
        "busy_isp": "Đang cấu hình IP tĩnh Gi0/0",
        "status_isp_done": "Đã lưu cấu hình Gi0/0",
        "preconfig_member": "P1 · Chuẩn bị member đầu",
        "stage_svl": "Stage SVL",
        "results": "Nhật ký triển khai",
        "handover_checks": "Nghiệm thu",
        "verify_svl": "Kiểm tra SVL sau reboot",
        "verify_ssh": "Kiểm tra đăng nhập SSH OOB",
        "verify_svl_busy": "Đang kiểm tra cặp StackWise Virtual",
        "verify_ssh_busy": "Đang kiểm tra đăng nhập SSH OOB",
        "ssh_username_title": "Tài khoản SSH",
        "ssh_username_prompt": "Tên tài khoản local do quản trị viên cấp:",
        "ssh_password_prompt": "Mật khẩu SSH OOB (chỉ dùng cho lần kiểm tra này):",
        "verify_passed": "Kiểm tra đạt.",
        "verify_failed": "Kiểm tra chưa đạt:",
        "verification_report": "Báo cáo nghiệm thu: {path}",
        "open_report": "Mở báo cáo",
        "output_hint": "Kết quả nhận diện, trạng thái bước chạy và vị trí báo cáo sẽ hiện ở đây.",
        "ready": "Sẵn sàng",
        "load_inventory": "Đã tải {count} cụm.",
        "inventory_loaded": "Đã tải inventory: {path}",
        "approved": "Đã bật triển khai",
        "locked": "Chưa bật triển khai",
        "vlan_detail": "IP quản trị {phase}: {ip}/24 (VLAN 1000) · gateway 10.17.196.1",
        "expected_serials": "Serial dự kiến: {serials}",
        "port_single": "Đã tự chọn adapter. Bấm Nhận diện switch để xác nhận thiết bị.",
        "port_multiple": "Tìm thấy nhiều cổng. Chọn adapter console trong danh sách.",
        "port_none": "Chưa thấy cổng serial. Cắm adapter USB-console rồi bấm Quét cổng.",
        "port_placeholder": "Chọn hoặc nhập cổng",
        "error_title": "Không thể tiếp tục",
        "error_log": "LỖI: {message}",
        "error_status": "Có bước chưa hoàn tất · xem chi tiết trong nhật ký",
        "browse_title": "Chọn inventory",
        "inventory_filter": "JSON (*.json)",
        "select_port": "Chọn cổng console trước khi chạy nhận diện.",
        "busy_identify": "Đang nhận diện và kiểm tra switch",
        "start_log": "{label}…",
        "login_title": "Đăng nhập console",
        "device_found": "Nhận diện thiết bị:",
        "pid": "  PID: {value}",
        "serial": "  Serial chassis: {value}",
        "ios": "  IOS XE: {value}",
        "interfaces": "  Interface: {value}",
        "oob_ip": "  IP OOB: {value}",
        "ssh": "  SSHv2: {value}",
        "ssh_on": "đã bật",
        "not_read": "không đọc được",
        "not_assigned": "chưa có",
        "ssh_unknown": "chưa xác nhận",
        "optic": "  Optic: {value}",
        "preflight_failed": "Preflight KHÔNG ĐẠT:",
        "preflight_passed": "Preflight đạt.",
        "status_preflight_failed": "Preflight chưa đạt · không thể áp cấu hình",
        "status_preflight_passed": "Preflight đạt · có thể xem cấu hình",
        "report_path": "Báo cáo: {path}",
        "need_cluster": "Chọn cụm trong inventory trước.",
        "need_identify_ports": "Chạy nhận diện thành công trước để app lấy đúng tên cổng của chassis.",
        "preflight_block": "Preflight chưa đạt:\n• {errors}",
        "plan_title": "Cấu hình dự kiến · {name}",
        "review_apply": "Rà soát trước khi áp · {name}",
        "continue_confirm": "Tiếp tục xác nhận",
        "confirm_apply_title": "Xác nhận áp cấu hình",
        "confirm_apply_prompt": "Sắp gửi cấu hình cho cụm {name} ({model}), IP quản trị của cụm là {ip} trên VLAN 1000. App chỉ lưu cấu hình sau khi đọc lại đạt. Tiếp tục?",
        "confirm_send": "Xác nhận và gửi lệnh",
        "cancel_action": "Hủy",
        "cancelled": "Đã hủy · chưa gửi lệnh cấu hình",
        "locked_message": "Inventory đặt enabled: false cho cụm này. Bạn vẫn có thể nhận diện và xem cấu hình. Dùng tệp inventory đã được duyệt có enabled: true cho đúng cụm để triển khai.",
        "need_preflight_apply": "Chạy nhận diện thành công trước khi áp cấu hình.",
        "busy_apply": "Đang chạy P2 cho access stack",
        "busy_preconfig": "Đang pre-config member đầu",
        "preconfig_title": "Pre-config member đầu tiên",
        "preconfig_intro": "Chỉ cấu hình member đang nối console: SSH, user local, public key, console/VTY login và priority 15. P1 tắt VTP, tạo VLAN 1000 và thêm uplink member 1 vào Port-channel1 bằng LACP. Đọc preview để xem P1 đặt IP quản trị cho model này hay P2 mới đặt. Nhập một dòng .pub hoặc `ssh-ed25519 <fingerprint>` / `ssh-rsa <fingerprint>`; không nhập fingerprint trần.",
        "preconfig_username": "Tên user local",
        "preconfig_domain": "Domain cho RSA host key",
        "preconfig_public_key": "SSH public key / Cisco key-hash",
        "preconfig_continue": "Xem lệnh & tiếp tục",
        "preconfig_confirm_title": "Xác nhận pre-config member",
        "preconfig_confirm_prompt": "Sắp cấu hình PID {pid}, serial {serial}, tạo tài khoản SSH {username}, bật đăng nhập local, đặt priority 15 và thêm {uplink} vào Po1. App chỉ lưu sau khi đọc lại cấu hình đạt. Tiếp tục?",
        "preconfig_done": "Pre-config member đã lưu. Báo cáo: {report}",
        "status_preconfig_done": "Pre-config đã lưu · xem báo cáo và nghiệm thu SSH/OOB",
        "preconfig_need_identify": "Nhận diện đúng một member của profile access Catalyst 9300 trước khi pre-config.",
        "preconfig_saved_warning": "Cấu hình đã lưu nhưng OOB chưa có DHCP up/up; app chưa thể thử SSH qua mạng.",
        "reload_member": "Khởi động lại và kiểm tra",
        "busy_reload_member": "Đang reload và kiểm tra member",
        "reload_member_title": "Reload member đã pre-config",
        "reload_member_prompt": "Switch serial {serial} sẽ khởi động lại. Cấu hình pre-config đã được lưu trước đó. Bắt đầu reload?",
        "reload_member_done": "Kết quả sau reload: {report}",
        "status_reload_member_done": "Reload xong · xem báo cáo và kiểm tra SSH OOB",
        "apply_done": "Hoàn tất bước apply. Báo cáo: {report}",
        "status_apply_done": "Đã hoàn tất cấu hình · xem báo cáo và xác nhận SSH từ mạng quản trị",
        "status_apply_needs_review": "Đã gửi cấu hình · read-back chưa đạt, cần kiểm tra báo cáo",
        "status_verify_failed": "Nghiệm thu chưa đạt · xử lý các điều kiện trong báo cáo",
        "serial_prompt_title": "Chọn chassis",
        "serial_prompt": "Serial của chassis đang nối console:",
        "serial_mismatch": "Console hiện tại không nhận diện serial {serial}. Chọn đúng chassis rồi chạy nhận diện lại.",
        "need_preflight_stage": "Chạy nhận diện thành công trước để xem plan đúng với chassis.",
        "need_two_serials": "Khai báo đúng hai serial chassis trong inventory trước khi stage SVL.",
        "review_svl": "Rà soát SVL · {name} · {serial}",
        "confirm_stage_title": "Xác nhận stage",
        "confirm_stage_prompt": "Sắp stage StackWise Virtual trên cụm {name}, chassis serial {serial}. Tiếp tục?",
        "busy_stage": "Đang stage cấu hình StackWise Virtual",
        "stage_done": "Đã stage chassis. Báo cáo: {report}",
        "status_stage_done": "Đã stage chassis này · xem nhật ký để biết còn chassis nào",
        "dialog_plan_intro": "Rà soát cấu hình trước khi tiếp tục:",
        "close": "Đóng",
        "role_core": "Core",
        "role_server": "Server",
        "role_access": "Access",
        "status_no_device": "Sẵn sàng · chưa có thiết bị nào được cấu hình",
        "language": "Ngôn ngữ",
        "appearance": "Giao diện",
    },
    "en": {
        "title": backend.APP_NAME,
        "subtitle": "Network device provisioning over console",
        "inventory": "Inventory file",
        "choose_file": "Choose file…",
        "reload": "Reload",
        "choose_cluster": "Switch clusters",
        "no_cluster": "No cluster selected",
        "cluster_hint": "Select a cluster from inventory to see its model and assigned address.",
        "console": "Console port",
        "scan_ports": "Scan ports",
        "identify": "Identify switch",
        "port_hint": "One port is selected automatically. If several appear, choose the correct console adapter.",
        "actions": "Configuration",
        "view_config": "View configuration",
        "view_access_config": "View P2 plan",
        "apply_access": "P2 · Apply stack configuration",
        "apply_isp": "Configure Gi0/0",
        "view_isp_config": "View Gi0/0 plan",
        "isp_detail": "Gi0/0 management IP: {ip}/24 (Mgmt-vrf)",
        "confirm_isp_prompt": "This sets Gi0/0 on {name} ({model}) to {ip}/24 in Mgmt-vrf and enables the port. The app saves only after read-back succeeds. Continue?",
        "busy_isp": "Configuring the static Gi0/0 address",
        "status_isp_done": "Gi0/0 configuration saved",
        "preconfig_member": "P1 · Pre-config first member",
        "stage_svl": "Stage SVL",
        "results": "Deployment log",
        "handover_checks": "Handover checks",
        "verify_svl": "Verify SVL after reboot",
        "verify_ssh": "Test OOB SSH login",
        "verify_svl_busy": "Checking StackWise Virtual pair",
        "verify_ssh_busy": "Testing OOB SSH login",
        "ssh_username_title": "SSH account",
        "ssh_username_prompt": "Administrator-issued local username:",
        "ssh_password_prompt": "OOB SSH password (used for this check only):",
        "verify_passed": "Verification passed.",
        "verify_failed": "Verification needs attention:",
        "verification_report": "Handover report: {path}",
        "open_report": "Open report",
        "output_hint": "Device identification, step status, and report location appear here.",
        "ready": "Ready",
        "load_inventory": "Loaded {count} clusters.",
        "inventory_loaded": "Loaded inventory: {path}",
        "approved": "Deployment enabled",
        "locked": "Deployment disabled",
        "vlan_detail": "{phase} management IP: {ip}/24 (VLAN 1000) · gateway 10.17.196.1",
        "expected_serials": "Expected serials: {serials}",
        "port_single": "Adapter selected automatically. Use Identify switch to confirm the device.",
        "port_multiple": "Several ports found. Select the console adapter from the list.",
        "port_none": "No serial port found. Connect the USB console adapter, then scan again.",
        "port_placeholder": "Select or enter a port",
        "error_title": "Cannot continue",
        "error_log": "ERROR: {message}",
        "error_status": "A step needs attention · see the activity log",
        "browse_title": "Choose inventory",
        "inventory_filter": "JSON (*.json)",
        "select_port": "Select a console port before identifying the switch.",
        "busy_identify": "Identifying and checking the switch",
        "start_log": "{label}…",
        "login_title": "Console sign-in",
        "device_found": "Device identified:",
        "pid": "  PID: {value}",
        "serial": "  Chassis serial: {value}",
        "ios": "  IOS XE: {value}",
        "interfaces": "  Interfaces: {value}",
        "oob_ip": "  OOB IP: {value}",
        "ssh": "  SSHv2: {value}",
        "ssh_on": "enabled",
        "not_read": "not read",
        "not_assigned": "not assigned",
        "ssh_unknown": "not confirmed",
        "optic": "  Optics: {value}",
        "preflight_failed": "Preflight FAILED:",
        "preflight_passed": "Preflight passed.",
        "status_preflight_failed": "Preflight failed · configuration is blocked",
        "status_preflight_passed": "Preflight passed · ready to review configuration",
        "report_path": "Report: {path}",
        "need_cluster": "Select a cluster from inventory first.",
        "need_identify_ports": "Run a successful identification first so the app can use the chassis interface names.",
        "preflight_block": "Preflight failed:\n• {errors}",
        "plan_title": "Proposed configuration · {name}",
        "review_apply": "Review before applying · {name}",
        "continue_confirm": "Continue to confirmation",
        "confirm_apply_title": "Confirm configuration",
        "confirm_apply_prompt": "This will send the configuration to cluster {name} ({model}) with management IP {ip} on VLAN 1000. The app saves only after read-back succeeds. Continue?",
        "confirm_send": "Confirm and send",
        "cancel_action": "Cancel",
        "cancelled": "Cancelled · no configuration commands sent",
        "locked_message": "The inventory sets enabled: false for this cluster. You can still identify devices and review the plan. To deploy, load the approved inventory with enabled: true for this cluster.",
        "need_preflight_apply": "Run a successful identification before applying configuration.",
        "busy_apply": "Running Phase 2 on the access stack",
        "busy_preconfig": "Pre-configuring the first member",
        "preconfig_title": "Pre-configure the first member",
        "preconfig_intro": "Configures only the member connected to console: SSH, local user, public key, console/VTY login, and priority 15. Phase 1 turns off VTP, creates VLAN 1000, and adds the first member uplink to Port-channel1 with LACP. Review the preview for this model’s management IP settings. Enter one .pub line or `ssh-ed25519 <fingerprint>` / `ssh-rsa <fingerprint>`; do not enter a bare fingerprint.",
        "preconfig_username": "Local username",
        "preconfig_domain": "RSA host-key domain",
        "preconfig_public_key": "SSH public key / Cisco key-hash",
        "preconfig_continue": "Review commands & continue",
        "preconfig_confirm_title": "Confirm member pre-config",
        "preconfig_confirm_prompt": "This will configure PID {pid}, serial {serial}, create SSH account {username}, enable local login, set priority 15, and add {uplink} to Po1. The app saves only after read-back succeeds. Continue?",
        "preconfig_done": "Member pre-config saved. Report: {report}",
        "status_preconfig_done": "Pre-config saved · review the report and verify SSH/OOB",
        "preconfig_need_identify": "Identify exactly one member of a Catalyst 9300 access profile before pre-configuring it.",
        "preconfig_saved_warning": "Configuration was saved but OOB has no up/up DHCP address; the app could not test SSH over the network.",
        "reload_member": "Reload and recheck member",
        "busy_reload_member": "Reloading and checking the member",
        "reload_member_title": "Reload the pre-configured member",
        "reload_member_prompt": "Switch serial {serial} will reboot. Its pre-configuration was saved earlier. Start reload?",
        "reload_member_done": "Post-reload result: {report}",
        "status_reload_member_done": "Reload complete · review the report and verify OOB SSH",
        "apply_done": "Apply step complete. Report: {report}",
        "status_apply_done": "Configuration complete · review the report and confirm SSH from the management network",
        "status_apply_needs_review": "Configuration sent · read-back failed; review the report",
        "status_verify_failed": "Verification failed · resolve the items in the report",
        "serial_prompt_title": "Choose chassis",
        "serial_prompt": "Serial number of the chassis connected to console:",
        "serial_mismatch": "The current console did not identify serial {serial}. Connect to that chassis and identify it again.",
        "need_preflight_stage": "Run identification first so the plan uses this chassis's interfaces.",
        "need_two_serials": "Add exactly two chassis serials to inventory before staging SVL.",
        "review_svl": "Review SVL · {name} · {serial}",
        "confirm_stage_title": "Confirm SVL staging",
        "confirm_stage_prompt": "This will stage StackWise Virtual on cluster {name}, chassis serial {serial}. Continue?",
        "busy_stage": "Staging StackWise Virtual configuration",
        "stage_done": "Chassis staged. Report: {report}",
        "status_stage_done": "This chassis is staged · see activity log for the remaining chassis",
        "dialog_plan_intro": "Review the configuration before continuing:",
        "close": "Close",
        "role_core": "Core",
        "role_server": "Server",
        "role_access": "Access",
        "status_no_device": "Ready · no device configured yet",
        "language": "Language",
        "appearance": "Appearance",
    },
}


BACKEND_EN = (
    ("Tên đăng nhập console:", "Console username:"),
    ("Mật khẩu console:", "Console password:"),
    ("Pre-config member chỉ hỗ trợ profile access Catalyst 9300.", "Member pre-config supports Catalyst 9300 access profiles only."),
    ("Pre-config member yêu cầu console chỉ nhận diện đúng một chassis serial.", "Member pre-config requires the console to identify exactly one chassis serial."),
    ("SSH Ed25519 cần IOS XE 17.16.1 trở lên trên Catalyst 9300; dùng RSA key nếu IOS XE cũ hơn.", "SSH Ed25519 requires IOS XE 17.16.1 or later on Catalyst 9300; use an RSA key on earlier IOS XE releases."),
    ("SSH public key phải là một dòng OpenSSH duy nhất.", "The SSH public key must be one OpenSSH line."),
    ("SSH key cần là một dòng OpenSSH .pub, hoặc `ssh-ed25519 <fingerprint>` / `ssh-rsa <fingerprint>` dạng Cisco key-hash.", "SSH key must be one OpenSSH .pub line or `ssh-ed25519 <fingerprint>` / `ssh-rsa <fingerprint>` Cisco key-hash."),
    ("Fingerprint thiếu loại key; nhập `ssh-ed25519 <fingerprint>` hoặc `ssh-rsa <fingerprint>` theo tài khoản đã cấp.", "The fingerprint is missing its key type; enter `ssh-ed25519 <fingerprint>` or `ssh-rsa <fingerprint>` for the approved account."),
    ("Nhập một dòng: OpenSSH .pub hoặc ssh-ed25519/ssh-rsa kèm fingerprint Cisco.", "Enter one line: an OpenSSH .pub key or ssh-ed25519/ssh-rsa with a Cisco fingerprint."),
    ("SSH key cần là text ASCII một dòng.", "SSH key must be single-line ASCII text."),
    ("Phần base64 của SSH public key không hợp lệ.", "The SSH public key base64 data is invalid."),
    ("Cấu trúc binary SSH public key không hợp lệ hoặc không khớp loại key.", "The SSH public-key binary structure is invalid or does not match its key type."),
    ("Domain name SSH không hợp lệ.", "The SSH domain name is invalid."),
    ("Tên tài khoản local chỉ được gồm chữ, số, dấu chấm, gạch dưới hoặc gạch ngang.", "The local username may contain letters, numbers, dots, underscores, and hyphens only."),
    ("secret <nhập trong cửa sổ bảo mật>", "secret <entered in secure prompt>"),
    ("key-string <public key được che khỏi log>", "key-string <public key redacted from logs>"),
    ("Vào chế độ cấu hình", "Enter configuration mode"),
    ("Đặt switch priority 15", "Set switch priority 15"),
    ("Đặt domain cho SSH", "Set the SSH domain"),
    ("Nếu hỏi modulus, app nhập 2048; nếu hỏi thay key, app trả lời no.", "At the modulus prompt, the app enters 2048; if asked to replace a key, it answers no."),
    ("Tạo tài khoản local (đã che)", "Create local account (redacted)"),
    ("Bật SSHv2", "Enable SSHv2"),
    ("Mở cấu hình SSH public key", "Open SSH public-key configuration"),
    ("Gắn public key vào tài khoản", "Associate the public key with the account"),
    ("Nhập public key", "Enter the public key"),
    ("Gửi public key (đã che)", "Send public key (redacted)"),
    ("Kết thúc cấu hình public key", "Finish public-key configuration"),
    ("Tiếp tục cấu hình quản trị", "Continue management configuration"),
    ("Mở line VTY", "Configure VTY lines"),
    ("Bật local login cho VTY", "Enable local VTY login"),
    ("Chỉ cho SSH trên VTY", "Allow SSH only on VTY"),
    ("Mở line console", "Configure the console line"),
    ("Bật local login cho console", "Enable local console login"),
    ("Cấu hình cổng OOB", "Configure the OOB port"),
    ("Gắn cổng vào Mgmt-vrf", "Assign the port to Mgmt-vrf"),
    ("Nhận IP DHCP cho OOB", "Request DHCP for OOB"),
    ("Bật cổng OOB", "Enable the OOB port"),
    ("Tạo RSA host key 2048-bit", "Generate a 2048-bit RSA host key"),
    ("Kết thúc cấu hình", "Exit configuration mode"),
    ("Đọc lại: ", "Read-back: "),
    ("Lưu cấu hình đã kiểm tra", "Save the verified configuration"),
    ("Lưu running-config vào startup-config", "Save running-config to startup-config"),
    ("Gửi reload sau xác nhận người dùng", "Send reload after user confirmation"),
    ("Reload bị hủy: cần đúng cụm Catalyst 9300 và xác nhận RELOAD <serial>.", "Reload cancelled: select a Catalyst 9300 cluster and confirm RELOAD <serial>."),
    ("Không reload vì serial/model hiện tại không khớp pre-config đã lưu.", "Reload cancelled because the current PID/serial does not match the saved pre-config."),
    ("Switch không đưa ra prompt xác nhận reload; app không gửi xác nhận tự động.", "The switch did not show a reload confirmation prompt; the app did not confirm automatically."),
    ("Console chưa trở về trạng thái khởi động có thể nhận diện sau reload.", "The console did not return to a recognizable boot state after reload."),
    ("Switch không còn khớp lần nhận diện vừa duyệt:", "The switch no longer matches the reviewed identification:"),
    ("Không pre-config vì nhận diện chưa đạt:", "Member pre-config blocked because identification failed:"),
    ("Pre-config member đã được đọc lại và lưu; báo cáo không chứa mật khẩu hay public key.", "Member pre-config was read back and saved; the report contains no password or public key."),
    ("Đã lưu cấu hình; cổng OOB chưa nhận IP DHCP up/up để thử SSH từ mạng.", "Configuration was saved; OOB has no up/up DHCP address for a network SSH test."),
    ("Mật khẩu tài khoản local mới:", "New local account password:"),
    ("Nhập lại mật khẩu tài khoản để xác nhận:", "Re-enter the local account password to confirm:"),
    ("Mật khẩu tài khoản cần dài 8–128 ký tự ASCII, không có khoảng trắng hoặc ký tự lệnh.", "The account password must be 8–128 ASCII characters with no spaces or command characters."),
    ("Đã hủy nhập mật khẩu tài khoản; chưa áp cấu hình.", "Local account password entry was cancelled; no configuration was applied."),
    ("Hai lần nhập mật khẩu tài khoản không khớp; app chưa gửi mật khẩu.", "The local account passwords did not match; the app did not send a password."),
    ("Enable secret mới cho switch:", "New enable secret for the switch:"),
    ("Nhập lại enable secret để xác nhận:", "Re-enter the enable secret to confirm:"),
    ("Enable secret trống hoặc nhập không khớp sau 3 lần; app chưa gửi giá trị cuối.", "The enable secret was empty or did not match after three attempts; the app did not send the final value."),
    ("IOS XE báo hai lần enable secret không khớp. Hãy nhập lại cùng một giá trị vào hai ô; app không ghi secret vào log.", "IOS XE reported that the two enable-secret entries did not match. Enter the same value in both fields; the app does not log it."),
    ("IOS XE vẫn hỏi enable secret. Kiểm tra hai ô nhập trùng khớp; Catalyst 9300 IOS XE 17.7+ yêu cầu 10–32 ký tự, có chữ hoa, chữ thường và chữ số, đồng thời không chứa từ cisco. App chưa gửi lệnh cấu hình.", "IOS XE still asks for an enable secret. Ensure both entries match; Catalyst 9300 IOS XE 17.7+ requires 10–32 characters with uppercase, lowercase, and a digit, and cannot contain the word cisco. The app has not sent configuration commands."),
    ("Switch không trở về CLI sau khi nhận enable secret; app dừng để không trả lời nhầm prompt khởi tạo.", "The switch did not return to the CLI after receiving the enable secret; the app stopped rather than answering an unexpected setup prompt."),
    ("Switch vẫn chờ xác nhận enable secret sau 3 lần; app chưa gửi lệnh cấu hình.", "The switch still requested enable-secret confirmation after three attempts; the app did not send configuration commands."),
    ("Switch không trở về CLI sau bước xác nhận enable secret; app dừng trước khi gửi lệnh cấu hình.", "The switch did not return to the CLI after enable-secret confirmation; the app stopped before sending configuration commands."),
    ("Switch đang chờ xác nhận enable secret:", "The switch is waiting for enable-secret confirmation:"),
    ("Enable secret xác nhận không được để trống; app chưa gửi giá trị.", "Enable-secret confirmation cannot be blank; the app did not send a value."),
    ("Enable secret (giá trị đã đặt trong bước khởi tạo):", "Enable secret (the value set during first boot):"),
    ("Switch từ chối; nhập lại enable secret đã đặt lúc khởi tạo:", "The switch rejected it; re-enter the enable secret set during first boot:"),
    ("Không nhận được prompt enable password; app dừng trước khi cấu hình.", "No enable-password prompt was received; the app stopped before configuration."),
    ("Switch không chấp nhận enable secret sau 3 lần; app dừng và chưa gửi lệnh cấu hình.", "The switch did not accept the enable secret after three attempts; the app stopped without sending configuration commands."),
    ("Không xác định được prompt CLI; hãy đăng nhập thủ công rồi chạy lại.", "Could not identify the CLI prompt; sign in manually and try again."),
    ("Không vào được privileged EXEC (#); không tiếp tục cấu hình.", "Could not enter privileged EXEC (#); configuration stopped."),
    ("Đang thoát config mode về privileged EXEC", "Exiting configuration mode to privileged EXEC"),
    ("Switch vẫn ở config mode sau lệnh end; app dừng trước khi gửi lệnh đọc hoặc cấu hình.", "The switch is still in configuration mode after `end`; the app stopped before sending commands."),
    ("Không nhận được prompt CLI sau đăng nhập console.", "No CLI prompt was received after console login."),
    ("Không xác nhận được privileged EXEC prompt (#); app dừng trước khi gửi lệnh.", "Could not confirm a privileged EXEC prompt (#); the app stopped before sending commands."),
    ("Đã hủy nhập thông tin console.", "Console sign-in was cancelled."),
    ("LỖI: ", "ERROR: "),
    ("Không tìm thấy inventory:", "Inventory not found:"),
    ("Inventory JSON không hợp lệ:", "Invalid inventory JSON:"),
    ("Không phát hiện cổng serial.", "No serial port detected."),
    ("Không mở được cổng console", "Could not open console port"),
    ("Hết thời gian chờ phản hồi console;", "Timed out waiting for console response;"),
    ("Hết thời gian chờ phản hồi console; đã nhận dữ liệu nhưng không khớp prompt được hỗ trợ. App không hiển thị nội dung thô để tránh lộ thông tin console. Kiểm tra baud rate/trạng thái switch.", "Timed out waiting for the console. Data arrived, but did not match a supported prompt. Raw console text is hidden to protect sensitive information. Check the baud rate and switch state."),
    ("Hết thời gian chờ phản hồi console; không nhận được byte nào từ cổng đã chọn. Kiểm tra cáp, cổng USB console, baud rate và trạng thái switch.", "Timed out waiting for the console. No bytes arrived from the selected port. Check the cable, USB console port, baud rate, and switch state."),
    ("Switch báo lỗi CLI khi chạy lệnh:", "The switch returned a CLI error for command:"),
    ("Không đọc được PID đầy đủ", "Could not read the full PID"),
    ("PID thực tế ", "Detected PID "),
    (" khác model inventory ", " does not match inventory model "),
    ("Không đọc được serial thiết bị.", "Could not read the chassis serial."),
    ("Thiếu serial dự kiến ", "Expected serial is missing: "),
    ("Không đọc được phiên bản IOS XE.", "Could not read the IOS XE version."),
    ("Thiếu interface vật lý có số cổng /", "Missing physical interface ending in port /"),
    ("Inventory chưa có danh sách transceiver PID được duyệt cho cổng /", "Inventory has no approved transceiver PID list for port /"),
    ("Không đọc được transceiver PID trên interface ", "Could not read the transceiver PID on interface "),
    ("Transceiver ", "Transceiver "),
    (" trên ", " on "),
    (" không thuộc danh sách được duyệt.", " is not in the approved list."),
    ("Không đọc được nominal speed của transceiver trên ", "Could not read the transceiver nominal speed on "),
    ("profile yêu cầu ", "profile requires "),
    ("Cụm ví dụ đang bị khóa", "This sample cluster is locked"),
    ("Cụm tại vị trí ", "Cluster at position "),
    ("id chỉ được gồm chữ, số, dấu chấm, gạch dưới hoặc gạch ngang.", "id may contain only letters, numbers, dots, underscores, or hyphens."),
    ("Cụm ", "Cluster "),
    ("Khai báo đúng hai serial chassis", "Add exactly two chassis serials"),
    ("Cần điền sv_domain_id đã được dự án duyệt", "Enter the project-approved sv_domain_id"),
    ("Không áp cấu hình vì preflight không đạt:", "Configuration blocked because preflight failed:"),
    ("Không stage vì preflight không đạt:", "SVL staging blocked because preflight failed:"),
    ("Không tạo plan vì preflight không đạt:", "Could not create the plan because preflight failed:"),
    ("Cổng ", "Port "),
    (" đang kết nối serial ", " is connected to serial "),
    ("không phải chassis ", "not chassis "),
    ("Thiết bị thay đổi hoặc không còn khớp preflight:", "Device changed or no longer matches preflight:"),
    ("Không tìm thấy cổng serial.", "No serial port detected."),
    ("Chọn cổng console trước khi chạy nhận diện.", "Select a console port before identification."),
    ("Đã hủy nhập thông tin console.", "Console sign-in was cancelled."),
    ("Inventory cần là object JSON có version: 1.", "Inventory must be a JSON object with version: 1."),
    ("Inventory cần có danh sách clusters không rỗng.", "Inventory must contain a non-empty clusters list."),
    (" phải là object.", " must be an object."),
    (" thiếu trường ", " is missing field "),
    ("ID cụm bị trùng:", "Duplicate cluster ID:"),
    (": expected_serials phải là danh sách serial duy nhất dạng text.", ": expected_serials must be a list of unique serial strings."),
    ("Model chưa có profile:", "No profile exists for model:"),
    ("vai trò ", "role "),
    (" không khớp model ", " does not match model "),
    (" (vai trò ", " (profile role "),
    ("vlan1000_ip phải thuộc dải đã duyệt", "vlan1000_ip must be in the approved range"),
    ("approved_vlans phải là danh sách VLAN số hợp lệ và luôn có VLAN 1000.", "approved_vlans must be a list of valid VLAN numbers and include VLAN 1000."),
    ("Profile access hiện chỉ cấp tối đa ba IP trong dải .105–.107.", "The access profile currently supports only addresses .105–.107."),
    ("profile ISP yêu cầu IP Gi0/0 là", "the ISP profile requires the Gi0/0 IP to be"),
    ("profile ISP cần một hoặc hai serial thiết bị đã kiểm kê.", "the ISP profile requires one or two inventoried chassis serials."),
    ("Thiếu interface quản trị Gi0/0.", "Management interface Gi0/0 is missing."),
    ("Gi0/0 chưa có đúng IP tĩnh của profile ISP.", "Gi0/0 does not have the expected static ISP address."),
    ("Đọc lại Gi0/0 chưa đúng IP tĩnh, Mgmt-vrf hoặc no shutdown. Chưa lưu cấu hình.",
     "Gi0/0 read-back did not confirm the static IP, Mgmt-vrf, or no shutdown. Configuration was not saved."),
    ("IP quản trị ISP", "ISP management IP"),
    ("đã được cấp trong inventory.", "is already assigned in inventory."),
    ("Thứ tự inventory yêu cầu access #", "Inventory order requires access #"),
    (" dùng ", " to use "),
    (" đang dùng ", " is using "),
    ("Không có cụm ", "Cluster not found: "),
    ("Thiếu pyserial. Cài dependencies bằng:", "pyserial is missing. Install dependencies with:"),
    ("Đăng nhập console chưa thành công; xác thực lại bằng terminal ngoài app.", "Console sign-in failed; sign in using an external terminal and try again."),
    ("Không nhận được prompt sau lệnh ", "No CLI prompt was received after command "),
    ("deployment_state.json không hợp lệ:", "Invalid deployment_state.json:"),
    ("deployment_state.json có schema không hợp lệ.", "deployment_state.json has an invalid schema."),
    ("Cần stage đủ hai chassis trong inventory trước khi nghiệm thu SVL.", "Stage both chassis in the inventory before verifying SVL."),
    ("Hai chassis đã stage không ghi nhận cùng phiên bản IOS XE.", "The two staged chassis do not have the same recorded IOS XE version."),
    ("Domain ID trong trạng thái stage không khớp inventory.", "The staged domain ID does not match the inventory."),
    ("Model trong trạng thái stage không khớp inventory.", "The staged model does not match the inventory."),
    ("Phiên bản IOS XE sau reboot khác phiên bản đã stage.", "The post-reboot IOS XE version differs from the staged version."),
    ("Serial sau reboot không khớp chính xác cặp chassis trong inventory.", "The post-reboot serials do not exactly match the chassis pair in the inventory."),
    ("show stackwise-virtual chưa xác nhận StackWise Virtual đang Enabled.", "show stackwise-virtual did not confirm that StackWise Virtual is enabled."),
    ("Domain Number trong show stackwise-virtual không khớp inventory.", "The Domain Number in show stackwise-virtual does not match the inventory."),
    ("show switch chưa xác nhận đủ switch 1/2 với một Active và một Standby.", "show switch did not confirm switch 1/2 with one Active and one Standby."),
    ("Một member trong show switch chưa ở trạng thái Ready.", "A member in show switch is not Ready."),
    ("SVL chưa có đủ hai cổng profile ở trạng thái Up/Ready trên cả hai switch.", "Both switches do not have both profile SVL ports Up/Ready."),
    ("DAD chưa xác nhận đúng cổng profile ở trạng thái up trên cả hai switch.", "DAD did not confirm the profile port up on both switches."),
    ("Chưa đọc được IP DHCP trên GigabitEthernet0/0 trong Mgmt-vrf.", "Could not read a DHCP address on GigabitEthernet0/0 in Mgmt-vrf."),
    ("GigabitEthernet0/0 trong Mgmt-vrf chưa ở trạng thái up/up.", "GigabitEthernet0/0 in Mgmt-vrf is not up/up."),
    ("SSH phiên bản 2 chưa được xác nhận trên thiết bị.", "SSH version 2 is not confirmed on the device."),
    ("Địa chỉ OOB không phải IP hợp lệ.", "The OOB address is not a valid IP."),
    ("Tên tài khoản SSH không hợp lệ.", "The SSH username is invalid."),
    ("Mật khẩu SSH không được để trống.", "The SSH password cannot be empty."),
    ("SSH host key không khớp với known_hosts của hệ điều hành.", "The SSH host key does not match the operating-system known_hosts file."),
    ("Không xác thực được SSH. Kiểm tra host key trong known_hosts, đường mạng OOB, username và password.", "SSH authentication failed. Check the known_hosts host key, OOB route, username, and password."),
    ("Không kết nối được SSH tới IP OOB; kiểm tra route, firewall và dịch vụ SSH.", "Could not connect to the OOB IP over SSH; check the route, firewall, and SSH service."),
    ("Chưa có IP DHCP để kiểm tra SSH OOB.", "No DHCP address is available for the OOB SSH check."),
    ("Serial thiết bị qua console không khớp inventory.", "Console serial does not match the inventory."),
    (" enabled phải là true hoặc false.", " enabled must be true or false."),
    (": cụm đang bật cần đúng hai serial thiết bị đã kiểm kê.", ": enabled clusters require exactly two inventoried device serials."),
    ("Thiếu serial dự kiến: ", "Missing expected serials: "),
    ("Có serial member không nằm trong inventory: ", "Unexpected member serials not listed in inventory: "),
    ("Chưa có IP DHCP để kiểm tra SSH OOB.", "No DHCP address is available for the OOB SSH check."),
    ("Đăng nhập SSH OOB thành công; thông tin xác thực không được lưu.", "OOB SSH login succeeded; credentials were not stored."),
    ("Cấu hình và kiểm tra CLI đã đạt. Tiếp tục kiểm tra đăng nhập SSH OOB.", "Configuration and CLI checks passed. Continue by testing OOB SSH login."),
    (" đồng bộ cặp trước khi stage chassis này.", " synchronize the pair before staging this chassis."),
    ("Interface SVL ", "SVL interface "),
    (" không phải cổng HundredGigabitEthernet theo profile.", " is not the profile HundredGigabitEthernet port."),
    ("Interface DAD ", "DAD interface "),
    (" không phải cổng TwentyFiveGigabitEthernet theo profile.", " is not the profile TwentyFiveGigabitEthernet port."),
    (" đang disabled trong inventory", " is disabled in inventory"),
    ("C9500 cần đúng hai serial chassis trong expected_serials trước khi stage.", "C9500 staging requires exactly two chassis serials in expected_serials."),
    (" không thuộc cặp chassis trong inventory.", " is not part of the chassis pair in inventory."),
    ("Stage dừng tại ", "Staging stopped at "),
    ("Cấu hình dừng tại bước ", "Configuration stopped at step "),
    ("Lệnh apply hiện chỉ hỗ trợ profile Catalyst 9300 access; C9500 đang ở chế độ plan theo chassis.", "Apply currently supports Catalyst 9300 access profiles only; C9500 is staged per chassis."),
    ("chưa được phép apply.", "is not enabled for apply."),
    ("stage-svl chỉ dành cho C9500 StackWise Virtual.", "stage-svl is only for C9500 StackWise Virtual."),
    ("Profile C9500 chưa hỗ trợ apply tự động; hãy dùng plan để rà soát từng chassis.", "C9500 automatic apply is not available; use the per-chassis plan."),
    ("Thao tác không hợp lệ.", "Invalid action."),
)


@dataclass
class PromptRequest:
    prompt: str
    password: bool
    event: threading.Event = field(default_factory=threading.Event)
    result: str | None = None


class WorkerSignals(QObject):
    finished = Signal(object)
    failed = Signal(str)
    progress = Signal(str)
    request_input = Signal(object)


class Worker(QRunnable):
    def __init__(self, task: Callable[[Callable, Callable[[str], None]], Any]):
        super().__init__()
        self.task = task
        self.signals = WorkerSignals()

    @Slot()
    def run(self) -> None:
        def ask(prompt: str, password: bool = False) -> str | None:
            request = PromptRequest(prompt, password)
            self.signals.request_input.emit(request)
            request.event.wait()
            return request.result

        try:
            result = self.task(ask, self.signals.progress.emit)
        except Exception as exc:
            self.signals.failed.emit(str(exc))
        else:
            self.signals.finished.emit(result)


class Selector(QComboBox):
    """Draw the dropdown arrow above the styled button on both desktop platforms."""

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        rect = self.style().subControlRect(
            QStyle.ComplexControl.CC_ComboBox, option, QStyle.SubControl.SC_ComboBoxArrow, self
        )
        center = rect.center()
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            pen = QPen(self.palette().color(QPalette.ColorRole.Text), 1.6)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.drawPolyline(QPolygon([
                center + QPoint(-4, -2), center + QPoint(0, 2), center + QPoint(4, -2)
            ]))


class PlanDialog(QDialog):
    def __init__(self, title: str, commands: list[str], action_label: str | None = None,
                 locale: str = "vi", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(720, 520)
        layout = QVBoxLayout(self)
        intro = QLabel(LANG[locale]["dialog_plan_intro"])
        intro.setObjectName("dialogTitle")
        layout.addWidget(intro)
        plan = QPlainTextEdit()
        plan.setReadOnly(True)
        plan.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        plan.setPlainText("\n".join(commands))
        layout.addWidget(plan, 1)
        buttons = QDialogButtonBox()
        if action_label:
            self.action_button = buttons.addButton(action_label, QDialogButtonBox.ButtonRole.AcceptRole)
            self.action_button.setObjectName("primaryButton")
        cancel = buttons.addButton(LANG[locale]["close"], QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        cancel.clicked.connect(self.reject)
        layout.addWidget(buttons)


class ConfirmationDialog(QDialog):
    """A clear yes/no gate for a reviewed device change; never asks users to type a token."""

    def __init__(self, title: str, message: str, locale: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        prompt = QLabel(message)
        prompt.setWordWrap(True)
        layout.addWidget(prompt)

        buttons = QDialogButtonBox()
        self.confirm_button = buttons.addButton(
            LANG[locale]["confirm_send"], QDialogButtonBox.ButtonRole.AcceptRole
        )
        self.confirm_button.setObjectName("primaryButton")
        self.cancel_button = buttons.addButton(
            LANG[locale]["cancel_action"], QDialogButtonBox.ButtonRole.RejectRole
        )
        self.cancel_button.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.confirm_button.clicked.connect(self.accept)
        self.cancel_button.clicked.connect(self.reject)
        layout.addWidget(buttons)


class AccessMemberSetupDialog(QDialog):
    """Collect public setup values in memory only; never writes them to reports or inventory."""

    def __init__(self, locale: str, parent=None):
        super().__init__(parent)
        self.locale = locale
        self.setWindowTitle(LANG[locale]["preconfig_title"])
        self.resize(650, 410)
        layout = QVBoxLayout(self)
        intro = QLabel(LANG[locale]["preconfig_intro"])
        intro.setWordWrap(True)
        layout.addWidget(intro)

        form = QFormLayout()
        self.username = QLineEdit()
        self.username.setPlaceholderText("e.g. net-admin")
        self.domain = QLineEdit()
        self.domain.setPlaceholderText("example.net")
        self.public_key = QPlainTextEdit()
        self.public_key.setPlaceholderText("ssh-ed25519 AAAA... | ssh-ed25519 <32-character hash>")
        self.public_key.setMaximumHeight(105)
        form.addRow(LANG[locale]["preconfig_username"], self.username)
        form.addRow(LANG[locale]["preconfig_domain"], self.domain)
        form.addRow(LANG[locale]["preconfig_public_key"], self.public_key)
        layout.addLayout(form)

        buttons = QDialogButtonBox()
        continue_button = buttons.addButton(
            LANG[locale]["preconfig_continue"], QDialogButtonBox.ButtonRole.AcceptRole
        )
        continue_button.setObjectName("primaryButton")
        cancel_button = buttons.addButton(
            LANG[locale]["close"], QDialogButtonBox.ButtonRole.RejectRole
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        cancel_button.clicked.connect(self.reject)
        layout.addWidget(buttons)

    def values(self) -> tuple[str, str, str]:
        return self.username.text().strip(), self.domain.text().strip(), self.public_key.toPlainText().strip()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.preferences = self._load_preferences()
        language = self.preferences.get("language")
        self.locale = language if isinstance(language, str) and language in LANG else "vi"
        appearance = self.preferences.get("appearance")
        self.appearance = appearance if isinstance(appearance, str) and appearance in APPEARANCES else "rack"
        self.status_text = ""
        self.inventory_file = backend.DEFAULT_INVENTORY
        self.resize(1120, 800)
        self.setMinimumSize(900, 650)
        self.thread_pool = QThreadPool.globalInstance()
        self.active_worker: Worker | None = None
        self.clusters: list[dict[str, Any]] = []
        self.selected_cluster: dict[str, Any] | None = None
        self.last_facts: backend.DeviceFacts | None = None
        self.last_facts_cluster: str | None = None
        self.last_report: Path | None = None
        self.busy = False

        self._build_ui()
        backend.initialize_app_data()
        self.load_inventory()
        self.refresh_ports(show_message=False)
        self._set_status(self.t("ready"))

    def _load_preferences(self) -> dict:
        try:
            data = json.loads((backend.APP_DATA_DIR / "preferences.json").read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except (OSError, ValueError):
            pass
        return {}

    def t(self, key: str, **values: Any) -> str:
        return LANG[self.locale][key].format(**values)

    def _translate_backend_text(self, message: str, locale: str | None = None) -> str:
        language = locale or self.locale
        if language == "vi":
            return message
        exact = {
            "Chọn cụm trong inventory trước.": "Select a cluster from inventory first.",
            "Sẵn sàng · chưa có thiết bị nào được cấu hình": "Ready · no device configured yet",
            "Đã hủy · chưa gửi lệnh cấu hình": "Cancelled · no configuration commands sent",
            "Preflight KHÔNG ĐẠT:": "Preflight FAILED:",
            "Preflight đạt.": "Preflight passed.",
            "Đang nhận diện thiết bị:": "Device identified:",
            "Đã hủy nhập thông tin console.": "Console sign-in was cancelled.",
            "Cần stage đủ hai chassis trong inventory trước khi nghiệm thu SVL.": "Stage both chassis in the inventory before verifying SVL.",
            "Hai chassis đã stage không ghi nhận cùng phiên bản IOS XE.": "The two staged chassis do not have the same recorded IOS XE version.",
            "Domain ID trong trạng thái stage không khớp inventory.": "The staged domain ID does not match the inventory.",
            "Model trong trạng thái stage không khớp inventory.": "The staged model does not match the inventory.",
            "Phiên bản IOS XE sau reboot khác phiên bản đã stage.": "The post-reboot IOS XE version differs from the staged version.",
            "Serial sau reboot không khớp chính xác cặp chassis trong inventory.": "The post-reboot serials do not exactly match the chassis pair in the inventory.",
            "show stackwise-virtual chưa xác nhận StackWise Virtual đang Enabled.": "show stackwise-virtual did not confirm that StackWise Virtual is enabled.",
            "Domain Number trong show stackwise-virtual không khớp inventory.": "The Domain Number in show stackwise-virtual does not match the inventory.",
            "show switch chưa xác nhận đủ switch 1/2 với một Active và một Standby.": "show switch did not confirm switch 1/2 with one Active and one Standby.",
            "Một member trong show switch chưa ở trạng thái Ready.": "A member in show switch is not Ready.",
            "SVL chưa có đủ hai cổng profile ở trạng thái Up/Ready trên cả hai switch.": "Both switches do not have both profile SVL ports Up/Ready.",
            "DAD chưa xác nhận đúng cổng profile ở trạng thái up trên cả hai switch.": "DAD did not confirm the profile port up on both switches.",
            "Chưa đọc được IP DHCP trên GigabitEthernet0/0 trong Mgmt-vrf.": "Could not read a DHCP address on GigabitEthernet0/0 in Mgmt-vrf.",
            "GigabitEthernet0/0 trong Mgmt-vrf chưa ở trạng thái up/up.": "GigabitEthernet0/0 in Mgmt-vrf is not up/up.",
            "SSH phiên bản 2 chưa được xác nhận trên thiết bị.": "SSH version 2 is not confirmed on the device.",
            "Chưa có IP DHCP để kiểm tra SSH OOB.": "No DHCP address is available for the OOB SSH check.",
            "Đăng nhập SSH OOB thành công; thông tin xác thực không được lưu.": "OOB SSH login succeeded; credentials were not stored.",
            "Cấu hình và kiểm tra CLI đã đạt. Tiếp tục kiểm tra đăng nhập SSH OOB.": "Configuration and CLI checks passed. Continue by testing OOB SSH login.",
            "Cả hai chassis đã stage. Vendor có thể reboot theo runbook của dự án sau khi rà soát cáp và cấu hình hai đầu.": "Both chassis are staged. The vendor can reboot using the project runbook after checking cabling and both configurations.",
        }
        if message in exact:
            return exact[message]
        pattern_translations = (
            (r"Chassis (.+) đã stage khác (.+); đồng bộ cặp trước khi stage chassis này\.",
             "Chassis \\1 was staged with a different \\2; synchronize the pair before staging this chassis."),
            (r"Không đọc được PID đầy đủ từ show version/show inventory\.",
             "Could not read the full PID from show version/show inventory."),
            (r"PID thực tế (.+) khác model inventory (.+)\.",
             "Detected PID \\1 does not match inventory model \\2."),
            (r"Thiếu interface vật lý có số cổng /(\d+) trong show interfaces status\.",
             "Missing physical interface ending in port /\\1 in show interfaces status."),
            (r"Có nhiều interface cùng số cổng /(\d+); không phân giải được duy nhất\.",
             "Multiple interfaces end in port /\\1; the interface is ambiguous."),
            (r"Chưa đọc được transceiver trên interface (.+)\.",
             "Could not read the transceiver on interface \\1."),
            (r"Transceiver (.+) trên (.+) không thuộc danh sách được duyệt\.",
             "Transceiver \\1 on \\2 is not in the approved list."),
            (r"Transceiver trên (.+) có nominal speed (.+); profile yêu cầu (.+)\.",
             "Transceiver on \\1 has nominal speed \\2; profile requires \\3."),
            (r"Cụm (.+): vai trò (.+) không khớp model (.+) \(vai trò (.+)\)\.",
             "Cluster \\1: role \\2 does not match model \\3 (profile role \\4)."),
            (r"Cụm (.+): vlan1000_ip phải thuộc dải đã duyệt 10\.17\.196\.105–10\.17\.196\.107\.",
             "Cluster \\1: vlan1000_ip must be in the approved range 10.17.196.105–10.17.196.107."),
            (r"Cụm (.+): approved_vlans phải là danh sách VLAN số hợp lệ và luôn có VLAN 1000\.",
             "Cluster \\1: approved_vlans must contain valid VLAN IDs and always include VLAN 1000."),
            (r"Thứ tự inventory yêu cầu access #(\d+) dùng (.+); cụm (.+) đang dùng (.+)\.",
             "Inventory order requires access #\\1 to use \\2; cluster \\3 is using \\4."),
            (r"Không mở được cổng console (.+): (.+)", "Could not open console port \\1: \\2"),
            (r"Hết thời gian chờ phản hồi console; (.+)", "Timed out waiting for console response; \\1"),
        )
        for pattern, replacement in pattern_translations:
            if re.fullmatch(pattern, message):
                return re.sub(pattern, replacement, message)
        replacements = list(BACKEND_EN) + [
            ("Đã tải inventory: ", "Loaded inventory: "),
            ("Đã tải ", "Loaded "),
            (" cụm từ ", " clusters from "),
            ("Đang chạy: ", "Running: "),
            ("Preflight report: ", "Preflight report: "),
            ("Báo cáo: ", "Report: "),
            ("Nhận diện thiết bị:", "Device identified:"),
            ("Serial chassis:", "Chassis serial:"),
            ("Interface:", "Interfaces:"),
            ("IP OOB DHCP:", "OOB DHCP IP:"),
            ("SSHv2:", "SSHv2:"),
            ("không đọc được", "not read"),
            ("chưa xác nhận", "not confirmed"),
            ("chưa có", "not assigned"),
            ("đã bật", "enabled"),
            ("Preflight chưa đạt", "Preflight failed"),
            ("có thể xem cấu hình", "ready to review configuration"),
            ("không thể áp cấu hình", "configuration is blocked"),
            ("Hoàn tất bước apply. Báo cáo:", "Apply step complete. Report:"),
            ("Đã stage chassis. Báo cáo:", "Chassis staged. Report:"),
            ("Đã stage chassis. Còn chờ:", "Chassis staged. Waiting for:"),
            ("Chassis đã stage. Còn chờ:", "Chassis staged. Waiting for:"),
            ("Cả hai chassis đã stage.", "Both chassis are staged."),
            ("Vendor có thể reboot theo runbook của dự án", "The vendor can reboot according to the project runbook"),
        ]
        result = message
        for source, target in replacements:
            result = result.replace(source, target)
        return result

    def change_locale(self, index: int) -> None:
        language = self.language_combo.itemData(index)
        if language not in LANG or language == self.locale:
            return
        self.locale = language
        self._save_preferences()
        self._retranslate()

    def change_appearance(self, index: int) -> None:
        appearance = self.appearance_combo.itemData(index)
        if appearance not in APPEARANCES or appearance == self.appearance:
            return
        self.appearance = appearance
        self._apply_appearance()
        self._save_preferences()

    def _save_preferences(self) -> None:
        self.preferences.update(language=self.locale, appearance=self.appearance)
        try:
            backend.APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
            (backend.APP_DATA_DIR / "preferences.json").write_text(
                json.dumps(self.preferences, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        except OSError as exc:
            self._log(str(exc))

    def _retranslate(self) -> None:
        self.setWindowTitle(self.t("title"))
        self.subtitle_label.setText(f"{self.t('subtitle')} · v{backend.APP_VERSION} · {backend.APP_AUTHOR}")
        self.language_label.setText(self.t("language"))
        self.appearance_label.setText(self.t("appearance"))
        for index, appearance in enumerate(APPEARANCES.values()):
            self.appearance_combo.setItemText(index, appearance.names[self.locale == "en"])
        self.inventory_label.setText(self.t("inventory"))
        self.browse_button.setText(self.t("choose_file"))
        self.reload_button.setText(self.t("reload"))
        self.list_heading.setText(self.t("choose_cluster"))
        self.console_label.setText(self.t("console"))
        self.refresh_button.setText(self.t("scan_ports"))
        self.preflight_button.setText(self.t("identify"))
        self.action_heading.setText(self.t("actions"))
        self.preconfig_button.setText(self.t("preconfig_member"))
        self.stage_button.setText(self.t("stage_svl"))
        self.check_heading.setText(self.t("handover_checks"))
        self.verify_svl_button.setText(self.t("verify_svl"))
        self.verify_ssh_button.setText(self.t("verify_ssh"))
        self.reload_member_button.setText(self.t("reload_member"))
        self.output_title.setText(self.t("results"))
        self.report_button.setText(self.t("open_report"))
        self.output.setPlaceholderText(self.t("output_hint"))
        self.port_combo.lineEdit().setPlaceholderText(self.t("port_placeholder"))
        self._render_port_status()
        self._render_cluster_list()
        self._render_selected_cluster()
        if self.inventory_path.text():
            self.inventory_note.setText(self.t("load_inventory", count=len(self.clusters)))
        self._set_status(self.t("ready"))
        self._update_action_visibility()

    def _render_cluster_list(self) -> None:
        row = self.cluster_list.currentRow()
        self.cluster_list.blockSignals(True)
        self.cluster_list.clear()
        for cluster in self.clusters:
            enabled = cluster.get("enabled", True) is True
            role_key = {"core": "role_core", "server": "role_server", "access": "role_access"}.get(cluster["role"])
            role = self.t(role_key) if role_key else cluster["role"]
            label = f"{cluster['name']}\n{role} / {cluster['model']}"
            self.cluster_list.addItem(label)
            tooltip = label if enabled else f"{label}\n{self.t('locked_message')}"
            self.cluster_list.item(self.cluster_list.count() - 1).setToolTip(tooltip)
        if self.clusters:
            self.cluster_list.setCurrentRow(min(max(row, 0), len(self.clusters) - 1))
        self.cluster_list.blockSignals(False)

    def _render_selected_cluster(self) -> None:
        cluster = self.selected_cluster
        if not cluster:
            self.cluster_name.setText(self.t("no_cluster"))
            self.cluster_details.setText(self.t("cluster_hint"))
            self.cluster_state.hide()
            return
        role_key = {"core": "role_core", "server": "role_server", "access": "role_access"}.get(cluster["role"])
        role = self.t(role_key) if role_key else cluster["role"]
        details = [f"{role} / {cluster['model']} / {cluster['id']}"]
        if backend.is_isp_model(cluster["model"]):
            details.append(self.t("isp_detail", ip=cluster["oob_ip"]))
        if cluster.get("vlan1000_ip"):
            phase = "P1" if backend.PROFILES[cluster["model"]].get("management_in_phase_one") else "P2"
            details.append(self.t("vlan_detail", ip=cluster["vlan1000_ip"], phase=phase))
        if cluster.get("expected_serials"):
            details.append(self.t("expected_serials", serials=", ".join(cluster["expected_serials"])))
        self.cluster_name.setText(cluster["name"])
        self.cluster_details.setText("\n".join(details))
        enabled = cluster.get("enabled", True) is True
        self.cluster_state.setText(self.t("approved") if enabled else self.t("locked"))
        self.cluster_state.setToolTip("" if enabled else self.t("locked_message"))
        self.cluster_state.setProperty("approved", enabled)
        self.cluster_state.style().unpolish(self.cluster_state)
        self.cluster_state.style().polish(self.cluster_state)
        self.cluster_state.show()

    def _render_port_status(self) -> None:
        count = self.port_combo.count()
        note = "port_none" if not count else "port_single" if count == 1 else "port_multiple"
        self.port_note.setText(self.t(note))
        self.port_indicator.setProperty("detected", count > 0)
        self.port_indicator.style().unpolish(self.port_indicator)
        self.port_indicator.style().polish(self.port_indicator)

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("appRoot")
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        masthead = QFrame()
        masthead.setObjectName("masthead")
        header = QHBoxLayout(masthead)
        header.setContentsMargins(24, 14, 24, 14)
        header.setSpacing(14)
        faceplate = QFrame()
        faceplate.setObjectName("faceplate")
        ports = QGridLayout(faceplate)
        ports.setContentsMargins(8, 8, 8, 8)
        ports.setSpacing(3)
        for row in range(2):
            for column in range(3):
                port = QFrame()
                port.setObjectName("faceplatePort")
                port.setFixedSize(6, 5)
                ports.addWidget(port, row, column)
        header.addWidget(faceplate, 0, Qt.AlignmentFlag.AlignVCenter)
        title_stack = QVBoxLayout()
        title_stack.setSpacing(1)
        title = QLabel(backend.APP_NAME)
        title.setObjectName("appTitle")
        self.subtitle_label = QLabel()
        self.subtitle_label.setObjectName("mastheadText")
        title_stack.addWidget(title)
        title_stack.addWidget(self.subtitle_label)
        header.addLayout(title_stack)
        header.addStretch(1)
        self.appearance_label = QLabel()
        self.appearance_label.setObjectName("mastheadText")
        header.addWidget(self.appearance_label)
        self.appearance_combo = Selector()
        self.appearance_combo.setObjectName("appearanceSelector")
        self.appearance_label.setBuddy(self.appearance_combo)
        for key, appearance in APPEARANCES.items():
            self.appearance_combo.addItem(appearance.names[self.locale == "en"], key)
        self.appearance_combo.setCurrentIndex(self.appearance_combo.findData(self.appearance))
        self.appearance_combo.currentIndexChanged.connect(self.change_appearance)
        header.addWidget(self.appearance_combo)
        self.language_label = QLabel()
        self.language_label.setObjectName("mastheadText")
        header.addWidget(self.language_label)
        self.language_combo = Selector()
        self.language_combo.setObjectName("languageSelector")
        self.language_label.setBuddy(self.language_combo)
        self.language_combo.addItem("Tiếng Việt", "vi")
        self.language_combo.addItem("English", "en")
        self.language_combo.setCurrentIndex(self.language_combo.findData(self.locale))
        self.language_combo.currentIndexChanged.connect(self.change_locale)
        header.addWidget(self.language_combo)
        root_layout.addWidget(masthead)

        splitter = QSplitter()
        splitter.setHandleWidth(16)
        splitter.setChildrenCollapsible(False)

        left = QFrame()
        left.setObjectName("inventoryRail")
        left.setMinimumWidth(232)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(14, 14, 14, 14)
        left_layout.setSpacing(9)
        self.list_heading = QLabel()
        self.list_heading.setObjectName("sectionTitle")
        left_layout.addWidget(self.list_heading)
        self.cluster_list = QListWidget()
        self.cluster_list.setObjectName("clusterList")
        self.cluster_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.cluster_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.list_heading.setBuddy(self.cluster_list)
        self.cluster_list.currentRowChanged.connect(self.select_cluster)
        left_layout.addWidget(self.cluster_list, 1)

        inventory_panel = QWidget()
        inventory_layout = QVBoxLayout(inventory_panel)
        inventory_layout.setContentsMargins(0, 0, 0, 0)
        inventory_layout.setSpacing(9)
        self.inventory_label = QLabel()
        self.inventory_label.setObjectName("sectionTitle")
        inventory_layout.addWidget(self.inventory_label)
        self.inventory_path = QLineEdit()
        self.inventory_path.setObjectName("inventoryPath")
        self.inventory_path.setReadOnly(True)
        self.inventory_path.setMinimumWidth(0)
        self.inventory_label.setBuddy(self.inventory_path)
        inventory_layout.addWidget(self.inventory_path)
        inventory_row = QHBoxLayout()
        self.browse_button = QPushButton()
        self.browse_button.clicked.connect(self.browse_inventory)
        inventory_row.addWidget(self.browse_button, 1)
        self.reload_button = QPushButton()
        self.reload_button.clicked.connect(lambda: self.load_inventory())
        inventory_row.addWidget(self.reload_button)
        inventory_layout.addLayout(inventory_row)
        self.inventory_note = QLabel("")
        self.inventory_note.setWordWrap(True)
        self.inventory_note.setObjectName("muted")
        inventory_layout.addWidget(self.inventory_note)
        left_layout.addWidget(inventory_panel)
        splitter.addWidget(left)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(10)

        summary = QFrame()
        summary.setObjectName("clusterSummary")
        summary_layout = QVBoxLayout(summary)
        summary_layout.setContentsMargins(20, 13, 16, 14)
        summary_layout.setSpacing(4)
        summary_header = QHBoxLayout()
        self.cluster_name = QLabel()
        self.cluster_name.setObjectName("clusterTitle")
        self.cluster_name.setWordWrap(True)
        summary_header.addWidget(self.cluster_name, 1)
        self.cluster_state = QLabel("—")
        self.cluster_state.setObjectName("statusPill")
        summary_header.addWidget(self.cluster_state, 0, Qt.AlignmentFlag.AlignTop)
        summary_layout.addLayout(summary_header)
        self.cluster_details = QLabel()
        self.cluster_details.setObjectName("muted")
        self.cluster_details.setWordWrap(True)
        summary_layout.addWidget(self.cluster_details)
        right_layout.addWidget(summary)

        console = QFrame()
        console.setObjectName("panel")
        console_layout = QVBoxLayout(console)
        console_layout.setContentsMargins(18, 14, 18, 14)
        console_head = QHBoxLayout()
        self.console_label = QLabel()
        self.console_label.setObjectName("sectionTitle")
        console_head.addWidget(self.console_label)
        console_head.addStretch(1)
        self.refresh_button = QPushButton()
        self.refresh_button.clicked.connect(self.refresh_ports)
        console_head.addWidget(self.refresh_button)
        console_layout.addLayout(console_head)
        port_row = QHBoxLayout()
        self.port_combo = Selector()
        self.port_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.port_combo.setMinimumContentsLength(14)
        self.port_combo.setEditable(True)
        self.port_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.console_label.setBuddy(self.port_combo)
        port_row.addWidget(self.port_combo, 1)
        self.preflight_button = QPushButton()
        self.preflight_button.setObjectName("primaryButton")
        self.preflight_button.clicked.connect(self.preflight_selected)
        port_row.addWidget(self.preflight_button)
        console_layout.addLayout(port_row)
        self.port_note = QLabel()
        self.port_note.setObjectName("muted")
        self.port_note.setWordWrap(True)
        note_row = QHBoxLayout()
        note_row.setSpacing(7)
        self.port_indicator = QFrame()
        self.port_indicator.setObjectName("portIndicator")
        self.port_indicator.setFixedSize(8, 8)
        note_row.addWidget(self.port_indicator)
        note_row.addWidget(self.port_note, 1)
        console_layout.addLayout(note_row)
        right_layout.addWidget(console)

        workflow = QFrame()
        workflow.setObjectName("panel")
        workflow_layout = QGridLayout(workflow)
        workflow_layout.setContentsMargins(18, 12, 18, 12)
        workflow_layout.setSpacing(8)
        action_buttons = QWidget()
        actions = QHBoxLayout(action_buttons)
        actions.setContentsMargins(0, 0, 0, 0)
        self.action_heading = QLabel()
        self.action_heading.setObjectName("sectionTitle")
        workflow_layout.addWidget(self.action_heading, 0, 0)
        self.plan_button = QPushButton()
        self.plan_button.clicked.connect(self.preview_plan)
        actions.addWidget(self.plan_button)
        self.deploy_button = QPushButton()
        self.deploy_button.setObjectName("primaryButton")
        self.deploy_button.clicked.connect(self.apply_selected)
        self.preconfig_button = QPushButton()
        self.preconfig_button.clicked.connect(self.preconfigure_access_member_selected)
        actions.addWidget(self.preconfig_button)
        actions.addWidget(self.deploy_button)
        self.stage_button = QPushButton()
        self.stage_button.setObjectName("primaryButton")
        self.stage_button.clicked.connect(self.stage_selected)
        actions.addWidget(self.stage_button)
        actions.addStretch(1)
        workflow_layout.addWidget(action_buttons, 0, 1)

        check_buttons = QWidget()
        checks = QHBoxLayout(check_buttons)
        checks.setContentsMargins(0, 0, 0, 0)
        self.check_heading = QLabel()
        self.check_heading.setObjectName("sectionTitle")
        workflow_layout.addWidget(self.check_heading, 1, 0)
        self.verify_svl_button = QPushButton()
        self.verify_svl_button.clicked.connect(self.verify_svl_selected)
        checks.addWidget(self.verify_svl_button)
        self.verify_ssh_button = QPushButton()
        self.verify_ssh_button.clicked.connect(self.verify_ssh_selected)
        checks.addWidget(self.verify_ssh_button)
        self.reload_member_button = QPushButton()
        self.reload_member_button.setObjectName("restartButton")
        self.reload_member_button.clicked.connect(self.reload_preconfigured_member)
        checks.addWidget(self.reload_member_button)
        checks.addStretch(1)
        workflow_layout.addWidget(check_buttons, 1, 1)
        right_layout.addWidget(workflow)

        output_panel = QFrame()
        output_panel.setObjectName("outputPanel")
        output_layout = QVBoxLayout(output_panel)
        output_layout.setContentsMargins(12, 8, 12, 10)
        output_head = QHBoxLayout()
        self.output_title = QLabel()
        self.output_title.setObjectName("outputTitle")
        output_head.addWidget(self.output_title)
        output_head.addStretch(1)
        self.report_button = QPushButton()
        self.report_button.setObjectName("reportButton")
        self.report_button.setEnabled(False)
        self.report_button.clicked.connect(self.open_report)
        output_head.addWidget(self.report_button)
        output_layout.addLayout(output_head)
        self.output = QPlainTextEdit()
        self.output.setObjectName("outputConsole")
        self.output.setReadOnly(True)
        self.output.setPlaceholderText(self.t("output_hint"))
        self.output.setMaximumBlockCount(1200)
        output_layout.addWidget(self.output, 1)
        right_layout.addWidget(output_panel, 1)

        splitter.addWidget(right)
        workspace = QVBoxLayout()
        workspace.setSpacing(0)
        workspace.addWidget(splitter)
        root_layout.addLayout(workspace, 1)
        self.workspace_layout = workspace
        self.splitter = splitter
        self.inventory_rail = left
        self.inventory_rail_layout = left_layout
        self.inventory_panel = inventory_panel
        self.workflow_layout = workflow_layout
        self.workflow_rows = (
            (self.action_heading, action_buttons), (self.check_heading, check_buttons),
        )
        self.deployment_layout = right_layout
        self.panels = {"summary": summary, "console": console, "workflow": workflow, "output": output_panel}

        self.status_label = QLabel("")
        self.status_label.setObjectName("statusLine")
        root_layout.addWidget(self.status_label)
        self.setCentralWidget(root)
        self._apply_appearance()
        self._retranslate()
        self._update_action_visibility()

    def _apply_appearance(self) -> None:
        appearance = APPEARANCES[self.appearance]
        rail_index = int(appearance.rail_right)
        self.splitter.insertWidget(rail_index, self.inventory_rail)
        self.splitter.setStretchFactor(rail_index, 0)
        self.splitter.setStretchFactor(1 - rail_index, 1)
        remainder = max(self.width() - appearance.rail_width, 600)
        self.splitter.setSizes(
            [remainder, appearance.rail_width] if appearance.rail_right else [appearance.rail_width, remainder]
        )
        margins = (12, 10, 12, 8) if appearance.compact else (20, 16, 20, 12)
        self.workspace_layout.setContentsMargins(*margins)
        self.deployment_layout.setSpacing(6 if appearance.compact else 10)
        self.inventory_rail_layout.removeWidget(self.inventory_panel)
        if appearance.inventory_first:
            self.inventory_rail_layout.insertWidget(0, self.inventory_panel)
        else:
            self.inventory_rail_layout.addWidget(self.inventory_panel)
        rows = self.workflow_rows[::-1] if appearance.checks_first else self.workflow_rows
        for row, widgets in enumerate(rows):
            for column, widget in enumerate(widgets):
                self.workflow_layout.removeWidget(widget)
                self.workflow_layout.addWidget(widget, row, column)

        for panel in self.panels.values():
            self.deployment_layout.removeWidget(panel)
        for name in appearance.order:
            self.deployment_layout.addWidget(self.panels[name], int(name == "output"))

        action_order = (self.plan_button, self.preconfig_button, self.deploy_button, self.stage_button)
        check_order = (self.verify_svl_button, self.verify_ssh_button, self.reload_member_button)
        inventory_order = (self.inventory_path, self.browse_button, self.reload_button)
        rail_order = (
            (*inventory_order, self.cluster_list) if appearance.inventory_first
            else (self.cluster_list, *inventory_order)
        )
        controls = {
            "summary": (),
            "console": (self.refresh_button, self.port_combo, self.preflight_button),
            "workflow": check_order + action_order if appearance.checks_first else action_order + check_order,
            "output": (self.report_button, self.output),
        }
        tab_order = [
            self.appearance_combo, self.language_combo, *rail_order,
            *(control for section in appearance.order for control in controls[section]),
        ]
        for first, second in zip(tab_order, tab_order[1:]):
            self.setTabOrder(first, second)

        families = QFontDatabase.families()
        font = next(
            (family for family in ("Avenir Next", "Segoe UI") if family in families),
            QApplication.font().family(),
        )
        mono = next(
            (family for family in ("Menlo", "Consolas") if family in families),
            QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family(),
        )
        style = Template("""
            QWidget { color: $INK; font-family: "$UI_FONT"; font-size: 14px; }
            QWidget#appRoot, QDialog { background: $PAPER; }
            QFrame#masthead { background: $HEADER; border-bottom: 3px solid $ACCENT; }
            QFrame#faceplate { background: $HEADER_HOVER; border: 1px solid $HEADER_EDGE; border-radius: 5px; }
            QFrame#faceplatePort { background: $HEADER_LABEL; border-radius: 1px; }
            QLabel#appTitle { color: $ON_HEADER; font-size: 25px; font-weight: 700; }
            QLabel#mastheadText { color: $HEADER_LABEL; font-size: 13px; }
            QFrame#inventoryRail, QFrame#panel {
                background: $SURFACE; border: 1px solid $PANEL_BORDER; border-radius: ${RADIUS}px;
            }
            QFrame#clusterSummary {
                background: $SUMMARY; border: 1px solid $PANEL_BORDER; border-left: 4px solid $ACCENT;
                border-radius: ${RADIUS}px;
            }
            QLabel#clusterTitle { font-size: 23px; font-weight: 700; }
            QLabel#sectionTitle, QLabel#dialogTitle { font-size: 15px; font-weight: 700; }
            QLabel#muted { color: $QUIET; font-size: 13px; }
            QLabel#statusPill {
                background: $LOCKED_BG; color: $LOCKED; border-radius: 4px; padding: 4px 8px;
                font-size: 12px; font-weight: 700;
            }
            QLabel#statusPill[approved="true"] { background: $CHECKED_BG; color: $CHECKED; }
            QFrame#portIndicator { background: $WARNING; border-radius: 4px; }
            QFrame#portIndicator[detected="true"] { background: $DETECTED; }
            QLabel#statusLine {
                background: $SOFT; color: $QUIET; border-top: 1px solid $PANEL_BORDER;
                padding: 6px 22px; font-size: 13px;
            }
            QLineEdit, QComboBox, QPlainTextEdit, QListWidget {
                background: $SURFACE; border: 1px solid $FIELD_BORDER; border-radius: 5px; padding: 6px 9px;
                selection-background-color: $SELECTED; selection-color: $INK;
            }
            QLineEdit, QPlainTextEdit { placeholder-text-color: $QUIET; }
            QToolTip { background: $SURFACE; color: $INK; border: 1px solid $FIELD_BORDER; }
            QLineEdit#inventoryPath { font-size: 12px; }
            QComboBox { padding-right: 22px; }
            QComboBox::drop-down { width: 21px; border-left: 1px solid $PANEL_BORDER; }
            QComboBox::down-arrow { image: none; }
            QComboBox QLineEdit { border: 0; padding: 0; background: transparent; }
            QComboBox#languageSelector { min-width: 86px; }
            QComboBox#appearanceSelector { min-width: 94px; }
            QComboBox QAbstractItemView {
                background: $SURFACE; color: $INK; selection-background-color: $SELECTED; selection-color: $INK;
            }
            QPlainTextEdit { font-family: "$MONO_FONT"; font-size: 13px; }
            QListWidget#clusterList { border: 1px solid transparent; padding: 0; outline: 0; }
            QListWidget::item {
                padding: ${ITEM_Y}px 7px; border-left: 3px solid transparent; border-bottom: 1px solid $PANEL_BORDER;
            }
            QListWidget::item:hover { background: $HOVER; }
            QListWidget::item:selected {
                background: $SELECTED; color: $INK; border-left-color: $ACCENT;
            }
            QPushButton {
                background: $SURFACE; border: 1px solid $FIELD_BORDER; border-radius: 5px;
                padding: ${BUTTON_Y}px 10px; font-weight: 600;
            }
            QPushButton:hover { background: $HOVER; }
            QPushButton:pressed { background: $SELECTED; }
            QPushButton#primaryButton { color: $ON_ACCENT; background: $ACCENT; border-color: $ACCENT; }
            QPushButton#primaryButton:hover { background: $ACCENT_HOVER; }
            QPushButton#primaryButton:pressed { background: $ACCENT_PRESSED; }
            QPushButton#restartButton { color: $CAUTION; border-color: $WARNING; }
            QPushButton#restartButton:hover { background: $LOCKED_BG; }
            QPushButton:disabled, QPushButton#primaryButton:disabled {
                color: $QUIET; background: $SOFT; border-color: $PANEL_BORDER;
            }
            QFrame#outputPanel { background: $HEADER; border: 1px solid $HEADER; border-radius: ${RADIUS}px; }
            QLabel#outputTitle { color: $ON_HEADER; font-size: 15px; font-weight: 700; }
            QPushButton#reportButton { color: $ON_HEADER; background: $HEADER_HOVER; border-color: $HEADER_EDGE; }
            QPushButton#reportButton:hover { background: $HEADER_EDGE; }
            QPushButton#reportButton:disabled { color: $HEADER_LABEL; background: $HEADER; border-color: $HEADER_EDGE; }
            QPlainTextEdit#outputConsole {
                background: $TERMINAL; color: $LOG_TEXT; placeholder-text-color: $LOG_MUTED;
                border-color: $LOG_BORDER; padding: 7px;
            }
            QScrollBar:vertical { width: 10px; margin: 0; background: transparent; }
            QScrollBar::handle:vertical {
                min-height: 24px; margin: 2px; border-radius: 3px; background: $SCROLL;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
            QPushButton:focus, QPushButton#primaryButton:focus, QPushButton#restartButton:focus,
            QPushButton#reportButton:focus, QLineEdit:focus, QComboBox:focus,
            QPlainTextEdit:focus, QPlainTextEdit#outputConsole:focus, QListWidget#clusterList:focus {
                border-color: $FOCUS;
            }
            QSplitter::handle:hover { background: $SELECTED; }
        """)
        self.setStyleSheet(style.substitute(UI_FONT=font, MONO_FONT=mono, **colors(appearance)))

    def _set_status(self, message: str) -> None:
        self.status_text = message
        self.status_label.setText(self._translate_backend_text(message))

    def _log(self, message: str) -> None:
        self.output.appendPlainText(self._translate_backend_text(message))
        scrollbar = self.output.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def _error(self, message: str) -> None:
        QMessageBox.critical(self, self.t("error_title"), self._translate_backend_text(message))
        self._log(self.t("error_log", message=message))
        self._set_status(self.t("error_status"))

    def _confirm_action(self, title: str, message: str) -> bool:
        dialog = ConfirmationDialog(title, message, self.locale, parent=self)
        return dialog.exec() == QDialog.DialogCode.Accepted

    def browse_inventory(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, self.t("browse_title"), str(self.inventory_file.parent), self.t("inventory_filter")
        )
        if path:
            self.load_inventory(Path(path))

    def load_inventory(self, path: Path | None = None) -> None:
        path = path or self.inventory_file
        try:
            clusters = backend.load_inventory(path)
        except Exception as exc:
            self._error(str(exc))
            return
        self.clusters = clusters
        self.inventory_file = path
        self.inventory_path.setText(path.name)
        self.inventory_path.setToolTip(str(path))
        self._render_cluster_list()
        self.inventory_note.setText(self.t("load_inventory", count=len(clusters)))
        if clusters:
            self.cluster_list.setCurrentRow(0)
            self.select_cluster(0)
        self._log(self.t("inventory_loaded", path=path))

    def select_cluster(self, row: int) -> None:
        if row < 0 or row >= len(self.clusters):
            self.selected_cluster = None
            self._render_selected_cluster()
            return
        self.selected_cluster = self.clusters[row]
        self._render_selected_cluster()
        self.last_facts = None
        self.last_facts_cluster = None
        self._update_action_visibility()

    def _update_action_visibility(self) -> None:
        is_access = bool(self.selected_cluster and backend.is_access_model(self.selected_cluster["model"]))
        is_isp = bool(self.selected_cluster and backend.is_isp_model(self.selected_cluster["model"]))
        is_c9500 = bool(self.selected_cluster and self.selected_cluster["model"].startswith("C9500-"))
        plan_label = "view_isp_config" if is_isp else "view_access_config" if is_access else "view_config"
        self.plan_button.setText(self.t(plan_label))
        self.deploy_button.setText(self.t("apply_isp" if is_isp else "apply_access"))
        self.deploy_button.setVisible(is_access or is_isp)
        self.preconfig_button.setVisible(is_access)
        self.stage_button.setVisible(is_c9500)
        self.verify_svl_button.setVisible(is_c9500)
        self.verify_ssh_button.setVisible(bool(self.selected_cluster))
        saved_member = None
        if is_access and self.selected_cluster:
            try:
                saved_member = backend.load_state().get("clusters", {}).get(
                    self.selected_cluster["id"], {}
                ).get("access_member_preconfig")
            except backend.AppError:
                saved_member = None
        has_saved_member = bool(
            saved_member and backend.is_access_model(saved_member.get("model")) and saved_member.get("serial")
        )
        self.reload_member_button.setVisible(bool(is_access and has_saved_member))
        for button in (self.preflight_button, self.plan_button, self.refresh_button, self.browse_button,
                       self.reload_button, self.verify_svl_button, self.verify_ssh_button):
            button.setEnabled(not self.busy)
        cluster_enabled = bool(self.selected_cluster and self.selected_cluster.get("enabled", True) is True)
        identified_single_access = bool(
            is_access and self.selected_cluster and self.last_facts_cluster == self.selected_cluster.get("id")
            and self.last_facts and self.last_facts.pid == self.selected_cluster.get("model")
            and len(self.last_facts.serials) == 1
        )
        tooltip = self.t("locked_message") if self.selected_cluster and not cluster_enabled else ""
        for button, ready in (
            (self.deploy_button, is_access or is_isp),
            (self.stage_button, is_c9500),
            (self.preconfig_button, identified_single_access),
            (self.reload_member_button, has_saved_member),
        ):
            button.setEnabled(not self.busy and cluster_enabled and ready)
            button.setToolTip(tooltip)
        self.cluster_list.setEnabled(not self.busy)
        self.report_button.setEnabled(bool(self.last_report and self.last_report.exists()))

    def refresh_ports(self, show_message: bool = True) -> None:
        try:
            ports = backend.discover_ports()
        except Exception as exc:
            ports = []
            if show_message:
                self._error(str(exc))
        current = self.port_combo.currentText()
        self.port_combo.clear()
        self.port_combo.addItems(ports)
        if len(ports) == 1:
            self.port_combo.setCurrentIndex(0)
        elif len(ports) > 1:
            self.port_combo.setCurrentIndex(-1)
        else:
            self.port_combo.setEditText(current)
        self._render_port_status()

    def _port(self) -> str:
        port = self.port_combo.currentText().strip()
        if not port:
            raise backend.AppError(self.t("select_port"))
        return port

    def _start_task(self, label: str, task: Callable, on_success: Callable[[Any], None]) -> None:
        if self.busy:
            return
        self.busy = True
        self._update_action_visibility()
        self._set_status(label)
        self._log(self.t("start_log", label=label))
        worker = Worker(task)
        worker.signals.progress.connect(self._log)
        worker.signals.request_input.connect(self._handle_prompt)
        worker.signals.failed.connect(self._task_failed)
        worker.signals.finished.connect(lambda result: self._task_finished(result, on_success))
        self.language_combo.setEnabled(False)
        self.active_worker = worker
        self.thread_pool.start(worker)

    @Slot(object)
    def _handle_prompt(self, request: PromptRequest) -> None:
        echo = QLineEdit.EchoMode.Password if request.password else QLineEdit.EchoMode.Normal
        value, accepted = QInputDialog.getText(
            self, self.t("login_title"), self._translate_backend_text(request.prompt), echo=echo
        )
        request.result = value if accepted else None
        request.event.set()

    @Slot(str)
    def _task_failed(self, message: str) -> None:
        self.busy = False
        self.language_combo.setEnabled(True)
        self._update_action_visibility()
        self._error(message)

    def _task_finished(self, result: Any, on_success: Callable[[Any], None]) -> None:
        self.busy = False
        self.language_combo.setEnabled(True)
        on_success(result)
        self._update_action_visibility()
        self.active_worker = None

    def preflight_selected(self) -> None:
        if not self.selected_cluster:
            self._error(self.t("need_cluster"))
            return
        try:
            cluster, port = self.selected_cluster, self._port()
        except backend.AppError as exc:
            self._error(str(exc))
            return

        def task(ask, progress):
            return backend.run_preflight(cluster, port, ask, progress)

        def done(result):
            facts, errors, report = result
            self.last_facts = facts
            self.last_facts_cluster = cluster["id"]
            self.last_report = report
            self.report_button.setEnabled(True)
            not_read = self.t("not_read")
            self._log(self.t("device_found"))
            self._log(self.t("pid", value=facts.pid or not_read))
            self._log(self.t("serial", value=", ".join(facts.serials) or not_read))
            self._log(self.t("ios", value=facts.ios_xe or not_read))
            self._log(self.t("interfaces", value=", ".join(facts.interfaces) or not_read))
            self._log(self.t("oob_ip", value=facts.oob_ip or self.t("not_assigned")))
            ssh_label = self.t("ssh_on") if facts.ssh_v2_enabled else self.t("ssh_unknown")
            self._log(self.t("ssh", value=ssh_label))
            if facts.port_observations:
                self._log(self.t("optic", value=str(facts.port_observations)))
            if errors:
                self._log(self.t("preflight_failed"))
                for error in errors:
                    self._log(f"  • {error}")
                self._set_status(self.t("status_preflight_failed"))
            else:
                self._log(self.t("preflight_passed"))
                self._set_status(self.t("status_preflight_passed"))
            self._log(self.t("report_path", path=report))

        self._start_task(self.t("busy_identify"), task, done)

    def preview_plan(self) -> None:
        cluster = self.selected_cluster
        if not cluster:
            self._error(self.t("need_cluster"))
            return
        try:
            if backend.is_isp_model(cluster["model"]):
                commands = backend.isp_config_plan(cluster)
            elif backend.is_access_model(cluster["model"]):
                commands = backend.access_config_plan(cluster)
            else:
                if self.last_facts_cluster != cluster["id"] or self.last_facts is None:
                    self._error(self.t("need_identify_ports"))
                    return
                errors = backend.validate_device(cluster, self.last_facts)
                if errors:
                    self._error(self.t("preflight_block", errors="\n• ".join(
                        self._translate_backend_text(error) for error in errors
                    )))
                    return
                commands = backend.svl_config_plan(cluster, self.last_facts)
        except backend.AppError as exc:
            self._error(str(exc))
            return
        PlanDialog(self.t("plan_title", name=cluster["name"]), commands,
                   locale=self.locale, parent=self).exec()

    def apply_selected(self) -> None:
        cluster = self.selected_cluster
        if not cluster:
            self._error(self.t("need_cluster"))
            return
        if cluster.get("enabled", True) is not True:
            self._error(self.t("locked_message"))
            return
        if self.last_facts_cluster != cluster["id"] or self.last_facts is None:
            self._error(self.t("need_preflight_apply"))
            return
        errors = backend.validate_device(cluster, self.last_facts)
        if errors:
            self._error(self.t("preflight_block", errors="\n• ".join(
                self._translate_backend_text(error) for error in errors
            )))
            return
        isp = backend.is_isp_model(cluster["model"])
        commands = backend.isp_config_plan(cluster) if isp else backend.access_config_plan(cluster)
        if PlanDialog(self.t("review_apply", name=cluster["name"]), commands,
                      self.t("continue_confirm"), locale=self.locale,
                      parent=self).exec() != QDialog.DialogCode.Accepted:
            return
        expected_text = f"APPLY {cluster['id']}"
        if not self._confirm_action(
            self.t("confirm_apply_title"),
            self.t("confirm_isp_prompt" if isp else "confirm_apply_prompt",
                   name=cluster["name"], model=cluster["model"],
                   ip=cluster["oob_ip"] if isp else cluster["vlan1000_ip"]),
        ):
            self._set_status(self.t("cancelled"))
            return
        try:
            port = self._port()
        except backend.AppError as exc:
            self._error(str(exc))
            return
        facts = self.last_facts

        def task(ask, progress):
            apply = backend.apply_isp if isp else backend.apply_access
            return apply(
                cluster, facts, port, confirmation=expected_text,
                input_provider=ask, progress_callback=progress,
            )

        def done(report):
            self.last_report = report
            self.report_button.setEnabled(True)
            self._log(self.t("apply_done", report=report))
            try:
                data = json.loads(report.read_text(encoding="utf-8"))
                outcome = data.get("outcome")
                for error in data.get("errors", []):
                    self._log(f"  • {self._translate_backend_text(error)}")
            except (OSError, json.JSONDecodeError, AttributeError):
                outcome = None
            status = {
                "apply_completed": "status_isp_done" if isp else "status_apply_done",
            }.get(outcome, "status_apply_needs_review")
            self._set_status(self.t(status))

        self._start_task(self.t("busy_isp" if isp else "busy_apply"), task, done)

    def preconfigure_access_member_selected(self) -> None:
        cluster = self.selected_cluster
        facts = self.last_facts
        if cluster and cluster.get("enabled", True) is not True:
            self._error(self.t("locked_message"))
            return
        if not cluster or not facts or self.last_facts_cluster != cluster.get("id"):
            self._error(self.t("preconfig_need_identify"))
            return
        errors = backend.validate_access_member_preconfig(cluster, facts)
        if errors:
            self._error("\n".join(errors))
            return

        setup = AccessMemberSetupDialog(self.locale, self)
        if setup.exec() != QDialog.DialogCode.Accepted:
            return
        username, domain, public_key = setup.values()
        try:
            commands = backend.access_member_preconfig_plan(
                cluster, username, domain, public_key, facts.ios_xe,
            )
        except backend.AppError as exc:
            self._error(str(exc))
            return
        preview = PlanDialog(
            self.t("preconfig_title"),
            [self._translate_backend_text(command) for command in commands],
            self.t("continue_confirm"),
            locale=self.locale, parent=self,
        )
        if preview.exec() != QDialog.DialogCode.Accepted:
            return

        serial = facts.serials[0]
        expected_text = f"PRECONFIGURE {cluster['id']} {serial}"
        if not self._confirm_action(
            self.t("preconfig_confirm_title"),
            self.t("preconfig_confirm_prompt", pid=facts.pid, serial=serial, username=username,
                   uplink=backend.PROFILES[cluster["model"]]["uplinks"][0]),
        ):
            self._set_status(self.t("cancelled"))
            return
        try:
            port = self._port()
        except backend.AppError as exc:
            self._error(str(exc))
            return

        def task(ask, progress, selected=cluster, identified=facts, user=username,
                 key=public_key, ssh_domain=domain, confirm=expected_text, serial_port=port):
            return backend.preconfigure_access_member(
                selected, identified, serial_port, user, ssh_domain, key,
                confirmation=confirm, input_provider=ask, progress_callback=progress,
            )

        def done(report):
            self.last_report = report
            self.report_button.setEnabled(True)
            try:
                data = json.loads(report.read_text(encoding="utf-8"))
                outcome = data.get("outcome")
                for error in data.get("errors", []):
                    self._log(f"  • {self._translate_backend_text(error)}")
            except (OSError, json.JSONDecodeError, AttributeError):
                outcome = None
            if outcome in {"preconfig_completed", "preconfig_saved_oob_pending"}:
                self._log(self.t("preconfig_done", report=report))
                self._set_status(self.t(
                    "preconfig_saved_warning" if outcome == "preconfig_saved_oob_pending"
                    else "status_preconfig_done"
                ))
            else:
                self._log(self.t("report_path", path=report))
                self._set_status(self.t("status_verify_failed"))
            self._update_action_visibility()

        # Forget the dialog's public-key text as soon as the worker has copied the in-memory value.
        self._start_task(self.t("busy_preconfig"), task, done)
        setup.public_key.clear()
        public_key = ""

    def reload_preconfigured_member(self) -> None:
        cluster = self.selected_cluster
        if not cluster or not backend.is_access_model(cluster.get("model")):
            return
        if cluster.get("enabled", True) is not True:
            self._error(self.t("locked_message"))
            return
        try:
            saved = backend.load_state().get("clusters", {}).get(cluster["id"], {}).get(
                "access_member_preconfig"
            )
            port = self._port()
        except backend.AppError as exc:
            self._error(str(exc))
            return
        if not saved or not saved.get("serial"):
            self._error(self.t("preconfig_need_identify"))
            return
        serial = saved["serial"]
        expected_text = f"RELOAD {serial}"
        if not self._confirm_action(
            self.t("reload_member_title"), self.t("reload_member_prompt", serial=serial)
        ):
            self._set_status(self.t("cancelled"))
            return

        def task(ask, progress, selected=cluster, port_name=port, device_serial=serial, confirm=expected_text):
            return backend.reload_and_verify_access_member(
                selected, port_name, device_serial, confirmation=confirm,
                input_provider=ask, progress_callback=progress,
            )

        def done(result):
            facts, errors, report = result
            self.last_facts = facts
            self.last_facts_cluster = cluster["id"] if facts else None
            self.last_report = report
            self.report_button.setEnabled(True)
            self._log(self.t("reload_member_done", report=report))
            for error in errors:
                self._log(f"  • {self._translate_backend_text(error)}")
            self._set_status(
                self.t("status_reload_member_done") if not errors else self.t("status_verify_failed")
            )
            self._update_action_visibility()

        self._start_task(self.t("busy_reload_member"), task, done)

    def stage_selected(self) -> None:
        cluster = self.selected_cluster
        if not cluster:
            self._error(self.t("need_cluster"))
            return
        if cluster.get("enabled", True) is not True:
            self._error(self.t("locked_message"))
            return
        expected = cluster.get("expected_serials", [])
        if not isinstance(expected, list) or len(expected) != 2:
            self._error(self.t("need_two_serials"))
            return
        serial, accepted = QInputDialog.getItem(
            self, self.t("serial_prompt_title"), self.t("serial_prompt"), expected, 0, False
        )
        if not accepted:
            return
        if self.last_facts and serial.upper() not in {value.upper() for value in self.last_facts.serials}:
            self._error(self.t("serial_mismatch", serial=serial))
            return
        if self.last_facts_cluster != cluster["id"] or self.last_facts is None:
            self._error(self.t("need_preflight_stage"))
            return
        errors = backend.validate_device(cluster, self.last_facts)
        if errors:
            self._error(self.t("preflight_block", errors="\n• ".join(
                self._translate_backend_text(error) for error in errors
            )))
            return
        commands = backend.svl_config_plan(cluster, self.last_facts)
        if PlanDialog(self.t("review_svl", name=cluster["name"], serial=serial), commands,
                      self.t("continue_confirm"), locale=self.locale,
                      parent=self).exec() != QDialog.DialogCode.Accepted:
            return
        expected_text = f"STAGE {cluster['id']} {serial}"
        if not self._confirm_action(
            self.t("confirm_stage_title"),
            self.t("confirm_stage_prompt", name=cluster["name"], serial=serial),
        ):
            self._set_status(self.t("cancelled"))
            return
        try:
            port = self._port()
        except backend.AppError as exc:
            self._error(str(exc))
            return

        def task(ask, progress):
            return backend.stage_svl(
                cluster, port, serial, confirmation=expected_text,
                input_provider=ask, progress_callback=progress,
            )

        def done(report):
            self.last_report = report
            self.report_button.setEnabled(True)
            self._log(self.t("stage_done", report=report))
            self._set_status(self.t("status_stage_done"))

        self._start_task(self.t("busy_stage"), task, done)

    def verify_svl_selected(self) -> None:
        cluster = self.selected_cluster
        if not cluster or not cluster["model"].startswith("C9500-"):
            return
        try:
            port = self._port()
        except backend.AppError as exc:
            self._error(str(exc))
            return

        def task(ask, progress):
            return backend.verify_svl(cluster, port, ask, progress)

        def done(result):
            facts, errors, report = result
            self.last_facts = facts
            self.last_facts_cluster = cluster["id"] if facts else None
            self.last_report = report
            self.report_button.setEnabled(True)
            self._log(self.t("verify_failed") if errors else self.t("verify_passed"))
            for error in errors:
                self._log(f"  • {error}")
            if facts:
                self._log(self.t("oob_ip", value=facts.oob_ip or self.t("not_assigned")))
                self._log(self.t("serial", value=", ".join(facts.serials)))
            self._log(self.t("verification_report", path=report))
            self._set_status(self.t("status_verify_failed") if errors else self.t("verify_passed"))

        self._start_task(self.t("verify_svl_busy"), task, done)

    def verify_ssh_selected(self) -> None:
        cluster = self.selected_cluster
        if not cluster:
            self._error(self.t("need_cluster"))
            return
        try:
            port = self._port()
        except backend.AppError as exc:
            self._error(str(exc))
            return
        username, accepted = QInputDialog.getText(
            self, self.t("ssh_username_title"), self.t("ssh_username_prompt")
        )
        if not accepted:
            return
        password, accepted = QInputDialog.getText(
            self, self.t("ssh_username_title"), self.t("ssh_password_prompt"),
            QLineEdit.EchoMode.Password,
        )
        if not accepted:
            return

        def task(ask, progress, ssh_password=password):
            return backend.verify_ssh_oob(cluster, port, username.strip(), ssh_password, ask, progress)

        def done(result):
            facts, errors, report = result
            self.last_facts = facts
            self.last_facts_cluster = cluster["id"] if facts else None
            self.last_report = report
            self.report_button.setEnabled(True)
            self._log(self.t("verify_failed") if errors else self.t("verify_passed"))
            for error in errors:
                self._log(f"  • {error}")
            if facts:
                self._log(self.t("oob_ip", value=facts.oob_ip or self.t("not_assigned")))
            self._log(self.t("verification_report", path=report))
            self._set_status(self.t("status_verify_failed") if errors else self.t("verify_passed"))

        self._start_task(self.t("verify_ssh_busy"), task, done)
        password = ""

    def open_report(self) -> None:
        if self.last_report and self.last_report.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.last_report.parent)))


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(backend.APP_NAME)
    app.setApplicationVersion(backend.APP_VERSION)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
