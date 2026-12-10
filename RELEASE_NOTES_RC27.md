# RC.27 (`0.4.0-rc.27`): Policy C và cờ rà soát cho ca khó

**Trạng thái: KHÔNG ĐẠT, không deploy, không phát hành.** Benchmark 10/12/2026 trên L4 (mục 4): policy C làm 34/140 dòng có media bị `QWEN_INVALID_OUTPUT` (RC.26: 1) và chạy chậm 2,2 lần. **Không bấm Cập nhật AI với bộ cài RC.27.** Nền là RC.26 (`v0.4.0-rc.26`), giữ nguyên để quay lui.

## 1. Thay đổi

| Nội dung | Chi tiết |
|---|---|
| Policy | `v2-rc27-qa-refined-3` (Experiment C), SHA256 `5c304bc3f1b97572aff76aaf31d5ee4799cee6e08570a7470d0ed9e2582af0d8`, đúng từng byte bản đã chạy trên 11.965 sản phẩm |
| FIX | Thiết kế bán lại nguyên trạng, gồm Athlete Merch, Celebrity Merch, fan art |
| PER | Thiết kế chứa ảnh, tên, monogram, lời nhắn, số áo hoặc nội dung tùy chỉnh riêng cho khách |
| FAILED | Không đổi: lỗi kỹ thuật, không có nhãn |
| Cờ rà soát | Mới, xem mục 2. **Không đổi nhãn** |
| Mô hình, engine, GPU, Recovery, checkpoint, Pause/Resume | Không đổi so với RC.26 (profile `l4-v19`) |
| Gói Windows | Loại Pillow (Desktop không giải mã ảnh; bản 12.0.0 có CVE đã công bố) |

## 2. Cờ rà soát (`needs_review`) và confidence
Mô hình tự báo confidence 0,95 cho đa số dòng nên không phân biệt được ca khó. RC.27 bật `needs_review` thêm khi:
1. PER nhưng không có bằng chứng ảnh cá nhân hoặc collage (chỉ dựa vào tên hoặc chủ thể: dễ lẫn merchandise và teamwear đặt riêng);
2. bằng chứng mô hình đưa ra mâu thuẫn với nhãn;
3. confidence dưới 0,5 (mô hình chép lại số `0.0` của ví dụ trong prompt);
4. FIX nhưng ảnh artwork là ảnh chụp có khuôn mặt và không có chữ (ngưỡng ảnh của V1, `margin > 0,03`).

Mọi dòng `needs_review` hiển thị confidence **tối đa 0,6**. Đây là mức trần, **không phải** xác suất đã hiệu chỉnh.

Đối chiếu trên đầu ra của thí nghiệm C (9.866 dòng có nhãn; quy tắc 4 chưa tính vì không lưu đặc trưng OCR/khuôn mặt):
- khoảng **952 dòng (9,6%)** được bật cờ, so với 10 dòng trước đó;
- trên 520 dòng QA-544 có nhãn (**AI-assisted, không phải ground truth**; chỉ gồm các dòng đổi FIX→PER), cờ bắt được 149/154 dòng QA không đồng ý. Tỷ lệ bất đồng ở nhóm có cờ là 36%, nhóm không cờ 5%.
- **Không** bắt được phần lớn lỗi custom teamwear → FIX (bằng chứng và confidence trông giống FIX thường).

## 3. Chất lượng: điều đã biết và chưa biết
- Đo trên **74 dòng bất đồng do AI gán nhãn** (QA-84): C đúng 57, RC.26 đúng 50. Mẫu nhỏ, chọn lọc, không đại diện.
- Đo trên nhãn người: mới có mẫu 160 dòng chọn có chủ đích ở mục 4. **Không** suy ra precision/recall cho toàn bộ dữ liệu.
- Lỗi còn lại do chính policy/mô hình, RC.27 chỉ gắn cờ chứ không sửa nhãn: merchandise kiểu catalogue (ví dụ trên Key Fob) bị PER; một phần teamwear đặt riêng bị FIX. Sửa nhãn cần đổi prompt và đo lại trên GPU; việc đó cần PO duyệt.

## 4. Benchmark 160 sản phẩm trên L4 (10/12/2026, đã đo)

**Điều kiện.** Một container L4, profile `l4-v19` (batch 12, 24 luồng phân loại, bf16, FLA), cùng media đóng băng, cache đặc trưng lạnh cho mỗi nhánh, warm-up bằng cả hai prompt. Thứ tự `rc26` → `rc27` → `rc26b` (lặp để đo nhiễu). Nhánh "RC.26" là **prompt RC.26 chạy trên mã RC.27** (có cờ rà soát mới), nên đây là A/B của policy. Khác production: 4 luồng giải mã (không phải 12), không có độ trễ mạng, trần 4 CPU. Mẫu 160 dòng: 40 PER mà RC.26 production bỏ sót, 40 PER khác, 60 FIX, 10 PDF, 10 FAILED; 140 dòng có nhãn người; 20 dòng không tải được media (hai nhánh như nhau).

| Chỉ số | RC.26 | RC.27 | RC.26 lặp |
|---|---|---|---|
| Thời gian (s) | 157,3 | **342,0** | 151,2 |
| Sản phẩm/giờ | 3.661 | **1.684** | 3.811 |
| Giây mỗi 20 sản phẩm | 19,7 | **42,7** | 18,9 |
| Độ trễ batch trung vị (s, batch 12) | 8,8 | **22,1** | 8,8 |
| GPU bận suy luận (s) / sử dụng trung bình | 144,8 / 68% | 336,0 / 84% | 139,6 / 70% |
| VRAM thiết bị đỉnh (GiB) | 14,2 | 14,6 | 14,1 |
| Token vào (tổng / mỗi lượt) | 132.741 / 830 | 163.461 / 1.022 | 132.741 / 830 |
| Token ra (tổng / mỗi lượt / dài nhất) | 8.536 / 53 / 61 | 13.135 / 82 / **220** | 8.472 / 53 / 61 |
| `QWEN_INVALID_OUTPUT` | 1 | **34** | 1 |
| FAILED tổng (gồm 20 lỗi media) | 21 | **54** | 21 |

**So với nhãn người** (hàng = nhãn người; "không trả lời" = FAILED):

| | RC.26 → PER / FIX / không trả lời | RC.27 → PER / FIX / không trả lời |
|---|---|---|
| PER (80) | 37 / 37 / 6 | 42 / 17 / 21 |
| FIX (60) | 0 / 55 / 5 | 0 / 39 / 21 |

| Chỉ số | RC.26 | RC.27 |
|---|---|---|
| PER precision / recall / F1 (trên dòng có trả lời) | 1,00 / 0,50 / 0,67 | 1,00 / 0,71 / 0,83 |
| FIX precision / recall / F1 (trên dòng có trả lời) | 0,60 / 1,00 / 0,75 | 0,70 / 1,00 / 0,82 |
| Đúng trên cả 140 dòng (FAILED tính là sai) | **92 (65,7%)** | **81 (57,9%)** |
| Theo tầng: PER bị bỏ sót / PER khác / FIX | 1/40, 36/40, 55/60 | 15/40, 27/40, 39/60 |

- **Hồi quy** (RC.26 đúng, RC.27 không đúng): 26 dòng (9 PER, 17 FIX). Trong đó 25 dòng là lỗi kỹ thuật, 1 dòng đổi sai nhãn. **Cải thiện:** 15 dòng (14 PER, 1 FIX).
- Trên các dòng có trả lời, policy C tốt hơn rõ ở PER. Lợi ích đó mất vì lỗi output. Tầng "PER bị bỏ sót" được chọn từ lỗi của RC.26 nên RC.26 gần 0 theo cách chọn mẫu.
- Nhiễu giữa hai lượt RC.26: 2/160 nhãn đổi.
- **`needs_review` hiệu quả thấp trên mẫu này:** RC.27 bật cờ 25 dòng có trả lời, chỉ trúng 1 trong 17 dòng sai (RC.26: 34 cờ, trúng 3/37). Không dùng cờ này làm bộ lọc lỗi.

**Nút cổ chai.** Prompt policy C thêm thực đo **192 token vào mỗi lượt (+23%)**, ít hơn ước tính 270. Phần chậm chủ yếu do token ra: có output chạy đến trần `max_new_tokens=220`, JSON bị cắt nên không hợp lệ, và cả batch phải chờ mẫu dài nhất (số bước giải mã 909 → 3.365). Output thô không được lưu nên **chưa biết** mô hình sinh gì (lặp mã bằng chứng, giải thích thêm, hay khác).

**Chưa giải thích được.** Thí nghiệm C (T4, NF4, cùng prompt) chỉ có 10 `QWEN_INVALID_OUTPUT` trên khoảng 9.900 dòng có media, nhưng trên dữ liệu khác. Khác biệt có thể do bf16/L4 hoặc do dữ liệu; chưa kiểm chứng.

**Tài nguyên và chi phí.** Container 825 s (nạp runtime 26 s, warm-up 86 s + 54 s). Modal billing ghi **$0,225** cho lượt benchmark và $0,0003 cho bài thử guard (trần $0,50; sổ chi phí tính cận trên $0,339). Ước tính theo thời gian: RC.26 ≈ $0,04, RC.27 ≈ $0,09 cho 160 dòng. RSS đỉnh tiến trình 19,2 GiB (trần 24 GiB). Không còn container nào, app tạm đã dừng, không tạo deployment hay Volume. Media của khách được Modal giữ tạm trong kho đầu vào của lời gọi.

**Phía laptop.** Client dùng đỉnh 16,7 GB bộ nhớ commit khi gửi snapshot 939 MB, RAM trống có lúc 0 MB (máy không treo). Lần sau phải đổi cách gửi media trước khi chạy.

## 5. Đề xuất trước khi benchmark lại (cần PO duyệt; chưa làm)
1. Chẩn đoán nhỏ: chỉ chạy RC.27 trên 34 dòng lỗi, **lưu output thô**, so bf16 với NF4. Ước tính ≈ $0,15.
2. Chọn cách sửa theo bằng chứng, không đổi chữ trong policy C: (a) sinh có ràng buộc theo schema, hoặc dừng ở JSON hoàn chỉnh đầu tiên và trích đúng đối tượng đó; (b) dùng NF4 nếu lỗi chỉ xảy ra ở bf16; (c) chỉ tăng `max_new_tokens` nếu output dài hợp lệ, vì không chữa được vòng lặp.
3. Nếu vẫn cần sửa lời policy để ép output ngắn, đó là quyết định của PO.
4. Tiêu chí đạt: `QWEN_INVALID_OUTPUT` không cao hơn RC.26, thời gian không quá RC.26 + 5%, precision PER ≥ 0,97 và recall PER không thấp hơn RC.26.

## 6. Cập nhật và quay lui
- Cài đè RC.26, rồi bấm **Cập nhật AI**. Worker RC.26 vẫn kết nối được để xem lịch sử nhưng **không nhận job RC.27**, nên không thể âm thầm chạy policy cũ.
- **Trước khi Cập nhật AI:** hoàn tất hoặc bỏ job RC.26 đang tạm dừng; chúng không tiếp tục được trên worker RC.27.
- Quay lui: cài lại bộ cài RC.26 rồi Cập nhật AI khi không có job đang chạy hoặc tạm dừng.

## 7. Rủi ro còn tồn tại
- Lỗ hổng đã công bố trong worker image (pip-audit, 10/12/2026). Không nâng trong RC.27.

| Gói | Mức ảnh hưởng trong ứng dụng này | Khắc phục đề xuất |
|---|---|---|
| Pillow 12.3.0 (42 mã, lỗi bộ nhớ và DoS) | **Cao nhất:** giải mã ảnh do khách cung cấp, mã không giới hạn định dạng. Giảm nhẹ: chỉ host đã duyệt, giới hạn byte/pixel, container tạm thời | Nâng 13.0.0 kèm A/B nhãn: trên 223 media, pixel khác ở 12 ảnh sau giải mã và 22 ảnh sau resize (lệch tối đa 19/255, trung bình < 0,21). Tạm thời: giới hạn `formats` của `Image.open` sau khi thống kê định dạng toàn bộ dữ liệu |
| PyMuPDF 1.26.5 (1 mã) | Thấp: lỗi ở lệnh CLI `embedded get`, ứng dụng không dùng | Nâng 1.26.7, so pixel render PDF |
| requests 2.32.5 (1 mã) | Thấp: hàm `extract_zipped_paths` không được gọi | Nâng 2.33.0 |
| accelerate 1.12.0 (1 mã) | Thấp: trọng số ghim revision và kiểm SHA | Chưa có bản vá; theo dõi |
| torch 2.11.0 (1 mã) | Thấp: `torch.jit.script`, không dùng | 2.13.0, để đợt nâng nền tảng |

- Desktop RC.27 không đóng gói Pillow. Môi trường build còn `pillow 12.0.0` (nên nâng 13.0.0); pip-audit không báo lỗi ở gói build nào khác.
- Tỷ lệ dòng bị cờ do quy tắc 4 chưa đo.
- Bộ cài chưa ký số; chưa thử trên máy sạch.

## 8. Bản đóng gói và kiểm thử

Build từ commit `7d5efa708fcec4dddbcd78031563ccd106685015` (`source_dirty=false`, `signed=false`), thư mục `runtime/r04-dist/0.4.0-rc.27/` (ngoài Git).

| Tệp | Byte | SHA256 |
|---|---|---|
| `ProductClassifierV2-0.4.0-rc.27-x64-Setup.exe` | 21.831.359 | `35a267a4facef8ac3d9ef9bb28b946ac4eab02ca3cb8ca8d9aa72e2b2247eb33` |
| `ProductClassifierV2-0.4.0-rc.27-x64-Portable.zip` | 25.938.334 | `ae5c362a7da7c7e2e2f5c4eba89c7ffc705a4736c066abb7812ed526137c5d80` |
| `ProductClassifierV2.exe` | 12.133.021 | `388cbb7b0f4e37620fe6d53d2b418a0c4393dddf1ee7494364fa658311327f2f` |

| Kiểm thử | Kết quả |
|---|---|
| Toàn bộ `pytest tests` (CPU, `runtime/r25-test-env`) | PASS 733 / FAIL 0 |
| Build: self-check bản đóng băng và smoke cửa sổ Desktop (Demo, dữ liệu tổng hợp) | PASS |
| Nhập XLSX, xuất 5 tệp khi PIL bị chặn (chạy từ mã nguồn) | PASS |
| Quét gói Portable: không có `.env`, token, `admin.json`, CSV/XLSX/SQLite, dữ liệu QA; prompt đóng gói đúng SHA256 | PASS |
| Cài đè bằng Setup, chạy Portable trên máy sạch | **NOT TESTED** |
| Cập nhật AI, job thật trên worker production | **NOT RUN** (không deploy) |
| `rc27_sample` tải media, dry run trên 160 dòng (model giả) | PASS |
| Benchmark GPU A/B (mục 4) | Chạy xong; **RC.27 KHÔNG ĐẠT** |

Chi phí phát sinh: **≈ $0,23** (mục 4), trong trần $0,50 đã duyệt.
