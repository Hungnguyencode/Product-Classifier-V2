# Ký duyệt tích hợp RC.11 · Bản sửa RC.12

02/12/2026 · `qa/final-rc11` tiếp nhận đúng commit Anti `1a311418a841e44a54600211c65e6a4a1308ef32`, trên RC.10 `f06d3dc92f2b8c7b9f527d709905706652356632`. RC.8 `16b6687` là tổ tiên. Giữ worktree Anti, `main`, dữ liệu và chín private fixtures. Artifact RC.11 được sao nguyên byte để kiểm toán. Build source RC.12 `a5f3a0d97583f63adadd7b39263a814384418e20`.

## Phán quyết và thay đổi

RC.11 gốc **bị chặn ký duyệt**. RC.12 xử lý các lỗi dưới đây, giữ bố cục và quy trình chính. Chỉ thêm thông tin nguồn tự nhận diện vào hộp thoại xác nhận đang có.

| Hạng mục | Bằng chứng và quyết định |
|---|---|
| Cô lập tài khoản và quyền | Client SDK 1.6.4 dùng credential tường minh, xác minh workspace qua server, khóa đổi khi active/UNKNOWN. RC.11 cho phép **Kết nối** tự cập nhật Secret và ghi đã xác nhận quyền, dù chưa có xác nhận setup. Sửa để Kết nối chỉ xác minh. Chỉ Owner/Manager và xác nhận hiện có được cập nhật scope. Xác nhận chỉ setup hạ tầng không được ghi như xác nhận dữ liệu. |
| Scope, history và Resume | RC.11 Start với host mới tự ghi Secret/scope mới. Binding bao gồm hash scope nên job đang tạm dừng có thể mất khả năng Resume hợp lệ. RC.12 từ chối host HTTPS chưa được duyệt từ local, trước khi tạo job hoặc gửi gì. Owner/Manager chỉ xác nhận danh sách đọc từ tệp hiện chọn. Kiểm tra fingerprint, SQLite và binding vẫn giữ nguyên. |
| Trạng thái setup | Poll một ticket setup cũ của RC.11 có thể chuyển từ tài khoản đang chọn sang tài khoản của ticket. RC.12 chuyển thao tác sang lựa chọn rõ ràng ở phiên UI vừa chạy setup. Đọc ticket cũ không chuyển tài khoản. |
| HTTPS | Ba cặp Dropbox, Google Drive và GearLaunch đều qua ca offline. Kiểm giữ port chuẩn, không downgrade, không userinfo, không IP private/link-local và không truy cập CDN trực tiếp ngoài allowlist. RC.12 thu hẹp ngoại lệ vào hop đến từ nguồn được ghép tương ứng, tránh mượn quy tắc qua host trung gian khác. |
| Worker và cache | Hash chia sẻ cho nguồn C05 và Linux worker, scope probe phát hiện worker cũ. Test giả lập update deployment cũ với cache báo đủ, không spawn preflight GPU. Job vẫn đi qua kiểm tra artifact/cache hiện hành. Khả năng cache đúng revision/bytes ở workspace công ty cần kiểm lúc nghiệm thu. |
| AI và export | Model, pin, engine và policy V2 giữ nguyên. `auto_https_fallback` chỉ bỏ từ chối cả bảng đối với tham chiếu sai giao thức/không hợp lệ đã được xử lý theo hàng. Khâu fetch vẫn kiểm HTTPS/SSRF. Năm export và trace 14/16 cột giữ hợp đồng. |

## Kiểm thử và Root CSV

- RC.11 gốc: Python 336 đạt, 0 lỗi, 0 bỏ qua với đủ chín fixture, 128,28 giây. JavaScript 12 đạt. Notebook giữ LF theo `.gitattributes`.
- RC.12: Python **336 đạt, 0 lỗi, 0 bỏ qua** với đủ chín fixture, 114,72 giây. JavaScript **12 đạt, 0 lỗi, 0 bỏ qua**. Ca tập trung 33 đạt. Không sửa assertion notebook.
- Root CSV thật khớp SHA-256 nguồn, đủ 4.409 dòng/sáu cột. API localhost tự nhận diện 51 host HTTPS và 212 tham chiếu bị loại khi phân tích hình thức. Diễn tập bằng worker C05, SQLite, artifact và API thật, với Modal, ảnh trả về và inference mô phỏng. Scope offline cố định, không sửa Secret. Lượt tích lũy **1.000 → 2.000 → 3.000 → 4.000 → 4.409**. Bốn hash checkpoint cha khớp; `integrity_check` đạt. **794 PER + 3.526 FIX + 89 FAILED = 4.409** là kết quả giả lập. Không trùng/mất dòng, FAILED trống classification, năm export đủ, Combined 16 cột khi có selection. Không fetch artwork và không upload CSV.
- `python -X utf8 runtime/rc11-signoff/root-smoke.py --fixed` là lệnh chạy độc lập trong worktree Codex với fixture riêng. Chỉ đóng gói kết quả tổng hợp.

## Windows và artifact

- Frozen `--self-check` đạt trên Portable RC.11 và RC.12. Chrome/localhost đã kiểm bản đóng gói thật: Disconnected, không dùng credential giả kế thừa, CSV/XLSX, chọn phạm vi, năm export, hợp đồng 14/16 cột, Dark/Light, viewport 390/1280 px và lịch sử qua restart. Test gọi API local cũng từ chối nhập phê duyệt thủ công.
- Cả hai Setup từ chối thư mục thiếu ownership và từ chối khi app đang chạy. Registry, shortcut và hồ sơ RC.10 giữ nguyên. Trọn vòng R04/R05 cài/gỡ/cài lại/rollback trên RC.11/RC.12 **NOT TESTED**, theo quyết định giữ máy hiện tại của PO. Mã NSIS giữ nguyên, ngoài resource phiên bản build. Đưa việc này vào checklist máy tiếp nhận.
- Mỗi Portable có 1.122 tệp. Xác minh PE AMD64, CRC, hash executable và 29 tệp nguồn/asset khớp Git sau chuẩn hóa LF. Kiểm kê không thấy credential, hồ sơ cá nhân, dữ liệu thật, model cache, notebook hoặc checkpoint. Bundle Anti có đúng ba tệp, các byte khớp artifact rời. Bản thay thế dùng bộ cài chưa ký số và phân phối qua IT.

| Artifact | Byte | SHA-256 |
|---|---:|---|
| RC.11 Setup | 23.332.620 | `964463b23239fddf3a0c27789a6356008bea2194912663ce7826daae998e2b88` |
| RC.11 Portable | 30.307.155 | `08650bc4b9464d50b6a35d95166d9d6f7bf67eb2fd992e3f69c10348a68c8e87` |
| RC.11 SHA256.json | 1.108 | `0169c2d88b4d4a3d37f07a249259fdfc31e33bf5a4708990519ab35b8bd7b3d3` |
| RC.11 Handover gốc | 53.336.251 | `012fcdc5a63dc06ef96819ee4226bd8f44ad48923659396eac3152977d7c670d` |
| RC.12 Setup | 23.350.889 | `a7dab0e7a8463fba39c51286eb2372536d787186fd3a9766a9678462ae72892d` |
| RC.12 Portable | 30.882.619 | `cbc05a1016a996e06f5af686f95d63309e14afd2f77571b8c83ad193a7879fcd` |
| RC.12 SHA256.json | 774 | `aa77e1d59114544a6c015b3aefb8ec7a776845cc8339abea670fdbfe2fd70956` |

## Bằng chứng live và điều kiện bàn giao

Không deploy, cập nhật Secret, gọi GPU, tải private CSV hoặc thay đổi billing trong kiểm toán. Bằng chứng Modal thực tế của các bản trước giữ giá trị theo đúng bản và phạm vi đã chạy. RC.11/RC.12, workspace công ty, quyền dữ liệu, billing, G6 và G7 cần biên bản tại bên tiếp nhận. Thử nghiệm offline không đo độ chính xác AI. H03 dùng nhãn tham chiếu do AI sinh chưa được người duyệt; V2 còn dưới mục tiêu recall/F1/coverage. Pilot đối soát thủ công toàn bộ PER/FIX/FAILED.
