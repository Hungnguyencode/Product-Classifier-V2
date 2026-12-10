# RC.27 (`0.4.0-rc.27`): Policy C và cờ rà soát cho ca khó

**Trạng thái (10/12/2026): ứng viên bàn giao, CHƯA phát hành, release chưa PASS.** Đạt benchmark 160 dòng (mục 4c, 4d), CVE worker đã vá, Cập nhật AI/job/quay lui đạt trên môi trường Modal thử nghiệm (mục 4e), PO đã chốt nhãn Key Fob (mục 4f), đã sửa lỗi Kết nối khi phê duyệt hết hạn (mục 4g), Thiết lập AI gộp một luồng (mục 4h), job production 21 dòng đạt (mục 4i), vòng đời job RC.25/RC.26 được giữ nguyên (mục 4j), đã sửa rủi ro phê duyệt hết hạn khi job Cloud còn chạy (mục 4k), 827/827 test PASS, bộ cài chốt từ `219f256` (mục 8). Còn chặn phát hành: nghiệm thu luồng Thiết lập AI và luồng hết hạn trên bản đóng gói (PO) và **chưa thử cài Setup trên máy sạch** (mục 10). Nền là RC.26 (`v0.4.0-rc.26`), giữ nguyên để quay lui.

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
| Worker image | Pillow 13.0.0, PyMuPDF 1.26.7, requests 2.33.0 (vá CVE, mục 7); chỉ mở media bằng decoder JPEG, PNG, WEBP, GIF, BMP, TIFF, AVIF |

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
- Lỗi còn lại do chính policy/mô hình, RC.27 chỉ gắn cờ chứ không sửa nhãn: một phần teamwear đặt riêng bị FIX và thường không bị gắn cờ. Ranh giới merch vận động viên đã được PO chốt (mục 4f). Sửa nhãn cần đổi prompt và đo lại trên GPU; việc đó cần PO duyệt.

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

## 4d. Benchmark với Pillow 13 (10/12/2026, đã đo): đạt tiêu chí

Như mục 4c nhưng worker image dùng Pillow 13.0.0, PyMuPDF 1.26.7, requests 2.33.0 (commit `3516624`; image xác nhận đúng phiên bản). Đo thêm xác suất token PER/FIX ngay sau prefix và RSS theo thời gian.

| Chỉ số | RC.26 | RC.27 | RC.26 lặp |
|---|---|---|---|
| Thời gian (s) / giây mỗi 20 sản phẩm | 151,9 / 19,0 | **135,0 / 16,9** | 148,6 / 18,6 |
| Độ trễ batch trung vị (s) | 8,8 | 6,5 | 8,6 |
| Token ra mỗi lượt / dài nhất; stop `max_new_tokens` | 53 / 60; 0 | 24 / 28; 0 | 53 / 60; 0 |
| Dòng `QWEN_INVALID_OUTPUT` / FAILED tổng | 1 / 21 | **0 / 20** | 1 / 21 |
| VRAM thiết bị đỉnh (GiB) | 13,9 | 14,1 | 13,9 |
| RSS tiến trình đầu / cuối / đỉnh nhánh (GiB) | 8,2 / 12,9 / 14,4 | 12,5 / 13,9 / 18,0 | 13,4 / 14,7 / 18,1 |
| PER precision / recall | 0,97 / 0,47 | 0,98 / 0,68 | 0,97 / 0,47 |
| FIX precision / recall | 0,58 / 0,98 | 0,70 / 0,98 | 0,58 / 0,98 |
| **Đúng trên cả 140 (FAILED tính là sai)** | **89** | **105** | **89** |

- **Pillow 13 không làm giảm chất lượng:** RC.27 đổi nhãn 1/160 dòng so với lượt Pillow 12.3 (mục 4c), dòng đó nằm trong 13 dòng có pixel đầu vào thay đổi; đúng 105 so với 104. Nhánh RC.26 đổi 4–6 dòng giữa hai container (nhiễu cùng mức giữa các lượt), RC.26 và RC.26 lặp trong cùng container trùng 160/160.
- Hồi quy so với RC.26: 7 dòng (6 Key Fob PER→FIX, 1 FIX); cải thiện 23 dòng.
- **Xác suất token nhãn làm cờ rà soát (chỉ đo, không áp dụng):** trên 130 dòng có nhãn và có trả lời, AUC tách lỗi 0,68. Ngưỡng p < 0,8 bật 41 cờ, bắt 14/25 lỗi (cờ hiện tại: 42 cờ, bắt 3/25). Ngưỡng được chọn trên chính mẫu này, một lượt, nên **chưa phải bằng chứng đáng tin**; `needs_review` giữ nguyên (mục 7b, #4). Key Fob: xác suất FIX 0,62–0,91.
- **RSS:** mức nền cuối nhánh tăng khoảng 0,9 GiB mỗi nhánh 160 dòng (12,9 → 13,9 → 14,7 GiB); đỉnh không tăng giữa nhánh 2 và 3 (18,0 / 18,1 GiB). RC.26 có cùng mẫu hình, nên không phải hồi quy của RC.27.
- **Chi phí:** billing $0,171 cho lượt này (trần $0,25; sổ cận trên $0,249). Container 628 s. Không còn container.

## 4e. Cập nhật AI, job thật và quay lui trên môi trường thử nghiệm (10/12/2026)

Chạy trong Modal environment riêng `rc27-staging` (app `pc-rc27-staging`, Volume, Dict, Secret riêng), production `pc-c05-r03-v1` ở `main` không bị chạm (vẫn bản deploy v20 ngày 05/12/2026). Trọng số mô hình được chép từ Volume production ở chế độ chỉ đọc (CPU, 10,1 GB, 273 s) thay vì tải lại trên GPU. Mỗi bước gọi đúng hàm Desktop của phiên bản tương ứng (từ mã nguồn, không qua bản đóng băng).

| Bước | Mã Desktop | Kết quả |
|---|---|---|
| Dựng worker lần đầu | RC.26 (`v0.4.0-rc.26`) | Deploy v1, worker `4cd1b489…` |
| **Cập nhật AI** | RC.27 | Deploy v2, worker `997bf661…`, bundle `0b9e1d33…` khớp bản đóng gói. Client RC.27 nhận; client RC.26 từ chối `WORKER_VERSION_MISMATCH` (đúng thiết kế) |
| **Job thật** 8 dòng (PER bị bỏ sót, PER khác, FIX, PDF, Key Fob) qua `ProductionBackend` | RC.27 | `COMPLETED` sau 122 s kể cả khởi động lạnh; tải về, kiểm và xuất 5 tệp; nhãn trùng benchmark 8/8 |
| **Quay lui** (Cập nhật AI từ RC.26) | RC.26 | Deploy v3, worker `4cd1b489…`; client RC.26 nhận lại, client RC.27 từ chối |
| Dọn dẹp | | Dừng app, xóa Volume, Secret, Dict và environment `rc27-staging`; không còn container |

Chi phí theo billing: $0,026 (trần $0,10). Giới hạn: không đo tốc độ production; không chạy qua `ProductClassifierV2.exe`; không thử job tạm dừng trước khi cập nhật.

## 4f. Quyết định nghiệp vụ Key Fob (PO, 10/12/2026) và chỉ số tính lại

**Quyết định.** 7 dòng Key Fob trong mẫu 160 dòng (cùng một tiêu đề, hình vận động viên kèm tên và số, mỗi biến thể một tên) là **athlete merchandise bán lại nguyên trạng → FIX**. Nguyên tắc giữ nguyên: FIX là thiết kế bán lại nguyên trạng; PER là thiết kế cá nhân hóa riêng cho khách. **Không** áp cho cả loại sản phẩm: Key Fob có nội dung làm riêng cho khách vẫn là PER. 18 dòng cùng tiêu đề mà thí nghiệm C trả PER (trong 265 dòng; 247 FIX) **không** bị ép nhãn; kết quả thực nghiệm gốc không sửa.

**Không hardcode (đã kiểm mã nguồn).** Nhãn production là `classification` mà Qwen sinh ra sau prefix, được `policy_v2.parse_assessment` kiểm schema. `classifier_v2` chỉ chọn giữa các ứng viên của chính mô hình (ưu tiên PER khi nhiều artwork). `hard_case` chỉ bật `needs_review` và hạ trần confidence, không đổi nhãn. Không có quy tắc nào theo `product_type`, `title`, `provider`, `row_index` hay URL. Prompt cũng ghi "Do not use product type or prior predicted labels as decision rules". Mã, policy C và bộ cài **không đổi** vì quyết định này.

**Nhãn tham chiếu.** Tệp nhãn gốc của mẫu giữ nguyên. Bản mới nằm cạnh nó, ngoài repo (dữ liệu khách), có cột `previous_label` và `decision` cho 7 dòng đổi PER → FIX. Mẫu sau quyết định: 73 PER, 67 FIX.

| Trên 140 dòng có nhãn (FAILED tính là sai) | RC.26 | RC.27 | RC.26 lặp |
|---|---|---|---|
| Đúng, nhãn **gốc**, lượt Pillow 12.3 (mục 4c) | 91 | 104 | 93 |
| Đúng, nhãn **gốc**, lượt Pillow 13 (mục 4d) | 89 | 105 | 89 |
| **Đúng, nhãn sau quyết định PO**, lượt Pillow 12.3 | 84 | **111** | 86 |
| **Đúng, nhãn sau quyết định PO**, lượt Pillow 13 | 84 | **112 (80,0%)** | 84 |
| PER precision / recall, Pillow 13, nhãn PO | 0,81 / 0,43 | **0,98 / 0,75** | 0,81 / 0,43 |
| FIX precision / recall, Pillow 13, nhãn PO | 0,59 / 0,89 | **0,78 / 0,98** | 0,59 / 0,89 |

- Hồi quy RC.27 so với RC.26 theo nhãn PO: **1 dòng** (Body Pillow FIX→PER, có cờ); cải thiện 29 dòng (trước: 7 hồi quy, 23 cải thiện).
- `needs_review` theo nhãn PO (Pillow 13): 42 cờ trên 130 dòng có trả lời, bắt **3/18** lỗi, 39 cờ báo nhầm. Xác suất token nhãn: AUC 0,64. Giữ nguyên cờ hiện tại.
- Số benchmark ban đầu (mục 4c, 4d) giữ nguyên làm hồ sơ; các con số "nhãn PO" là tính lại trên cùng output, **không** chạy lại GPU.

## 4g. Sửa lỗi Kết nối khi phê duyệt hết hạn (nghiệm thu thực tế, 10/12/2026)

**Triệu chứng.** Trên bản RC.27 đã cài, chọn hồ sơ `personal-rc5` và bấm Kết nối: nút chuyển sang Đang xử lý rồi quay lại, không kết nối và không có thông báo.

**Nguyên nhân gốc.** Phê duyệt dùng AI của hồ sơ (cấp qua Thiết lập AI, hiệu lực 7 ngày) đã hết hạn lúc 10/12/2026 00:49 giờ Việt Nam. Token Modal vẫn hợp lệ. Mã giao diện xử lý sai trường hợp này (mã giống hệt RC.26, không phải hồi quy):
1. backend trả lỗi chung `APPROVAL_REQUIRED` thay vì `APPROVAL_EXPIRED`;
2. lần kiểm tra workspace tự động sau đó xóa banner lỗi sau khoảng 1 giây;
3. panel vẫn ghi "Đã có hạ tầng AI · Nhấn Kết nối để sử dụng", danh sách ghi "Sẵn sàng";
4. `approval_ready` không tính hạn, nên nút **Thiết lập AI** (để gia hạn) bị ẩn trừ khi đã nhập một tệp.
Ngoài ra, lỗi mạng khi tra workspace bị báo thành "xác thực thất bại", hoặc thoát ra như lỗi thô.

**Đã sửa** (commit `1996b4d`, chỉ mã Desktop; fingerprint worker giữ nguyên `997bf661…` / bundle `0b9e1d33…`):
- Kết nối hồ sơ hết hạn trả `APPROVAL_EXPIRED`; hồ sơ chưa từng được duyệt vẫn là `APPROVAL_REQUIRED`. Hồ sơ hết hạn không bao giờ được dùng để kết nối hay thăm dò.
- `approval_ready` của bước kiểm tra = đã duyệt **và** còn hạn. Danh sách hồ sơ ghi "Hết hạn phê duyệt" kèm thời điểm hết hạn.
- Lỗi ở lệnh Modal đầu tiên được tách: `AUTHENTICATION_FAILED` (token bị từ chối) và `NETWORK_UNAVAILABLE` (mạng, proxy, Modal gián đoạn). Lỗi không nhận diện được vẫn là `AUTHENTICATION_FAILED`, không nới lỏng.
- Banner lỗi được giữ khi app tự tải panel thiết lập. Panel ghi "Phê duyệt AI đã hết hạn · Owner/Manager nhấn Thiết lập AI để gia hạn 7 ngày" và hiện nút **Thiết lập AI** mà không cần nhập tệp.
- Thông báo tiếng Việt nêu nguyên nhân và cách xử lý cho hết hạn, chưa duyệt, token bị từ chối, lỗi mạng và worker khác phiên bản.
- **Bảo mật không đổi:** gia hạn vẫn cần Owner/Manager tick xác nhận, kiểm vai trò trên Modal, ghi audit, hiệu lực 7 ngày. Gia hạn không kèm tệp thì phạm vi nguồn ảnh trở về "chờ xác nhận": khi chạy, ứng dụng yêu cầu Ngắt kết nối và xác nhận nguồn qua Thiết lập AI với tệp (cơ chế sẵn có). Nhập tệp trước khi gia hạn thì hai việc làm trong một bước. Nếu worker trên Modal là bản cũ, Thiết lập AI cũng cập nhật worker (không tải lại model).
- **Dữ liệu:** không đụng credentials, hồ sơ, 46 phiên lịch sử, checkpoint (đã kiểm trên máy nghiệm thu, chỉ đọc).
- **Test:** 8 test backend mới (hết hạn, còn hạn, chưa duyệt, worker cũ, lỗi mạng, token bị từ chối, phân loại lỗi SDK, `approval_ready` theo hạn) và 2 test UI mới. Trên mã cũ, 7/8 test backend và cả 2 test UI đều fail. Các bộ test UI Node nay chạy trong `pytest`.

## 4h. Thiết lập AI gộp một luồng (10/12/2026)

**Vấn đề (nghiệm thu thực tế).** Sau khi gia hạn mà không kèm tệp, phạm vi nguồn ảnh trở về "chờ xác nhận". Bấm chạy thì app báo "Hãy ngắt kết nối trước khi đổi phạm vi". Người dùng phải Ngắt kết nối → Thiết lập AI → Kết nối → chạy lại. Log máy nghiệm thu ghi đúng hai lần xác nhận cách nhau 9 phút (23:11 và 23:20) trước job 600–620.

**Đã sửa** (commit `febc667`, chỉ mã Desktop; fingerprint worker giữ nguyên `997bf661…` / bundle `0b9e1d33…`):
- Bấm chạy mà tệp có nguồn ảnh HTTPS chưa xác nhận: app mở ngay hộp **Xác nhận nguồn ảnh** (liệt kê các host). Owner/Manager tick xác nhận; app tạm nhả kết nối, xác nhận, tự Kết nối lại qua bước kiểm tra thường lệ, rồi đưa về màn hình chạy. App **không tự chạy job**, người dùng bấm chạy lại.
- Khi đang kết nối và đã nhập tệp có nguồn mới, panel hiện sẵn nút **Xác nhận nguồn ảnh**.
- Backend: Thiết lập AI trên chính hồ sơ đang kết nối không còn trả `PROFILE_IN_USE`. Kết nối chỉ được nhả **sau khi** yêu cầu được chấp nhận (đã tick, đúng workspace, đúng app, không job chạy hoặc tạm dừng). Bị từ chối thì kết nối giữ nguyên. Thiết lập thất bại thì app thử Kết nối lại; lỗi thiết lập vẫn hiện trong panel.
- **Không đổi:** kiểm vai trò Owner/Manager trên Modal, audit, hạn 7 ngày, phạm vi host (backend vẫn chặn `MEDIA_SCOPE_REQUIRED`), Cập nhật AI vẫn cần ngắt kết nối. Worker chỉ deploy lại khi fingerprint không khớp (đã có test). Hồ sơ duyệt ngoài Thiết lập AI không bị hỏi nguồn ảnh.
- **Test:** 9 test backend (nhả và kết nối lại, thiết lập thất bại, 4 trường hợp bị từ chối giữ kết nối, job đang chạy, hồ sơ khác giữ kết nối, cờ `guided`) và 1 test UI (xác nhận tại chỗ, không gọi Ngắt kết nối, kết nối lại đúng một lần, không tự chạy job). 5/9 test backend và test UI fail trên mã `1996b4d`.
- **Giới hạn còn lại:** hồ sơ gia hạn không kèm tệp, chạy một tệp hoàn toàn không có URL HTTPS, vẫn bị chặn (có từ trước, sản phẩm thật luôn có URL ảnh).

## 4i. Job production 600–620: RC.26 so với RC.27 (10/12/2026, chỉ đọc log)

Hai job cùng tệp (`input_sha256` `c5c3b933…`, 21 dòng), cùng app `pc-c05-r03-v1`, cùng profile `l4-v19` (`deploy_config` `06498cf1…`), 1 GPU, engine `fast-v2-1`, Qwen bf16, `max_new_tokens` 220, batch 12, cùng revision 4 model, CUDA 13.0, torch 2.11.0. Khác: policy, JSON prefix, Pillow 12.3→13.0, PyMuPDF 1.26.5→1.26.7, requests 2.32.5→2.33.0.

| Chỉ số (worker summary và checkpoint) | RC.26 (05/12) | RC.27 (10/12) | Chênh |
|---|---|---|---|
| Setup / khởi tạo model (s) | 20,6 | 27,8 | +7,2 |
| Xử lý 21 dòng = elapsed − setup (s) | 20,6 | 23,6 | +3,0 |
| Elapsed worker (s) | 41,2 | 51,4 | +10,2 |
| Wall container (s) | 46,9 | 58,3 | +11,4 |
| Tải media, cộng dồn theo dòng (s) / dòng chậm nhất | 34,1 / 4,0 | 66,8 / 6,8 | ×2 |
| Đặc trưng OCR/CLIP/mặt, cộng dồn (s) | 21,8 | 18,4 | −3,4 |
| Qwen theo dòng, trung vị / max (s, gồm chờ batch) | 18,3 / 20,6 | 20,5 / 23,2 | +2,2 |
| Recovery | 0 | 0 | |
| FIX / PER / FAILED | 19 / 0 / 2 | 21 / 0 / 0 | |

**Vì sao chậm hơn 10,2 s.** 70% là setup (+7,2 s). Mã nạp model không đổi giữa RC.26 và RC.27. Job RC.27 chạy khoảng 10 phút sau khi worker RC.27 được deploy (container đầu tiên trên image mới); job RC.26 chạy trên image đã dùng nhiều ngày. Log không ghi thời gian từng bước setup, nên đây là **giải thích khả dĩ, chưa chứng minh**. Phần xử lý +3,0 s: thời gian tải media cộng dồn tăng gấp đôi, chậm hơn ở 19/21 dòng (cùng URL; khả năng do mạng/CDN tại thời điểm chạy), và Qwen theo dòng +2,2 s. Prompt policy C dài hơn khoảng 24% token vào, còn prefix rút token ra từ 53 xuống 24; trên benchmark media cố định, RC.27 **nhanh hơn** 11–12% (mục 4c, 4d). **Không có bằng chứng hồi quy hiệu suất**: mỗi bản chỉ một lần chạy, khác thời điểm, khác trạng thái container. Muốn kết luận cần 2–3 lượt liền nhau trên container ấm (tốn GPU, chưa làm).

**Vì sao 2 dòng FAILED cũ nay thành công.** Dòng 1 và 11 trong RC.26 báo `QWEN_INVALID_OUTPUT` + `NO_VALID_INFERENCE`: Qwen bf16 viết lời dẫn trước JSON nên bị loại. Đây đúng là lỗi JSON prefix RC.27 sửa (mục 4b, 5). Trong RC.27 hai dòng ra FIX từ thumbnail. Ảnh design của cùng 10 dòng (1, 2, 3, 5, 11, 13, 14, 15, 17, 20) tải lỗi (`MEDIA_ERROR`) ở **cả hai** bản; app dùng thumbnail, `needs_review` bật cho cả 10 dòng ở cả hai bản. Lỗi media nằm ở nguồn ảnh, không do phiên bản. Không có nhãn chuẩn cho dòng 600–620, nên chưa biết FIX của dòng 1 và 11 có đúng không.

## 4j. Vòng đời job RC.25/RC.26 trong RC.27 (11/12/2026, đối chiếu mã và test local/mock)

**Mã:** `desktop.py`, `local_ui.py`, `modal_background.py`, `engine_v2.py` giống hệt RC.26. Khác biệt duy nhất ở `ui_backend.py` nằm trong luồng Kết nối và Thiết lập AI (mục 4g, 4h). Thay đổi worker: phiên bản gói, prefix, decoder, ghi nhận worker RC.26 là bản cũ. Không có thay đổi nào chạm tới vòng đời job.

| Tính năng | Kết quả | Bằng chứng |
|---|---|---|
| Đóng cửa sổ hoặc tắt máy không hủy job đã gửi | Giữ nguyên | Đóng cửa sổ chỉ dừng tiến trình local: log `UI stopped; remote attempts, if any, were not cancelled` (máy nghiệm thu, 11/12 00:04). Job chạy trên Modal bằng `spawn`, không phụ thuộc app. Có phiên Cloud đang chạy thì app hỏi trước khi thoát. Test `test_rc25_desktop_edition` |
| Backend local sau khi đóng cửa sổ | **Không chạy tiếp**: tiến trình thoát. Chỉ Cloud worker trên Modal chạy tiếp, tới khi xong, Tạm dừng, hết giới hạn thời gian hoặc hết hạn phê duyệt | `stop_backend`, mã thoát của tiến trình |
| Mở lại: tự kết nối, chọn đúng tài khoản, theo dõi tiếp job | Giữ nguyên | `restore_connection` (hồ sơ cuối cùng, hoặc hồ sơ của job đang chạy), rồi `recover_modal_coordination`. **Test mới** `test_rc27_lifecycle.py` (4 test) và `test_auto_resume` |
| Job xong lúc app đóng được đồng bộ khi mở lại | Giữ nguyên | `test_reconnect_recovers_existing_attempt…`, `test_modal_lost_response_restart_resume…`, `test_a04_restart_recovery…` |
| Tạm dừng/tiếp tục, checkpoint, recovery | Giữ nguyên | `test_modal_background` (9), `test_recovery_background`, `test_recovery_ledger`, `test_checkpoint_engine`, `test_interrupted_job_deadlock`, `test_large_media_recovery` |
| Không hỏi lại token hay Thiết lập AI khi phê duyệt và host scope còn hợp lệ | Giữ nguyên | Khởi động lại chỉ dùng tệp chứng thực cục bộ, không tạo audit (**test mới**) |
| Xác nhận nguồn ảnh không ảnh hưởng job, checkpoint, kết nối | Đạt | Có job chạy: `JOB_ACTIVE_OR_UNKNOWN`. Có job tạm dừng: `RESUMABLE_JOB_SCOPE_LOCKED`. Cả hai giữ kết nối và checkpoint (**test mới**). Bị từ chối thì giữ kết nối (mục 4h) |

**Rủi ro có từ trước (RC.26 y hệt) — ĐÃ SỬA ở mục 4k theo duyệt của PO:** nếu phê duyệt 7 ngày hết hạn khi job còn chạy, Cloud worker tự dừng (`AUTHORIZATION_ENDED`, checkpoint giữ nguyên). Khi đó:
- app mở lại không tự kết nối hồ sơ hết hạn, và Kết nối thủ công bị từ chối (`APPROVAL_EXPIRED`);
- gia hạn bị chặn vì job local vẫn ở trạng thái chạy (`JOB_ACTIVE_OR_UNKNOWN`);
- kết quả đã lưu trên Modal chưa tải về được cho tới khi có bản sửa.

Đã tái hiện bằng mock trên cả RC.26 và RC.27; chưa thử trên Cloud thật. **Cách tránh:** trước job dài, xem "Hạn phê duyệt" trong Cài đặt & Kết nối; còn dưới 1 ngày thì Thiết lập AI để gia hạn trước. Từ RC.27, việc này làm được ngay khi đang kết nối. **Bản sửa đề xuất** (cần PO duyệt): cho kết nối chỉ-theo-dõi với hồ sơ hết hạn khi có job trên đúng binding, như chế độ `reconcile_only` hiện có cho worker cũ.

**Test phụ thuộc thứ tự (có từ trước) — ĐÃ SỬA (`d388291`):** `test_lost_ack_background…` fail nếu chạy ngay sau `test_rc25_desktop_edition`, vì `desktop.main()` ghi biến môi trường deploy (`PC_ENGINE`, `PC_FAST_*`, `PC_RECOVERY_POLICY`) vào tiến trình test. RC.26 cũng vậy. Sửa trong test: chạy `main()` trên bản sao môi trường. Không đổi mã sản phẩm.

## 4k. Phê duyệt hết hạn khi job Cloud còn chạy (11/12/2026, bản sửa ổn định cuối, PO duyệt)

**Nguyên nhân (mục 4j):** có 3 chỗ chặn cùng lúc.
- Khởi động lại bỏ qua hồ sơ hết hạn.
- `connect()` từ chối mọi hồ sơ hết hạn (`APPROVAL_EXPIRED`).
- Thiết lập AI bị chặn khi job còn chạy (`JOB_ACTIVE_OR_UNKNOWN`), và sau khi job dừng thì bị chặn tiếp vì có phiên tạm dừng (`RESUMABLE_JOB_SCOPE_LOCKED`).

Gia hạn kiểu cũ còn tạo mã phê duyệt mới, nên đổi `scope_sha256`. Job cũ ghi binding với hash cũ, và cả Desktop lẫn worker trên Modal đều từ chối tiếp tục khi binding khác. Kết quả: job không đồng bộ được và cũng không tiếp tục được.

**Sửa (`219f256`, chỉ mã Desktop; worker giữ nguyên `997bf661…`, bundle `0b9e1d33…`):**

| Yêu cầu | Cách làm |
|---|---|
| Kết nối giới hạn để theo dõi và đồng bộ | `connect(reconcile_only=True, observe_expired=True)`. Vẫn kiểm token, workspace, deployment, volume, dict và function id. Chỉ bỏ lệnh kiểm scope từ xa (lệnh này luôn trả False khi đã hết hạn). Engine chỉ mở kiểu kết nối này khi có job đang chạy, và binding phải **trùng khớp** binding job đã ghi. Khởi động lại tự chọn đúng hồ sơ của job đó. Phiên thường hết hạn trong lúc mở app được thay bằng kết nối giới hạn khi bấm Kết nối |
| Không gửi job mới, không tiếp tục, không mở rộng host | Transport `reconcile_only` từ chối `submit_attempt`. Bắt đầu và Tiếp tục bị chặn với thông báo `APPROVAL_EXPIRED_OBSERVE_ONLY`. Thiết lập AI với nguồn ảnh khác, Cập nhật AI, hoặc khi job còn chạy đều bị từ chối |
| Owner/Manager gia hạn an toàn, giữ checkpoint, không tạo job trùng | Khi có phiên tạm dừng, Thiết lập AI **giữ nguyên scope**: cùng mã phê duyệt, cùng nguồn ảnh, cùng deployment. Chỉ lùi hạn thêm 7 ngày, và ghi audit mới (`renews` = mã cũ, có role). Vì binding không đổi, Tiếp tục chạy chính job đó từ checkpoint (attempt kế tiếp, không job mới). Mọi tình huống cần deploy, đổi worker, thiếu storage hoặc model cache, hay phê duyệt ngoài Thiết lập AI đều bị từ chối **trước khi ghi audit** |
| Hạn mới áp cho attempt tiếp theo | Tiếp tục ghi `modal_authorization_expires_at` theo kết nối vừa xác minh (hạn mới). Trước bản sửa, giá trị này cố định từ lần gửi đầu, nên attempt tiếp theo sẽ dừng ngay |
| Không tự gia hạn, giữ 7 ngày | Không có đường nào tự gia hạn. Kết nối giới hạn không ghi hồ sơ hay audit (có test) |

Giao diện:
- Huy hiệu hiển thị "Modal · Chỉ theo dõi", kèm thông báo giải thích.
- Hộp thoại gia hạn liệt kê phiên tạm dừng và nguồn ảnh được giữ.
- Thông báo `JOB_ACTIVE_OR_UNKNOWN` và `RESUMABLE_JOB_SCOPE_LOCKED` nói rõ bước tiếp theo.

**Test mới (18):**
- `tests/ui/test_expired_job_recovery.py` (14): `connect()` thật với SDK giả, khởi động lại, Kết nối, chặn Bắt đầu/Tiếp tục, gia hạn giữ scope, chính sách tự động, từ chối trước audit.
- `tests/parity/test_renewed_scope_resume.py` (4): worker local dừng ở `AUTHORIZATION_ENDED`, gia hạn rồi chạy tiếp cùng job tới `COMPLETED`, giữ nguyên các dòng đã xong, đúng 2 attempt; binding khác thì bị từ chối; không gia hạn thì dừng lại ngay.
- 1 test UI Node.

**Giới hạn:**
- Chưa thử trên Modal thật, vì cần chờ 7 ngày hết hạn hoặc sửa hạn trên môi trường thử nghiệm, có chi phí GPU và cần PO duyệt.
- Nếu gia hạn giữ scope thất bại ở bước xác minh worker cuối (worker trên Modal không thuộc bản phát hành nào của Desktop), secret trên Modal đã được lùi hạn nhưng hồ sơ local chưa lưu. Khi đó app vẫn coi là hết hạn và chặn mọi thao tác; thử lại an toàn.
- Gia hạn khi có nhiều phiên tạm dừng với nguồn ảnh khác nhau vẫn bị chặn: cần Tiếp tục hoặc Bỏ bớt phiên trước.

## 5. Đã sửa
Nguyên nhân (mục 4b): trên BF16, mô hình viết văn xuôi trước JSON.

Prefix chỉ áp dụng cho prompt đóng gói. Prompt thử nghiệm hoặc Final QA chạy không ép; thử nghiệm policy trên BF16 sẽ gặp lại lỗi văn xuôi nếu không thêm prefix tương ứng. Cách sửa: nối `{"classification":"` vào cuối prompt đã mã hóa, rồi ghép lại đầu câu trả lời trước khi phân tích. Đã kiểm bằng tokenizer, template và processor thật: prefix gồm 3 token trọn vẹn, token kế tiếp là `PER` hoặc `FIX`, và đầu vào giống hệt khi mã hóa prompt kèm prefix (cả batch pad trái).

## 6. Cập nhật và quay lui
- Cài đè RC.26, rồi bấm **Cập nhật AI**. Desktop RC.27 từ chối worker RC.26 (và ngược lại) cho tới khi Cập nhật AI, nên không thể âm thầm chạy policy cũ. Đã kiểm cả hai chiều trên môi trường thử nghiệm (mục 4e).
- **Trước khi Cập nhật AI:** hoàn tất hoặc bỏ job RC.26 đang tạm dừng; chúng không tiếp tục được trên worker RC.27.
- Quay lui: cài lại bộ cài RC.26 rồi Cập nhật AI khi không có job đang chạy hoặc tạm dừng.

## 7. Rủi ro còn tồn tại
**Phải xử lý trước khi phát hành:**
- Chưa thử cài mới và cài đè bằng Setup trên máy sạch (không có máy hoặc sandbox cách ly; máy build đang dùng RC.26 thật).

**Đã sửa:** phê duyệt hết hạn khi job còn chạy (mục 4k). Còn lại: luồng này chưa thử trên Modal thật; vẫn nên gia hạn trước job dài.

**Lỗ hổng đã công bố trong worker image** (pip-audit, 10/12/2026, sau khi nâng):

| Gói | Trạng thái | Ghi chú |
|---|---|---|
| Pillow 13.0.0 (trước: 12.3.0, 42 mã) | **Đã vá**, pip-audit sạch | Đo A/B nhãn trên GPU, mục 4d |
| PyMuPDF 1.26.7 (trước: 1.26.5, 1 mã) | **Đã vá** | Pixel render PDF giống hệt bản cũ trên snapshot |
| requests 2.33.0 (trước: 2.32.5, 1 mã) | **Đã vá** | |
| accelerate 1.12.0 (1 mã) | Còn, mức thấp | Chưa có bản vá; trọng số ghim revision và kiểm SHA |
| torch 2.11.0 (1 mã) | Còn, mức thấp | Lỗi ở `torch.jit.script`, không dùng; bản vá 2.13.0 cần đợt nâng nền tảng (CUDA, FLA) |

- Desktop RC.27 không đóng gói Pillow. Môi trường build đã nâng `pillow 13.0.0`; pip-audit không báo lỗi ở gói build nào.
- `needs_review` gần như không tách được lỗi (mục 4c, 4d).
- Tỷ lệ dòng bị cờ do quy tắc 4 chưa đo.
- Bộ cài chưa ký số.

## 7b. Audit trước phát hành (10/12/2026)

| # | Phát hiện | Trạng thái | Bằng chứng / lý do |
|---|---|---|---|
| 1a | P0: `Image.open` mở media của khách bằng mọi decoder Pillow (`media.py`, `production_recovery.py`) | **FIXED** | Chỉ cho phép JPEG, PNG, WEBP, GIF, BMP, TIFF, AVIF. Dữ liệu chỉ có JPEG, PNG, PDF (snapshot 223 media; đuôi URL của 11.965 dòng thí nghiệm C). Rủi ro: media ở định dạng khác thành FAILED thay vì được phân loại |
| 1b | P0: CVE trong các decoder được phép (Pillow 12.3.0), PyMuPDF, requests | **FIXED + VERIFIED** | Nâng Pillow 13.0.0, PyMuPDF 1.26.7, requests 2.33.0 (`930f85c`); pip-audit chỉ còn accelerate và torch (mức thấp, mục 7). A/B trên GPU (mục 4d): RC.27 đổi 1/160 nhãn, đúng 105 so với 104, 0 output không hợp lệ, 16,9 s/20 |
| 2 | P0: bộ cài RC.27 build trước bản sửa prefix | **FIXED** | Build lại từ commit cuối (mục 8) |
| 3 | P0: cài mới, cài đè, Cập nhật AI, quay lui chưa kiểm chứng | **VERIFIED** (Cập nhật AI, job, quay lui) + **DEFERRED** (cài trên máy sạch) | Mục 4e: Modal environment riêng, production không bị chạm. Chưa thử Setup cài mới/cài đè: không có máy hoặc Windows Sandbox cách ly; bộ cài ghi đè khóa HKCU và shortcut của RC.26 đang dùng. Đã kiểm: self-check, smoke cửa sổ Desktop, quét gói |
| 4 | P1: `needs_review` gắn cờ sai chỗ | **DEFERRED** + **PO_DECISION** | Đã đo xác suất token nhãn (mục 4d): AUC 0,68; ngưỡng tốt nhất chọn trên cùng mẫu, một lượt, nên chưa đủ tin để thay quy tắc. Giữ nguyên. Áp dụng cần: tập có nhãn độc lập để chốt ngưỡng, và đưa xác suất vào runtime production |
| 5 | P1: 7 dòng Key Fob (một tiêu đề) PER→FIX | **PO_DECISION → đã chốt FIX** | PO quyết định 10/12/2026 (mục 4f): athlete merchandise bán lại nguyên trạng là FIX; mô hình đã trả đúng. Chỉ cập nhật nhãn tham chiếu QA (giữ nhãn cũ để truy vết); không sửa mã, prompt, nhãn production hay kết quả thực nghiệm. Contact sheet và bảng quyết định nằm trong thư mục nghiên cứu ngoài repo |
| 6 | P1: 17,4 s/20 là số benchmark, không phải production | **FIXED** (tài liệu) | Ghi rõ ở mục 4c. Tốc độ production RC.27 vẫn chưa đo |
| 7 | P2: prefix không nằm trong `engine_signature` | **DEFERRED** | Lợi ích thấp: hash bundle worker đã chặn trộn phiên bản (kiểm ở mục 4e) |
| 8 | P2: prompt thử nghiệm không được ép prefix | **FIXED** (tài liệu) | Hành vi chủ ý, ghi ở mục 5 |
| 9 | P2: RSS đỉnh tăng dần qua các nhánh trong một container | **VERIFIED** (không phải hồi quy) | Mục 4d: RC.26 cùng mẫu hình; đỉnh dừng ở khoảng 18 GiB. Nguyên nhân (cache hay phân mảnh) chưa tách, không chặn phát hành |

## 8. Bản đóng gói và kiểm thử

Build từ commit `219f25664ba4940f64f4b629c75fad6e80e0a1bd` (`source_dirty=false`, `signed=false`), thư mục `runtime/r04-dist/0.4.0-rc.27/` (ngoài Git). Các commit sau đó chỉ sửa tài liệu. Chứa bản sửa prefix (mục 5), giới hạn decoder, worker Pillow 13.0.0 / PyMuPDF 1.26.7 / requests 2.33.0 (mục 7b), bản sửa Kết nối (mục 4g), Thiết lập AI một luồng (mục 4h) và bản sửa phê duyệt hết hạn khi job chạy (mục 4k). Các bộ cài cũ, **không dùng**: `0.4.0-rc.27-stale-febc667/` (trước bản sửa 4k), `-stale-1996b4d/`, `-stale-73b08dc/`, `-stale-bfdf044/`, `-stale-7d5efa7/`.

| Tệp | Byte | SHA256 |
|---|---|---|
| `ProductClassifierV2-0.4.0-rc.27-x64-Setup.exe` | 21.841.944 | `4020e3edf1a878020f91a249bcf31a1c15305758b4a5e59ea5e3a3078bb0a70a` |
| `ProductClassifierV2-0.4.0-rc.27-x64-Portable.zip` | 25.949.687 | `8cf8fc4ad36ec915e48c0c0e9b467bd091e671031486bc8f83bd003307c5d71d` |
| `ProductClassifierV2.exe` | 12.138.969 | `2a2a6d95a3523364d4372dbb7cab2f239ed2ee2cc53b1a0f1ac05f131c06fe6c` |

| Kiểm thử | Kết quả |
|---|---|
| Toàn bộ `pytest tests` (CPU, `runtime/r25-test-env`), mã `219f256` | **PASS 827 / FAIL 0** (11/12/2026, app đã đóng; gồm 4 test `desktop.main`, 5 test vòng đời (mục 4j), 18 test mới cho mục 4k). Cặp test từng phụ thuộc thứ tự chạy (`test_rc25_desktop_edition` + `test_modal_background`): PASS 23/23 |
| Test UI Node (`final_ui_cloud_connection.cjs`, `r03_browser_races.cjs`) | **PASS 18 / FAIL 0** |
| Hash worker và bundle sau bản sửa 4k | Không đổi: `997bf661…`, `0b9e1d33…` (không cần Cập nhật AI) |
| Test backend và UI cho lỗi Kết nối (mục 4g) và Thiết lập AI một luồng (mục 4h) | PASS; fail trên mã cũ |
| Prefix với tokenizer, template, processor thật của Qwen3.5 (CPU, trọng số ngẫu nhiên nhỏ) | PASS |
| Giới hạn decoder: định dạng được phép giải mã như cũ, định dạng cũ bị từ chối (test) | PASS |
| pip-audit worker image | Pillow, PyMuPDF, requests sạch; còn accelerate, torch (mức thấp, mục 7) |
| pip-audit môi trường build Desktop (Pillow 13.0.0) | Không có lỗ hổng |
| Build: không có tệp cấm, self-check | PASS |
| Smoke cửa sổ Desktop của bản build `219f256` (Portable giải nén, data-dir riêng): Edge WebView2, UI sẵn sàng 2,2 s, nhập 2 dòng, Demo `COMPLETED`, 5 tệp xuất, tải tệp HTTP 200 | **PASS** |
| Hash `SHA256.json` khớp tính lại; Portable giải nén chạy self-check | PASS |
| Quét Portable: không có `.env`, `admin.json`, hồ sơ/chứng thực Modal, CSV/XLSX/SQLite, Pillow; 50 tệp mã đóng gói trùng commit build `219f256` (bỏ qua CR) | PASS |
| Benchmark GPU A/B lượt 1 (mục 4) | Chạy xong; không đạt |
| Benchmark GPU A/B sau khi sửa prefix (mục 4c) và với Pillow 13 (mục 4d) | **ĐẠT** (bản sửa Kết nối không đổi mã worker) |
| Cập nhật AI, job thật và quay lui trên Modal environment thử nghiệm (mục 4e) | **PASS** (chạy từ mã nguồn, không qua exe) |
| Kết nối, gia hạn, Cập nhật AI trên bản `1996b4d` (PO) | **PASS**: job production 600–620, 21 FIX, 0 FAILED (mục 4i) |
| Thiết lập AI một luồng và luồng hết hạn (mục 4k) trên bản `219f256` | **CHƯA CHẠY** (nghiệm thu của PO) |
| Phê duyệt hết hạn khi job chạy trên Modal thật | **NOT TESTED** (cần môi trường thử nghiệm, chi phí GPU, PO duyệt) |
| Cài mới, cài đè bằng Setup trên máy sạch | **NOT TESTED** (không có máy hoặc sandbox cách ly) |
| Prefix trên T4/NF4 và engine tuần tự | **NOT RUN** |

Chi phí Modal theo billing, cộng dồn: **$0,663** (benchmark và chẩn đoán $0,637; môi trường thử nghiệm $0,026), trong trần $0,82 đã duyệt.

## 9. Vận hành: cài đặt, Cập nhật AI, chạy job, quay lui

Hướng dẫn người dùng: [docs/HUONG_DAN_SU_DUNG_RC27_VI.md](docs/HUONG_DAN_SU_DUNG_RC27_VI.md). Tóm tắt:
1. **Trước khi cài:** hoàn tất hoặc bỏ các job RC.26 đang chạy hay tạm dừng (không tiếp tục được trên worker RC.27). Đối chiếu SHA256 với `SHA256.json`.
2. **Cài:** chạy `Setup.exe` (cài cho người dùng hiện tại, không cần admin) hoặc giải nén Portable. Cài đè giữ dữ liệu ở `%LOCALAPPDATA%\ProductClassifierV2`.
3. **Cập nhật AI:** Cài đặt & Kết nối → **Cập nhật AI**. Chưa cập nhật thì Desktop RC.27 từ chối worker RC.26 và không tạo phiên mới.
   - Nếu hồ sơ ghi **Hết hạn phê duyệt**: Owner/Manager bấm **Thiết lập AI**, tick xác nhận để gia hạn 7 ngày. Không cần nhập tệp. Nếu worker còn là bản cũ, bước này cũng cập nhật worker.
   - Nếu tệp chạy có nguồn ảnh mới: bấm chạy, app mở hộp **Xác nhận nguồn ảnh**; Owner/Manager tick, app tự kết nối lại, rồi bấm chạy lại.
4. **Chạy job, Tạm dừng/Tiếp tục, Recovery, xuất 5 tệp:** không đổi so với RC.26.
5. **Quay lui:** cài lại Setup RC.26 (GitHub Releases `v0.4.0-rc.26`), rồi Cập nhật AI khi không còn job đang chạy hoặc tạm dừng. Đã kiểm ở mục 4e.

## 10. Benchmark khác production; cấu hình chưa kiểm chứng

- 16,9 s/20 sản phẩm là **benchmark** (media đóng băng, không có mạng, 4 luồng giải mã). Production RC.26 đo khoảng 23 s/20 sản phẩm (115 s/100 dòng). Tốc độ production của RC.27 **chưa đo**. Chi phí RC.27 trên production chưa đo; ước tính theo benchmark không thấp hơn RC.26.
- Chất lượng đo trên **mẫu 160 dòng chọn có chủ đích**, không suy ra precision/recall cho toàn bộ dữ liệu.
- **Chưa kiểm chứng:**
  - cài mới và cài đè bằng Setup trên máy sạch;
  - Cập nhật AI chạy qua `ProductClassifierV2.exe` (mục 4e chạy từ mã nguồn);
  - prefix với profile T4/NF4 (`t4-v13`), `l4-v18` và engine tuần tự;
  - job tạm dừng xuyên qua lần Cập nhật AI;
  - ký số; mở `Combined.xlsx` bằng Excel.

## 11. Chi phí Modal của RC.27

| Lượt | Billing |
|---|---|
| Benchmark lượt 1 + bài thử guard (mục 4) | $0,225 |
| Chẩn đoán (mục 4b) | $0,082 |
| Benchmark sau sửa (mục 4c) | $0,159 |
| Benchmark Pillow 13 (mục 4d) | $0,171 |
| Môi trường thử nghiệm: chép trọng số, Cập nhật AI, job, quay lui (mục 4e) | $0,026 |
| **Tổng nghiên cứu và nghiệm thu RC.27** | **$0,663** (trần đã duyệt $0,82) |

Thí nghiệm C trên 11.965 sản phẩm chạy ngoài Modal (notebook GPU riêng), không nằm trong số này.

## 12. Checklist máy sạch (bắt buộc trước khi release PASS)

Máy Windows 10/11 x64 hoặc VM/Windows Sandbox **chưa từng cài** Product Classifier, Python hay biến `PC_*`. Không làm trên máy đang dùng RC.26 thật.

| # | Bước | Kỳ vọng |
|---|---|---|
| 1 | `Get-FileHash` Setup, Portable; so với `SHA256.json` | Khớp |
| 2 | Chạy Setup (không quyền admin) | Cài vào `%LOCALAPPDATA%\Programs\ProductClassifierV2`; có shortcut Desktop và Start Menu; SmartScreen có thể cảnh báo vì chưa ký |
| 3 | Mở ứng dụng | Cửa sổ Desktop hiện trong vài giây; không có WebView2 thì mở bằng trình duyệt |
| 4 | `ProductClassifierV2.exe --self-check` (Portable giải nén) | Exit 0 |
| 5 | Chế độ Demo: nhập CSV mẫu, chạy, xuất 5 tệp, mở `Combined.xlsx` bằng Excel | Hoàn tất; mở được |
| 6 | Kết nối tài khoản Modal được cấp quyền → Thiết lập AI | Thành công (chi phí GPU cần duyệt riêng) |
| 7 | Job thật 5–10 dòng có quyền xử lý; Tạm dừng, Tiếp tục, xuất | `COMPLETED`; 5 tệp |
| 8 | Cài đè RC.26 → RC.27 trên máy thử: Cập nhật AI, chạy job | Dữ liệu và phiên cũ còn nguyên; job chạy |
| 9 | Quay lui: cài lại RC.26, Cập nhật AI | RC.26 mở được dữ liệu, worker RC.26 nhận job |
| 10 | Gỡ cài đặt | Xóa chương trình; dữ liệu người dùng ở `%LOCALAPPDATA%\ProductClassifierV2` vẫn còn |

Ghi lại phiên bản Windows, thời gian từng bước, ảnh chụp màn hình và mọi lỗi vào biên bản nghiệm thu.

## 13. Chuẩn bị phát hành GitHub (chưa thực hiện, cần PO duyệt)

1. **Chỉ phát hành sau khi** checklist mục 12 đạt và PO nghiệm thu.
2. **Nhánh:** `claude/rc27-policy-c` được cắt từ `main` công khai (`dd27822`). Không bao giờ push nhánh hay commit nội bộ RC.25/RC.26 (`claude/rc25-desktop-edition`, `36eb2fe`, các nhánh `archive/*`, `rollback/*`). Không dùng `git push --all`, `--tags`, `--mirror` hay force-push.
3. **Rà trước khi push:** `git log -p origin/main..HEAD` không chứa token (`ak-`, `as-`, `hf_`, `ghp_`), email cá nhân, đường dẫn máy (`C:\Users\…`), App ID/job ID Modal, URL media hay dữ liệu khách. `git ls-files` không có `.csv`, `.xlsx`, `.zip`, `.exe`, `.env`, `admin.json`, notebook gốc. Tác giả commit dùng địa chỉ `noreply`.
4. **Ngoài repo, không công bố:** thư mục nghiên cứu (snapshot, nhãn, contact sheet, kết quả GPU), `%LOCALAPPDATA%\ProductClassifierV2`, `~/.modal.toml`, `runtime/`.
5. **Push** đúng một nhánh bằng refspec, mở PR vào `main`; PO duyệt và merge.
6. **Tag** có chú thích `v0.4.0-rc.27` trỏ vào commit build `73b08dc` (trùng `source_commit` trong `SHA256.json`), push riêng tag đó.
7. **Release** (Pre-release) qua giao diện web GitHub: tải lên đúng 3 tệp `Setup.exe`, `Portable.zip`, `SHA256.json` từ `runtime/r04-dist/0.4.0-rc.27/`; ghi chú lấy từ tài liệu này. Kiểm lại SHA256 sau khi tải lên.
8. Sau phát hành mới cập nhật badge và liên kết tải trong `README.md` sang RC.27.
