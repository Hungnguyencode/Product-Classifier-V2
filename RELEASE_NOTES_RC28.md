# Product Classifier V2 — 0.4.0-rc.28 (bản tăng tốc)

RC.28 giữ nguyên policy C, 4 model và kết quả phân loại của RC.27. Bản này chỉ tăng tốc và làm cứng thêm.

## Desktop mới (11/12/2026): kết nối lúc mở app, nguồn ảnh HTTPS công khai

Nhánh `claude/rc28-desktop-ux`, build từ `f613215` (tag `v0.4.0-rc.28`). **Production đã lên v23** lúc 19:02 (+07) 11/12/2026: PO cài bản này rồi tự bấm Cập nhật AI. Kiểm tra sau deploy: phiên 21 dòng trên v23 có 0/21 dòng lệch so với v22, không còn container nào chạy (`docs/RC28_HANDOVER_VI.md` mục 00.9). **Người thử phải dùng bản Desktop mới**; hướng dẫn ở `docs/HUONG_DAN_NGUOI_THU_RC28_DESKTOP_VI.md`.

Còn là pre-release vì chưa thử cài trên máy sạch và bộ cài chưa ký số (SmartScreen: More info → Run anyway).

- `ProductClassifierV2-0.4.0-rc.28-x64-Setup.exe`: sha256 `ccdf8c04022796338b67968bc0c4a172bef7e151707b77e757643f89cdd68e34`
- `ProductClassifierV2-0.4.0-rc.28-x64-Portable.zip`: sha256 `c6411be5d7076efb724359820413ac2ca8a56f28957c25efcb2d30aeccbb3248`
- Worker v23 (production từ 19:02 11/12/2026): `bc677a2a496b3afed54dbf963e96eed3a4d491e0bbc7ea89cd6ceb3b2cdc2830`. Job bundle không đổi (`0b9e1d33…`).
- Desktop mới vẫn làm việc với v22 (`712edee4…`) trước khi cập nhật và sau khi rollback.

Thay đổi:

- **Mở app:**
  - Kết nối đã lưu và đã xác minh trước đó dùng được ngay; app xác minh lại ở nền.
  - Header hiện "Đang kết nối lại…", không còn "Demo" thoáng qua. Các nút kết nối bị khóa trong lúc xác minh.
  - Xác minh thất bại thì báo lý do. Bấm Chạy trong lúc xác minh thì lệnh gửi chờ kết quả xác minh.
- **Nguồn ảnh:**
  - Bỏ hộp "Xác nhận nguồn ảnh". Không còn chuyển sang Cài đặt hay chạy Thiết lập AI vì tên miền mới.
  - Sau Cập nhật AI, worker tải ảnh từ mọi tên miền HTTPS công khai (chỉ cổng 443). Mọi bước chuyển hướng (tối đa 4 yêu cầu) đều được kiểm lại.
  - Luôn chặn: localhost, mạng nội bộ, loopback, link-local, metadata, DNS rebinding, userinfo, mọi scheme khác https.
  - Dòng bị chặn ra FAILED kèm lý do (`MEDIA_ADDRESS_BLOCKED`, `MEDIA_URL_BLOCKED`, `MEDIA_HOST_NOT_APPROVED`).
  - Thay đổi phạm vi được ghi vào nhật ký kiểm toán. Mã băm phạm vi thể hiện chế độ mới.
- **Không đổi:** Policy C, 4 model, prompt, logic PER/FIX. Phạm vi danh sách tên miền chạy y như v22.
- **Rollback về v22:** phải trả Secret phạm vi về danh sách cũ. Xem `docs/RC28_HANDOVER_VI.md` mục 00.7.

Bản `20928da` bên dưới (Setup `cfc6ee51…`) nay nằm trong `…-stale-20928da`.

**Production đã lên v22** (11/12/2026 12:35 +07; PO tự bấm Cập nhật AI):
- Worker `712edee498d64c7a80fbd99412f1aef39e1742c36b8c4765909ef5fac3ea243b`, job bundle `0b9e1d33…` (giống RC.27).
- Phiên kiểm tra `c893134ac8eb48b9` (21 dòng 600–620): 21 FIX, 0 FAILED, 0 dòng lệch so với `3ea24d65c50c4119`.
- **Rollback về v21 (RC.27):** chạy khi không có job đang chạy:

  ```
  modal app rollback pc-c05-r03-v1 v21 --env main
  ```

  Hoặc cài bộ cài RC.27 (`219f256`), rồi bấm Cập nhật AI.

**Bộ cài hiện hành** (chỉ đổi Desktop, không cần deploy lại), build từ commit `20928da`:
- `ProductClassifierV2-0.4.0-rc.28-x64-Setup.exe`: sha256 `cfc6ee51969729ffe3cba68ad5fd2d4dae4567fe7983956bcc8069cdaea093d5`
- `ProductClassifierV2-0.4.0-rc.28-x64-Portable.zip`: sha256 `4af0c5ea66ae0a6a147ea6203febb584ba67a8dcfe8fdda9e5f1a4df9746df79`
- Bản `670d6c4` trước đó được giữ lại trong `…-stale-670d6c4`.
- Bàn giao và số đo: `docs/RC28_HANDOVER_VI.md` (mục 0 là phần sau deploy v22).

## Thay đổi so với bản `670d6c4` (chỉ Desktop)

- **Không còn lỗi đỏ UNKNOWN thoáng qua lúc kết thúc:** khi thấy call đã xong, Desktop đọc lại biên nhận. Đây là race giữa poll của Desktop và lúc worker ghi biên nhận; không có exception nào, và không liên quan đến v22.
- **Lỗi poll tạm thời:** hiện màu vàng "Đang kết nối lại…", giữ nguyên trạng thái và tiến độ đã xác minh. Chỉ chuyển đỏ từ lần thất bại liên tiếp thứ 6 (khoảng 30 s) hoặc khi hết lượt retry.
- **"Gửi → Hoàn tất" hiển thị được:** trước đây payload gửi xuống UI bỏ sót trường này. Mốc submit giờ được ghi vào `job.json` ngay từ bước SUBMITTING.
- **Cập nhật AI:** tự đối soát, không hỏi, một attempt chưa xác minh khi cùng lúc thỏa ba điều kiện:
  - quá thời gian sống tối đa của call (đọc timeout từ deployment) cộng 1 h;
  - đã kết thúc trên máy này hoặc Modal không còn biết call;
  - app không có gì đang chạy.

  Mỗi lần tự đối soát đều ghi audit. Các trường hợp khác vẫn hỏi hoặc chặn như trước.
- **Kiểm thử:** full suite 3 lần liên tiếp, mỗi lần 984 passed, 2 skipped.

**Bản `670d6c4`** (đã thay):
- Các mục 1–7 bên dưới mô tả bản thử nghiệm trước đó (worker `8c29b5c0…`, build `1afcad6`), đo trên bộ R21 (input `c12813ec…`), khác bộ 21 dòng 600–620. Bản thử nghiệm đó đã được thay bằng bản cuối, và các file build của nó được giữ lại trong `runtime/r04-dist/0.4.0-rc.28-stale-1afcad6`.

## Thay đổi của bản `670d6c4` so với bản thử nghiệm (`1afcad6`)

- **Cập nhật AI (update_guard):**
  - Đối chiếu được các attempt có claim đã hết hạn.
  - Thông báo nêu đúng session đang chặn và loại lỗi.
  - Cho phép xác nhận có kiểm digest, có ghi audit.
- **Telemetry setup:**
  - Worker ghi `PC_SETUP_STEPS` cho từng bước.
  - Desktop hiển thị "Gửi → Hoàn tất".
  - Fingerprint worker đổi sang `712edee4…`. Bundle không đổi.
- **Thiết lập AI:** nhả kết nối trước khi luồng setup chạy (sửa race condition, trước đây làm `test_connection_expiry` fail không ổn định).
- **Connect trên máy mới:** dò worker từ mới nhất về cũ nhất. Kết nối worker RC.27 giảm từ 16 probe (76.23 s đo trên staging) xuống 3 probe.
- **`SHA256.json`:** ghi thêm `worker_sha256`, `worker_bundle_sha256` và `release_profile`.
- **Kiểm thử:** full suite chạy 3 lần liên tiếp, mỗi lần 942 passed, 2 skipped.
- **Bộ cài:**
  - `ProductClassifierV2-0.4.0-rc.28-x64-Setup.exe`: sha256 `eceb74fc816c12d88536f10c5d107f790c444c3580ab1b355f77c46e6c3efb11`
  - `ProductClassifierV2-0.4.0-rc.28-x64-Portable.zip`: sha256 `61f3a2b476a321309f256943dd2e47d78b938d62740b1239e0bef7d0d1b1436f`

## 1. Thay đổi

- **Desktop, trước khi spawn:** gộp scope, fingerprint worker và cấu hình triển khai vào 1 lần probe (trước đây là 2 container dùng một lần), và chạy song song các lookup và hydrate. Nếu probe gộp không trả True, Desktop quay lại đúng các bước kiểm tra cũ, nên không bỏ bước nào.
- **Worker `8c29b5c0…`:**
  - Kiểm scope song song.
  - Lỗi GPU (CUDA, hoặc OOM ở cỡ retry 512 px) không bao giờ ra COMPLETED. Dòng tính sau sự cố không được ghi. Retry có giới hạn, giữ checkpoint và dùng cùng call id.
  - Warm reuse được làm lại tận gốc, kèm mốc checksum trọng số lấy ngay lúc nạp.
- **Profile mặc định `l4-v20`** = `l4-v19` + `PC_FAST_PARALLEL_SCOPE=1`. Prewarm và 4 CPU vẫn tắt.
- **Profile tùy chọn `l4-v20-warm`** (warm reuse, giữ container 120 s): xem mục 4.
- **Job bundle không đổi (`0b9e1d33…`).** Desktop RC.28 vẫn làm việc được với worker RC.27 đang chạy, và job RC.27 đang tạm dừng vẫn tiếp tục được.

## 2. Tốc độ đo được (L4, staging riêng, 11/12/2026)

| Chỉ số | RC.26 / RC.27 | RC.28 `l4-v20` | RC.28 `l4-v20-warm`, job liên tiếp |
|---|---|---|---|
| Submit phía Desktop | 17–21 s (đo RC.27) | **8,7–11,5 s** (trung vị 9,7 s) | như `l4-v20` |
| R21 elapsed worker | RC.26: 47,8 s (`l4-v19`); RC.27: 49–60 s | **44,1–47,3 s** | **15,6–16,4 s** |
| R21 spawn → COMPLETED | RC.27: 74–98 s | 70,8 s (thêm 32–45 s nếu phải chờ L4) | **29,9–36,2 s** |
| 160 dòng elapsed | RC.27: 159–163 s | (chưa đo riêng) | **126,9 s** |

- So với RC.26 khi chạy lạnh, RC.28 nhanh ngang hoặc nhanh hơn một chút. Phía Desktop nhanh hơn khoảng 8–10 s ở mỗi lần gửi job.
- Với `l4-v20-warm`, các job liên tiếp nhanh hơn rõ rệt.
- Thời gian chờ GPU (queue L4) phụ thuộc Modal: đo được từ 4 đến 45 s, và có một lần phải chờ hơn 300 s.

## 3. Chất lượng

- **R21:** nhãn, confidence, `needs_review`, FAILED và mã lỗi giống hệt RC.27 (A1), trên cả job lạnh, job ấm và job không bật warm.
- **160 dòng:** 95 FIX, 51 PER, 14 FAILED (đều do media), 57 cần review. Chỉ 2 dòng khác baseline, và đó là 2 dòng vốn đã dao động giữa hai baseline RC.27.

## 4. Bật warm reuse (tùy chọn)

Tạo file `%LOCALAPPDATA%\ProductClassifierV2\config\deploy-profile.json` với nội dung `{"profile": "l4-v20-warm"}`, khởi động lại app, rồi bấm **Cập nhật AI**.

- **Lợi ích:** một job đến trong vòng 120 s sau job trước sẽ dùng lại model đã nạp và đã kiểm.
- **Chi phí:** sau mỗi job, container giữ GPU rảnh tối đa 120 s, khoảng $0,03.
- **Khi nên bật:** nên bật khi chạy nhiều job nhỏ liên tiếp. Với job lớn chạy đơn lẻ, lợi ích không đáng kể.
- **Tắt lại:** xóa file, khởi động lại app, rồi bấm **Cập nhật AI**.

## 5. Cập nhật và quay lui

1. Hoàn tất hoặc tạm dừng xong các job đang chạy. Job RC.27 đang tạm dừng nên được **Tiếp tục** cho xong trước, vì app chặn Cập nhật AI khi còn job tạm dừng.
2. Cài `ProductClassifierV2-0.4.0-rc.28-x64-Setup.exe` đè lên RC.27.
3. Mở app, bấm **Kết nối**. Worker RC.27 vẫn được chấp nhận (bản cũ còn tương thích), và app đề nghị **Cập nhật AI**.
4. Bấm **Cập nhật AI** để triển khai worker `712edee4…` (bản cuối; bản thử nghiệm là `8c29b5c0…`) với cấu hình `l4-v20` (`deploy_config` `2ea8e447…`).
5. **Quay lui:** cài lại bộ cài RC.27 (`219f256`), rồi bấm Cập nhật AI khi không có job đang chạy hoặc đang tạm dừng.

## 6. Kiểm thử và đóng gói

- **Toàn bộ test** (`runtime/r25-test-env`): 893 passed, 2 skipped.
- **Bộ cài** được build từ commit `1afcad6` (cây sạch, chưa ký):
  - `ProductClassifierV2-0.4.0-rc.28-x64-Setup.exe`: sha256 `09129a71a52fcac4293c594a48e544fb8c10eb17e7b11f10f0a1e9134bb70218`
  - `ProductClassifierV2-0.4.0-rc.28-x64-Portable.zip`: sha256 `4eac42ecb3601e08dd0d589e9153078d24d1c06ae6be520c3b1db9ca79604775`
- **Kiểm tra exe frozen:** self-check đạt. Smoke test Desktop đạt (WebView2 edgechromium, Demo COMPLETED, đủ 5 kiểu export, tải file về được).
- Bộ cài RC.27 trong `runtime/r04-dist/0.4.0-rc.27` không bị thay đổi.

## 7. Chưa làm và rủi ro

- **Chưa deploy production.** Worker RC.28 chỉ lên production khi bạn bấm Cập nhật AI trong app.
- **Chưa thử cài trên máy sạch.** Máy này đang cài bản thật của người dùng.
- **Chưa đo job 816 dòng với `l4-v20`.** Mỗi cấu hình mới có ít mẫu (4 job lạnh, 5 job ấm).
- **Thời gian chờ L4 trên Modal** không phụ thuộc phiên bản và có thể làm job lạnh chậm hơn số liệu ở trên.
