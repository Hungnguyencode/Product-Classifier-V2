# RC.27 (`0.4.0-rc.27`): Policy C và cờ rà soát cho ca khó

**Trạng thái: đã đạt tiêu chí benchmark 160 dòng sau khi sửa (mục 4c), CHƯA phát hành, chưa deploy. Release chưa PASS.** Còn mở trước khi phát hành (mục 7, 7b): CVE trong các decoder Pillow vẫn dùng, thử cài trên máy sạch, Cập nhật AI và quay lui trên worker thật. Nền là RC.26 (`v0.4.0-rc.26`), giữ nguyên để quay lui.

## 1. Thay đổi

| Nội dung | Chi tiết |
|---|---|
| Policy | `v2-rc27-qa-refined-3` (Experiment C), SHA256 `5c304bc3f1b97572aff76aaf31d5ee4799cee6e08570a7470d0ed9e2582af0d8`, đúng từng byte bản đã chạy trên 11.965 sản phẩm |
| FIX | Thiết kế bán lại nguyên trạng, gồm Athlete Merch, Celebrity Merch, fan art |
| PER | Thiết kế chứa ảnh, tên, monogram, lời nhắn, số áo hoặc nội dung tùy chỉnh riêng cho khách |
| FAILED | Không đổi: lỗi kỹ thuật, không có nhãn |
| Đầu câu trả lời của Qwen | Ép bắt đầu bằng `{"classification":"` (chỉ với prompt đóng gói). PER/FIX vẫn do mô hình sinh; policy, mô hình, bộ phân tích và `max_new_tokens=220` không đổi |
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

## 4. Benchmark lượt 1, trước khi sửa (10/12/2026, KHÔNG ĐẠT)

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

**Nguyên nhân:** xem mục 4b (chẩn đoán cùng ngày).

**Tài nguyên và chi phí.** Container 825 s (nạp runtime 26 s, warm-up 86 s + 54 s). Modal billing ghi **$0,225** cho lượt benchmark và $0,0003 cho bài thử guard (trần $0,50; sổ chi phí tính cận trên $0,339). Ước tính theo thời gian: RC.26 ≈ $0,04, RC.27 ≈ $0,09 cho 160 dòng. RSS đỉnh tiến trình 19,2 GiB (trần 24 GiB). Không còn container nào, app tạm đã dừng, không tạo deployment hay Volume. Media của khách được Modal giữ tạm trong kho đầu vào của lời gọi.

**Phía laptop.** Client dùng đỉnh 16,7 GB bộ nhớ commit khi gửi snapshot 939 MB, RAM trống có lúc 0 MB (máy không treo). Lần sau phải đổi cách gửi media trước khi chạy.

## 4b. Chẩn đoán output không hợp lệ (10/12/2026, đã đo)

Cùng input (ảnh và context dựng lại bằng mã production), cùng cách chia batch, cùng L4, torch 2.11.0, kernel FLA, policy C, `max_new_tokens=220`.

| | BF16 | NF4 |
|---|---|---|
| Hợp lệ, batch đầu (12 input lỗi, so cặp) | **2/12** | **11/12** |
| Hợp lệ, toàn bộ đã chạy | 14/52 (nhóm lỗi 7/44, đối chứng 7/8) | 11/12 (chỉ kịp 1 batch) |
| Token ra trung vị | 185 | 24 |

- **38/38 output hỏng của BF16 mở đầu bằng văn xuôi "Based on the visual evidence…"** trước JSON, trái yêu cầu "Return only one JSON object". 18 trường hợp viết xong JSON đúng phía sau nhưng bộ phân tích từ chối vì có chữ đứng trước; 20 trường hợp hết 220 token trước khi tới JSON. Không có vòng lặp, thẻ `<think>` hay sai schema.
- **Yếu tố quyết định là độ chính xác trọng số:** NF4 trên cùng input trả JSON ngay. Thí nghiệm C (NF4) vì vậy không thấy lỗi này. FLA được giữ nguyên giữa hai nhánh nên không phải điều kiện đủ để giải thích khác biệt; nhánh tắt FLA không kịp chạy.
- **Chất xúc tác (giả thuyết, chưa thử):** prompt RC.26 trên BF16 chỉ lỗi 1 dòng; lời policy C ("Examine the whole composition…", "Resolve conflicts explicitly") có thể khuyến khích mô hình tường thuật.
- Trên 8 input so cặp mà BF16 có JSON phía sau, nhãn trùng NF4 cả 8.
- **Chỉ trích JSON sau văn xuôi là không đủ:** theo dòng, còn 16/36 dòng lỗi không có câu trả lời; ước tính đúng 93/140 so với RC.26 92/140.
- **NF4 không khôi phục tốc độ:** số đo L4 trước đây cho NF4 chậm hơn BF16 khoảng 1,47 lần (mục 13.2 `PERFORMANCE_OPTIMIZATION.md`).
- Chi phí chẩn đoán $0,082 theo billing (sổ cận trên $0,126, trần $0,15); tổng hai lượt $0,307. Raw output giữ ngoài repo.

## 4c. Benchmark sau khi sửa (10/12/2026, đã đo): đạt tiêu chí

Cùng snapshot 160 dòng, cùng cấu hình L4 như mục 4, commit `34b1312`. Media gửi theo mảnh 512 KiB; raw output, token, stop reason và độ trễ của từng lượt được giữ ngoài repo.

| Chỉ số | RC.26 | RC.27 đã sửa | RC.26 lặp |
|---|---|---|---|
| Thời gian (s) | 157,2 | **139,0** | 147,9 |
| Sản phẩm/giờ | 3.665 | **4.145** | 3.895 |
| Giây mỗi 20 sản phẩm | 19,6 | **17,4** | 18,5 |
| Độ trễ batch trung vị (s) | 8,2 | **6,7** | 8,5 |
| VRAM thiết bị đỉnh (GiB) | 14,1 | 14,3 | 14,0 |
| RSS đỉnh tiến trình (GiB, cộng dồn qua các nhánh) | 14,1 | 14,5 | 15,9 |
| Token vào mỗi lượt | 830 | 1.025 | 830 |
| Token ra (tổng / mỗi lượt / dài nhất) | 8.528 / 53 / 60 | **3.820 / 24 / 28** | 8.488 / 53 / 60 |
| Stop reason `max_new_tokens` | 0 | 0 | 0 |
| Dòng `QWEN_INVALID_OUTPUT` | 1 | **0** | 1 |
| FAILED tổng (gồm 20 lỗi media) | 21 | **20** | 21 |

| So với nhãn người (140 dòng) | RC.26 | RC.27 đã sửa | RC.26 lặp |
|---|---|---|---|
| PER (80) → PER / FIX / không trả lời | 36 / 38 / 6 | 49 / 25 / 6 | 38 / 36 / 6 |
| FIX (60) → PER / FIX / không trả lời | 0 / 55 / 5 | 1 / 55 / 4 | 0 / 55 / 5 |
| PER precision / recall / F1 | 1,00 / 0,49 / 0,65 | 0,98 / 0,66 / 0,79 | 1,00 / 0,51 / 0,68 |
| FIX precision / recall / F1 | 0,59 / 1,00 / 0,74 | 0,69 / 0,98 / 0,81 | 0,60 / 1,00 / 0,75 |
| **Đúng trên cả 140 (FAILED tính là sai)** | **91 (65,0%)** | **104 (74,3%)** | **93 (66,4%)** |
| Tầng PER bị bỏ sót / PER khác / FIX | 0/40, 36/40, 55/60 | 20/40, 29/40, 55/60 | 2/40, 36/40, 55/60 |

**Tiêu chí:** output không hợp lệ không cao hơn RC.26 (0 so với 1) ĐẠT; khoảng 20 s mỗi 20 sản phẩm (17,4) ĐẠT; chất lượng không thấp hơn RC.26 (104 so với 91–93) ĐẠT.

**Hồi quy so với RC.26: 8 dòng, thuộc 2 tiêu đề sản phẩm.** Cải thiện 21 dòng, thuộc 21 tiêu đề khác nhau. Tính mỗi tiêu đề một lần: đúng 85,7 so với 71,8 trên 107.
- **7 dòng PER→FIX cùng một họ sản phẩm** (Key Fob: hình vận động viên kèm tên và số, mỗi biến thể một tên). Nhãn người là PER; mô hình coi là athlete merch, tức FIX theo policy C. Confidence 0,85–0,95, **không bị gắn cờ**. Trong chẩn đoán, BF16 chưa ép cũng trả FIX ở 2 dòng viết được tới JSON, nên không có dấu hiệu prefix gây ra. Đây là ranh giới nghiệp vụ cần PO quyết định.
- **1 dòng FIX→PER** (Body Pillow có chữ trên hình thú), có gắn cờ.

**Ảnh hưởng của prefix lên nhãn:** so với lượt 1, trên các dòng bản chưa ép trả lời hợp lệ, 99/104 dòng cùng nhãn (RC.26 hai lượt cùng ngày cũng lệch 2/160).

**`needs_review` vẫn không hiệu quả:** chỉ bắt 3/26 dòng trả lời sai (RC.26: 3/38); 38/41 cờ trên dòng có nhãn là báo nhầm. Không dùng làm bộ lọc lỗi.

**Chi phí và tài nguyên.** Container 590 s (nạp 30 s, warm-up 89 s + 24 s). Billing ghi $0,159 cho lượt này (trần $0,25; sổ cận trên $0,249); tổng ba lượt $0,467 (trần $0,56). Không còn container, app tạm đã dừng. Laptop: client đỉnh 685 MiB, RAM trống thấp nhất 3,0 GiB.

**Không phải tốc độ production.** Benchmark dùng media đóng băng (không có mạng) và 4 luồng giải mã; production dùng 12 luồng và tải qua mạng. RC.26 trên production đo 115 s/100 dòng (khoảng 23 s mỗi 20 sản phẩm). RC.27 giảm khoảng 23% thời gian Qwen cộng dồn (1.667 so với 2.154 s), nhưng tốc độ production của RC.27 **chưa đo**.

**Giới hạn.** Mẫu chọn có chủ đích, không suy ra precision/recall toàn bộ dữ liệu. Chỉ đo engine nhanh, L4, BF16: **chưa đo** prefix với NF4 (kể cả cấu hình T4) và engine tuần tự. Không đối chiếu được với thí nghiệm C (chỉ 3/160 dòng khớp).

## 5. Đã sửa
Nguyên nhân (mục 4b): trên BF16, mô hình viết văn xuôi trước JSON.

Prefix chỉ áp dụng cho prompt đóng gói. Prompt thử nghiệm hoặc Final QA chạy không ép; thử nghiệm policy trên BF16 sẽ gặp lại lỗi văn xuôi nếu không thêm prefix tương ứng. Cách sửa: nối `{"classification":"` vào cuối prompt đã mã hóa, rồi ghép lại đầu câu trả lời trước khi phân tích. Đã kiểm bằng tokenizer, template và processor thật: prefix gồm 3 token trọn vẹn, token kế tiếp là `PER` hoặc `FIX`, và đầu vào giống hệt khi mã hóa prompt kèm prefix (cả batch pad trái).

## 6. Cập nhật và quay lui
- Cài đè RC.26, rồi bấm **Cập nhật AI**. Worker RC.26 vẫn kết nối được để xem lịch sử nhưng **không nhận job RC.27**, nên không thể âm thầm chạy policy cũ.
- **Trước khi Cập nhật AI:** hoàn tất hoặc bỏ job RC.26 đang tạm dừng; chúng không tiếp tục được trên worker RC.27.
- Quay lui: cài lại bộ cài RC.26 rồi Cập nhật AI khi không có job đang chạy hoặc tạm dừng.

## 7. Rủi ro còn tồn tại
**Phải xử lý trước khi phát hành:**
- **CVE Pillow 12.3.0** (bảng dưới). Đã giảm: chỉ còn các decoder JPEG, PNG, WEBP, GIF, BMP, TIFF, AVIF được mở media của khách (mục 7b). Các mã nằm trong chính các decoder này chỉ hết khi nâng Pillow 13.0.0, việc cần một lượt A/B nhãn trên GPU.
- Chưa thử cài mới và cài đè trên máy sạch, chưa Cập nhật AI, chưa chạy job và quay lui trên worker production.

- Lỗ hổng đã công bố trong worker image (pip-audit, 10/12/2026). Không nâng trong RC.27.

| Gói | Mức ảnh hưởng trong ứng dụng này | Khắc phục đề xuất |
|---|---|---|
| Pillow 12.3.0 (42 mã, lỗi bộ nhớ và DoS; tất cả sửa ở 13.0.0) | **Cao nhất:** giải mã ảnh do khách cung cấp. Đã giới hạn decoder (mục 7b); vẫn còn các mã trong TIFF, JPEG, PNG, GIF, WEBP, BMP. Giảm nhẹ khác: chỉ host đã duyệt, giới hạn byte/pixel, container tạm thời | Nâng 13.0.0 kèm A/B nhãn trên GPU (khoảng $0,16): trên 223 media, pixel khác ở 12 ảnh sau giải mã và 22 ảnh sau resize (lệch tối đa 19/255, trung bình < 0,21) |
| PyMuPDF 1.26.5 (1 mã) | Thấp: lỗi ở lệnh CLI `embedded get`, ứng dụng không dùng | Nâng 1.26.7, so pixel render PDF |
| requests 2.32.5 (1 mã) | Thấp: hàm `extract_zipped_paths` không được gọi | Nâng 2.33.0 |
| accelerate 1.12.0 (1 mã) | Thấp: trọng số ghim revision và kiểm SHA | Chưa có bản vá; theo dõi |
| torch 2.11.0 (1 mã) | Thấp: `torch.jit.script`, không dùng | 2.13.0, để đợt nâng nền tảng |

- Desktop RC.27 không đóng gói Pillow. Môi trường build còn `pillow 12.0.0` (nên nâng 13.0.0); pip-audit không báo lỗi ở gói build nào khác.
- Tỷ lệ dòng bị cờ do quy tắc 4 chưa đo.
- Bộ cài chưa ký số; chưa thử trên máy sạch.

## 7b. Audit trước phát hành (10/12/2026)

| # | Phát hiện | Trạng thái | Bằng chứng / lý do |
|---|---|---|---|
| 1a | P0: `Image.open` mở media của khách bằng mọi decoder Pillow (`media.py`, `production_recovery.py`) | **FIXED** | Chỉ cho phép JPEG, PNG, WEBP, GIF, BMP, TIFF, AVIF. Dữ liệu chỉ có JPEG, PNG, PDF (snapshot 223 media; đuôi URL của 11.965 dòng thí nghiệm C). 213/213 ảnh snapshot giải mã giống từng byte với Pillow 12.3.0, nên kết quả benchmark mục 4c vẫn đúng. Khoảng 9/42 mã chỉ nằm ở decoder đã bị loại (EPS, PSD, DCX, WMF/EMF, SPIDER, XBM, PPM, MSP). Rủi ro: media ở định dạng khác thành FAILED thay vì được phân loại |
| 1b | P0: các mã còn lại trong decoder được phép | **DEFERRED** | Chỉ vá được bằng Pillow 13.0.0; pixel đầu vào Qwen đổi ở 22/223 media, nên cần A/B nhãn trên GPU (khoảng $0,16). Chưa có ngân sách |
| 2 | P0: bộ cài RC.27 build trước bản sửa prefix | **FIXED** | Build lại từ mã cuối (mục 8) |
| 3 | P0: cài mới, cài đè, Cập nhật AI, quay lui chưa kiểm chứng | **DEFERRED** | Máy build đang cài RC.26 thật; bộ cài ghi đè khóa HKCU và shortcut nên không thử trên máy này. Cập nhật AI và quay lui cần deploy lên Modal, chưa được duyệt. Đã kiểm: self-check bản đóng băng, smoke cửa sổ Desktop, quét gói, test fingerprint worker |
| 4 | P1: `needs_review` gắn cờ sai chỗ | **DEFERRED** + **PO_DECISION** | Run2: PER dự đoán sai 1/60 nhưng nhận 38/41 cờ báo nhầm (quy tắc 1, `classifier_v2.py:25`); FIX sai 25/80, gần hết ở confidence 0,95, không cờ. Confidence và evidence tự báo không tách được lỗi. Phương án đáng tin (xác suất token nhãn ngay sau prefix) cần đo trên GPU. Bỏ quy tắc 1 mâu thuẫn bằng chứng QA-544, nên để PO quyết |
| 5 | P1: 7 dòng Key Fob (một tiêu đề) PER→FIX | **PO_DECISION** | Policy C ghi merch vận động viên có tên và số là FIX "even for an unknown athlete"; mô hình làm đúng policy, nhãn người là PER. Không sửa kỹ thuật, không hardcode |
| 6 | P1: 17,4 s/20 là số benchmark, không phải production | **FIXED** | Đã ghi rõ ở mục 4c |
| 7 | P2: prefix không nằm trong `engine_signature` | **DEFERRED** | Lợi ích thấp: hash bundle worker đã chặn trộn phiên bản. Đổi signature ảnh hưởng xác minh checkpoint ở client |
| 8 | P2: prompt thử nghiệm không được ép prefix | **FIXED** (tài liệu) | Hành vi chủ ý, ghi ở mục 5 |
| 9 | P2: RSS đỉnh tăng dần qua các nhánh trong một container | **DEFERRED** | Chưa phân biệt rò rỉ hay phân mảnh; RC.26 chạy 4.409 dòng ổn. Cần đo RSS theo thời gian ở lượt GPU tới |

## 8. Bản đóng gói và kiểm thử

Build từ commit `bfdf044b253e8cc432d000962b635a80c41d57b7` (`source_dirty=false`, `signed=false`), thư mục `runtime/r04-dist/0.4.0-rc.27/` (ngoài Git). Chứa bản sửa prefix (mục 5) và giới hạn decoder (mục 7b). Bộ cài cũ (commit `7d5efa7`, trước bản sửa) chuyển sang `runtime/r04-dist/0.4.0-rc.27-stale-7d5efa7/`, **không dùng**.

| Tệp | Byte | SHA256 |
|---|---|---|
| `ProductClassifierV2-0.4.0-rc.27-x64-Setup.exe` | 21.834.308 | `c57e24b2ca020275cd78add580e9c733a15d1d91fd062eb62dee51a4b2ba089d` |
| `ProductClassifierV2-0.4.0-rc.27-x64-Portable.zip` | 25.941.459 | `d231e89f20bb11f4f647eb2c84fdf7a925fb3d1c17e9811a769c08672ba3913e` |
| `ProductClassifierV2.exe` | 12.134.517 | `a78422019f5a9946922578356f6880b291bb0724105eac85b7c05373c478b0b1` |

| Kiểm thử | Kết quả |
|---|---|
| Toàn bộ `pytest tests` (CPU, `runtime/r25-test-env`), mã cuối | PASS 783 / FAIL 0 |
| Prefix với tokenizer, template, processor thật của Qwen3.5 (CPU, trọng số ngẫu nhiên nhỏ) | PASS |
| Giới hạn decoder: 213 ảnh snapshot giống từng byte (Pillow 12.3.0) | PASS |
| Build: mã worker đóng gói trùng `src`, không có tệp cấm, self-check, smoke cửa sổ Desktop (Demo) | PASS |
| Hash `SHA256.json` khớp tính lại; Portable giải nén chạy self-check | PASS |
| Quét Portable zip: không có `.env`, token, `admin.json`, CSV/XLSX/SQLite, dữ liệu nghiên cứu, Pillow; prompt đóng gói đúng SHA256; prefix và giới hạn decoder có trong mã worker đóng gói | PASS |
| Benchmark GPU A/B lượt 1 (mục 4) | Chạy xong; không đạt |
| Benchmark GPU A/B sau khi sửa prefix (mục 4c) | **ĐẠT** |
| Cài mới, cài đè bằng Setup trên máy sạch | **NOT TESTED** (máy build đang cài RC.26 thật) |
| Cập nhật AI, job thật và quay lui trên worker production | **NOT RUN** (cần deploy, chưa duyệt) |
| Prefix trên T4/NF4 và engine tuần tự | **NOT RUN** (chỉ có bằng chứng gián tiếp, mục 7b) |

Chi phí Modal theo billing, cả ba lượt: **$0,467** (mục 4, 4b, 4c), trong trần $0,56 đã duyệt.
