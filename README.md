# NetDeploy Console — Đặc tả app triển khai switch theo model

## Bản app hiện có

[Mở hướng dẫn thao tác có ảnh và mũi tên (PDF)](docs/NetDeploy-Console-Huong-dan.pdf).

Repo có app desktop mở cửa sổ trong `netdeploy_gui.py` và backend triển khai trong `netdeploy.py`. Giao diện hỗ trợ Tiếng Việt và English, mặc định Tiếng Việt; lựa chọn ngôn ngữ được lưu trên máy. Cửa sổ cho chọn inventory/cụm, quét cổng console, nhận diện PID/serial/IOS XE/interface, xem trước lệnh và xác nhận trước khi áp. Với C9300L, app có luồng pre-config riêng cho member đầu tiên trước khi ghép stack; tạo user local, SSHv2, public key, login local cho VTY/console, priority 15 và OOB DHCP. App có thể lưu cấu hình sau read-back rồi reload riêng và đọc lại sau boot. Luồng access stack hai member áp VLAN/SVI/Port-channel; C9500 stage SVL/DAD từng chassis, nghiệm thu cặp sau reboot. Báo cáo JSON không chứa mật khẩu, password hash hoặc public key.

### Cài và chạy

Để chạy từ source, cần Python 3.10 trở lên. Cài các thư viện một lần:

```sh
python -m pip install -r requirements.txt
cp inventory.example.json inventory.json
```

Sửa `inventory.json` bằng dữ liệu thật. Các cụm ví dụ đang `enabled: false`; chỉ đặt `true` cho cụm đã được duyệt. Cụm bật phải có đúng hai serial thiết bị. Giữ thứ tự cụm access trong inventory tương ứng với IP `.105`, `.106`, `.107`. Với C9500, điền `sv_domain_id` đã được HYA duyệt. Không đưa mật khẩu vào inventory.

Trước pilot C9500, điền các danh sách `approved_transceivers` cho từng số cổng bằng đúng PID optic được HYA duyệt. App đọc PID và nominal speed của optic qua console; profile hiện đòi 100G cho SVL và 25G cho DAD. Nếu thiếu danh sách hoặc không đọc được/không khớp optic, preflight sẽ dừng trước khi tạo plan cấu hình.

```sh
python netdeploy_gui.py
```

Khi mở app lần đầu, inventory ví dụ được chép vào `Documents/NetDeploy Console/inventory.json` và các cụm mẫu hiện **Chưa bật triển khai** vì có `enabled: false`. Bản nâng cấp tiếp tục đọc thư mục dữ liệu cũ nếu thư mục mới chưa có dữ liệu. Bản đã đóng gói đọc file này; chọn **Tải lại** sau khi sửa hoặc chọn inventory khác bằng nút **Chọn file**. Chọn cụm, quét/chọn cổng console, bấm nhận diện và xác nhận PID/serial trước khi pre-config. Nếu console đang ở initial configuration dialog, app tự trả lời `no`; nếu IOS XE yêu cầu enable secret đầu tiên, app mở hai ô nhập che ký tự, cho nhập lại tối đa ba lần nếu hai giá trị không trùng hoặc switch hỏi lại. Nếu lần chạy trước dừng khi IOS XE đang ở prompt `Confirm enable secret`, app xin nhập lại secret một lần trong ô che ký tự để tiếp tục từ đúng bước đang chờ. Với Catalyst 9300 IOS XE 17.7+, secret cần 10–32 ký tự gồm chữ hoa, chữ thường và chữ số, không chứa từ `cisco`. App xử lý `Press RETURN to get started`, initial configuration và prompt kết thúc autoinstall trước khi đọc CLI. Nếu CLI đang ở `Switch>`, app hỏi enable secret trong ô che ký tự và cho thử tối đa ba lần; nếu switch từ chối cả ba, app dừng mà không gửi lệnh cấu hình. Secret không được lưu trong inventory, log hoặc báo cáo.

Với member C9300L đầu tiên, nút **P1 · Chuẩn bị member đầu** chỉ bật khi app nhận diện đúng một chassis thuộc profile Access và PID khớp inventory. Điền username gắn với key, domain SSH đã được HYA phê duyệt và một dòng OpenSSH `.pub` hoặc Cisco key-hash dạng `ssh-ed25519 <fingerprint>` / `ssh-rsa <fingerprint>`; fingerprint trần không đủ vì thiếu loại key. App hiển thị lệnh đã che key/secret; lệnh `switch 1 priority 15` chạy ở privileged EXEC (`Switch#`) trước khi vào `configure terminal`, rồi tiếp tục bằng nút **Xác nhận và gửi lệnh** và nhập mật khẩu user hai lần trong ô bảo mật. App đọc lại từng mục rồi mới `write memory`. Cấu hình được đánh dấu theo serial để nút **Khởi động lại và kiểm tra** có thể chạy riêng; thao tác reload có hộp thoại xác nhận riêng, chờ thiết bị khởi động, đăng nhập lại qua console và xác nhận user/SSH/priority. `write memory` chỉ lưu running-config thành startup-config; chỉ nút reload mới khởi động lại switch.

`stage-svl` yêu cầu hai serial chassis trong `expected_serials`, chọn đúng serial đang nối console, domain ID và PID optic được duyệt. App stage SVL/DAD, cấu hình Mgmt-vrf DHCP và SSHv2/VTY local, rồi lưu trạng thái/version từng chassis; app không tự reboot. Khi cả hai chassis đã stage cùng model/domain/IOS XE, vendor rà cáp và reboot theo runbook HYA, sau đó chọn **Kiểm tra SVL sau reboot**. Luồng nghiệm thu xác nhận serial, Active/Standby, SVL Up/Ready, DAD up, DHCP OOB và SSHv2.

**Kiểm tra đăng nhập SSH OOB** đọc lại địa chỉ OOB qua console rồi xác thực SSH thật từ máy chạy app. Paramiko chỉ chấp nhận host key đã được xác minh và có trong `known_hosts` của hệ điều hành; hãy cài host key theo quy trình HYA trước khi chạy. Username/password chỉ được giữ trong bộ nhớ trong lần kiểm tra, không ghi vào inventory, log hoặc báo cáo.

### Đóng gói

`build_macos.sh` tạo cửa sổ app `dist/NetDeploy-Console.app` cho kiến trúc macOS đang chạy; `build_windows.ps1` tạo cửa sổ app `.exe` khi chạy trên Windows. Mỗi nền tảng cần build trên chính nền tảng đó. Sau khi build, app không cần kết nối mạng; console USB vẫn cần driver phù hợp trên máy vendor.

GitHub Actions chạy test và build cả macOS/Windows khi push lên `main`; file app được giữ dưới dạng workflow artifact trong 30 ngày.

### Điều kiện pilot phần cứng trước khi giao vendor

- Pilot parser/read-back trên C9300L đang cắm console tại Mac này. Hiện switch ở quy trình khởi động đầu và đang chờ enable secret; chưa có cấu hình triển khai nào được gửi.
- Sau khi hoàn tất pre-config C9300L, reload và xác minh lại qua console. Kiểm tra access stack hai member và từng cặp C9500 vẫn cần thiết bị tương ứng, cáp/optic đã duyệt và môi trường mạng HYA.
- Chạy pilot phần cứng trên access stack hai member và một cặp mỗi model C9500; xác nhận DHCP, optics, SVL/DAD và SSH OOB.
- Build và smoke test bản Windows trên Windows; ký/phân phối nội bộ theo quy trình HYA.

## Mục tiêu

App hỗ trợ vendor triển khai switch theo cụm trong inventory, tự nhận diện thiết bị qua console, chọn đúng kịch bản theo vai trò và model, áp cấu hình quản trị, rồi nghiệm thu và xuất báo cáo theo cụm. App phải cho xem kịch bản trước khi áp cấu hình và dừng nếu thiết bị thực tế không khớp inventory hoặc profile.

## Nhận diện thiết bị và chọn kịch bản

1. Vendor chọn cụm cần triển khai trong inventory.
2. App dò các cổng console khả dụng. Nếu chỉ có một ứng viên, app chọn cổng đó; nếu có nhiều ứng viên, vendor chọn thủ công.
3. Qua console, app đọc PID đầy đủ, serial, phiên bản IOS XE và danh sách interface thực tế của từng chassis/member.
4. App đối chiếu kết quả với cụm và model đã khai báo trong inventory. App xác định cấu hình 24 hay 48 cổng bằng PID và interface thực tế, không suy đoán từ nhãn cổng hoặc lựa chọn thủ công.
5. App hiển thị model, thành viên, sơ đồ cổng và kịch bản dự kiến để vendor rà soát trước khi áp.
6. App dừng trước khi cấu hình nếu PID, serial, số lượng thành viên hoặc interface không khớp inventory/profile; đồng thời chỉ rõ điều kiện không đạt.

### Profile phần cứng và kịch bản

| Vai trò | Model | Kịch bản |
|---|---|---|
| Core | `C9500-48Y4C` | Hai chassis StackWise Virtual. Mỗi chassis dùng `Hu49` và `Hu50` cho SVL; cổng SFP28 số `48` cho DAD. |
| Server | `C9500-24Y4C` | Hai chassis StackWise Virtual. Mỗi chassis dùng `Hu25` và `Hu26` cho SVL; cổng SFP28 số `24` cho DAD. |
| Access | `C9300L-24P` | StackWise-320. Dùng `Gi1/0/24` và `Gi2/0/24` vào `Port-channel1` với LACP `active`; trunk mang tối thiểu VLAN `1000`. |
| Access pilot | `C9300L-24T-4X` | StackWise-320. Dùng `TenGigabitEthernet1/1/4` ở P1 và `TenGigabitEthernet2/1/4` ở P2, cùng vào `Port-channel1` bằng LACP active. P1 đặt IP quản trị trên `Vlan1000`, gateway `10.17.196.1`. |
| ISP switch | `C9300-24T` | Cấu hình IP tĩnh `10.17.196.102/24` trực tiếp trên `GigabitEthernet0/0` trong `Mgmt-vrf` với `no shutdown`. Luồng ISP chỉ gửi lệnh cho cổng quản trị. |

Các tên như `Hu49`, `Hu25` và số cổng SFP28 trong bảng là chỉ số profile. Trước khi cấu hình, app lấy tên interface đầy đủ từ từng chassis/member, xác nhận interface tồn tại và kiểm tra tốc độ, loại transceiver theo profile. Không áp cấu hình SVL/DAD khi thiếu cổng hoặc thông số quang không đạt.

Sơ đồ Server dùng đúng số cổng của `C9500-24Y4C`; không dùng sơ đồ của model 48 cổng. Tham khảo [Cisco Catalyst 9500 Hardware Installation Guide](https://www.cisco.com/c/en/us/td/docs/switches/lan/catalyst9500/hardware/install/b_catalyst_9500_hig/9500_product-overview.html) và [Cisco StackWise Virtual Configuration Guide](https://www.cisco.com/c/en/us/td/docs/switches/lan/catalyst9500/software/release/17-17/configuration_guide/ha/b_1717_ha_9500_cg/configuring_cisco_stackwise_virtual.html).

## Cấu hình quản trị

### OOB và SSH

- Cấu hình `GigabitEthernet0/0` trong `Mgmt-vrf`, dùng `ip address dhcp` và `no shutdown`.
- Đọc lại địa chỉ DHCP và trạng thái interface sau khi áp cấu hình.
- Cấu hình SSH phiên bản 2, VTY local login và dùng tài khoản local do HYA cấp; xác thực SSH OOB thật từ máy chạy app.
- Host key SSH phải được HYA xác minh và cài vào `known_hosts`; app từ chối key chưa tin cậy hoặc bị đổi.
- Mật khẩu chỉ được dùng cho phiên cấu hình/kiểm tra cần thiết. Không ghi mật khẩu hoặc password hash vào log, báo cáo hay file inventory.
- Báo cáo chỉ ghi kết quả kiểm tra SSH, không ghi thông tin xác thực.

### ISP C9300-24T

Chọn cụm có `role: "isp"` và một hoặc hai serial đã kiểm kê. Có thể bỏ trường `oob_ip` để dùng mặc định `10.17.196.102/24`. Sau khi nhận diện đạt, bấm **Cấu hình Gi0/0** để xem trước và xác nhận lệnh. App đọc lại IP, VRF và trạng thái admin trước khi lưu.

### Access VLAN và uplink

- Cụm access đầu tiên nhận `10.17.196.105/24` trên `Vlan1000`; các cụm tiếp theo lần lượt nhận `.106`, `.107` theo thứ tự cố định trong inventory.
- Default gateway là `10.17.196.1`; profile access hoạt động ở Layer 2.
- P1 tạo `Port-channel1` và cấu hình uplink member 1. P2 thêm uplink member 2 vào cùng channel group với LACP `active`. Cổng cụ thể theo model trong bảng trên.
- Pilot `C9300L-24T-4X` đặt IP `Vlan1000` ở P1 và kiểm tra lại ở P2. Profile `C9300L-24P` đặt IP `Vlan1000` ở P2.
- Cấu hình uplink dạng trunk. VLAN `1000` luôn được cho phép; chỉ thêm VLAN khác nếu có trong inventory đã duyệt.
- Áp `port-channel load-balance src-dst-ip` ở global configuration.
- P2 áp và đọc lại các thiết lập toàn cục đã chọn từ mẫu `sw5d`. Xem [hướng dẫn vendor](VENDOR_GUIDE.md) để duyệt danh sách và thao tác.
- Khi chạy lại một cụm đã triển khai, app giữ nguyên IP đã cấp cho cụm đó; không cấp địa chỉ kế tiếp hoặc đổi IP chỉ vì chạy lại.

## Trình tự áp dụng và nghiệm thu

App cần lưu kết quả theo từng cụm và từng bước, để vendor biết cấu hình nào đã hoàn tất nếu console bị ngắt giữa chừng. Mỗi lần chạy phải kiểm tra cấu hình hiện tại trước khi thay đổi để hỗ trợ chạy lại an toàn và giữ nguyên IP đã cấp.

### C9500 StackWise Virtual

Sau khi app stage đủ hai chassis, vendor rà cáp và reboot theo runbook HYA. Sau khi cặp khởi động lại, app kiểm tra:

- Đúng hai serial và một Active/một Standby ở trạng thái Ready.
- Cùng model/domain/IOS XE như trạng thái stage; hai cổng SVL của từng chassis Up/Ready.
- DAD up trên đúng cổng profile của cả hai chassis.
- Mgmt-vrf có IP DHCP, interface up/up và SSHv2. Nút SSH OOB riêng xác thực tài khoản local.

### C9300L access stack

App kiểm tra:

- Đúng hai member inventory trong StackWise-320 và cả hai Ready.
- Cả hai uplink đã bundle vào `Port-channel1` và port-channel hoạt động.
- `Vlan1000` lên với đúng địa chỉ IP của cụm.
- Có thể tới gateway `10.17.196.1`.
- OOB nhận địa chỉ DHCP, interface up/up và SSHv2 bật. Nút SSH OOB riêng xác thực tài khoản local.

Team HYA xác nhận riêng rằng SSH tới IP VLAN `1000` truy cập được từ mạng quản trị thực tế. IP DHCP trên `Gi0/0` là đường OOB; đây là đường kiểm tra và quản trị riêng với IP VLAN `1000`.

## Inventory và báo cáo

Inventory tối thiểu cần chứa:

- Mã/tên cụm, vai trò, model mong đợi và thứ tự cấp IP access.
- Danh sách thiết bị/chassis dự kiến và serial nếu đã biết.
- VLAN bổ sung được duyệt cho trunk, nếu có.
- Thông tin tài khoản local được cấp theo cơ chế bảo mật phù hợp; không lưu mật khẩu dạng rõ trong inventory.

Báo cáo theo cụm ghi nhận PID, serial, IOS XE, interface được nhận diện, kết quả từng bước cấu hình và nghiệm thu, địa chỉ OOB DHCP, IP VLAN `1000` (đối với access), thời điểm chạy và lỗi cần xử lý. Không ghi mật khẩu hoặc password hash.

## Pilot và tiêu chí bàn giao

Pilot trước khi giao vendor gồm:

1. Dùng C9300L đang kết nối Mac để kiểm tra nhận diện console và đọc địa chỉ IP DHCP.
2. Chạy trên access stack hai member.
3. Chạy một cặp cho mỗi model C9500: `C9500-48Y4C` và `C9500-24Y4C`.
4. Xác nhận app dừng đúng khi chọn sai model hoặc thiếu interface.
5. Ngắt console giữa chừng để xác nhận app báo trạng thái từng bước và có thể tiếp tục an toàn.
6. Chạy lại cụm access để xác nhận IP đã cấp được giữ nguyên.

Gói bàn giao gồm app chạy offline trên Windows và macOS, inventory HYA đã duyệt, guide cho vendor và báo cáo triển khai theo cụm. Test phần mềm không thay thế pilot phần cứng, kiểm tra SSH OOB từ máy vendor và xác nhận SSH tới IP VLAN `1000` từ mạng quản trị HYA.
