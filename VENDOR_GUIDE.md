# NetDeploy Console — Vendor Guide / Hướng dẫn vendor

[Hướng dẫn sử dụng có ảnh và mũi tên (PDF)](docs/NetDeploy-Console-Huong-dan.pdf)

## Tiếng Việt

### 1. Chuẩn bị

1. Mở `NetDeploy-Console.app` trên macOS hoặc `NetDeploy-Console.exe` trên Windows. Tiếng Việt là ngôn ngữ mặc định. Ở thanh trên cùng, dùng **Ngôn ngữ** để đổi sang English và **Giao diện** để chọn bố cục phù hợp. Ví dụ, chọn **Console** để đặt nhật ký cạnh cổng console hoặc **Nghiệm thu** để đưa nút kiểm tra lên trước. App ghi nhớ hai lựa chọn cho lần mở tiếp theo.
2. Trong mục **Tệp inventory** ở cột trái, bấm **Chọn file…** và mở inventory HYA đã duyệt. Inventory mẫu có `enabled: false` nên các cụm hiện **Chưa bật triển khai**. Hãy mở inventory đã duyệt có `enabled: true` cho đúng cụm.
   Danh sách chỉ hiển thị các cụm trong file đang mở. Inventory mẫu đi kèm có mục Access `C9300L-24T-4X` và ISP `C9300-24T`.
3. Cắm cáp USB-console rồi bấm **Quét cổng**. Nếu có nhiều cổng, chọn đúng cổng console; app tự chọn nếu chỉ có một. Đèn xanh báo app đã thấy adapter serial. Kết quả nhận diện switch xuất hiện trong **Nhật ký triển khai**.
4. Chọn đúng cụm theo inventory rồi bấm **Nhận diện switch**. Chỉ tiếp tục khi PID, serial, IOS XE và cổng hiển thị đúng thiết bị đang cắm console. Nếu CLI đang ở `Switch>`, nhập enable secret vào ô che ký tự để app vào chế độ đọc; app cho thử tối đa ba lần và dừng trước cấu hình nếu switch từ chối.

Không nhập mật khẩu vào inventory. Không gửi SSH private key cho app hoặc qua chat. App nhận public key dạng `.pub` hoặc Cisco key-hash. Với key-hash, nhập cả loại và fingerprint, ví dụ `ssh-ed25519 <fingerprint>`; không nhập fingerprint trần. IOS XE 17.16.1 trở lên trên C9300 hỗ trợ key-hash Ed25519.

### 2. Pre-config member đầu tiên của Catalyst 9300

Dùng luồng này khi member đầu của `C9300L-24P` hoặc `C9300L-24T-4X` đang chạy độc lập, trước khi ghép member thứ hai vào stack.

1. Chọn cụm access và chạy **Nhận diện switch**. Nút **P1 · Chuẩn bị member đầu** bật khi app nhận diện đúng model và một chassis. Kiểm tra serial và uplink member 1. Kiểm tra dành cho cả stack có thể báo thiếu member 2 ở bước này.
2. Bấm **P1 · Chuẩn bị member đầu**. Nhập username local gắn với key, domain SSH do HYA duyệt và một dòng OpenSSH `.pub` (`ssh-ed25519 <base64> ...`) hoặc Cisco key-hash (`ssh-ed25519 <fingerprint>` / `ssh-rsa <fingerprint>`). Key-hash phải khớp username được cấp; fingerprint trần không đủ vì thiếu loại key. IOS XE cũ hơn 17.16.1 cần dùng RSA.
3. Rà soát plan: secret và public key được che trong màn hình lệnh. Bấm **Xác nhận và gửi lệnh** trong hộp thoại có PID/serial; không cần tự gõ mã xác nhận.
4. Nếu switch hiện hỏi enable secret trong lần khởi động đầu, nhập secret mới hai lần vào hai ô che ký tự. Với Catalyst 9300 IOS XE 17.7+, secret cần 10–32 ký tự gồm chữ hoa, chữ thường và chữ số, không chứa từ `cisco`. App cho thử tối đa ba lần nếu nhập xác nhận không trùng hoặc IOS XE yêu cầu nhập lại. Nếu chạy lại và switch đang ở prompt `Confirm enable secret`, nhập lại chính secret đó một lần vào ô che ký tự để tiếp tục. App tự gửi Return khi IOS XE hiện `Press RETURN to get started`, xử lý initial configuration và kết thúc autoinstall trước khi vào CLI. Tiếp theo nhập mật khẩu user local mới hai lần. Hai giá trị không được lưu vào máy, inventory, nhật ký hoặc báo cáo.
5. App đặt `switch 1 priority 15` tại privileged EXEC (`Switch#`) trước khi vào `configure terminal`. App tạo RSA host key 2048-bit nếu switch chưa có key; khi IOS XE hỏi modulus, app nhập `2048`, và nếu switch hỏi thay key đã có thì app trả lời `no`. App tiếp tục cấu hình member, đọc lại SSHv2, RSA host key, user, public key, VTY/console login, OOB DHCP và switch priority 15. Chỉ khi read-back đạt app mới lưu `running-config` vào `startup-config`.
6. Sau khi đã xem kết quả lưu, bấm **Khởi động lại và kiểm tra**, xác nhận switch serial đúng trong hộp thoại và để app chờ switch khởi động. Khi cửa sổ yêu cầu, đăng nhập console bằng username/mật khẩu vừa tạo; nhập enable secret nếu IOS XE hỏi.
7. Xem báo cáo post-reload và địa chỉ DHCP OOB nếu đã có. Thử đăng nhập bằng nút **Kiểm tra đăng nhập SSH OOB** sau khi stack đủ hai serial đã duyệt.

P1 đặt VTP off, tạo VLAN 1000, tạo `Port-channel1` dạng trunk theo VLAN trong inventory và thêm uplink member 1 bằng LACP active. Sau khi ghép member thứ hai, P2 kiểm tra uplink P1, thêm uplink member 2 vào cùng nhóm và áp cấu hình mẫu. Với pilot `C9300L-24T-4X`, P1 đặt IP quản trị trên `Vlan1000`, gateway `10.17.196.1`. Po1 của pilot chỉ mang VLAN 1000. Với `C9300L-24P`, IP quản trị trên `Vlan1000` được đặt ở P2.

### 3. Cấu hình access stack hai member

1. Kiểm tra inventory có đúng hai serial member, IP đúng theo profile và VLAN trunk được duyệt. Các cụm access thường lấy `.105`, `.106`, `.107` theo thứ tự.
2. Nối console vào stack đã hình thành; nhận diện phải thấy đúng hai serial trong inventory và hai uplink của model. `C9300L-24P` dùng `Gi1/0/24` và `Gi2/0/24`. `C9300L-24T-4X` dùng `Te1/1/4` và `Te2/1/4`.
3. Bấm **Xem cấu hình P2**, rà soát IP, gateway, VLAN và uplink. Sau đó bấm **P2 · Áp cấu hình stack** và chọn **Xác nhận và gửi lệnh**.
4. P2 kiểm tra P1 và yêu cầu member 1 Active, member 2 Standby, cả hai Ready. P2 thêm uplink member 2 vào Po1, áp Rapid PVST, cân bằng tải `src-dst-ip` và các thiết lập toàn cục từ mẫu `sw5d` gồm múi giờ VIE, dấu thời gian, bộ đệm log, tắt DNS lookup từ CLI, bật LLDP và tắt HTTP/HTTPS. Các interface và AAA từ `sw5d` nằm ngoài bộ mẫu.
5. App chỉ lưu khi các thiết lập toàn cục, hai uplink LACP, trunk, OOB/SSHv2 và `Vlan1000` đều đạt. SVI phải up/up với IP đã cấp và ping được gateway `10.17.196.1`.
6. Xác nhận từ mạng quản trị HYA rằng SSH tới IP quản trị của cụm truy cập được. IP `GigabitEthernet0/0` là OOB riêng.

### ISP C9300-24T

Chọn inventory có `role: "isp"` với serial được duyệt. Bấm **Nhận diện switch**, rồi **Xem lệnh Gi0/0** hoặc **Cấu hình Gi0/0**. Profile đặt `10.17.196.102/24` trên `GigabitEthernet0/0` trong `Mgmt-vrf` và chạy `no shutdown`. App chỉ lưu sau khi đọc lại cấu hình quản trị đạt. Cáp quản trị cần được kết nối để cổng lên up/up và thử SSH bằng tài khoản đã có.

### 4. C9500 StackWise Virtual

1. Kiểm tra inventory có đúng hai serial cùng model, domain ID do HYA duyệt và danh sách optic PID đã duyệt.
2. Nối console vào từng chassis. App kiểm tra IOS XE, interface, tốc độ và transceiver trước khi tạo plan.
3. Bấm **Stage SVL**, chọn serial đang nối console và rà soát plan. Bấm **Tiếp tục xác nhận**, sau đó bấm **Xác nhận và gửi lệnh** nếu đúng chassis. Stage cả hai chassis riêng biệt.
4. Vendor kiểm tra cáp SVL/DAD theo runbook HYA rồi reboot cặp. Chọn **Kiểm tra SVL sau reboot** để app kiểm tra Active/Standby, Ready, SVL, DAD và OOB.

### 5. Báo cáo và xử lý lỗi

- Báo cáo nằm trong `Documents/NetDeploy Console/reports/` trên macOS hoặc thư mục dữ liệu app trên Windows. Nút **Mở báo cáo** mở thư mục báo cáo.
- Nếu PID/serial/interface sai, dừng và chọn lại inventory/cổng; không xác nhận plan cho thiết bị không đúng.
- Nếu app báo thiếu cổng, optic, OOB DHCP hoặc SSH, xử lý điều kiện đó rồi chạy lại nhận diện. Báo cáo có outcome và các bước đã hoàn tất để hỗ trợ resume.
- `write memory` lưu cấu hình; không khởi động lại switch. Chỉ dùng hành động reload sau khi rà soát serial trong hộp thoại xác nhận.
- SSH OOB chỉ chấp nhận host key đã được xác minh và có trong `known_hosts` của máy chạy app. Nếu host key đổi, dừng và xác minh qua HYA trước khi cập nhật trust.

### 6. Build app offline

- macOS: chạy `./build_macos.sh` trên Mac; app được tạo tại `dist/NetDeploy-Console.app`.
- Windows: chạy `build_windows.ps1` trên Windows; file `.exe` được tạo trong `dist/`.
- Sau khi đóng gói, app không cần Internet. Cần adapter/driver USB-console phù hợp trên máy vendor.

---

## English

### 1. Prepare

1. Open `NetDeploy-Console.app` on macOS or `NetDeploy-Console.exe` on Windows. Vietnamese is the default. Use **Language** to select English and **Appearance** to change the layout. For example, **Console** places the log next to the console controls, and **Handover** puts the verification controls first. The app remembers both choices.
2. In **Inventory file** on the left, click **Choose file…** and open the HYA-approved inventory. Sample clusters have `enabled: false` and show **Deployment disabled**. Load approved inventory with `enabled: true` for the intended cluster.
   The cluster list reflects the open file. The bundled sample includes Access `C9300L-24T-4X` and ISP `C9300-24T` entries.
3. Connect the USB console cable and click **Scan ports**. Select the correct console adapter if several ports appear; the app selects it automatically when there is only one. The green light indicates serial adapter detection. The device identification results appear in the **Deployment log**.
4. Select the inventory cluster and click **Identify switch**. Continue only when PID, serial, IOS XE, and interfaces match the device connected to the console. If the CLI is at `Switch>`, enter the enable secret in the masked field so the app can enter privileged read mode; it allows up to three attempts and stops before configuration if the switch rejects it.

Do not put passwords in inventory. Never provide an SSH private key to the app or through chat. The app accepts an OpenSSH `.pub` key or a Cisco key-hash. For a key-hash, include its type and fingerprint, such as `ssh-ed25519 <fingerprint>`; do not enter a bare fingerprint. Catalyst 9300 IOS XE 17.16.1 and later supports Ed25519 key hashes.

### 2. Pre-configure the first Catalyst 9300 member

Use this workflow while the first `C9300L-24P` or `C9300L-24T-4X` member is standalone, before adding the second stack member.

1. Select the access cluster and run **Identify switch**. **P1 · Pre-config first member** is enabled when the app identifies the matching model and a single chassis. Check the serial and member 1 uplink. Full-stack preflight can report the missing second member at this stage.
2. Click **P1 · Pre-config first member**. Enter the local username associated with the key, the HYA-approved SSH domain, and either an OpenSSH `.pub` line (`ssh-ed25519 <base64> ...`) or Cisco key-hash (`ssh-ed25519 <fingerprint>` / `ssh-rsa <fingerprint>`). A key-hash must match the approved username and include its algorithm; a bare fingerprint is incomplete. IOS XE releases earlier than 17.16.1 require RSA.
3. Review the plan. The secret and public key are redacted in the command preview. Click **Confirm and send** in the dialog that identifies the PID and serial; you do not need to type a confirmation token.
4. If first boot asks for an enable secret, enter it twice in the masked fields. On Catalyst 9300 IOS XE 17.7+, it must be 10–32 characters with uppercase, lowercase, and a digit, and cannot contain `cisco`. The app allows up to three attempts if the confirmation does not match or IOS XE asks for another entry. If you retry and the switch is at `Confirm enable secret`, enter the same secret once in the masked field to resume. The app presses Return when IOS XE shows `Press RETURN to get started` and handles the initial-configuration and autoinstall prompts before entering the CLI. Then enter the new local-user password twice. These values are not saved to the computer, inventory, activity log, or report.
5. The app runs `switch 1 priority 15` at privileged EXEC (`Switch#`) before entering `configure terminal`. If the switch has no RSA host key, the app creates a 2048-bit key. It enters `2048` at the IOS XE modulus prompt and answers `no` if asked to replace an existing key. The app then configures the member and reads back SSHv2, RSA host key, user, public key, VTY/console login, OOB DHCP, and switch priority 15. It saves the running configuration to startup configuration only after the read-back checks pass.
6. After reviewing the saved result, click **Reload and recheck member**, confirm the switch serial in the dialog, and let the app wait for the switch to boot. Sign in to the console with the new username/password when prompted; enter the enable secret if IOS XE asks.
7. Review the post-reload report and the OOB DHCP address if available. Use **Test OOB SSH login** once the stack contains both approved serials.

Phase 1 turns off VTP, creates VLAN 1000, and configures `Port-channel1` as a trunk for the inventory VLANs and adds the first member uplink with LACP active. After the second member joins, Phase 2 checks the first uplink, adds the second member uplink to the group, and applies the access template. On the `C9300L-24T-4X` pilot, Phase 1 also configures the `Vlan1000` management SVI with gateway `10.17.196.1`. Pilot Po1 carries only VLAN 1000. On `C9300L-24P`, the `Vlan1000` management IP is configured in Phase 2.

### 3. Configure a two-member access stack

1. Confirm inventory has exactly two member serials, the correct management address for the profile, and approved trunk VLANs. Regular access clusters consume `.105`, `.106`, and `.107` in inventory order.
2. Connect the console to the formed stack. Identification must show both expected chassis serials and the two uplinks for the model. `C9300L-24P` uses `Gi1/0/24` and `Gi2/0/24`. `C9300L-24T-4X` uses `Te1/1/4` and `Te2/1/4`.
3. Select **View P2 plan** and review the IP, gateway, VLAN, and uplinks. Then select **P2 · Apply stack configuration** and **Confirm and send**.
4. Phase 2 verifies Phase 1 and requires member 1 Active and member 2 Standby, both Ready. It adds the second uplink to Po1, applies Rapid PVST and `src-dst-ip` load balancing, and uses the global defaults from `sw5d` for the VIE time zone, timestamps, log buffer, CLI DNS lookup (off), LLDP (on), and HTTP/HTTPS (off). The template excludes the source switch's interfaces and AAA.
5. The app saves only after the global settings, both LACP uplinks, trunk, OOB, SSHv2, and `Vlan1000` checks pass. The SVI must be up/up with its assigned address and reach gateway `10.17.196.1`.
6. Confirm from the HYA management network that SSH to the cluster management address works. `GigabitEthernet0/0` is the separate OOB path.

### ISP C9300-24T

Select approved inventory with `role: "isp"` and the expected chassis serial. Click **Identify switch**, then **View Gi0/0 plan** or **Configure Gi0/0**. The profile applies `10.17.196.102/24` to `GigabitEthernet0/0` in `Mgmt-vrf` and runs `no shutdown`. The app saves after read-back succeeds. Connect the management cable to bring the link up and test SSH with an existing account.

### 4. C9500 StackWise Virtual

1. Confirm inventory has both chassis serials, the same model, an HYA-approved domain ID, and approved optic PIDs.
2. Connect the console to each chassis. The app checks IOS XE, interfaces, transceiver rates, and transceiver PIDs before making a plan.
3. Click **Stage SVL**, select the serial connected to console, and review the plan. Select **Continue to confirmation**, then **Confirm and send** if the chassis is correct. Stage the two chassis separately.
4. The vendor checks SVL/DAD cabling against the HYA runbook, then reboots the pair. Click **Verify SVL after reboot** to check Active/Standby, Ready, SVL, DAD, and OOB.

### 5. Reports and troubleshooting

- Reports are stored under `Documents/NetDeploy Console/reports/` on macOS or in the app data folder on Windows. **Open report** opens the report directory.
- If PID, serial, or interface does not match, stop and select the correct inventory cluster/console port. Never confirm a plan for the wrong device.
- If the app reports missing interfaces, optics, OOB DHCP, or SSH, resolve that condition and identify again. Reports record the outcome and completed steps to support safe resume.
- `write memory` saves configuration; it does not reboot the switch. Use the reload action only after reviewing the switch serial in the confirmation dialog.
- OOB SSH accepts only a host key that has been verified and is present in the app computer’s `known_hosts`. If the host key changes, stop and verify it with HYA before updating trust.

### 6. Build the offline app

- macOS: run `./build_macos.sh` on a Mac; the app is created at `dist/NetDeploy-Console.app`.
- Windows: run `build_windows.ps1` on Windows; the `.exe` is created under `dist/`.
- The packaged app does not need Internet access. Vendor computers need a compatible USB-console adapter and driver.
