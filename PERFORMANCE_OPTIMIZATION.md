# PERFORMANCE_OPTIMIZATION — tăng tốc Product Classifier V2 (RC.25), cập nhật 04/12/2026

> **Bản công khai đã khử nhạy cảm (05/12/2026).** Đã thay App ID Modal, mã job và tên thư mục job Desktop, đường dẫn trên máy phát triển, số dư tài khoản và tên workbook nhãn người bằng nhãn trung tính. Số liệu đo và nội dung kỹ thuật giữ nguyên. Bản nội bộ gốc được lưu nguyên byte ngoài repo.

Nhãn: **MEASURED** (đã đo) · **SIMULATED** (mô phỏng sleep) · **IMPLEMENTED** (đã viết + test CPU/offline) · **UNVERIFIED** (cần GPU/Windows/Modal thật) · **BLOCKED** (thiếu dữ liệu/GPU/phê duyệt). **Đã có số đo T4 trên 24 dòng tổng hợp (mục 7–8); kết quả cuối trên 597 nhãn người L600 + R21, T4 và L4, ở mục 13. Chưa kết luận sẵn sàng production.** Chưa commit/push/deploy. Điểm quay lại: tag cục bộ `rollback/pre-perf-opt-71ea4db`. **Mục 14: điều tra chênh lệch benchmark ↔ production trên worker v14 và các sửa lỗi kèm theo.**

## 1. Nguyên nhân chậm (phân tích tĩnh, chưa profile GPU)
Qwen batch = 1 (`runtime_v2.py:100-107`); luồng GPU chạy cả OCR→YuNet→CLIP lẫn Qwen (`engine_v2.py:125,138`); `_helper_lock` toàn cục (`classifier_v2.py:73-83`); cache chỉ trong RAM và tạo lại mỗi cửa sổ 256 dòng (`engine_v2.py:283`, `modal_background.py:28`); media tải tuần tự, không khử trùng URL (`media.py:117-143`); worker Modal chỉ 2 vCPU/8 GB (`modal_app_entry.py:136-138`).

## 2. Đã triển khai (IMPLEMENTED)
**Lớp mới `src/product_classifier/fast_v2/`**: batching thật + thích ứng OOM + cô lập lỗi từng mẫu; cache đặc trưng bền có phiên bản; khử trùng URL chỉ lưu thành công; classifier khóa theo helper; engine tách CPU/GPU, cùng schema/trạng thái/checkpoint với V2; router FIX-only, mặc định **off** (không có đường tắt PER, thumbnail luôn qua Qwen, media/helper lỗi không bao giờ thành FIX, `active` cần bản ghi hiệu chuẩn đã duyệt và tập test tách tập calibration).

**Review fast_v2 (đọc mã + test), lỗi cụ thể đã sửa:** (1) định danh cache bền quá hẹp → thêm thiết bị helper và phiên bản gói (rapidocr, onnxruntime, opencv, Pillow, numpy, transformers, torch); (2) thiếu ghi nhận engine/policy → mục 4. Không phát hiện lỗi đồng thời/checkpoint khác (collector chết, OOM, cô lập mẫu, `max_rows`/deadline có test).

**Nối vào worker (opt-in, mặc định V2 nguyên văn):**
- `production.py`: 6 module `fast_v2/*` vào `WORKER_MODULES` (mã chạy trên worker luôn nằm trong fingerprint, không né kiểm tra); fingerprint RC.25 `39f90a4e…` vào `LEGACY_WORKER_SHA256`/`LEGACY_WORKER_BUNDLE_SHA256` (→ bundle `f0393884…`) để client nhận ra worker cũ và nhắc Cập nhật AI.
- `production_worker.py`, `modal_background.py`: chỉ khi `PC_ENGINE=fast` mới dùng `make_engine`; không thì gọi `ClassificationEngine(...)` như cũ. `production_worker` thêm khử trùng URL cho loader chuẩn; **`modal_background` không bọc `RecoveryMedia`** để giữ nguyên Recovery/retry/eligibility.
- `modal_app_entry.py`: triển khai với `PC_ENGINE=fast` thì thêm biến vào môi trường image; không đặt thì môi trường image không đổi.
- Router/Hybrid vẫn tắt; `active` còn đòi hỏi thay đổi client (signature khác) nên chưa nối.

**Fingerprint hợp lệ mới (MEASURED):** worker `10f93d4168659f8aed9a5c39a6d8e2b3d4b8530c974ea405f29543866db62451`, bundle `ca0bf9888b2d25ea6b9b86f208181539b73ec877b2e9647393575fb0cac78800`. Pin cập nhật đúng quy trình trong `tests/ui/test_worker_legacy_compat.py` (không nới assert; thêm kiểm tra RC.25 còn trong danh sách legacy). `test_desktop_edition_does_not_touch_worker_or_ui_sources` giờ so commit Desktop Edition `236f259` với RC.23 (đúng ý nghĩa lịch sử) thay vì cây làm việc. **Hành động bắt buộc khi phát hành:** chọn **Cập nhật AI** để triển khai worker mới (rebuild image). `PC_ENGINE` không đổi fingerprint nên hai engine dùng chung fingerprint, phân biệt bằng bản ghi trong checkpoint.

## 3. Kiểm thử
| Hạng mục | Kết quả |
|---|---|
| Baseline gốc | 333 passed, 1 failed (MEASURED) |
| Hiện tại, toàn bộ | **433 passed, 1 failed** (MEASURED) |
| Test mới | 100 trong `tests/perf` (100/100 pass): parity với V2, batching/OOM/lỗi mẫu, cache, router, benchmark + ngân sách/timeout/dừng, tích hợp worker |
| Lỗi cố định | `test_r04_desktop_port_conflict_fallback_and_self_check`: thiếu `clr_loader` (phụ thuộc đóng gói); giống hệt baseline; chưa cài vì cần phê duyệt phụ thuộc → Desktop/WebView2 **UNVERIFIED** |
| Chập chờn có sẵn | `test_local_ui_demo_mode_and_server_protections` (`WinError 10053`), ~1/10 lần kể cả khi chỉ chạy test cũ; không liên quan thay đổi |

Tích hợp đã chạy (offline, fake): toàn luồng c07 (client → worker → checkpoint → Resume → verify → 5 export) với engine nhanh ở cả hai attempt (checkpoint do engine nhanh tạo vẫn qua kiểm tra chữ ký của client); toàn bộ suite Modal background/Recovery/serialization với `PC_ENGINE=fast` (pause, resume, auto-resume, media lớn, FAILED recovery). **Không phải Modal thật (UNVERIFIED).** Mô phỏng lập lịch (**SIMULATED**): 1.55×–3.1× tùy giả định batch; không phải số T4.

## 4. Ghi nhận phiên bản engine/policy
Mỗi `_run` của engine nhanh ghi `meta["engines"]` trong checkpoint SQLite: `kind`, `engine_version` (`fast-v2-1`), `decision_policy` (`model-only` | `router-active:<hash>`), `policy_version`, `max_new_tokens`. `resume()` **từ chối** job có bản ghi policy khác hiện tại; chuyển V2↔fast cùng policy được phép nhưng hiện trong lịch sử. `router=active` hoặc `max_new_tokens≠220` còn đổi `engine_signature` nên client/engine gốc tự từ chối trộn. Checkpoint V2 không có bản ghi được coi là `model-only`.

## 5. Chưa làm / hạn chế
- **PRODUCT-ID-master không có trên máy** (đã tìm cạnh repo): không trích thêm kỹ thuật nào. Ứng viên chưa đánh giá (UNVERIFIED): CLIP lên GPU (đổi số học + signature), nhiều phiên OCR song song, `max_new_tokens` ngắn hơn.
- Batch có padding có thể lệch greedy so với batch=1; `generate_batch` với Qwen3.5 thật chưa chạy. Prefetch 2×luồng và 10 luồng trên 2 vCPU/8 GB cần theo dõi RAM/CPU.
- Chưa kiểm: Modal thật, Setup/Portable, WebView2, Recovery nền cùng engine nhanh trên GPU.

## 6. Benchmark GPU nhỏ nhất (BLOCKED chờ phê duyệt chi phí, máy T4, tải model)
Chi phí (**ESTIMATED**; giá T4 ≈ 0,59 USD/giờ là giả định người vận hành phải xác nhận; V2 lịch sử ≈ 5,85 s/sản phẩm; chưa gồm tải model, lưu trữ, mạng): smoke ≈ 15 phút ≈ 0,15 USD; 100 sản phẩm × 2 arm ≈ 30 phút ≈ 0,30 USD. **Giới hạn cứng:** chạy bị từ chối nếu (số arm × timeout × giá) vượt ngân sách.

| Bước | Dữ liệu | Timeout/arm | Ngân sách | Trần xấu nhất |
|---|---|---|---|---|
| A. Smoke | 24 dòng tổng hợp (`freeze` không manifest, không dữ liệu khách) | 12 phút | 0,30 USD | 0,24 USD |
| B. 100 sản phẩm | 100 dòng giống hệt (manifest + approval) | 25 phút | 0,60 USD | 0,50 USD |

Điều kiện: 1×T4, gói đúng pin G1b, model đã `provision-models` (cần phê duyệt tải), không chạy song song hai arm.
```
python -m verification.c04.benchmark freeze smoke.json
python -m verification.perf.arms run smoke.json work_smoke <models> --arms v2 fast \
    --usd-per-hour 0.59 --budget-usd 0.30 --arm-timeout-minutes 12
# chỉ khi A đạt điều kiện dưới đây:
python -m verification.c04.benchmark freeze main100.json --manifest <manifest> --approval <ref>
python -m verification.perf.arms run main100.json work_100 <models> --arms v2 fast --truth <truth.csv> \
    --usd-per-hour 0.59 --budget-usd 0.60 --arm-timeout-minutes 25
```
`comparison.json`: wall, worker time, rows/giờ, stage latency, GPU util, VRAM, fallback, chi phí, `speedup_vs_v2`, `cost_reduction_vs_v2`, `agreement_vs_v2`, và nếu có nhãn người (tập test tách calibration) PER precision/recall/F1, Macro-F1.
**Điều kiện dừng tự động:** arm lỗi/timeout/thiếu báo cáo → dừng, không chạy arm sau; chi phí ước tính tích lũy vượt ngân sách → dừng; `fast` có nhiều dòng `failed` hơn `v2` → cờ `FLAG`, không bật. **Đi tiếp A→B (đề xuất, PO chốt):** cả hai arm COMPLETED, không mất/trùng dòng, failed(fast) ≤ failed(v2), agreement ≥ ngưỡng PO đặt, không OOM không phục hồi. CV-only và Hybrid **hoãn** đến khi có số đo B và dữ liệu hiệu chuẩn.
A/B qua worker Modal thật (thứ yếu, cần phê duyệt triển khai): Cập nhật AI với `PC_ENGINE=fast`, rồi Cập nhật AI không đặt biến để quay về V2; so sánh cùng 100 sản phẩm.

## 7. Smoke T4 (MEASURED, 24 dòng tổng hợp, 1 container/lần, chưa có nhãn người → chỉ là "đồng thuận", không phải độ chính xác)
Giá tạm 0,80 USD/giờ, tính theo thời gian chờ nên là cận trên. **Tổng chi Modal phiên này ≈ 0,12 USD** (0,055 + 0,068), cộng ≈ 0,07 ở lượt smoke trước; không tải model, `HF_HUB_OFFLINE=1`.

| Cấu hình | Xử lý | Dòng/giờ | So V2 gốc | So Fast V2 cũ (b8) | GPU TB | VRAM đỉnh | Agreement vs V2 |
|---|---|---|---|---|---|---|---|
| V2 gốc | 104,3 s (80,1 s ở lượt trước) | 828 | 1× | | 36% | 3,6 GiB | – |
| Fast V2 cũ (b8, chờ 40 ms) | 41,1–42,0 s | ~2.100 | 2,5× | 1× | 72–73% | 5,2 GiB | 100% |
| + chờ theo hàng đang tới, b8 | 38,1 s | 2.268 | 2,7× | 1,10× | 73% | 5,9 GiB | 100% |
| + b12 | 32,5 s | 2.658 | 3,2× | 1,29× | 79% | 6,9 GiB | 100% |
| + b16 | 33,4 s | 2.588 | 3,1× | 1,26× | 79% | 7,6 GiB | 100% |
| b16, cache đặc trưng ấm | 32,0 s | 2.702 | 3,3× | 1,31× | 84% | 7,0 GiB | 100% |
| b8 + CLIP trên GPU | 45,9 s | 1.883 | – | 0,91× (chậm hơn) | 68% | 6,1 GiB | 100% |

Cả 6 cấu hình Fast: 3 dòng failed như V2 (không tăng), 0 OOM, 0 lỗi cô lập. Batch thực tế bị giới hạn bởi 21 dòng dùng được (b16 chỉ gom 13); chênh b12 và b16 **nằm trong nhiễu** của mẫu nhỏ. Các số "so V2 gốc" của dòng b8-mới trở xuống ghép từ container khác nhau (V2 đo ở phiên 1, Fast đo ở phiên 2) nên chỉ mang tính tham khảo.
Token (b8): prompt TB 566/mẫu, sinh TB 29,4 (tối đa 48), padding thừa 0,5–6%. Qwen vẫn 100% mẫu.

**Setup (MEASURED):** tuần tự 54,3 s = xác minh hash trọng số 34,7 s (Qwen 32,7 + CLIP 2,0) + nạp Qwen 17,4 + helper 1,3 + phụ thuộc 0,8; tải model 0 s. Song song (`fast_v2/setup.py`): **32,2 s** (hash chạy cùng lúc nạp Qwen 14,5 s và helper 3,2 s; 31,3 s xác minh là nút cổ chai). Mọi kiểm tra hash giữ nguyên, lỗi hash vẫn ném trước khi dùng runtime; trọng số chưa có sẵn trong Volume thì vẫn đi đường tải thường. Không đo được: thời gian khởi tạo container/kéo image (đo từ trong hàm nên = 0). Có `cpu_seconds`/`peak_rss` trong `comparison.json`; RSS đỉnh ≈ 13 GiB là `ru_maxrss` của tiến trình, chưa quy đổi về giới hạn 8 GiB của container → **cần theo dõi**.

## 8. Trạng thái từng hạng mục
| # | Hạng mục | Trạng thái |
|---|---|---|
| 1 | PRODUCT-ID-master | ~~BLOCKED: không có trên máy~~ → **Cập nhật 04/12:** đã đọc trực tiếp tại `<repo tham chiếu V1 nội bộ>` (không có LICENSE, nên không sao chép mã); kết quả ở mục 13.8 |
| 2 | Setup | **IMPLEMENTED + MEASURED** 54,3→32,2 s. Nối vào `modal_background` chỉ khi `PC_ENGINE=fast` và loader không bị test vá; **chưa chạy qua đường Modal thật (UNVERIFIED)**. Phần còn lại 31 s là hash; giảm thêm cần bỏ/lưu cache kiểm tra = hạ thấp kiểm tra toàn vẹn nên **không làm**. Warm worker: **không làm** (`scaledown_window=10` giữ nguyên, không phát sinh chi phí chờ) |
| 3 | Qwen | **MEASURED**: sinh TB 29 token, trần 220 không bị chạm (dừng ở EOS) → rút `max_new_tokens` không có lợi; padding thừa ≤ 6%. Rút gọn prompt/định dạng đầu ra **không làm** vì đổi ngữ nghĩa quyết định và chữ ký (UNVERIFIED) |
| 4 | GPU | **IMPLEMENTED + MEASURED**: chờ theo hàng-đang-tới (`arrival_wait_ms`, 0 = hành vi cũ), batch mặc định 8→**12**. CLIP GPU chậm hơn và đổi số học → **không bật** |
| 5 | OCR song song/threads | **UNVERIFIED** (không đánh giá: Qwen trên GPU là nút cổ chai, 2 vCPU dễ quá tải) |
| 6 | Cache | Cache đặc trưng bền: 17/17 hit khi ấm, features 35→0,3 s CPU nhưng **tổng thời gian gần như không đổi** (Qwen là nút cổ chai) và sẽ lưu đặc trưng ảnh khách lên Volume → **không nối vào Modal** (`PC_FAST_CACHE` không đặt). Không lưu lỗi tạm thời (có test) |
| 7 | SigLIP2/PP-OCR/BERT NER | **BLOCKED**: không có trọng số/nhãn, cấm tải model, thêm model cần PO duyệt |
| 8 | Hybrid | **BLOCKED**: không có nhãn người/tập hiệu chuẩn riêng; router vẫn tắt, chưa chạy shadow trên dữ liệu có ý nghĩa |
| 9 | Tích hợp | **IMPLEMENTED**: `PC_FAST_BATCH` (1–32, có kiểm hợp lệ) được chuyển vào image khi `PC_ENGINE=fast`. Fingerprint mới (pin đã cập nhật đúng quy trình): worker `b18d732ff1563cf60061cd87dbf1fc76326b64e3ba4103bb88999d13e4c86e8e`, bundle `eec2dfa99d2f298d779d76e0679e5187745f367622754ccbb5c4e1ee62278940`. **Phải Cập nhật AI để triển khai** |

Hồi quy: toàn bộ suite **435 passed, 1 failed** (lỗi `clr_loader` có từ baseline); thêm test chờ theo hàng-đang-tới, xác minh hash song song và kiểm tra env image; suite Modal background/Recovery chạy được với `PC_ENGINE=fast`.

## 9. Rủi ro còn lại
Mẫu nhỏ, tổng hợp, một container; agreement ≠ accuracy; batch có padding có thể lệch greedy trên dữ liệu thật (100% ở 21 dòng); b12 tăng VRAM đỉnh 5,2→6,9 GiB (T4 16 GB còn dư, OOM tự giảm một nửa); RSS ≈ 13 GiB cần xác nhận so với RAM container; đường setup song song chưa chạy qua Modal thật; Desktop/WebView2 chưa kiểm.

## 10. Chạy thử Desktop với engine nhanh nhất đã kiểm
> **Đã thay bằng mục 13.10** (L4 + fla + bf16, xác nhận trên L600 + R21). Lệnh dưới đây là cấu hình **Fast v13 (T4)**, vẫn là cấu hình quay lui và cấu hình cho job nhỏ.

PowerShell, cùng cửa sổ chạy app:
```
$env:PC_ENGINE = "fast"; $env:PC_FAST_BATCH = "12"
# khởi động app như thường lệ, rồi bấm "Cập nhật AI" (bắt buộc: fingerprint đổi)
```
Quay về V2 gốc: mở cửa sổ mới **không** đặt `PC_ENGINE`, bấm "Cập nhật AI". Điểm quay lại git: tag `rollback/pre-perf-opt-71ea4db` (chưa commit gì).

## 11. Giai đoạn media & Hybrid (04/12/2026) — bằng chứng từ chạy thật
**Không chạy Modal/GPU ở giai đoạn này** (chưa được duyệt); mọi số bên dưới là từ bản ghi job thật có sẵn, hoặc **SIMULATED** (sleep), hoặc **ESTIMATED**.

**Bản ghi job thật 816 sản phẩm (MEASURED, chỉ số tổng hợp, không URL/PII; engine Fast v13):** 2.241 s worker, setup 24,7 s. Giai đoạn Recovery chạy 393 dòng, phục hồi 165. Kết quả 6 PER / 159 FIX / 651 FAILED (635 `MEDIA_ERROR`+`NO_DECODABLE_MEDIA`, 16 `QWEN_INVALID_OUTPUT`). Thời gian media/dòng trong checkpoint: 165 dòng hoàn tất tổng 3.015 s (trung vị **15,5 s**, p90 29,8 s, max 83 s — là các lần chờ 2+8+20 s của Recovery); 635 dòng lỗi media tổng 1.196 s (trung vị 0,9 s, p90 10 s); inference/dòng trung vị 5,9 s; features/dòng 0,4 s. Chỉ riêng media của 165 dòng đã ≈ 754 s thread-time/4 luồng; 228 dòng Recovery không phục hồi được (không có số riêng trong checkpoint gộp) chịu cả chuỗi chờ nên phần lớn 2.241 s là **chờ media với chỉ 4 luồng** (`EngineConfig.cpu_workers=4`). 33 host, host lớn nhất ≈ 30% URL → nới luồng có tác dụng thật nếu không bị giới hạn theo host. Giá thật báo cáo ≈ 0,44 USD cho 816 dòng ≈ **0,54 USD/1.000 dòng** (job nhiều dòng lỗi, không đại diện); 21 dòng v13 = 66 s ≈ 0,0147 USD theo 0,80 USD/giờ ≈ 0,70 USD/1.000 dòng, gồm 25 s setup (ESTIMATED).
**Quan sát phụ:** 16 dòng (2%) lỗi `QWEN_INVALID_OUTPUT` có inference trung vị **14,7 s** (gấp 2,5 lần bình thường) — phù hợp giả thuyết sinh đến trần 220 token (**UNVERIFIED**, chưa có output thô). V2 gốc cũng ra đúng 651 FAILED nên là hành vi có sẵn, không phải do batch.

**Repo tham chiếu `<repo tham chiếu V1 nội bộ>` (có trên máy từ lượt này; đã đọc README, MULTIMODEL_KAGGLE.md, danh mục hàm của `multimodel_product_core.py`; không chạy gì):** **không có file LICENSE → mặc định bảo lưu mọi quyền, KHÔNG sao chép mã**; chỉ học ý tưởng. Kỹ thuật đã áp dụng (viết lại độc lập): (1) khử trùng URL/nội dung và **không cache lỗi tạm thời** (repo cache lỗi vĩnh viễn — chúng ta không, vì mất Recovery); (2) mỗi URL một lượt tải có timeout/deadline/giới hạn byte-pixel; (3) tách cache đặc trưng khỏi ngưỡng kết luận (đã có) → quy trình hiệu chuẩn offline; (4) log từng ảnh + checkpoint. Không áp dụng: Qwen→chuyên gia (PP-OCRv6, BERT-NER, SigLIP2, Community Forensics) vì (a) không có trọng số, cấm tải; (b) luật quyết định của repo ("tên hoặc mặt người ⇒ personalized", fixed khi thiếu tín hiệu) **mâu thuẫn chính sách của chúng ta** (không suy ra PER từ mặt/tên công chúng, không coi vắng mặt/tên là FIX, pet/ảnh không mặt/minh họa/collage). `bench_mark.csv` của repo là **dự đoán `predict_label` của hệ thống khác, không phải nhãn người** → không dùng làm ground truth. Hai GPU chạy hai bundle độc lập: chúng ta chỉ 1×T4 nên không áp dụng.

**IMPLEMENTED (opt-in `PC_ENGINE=fast`; V2 và v13 giữ nguyên, rollback bằng cách không đặt biến/đặt `PC_FAST_MEDIA_WORKERS=4 PC_FAST_HOST_LIMIT=4`):**
| Hạng mục | Chi tiết | Trạng thái |
|---|---|---|
| Luồng media riêng | `FastConfig.media_workers=24`: số dòng đang chờ media không còn chiếm cửa sổ inference → hết nghẽn đầu hàng (head-of-line); media chồng lên GPU | IMPLEMENTED + test; **SIMULATED**: media nhanh 0,93× (không lợi), 20% dòng chậm 3,47×, toàn chờ 5,26× |
| Giới hạn theo host + backpressure | `HostGate` (mặc định 6/host, tự giảm một nửa khi 429/5xx/timeout, hồi phục dần); chỉ bọc **một lần thử** truyền tải, không bọc khoảng chờ retry | IMPLEMENTED + test; tác dụng thật UNVERIFIED |
| Gộp request đang bay | `DedupFetcher` ở tầng transport: URL trùng tải 1 lần; **lỗi không chia sẻ/không nhớ**, mỗi dòng giữ lý do lỗi và điều kiện Recovery riêng | IMPLEMENTED + test (lỗi → thành công lần sau; 6 luồng 1 lần tải) |
| Giới hạn giải mã đồng thời | 4 (bằng mức cũ) nên RAM đỉnh không tăng theo số luồng tải | IMPLEMENTED + test |
| Cô lập mẫu chạy dài (straggler) | batch chỉ sinh ≤96 token; mẫu chưa có token kết thúc được sinh lại riêng với trần 220 gốc. Mẫu đã kết thúc không đổi (greedy). Tắt: `PC_FAST_FIRST_PASS=0` | IMPLEMENTED + test chuẩn; **lợi ích GPU UNVERIFIED** (smoke không có mẫu chạy dài). Nếu 9% mẫu chạy dài như job 816, batch 12 gần như luôn có một mẫu kéo cả batch đến 220 bước |
| Telemetry | `perf.json`: `qwen_gpu_idle_seconds`, token/straggler; log `PC_FAST_MEDIA` (dedup, host, decode wait); benchmark ghi cgroup memory.max/peak thật | IMPLEMENTED |
| Hybrid calibration | `python -m verification.perf.calibrate --shadow router_shadow.jsonl --truth truth.csv --out calibration.json [--approved-by <PO>]`: đo precision FIX của luật đang có trên tách calibration rồi tập test giữ riêng; cổng: precision ≥ 99% (cận Wilson dưới ≥ 99% ⇒ cần ≳ 385 dòng test không lỗi), ≥ 100 routed, không giảm Macro-F1/coverage, **bắt buộc người duyệt**. Không tự chỉnh ngưỡng; `validated=false` mặc định | IMPLEMENTED + 4 test; **chưa chạy với dữ liệu thật (BLOCKED: nhãn người 600 dòng nằm ngoài repo)** |
| Fingerprint | v13 (`b18d732f…`/bundle `eec2dfa9…`) đã đăng ký vào danh sách legacy để client vẫn nhận worker v13 đang chạy. **Mới:** worker `ee8ed41fca17cdd85415f89c22278c6689528e63a83c4371bcac41b535351aa2`, bundle `8d4503f1b96996a86eece9463787f15eae312e16651e9a470a11c8d1035b3639` — phải **Cập nhật AI** mới dùng được mã mới | IMPLEMENTED |

**BLOCKED / không làm (nêu rõ lý do):**
- **Luật nhanh PER:** không có luật PER an toàn theo chính sách khi thiếu NER tên + nhãn; mặt/ảnh tả thực không chứng minh PER. Router vẫn FIX-only, tắt. Cần: nhãn người + (nếu PO duyệt) mô hình tên.
- **SigLIP2 / PP-OCR / BERT-NER:** không có trọng số, cấm tải model, thêm model đổi phạm vi (cần PO duyệt). Chưa đánh giá.
- **Worker CPU-only cho media/Recovery:** cần hàm Modal mới + đổi luồng job (deploy, cần duyệt). Thiết kế: giai đoạn 0 tải/giải mã trên CPU rẻ ghi ảnh đã chuẩn hoá lên Volume, GPU chỉ chạy dòng đã sẵn sàng. Hiện thay thế một phần bằng nới luồng media trên cùng container (GPU vẫn tính tiền khi chờ).
- **Connection pooling:** `production_media.py` nằm trong fingerprint job bundle (đổi sẽ làm client/worker lệch) và mỗi lần tải mở kết nối HTTPS có kiểm tra địa chỉ công khai; không đổi.
- **Fetch bất đồng bộ (asyncio):** không cần; luồng + gate đã đủ cho tải I/O-bound, tránh đổi transport đã ghim.
- **Giảm Qwen init/Hybrid active:** cần router validated.
- **Đo GPU thật cho straggler / media:** cần chạy Modal có duyệt.

**RAM 13 GiB:** đó là `ru_maxrss` của tiến trình benchmark (gồm payload khung hình, torch, CUDA). Worker thật cấu hình `memory=8192` đã chạy 816 dòng thành công, nên ngưỡng 8 GiB không bị giết ở mức đó; **giới hạn cgroup thật chưa đo** — lần benchmark kế tiếp sẽ ghi `cgroup_memory_max/peak`. Cấu hình media mới không tăng số lần giải mã đồng thời (4) nên không tăng đỉnh giải mã; tải thêm tối đa 24×30 MB byte thô (≈ 0,7 GB, ESTIMATED).

**Kiểm thử hồi quy:** toàn bộ suite **446 passed, 1 failed** (cùng lỗi `clr_loader` có từ baseline). Test mới: media (6), calibration (4), straggler (1), chờ-hàng-tới (1), hash song song (1). Hai test cũ được điều chỉnh có lý do, không nới: đếm số lần tải ("good" 3→1 chỉ khi `PC_ENGINE=fast`, vì URL trùng được gộp) và test deadline giữ `media_workers=4` để giữ tiền đề (media nhanh hơn thì job xong trước hạn). Suite Modal background/Recovery chạy được ở cả V2 và fast.

**Benchmark nhỏ đã chuẩn bị (chạy cần duyệt chi phí):** `verification/perf/modal_bench.py --plan` hỗ trợ các kịch bản: lạnh/ấm (`cache_from`), shadow (`router: shadow`), CLIP GPU, batch; thêm cgroup + token + GPU idle. Chưa có kịch bản media chậm trên Modal vì media đóng băng cục bộ không có chờ mạng; ước lượng bằng mô phỏng ở trên. Đề xuất (cần duyệt, ≤ 0,30 USD): ① 120 dòng thật từ job 816 (cả dòng lỗi) với `PC_FAST_MEDIA_WORKERS=4 PC_FAST_HOST_LIMIT=4` vs mặc định để so media; ② 24 dòng có ít nhất vài dòng thường sinh `QWEN_INVALID_OUTPUT` với `PC_FAST_FIRST_PASS=0` vs 96.

**Cấu hình thử Desktop (PowerShell, trước khi mở app):**
```
$env:PC_ENGINE = "fast"; $env:PC_FAST_BATCH = "12"
# tuỳ chọn: $env:PC_FAST_MEDIA_WORKERS = "24"; $env:PC_FAST_HOST_LIMIT = "6"
# rồi bấm "Cập nhật AI" (bắt buộc, fingerprint đổi)
```
So sánh với v13: chạy lại cùng 21 dòng (4380–4400) rồi 100–200 dòng lỗi từ job 816; kiểm `PC_FAST_MEDIA` trong log worker (dedup hits, `throttles`, `waited_seconds`). Rollback: bỏ `PC_ENGINE` rồi Cập nhật AI (V2), hoặc giữ `fast` và đặt `PC_FAST_MEDIA_WORKERS=4 PC_FAST_HOST_LIMIT=4 PC_FAST_FIRST_PASS=0` để về hành vi v13 gần như nguyên vẹn. Tag git: `rollback/pre-perf-opt-71ea4db`; chưa commit.

## 12. Benchmark T4 đã duyệt (MEASURED, 04/12/2026) — kết quả: **từ chối cấu hình media thích ứng**
Chi phí ước tính (theo thời gian chờ, 0,80 USD/giờ): media 0,197 + tokens 0,085 = **≈ 0,28 USD** (< 0,30). Không tải model, không deploy; hủy từ xa/timeout đã bật (không phải kích hoạt). Setup song song 23,5 s.

**① 120 dòng đại diện từ job 816 (cùng RecoveryMedia, cùng chính sách retry/eligibility; arm A = tham số v13: 4 luồng, không gate/dedup; arm B = 24 luồng + gate 6/host + dedup; first_pass=0 ở cả hai để tách riêng ảnh hưởng media). Lưu ý: A chạy trên mã mới với tham số v13, không phải nhị phân v13 gốc.**
| | A: 4 luồng | B: 24 luồng thích ứng |
|---|---|---|
| Lượt đầu (120 dòng) | 59,0 s | 64,6 s |
| Recovery (57 dòng đủ điều kiện) | 315,6 s, xong | 390,5 s, **bị cắt ở trần 360 s, 53/57** |
| Tổng | **374,6 s** | **455,1 s (chậm hơn 21%)** |
| Phục hồi được | 27/57 | 27 (4 dòng chưa xử lý) |
| Nhãn / lý do lỗi cuối | 1 PER, 26 FIX, 93 failed | giống hệt từng dòng (0 khác biệt) |
| GPU idle Qwen (tổng 2 pha) | 254 s | 338 s |
Nguyên nhân (MEASURED): timeout/5xx coi là "áp lực" nên gate hạ host xuống **1 slot** (fujifilm, denydesigns; 75 lần hạ), tổng chờ gate 2.577 s — các host timeout 35 s bị xếp hàng nối đuôi thay vì chạy song song như 4 luồng cũ. Dedup gần như vô ích (1 hit). Lỗi media (cả hai như nhau): HTTP_UNAVAILABLE 44, HTTP_ACCESS_DENIED 35, BYTE_LIMIT 30, FETCH_TIMEOUT 22, MEDIA_SCOPE_BLOCKED 19, HTTP_SERVER_ERROR 8. Dòng 120 đại diện: 95 failed, 24 FIX, 1 PER ban đầu.
**Kết luận:** không bằng chứng tăng tốc, có chậm đi → **từ chối**. Đã đổi mặc định: `media_workers=4`, gate/dedup **tắt** (chỉ bật khi đặt `PC_FAST_HOST_LIMIT`, chưa khuyến nghị). Mô phỏng 3–5× ở mục 11 **không đúng với mạng thật**; bỏ qua.

**② Straggler / first-pass (24 dòng; chỉ prefetch được 16, 8 dòng thất bại tải tạm thời; 16 dòng `QWEN_INVALID_OUTPUT` đã biết, media giống hệt giữa các arm):** fp=0 39,9 s; fp=96 38,8 s; lặp fp=0 39,1 s → chênh nằm trong nhiễu; token sinh 576 (36/dòng), **tối đa 60 token, 0 straggler**; nhãn/lỗi giống hệt (16/16 vẫn `QWEN_INVALID_OUTPUT`). **Giả thuyết "chạm trần 220 token" bị bác bỏ**: output hỏng ngắn, không phải bị cắt; nguyên nhân là định dạng/phân tích JSON (chưa điều tra, ngoài phạm vi). First-pass không có lợi → mặc định đổi về **0 (tắt)**, giữ opt-in `PC_FAST_FIRST_PASS=96`. Padding thừa trong batch: ~24% (16.026 vs 12.151 token prompt) — cơ hội bucket theo độ dài, chưa làm.

**Chưa đo được:** cgroup memory peak ("unavailable"; `memory.max` đọc ra 212 GiB là giới hạn cấp máy, không phải của container); chỉ có RSS đỉnh ≈ 13,6 GiB, VRAM đỉnh 6,9 GiB, CPU 385–585 s. CPU/RAM theo từng arm không tách được. Một lần chạy, mạng thật thay đổi theo thời điểm (arm B chạy sau A có thể bị host siết); nhưng nhãn/phục hồi giống hệt nên không có hồi quy chất lượng.

**Trạng thái cuối:** v13 là cấu hình khuyến nghị; Fast hiện tại (mặc định) = v13 + cô lập mã mới đều tắt. Fingerprint hiện hành: worker `c73fc987ad1602a9fce615c8beffda1f35a4a844ac38f1439e261834ae59c949`, bundle `cc0e8ccc1f46a1e3a10d1176350f80157bbdcf4a6c4a535997ef3eef306e909e` (cần Cập nhật AI nếu muốn mã này; không cần nếu giữ worker v13 đang chạy). Hồi quy: 447 passed, 2 failed (`clr_loader` có sẵn; `test_local_ui_demo_mode` là test chập chờn WinError 10053 đã ghi ở mục 3). Cấu hình Desktop: giữ `PC_ENGINE=fast PC_FAST_BATCH=12` như v13.

## 13. Kỹ thuật hiệu năng toàn diện — kết quả cuối (MEASURED, 04/12/2026)

**Phạm vi đã duyệt:** ngân sách Modal $2,00; T4 và L4; không deploy production, không commit/push/release. **Chi tiêu thật** (`modal billing report`, app `pc-c05-r03-v1-bench-final`): **$1,63 / $2,00** (billing lúc 19:17, mọi app benchmark đã dừng; chi tiết ở mục 13.9). Gồm ≈ $0,31 cho các lượt bị mất do mạng cục bộ rớt (DNS) và $0,02 cho hai lượt hỏng do bộ bảo vệ precision mới (đúng thiết kế). Không tải trọng số model mới: dùng Volume `pc-c05-r03-v1-models` (Qwen rev `851bf6e8…`), HF offline, **mọi file trọng số được kiểm SHA‑256 trong từng container** (`verify_overlapped`). Gói tải thêm duy nhất: `flash-linear-attention`/`fla-core` 0.6.1 + `einops` 0.8.1 (MIT, PyPI chính thức, wheel thuần Python/Triton, cài bằng `--require-hashes --no-deps`).

**Sự cố quy trình (đã khắc phục):** lượt trước, lệnh nối mục 12 dùng `open(p,'w').write(open(p).read()+…)` nên xoá mất mục 1–11. Đã dựng lại nguyên văn bằng cách phát lại các lệnh ghi trong transcript phiên.

### 13.1 Dữ liệu và điều kiện so sánh
- **L600:** 600 dòng có nhãn người (workbook benchmark 600 nhãn người (nội bộ), sheet Blind_600), ánh xạ `row_index` → CSV gốc đúng 600/600 (tiêu đề, design, thumbnail). **597 dòng chấm điểm:** loại S023/S113/S567 đang chờ PO xác nhận. Nhãn người là ground truth bất biến; dự đoán model không bao giờ dùng làm nhãn.
- **Tách calibration/test** (seed cố định `pc-v2-hybrid-split-1`): gom nhóm theo URL design, thumbnail và tiêu đề trùng (339 nhóm, nhóm lớn nhất 40 dòng) nên một mẫu thiết kế không nằm ở cả hai tập; phân tầng theo nhãn. Kết quả: calibration 168 FIX/128 PER, test 166 FIX/138 PER.
- **R21:** dòng gốc 4380–4400. **INV16:** 16 dòng `QWEN_INVALID_OUTPUT` của job 816.
- **Media đóng băng:** một container CPU tải bằng đúng `RecoveryMedia` (cùng host được phép, cùng kiểm tra) vào Volume benchmark tạm, chi phí $0,013. L600: 551 dòng giải mã được, 49 lỗi; các dòng lỗi giữ lỗi cố định ở mọi arm. Mọi arm GPU đọc cùng snapshot, nên so sánh GPU không bị nhiễu mạng. Volume này đã xoá cuối phiên (mục 13.9).
- Cùng image (pin package như production), cùng snapshot trọng số, 2 CPU / 8 GiB như worker production (trừ một lượt tinh chỉnh 4 CPU).

### 13.2 Sàng lọc GPU (76 dòng = 60 dòng có nhãn của tập calibration + INV16; một container/nhóm)
| Arm | GPU | Kernel GDN | Trọng số | Thời gian | ×v13 | Output lỗi | Khác v13 | Acc / Coverage / mF1 (60 nhãn) |
|---|---|---|---|---|---|---|---|---|
| **v13** | T4 | torch fallback | NF4 | 171,7 s | 1,00 | 16 | 0 | 0,846 / 0,867 / 0,840 |
| fla | T4 | fla | NF4 | 164,8 s | 1,04 | 16 | 0 | như v13 |
| fp16 | T4 | torch | fp16 | 129,3 s | 1,33 | 16 (1 dòng L600 mới lỗi) | 2 | 0,843 / 0,850 / 0,838 |
| fla fp16 | T4 | fla | fp16 | 133,7 s | 1,28 | như fp16 | 2 | như fp16 |
| v13 trên L4 | L4 | torch | NF4 | 141,6 s | 1,21 | 16 | 0 | như v13 |
| bf16 | L4 | torch | bf16 | 94,9 s | 1,81 | 14 | 2 | như v13 |
| fla NF4 | L4 | fla | NF4 | 116,1 s | 1,48 | 16 | 0 | như v13 |
| **fla bf16 b12** | L4 | fla | bf16 | **78,8 s** | **2,18** | 14 | 2 | như v13 |
| fla bf16 b24 | L4 | fla | bf16 | 73,1 s | 2,35 | 14 (1 dòng L600 mới lỗi) | 4 | 0,843 / 0,850 / 0,838 |

**Nguyên nhân gốc tốc độ GPU (MEASURED):** Qwen3.5‑4B có 24 lớp Gated DeltaNet. Image production không có `flash-linear-attention`, nên transformers 5.20.2 chạy bản PyTorch tham chiếu (chậm). Với fla, transformers tự gắn kernel Triton (đã xác nhận trong container: `fla.ops.gated_delta_rule.chunk` / `fused_recurrent`):
- Trên L4: nhanh hơn 18% (NF4) và 17% (bf16).
- Trên T4: không lợi (−4%/+3%, trong nhiễu), vì T4 bị chặn bởi giải lượng tử NF4/matmul. **Loại fla trên T4.**
- bf16 không chạy được trên T4 (không hỗ trợ). fp16 trên T4 nhanh hơn 33% nhưng làm hỏng thêm 1 dòng L600 (output lỗi). **Không khuyến nghị.**

### 13.3 Tinh chỉnh (L4 + fla + bf16, cùng một container, 4 CPU)
| Arm | Thời gian | GPU idle | Số batch | Ghi chú |
|---|---|---|---|---|
| đối chứng b12 (arm đầu) | 97,9 s | 17,3 s | 12 | arm đầu còn chịu khởi động |
| **threads 24, b12** | **68,8 s** | 7,0 s | 8 | **−20% so với đối chứng lặp** |
| threads 24, b16 | 70,4 s | 8,5 s | 7 | không hơn b12 |
| đối chứng b12 (lặp) | 85,5 s | 13,4 s | 11 | |

- `classify_threads` 14 → 24 cho thêm dòng vào giai đoạn OCR/face/CLIP, nên batch đầy hơn và GPU ít chờ. **Chấp nhận, opt-in qua `PC_FAST_THREADS=24`.**
- **Batching theo độ dài (length-aware): đã cài, đo và LOẠI.** Hàng đợi gần như không bao giờ dư yêu cầu để chọn (`surplus_takes` = 0–1), padding không đổi (17–19%). Đã gỡ mã, chỉ giữ bộ đếm `surplus_takes`.
- 4 CPU so với 2 CPU: không thấy lợi rõ (chênh giữa các container ±10–20%). Giữ 2 CPU.
- **Biến thiên:** cùng cấu hình chạy ở hai container khác nhau chênh tới 10–20%, nên chỉ kết luận từ so sánh trong cùng container hoặc trên tập lớn.

### 13.4 Xác nhận đầy đủ: L600 + R21 (621 dòng; 597 dòng có nhãn người), chia 3 khúc, lưu kết quả từng khúc
| Cấu hình | Thời gian xử lý | dòng/giờ | ×v13 | GPU idle | VRAM cấp phát đỉnh (torch) / nvidia-smi | Chi phí thật cả job (billing theo app; gồm khởi động, setup, JIT) | USD/1.000 dòng |
|---|---|---|---|---|---|---|---|
| **Fast v13** (T4, NF4, b12) | 1.232,6 s | 1.814 | 1,00 | 108,5 s | 7,4 / 14,5 GiB (T4 15 GiB) | $0,2719 (≈ $0,77/giờ) | **0,438** |
| L4 + fla + bf16, threads 14 | 742,6 s | 3.010 | 1,66 | 146,2 s | 11,6 / 13,3 GiB | $0,2383 | 0,384 |
| **Ứng viên cuối:** L4 + fla + bf16 + b12 + threads 24 | **539,4 s** | **4.145** | **2,29** | 15,2 s | 11,8 / 14,1 GiB (L4 22,5 GiB) | **$0,1890** (≈ $1,07/giờ) | **0,304 (−31%)** |

**Chất lượng so với nhãn người (597 dòng):**
| | Coverage | Acc | Macro‑F1 | PER P / R | FIX P / R | Macro‑F1 tập test (302) |
|---|---|---|---|---|---|---|
| v13 | 0,916 | 0,868 | 0,861 | 0,967 / 0,726 | 0,820 / 0,980 | 0,907 |
| L4 bf16 t14 | 0,915 | 0,874 | 0,866 | 0,983 / 0,726 | 0,821 / 0,990 | 0,895 |
| **Ứng viên cuối** | 0,913 | 0,870 | 0,862 | 0,983 / 0,718 | 0,816 / 0,990 | 0,891 |

- **Kiểm định ghép cặp McNemar:** ứng viên cuối đúng ở 10 dòng mà v13 sai, v13 đúng ở 11 dòng mà ứng viên sai, p = 1,00. Bản bf16 t14 có p = 0,82. **Không có khác biệt có ý nghĩa thống kê.**
- **Lệch điểm ước lượng cần biết:**
  - Macro‑F1 trên tập test: −0,016.
  - Recall PER toàn bộ: −0,008.
  - Coverage: −0,3 điểm, do thêm 2 output lỗi; cả 2 dòng đều là FIX theo nhãn người.
  - Precision PER: tăng 0,967 → 0,983.
- Ứng viên khác v13 ở 21/621 dòng. Mọi dòng đều vẫn là PER/FIX của chính Qwen hoặc FAILED; **không dòng nào bị đổi thành FIX tự động.**
- **R21 (media đóng băng, cùng điều kiện):** Original V2 (engine gốc, T4) **100,5 s** → Fast v13 (T4) **33,5 s** → L4 + fla + bf16 **21,5 s**. Nhãn 21/21 giống hệt nhau ở cả ba (đều FIX).
  - Số của người dùng (153 s / 66 s) gồm cả tải media qua mạng và setup, nên không so trực tiếp với các số này.
- **Khởi động lạnh (MEASURED):**
  - Setup (kiểm hash song song + nạp model): 16–27 s, như v13.
  - Lần chạy đầu của kernel fla bf16 mất thêm **≈ 62 s** (warm-up một dòng; cách giải thích hợp lý nhất là Triton biên dịch JIT, nhưng nguyên nhân chưa kiểm chứng riêng). Chi phí này trả **một lần mỗi container**: cửa sổ 120 s của job nền dùng lại runtime trong cùng container.
  - Điểm hoà vốn so với v13 (ESTIMATED): nhanh hơn từ khoảng **56 dòng**, rẻ hơn từ khoảng **120 dòng** mỗi job (JIT $0,018 + chênh setup $0,002, chia cho mức tiết kiệm $0,00017/dòng). Job nhỏ hơn thì v13 T4 vẫn tốt hơn.
- **Ước tính 4.409 dòng** (ESTIMATED, ngoại suy từ media đóng băng; media thật và Recovery sẽ cộng thêm thời gian):
  - v13 T4: ≈ 146 phút, ≈ $1,93.
  - Ứng viên L4: ≈ 64–66 phút, ≈ $1,34.
  - Repo tham chiếu: 40–45 phút trên GPU Ada (khác model và kiến trúc, không có VLM sinh).

### 13.5 `QWEN_INVALID_OUTPUT` — chẩn đoán an toàn
- **Cách chẩn đoán:** trong container chỉ phân loại *cấu trúc* output; văn bản model không bao giờ rời container.
- **Phát hiện:** **18/18** output lỗi (16 INV16 + 2 L600 với v13) là JSON hợp lệ có `classification` = **FIX**, chỉ sai ở **mã evidence ngoài danh sách**: chủ yếu `religious_art` (13/16), ngoài ra `landscape_art`, `typography`, `illustrated_style`, `religious`.
- **Giả thuyết bị bác bỏ:** "trần 220 token" (output lỗi chỉ dài tối đa 60 token); first-pass/straggler (lượt trước: không hiệu quả).
- Parser ứng viên **V2.1 có sẵn của dự án** (`quality_v21.parse_candidate`, opt-in, do PO quản lý) sẽ nhận cả 18 dòng thành FIX, kèm `needs_review=true` và mã `QWEN_EVIDENCE_OMITTED`. **6/6 dòng có nhãn người đều là FIX** (2 với v13, 4 với ứng viên). Bật parser này sẽ đưa coverage của cả hai cấu hình về 549/597.
- **Không kích hoạt:** đây là thay đổi chính sách, PO quyết định. Không tạo nhãn, không tự chuyển thành FIX.
- Retry có mục tiêu: không triển khai. Decode greedy với cùng prompt cho ra cùng output; đổi prompt là thay đổi chính sách.

### 13.6 Media / Recovery (container CPU, mạng thật, `RecoveryMedia` thật, inference giả lập theo độ trễ T4 đo được; 120 dòng khó của job 816; thứ tự ABBA)
| Arm | Lượt đầu | Recovery | Tổng | Phục hồi | Kết quả từng dòng |
|---|---|---|---|---|---|
| A4 (v13: 4 luồng, không gate) | 100,7 s | 424,2 s | **525,0 s** | 27/57 | chuẩn |
| B8 (8 luồng, trần cố định 4/host) | 67,6 s | 299,0 s | 366,6 s | 27/57 | giống hệt |
| C12 (12 luồng, trần cố định 4/host) | 72,5 s | 284,0 s | 356,4 s | 27/57 | giống hệt |
| C12 lặp | 65,8 s | 277,2 s | **343,0 s** | 27/57 | giống hệt |
| B8 lặp | 67,3 s | 299,3 s | 366,6 s | 27/57 | giống hệt |
| A4 lặp | 98,4 s | 431,3 s | 529,7 s | 27/57 | giống hệt |
| **Trung bình ABBA** | A 99,6 s · B 67,5 s · C 69,2 s | A 427,8 s · B 299,2 s · C 280,6 s | **A 527,4 s · B 366,6 s (−30,5%) · C 349,7 s (−33,7%)** | 27/57 mọi arm | |

- **12 luồng + trần cố định 4/host: −33% thời gian media + Recovery.** Mọi arm đều hoàn tất Recovery. Trạng thái, nhãn, mã lỗi và lý do lỗi của từng dòng giống hệt nhau (HTTP_UNAVAILABLE 44, ACCESS_DENIED 35, BYTE_LIMIT 30, FETCH_TIMEOUT 22, SCOPE_BLOCKED 19, SERVER_ERROR 8).
- **Khác thử nghiệm thích ứng đã bị loại:** timeout và 5xx **không bao giờ** làm giảm trần. Chỉ 429 thật mới tạm dừng host, theo `Retry-After` (giới hạn 60 s, mặc định 5 s). Retry-After được đọc chặt: số nguyên ≤ 4 chữ số, tối đa 120 s.
  - Không có 429 nào trong dữ liệu, nên phần 429/Retry-After chỉ được test offline (IMPLEMENTED + test), chưa đo thực tế.
- **Connection pooling:** mỗi arm có 280 kết nối với tổng ≈ 656 giây‑luồng, như nhau ở mọi arm. Thời gian bị chi phối bởi host không phản hồi (timeout kết nối 10 s), nên keep-alive không giúp được phần này.
  - Lợi ích tối đa ước tính ≤ 2–6% (ESTIMATED).
  - Pool sẽ phải nới kiểm tra "mỗi kết nối phân giải lại địa chỉ công khai" trong `production_media`. **Không làm:** lợi nhỏ, rủi ro bảo mật.
- **Worker media/Recovery chỉ dùng CPU (ESTIMATED, không triển khai):**
  - Container CPU (2 core + 4 GiB) tốn ≈ $0,13/giờ theo bảng giá (lượt media 6 arm này: $0,0899 cho ≈ 42 phút ≈ $0,13/giờ theo billing), so với ≈ $0,77/giờ trọn gói cho T4 (billing).
  - Ở job 816 (Recovery chiếm phần lớn 37 phút), tách pha media/Recovery sang CPU có thể giảm khoảng 60–70% chi phí GPU của loại job đó.
  - Cần thêm hàm Modal và đổi giao thức job nền (deploy, kiểm thử Recovery/pause/resume), nên chưa làm.
- **Đã sửa cổng production:** `PC_FAST_HOST_LIMIT` nay dùng **chế độ cố định**, không chia sẻ response. Chế độ thích ứng không còn đường nào kích hoạt từ production.

### 13.7 Hybrid / chuyên gia
- **Router bảo thủ (chỉ FIX, chế độ shadow, trên L600):** định tuyến **0/682 ảnh**, nên tỷ lệ fallback về Qwen là 100% và không thể tăng tốc.
  - Lý do bỏ qua (tập test): có chữ OCR 171, mặt người 60, lớp CLIP 61, CLIP yếu 20, không phải design 27.
  - Không qua cổng calibrate (cần ≥ 100 dòng được định tuyến trên test, cận dưới Wilson ≥ 0,99, người duyệt có tên). Router vẫn tắt.
- **Arm chỉ dùng CV (chỉ để benchmark):** luật một ngưỡng tốt nhất fit trên calibration là `faces > 0 ⇒ PER`. Trên test: Macro‑F1 **0,662** so với **0,907** của Qwen (PER recall 0,41). **Loại.**
- **SigLIP2 / PP‑OCRv6 / BERT‑NER** (theo repo tham chiếu: `google/siglip2-base-patch16-224`, `PP-OCRv6_small`, `dslim/bert-base-NER`): **không đánh giá.**
  - Thêm model thứ năm hoặc thay model cần PO duyệt (AGENTS.md).
  - Router hiện có cho thấy đặc trưng nhanh không đủ an toàn.
  - Ngân sách còn lại không đủ cho một lượt hiệu chuẩn có ý nghĩa.
  - RapidOCR hiện dùng đã là PP‑OCR bản ONNX.
- **Luật PER nhanh:** không có; chính sách cấm suy PER từ mặt người hoặc tên công chúng.

### 13.8 Kỹ thuật từ PRODUCT‑ID‑master (đọc trực tiếp; **không có LICENSE nên không sao chép mã**)
- **Học và đã áp dụng (viết lại độc lập):**
  - Tách luồng tải khỏi luồng model, với hàng đợi sẵn sàng gom batch có thời hạn chờ (repo: 0,2 s; ở đây: `arrival_wait`).
  - Batch cho chuyên gia; checkpoint định kỳ; log từng ảnh.
  - Khử trùng URL.
- **Học nhưng không áp dụng:**
  - Session `requests` theo từng luồng (keep-alive): xem đánh giá pooling ở mục 13.6.
  - Cache cả lỗi tải: sẽ phá Recovery.
  - Luật "tên hoặc mặt người ⇒ PER": trái chính sách.
  - `bench_mark.csv`: là dự đoán của hệ thống khác, không phải nhãn người.
- Repo không dùng VLM sinh. Tốc độ 4.162 dòng trong 40–45 phút đến từ kiến trúc chỉ dùng chuyên gia, không áp dụng được khi phải giữ Qwen làm bộ quyết định.

### 13.9 Tổng hợp quyết định, chi phí, giới hạn
| Hạng mục | Trạng thái |
|---|---|
| fla trên L4 (`PC_FAST_KERNELS=fla`) | **IMPLEMENTED + MEASURED** (−17/−18% trên L4); opt-in, image chỉ thêm lớp khi được yêu cầu |
| bf16 trên L4 (`PC_FAST_PRECISION=bf16`, `PC_MODAL_GPU=L4`) | **IMPLEMENTED + MEASURED**; chất lượng tương đương thống kê; bf16 kèm T4 bị từ chối ngay lúc "Cập nhật AI" |
| threads 24 (`PC_FAST_THREADS=24`) | **IMPLEMENTED + MEASURED** (−20%, cùng container; xác nhận trên 621 dòng) |
| Media 12 luồng + trần cố định 4/host (`PC_FAST_MEDIA_WORKERS=12 PC_FAST_HOST_LIMIT=4`) | **IMPLEMENTED + MEASURED** (−33%, ABBA, Recovery giữ nguyên) |
| Provenance precision | checkpoint ghi `qwen_precision`. **Chữ ký engine giữ nguyên** vì client `inspect_checkpoint` đòi chữ ký gốc; chữ ký khác sẽ khiến client từ chối mọi kết quả bf16. Resume bằng precision khác bị **từ chối**. Engine kiểm precision thật của model đã nạp so với cấu hình |
| Fingerprint | Mới: worker `dbafcdf744d1aa2975f67d328a7dd010b59d07dcdc6ae01d5e8701312e7deb7f`, bundle `d7e2db2e4d17bb9b03b0b029a4b06d424d23d9d45216c021146a376f1a6327f5`. **Vá lỗ hổng:** `fast_v2/setup`, `media`, `precision` (chạy trong worker Modal) nay nằm trong fingerprint. v13 vẫn ở danh sách legacy |
| Chuyển biến Desktop vào worker | **SỬA LỖI TÍCH HỢP:** `PC_FAST_THREADS` trước đây không được đưa vào môi trường image, nên threads 24 không có hiệu lực khi chạy qua Desktop. Nay `FAST_IMAGE_ENV` chuyển BATCH/THREADS/MEDIA_WORKERS/HOST_LIMIT (chỉ 1–32) cùng GPU/precision/kernels; có test subprocess đầu-cuối. Benchmark đặt threads trực tiếp nên số đo không bị ảnh hưởng |
| fp16/fla trên T4, b24, b16, length-aware, CPU 4, router hybrid, CV-only, first-pass | **REJECTED** (số đo ở trên) |
| Parser V2.1 cho output lỗi | **CÓ BẰNG CHỨNG, CHỜ PO** (6/6 đúng theo nhãn người) |
| Cache Triton bền / kernel dựng sẵn (bỏ 62 s JIT) | **IMPLEMENTED (mục 14.4 C)**, opt-in `PC_FAST_TRITON_CACHE=1`; chưa đo trên Modal |
| Worker media chỉ CPU | **ESTIMATED**, cần deploy và đổi giao thức job nền |
| threads 24 trên T4 v13 | **UNVERIFIED** (GPU idle v13 = 9%, trần lợi ≈ 9%) |

**Kiểm thử (chạy một lần sau tích hợp, `python -m pytest -q tests`, Python 3.12 hệ thống):** **473 passed, 2 failed.** Cả hai lỗi đều đã biết và không liên quan đến thay đổi này: (1) `test_local_ui_demo_mode_and_server_protections`: `WinError 10053` khi tải tệp quá cỡ, test chập chờn đã ghi trong báo cáo RC.25; (2) `test_r04_desktop_port_conflict_fallback_and_self_check`: `No module named 'clr_loader'`, vì Python hệ thống thiếu pythonnet. Chạy lại riêng hai module này trong venv RC.25 (`runtime/r25-test-env`): **12/12 passed**. Riêng `tests/perf` + `tests/ui/test_worker_legacy_compat.py`: 152 passed.

**Chi phí Modal phiên này (billing thật, app `pc-c05-r03-v1-bench-final`, từ 18:04):** **$1,6268**, gồm L4 $0,656, T4 $0,397, CPU $0,430, bộ nhớ $0,141, egress $0,003. Còn lại $0,37 trong ngân sách $2,00. Billing theo giờ có thể còn trễ vài phút. Không tính các app chạy trước phiên này: `bench` (15 giờ, $0,16) và `bench-media` (17 giờ, $0,24). App production `pc-c05-r03-v1` không được chạy hay deploy trong phiên. Tất cả app benchmark đã dừng; chỉ còn app production ở trạng thái deployed, không đổi. **Volume snapshot benchmark (chứa ảnh khách hàng) đã xoá**: `modal volume list` chỉ còn `pc-c05-r03-v1-models` và `pc-c05-r03-v1-jobs`. Report từng arm (không chứa ảnh hay văn bản sản phẩm) được giữ ở thư mục tạm cục bộ, không commit.

**Giới hạn còn lại:**
- Một lượt đo cho mỗi cấu hình; biến thiên giữa các container 10–20%.
- Media đóng băng: số GPU không gồm mạng thật; số media dùng inference giả lập.
- Không đo được bộ nhớ đỉnh của container: cgroup chỉ trả giới hạn cấp máy.
- Chưa có phép đo trên Modal production thật với job dài.
- Quality chỉ trên 597 dòng; nhãn PO còn chờ ở 3 dòng.
- JIT 62 s/container.

### 13.10 Cấu hình khuyến nghị và lệnh Desktop
- **Nhanh nhất và rẻ nhất theo số đo (job ≥ ~120 dòng):** L4 + fla + bf16 + b12 + threads 24 + media 12/4.
- **Job nhỏ hoặc cần thận trọng tối đa:** giữ Fast v13 (T4 NF4).
- **Original V2:** không đặt biến nào.

Chạy từ mã nguồn của worktree này (bản cài RC.25 không chứa mã mới). Đóng app đang mở trước, rồi chạy trong PowerShell:
```
cd <thư mục repo>
$env:PYTHONPATH = "src"
$env:PC_ENGINE = "fast"; $env:PC_FAST_BATCH = "12"; $env:PC_FAST_THREADS = "24"
$env:PC_MODAL_GPU = "L4"; $env:PC_FAST_PRECISION = "bf16"; $env:PC_FAST_KERNELS = "fla"
$env:PC_FAST_MEDIA_WORKERS = "12"; $env:PC_FAST_HOST_LIMIT = "4"
.\runtime\r25-build-env\Scripts\python.exe packaging\windows\desktop.py
# Trong app: bấm "Cập nhật AI" (bắt buộc: fingerprint đổi, image thêm lớp fla, GPU đổi sang L4)
```
Kiểm tra trong log worker:
- `PC_FAST_KERNELS` phải chứa `fla.ops.gated_delta_rule`.
- `PC_FAST_SETUP` ghi thời gian setup.
- `PC_FAST_MEDIA` ghi số liệu media.

**Quay lui an toàn:**
1. **Về Fast v13:** mở PowerShell mới chỉ với `PC_ENGINE=fast` và `PC_FAST_BATCH=12`, không đặt `PC_MODAL_GPU`, `PC_FAST_PRECISION`, `PC_FAST_KERNELS`, `PC_FAST_THREADS`, `PC_FAST_MEDIA_WORKERS`, `PC_FAST_HOST_LIMIT`. Bấm "Cập nhật AI": GPU trở về T4 NF4, không còn lớp fla.
2. **Về Original V2:** không đặt biến nào, rồi "Cập nhật AI"; hoặc dùng bản cài RC.25.
3. **Job dở dang:** job bắt đầu bằng NF4 phải hoàn tất bằng NF4. Engine **từ chối** resume bằng bf16 và ngược lại; khi đó quay lại cấu hình cũ, chạy xong rồi mới đổi.
4. **Mã nguồn:** tag `rollback/pre-perf-opt-71ea4db`. Chưa commit gì.

## 14. Chênh lệch benchmark ↔ production trên worker v14 (04/12/2026)

**Nguồn bằng chứng (chỉ đọc; không chạy Modal trả phí, không deploy, không tải model):**
- Checkpoint và summary của 5 job Desktop trong `%LOCALAPPDATA%\ProductClassifierV2\jobs\c05_jobs`.
- Log app production: `modal app logs ap-…(đã ẩn) --since 14h`, chỉ đọc. Từ log chỉ trích các dòng `PC_FAST_*`, các bước `ENV` của image, và đếm mã lỗi `RECOVERY_MEDIA` (không có URL, không có văn bản sản phẩm).
- Bản sao checkpoint/log nằm trong scratchpad của phiên, không đưa vào repo.

### 14.1 Cấu hình thật của từng job (MEASURED)
| Job | Bundle | GPU | Qwen | Kernel GDN | batch / threads / media / host cap | Setup | Elapsed |
|---|---|---|---|---|---|---|---|
| R21 v13 (`c05_026d…`) | `eec2dfa9` | T4 | NF4 | torch fallback (log: *flash-linear-attention is not installed*) | 12 / 14 / 4 / – | 25,2 s | 65,6 s |
| R21 v14 (`c05_5742…`) | `d7e2db2e` | L4 | bf16 (`engines[].qwen_precision`) | fla (`PC_FAST_KERNELS`: `fla.ops.gated_delta_rule.chunk` / `fused_recurrent`) | 12 / 24 / 12 / 4 | 30,7 s | 113,1 s |
| 816 Original V2 RC.25 (`c05_fe50…`) | `f0393884` | T4 | NF4 | torch | 1 / – / 4 / – | 49,2 s | 2.299 s |
| 816 v13 (`c05_7677…`) | `eec2dfa9` | T4 | NF4 | torch | 12 / 14 / 4 / – | 24,7 s | 2.241 s |
| 816 v14 (`c05_87f2…`) | `d7e2db2e` | L4 | bf16 | fla | 12 / 24 / 12 / 4 | 29,0 s | 2.243 s |

- Modal deployment version 14, app `pc-c05-r03-v1`.
- Log build image v14 xác nhận đủ các biến: `PC_ENGINE=fast`, `PC_FAST_BATCH=12`, `PC_FAST_HOST_LIMIT=4`, `PC_FAST_MEDIA_WORKERS=12`, `PC_FAST_THREADS=24`, `PC_MODAL_GPU=L4`, `PC_FAST_PRECISION=bf16`, `PC_FAST_KERNELS=fla`, và lớp `flash-linear-attention 0.6.1` cài bằng `--require-hashes`.
- Image v13 chỉ có `PC_ENGINE=fast` và `PC_FAST_BATCH=12`.
- Pha Recovery thật có dùng bộ lập lịch media đã tối ưu: có dòng log `PC_FAST_MEDIA retry`, và cả hai pha đều bọc `RecoveryMedia` bằng `_accelerated`. **Cấu hình đã có hiệu lực đúng như dự định; khoảng chênh đến từ cấu trúc của đường chạy production (mục 14.3), không phải do sai biến.**

### 14.2 Vì sao L4 chậm hơn ở job nhỏ (R21: 113 s so với 66 s)
**Setup thêm 5,5 s** (log `PC_FAST_SETUP`):

| Bước | v14 (L4) | v13 (T4) |
|---|---|---|
| `verify_overlapped` | 24,0–25,8 s | 21,5 s |
| `qwen_load` | 10,2–13,3 s | 12,2–12,4 s |
| `helpers_load` | 4,1–4,6 s | 2,6–3,0 s |
| `runtime_dependencies` | 3,7–4,2 s | 2,5–3,3 s |

- Kiểm hash SHA‑256 trọng số là đường găng; khác biệt giữa hai loại máy chủ chủ yếu do I/O.
- **Không giảm phần này**: muốn giảm phải bỏ hoặc cache kết quả kiểm hash, tức là hạ kiểm tra toàn vẹn.

**Xử lý thêm ≈ 42 s** (82,4 s so với 40,4 s):
- Cả 21 dòng có `inference_seconds` 66,9–74,0 s (trung vị 70,4 s), trong khi T4 có trung vị 24,8 s: mọi dòng đều chờ batch đầu tiên.
- R21 trên L4 khi đã ấm là 21,5 s (mục 13.4), nên 82,4 − 21,5 ≈ 61 s, khớp với ≈ 62 s JIT đo ở mục 13.4.
- **Nguyên nhân:** mỗi container Modal mới có thư mục cache Triton rỗng. fla 0.6.1 gọi `triton.autotune(..., cache_results=True)` (`fla/utils/env.py`, `FLA_CACHE_RESULTS` mặc định là `1`), nên kết quả autotune và kernel đã biên dịch nằm trong `TRITON_CACHE_DIR` và mất theo container.
- Hệ quả: mỗi job trên L4 trả ≈ 60 s autotune + biên dịch.

**Media R21 trên v14:**
- Log gate ghi 21 lần thử, 1 host, đỉnh 4, chờ gate 38 s.
- Media mỗi dòng 2,9 s so với 0,15 s ở v13, nhưng chạy chồng lên thời gian JIT nên không ảnh hưởng wall.

### 14.3 Vì sao mức −33,7% của Recovery không xuất hiện ở production (816 dòng)
**Số đo thật:**
- Thời gian xử lý (elapsed − setup) gần như là hằng số: Original V2 **2.250 s**, v13 **2.216 s**, v14 **2.214 s**. GPU và engine không ảnh hưởng.
- Nhãn gần như giống nhau ở cả ba: 6 PER / 159–161 FIX / 649–651 FAILED, 165 dòng phục hồi.

**Log pha Recovery của v14:**
- **393 dòng nhưng 513 lượt tải:** 117 dòng bị tải 2–3 lần.
- 288 lượt tải file lớn (stream), trong đó 249 giải mã thành công, nhưng chỉ 165 dòng được phục hồi. Như vậy **84 lượt tải file lớn đã thành công bị bỏ đi rồi tải lại**.
- **164 lượt cuối, liên tục, đều là `MEDIA_SCOPE_BLOCKED`**: `Recovery time budget is exhausted` (`RECOVERY_SECONDS=1800`). Các dòng này thất bại mà không được thử lần nào.
- Pha Recovery kéo dài ≈ 1.847 s (theo dấu thời gian trong log).
- Gate Recovery: 239 lần thử trên 2 host (hai host timeout đã biết), tổng chờ 714 s.

**Trên checkpoint:** thời gian media của các dòng phục hồi được có trung vị 14,4 s (V2), 15,5 s (v13), **41,0 s** (v14). Tức là gấp 2,6 lần khi tăng từ 4 lên 12 luồng, đúng dấu hiệu nhiều luồng xếp hàng sau **một** khoá.

**Nguyên nhân gốc (theo mức ảnh hưởng):**
1. **Bỏ media ở ranh giới cửa sổ (chỉ có ở production).**
   - `modal_background.Run.process` chạy engine theo cửa sổ 120 s / 256 dòng.
   - Khi hết hạn cửa sổ, cả engine V2 lẫn engine fast **chờ các lượt tải đang chạy xong rồi vứt kết quả** (`if not draining: ready.append`) và xoá luôn hàng `ready`. Cửa sổ sau tải lại từ đầu.
   - Một chuỗi Recovery (4 lần thử, chờ 2+8+20 s, timeout kết nối 10 s / đọc 35 s, stream tối đa 90 s) dài ngang hoặc dài hơn phần còn lại của cửa sổ, nên dòng bị làm lại. Dòng nào cần lâu hơn một cửa sổ thì **không bao giờ hoàn tất** cho đến khi ngân sách 1.800 s cạn.
   - Nhiều luồng hơn thì mỗi ranh giới vứt đi nhiều việc hơn, triệt tiêu lợi ích của 12 luồng.
2. **File lớn bị tuần tự hoá.** `_LARGE_MEDIA_SLOT` (khoá toàn tiến trình) giữ suốt cả lúc tải lẫn lúc giải mã, và dòng file lớn được xếp lên đầu thứ tự Recovery. Vì vậy 12 luồng chỉ xếp hàng sau một khoá.
3. **Ngân sách Recovery 1.800 s bị chạm.** Wall bị chốt cứng ở ≈ 1.800 s + phần đuôi với mọi engine, và các dòng cuối không được thử.
4. **Benchmark mục 13.6 không tái hiện đường chạy production:**
   - 120 dòng, chạy một lần với engine 900 s, không có cửa sổ 120 s.
   - Recovery chỉ 57 dòng, sắp theo `row_index`, không theo thứ tự file-lớn-trước / provider như production.
   - Xong trong 280–430 s, dưới xa ngân sách 1.800 s.
   - Mẫu trải trên 22 host, chuỗi dài nhất 37 dòng. Thứ tự Recovery production có chuỗi cùng host dài 33/76/83/46 dòng.
   - Kết luận: benchmark đo được hiệu quả lập lịch, nhưng không phải trong điều kiện có cửa sổ và bị ngân sách chặn như production.

### 14.4 Đã sửa (IMPLEMENTED + test offline; **chưa kiểm trên Modal, UNVERIFIED**)
| # | Sửa | Ở đâu | Bật/tắt | Giữ nguyên |
|---|---|---|---|---|
| A | **Giữ media qua cửa sổ:** media đã tải lúc đang drain (kể cả hàng `ready`) được đưa vào `ready` của cửa sổ kế tiếp thay vì bị vứt. Payload đúng là thứ `load_row` đã trả, nên mỗi dòng chỉ tải một lần. Dòng ngoài cửa sổ mới bị bỏ (bộ nhớ có giới hạn) và sẽ tải lại như trước. Chỉ ở trong bộ nhớ: Pause/Resume/checkpoint không đổi. | `fast_v2/engine.py` (`_dispatch_fast(carry=…)`, `FastConfig.carry_media`) | mặc định bật trong engine fast; `PC_FAST_CARRY=0` để tắt | Engine V2 gốc, schema, chữ ký, checkpoint |
| B | **Tải file lớn song song, giải mã vẫn tuần tự:** tối đa N stream tải cùng lúc, mỗi stream giữ một chỗ trong host gate của host đó. Giải mã full-size vẫn dưới đúng khoá `_LARGE_MEDIA_SLOT` cũ, nên RAM đỉnh khi giải mã không đổi. Đĩa tạm ≤ N × 140 MiB. | `production_recovery.py` (`large_download_slot`, mặc định `None` = phạm vi khoá V2 cũ), `fast_v2/media.py` | `PC_FAST_LARGE_DOWNLOADS` (0–8, mặc định 4 khi đã đặt `PC_FAST_HOST_LIMIT`; `0` = đường tuần tự cũ) | Giới hạn byte/pixel, timeout, retry, eligibility, host scope; đường V2 |
| C | **Cache Triton bền, có phiên bản** (chi tiết bên dưới) | `fast_v2/triton_cache.py`, `modal_background.py` | `PC_FAST_TRITON_CACHE=1`, bắt buộc kèm `PC_FAST_KERNELS=fla`; đặt mà thiếu fla thì "Cập nhật AI" báo lỗi | Kiểm SHA‑256 trọng số (chạy trước khi restore) |

**Không đổi:** `RECOVERY_SECONDS`, `RECOVERY_DELAYS`, thứ tự Recovery (là một phần của `input_sha256` của retry job), điều kiện Recovery, phạm vi host, chính sách, prompt, parser, chữ ký engine, mô hình. Không thêm model, không fine-tune.

**Thiết kế cache Triton (C):**
- **Namespace:** SHA‑256 của phiên bản Triton/torch/fla/fla-core/transformers, CUDA, tên GPU, compute capability và Python. Cache của stack khác không bao giờ được đọc.
- **Generation đánh địa chỉ theo nội dung:** `<key>/gen-<sha256(manifest)>/`. Ghi bằng staging rồi `os.replace`, sau đó đổi con trỏ `current.json` nguyên tử. Giữ 2 generation gần nhất.
- **Restore:** đọc lại và hash lại từng file theo manifest, rồi chép vào thư mục riêng của job (`TRITON_CACHE_DIR` trỏ vào đó, được đặt trước khi nạp model). Bất kỳ sai lệch nào (hash, tên, link, kích thước, số file, generation, key) đều làm **bỏ toàn bộ cache**; job khi đó biên dịch như bình thường.
- **Chỉ lưu sản phẩm biên dịch:** `.cubin`/`.ptx`/IR/`.json` (gồm kết quả autotune). **Không bao giờ lưu hay khôi phục `.so`** (launcher native), để Volume không bao giờ cung cấp mã chạy trên CPU; Triton tự build lại các file này.
- Không bao giờ ném lỗi ra job; log `PC_FAST_TRITON_CACHE restore|publish`.
- **Ranh giới tin cậy:** phát hiện hỏng dữ liệu, ghi dở và lệch phiên bản. Không chống được người đã có quyền ghi Volume (người đó cũng sửa được deployment). Trọng số vẫn được kiểm theo hash đã ghim.

**Ước tính (ESTIMATED, chưa đo):**
- R21 trên L4 khi cache trúng: 113 s → khoảng 50–60 s (bỏ ≈ 60 s JIT). Chi phí build lại launcher `.so` chưa biết.
- 816 dòng: A loại bỏ ≈ 120 lượt tải lặp, B cho phép các lượt tải lớn chạy chồng nhau. Pha Recovery có thể xong trước ngân sách 1.800 s, ước 700–1.000 s, nên cả job khoảng 20–27 phút thay vì 37 phút.
- **Lưu ý:** khi ngân sách không còn bị chạm, 164 dòng trước đây bị cắt sẽ được thử Recovery thật. Số dòng phục hồi có thể khác v13 (≥ 165). Đây là hành vi đúng của Recovery, không phải đổi nhãn: dòng nào không suy luận được vẫn là FAILED, không bao giờ thành FIX.

### 14.5 Chờ media trên CPU (đánh giá; phần khả thi đã làm qua A/B)
- **Hiện trạng:** ở job 816 dòng, pha Recovery chiếm ≈ 1.850 / 2.243 s, nhưng GPU chỉ suy luận cho ≈ 165 dòng. Phần lớn thời gian L4 được tính tiền chỉ để chờ mạng.
- **Phần khả thi không đổi giao thức (đã làm):** A và B giảm thời gian GPU phải chờ.
- **Worker media chỉ dùng CPU thật sự (chưa làm):** cần một hàm Modal CPU mới, chuỗi gọi GPU → CPU → GPU, và đổi giao thức job nền. Client đang theo dõi một `modal_call_id`; còn phải xử lý ledger/receipt/auto-resume, và lưu tạm ảnh khách lên Volume jobs rồi xoá sau job. Việc này cần deploy và kiểm Pause/Resume/Recovery trên Modal thật, nên chưa thể làm an toàn trong phạm vi "không deploy".
- **Lợi ích ước tính sau A/B:** ≈ 0,10–0,15 USD mỗi job kiểu 816 dòng (ESTIMATED). **Đề xuất làm sau khi A/B đã được đo**, như một task riêng có duyệt.

### 14.6 Parser V2.1-strict (đề xuất chính sách, **PO quyết định**, chưa nối vào worker)
**Module:** `src/product_classifier/parser_v21.py`. Có test khẳng định module không được import ở bất kỳ đường worker nào.

**Hợp đồng:**
- **Tương thích ngược:** mọi output V2 chấp nhận cho ra đúng `Assessment` như cũ và không kèm chẩn đoán.
- **Điểm duy nhất chấp nhận thêm là mã evidence ngoài danh sách:**
  - Bỏ mã đó, không ánh xạ hay alias.
  - **Giữ nguyên nhãn PER/FIX của chính Qwen** (không relabel, không mặc định FIX).
  - Buộc `needs_review=true`.
  - Trả mã chẩn đoán rõ ràng `QWEN_EVIDENCE_UNKNOWN` (không thuộc `RECOVERY_CODES`, nên dòng luôn bị đánh dấu cần review và không vào cache phân loại).
- **Schema chặt trên đường phục hồi:**
  - Đúng 4 trường, không trùng khoá, đúng kiểu (bool không được coi là số).
  - `confidence` hữu hạn trong [0, 1]; 1–8 mã evidence dạng `[a-z][a-z0-9_]*`.
  - Không có văn xuôi hay object thứ hai; chỉ chấp nhận các lớp bọc mà V2 đã chấp nhận (một khối `<think>`, một code fence json); output tối đa 4.096 ký tự.
- **Phiên bản:** policy `v2-po-direction-1+parser-v21-strict-1`. Bật parser này phải đổi `engine_signature`, nên checkpoint V2 và V2.1 không thể resume chéo hay trộn lẫn.
- **Điều kiện để bật:** client phải mang lựa chọn policy trong job và `inspect_checkpoint` phải dùng đúng chữ ký đó. Đây là thay đổi giao thức client/worker, nên **không** dùng biến môi trường.

**Bằng chứng:** 18/18 output lỗi đã biết đều đúng dạng này (mục 13.5). Trên 6 dòng có nhãn người, cả 6 đều là FIX, khớp nhãn Qwen. Chưa đánh giá trên tập lớn hơn vì output thô chưa bao giờ rời container.

### 14.7 Fingerprint, tương thích, quay lui
- **Fingerprint mới:** worker `7622da773e5f8727c1167ddd241823239b75505a57d88293728030ebb8e242ca`, bundle `e00b2f6fe731640cd61737ea2bbe0ba914f79c5cbf12e4a77ee6649e767ee5d0`.
- v14 (`dbafcdf7…` → bundle `d7e2db2e…`) đã được đăng ký vào danh sách legacy; v13 và RC.25 vẫn còn trong đó. **Phải "Cập nhật AI"** mới dùng được mã mới.
- `fast_v2/triton_cache` đã nằm trong fingerprint worker.

**Quay lui:**
- **Về hành vi v14:** giữ cấu hình v14, đặt thêm `PC_FAST_CARRY=0` và `PC_FAST_LARGE_DOWNLOADS=0`, không đặt `PC_FAST_TRITON_CACHE`.
- **Fast v13 và Original V2:** như mục 13.10 (không đổi).
- **Xoá cache Triton:** xoá thư mục `triton/` trên Volume `pc-c05-r03-v1-models`. An toàn, vì lần chạy sau chỉ biên dịch lại.

### 14.8 Kiểm thử (local, MEASURED)
- **Baseline trước khi sửa:** 473 passed, 2 failed (hai lỗi đã biết: `clr_loader`, `WinError 10053`).
- **Sau khi sửa (`python -m pytest -q tests`, Python 3.12 hệ thống):** **539 passed, 1 failed**. Lỗi còn lại là `test_r04_desktop_port_conflict_fallback_and_self_check` (`No module named 'clr_loader'`), như baseline. Test chập chờn `WinError 10053` lần này pass. Chạy riêng `tests/ui/test_r04_windows_packaging.py` + `tests/ui/test_local_ui.py` trong `runtime/r25-test-env`: **14/14 passed**.
- **Test mới (đều pass):**
  - `tests/perf/test_production_gaps.py` (8): tái hiện bệnh lý "media chậm hơn cửa sổ không bao giờ xong khi không có carry"; carry chỉ tải 1 lần và cho kết quả giống hệt lượt chạy không có cửa sổ; đường file lớn gốc tuần tự hoàn toàn; đường fast tải song song nhưng giải mã không bao giờ chồng nhau; host gate chặn được stream lớn; cache Triton được nối trước batch đầu và không bao giờ làm hỏng job.
  - `tests/perf/test_triton_cache.py` (12): round-trip; không lưu `.so`, link hay tên lạ; 5 kiểu sửa đổi trái phép đều bị từ chối và để lại thư mục sạch; key tách theo stack; prune; chỉ bật khi opt-in; không ném lỗi.
  - `tests/perf/test_parser_v21.py` (44).
  - Thêm 1 test chuyển biến môi trường image.
- **Test cũ điều chỉnh có lý do, không nới lỏng:** `test_production_hook_uses_the_measured_fixed_gate` thêm `large_downloads` và kiểm cả `0`/giá trị lỗi; pin fingerprint cập nhật đúng quy trình và thêm kiểm tra v14 còn trong danh sách legacy.
- **Suite Modal background / Recovery / serialization + `tests/perf`** chạy với cấu hình fast production (`PC_ENGINE=fast PC_FAST_HOST_LIMIT=4 PC_FAST_MEDIA_WORKERS=12 PC_FAST_THREADS=24`): pass (sau khi cập nhật test hook ở trên).

### 14.9 Kiểm chứng tối thiểu đề xuất (**cần duyệt chi phí + "Cập nhật AI"**; không chạy lại 816 dòng)
**Chi phí:** ESTIMATED ≤ 0,30 USD theo giá L4 ≈ 0,80 USD/giờ, trần 25 phút GPU.

**Cấu hình** (PowerShell, đóng app trước):
```
cd <thư mục repo>
$env:PYTHONPATH = "src"
$env:PC_ENGINE = "fast"; $env:PC_FAST_BATCH = "12"; $env:PC_FAST_THREADS = "24"
$env:PC_MODAL_GPU = "L4"; $env:PC_FAST_PRECISION = "bf16"; $env:PC_FAST_KERNELS = "fla"
$env:PC_FAST_MEDIA_WORKERS = "12"; $env:PC_FAST_HOST_LIMIT = "4"
$env:PC_FAST_TRITON_CACHE = "1"   # tuỳ chọn mới; PC_FAST_CARRY/PC_FAST_LARGE_DOWNLOADS dùng mặc định
.\runtime\r25-build-env\Scripts\python.exe packaging\windows\desktop.py
# Trong app: "Cập nhật AI" (fingerprint đổi).
```

**Các bước:**
1. **R21 lạnh rồi ấm** (merged_designs, dòng 4380–4400), chạy hai lần liên tiếp:
   - Lần 1: log phải có `PC_FAST_TRITON_CACHE restore {"status": "empty"}` rồi `publish {"status": "published"}`.
   - Lần 2: phải có `restore {"status": "restored", ...}`.
   - Kỳ vọng: thời gian xử lý (elapsed − setup) của lần 2 giảm ≈ 50–60 s so với lần 1. Nhãn 21/21 giống trước.
2. **Recovery nhỏ:** Failed.csv dòng **265–324** (60 dòng; với v13/v14: 59 dòng đủ điều kiện Recovery, 27 phục hồi, 32 thất bại).
   - Lấy log app, kiểm tra:
     - (a) số bản ghi `RECOVERY_MEDIA` có `"phase": "recovery"` bằng số dòng duy nhất (không tải lặp);
     - (b) không có chuỗi `MEDIA_SCOPE_BLOCKED` cuối pha (ngân sách không cạn);
     - (c) `PC_FAST_MEDIA retry` có `large_streams > 0` và `large_downloads = 4`.
   - So với v14 cùng 60 dòng, cùng thời điểm: PER/FIX của các dòng đã có nhãn không đổi; số dòng phục hồi ≥ 27; thời gian pha Recovery giảm.
   - Nếu cần đối chứng trong cùng điều kiện mạng: chạy thêm một lượt với `PC_FAST_CARRY=0` và `PC_FAST_LARGE_DOWNLOADS=0`, rồi "Cập nhật AI".

**Lệnh đọc log (miễn phí, chỉ đọc):**
```
$env:PYTHONIOENCODING = "utf-8"
modal app logs pc-c05-r03-v1 --since 2h --tail 20000 > logs.txt
Select-String -Path logs.txt -Pattern "PC_FAST_SETUP|PC_FAST_KERNELS|PC_FAST_MEDIA|PC_FAST_TRITON_CACHE"
```

### 14.10 Giới hạn và rủi ro còn lại
- Toàn bộ sửa đổi A/B/C mới chỉ được test offline, chưa chạy trên GPU/Modal thật.
- Chưa biết cache có trúng 100% không: key autotune của fla phụ thuộc shape; shape mới vẫn sẽ autotune một lần rồi được lưu.
- Tải lớn song song làm tăng đĩa tạm (≤ 560 MiB) và băng thông. RAM khi giải mã không tăng.
- Chỉ 429 thật mới tạm dừng host (như mục 13.6). Luồng stream lớn chỉ chiếm slot gate, không tạo tín hiệu 429.
- Ước tính 20–27 phút cho job 816 dòng phụ thuộc tỷ lệ tải/giải mã của file lớn, và tỷ lệ này chưa đo được tách riêng.

## 15. Intelligent Recovery và độ trễ của dòng thường trên worker v15 (04/12/2026)

**Nguồn bằng chứng (chỉ đọc; không chạy Modal trả phí, không deploy, không tải model):**
- 7 job Desktop trong `%LOCALAPPDATA%\ProductClassifierV2\jobs\c05_jobs`.
- `modal app logs pc-c05-r03-v1 --since 5h --timestamps` (chỉ đọc).
- `modal volume get pc-c05-r03-v1-jobs <job>/background/{state.json,retry-0.sqlite3}` của job 816 dòng v15. Đọc miễn phí, không ghi gì lên Volume. Đây là checkpoint pha retry, nơi lưu cả các dòng Recovery thất bại mà bản merge cục bộ không giữ.
- Bản sao nằm trong scratchpad của phiên và đã xoá sau khi phân tích.
- Báo cáo không ghi URL, host khách hay văn bản sản phẩm, chỉ ghi số tổng hợp.

### 15.1 Dòng thời gian thật của v15 (MEASURED, theo timestamp log)
| Job | Setup | Restore cache Triton | Pha thường | Pha Recovery | Tổng (Desktop) | Worker wall |
|---|---|---|---|---|---|---|
| R21 v13 T4 (`c05_026d…`) | 25,2 s | – | 40,4 s | – | 65,6 s | 72,0 s |
| R21 v14 L4 (`c05_5742…`) | 30,7 s | – | 82,4 s | – | 113,1 s | 127,8 s |
| R21 v15 L4 (`c05_ea40…`) | 31,9 s | `empty` 0,01 s (**lạnh**: lần đầu sau deploy) | ≈ 83 s | – | 114,1 s | 122,2 s |
| 816 v14 (`c05_87f2…`) | 29,0 s | – | 471 s | **1.824 s** | 2.243 s | 2.329 s |
| 816 v15 (`c05_ee80…`) | 29,8 s + **40,5 s restore** = 70,1 s | `restored` 584 file / 28 MB | 402 s | **1.400 s** | 1.815 s | 1.883 s |

- **R21 v15 là lượt chạy lạnh.** Log ghi `PC_FAST_TRITON_CACHE restore {"status": "empty"}` rồi `publish 584 files`. Kết quả 114 s gần bằng v14 (113 s) là đúng kỳ vọng cho lượt lạnh. **Chưa từng có lượt R21 ấm.** Job ấm duy nhất là job 816 dòng, và chính job đó trả 40,5 s để restore.
- Nhờ A/B của mục 14, pha Recovery giảm từ 1.824 s xuống 1.400 s (−23%) và pha thường từ 471 s xuống 402 s.
- Pha Recovery không bị cắt bởi ngân sách nữa: không có `MEDIA_SCOPE_BLOCKED` do hết giờ. Mỗi dòng chỉ có 1 bản ghi Recovery, và 192 lượt stream ứng với đúng 192 dòng file lớn.
- Nhãn: 6 PER / 167 FIX / 643 FAILED, phục hồi 171 dòng; v13 phục hồi 165, v14 phục hồi 165.
  - **+7** là các dòng rewrite trước đây bị cắt vì hết ngân sách; nay được thử và phục hồi.
  - **−1** là một dòng file lớn đã tải và giải mã được nhưng Qwen trả `QWEN_INVALID_OUTPUT`. Dòng này thuộc nhóm parser V2.1 ở mục 14.6, không phải lỗi media.

### 15.2 Recovery: nguyên nhân, hiệu quả và lãng phí (MEASURED)
Bảng dưới phân nhóm 395 dòng đủ điều kiện Recovery theo **mã lỗi ban đầu**: lấy từ bản ghi `RECOVERY_MEDIA` của pha thường, ghép với checkpoint retry. Cột "Đã phục hồi" tính trên cùng tập dòng ở cả bốn lần chạy production.

| Nguyên nhân ban đầu | Dòng | Đã phục hồi: V2 / v13 / v14 / v15 | Media mỗi dòng ở Recovery v15 (p50) | Tổng thời gian luồng media |
|---|---|---|---|---|
| BYTE_LIMIT | 168 | 145 / 145 / 145 / 144 | 21,9 s | 3.469 s |
| BYTE_LIMIT + HTTP_ACCESS_DENIED | 24 | 20 / 20 / 20 / 20 | 29,1 s | 684 s |
| HTTP_ACCESS_DENIED + MEDIA_SCOPE_BLOCKED (rewrite) | 7 | 0 / 0 / 0 / **7** | 1,1 s | 7 s |
| HTTP_SERVER_ERROR (5xx) | 31 (+2) | **0 / 0 / 0 / 0** | 31,8 s (= 30 s back-off + 4 lượt) | 985 s |
| FETCH_TIMEOUT | 80 | **0 / 0 / 0 / 0** | 100,6 s | **8.603 s** |
| MEDIA_SCOPE_BLOCKED → rewrite trả 403 | 83 | **0 / 0 / 0 / 0** | 0,1 s | 10 s |

- **Thời điểm (v15):**
  - Lần phục hồi file lớn cuối cùng ở giây 382 của pha.
  - Từ giây 382 đến ≈ 1.283 (≈ **900 s L4**) không phục hồi thêm dòng nào.
  - 7 dòng rewrite rẻ (mỗi dòng ~1 s) phục hồi ở cuối pha (giây 1.283–1.384), vì chúng nằm sau toàn bộ chuỗi timeout trong thứ tự Recovery.
  - Cả 80 dòng FETCH_TIMEOUT đều trên **một** host, và cả 31 dòng 5xx đều trên **một** host.
- **Số lần thử, phân biệt đo và suy ra:**
  - **MEASURED:** gate Recovery ghi 728 lượt (gồm 192 slot stream lớn), `large_wait_seconds` = 471,7 s, chờ gate cộng dồn 2.944 s thời gian luồng.
  - Log từng dòng chỉ cho biết kết quả của dòng, **không** cho biết số lần thử mạng.
  - **DERIVED, không phải đo theo dòng:** 536 lượt không phải stream khớp đúng lịch V2 = 31×4 (5xx, retryable) + 85×1 (403, không retry) + 7×1 + 80×4 (timeout) = 536. Bản replay ở 15.5 cũng tái hiện đúng 728 lượt.
- **Reuse:** `dedup hits = 0` vì v15 cố ý tắt dedup (`dedup_bytes=0`), không phải vì không có trùng lặp.
  - Có trùng lặp thật: 395 nguồn Recovery nhưng chỉ có 362 nguồn khác nhau.
  - **192 lượt stream lớn chỉ ứng với 164 nguồn khác nhau, tức 28 lượt tải 20–140 MB bị lặp.**
  - Đầu vào 816 dòng có 33 URL design và 10 thumbnail trùng; đầu vào 4.409 dòng có 232 và 118.
- **Ghi chú về log:** 7 dòng phục hồi thành công mà không có mã lỗi thì không in `RECOVERY_MEDIA`. Vì vậy log chỉ có 388/395 dòng, và không thể dùng log làm sổ cái. Ledger mới ghi mọi dòng.

### 15.3 Đã triển khai: Intelligent Recovery (IMPLEMENTED + test offline; **chưa đo trên Modal**)
| Thành phần | Ở đâu | Mặc định | Bật/tắt |
|---|---|---|---|
| **Ledger Recovery** theo dòng, nguồn (ref sha256, không có URL), nguyên nhân, chiến lược (`fetch`/`stream`), số lần thử thật của vòng retry, `shared`, kết quả và lý do. Lưu trong `state.json` của job nền ở mỗi checkpoint retry, nên sống qua Pause/Resume và thay container. Log `PC_RECOVERY_LEDGER` (tổng hợp) và các trường mới trong `RECOVERY_MEDIA`. | `fast_v2/recovery.py`, hook trong `production_recovery.py`, `modal_background.py` | bật trong engine fast (chỉ ghi nhận) | không áp dụng cho V2 |
| **Policy `adaptive`** (xem bảng ngay dưới) | như trên | **tắt** (`full` = lịch V2 nguyên vẹn) | `PC_RECOVERY_POLICY=adaptive` |
| **Kế hoạch Recovery đóng băng** (`recovery_plan`: policy + thứ tự) ghi lần đầu khi Recovery bắt đầu. Resume luôn tiếp tục đúng retry job đó, kể cả khi env đổi. Job đã vào Recovery trên worker cũ giữ thứ tự cũ. | `modal_background.py` | bật trong engine fast | – |
| **Reuse trong phạm vi job:** URL đã duyệt trùng nhau dùng chung một lượt tải. Fetch thường chia sẻ bytes (single-flight, `DedupFetcher`). Stream lớn chia sẻ trang đã giải mã và thu nhỏ (`DecodedReuse`, giới hạn byte). Mỗi dòng nhận **bản sao riêng** và được phân loại riêng. Lỗi không bao giờ được chia sẻ. | `fast_v2/media.py` | **tắt** | `PC_FAST_REUSE_MB=64/128/256/512` |
| Phân biệt **hết ngân sách thời gian** (`RECOVERY_BUDGET`) và **hoãn có chủ đích** (`RECOVERY_DEFERRED`) với lỗi mạng hay lỗi scope. Đây là exception con của đúng exception cũ, nên mã log của V2 và hành vi retry không đổi. | `production_recovery.py` | – | – |

**Policy `adaptive` (dựa trên bảng 15.2):**
- **Thứ tự:** file lớn trước, rồi rewrite cùng host (rẻ, đã có 7 dòng phục hồi), rồi các lỗi tạm thời khác, timeout cuối cùng.
- **Ngân sách số lần thử theo nguyên nhân ban đầu:**
  - BYTE_LIMIT/stream: 4, không đổi;
  - 429: 4, không đổi;
  - 5xx và lỗi kết nối: 2 (back-off 2 s);
  - timeout: 1 lần thử thêm, không back-off;
  - rewrite: 1;
  - nguyên nhân không rõ (state cũ): 4.
- **Cầu dao theo host (chỉ trong một pass):** sau 6 timeout trên cùng host mà host đó chưa có lần thành công nào, các nguồn khác cùng host có nguyên nhân timeout/5xx sẽ được **hoãn** (`HOST_CIRCUIT`), không tốn lượt mạng. Một lần thành công bất kỳ trên host là đóng cầu dao. Cầu dao không lưu và không chia sẻ giữa các job (không blacklist). Không bao giờ áp dụng cho stream file lớn.
- **Ngân sách cộng dồn qua Resume:** nguồn tạm thời đã tiêu hết ngân sách ở lượt trước được hoãn (`ATTEMPTS_EXHAUSTED`). Nguồn đã từng thành công thì luôn được tải lại, vì media không được lưu.
- **Không bỏ qua media thay thế:** hoãn tính theo từng nguồn, nên thumbnail hay design khác của cùng dòng vẫn được thử (có test).
- **Kết quả theo tập:**
  - `resolved`: đã có phân loại bền trong checkpoint retry; Resume không làm lại.
  - `deferred` (`TRANSIENT_EXHAUSTED` / `HOST_CIRCUIT` / `ATTEMPTS_EXHAUSTED` / `TIME_BUDGET`): đưa vào danh sách `manual_retry`.
  - `failed`: lỗi vĩnh viễn như 403, 404 hay giới hạn pixel.
  - `blocked`: chặn vì scope hoặc redirect.
- **Thử lại thủ công:** dòng bị hoãn vẫn là FAILED và nằm trong Failed export như trước. Tạo job mới từ Failed.csv (tuỳ chọn kèm `PC_RECOVERY_POLICY=full`) sẽ thử lại với ledger mới.
  - **Hạn chế:** chưa có nút "thử lại các dòng bị hoãn" trong cùng job, vì việc đó cần đổi giao thức client/worker. Đây là task riêng.

**Không đổi:** V2 gốc (không có ledger, plan hay causes trong state; có test), Fast v13/v14/v15 khi không đặt biến mới, `RECOVERY_SECONDS`, `RECOVERY_DELAYS`, điều kiện Recovery, phạm vi host, nhãn, prompt, parser, chữ ký engine, 5 export, checkpoint client và job bundle (vẫn là `e00b2f6f…`).

### 15.4 Độ trễ dòng thường: cache Triton
**Profile 40,46 s:**
- 584 file / 28 MB nghĩa là ≈ 69 ms mỗi file (DERIVED). Ghi cùng lượng file ra Volume khi publish chỉ mất ≈ 3 s (timestamp log).
- Đo cục bộ với 584 file / 28 MB: đọc + hash + ghi lại theo kiểu từng file mất 0,45 s.
- **Kết luận:** chi phí nằm ở độ trễ mở hoặc đọc từng file trên Volume models, không phải ở số byte hay CPU.

**Đã sửa (IMPLEMENTED):**
- **Định dạng 2**: mỗi generation chỉ là `bundle.bin` + `manifest.json`.
- **Restore:**
  - một lượt đọc bundle;
  - kiểm sha256 của bundle;
  - kiểm các file ghép khít đúng kích thước bundle;
  - kiểm sha256 từng file trong bộ nhớ;
  - kiểm lại tên (2 cấp, đuôi cho phép, không `..`, không `.so`) và đường dẫn đích nằm trong thư mục riêng;
  - rồi mới ghi ra đĩa.
- **Đo cục bộ:** restore 584 file / 28 MB mất **0,53–0,57 s** (đọc 0,013–0,04 s, verify 0,05 s, ghi 0,43–0,50 s trên Windows).
- **Publish:**
  - bỏ qua khi nội dung trùng với bản đã restore, kể cả khi worker khác publish;
  - báo `new_files` (số kernel job này phải biên dịch, tức số cache miss);
  - ghi provenance (`worker_bundle`, thời điểm) vào manifest để audit. Provenance không phải neo tin cậy; ranh giới tin cậy như 14.4.
- **Lỗi đã sửa:** `_read_bounded` cấp phát nguyên 64 MiB cho mỗi file nhỏ. Đo cục bộ, việc này chiếm 12,4 s trong 12,7 s publish. Phần còn lại của publish trên Windows là chi phí `open` do quét on-access của máy local.
- Định dạng 2 dùng **namespace mới**, nên job đầu tiên sau khi "Cập nhật AI" là job lạnh (biên dịch ≈ 60 s một lần). Namespace định dạng 1 cũ không còn được đọc và có thể xoá tay (`triton/<key cũ>` trên Volume models).
- **Ước tính (ESTIMATED):** restore trên Modal 1–3 s thay vì 40,5 s.

**Vì sao cache vẫn tăng (+99 file ở mỗi pha của job ấm):**
- Mã nguồn fla 0.6.1 có một họ kernel autotune với khoá chứa `B` (batch size), và `fused_recurrent` không tắt specialization theo `B`.
- Mỗi kích thước batch mới (1…12) vì vậy autotune và biên dịch thêm một lần. Với `T`, fla đã dùng `do_not_specialize`, nên độ dài chuỗi không gây biên dịch lại.
- **Kỳ vọng:** cache bão hoà sau vài job. `new_files` cho thấy khi nào điều đó xảy ra. **Không** pad batch, vì làm vậy sẽ đổi numerics.

### 15.5 Kiểm chứng theo cơ chế production (replay có cửa sổ, ESTIMATED)
`verification/perf/recovery_replay.py`:
- **Dùng code thật:** `RecoveryMedia` (pass đầu tạo eligibility và causes, pass retry với vòng retry thật), engine fast với carry, cửa sổ 120 s, gate cố định 4/host, 4 luồng tải lớn kèm giải mã tuần tự, ledger và policy.
- **Tổng hợp:** URL, transport và model.
- **Đầu vào** là số liệu đo ở 15.2: số dòng theo nguyên nhân, mức tập trung host, tỷ lệ phục hồi.
- **Thời gian mỗi lượt thử** hiệu chỉnh theo throughput thật: stream ≈ 7 s + giải mã 0,8 s; lượt timeout ≈ 10,9 s; 5xx 0,45 s.

| Policy | Wall Recovery ước tính (2 lần, nén ×60 / ×30) | Lượt qua gate | Dòng phục hồi media | Mất hoặc trùng dòng | Tối đa lượt tải mỗi dòng |
|---|---|---|---|---|---|
| `full` (= v15) | 1.542 / 1.537 s (production thật: 1.400 s, mô hình chậm hơn +10%) | **728** (= production 728) | 172 | 0 | 1 |
| `adaptive` | **428 / 438 s** | 363 | 172 (giống hệt) | 0 | 1 |

- Ước tính cho production: pha Recovery khoảng **390–440 s** thay vì 1.400 s.
- Job 816 dòng ước tính khoảng **14–15 phút** thay vì 30m15s, gồm setup ≈ 31 s (có bundle), pha thường ≈ 400 s và Recovery ≈ 420 s.
- **ESTIMATED, chưa đo.** Đặc biệt, tỷ lệ phục hồi thật của 5xx và timeout khi chỉ thử 1–2 lần thì chỉ đo được trên Modal. Dữ liệu 4 lần chạy cho thấy 0% với cả 4 lần thử.

### 15.6 causal_conv1d trên L4 (đánh giá; **chưa triển khai**)
- **Hiện trạng:** log v15 `PC_FAST_KERNELS` cho thấy `causal_conv1d_fn` được bind vào chính `transformers.models.qwen3_5.modeling_qwen3_5`, tức đường PyTorch dự phòng.
- **(a) Gói `causal-conv1d` (CUDA):** không có wheel ghim sẵn cho torch 2.11 + cu130. Muốn dùng phải build bằng nvcc trong image, hoặc tải wheel ngoài; cả hai cần duyệt chuỗi cung ứng. → Không làm.
- **(b) Kernel Triton `fla.modules.causal_conv1d` (fla 0.6.1, đã có trong image):**
  - Layout khác: `[B, T, D]` so với lời gọi `[B, D, T]` của transformers.
  - Có đường decode riêng (`causal_conv1d_update`).
  - Cần adapter, numerics khác (phải kiểm lại nhãn và đổi chữ ký engine), và thêm JIT Triton.
  - → Chỉ làm sau khi đo.
- **(c) Gói `kernels` của Hub tải mã nhị phân lúc chạy:** từ chối, vì là mã không ghim.
- **Lợi ích dự kiến nhỏ:** conv depthwise kích thước 4 chỉ chiếm phần nhỏ so với GDN, attention và MLP. **UNVERIFIED.**
- **Bước tiếp theo:** đo bằng `torch.profiler` tỷ lệ thời gian của `aten::conv1d` / `causal_conv1d_update` trong một batch R21 ấm trên L4 (cần duyệt chi phí). Chỉ khi tỷ lệ này ≥ 5% mới làm (b).

### 15.7 So sánh cấu hình cho job nhỏ (R21), mục tiêu thấp hơn v13 (66 s)
| Cấu hình | Số liệu có | Ước tính R21 ấm (Desktop) |
|---|---|---|
| T4 v13 (NF4, torch) | **MEASURED 65,6 s** (setup 25,2 s) | – |
| L4 bf16 **không** fla | L600 MEASURED 94,9 s so với fla 78,8 s (mục 13.2); không có JIT Triton | ≈ 31 + 26 + 7 ≈ **64 s** (ESTIMATED) |
| L4 bf16 + fla + cache định dạng 2 | R21 media đóng băng 21,5 s (mục 13.4); setup L4 30,7–31,9 s | ≈ 31 + 2 + 21,5 + 7 ≈ **62 s** (ESTIMATED; lượt lạnh ≈ 114 s) |

- Setup trên L4 chậm hơn T4 khoảng 6 s. Đường găng là kiểm SHA‑256 trọng số (`verify_overlapped` 24–26 s), đã chạy song song với lúc nạp model. **Phần này giữ nguyên**, vì muốn giảm phải hạ kiểm tra toàn vẹn.
- Vì vậy với job rất nhỏ, L4 chỉ có thể nhỉnh hơn v13 vài giây, kể cả khi cache ấm. **Chưa đủ bằng chứng để đổi khuyến nghị cho job nhỏ.** Phải đo theo 15.9.

### 15.8 Fingerprint, tương thích, quay lui
- **Fingerprint:** worker mới `a57964bb048e88f2d1426163dea16c42dae463e28bfed3d942b89c86a408d4ec`. Job bundle **không đổi** (`e00b2f6f…`): mục 15 chỉ sửa module phía Modal, nên job chuẩn bị trên v15, kể cả job đang tạm dừng, vẫn hợp lệ trên cả hai worker.
- v15 (`7622da77…`) đã được thêm vào danh sách legacy; v13 và v14 vẫn còn. `fast_v2/recovery` đã nằm trong fingerprint.
- **Quay lui:**
  - **Về hành vi v15:** không đặt `PC_RECOVERY_POLICY` và `PC_FAST_REUSE_MB` (mặc định `full` và `0`). Cache Triton thì dùng định dạng 2, đường đọc định dạng 1 không còn. Muốn đúng nhị phân v15, dùng bản deploy v15.
  - **Fast v13 và Original V2:** như mục 13.10 và 14.7.
- Mọi thay đổi code cần **"Cập nhật AI"** (deploy) mới có hiệu lực.

### 15.9 Kiểm chứng tối thiểu đề xuất (**cần duyệt chi phí + "Cập nhật AI"**; không chạy lại 816 hay 4.409 dòng)
**Chi phí:** ESTIMATED ≤ 0,40 USD (L4 ≈ 0,80 USD/giờ; trần ≈ 30 phút GPU cho cả 4 bước).

```
cd <thư mục repo>
$env:PYTHONPATH = "src"
$env:PC_ENGINE = "fast"; $env:PC_FAST_BATCH = "12"; $env:PC_FAST_THREADS = "24"
$env:PC_MODAL_GPU = "L4"; $env:PC_FAST_PRECISION = "bf16"; $env:PC_FAST_KERNELS = "fla"
$env:PC_FAST_MEDIA_WORKERS = "12"; $env:PC_FAST_HOST_LIMIT = "4"; $env:PC_FAST_TRITON_CACHE = "1"
$env:PC_RECOVERY_POLICY = "adaptive"; $env:PC_FAST_REUSE_MB = "256"
.\runtime\r25-build-env\Scripts\python.exe packaging\windows\desktop.py
# Trong app: "Cập nhật AI".
```

1. **R21 (merged_designs 4380–4400) chạy 2 lần liên tiếp.**
   - Lần 1: `restore {"status": "empty"}` (namespace định dạng 2 mới).
   - Lần 2: `restore {"status": "restored", "read_seconds": …}` với `seconds` < 3, và `publish` có `new_files` nhỏ.
   - Nhãn 21/21 FIX. So "Tổng (Desktop)" của lần 2 với 65,6 s.
2. **Mẫu hỗn hợp có Recovery:** Failed.csv dòng **276–355** (80 dòng). Theo v15, mẫu có 20 file lớn, 31 lỗi 5xx, 10 timeout cùng host, 7 rewrite phục hồi được và 12 dòng ngoài Recovery.
   - Kiểm `PC_RECOVERY_LEDGER`: `HOST_CIRCUIT` cho 4 trong 10 timeout, 5xx 2 lần thử mỗi dòng, `manual_retry` liệt kê các dòng bị hoãn.
   - Kiểm `PC_FAST_MEDIA retry` → `large_reuse.hits`.
   - Nhãn PER/FIX phải giống v15 trên cùng các dòng (v15: 27 dòng phục hồi trong mẫu này).
3. **(Tuỳ chọn) Pause/Resume thật trên mẫu 2:** bấm Tạm dừng khi đang Recovery rồi Tiếp tục. `state.json` phải giữ `recovery_plan` và ledger cộng dồn, không mất hay trùng dòng.
4. **(Tuỳ chọn) L4 bf16 không fla trên R21:** bỏ `PC_FAST_KERNELS` và `PC_FAST_TRITON_CACHE`, "Cập nhật AI", rồi chạy 1 lần để hoàn tất bảng 15.7.

**Đọc log (miễn phí, chỉ đọc):**
```
$env:PYTHONIOENCODING = "utf-8"
modal app logs pc-c05-r03-v1 --since 2h --tail 20000 --timestamps > logs.txt
Select-String -Path logs.txt -Pattern "PC_FAST_SETUP|PC_FAST_TRITON_CACHE|PC_FAST_MEDIA|PC_RECOVERY_LEDGER"
```

**Khuyến nghị cấu hình:**
- **Ngay bây giờ (đã đo):** cấu hình v15 với cache Triton định dạng 2 cho job lớn. Giữ `PC_RECOVERY_POLICY=full` và `PC_FAST_REUSE_MB=0` cho tới khi bước 2 xác nhận.
- **Sau bước 2 (nếu đạt):** thêm `PC_RECOVERY_POLICY=adaptive` và `PC_FAST_REUSE_MB=256`.
- **Job nhỏ:** T4 v13 vẫn là cấu hình nhanh nhất đã đo, cho tới khi bước 1 và 4 có số.

### 15.10 Kiểm thử (local, MEASURED)
- **Suite đầy đủ** (`python -m pytest -q tests`, lần chạy cuối): **560 passed, 1 failed**. Lỗi còn lại là `test_r04_desktop_port_conflict_fallback_and_self_check` (`clr_loader`, thiếu trong Python hệ thống), có từ baseline. Test đó pass trong `runtime/r25-test-env`: `test_r04_windows_packaging` + `test_local_ui` + `test_rc25_desktop_edition` + `test_worker_legacy_compat` = **39/39 passed**.
- **Suite Modal background / Recovery / serialization + `tests/perf`:**
  - với env v15 (`PC_ENGINE=fast PC_FAST_HOST_LIMIT=4 PC_FAST_MEDIA_WORKERS=12 PC_FAST_THREADS=24`): **259 passed**;
  - thêm `PC_RECOVERY_POLICY=adaptive`: toàn bộ test parity background V2 vẫn pass (33/33), tức cùng kết quả với fixture V2;
  - thêm `PC_FAST_REUSE_MB`: chỉ khác số lượt tải (3 dòng trùng URL chỉ còn 1 lượt), nhãn và dòng không đổi.
- **Test mới:**
  - `tests/perf/test_recovery_ledger.py` (12):
    - lịch `full` khớp hệt V2 và không có ledger thì log giữ nguyên từng byte;
    - ngân sách theo nguyên nhân;
    - cầu dao: hoãn đúng host và nguyên nhân, đóng lại sau khi có thành công, không áp dụng cho stream, vẫn thử media thay thế;
    - phân biệt hết ngân sách;
    - cộng dồn qua Resume, nguồn đã thành công không bị hoãn;
    - thứ tự;
    - reuse single-flight với bản sao riêng, lỗi không chia sẻ, giới hạn byte.
  - `tests/perf/test_recovery_background.py` (3): job nền thật, có cửa sổ, Pause sau pha thường, đổi env rồi Resume. Kiểm plan đóng băng, ledger `resolved`, 1 lượt Recovery, không mất hay trùng dòng, đủ 5 export, nhãn bằng V2, state của V2 không đổi.
  - `tests/perf/test_triton_cache.py`: định dạng 2 với 9 kiểu sửa đổi trái phép (bundle, manifest, con trỏ, định dạng cũ, `.so`, `../`, tiling, thiếu file, cắt cụt) và provenance.
  - Test env image cho `PC_RECOVERY_POLICY` / `PC_FAST_REUSE_MB`.
- **Test cũ điều chỉnh có lý do:** hook `_accelerated` thêm `reuse_bytes` (mặc định 0); pin fingerprint cập nhật đúng quy trình và thêm kiểm tra v15 legacy.

### 15.11 Giới hạn và rủi ro
- Policy `adaptive` thử timeout và 5xx ít lần hơn. Bằng chứng 4/4 lần chạy là 0% phục hồi, nhưng nếu host đó hồi phục sau này thì dòng phải thử lại bằng job mới; không mất dữ liệu.
- Cầu dao dùng ngưỡng cố định 6, chưa hiệu chỉnh trên Modal.
- Reuse tăng RAM tối đa bằng `PC_FAST_REUSE_MB` (trang đã thu nhỏ hoặc bytes). Hãy giữ ≤ 256.
- Bản replay là mô hình: mô hình `full` chậm hơn production 10%, và phần tiết kiệm của `adaptive` giả định timeout vẫn kéo dài ~11 s mỗi lượt.
- Chưa có lượt R21 ấm nào được đo. Mức 1–3 s cho restore định dạng 2 trên Modal là ước tính.
- Cache Triton vẫn biên dịch thêm cho mỗi batch size mới cho tới khi bão hoà.

## 16. Sự cố Tạm dừng / Tiếp tục / Cập nhật AI bị khóa chéo (job#1)

Mục này chỉ bổ sung; các mục 1-15 giữ nguyên từng byte. Phạm vi: chỉ phía máy khách (client). Không triển khai Modal, không chạy GPU, không commit, không push. Fingerprint worker **không đổi** (`a57964bb...`, bundle `e00b2f6f...`) nên không cần deploy lại để có bản sửa.

### 16.1 Sự cố

Job Desktop `job#1` (worker "main v15", dòng 4380-4400, 21 dòng) được bấm chạy trước khi Cập nhật AI, rồi bị tạm dừng: trạng thái INTERRUPTED/PARTIAL, đã xác minh 0/21. Bấm Tiếp tục báo "lỗi kỹ thuật" chung chung; bấm Cập nhật AI bị chặn vì "đang có phiên tạm dừng". Hai đường thoát cùng bị đóng nên người dùng kẹt.

### 16.2 Bằng chứng (chỉ đọc)

- `job.json`: state PARTIAL, attempt 1, `modal_background` = 1, bundle `e00b2f6f...` (đúng bundle của v15).
- `result-a1.zip/summary.json`: outcome PARTIAL, processed 0, stop_reason SAFE_PAUSE, `runtime` = `{"initialized": false}` (dừng trước khi nạp model: checkpoint rỗng).
- Modal Volume: `<job>/a2` không tồn tại, tức Resume **chưa từng tới Modal**; không có lượt trả phí nào bị tạo ra. Lỗi nằm hoàn toàn ở client.
- Truy vết git theo từng commit: chỉ worker **v6** (`2e89ace6...`, trước commit `b452ecc`) thiếu bản sửa "Resume từ checkpoint rỗng". v7 (`6f19bf40...`) và mọi worker sau đó đều nhận được.

### 16.3 Nguyên nhân gốc (3 lớp)

1. **Chốt Resume quá rộng** (`production.py`): chặn Resume từ checkpoint rỗng với *mọi* worker "legacy" (`transport.legacy_worker`), trong khi chỉ v6 mới cần chặn. v15 là worker hợp lệ nên bị từ chối oan, với thông điệp "hãy chạy lại phiên mới".
2. **Thông điệp bị nuốt** (`humanize_error_vi`): câu tiếng Việt do chính client viết không nằm trong danh sách mẫu nên bị thay bằng "đã xảy ra lỗi kỹ thuật", người dùng không biết phải làm gì.
3. **Khóa chéo**: khi Cập nhật AI, `deployment_version` đổi nên job PARTIAL không còn khớp kết nối (không Resume được nữa), nhưng chốt cục bộ (`RESUMABLE_JOB_SCOPE_LOCKED`) và chốt từ xa (`_assert_update_idle`, outcome PARTIAL) vẫn coi nó là "có thể tiếp tục" và chặn cập nhật vĩnh viễn. Không có thao tác nào để từ bỏ phiên một cách an toàn.

### 16.4 Các bản sửa

| # | Thay đổi | Tệp |
|---|---|---|
| A | Chốt Resume chỉ áp cho fingerprint đã biết là thiếu bản sửa (`WORKERS_WITHOUT_EMPTY_CHECKPOINT_RESUME` = {v6}); worker legacy *không xác định* vẫn bị từ chối (không đoán). Thông điệp nêu rõ cách xử lý. | `production.py`, `user_messages.py` |
| B | Câu thông điệp do client viết (danh sách trong `user_messages.py`) được hiển thị nguyên văn; lỗi lạ vẫn ra thông điệp chung, không rò URL/đường dẫn. | `ui_backend.py` |
| C | **Bỏ phiên** có xác nhận: phải gõ đúng mã phiên. Chỉ ghi tệp phụ `abandoned.json` trong thư mục job (ghi nguyên tử); `job.json`, input, bundle, mọi `result-aN.zip` giữ nguyên từng byte nên kết quả đã lưu vẫn xem/xuất được. Chỉ áp cho job đã dừng; job đang chạy/UNKNOWN phải Theo dõi trước. Bản ghi gắn với `attempt` và `input_sha256`, tự mất hiệu lực nếu job đi tiếp. Không cần kết nối đúng deployment, nên vẫn bỏ được sau khi deployment đã bị thay. **Mở lại phiên** hoàn tác (đổi tên tệp, không xóa, giữ lịch sử). API: `POST /api/engine/abandon/<id>`, `/api/engine/reopen/<id>`, body chỉ nhận `confirm_job_id`. | `production.py`, `ui_backend.py`, `local_ui.py`, `ui_assets/*` |
| D | Chốt từ xa `_assert_update_idle` bỏ qua một job PARTIAL chỉ khi phiên đã bỏ **khớp chính xác** biên nhận của Modal: lượt mới nhất = lượt đã bỏ, cùng `input_sha256`. Mọi luật về lượt đang chạy/xếp hàng/UNKNOWN/biên nhận thiếu không đổi. Đây là kiểm chứng chứ không phải bỏ qua kiểm tra tương thích. | `modal_onboarding.py`, `ui_backend.py` |
| E | Chốt cục bộ bỏ qua job đã bỏ; thông điệp khóa nói rõ job nào và hai lối thoát (Tiếp tục hoặc Bỏ phiên). Job đã bỏ không bao giờ bị tự động nối lại khi khởi động. | `ui_backend.py`, `local_ui.py`, `app.js` |

Giữ nguyên: bốn mô hình, chính sách PER/FIX, ground truth, mọi tối ưu hiệu năng RC.25 và mục 1-15, fingerprint worker.

### 16.5 Kiểm thử

- Tệp mới `tests/ui/test_interrupted_job_deadlock.py` (14 test): tái hiện đúng sự cố (checkpoint rỗng + v15 phải Resume được và hoàn tất 6/6 dòng); v6 và worker không xác định vẫn bị từ chối bằng thông điệp rõ; xác nhận sai (rỗng/sai/hoa-thường/thừa trường) không đổi gì; byte của mọi tệp job không đổi sau khi bỏ; bỏ lặp lại là idempotent; Resume job đã bỏ bị từ chối; mở lại rồi Resume hoàn tất; bản ghi cũ bị bỏ qua khi `attempt`/`input`/`job_id`/`version` lệch; chốt từ xa chặn khi chưa bỏ, cho qua khi khớp, vẫn chặn khi lệch lượt/đầu vào/khi còn container chạy; HTTP end-to-end và coordinator không tự nối lại job đã bỏ.
- `tests/ui/test_modal_update_flow.py` thêm 3 kịch bản end-to-end: chưa bỏ -> chặn trước khi tạo setup (HTTP 400) kèm gợi ý "Bỏ phiên"; đã bỏ -> Cập nhật AI hoàn tất, lịch sử job còn nguyên; đã bỏ nhưng lượt trên Modal không khớp -> vẫn chặn.
- Đối chứng âm: ép lại hành vi cũ thì test sự cố FAIL; với bản sửa thì PASS.
- Toàn bộ `tests`: 577 pass, 1 fail. Lỗi duy nhất là `test_r04_desktop_port_conflict_fallback_and_self_check` (đã biết từ trước, thiếu mô-đun trong môi trường mặc định; pass 3/3 trong `runtime/r25-test-env`). Một lần chạy đầy đủ trước đó có thêm `test_http_onboarding_blocks_raw_tokens_...` fail, nhưng pass khi chạy riêng, cùng tệp và ở lần chạy đầy đủ kế tiếp; chưa xác định được nguyên nhân (nghi chập chờn về thời gian), chưa được xem là đã giải quyết.
- Đã sửa 1 test bảo vệ: `test_desktop_edition_does_not_touch_worker_or_ui_sources` so UI với working tree, nay so tại commit Desktop Edition `236f259` (đúng mục đích "commit đóng gói không đụng UI", giống phần `src` ngay trên nó), vì sự cố này cần đổi UI hợp lệ. Cần người duyệt xác nhận thay đổi này.

### 16.6 Giới hạn và rủi ro

- Bản sửa nằm ở client: phải chạy bản ứng dụng mới (build lại Desktop hoặc chạy từ mã nguồn) mới có hiệu lực; chưa build/đóng gói.
- "Bỏ phiên" là quyết định cục bộ của người vận hành trên máy này. Máy khác cùng workspace không thấy bản ghi, nhưng chốt từ xa vẫn kiểm chứng với biên nhận Modal nên không thể mở khóa sai lượt.
- Cập nhật AI khi đang có job bị bỏ nhưng Modal lại ghi nhận một lượt mới hơn cho job đó vẫn bị chặn (an toàn, có test).
- Chưa kiểm thử với Modal thật; mọi kiểm thử là offline với SDK giả. Chưa thử giao diện trong cửa sổ Desktop thật (chỉ kiểm cú pháp JS và API).

### 16.7 Cách xử lý job#1 (người dùng quyết định)

Cả hai cách đều giữ nguyên lịch sử, thông tin đăng nhập và dữ liệu khác. Cách 1 tốn chi phí Modal (chạy GPU); cách 2 chỉ tốn khi chạy lại.

1. Tiếp tục trên v15 (không cần Cập nhật AI): mở bản ứng dụng đã sửa -> Lịch sử -> job -> Tiếp tục phiên.
2. Hoặc: Bỏ phiên (gõ mã `job#1`) -> Cập nhật AI -> chạy lại dòng 4380-4400 từ cùng tệp. Job cũ vẫn xem được, 0 dòng đã xác minh nên không mất kết quả nào.


## 17. Độ trễ thấp trên L4 cho job nhỏ (05/12/2026)

Mục tiêu: thời gian Desktop của R21 (merged_designs 4380–4400) trên L4 < 60 s, tốt nhất 30–45 s. Không giấu chi phí khởi động, biên dịch hay kiểm tra ra ngoài khoảng đo, không đổi policy, không giảm kiểm tra toàn vẹn. GPU chính là L4; **không** đề xuất quay về T4.

**Trạng thái:** đã cài đặt và kiểm thử local; **chưa** deploy, chưa chạy Modal trả phí, chưa commit. Mọi tối ưu mới đều **opt-in** (mặc định tắt = hành vi v16).

### 17.1 Hồ sơ độ trễ v16 R21 (MEASURED, log Modal + checkpoint, chỉ đọc)
Job `job#2`, L4, bf16 + fla, 21/21 FIX, 0 FAILED. Desktop `elapsed_seconds` = 113,2 s (tính từ lúc worker bắt đầu, gồm setup).

| Giai đoạn | Thời gian | Ghi chú |
|---|---|---|
| Khởi động container (trước worker) | ≈ 23 s | Không nằm trong 113,2 s (worker wall 124,9 s) |
| `prepare` (gói, helper OCR/YuNet) | 4,3 s | MEASURED |
| `helpers_load` / `qwen_load` | 4,18 s / 11,44 s | Chạy song song với kiểm hash |
| `verify_overlapped` (SHA-256 9,9 GB) | **25,85 s** | **Đường găng của setup.** Shard 5,33 GB đọc tuần tự ≈ 0,22 GB/s từ Volume: chờ I/O, không phải chờ băm |
| Tổng setup | 30,6 s | = prepare + max(load, verify) |
| Cache Triton | `restore empty` → publish 584 file | Job đầu với namespace định dạng 2; biên dịch/autotune ≈ 59 s (ESTIMATED từ chênh lệch thời gian) |
| Batch GPU | 4 / 12 / 5 | Media và feature chỉ bắt đầu **sau** toàn bộ setup, nên batch đầu chỉ có 4 dòng |

Job tiếp theo (816 dòng, cùng stack) `restore` **1,51 s** (584 file) và cache hiện có 749 file. Khóa cache theo phiên bản stack + GPU, không theo worker, nên deploy mới với cùng stack **vẫn dùng được cache này**.

**Kết luận nút thắt (theo thứ tự):**
1. Biên dịch Triton ở job lạnh đầu tiên (≈ 59 s, một lần cho mỗi stack; đã trả xong trên v16).
2. Kiểm hash bị giới hạn bởi một luồng đọc tuần tự (25,85 s).
3. Feature CPU chờ setup xong mới chạy, dẫn tới 3 lượt GPU thay vì 2.
4. Container khởi động lạnh (≈ 23 s, ngoài số Desktop).

### 17.2 Đã cài đặt (opt-in, cùng kiểm tra, chỉ đổi lịch chạy)
1. **`PC_FAST_VERIFY_READERS` = 0 | 2–16** (`fast_v2/staged.py: read_ahead`):
   - nhiều luồng đọc trước theo thứ tự (khối 16 MiB, giới hạn `2 × readers` khối trong RAM) cho **một** bộ băm;
   - cùng byte, cùng digest, cùng token đã ghim (`production_worker._verify_hf_file(blocks=…)`); đường mặc định gọi đúng như cũ;
   - tệp dài thêm sau khi lấy kích thước vẫn được đọc hết, nên chỉ có thể lệch chứ không thể "đạt nhờ bỏ sót";
   - khi trọng số đã có trong Volume, hash bắt đầu **song song với `prepare`**; CLIP (0,6 GB) được kiểm trước.
2. **`PC_FAST_EARLY_FEATURES` = 1** (setup theo giai đoạn):
   - `fast_load` trả về khi helper đã nạp và **hash CLIP đã khớp**; Qwen là `DeferredQwen`, chỉ dùng được sau khi nạp xong, **mọi** hash (gồm Qwen) khớp, cache Triton restore xong và `cuda.synchronize`;
   - media + OCR/face/CLIP chạy trong lúc Qwen nạp; batcher chờ Qwen sẵn sàng rồi mới lấy batch, nên batch đầu **đầy** (R21: 12 + 9, hai lượt GPU);
   - engine chặn: không ghi **dòng nào** trước khi Qwen qua mọi kiểm tra; lỗi hash / nạp / precision → job FAILED, 0 dòng (đã test);
   - `setup_seconds` và `model_initialization_seconds` kéo dài tới lúc Qwen dùng được, không phải lúc helper xong (không giấu chi phí);
   - chỉ một GPU; runtime 2 GPU và prompt candidate giữ đường cũ.
3. **Telemetry `PC_FAST_BATCHES`** (luôn bật, chỉ ghi log): mỗi batch (32 batch đầu mỗi cửa sổ) có thời điểm, kích thước, số giây và số file kernel mới biên dịch trong batch; thêm `ready_seconds`. Không ảnh hưởng lịch hay kết quả.
4. **`PC_FAST_WARM_REUSE` = 1** + **`PC_MODAL_WARM_SECONDS`** ∈ {10, 30, 60, 120, 180, 300}:
   - container còn ấm giữ runtime đã nạp **và đã kiểm** cho lần gọi sau; khóa gồm bundle job + toàn bộ biến `PC_*` + cấu hình runtime;
   - chỉ lưu sau lần gọi **thành công**; lỗi nào cũng xóa; vẫn kiểm `resume_runtime`;
   - **không** dùng lại kết quả phân loại nào;
   - chi phí GPU rảnh bị chặn bởi cửa sổ đã chọn (mặc định 10 s như cũ). Không phải GPU chạy liên tục.
5. **`PC_MODAL_CPU`** ∈ {2, 4, 8} (mặc định 2): số vCPU của worker nền, cho OCR/face/CLIP khi chạy song song với nạp mô hình. Chưa đo.
6. **`modal_background`:** ở chế độ staged, Triton restore cũng chạy song song và được join trước khi Qwen dùng được; log `PC_FAST_STAGED`. Batcher báo lỗi setup gốc (không phải "batcher closed") cho mọi request.

### 17.3 Đã xét và từ chối
| Ý tưởng | Lý do |
|---|---|
| Modal Memory Snapshot | Bộ nhớ 8 GiB < 9,9 GB trọng số. Snapshot GPU còn alpha. Khôi phục từ snapshot sẽ bỏ qua kiểm hash theo từng container. Cần đổi sang hàm dạng class |
| Prewarm Triton khi deploy | Chỉ chuyển chi phí biên dịch ra ngoài khoảng đo. Cache định dạng 2 đã giải quyết đúng cách (trả một lần, có provenance) |
| Gói `causal_conv1d` | Phụ thuộc mới phải build/tải. Phần decode dùng fallback torch nhỏ (ESTIMATED) |
| CUDA graphs / `torch.compile` | Rủi ro cao với Qwen3.5 + fla + batch thay đổi. Thêm thời gian biên dịch lạnh |
| Pad batch về kích thước cố định | Tốn tính toán thừa để tránh vài lần biên dịch đã được cache |
| `min_containers ≥ 1` | GPU rảnh liên tục, bị cấm |
| Dùng lại kết quả của job trước | Bị cấm, sai bản chất benchmark |
| Bỏ / lấy mẫu kiểm hash | Vi phạm đảm bảo toàn vẹn mô hình |

### 17.4 Ước tính lạnh / ấm (ESTIMATED; số MEASURED duy nhất là v16 ở 17.1)
Giả định: Volume cho ≥ 0,7 GB/s khi đọc song song (chưa đo), cache Triton đã có (MEASURED: có), 2 lượt GPU sau khi Qwen sẵn sàng ≈ 18–22 s.

| Kịch bản R21 trên L4 | Desktop `elapsed` |
|---|---|
| v16, Triton lạnh (MEASURED) | 113,2 s |
| v16, Triton ấm (ESTIMATED, chưa từng đo) | ≈ 61 s |
| Mới: readers 8 + staged, container lạnh, Triton ấm | **≈ 34–42 s** (Qwen sẵn sàng ≈ 16–20 s) |
| Như trên nhưng Volume đọc song song không nhanh hơn | ≈ 48–55 s (chỉ còn lợi từ staged) |
| Mới + warm reuse, job thứ hai trong cửa sổ | ≈ 20–25 s, không có 23 s khởi động container |
| Stack mới (Triton lạnh, một lần) | cộng ≈ 59 s cho job đầu |

### 17.5 Cấu hình L4 khuyến nghị
- **Đã đo:** v16 (bf16 + fla, batch 12, threads 24, media 12/4, Triton cache).
- **Khuyến nghị thử (cần benchmark ở 17.7):** v16 + `PC_FAST_VERIFY_READERS=8` + `PC_FAST_EARLY_FEATURES=1`.
- **Tùy chọn:** `PC_FAST_WARM_REUSE=1` + `PC_MODAL_WARM_SECONDS=120` cho đợt chạy nhiều job nhỏ liên tiếp; `PC_MODAL_CPU=4`.

```
cd <thư mục repo>
$env:PYTHONPATH = "src"
$env:PC_ENGINE = "fast"; $env:PC_FAST_BATCH = "12"; $env:PC_FAST_THREADS = "24"
$env:PC_MODAL_GPU = "L4"; $env:PC_FAST_PRECISION = "bf16"; $env:PC_FAST_KERNELS = "fla"
$env:PC_FAST_MEDIA_WORKERS = "12"; $env:PC_FAST_HOST_LIMIT = "4"; $env:PC_FAST_TRITON_CACHE = "1"
$env:PC_FAST_VERIFY_READERS = "8"; $env:PC_FAST_EARLY_FEATURES = "1"
# tuỳ chọn: $env:PC_FAST_WARM_REUSE = "1"; $env:PC_MODAL_WARM_SECONDS = "120"; $env:PC_MODAL_CPU = "4"
# giữ nguyên lựa chọn Recovery đang dùng (ví dụ $env:PC_RECOVERY_POLICY = "adaptive"; $env:PC_FAST_REUSE_MB = "256")
.\runtime\r25-build-env\Scripts\python.exe packaging\windows\desktop.py
# Trong app: "Cập nhật AI" (bắt buộc để thay đổi có hiệu lực).
```

### 17.6 Fingerprint, tương thích, quay lui
- Worker mới: `a01c373270ec10fa35060b4af32f8c4c1d0bf3f5903c97bd57d2fd19c7b6947a`.
- Job bundle mới: `4b96da487a9a5a1cc4d82520c4ae5bac544fdd71eed809b874ab3920cd198aa3`. Bundle **đổi** vì engine, batching và `production_worker` thuộc bundle, và có thêm `fast_v2/staged`.
- v16 (`a57964bb…` → bundle `e00b2f6f…`) đã vào danh sách legacy; v13–v15 vẫn còn.
- **Quan trọng:** worker so bundle của job với mã đã cài. Job chuẩn bị trên v16, kể cả job **đang tạm dừng**, chỉ chạy tiếp trên v16. Trước khi "Cập nhật AI", hãy cho các job đó chạy xong hoặc dùng **Bỏ phiên** (mục 16), rồi chạy lại phần còn thiếu.
- **Quay lui hành vi:** bỏ 5 biến mới (mặc định 0 / 0 / 0 / 10 s / 2 CPU) rồi "Cập nhật AI". Đường mã khi đó giống v16: đọc tuần tự 1 MiB, setup trước feature, không giữ runtime. Telemetry vẫn bật. Muốn đúng nhị phân v16 thì deploy lại mã v16.

### 17.7 Kế hoạch benchmark tối thiểu (**cần duyệt chi phí + "Cập nhật AI"**)
Chi phí ESTIMATED **≤ 1 USD** (L4 ≈ 0,80 USD/giờ; mỗi R21 ≈ 2–3 phút GPU kể cả khởi động; mẫu hỗn hợp ≈ 6–10 phút; trần tổng ≈ 60 phút GPU). Không chạy 816 hay toàn bộ dữ liệu.

| Bước | Deploy | Chạy | Ghi lại |
|---|---|---|---|
| A. Baseline v16 | mã mới, **5 biến mới tắt** (= hành vi v16) | R21 × 2, cách nhau > 10 s | elapsed, setup, `PC_FAST_SETUP`, `PC_FAST_BATCHES`, restore |
| B. Tối ưu | + `READERS=8`, `EARLY_FEATURES=1` | R21 × 2 | như A + `PC_FAST_STAGED`; `verify_overlapped` phải < 25 s |
| C. Warm reuse | B + `WARM_REUSE=1`, `WARM_SECONDS=120` | R21 × 2 trong vòng 120 s | lần 2 phải có `"warm_reuse": 1.0` |
| D. bf16 không fla | B nhưng bỏ `PC_FAST_KERNELS` | R21 × 1 | so inference với B |
| E. Hỗn hợp PER/FIX | cấu hình tốt nhất | Failed.csv dòng 276–355 (80 dòng, có Recovery) | nhãn từng dòng giống v16, ledger Recovery, 5 export |

Tiêu chí đạt:
- **R21:** 21/21 FIX, 0 FAILED ở mọi bước; nhãn từng dòng giống hệt nhau giữa A–D.
- **Mẫu E:** nhãn của các dòng đã phân loại giống v16.

Đọc log miễn phí:
```
$env:PYTHONIOENCODING = "utf-8"
modal app logs pc-c05-r03-v1 --since 2h --tail 20000 --timestamps > logs.txt
Select-String -Path logs.txt -Pattern "PC_FAST_SETUP|PC_FAST_STAGED|PC_FAST_BATCHES|PC_FAST_TRITON_CACHE|PC_RECOVERY_LEDGER"
```

### 17.8 Kiểm thử (local)
- `tests/perf/test_l4_latency.py` mới, 40 test; chạy 5 lần liên tiếp, đều pass. Phạm vi:
  - read-ahead đúng từng byte (nhiều kích thước, 2/4/16 luồng, tệp dài thêm);
  - kiểm hash với read-ahead trên cùng fixture HF (repo / xet): lệch 1 bit hay tệp dài hơn đều bị bắt;
  - kiểm giá trị env;
  - staged: feature chạy trước khi Qwen có, batch đầu 12, kết quả giống engine thường, lỗi hash / nạp / precision → FAILED và 0 dòng, `setup_seconds` gồm thời gian chờ Qwen;
  - batcher chờ và lan lỗi gốc;
  - telemetry đếm kernel;
  - đường background mặc định gọi đúng như cũ;
  - warm reuse cần opt-in, đổi cấu hình thì nạp lại, xóa khi lỗi;
  - lựa chọn deploy có kiểm giá trị.
- `tests/perf` + `tests/parity/test_modal_background.py`: 276 passed. UI compat / RC.25 / update flow / deadlock: 52 passed.
- Test cũ điều chỉnh: chỉ pin fingerprint (thêm kiểm v16 legacy, bundle mới).
- **Suite đầy đủ** (`python -m pytest -q -p no:cacheprovider tests`): **617 passed, 1 failed**. Lỗi còn lại là `test_r04_desktop_port_conflict_fallback_and_self_check` (thiếu `clr_loader` trong Python hệ thống), có từ baseline. Trong `runtime/r25-test-env`: `test_r04_windows_packaging` + `test_worker_legacy_compat` + `test_rc25_desktop_edition` = **28/28 passed**.

### 17.9 Giới hạn và rủi ro
- Mọi số ở 17.4 là ESTIMATED. Băng thông đọc song song của Modal Volume chưa đo. Nếu không tăng thì chỉ còn lợi từ staged (≈ 8–10 s).
- Đọc song song cạnh tranh I/O với `qwen_load` (đọc cùng tệp). Lượt đọc sau có thể nhờ page cache, nhưng giới hạn bộ nhớ 8 GiB có thể làm mất lợi ích đó.
- Staged chạy luồng nạp Qwen nền. Nếu helper lỗi, job FAILED nhưng luồng nền vẫn nạp tới khi container dừng.
- Batch kích thước mới vẫn có thể biên dịch thêm vài kernel (xem `new_kernel_files` trong `PC_FAST_BATCHES`).
- Warm reuse giữ GPU tối đa `PC_MODAL_WARM_SECONDS` sau mỗi job (≈ 0,027 USD cho 120 s), và chỉ có ích khi job tiếp theo tới trong cửa sổ đó.
- Đổi bundle: xem 17.6, phải xử lý các job v16 đang dở trước khi cập nhật.


## 18. Vì sao Intelligent Recovery chưa rút ngắn thời gian production (job#3, 05/12/2026)

Phạm vi: chỉ điều tra bằng bản ghi sản xuất và log Modal chỉ đọc. Không chạy Modal trả phí, không deploy, không tải mô hình, không commit. Cấu hình R21 54,1 s (job `job#4`) được giữ nguyên.

### 18.1 Kết luận
1. **Chính sách `adaptive` chưa từng chạy.** Worker v17 chạy `PC_RECOVERY_POLICY=full` và `PC_FAST_REUSE_MB=0`. Hai biến này được "đóng" vào image Modal lúc deploy; image v17 được build lúc 01:53 với `full` / `0`, và **không có lần build nào sau đó** cho tới hết job 816 dòng (02:32).
2. **Có lỗi lan truyền cấu hình (đã xác nhận bằng mã và log).** Fingerprint worker chỉ băm mã nguồn, không băm biến môi trường. Đổi biến mà không đổi mã thì fingerprint giữ nguyên, nên "Cập nhật AI" không được phép chạy (`UPDATE_NOT_REQUIRED`) và image cũ tiếp tục chạy. Không có thông báo nào cho người dùng.
3. **Thời gian 29 phút là đúng với `full`.** Hai lần chạy `full` (v16 và v17) cho kết quả gần như trùng nhau từng chỉ số. Ước tính 14–15 phút của mục 15.5 **chưa bị bác bỏ**, vì chưa được thử.

### 18.2 Bằng chứng (MEASURED, đều chỉ đọc)
| Bằng chứng | Nguồn | Giá trị |
|---|---|---|
| Biến môi trường của image v17 | Log build Modal, 01:53:41 | `PC_RECOVERY_POLICY=full`, `PC_FAST_REUSE_MB=0`, cùng `PC_FAST_EARLY_FEATURES=1`, `PC_FAST_VERIFY_READERS=8` (bước 14–17) |
| Số lần build image | Log Modal 4 giờ | 00:22 (v16) và 01:53 (v17). Không có lần nào trong 01:53–02:32 |
| Job 816 dòng được tạo | `job.json` | 02:01:14, `deployment_version` 17, bundle `4b96da48…` |
| Desktop khởi động lại | `desktop.log` | 01:51:25 (trước deploy), **02:00:31 (sau deploy, trước job)**. Không dòng log nào về cấu hình |
| Chính sách ghi trong ledger | `PC_RECOVERY_LEDGER` 02:32:04 | `"policy": "full"` |
| Reuse | `PC_FAST_MEDIA retry` | `"large_reuse": null` (reuse tắt) |
| Cầu dao host | Log Modal | `HOST_CIRCUIT` xuất hiện **0 lần** |

Giới hạn của bằng chứng: Desktop lúc 02:00:31 có được mở với biến `adaptive` / 256 hay không thì **không có bản ghi nào**. Điều đã chứng minh là cấu hình của worker.

### 18.3 Cơ chế lỗi
- `worker_compatibility_sha256()` chỉ băm tệp nguồn (`production.py`). Biến môi trường không nằm trong đó.
- `ui_backend` chỉ cho phép `update_ai` khi `readiness_state == WORKER_VERSION_MISMATCH`; `update_existing_worker` ném `UPDATE_NOT_REQUIRED` khi fingerprint khớp. Cả hai đều chỉ nhìn fingerprint mã.
- Biến được đóng vào image lúc `_deploy_packaged_app` nạp lại `modal_app_entry` bằng môi trường **của tiến trình Desktop tại thời điểm đó**. Mở lại Desktop với biến mới mà không deploy lại thì không có tác dụng gì với worker.
- Bẫy phụ: mọi biến chỉ có hiệu lực khi `PC_ENGINE=fast`, và giá trị lạ (ví dụ `PC_FAST_REUSE_MB=300`) bị bỏ qua **âm thầm**.

### 18.4 So sánh `full` (v16) với `full` (v17) và `adaptive` (chưa có số đo)
| Chỉ số | v16 | v17 (hiệu lực = `full`) | `adaptive` thực tế |
|---|---|---|---|
| Thời gian tổng (Desktop) | 29m14s (1.754 s) | 29m26s (1.766 s) | **chưa chạy** |
| Setup | 31,9 s | 24,7 s | |
| `FETCH_TIMEOUT` (lượt thử / dòng) | 320 / 80 | 320 / 80 | |
| `HTTP_SERVER_ERROR` (lượt thử / dòng) | 124 / 31 | 124 / 31 | |
| `BYTE_LIMIT` (lượt thử / dòng) | 192 / 192 | 193 / 192 | |
| `MEDIA_SCOPE_BLOCKED` (lượt thử / dòng) | 90 / 90 | 90 / 90 | |
| Dòng bị hoãn (`TRANSIENT_EXHAUSTED`) | 111 | 111 | |
| Kích hoạt cầu dao `HOST_CIRCUIT` | 0 | 0 | |
| Lượt qua host gate (thường + retry) | 1.126 + 726 | 1.126 + 727 | |
| `large_reuse` | null | null | |
| Dòng đã phục hồi (stream + rewrite) | 164 + 7 | 164 + 7 | |
| Kết quả cuối (PER / FIX / FAILED) | 5 / 168 / 643 | 6 / 168 / 642 | |

### 18.5 Phân rã pha Recovery của v17 (MEASURED từ thời điểm log; DERIVED cho phần tính)
Pha Recovery kéo dài khoảng 1.485 s (thước đo theo sự kiện `RECOVERY_MEDIA`).

| Giai đoạn (giây từ đầu Recovery) | Nội dung | Thời lượng |
|---|---|---|
| 0 – 430 | Stream file lớn (`BYTE_LIMIT`, 192 dòng; 165 phục hồi) | ≈ 430 s |
| 444 – 527 | 5xx: 31 dòng × 4 lượt (backoff 2/8/20 s) | ≈ 83 s |
| 576 – 1.485 | **Timeout: 79–80 dòng × 4 lượt, cùng một host, cổng 4 luồng** | **≈ 909 s (61% pha)** |
| 1.307 – 1.413 | Rewrite http→https (83 bị 403, 7 phục hồi) | ≈ vài giây mỗi lượt |

- 316–320 lượt timeout chia cho 4 luồng cùng host ≈ 79 lượt tuần tự × ~11,5 s ≈ 909 s, khớp mô hình 10,9 s/lượt của mục 15.5.
- **Mô hình `full` của mục 15.5 dự đoán 1.537–1.542 s; production đo 1.317 (v16) và 1.485 s (v17).** Mô hình lệch +3,5% đến +17%, nên phần dự đoán `adaptive` của nó không bị mâu thuẫn bởi dữ liệu này.
- **Với đúng tải này, nếu `adaptive` thực sự chạy (ESTIMATED, suy ra từ số đo ở trên):** timeout còn 1 lượt/dòng và cầu dao đóng sau 6 lượt thất bại không có thành công (cả 80 dòng cùng một host); 5xx còn 2 lượt; stream không đổi. Recovery khoảng 430 + 40 + 25 ≈ **500 s**; cả job khoảng 25 + 340 + 500 ≈ **865 s ≈ 14,5 phút** (chưa tính ≈ 23 s khởi động container). Khớp ước tính 14–15 phút của mục 15.5.
- Điều **chưa biết**: tỷ lệ phục hồi khi chỉ thử 1–2 lần. Các lần chạy `full` đều cho 0% với 4 lượt, nên rủi ro mất dòng thấp, nhưng phải đo.

### 18.6 Bản sửa: xác thực cấu hình khi deploy
- **`deploy_config.py` (mới, thuần, không phụ thuộc SDK):** một định nghĩa duy nhất cho "biến nào được đóng vào image và giá trị nào hợp lệ". `modal_app_entry` dùng lại nó (tên và giá trị `_FAST_ENV`, `FAST_IMAGE_ENV` giữ nguyên). Module tính digest SHA-256 của đúng mapping được đóng, và `describe()` báo biến nào đang bị bỏ qua cùng lý do.
- **Image:** nhúng thêm `PC_DEPLOY_CONFIG_SHA256` chỉ khi `PC_ENGINE=fast`. Image mặc định không đổi.
- **Probe phía worker:** `check_connection_scope(..., expected_config_sha256=None)`. Lệnh gọi 2 và 3 tham số hành xử y hệt trước đây; digest chỉ được kiểm khi được yêu cầu và luôn đi kèm fingerprint worker.
- **Cập nhật AI:** nếu mã trùng nhưng digest khác, **deploy** thay vì `UPDATE_NOT_REQUIRED`; sau deploy kiểm lại digest và báo lỗi rõ nếu image không nhận cấu hình. Chỉ báo `UPDATE_NOT_REQUIRED` khi cả mã lẫn cấu hình khớp.
- **Kết nối:** `connect.check()` so digest khi Desktop có cấu hình tường minh. Lệch thì dùng mã `WORKER_VERSION_MISMATCH` (nên luồng Cập nhật AI hiện có tự áp dụng) kèm chi tiết tiếng Việt nêu tên biến và biến bị bỏ qua. Kết nối `reconcile_only` (chỉ quan sát job đã có) không bị chặn.
- **Không so sánh khi Desktop không có cấu hình tường minh** (không `PC_ENGINE=fast`): hành vi giữ nguyên, không bao giờ ghi đè một deployment đang chạy bằng mặc định.
- **Dấu vết kiểm toán:** worker ghi `PC_FAST_CONFIG` (digest đã đóng, các biến hiệu lực, policy, reuse) ở mỗi job; Desktop ghi cấu hình mong đợi vào `desktop.log` khi kết nối và khi Cập nhật AI.

### 18.7 Kiểm thử
- **Test mới:** `tests/ui/test_deploy_config_propagation.py`, 17 test:
  - digest xác định, thứ tự không ảnh hưởng, từng giá trị đóng đều đổi digest;
  - cặp môi trường của sự cố (`full`/0 và `adaptive`/256) có digest khác nhau trong khi fingerprint mã giống nhau;
  - Desktop không có `PC_ENGINE=fast` không tạo cấu hình, và biến bị bỏ qua được báo kèm lý do;
  - `modal_app_entry` đóng đúng digest, image mặc định không đổi;
  - chạy hàm probe worker thật với image giả lập: 2 và 3 tham số y hệt cũ, digest khớp/lệch/sai kiểu/thiếu worker;
  - `connect`: không probe thêm khi không có cấu hình mong đợi, lệch → `WORKER_VERSION_MISMATCH` stage `deploy_config`, thông điệp không lộ giá trị lạ, `reconcile_only` không bị chặn;
  - Cập nhật AI: deploy khi chỉ môi trường đổi và xác minh kết quả, `UPDATE_NOT_REQUIRED` khi khớp, không đổi hành vi khi Desktop không có cấu hình, lỗi rõ khi image không nhận cấu hình;
  - log worker và log Desktop.
- **Test cũ điều chỉnh (có lý do):** pin fingerprint trong `test_worker_legacy_compat.py` (thêm v17 là legacy); `tests/perf/test_integration.py::test_modal_image_environment_is_unchanged_unless_fast_is_requested` khóa theo văn bản nguồn inline nên được trỏ sang `deploy_config.py` (cùng khẳng định: biến chỉ được đóng khi `PC_ENGINE=fast`, batch chỉ 1–32), hành vi vẫn được `test_precision_integration` kiểm đầu-cuối.
- **Suite đầy đủ** (`python -m pytest -q -p no:cacheprovider tests`): **634 passed, 1 failed**. Lỗi còn lại là `test_r04_desktop_port_conflict_fallback_and_self_check` (thiếu `clr_loader` trong Python hệ thống), có từ baseline; trong `runtime/r25-test-env` các test packaging, RC.25, legacy compat và propagation đều pass.

### 18.8 Không hồi quy và giữ hiệu năng 54,1 s
- **Bundle job không đổi** (`4b96da48…`): không sửa tệp nào thuộc worker bundle (engine, batching, staged, setup, `production_worker`). Mã chạy R21 54,1 s giữ nguyên từng byte. Job v17, kể cả job đang tạm dừng, tiếp tục hợp lệ trên worker mới.
- Fingerprint worker đổi: `a01c3732…` (v17) → `c88b4c152c93d1f6f0fc5b70f1978b767d33fef3c760a9912876ede28c3322c4` (vì `modal_app_entry`, `modal_background`, `deploy_config` thuộc phạm vi fingerprint). v17 đã vào danh sách legacy (xác minh khớp `last-profile.json` đã lưu cục bộ).
- **Quan sát độc lập (chưa điều tra nguyên nhân):** so nhãn từng dòng giữa v16 và v17 trên cùng 816 dòng, có **2 dòng khác**: dòng 252 (v16 `QWEN_INVALID_OUTPUT` → v17 `FIX`) và dòng 562 (v16 `FIX` → v17 `PER`). Cả hai đều thuộc pha thường (media tải được, nguồn `design`), không liên quan Recovery. Có thể là biến thiên số học theo thành phần batch; **đây là giả thuyết, chưa kiểm**. Nên so lại trong bước benchmark.

### 18.9 Các bước tiếp theo chính xác
1. **Cập nhật AI bắt buộc** (fingerprint đổi). Giữ nguyên **mọi** biến của v17 đang chạy 54,1 s, chỉ đổi hai biến cần thử. Nếu thiếu một biến, digest đổi và cấu hình đã đo bị thay đổi.
```
cd <thư mục repo>
$env:PYTHONPATH = "src"
$env:PC_ENGINE = "fast"; $env:PC_FAST_BATCH = "12"; $env:PC_FAST_THREADS = "24"
$env:PC_MODAL_GPU = "L4"; $env:PC_FAST_PRECISION = "bf16"; $env:PC_FAST_KERNELS = "fla"
$env:PC_FAST_MEDIA_WORKERS = "12"; $env:PC_FAST_HOST_LIMIT = "4"; $env:PC_FAST_TRITON_CACHE = "1"
$env:PC_FAST_EARLY_FEATURES = "1"; $env:PC_FAST_VERIFY_READERS = "8"
$env:PC_RECOVERY_POLICY = "adaptive"; $env:PC_FAST_REUSE_MB = "256"
.\runtime\r25-build-env\Scripts\python.exe packaging\windows\desktop.py
# Trong app: Cập nhật AI (xử lý các job v16/v17 đang tạm dừng trước nếu có).
```
2. **Xác minh trước khi chạy job (miễn phí):**
   - `desktop.log` có dòng `Update AI: deploy_config=<digest> applied={... "PC_RECOVERY_POLICY": "adaptive" ...} ignored={}`; `ignored` phải rỗng.
   - Log Modal: `Select-String logs.txt -Pattern "PC_FAST_CONFIG"` phải có `"recovery_policy": "adaptive"` và `"reuse_mb": "256"`.
3. **Kiểm thử trả phí tối thiểu (cần duyệt riêng):** chạy Failed.csv dòng **276–355** (80 dòng, có đủ nguyên nhân); ước tính ≤ 0,15 USD, ≤ 10 phút GPU. Tiêu chí đạt:
   - ledger `"policy": "adaptive"`, `HOST_CIRCUIT` > 0 cho host timeout, `manual_retry` liệt kê các dòng hoãn;
   - nhãn các dòng đã phục hồi giống v17 (stream 164 + rewrite 7 ở bản 816 dòng);
   - sau đó mới chạy lại 816 dòng (≈ 14–15 phút nếu ước tính đúng).
4. **R21 sau Cập nhật AI:** chạy 1 lần để xác nhận vẫn ≈ 54 s (cùng cấu hình, chỉ khác policy Recovery, không ảnh hưởng pha thường).
5. **Quay lui:** đặt `PC_RECOVERY_POLICY=full` và `PC_FAST_REUSE_MB=0` rồi Cập nhật AI; từ nay bản vá sẽ tự nhận ra khác biệt và deploy lại.

### 18.10 Giới hạn và rủi ro
- `adaptive` chưa được kiểm trên Modal; mọi con số `adaptive` ở 18.5 là ước tính.
- Cầu dao có ngưỡng cố định 6, chưa hiệu chỉnh. Nếu host timeout hồi phục sau này, dòng bị hoãn phải chạy lại bằng job mới (không mất dữ liệu; ghi trong `manual_retry`).
- Digest so sánh theo giá trị chữ: đặt tường minh `PC_RECOVERY_POLICY=full` khác với bỏ trống, dù hành vi như nhau. Hệ quả chỉ là một lần Cập nhật AI không cần thiết.
- Kiểm tra mới thêm một lượt probe CPU lạnh khi kết nối và khi gửi job nếu Desktop có cấu hình tường minh (chi phí không đáng kể, vài giây).
- Triton cache khôi phục v17 mất 8,0–8,2 s (so với 1,5 s ở v16), trong khi số tệp tăng 584 → 782. Chưa điều tra; không ảnh hưởng kết luận ở đây và đang chạy chồng lên việc nạp Qwen.

## 19. Vòng tối ưu cuối và Release Candidate trên worker v18 (05/12/2026)

Nguồn bằng chứng gồm: checkpoint của các job local (`%LOCALAPPDATA%\ProductClassifierV2\jobs\c05_jobs`), `desktop.log` và một bản đọc log Modal (chỉ đọc) của app `pc-c05-r03-v1`. Không chạy Modal trả phí, không deploy, không tải model, không đóng gói, không commit. Mọi số liệu đều ghi rõ là **ĐO** (từ log hoặc checkpoint), **SUY RA** (tính từ số đo) hoặc **ƯỚC TÍNH** (chưa chạy). Tài liệu chỉ ghi mã lỗi và số liệu tổng hợp, không chứa URL hay nội dung sản phẩm.

### 19.1 Checkpoint v18 (làm trước mọi chỉnh sửa)
- Thư mục: `<thư mục archive nội bộ>\v18-checkpoint-20261205\`.
- Nội dung:
  - `worktree-v18.zip`: 71 tệp, gồm tệp đã sửa và tệp untracked, giữ nguyên byte.
  - `tracked-v18.patch`.
  - `base-history.bundle` (base `71ea4db`, nhánh `claude/rc25-desktop-edition`).
  - `CHECKPOINT.json`: sha256 từng tệp và cấu hình 13 biến của v18.
  - `RESTORE.md` và script tạo checkpoint.
- Fingerprint v18:
  - worker `c88b4c15…22c4`;
  - bundle `4b96da48…98aa3`;
  - deploy_config `e06fb567…836b`.
- Đã xác minh:
  - giải nén zip khớp sha của từng tệp;
  - restore sạch (clone bundle → checkout base → chép đè các tệp trong zip) cho đúng sha từng tệp và đúng fingerprint worker/bundle;
  - patch qua được `git apply --check` trên một clone có `autocrlf=false`.
- Cách khôi phục chuẩn là base cộng với zip. Không dùng patch, vì working tree trộn tệp LF và CRLF trong khi `autocrlf=true`.

### 19.2 Setup của R21 (ĐO, job `c05_…(đã ẩn)`, 50,0 s)
| Giai đoạn (đồng hồ worker) | Giây |
|---|---|
| prepare | 3,85 |
| helpers_ready (OCR/face/CLIP) | 14,78 |
| verify_overlapped (SHA-256 trọng số, read-ahead) | 20,53 (v17 dùng một reader: 25,85) |
| qwen_load | 11,96 |
| **Qwen sẵn sàng** | **22,89** |
| Batch 1 (12 dòng, `new_kernel_files` = 7) | 18,59 |
| Batch 2 (9 dòng) | 6,58 |
| Kết thúc (ghi checkpoint) | ≈ 1,9 |
| Spawn → worker (không tính vào elapsed) | ≈ 7,3 |

- **Forward đầu tiên đắt cố định (ĐO).** Trong mọi tiến trình v18, prefill đầu tiên mất 9–13 s, dù batch có 1 hay 12 dòng. Khoảng cách giữa hai cảnh báo `causal_conv1d_fn` và `causal_conv1d_update` là 11, 13, 11, 9 và 10 s. Một batch 12 dòng khi đã "ấm" chỉ mất 7,5–11,2 s (trung bình ≈ 9,0). Vậy mỗi tiến trình tốn thêm ≈ 10–12 s.
- **Giả thuyết (SUY RA, chưa kiểm chứng).** Batch đầu sinh 7 tệp mới, trong khi bước publish của Triton cache báo `new_files 0, skipped 8`. Cache format 2 cố ý không khôi phục `.so` launcher, nên Triton có thể đang biên dịch lại launcher bằng gcc mỗi lần khởi động. Đã thêm telemetry `new_native_files` để lần chạy sau xác nhận.
- **Triton restore 7,1–8,5 s (trả lời câu hỏi để ngỏ ở 18.10).** Phần đọc, kiểm tra và ghi cache chỉ ≈ 3 s. Thời gian còn lại là `environment_key()`: import torch và khởi tạo CUDA trong luồng staged, cộng thêm tranh chấp CPU (2 vCPU). Bước này xong ở ≈ 12 s, nằm ngoài đường găng vì Qwen sẵn sàng ở 22,9 s. Đã thêm `key_seconds` vào dòng `PC_FAST_TRITON_CACHE restore`.
- **Đọc trọng số song song.** Không thể tăng tốc thêm: một tệp safetensors phải băm SHA-256 tuần tự, không chia nhỏ được, và tiến trình chỉ có 2 vCPU. Cấu hình read-ahead 8 đã cắt được 5,3 s. Còn lại tùy chọn có sẵn `PC_MODAL_CPU=4`, chỉ nên dùng làm một nhánh benchmark (tốn thêm phí CPU).

### 19.3 Job 100 dòng (ĐO, `c05_…(đã ẩn)`, 114,4 s)
- Job bị giới hạn bởi GPU: 9 batch, `gpu_seconds` 88,8 trên ≈ 89,3 s của pha suy luận. Hàng đợi media luôn đầy (`queue_wait` 734 thread-s).
- Thêm luồng media hay nâng host cap không giúp gì ở đây.
- Chỉ bỏ được forward đầu tiên đắt mới rút ngắn: ƯỚC TÍNH ≈ 102–104 s, **chưa triển khai** (xem 19.8).

### 19.4 Job 816 dòng (ĐO, `c05_…(đã ẩn)`, 754 s)
- **Pha thường ≈ 366 s.** HostGate ghi 1.126 attempt và tổng thời gian chờ 1.978 thread-s.
  - Từ giây 120 đến 280, gần như chỉ có các dòng `FETCH_TIMEOUT` hoàn tất (69 dòng, cùng một host). Đây là head-of-line blocking: thứ tự nạp cố định giao 12 loader cho những dòng của host treo, nên các host khỏe phải đứng chờ.
  - 197 nguồn kết thúc lượt đầu ở `BYTE_LIMIT` (row_index 248–788). Mỗi nguồn đọc trọn 30 MiB + 1 byte rồi mới thất bại, tổng ≈ 5,9 GB, tạo thành phần đuôi từ giây 280 đến 366.
- **Pha Recovery ≈ 400 s.**
  - 169 large stream, `large_wait` 447 s, reuse hit 23.
  - Ledger adaptive: `FETCH_TIMEOUT` hoãn 80 dòng (17 attempt), 5xx hoãn 31 (62 attempt), `BYTE_LIMIT` khôi phục 165, rewrite khôi phục 7.
- **So sánh nhãn v16, v17 và v18 (ĐO).** Chỉ 3 dòng khác nhau:
  - 2 dòng đổi nhãn qua lại giữa hai lần chạy cùng cấu hình (bf16 không tất định);
  - 1 dòng chỉ v18 khôi phục được.
  - Lỗi media/khác giảm 629 → 628. Adaptive Recovery không làm mất dòng nào có thể khôi phục. `QWEN_INVALID_OUTPUT` là 14 / 13 / 14.

### 19.5 FAILED thêm ở dòng 600–620 (ĐO, `c05_…(đã ẩn)` so với v12 `c05_…(đã ẩn)`)
- Ảnh design của dòng 601 lỗi `MEDIA_ERROR` ở **mọi** lần chạy.
  - Ở mọi lần chạy T4 NF4 (v5, bốn lần v10, v12), ảnh thumbnail được phân loại FIX (`source_used` là thumbnail).
  - Ở cả hai lần chạy L4 bf16 v18, với hai thành phần batch khác nhau, dòng này trả `QWEN_INVALID_OUTPUT`.
- **Nguyên nhân là số học bf16 trên đúng mẫu này**, không phải media hay Recovery: `recovery_indices` rỗng, vì Recovery chỉ xử lý lỗi media.
- Dòng 611 trả `QWEN_INVALID_OUTPUT` ở mọi lần chạy.
- Ở dòng 600–699, so v18 với 3 lần chạy NF4:
  - 601 FIX → invalid; 684 FIX → invalid; 643 invalid → FIX; 657 PER → FIX.
  - Tổng failed 4 → 5, PER 4 → 3.
  - Kết quả khớp với 13.4: 21/621 dòng khác nhau, McNemar p = 1,0. Đây là biến thiên của độ chính xác số học, không phải hồi quy chính sách.

### 19.6 Parser V2.1-strict (`parser_v21.py`, chỉ đọc lại, không sửa)
- Đọc lại không thấy lỗi. Version và cờ review được giữ nguyên.
- Không có đường chạy worker nào import parser này, nên nó **không được kích hoạt**.
- Độ phủ tiềm năng: số dòng `QWEN_INVALID_OUTPUT` mà parser có thể cứu.

| Tập | Dòng cứu được tối đa |
|---|---|
| Toàn bộ archive V2 NF4 | 15 / 2.946 = 0,51 % |
| 816 dòng v18 | 14 / 816 = 1,72 % |
| 600–699 v18 | 5 / 100 (độ phủ 95 % → 100 %) |
| 600–620 v18 | 2 / 21 |
| R21 | 0 |

- Bằng chứng cũ: 18/18 output invalid là FIX với mã evidence không xác định; 6/6 dòng có nhãn người gán là FIX.
- Kích hoạt cần PO quyết định chính sách và cần đổi protocol client (version của parser nằm trong kết quả). **Không làm trong vòng này.**

### 19.7 Đã triển khai (mặc định TẮT, chỉ bật bằng biến hoặc profile)
1. **Host-aware dispatch** (`PC_FAST_HOST_DISPATCH=1`; `HostAwareOrder` trong `fast_v2/engine.py`)
   - Một dòng chỉ được giao cho loader khi host của nguồn đầu tiên còn dưới `host_limit + host_limit//2` lượt nạp đang chạy (6 khi host limit là 4). Nếu không, dòng được giữ lại theo đúng thứ tự gốc. Khi host được giải phóng, các dòng đang giữ được lấy trước.
   - Khi không còn lượt nạp nào đang chạy thì buộc giao (không bao giờ kẹt).
   - Dòng không đọc được host thì không bị giới hạn.
   - Chỉ dùng cho pha `normal`. Pha `retry` (Recovery) bị ép `host_dispatch=False` (`modal_background._engine_options`), giữ thứ tự đóng băng của kế hoạch (`input_sha256`, ledger, cầu dao host).
   - Mỗi dòng vẫn được nạp đúng một lần. Kết quả từng dòng giống thứ tự gốc trên fake tất định, kể cả khi cắt cửa sổ thời gian kèm carry.
   - Telemetry: `PC_FAST_DISPATCH normal {"host_dispatch": {"cap", "held_rows", "peak_held"}}`.
2. **Kiểm tra trước Content-Length** (`PC_FAST_LENGTH_PRECHECK=1`; `declared_length_fetch` trong `fast_v2/media.py`)
   - Lặp lại `ApprovedMedia.fetch`, nhưng trả `too_large` → `BYTE_LIMIT` **trước khi đọc body** nếu header khai báo vượt giới hạn 30 MiB.
   - Kết quả giữ nguyên: dòng vẫn được đánh dấu oversized và đủ điều kiện Recovery stream.
   - Nếu header vắng, sai dạng, âm, dùng chữ số Unicode, hoặc khai thấp hơn kích thước thật, thì mã cũ chạy y nguyên (vẫn kiểm tra kích thước thực).
   - Precheck tự tắt khi transport hoặc `ApprovedMedia.fetch` bị thay thế (test double, wrapper khác).
   - **Khác biệt duy nhất:** server khai *quá* độ dài rồi gửi thiếu và đóng kết nối (vi phạm giao thức). Dòng đó nay thành `BYTE_LIMIT` rồi được Recovery stream, thay vì nhận body ngắn ở lượt đầu. Dòng không bị mất.
   - Telemetry: `length_rejects` trong stats media.
3. **Telemetry setup:**
   - `new_native_files` trên từng batch trong timeline;
   - `key_seconds` trong Triton restore.
4. **Cấu hình release không cần biến PowerShell** (`deploy_config.py`, `packaging/windows/desktop.py`)
   - Profile có tên:

     | Profile | Nội dung | Digest |
     |---|---|---|
     | `l4-v18` | đúng 13 biến v18 | `e06fb567…836b`, bằng digest đang deploy |
     | `l4-v19-candidate` | v18 + `PC_FAST_HOST_DISPATCH=1` + `PC_FAST_LENGTH_PRECHECK=1` | `06498cf1…4d0c` |
     | `t4-v13` | `PC_ENGINE=fast`, `PC_FAST_BATCH=12` | `4c045be2…bab0` |
     | `env` | không áp dụng gì | — |

   - `RELEASE_PROFILE = "l4-v18"`: chỉ cấu hình đã kiểm chứng trên production mới thành mặc định. Candidate **không** làm mặc định.
   - Thứ tự ưu tiên: biến `PC_*` đặt tay > `--deploy-profile NAME` > `%DATA%\config\deploy-profile.json` (`{"profile": "..."}`, tối đa 4 KiB, chấp nhận BOM) > `l4-v18`.
   - Profile không bao giờ ghi đè biến đã đặt. Tệp hỏng hoặc tên profile lạ thì không áp dụng gì và ghi dòng ERROR.
   - Không áp dụng khi chạy `--smoke-test`.
   - `desktop.log` ghi `Deploy profile: <name> (source=…) deploy_config=<digest>`.
5. **Sửa lỗ hổng đóng gói** (`packaging/windows/build.ps1`, phát hiện khi audit)
   - Danh sách nguồn worker mang vào bản cài **thiếu** `deploy_config.py`, `user_messages.py` (cả hai đều được `production.py` / `modal_app_entry.py` import trong image) và `fast_v2/{media,setup,precision,triton_cache,recovery}.py`.
   - Các tệp `fast_v2/*.py` có trong danh sách lại bị đặt phẳng vào `product_classifier/`.
   - Một bản cài từ script cũ sẽ không "Cập nhật AI" được với fast engine.
   - Đã sửa: thêm các tệp trên và giữ đúng thư mục con. Test `test_packaged_build_ships_every_worker_source_in_its_package_folder` tính bao đóng import tĩnh từ `modal_app_entry` và thất bại trên script cũ. **Chưa chạy đóng gói.**

### 19.8 Từ chối hoặc chưa làm (kèm lý do)
- **Prewarm / làm ấm forward đầu tiên.** Local không có transformers/fla/triton nên không kiểm chứng được; làm lúc này là đoán. Chờ `new_native_files` xác nhận giả thuyết launcher trước.
- **Tăng tốc verify** (chia nhỏ băm hoặc bỏ verify): không thể, hoặc bị cấm. Đã nêu ở 19.2.
- **Host cap 8, `large_downloads` 8:** chưa đo, chỉ để làm nhánh benchmark.
- **Cầu dao host ở pha thường:** thay đổi chính sách (bỏ qua dòng ngay ở lượt đầu). Chỉ đề xuất, cần PO duyệt.
- **Parser V2.1 mặc định, Hybrid routing, đổi GPU/model, dùng lại kết quả cũ:** ngoài phạm vi hoặc bị cấm.
- Các thí nghiệm đã bị bác ở 13–18 không lặp lại.

### 19.9 Ước tính và số đo
| Chỉ số | v18 ĐO | Sau vòng này | Mục tiêu |
|---|---|---|---|
| R21 | 50,0 s | ≈ 50 s (ƯỚC TÍNH; dispatch/precheck không tác động job nhỏ) | 35–45 s: **chưa đạt**, cần xử lý forward đầu (≈ −10 s) |
| 100 dòng | 114,4 s | ≈ 114 s; ≈ 102–104 s nếu xử lý được forward đầu (ƯỚC TÍNH) | 90–105 s: **chưa đạt** |
| 816 dòng | 12m34s | ≈ 10m40–11m00 với `l4-v19-candidate` (ƯỚC TÍNH: pha thường 366 → 240–260 s) | 10–12 phút: **có thể đạt, chưa đo** |
| Chất lượng PER/FIX | — | Không đổi chính sách. Thứ tự batch đổi nên có nhiễu bf16 (≈ 2–3/816 dòng như 19.4) | Không giảm |
| Chi phí / sản phẩm | — | Cùng GPU và model; thời gian ngắn hơn thì chi phí không tăng | Không tăng |

### 19.10 Cấu hình chính xác và fingerprint
- **Desktop mặc định, không cần biến nào:** profile `l4-v18`.

  | Biến | Giá trị |
  |---|---|
  | `PC_ENGINE` | `fast` |
  | `PC_FAST_BATCH` | `12` |
  | `PC_FAST_EARLY_FEATURES` | `1` |
  | `PC_FAST_HOST_LIMIT` | `4` |
  | `PC_FAST_KERNELS` | `fla` |
  | `PC_FAST_MEDIA_WORKERS` | `12` |
  | `PC_FAST_PRECISION` | `bf16` |
  | `PC_FAST_REUSE_MB` | `256` |
  | `PC_FAST_THREADS` | `24` |
  | `PC_FAST_TRITON_CACHE` | `1` |
  | `PC_FAST_VERIFY_READERS` | `8` |
  | `PC_MODAL_GPU` | `L4` |
  | `PC_RECOVERY_POLICY` | `adaptive` |

  Digest `e06fb5678dcc83940b880c30ec2fbc8a4567e9814416f86f6a2d4f43ceb1836b`.
- **Benchmark candidate:** `ProductClassifierV2.exe --deploy-profile l4-v19-candidate`, hoặc tạo `config\deploy-profile.json` với nội dung `{"profile": "l4-v19-candidate"}`.
- **Quay lui:**
  - xóa `deploy-profile.json`, quay về `l4-v18`;
  - hoặc dùng `{"profile": "t4-v13"}`;
  - hoặc dùng `--deploy-profile env` cộng với biến đặt tay;
  - hoặc khôi phục mã từ checkpoint 19.1.
- **Fingerprint mới của mã:**
  - worker `72e3b2e8f1f5eed4a98f82400e9eabf1165e0605ec0af8909037f252c0c6dd9a`;
  - bundle `3b91e87ffa98d79bb151af9af14df81d4046d2dd69a53bcf3502e38a8e5b8118`.
- v18 (`c88b4c15…`) đã thêm vào `LEGACY_WORKER_SHA256` và ánh xạ tới bundle `4b96da48…`. Client mới vẫn nhận worker v18 đang deploy theo cơ chế legacy, chưa kiểm trên Modal thật.
- Bundle đã đổi (vì `fast_v2/engine.py` và `batching.py`). Vì vậy **các job v18 đang tạm dừng phải chạy xong hoặc Bỏ phiên trước khi Cập nhật AI.**

### 19.11 Kiểm thử (đã chạy local, offline)
| Lệnh | Kết quả |
|---|---|
| `pytest tests/perf/test_release_candidate.py` (mới) | 42 passed; chạy lặp 5 lần không flaky (bản 40 test) |
| `pytest tests/perf tests/parity/test_modal_background.py tests/ui/{test_worker_legacy_compat,test_deploy_config_propagation,test_modal_update_flow}.py` | 359 passed |
| Như trên với env v18 hoặc candidate (trừ `test_release_candidate`) | 3 failed. **Cùng 3 test cũng fail trên cây v18 khôi phục từ checkpoint**: test giả định `PC_FAST_REUSE_MB=0` và fake `fast_load` không nhận `readers`. Lỗi có sẵn, không phải hồi quy |
| Toàn bộ suite một lần: `pytest -q tests` | 674 passed, 2 failed: (1) pin fingerprint, đã cập nhật sau đó và chạy lại 11 passed; (2) `test_r04_desktop_port_conflict_fallback_and_self_check` (`clr_loader`, lỗi đã biết) |
| `runtime/r25-test-env`: r04 packaging + rc25 desktop + compat + release candidate | 69 passed |

### 19.12 Benchmark trả phí tối thiểu (CẦN DUYỆT RIÊNG, chưa chạy)
1. Cài hoặc chạy bản này. Kiểm tra `desktop.log` có dòng `Deploy profile: l4-v18 (source=default) deploy_config=e06fb567…`.
2. Chạy R21 một lần trên worker v18 đang deploy, ở chế độ legacy. Client nhận worker qua `LEGACY_WORKER_SHA256`, gán bundle `4b96da48…` và bỏ qua kiểm tra cấu hình (kiểm tra cấu hình chỉ áp dụng cho worker hiện hành, `modal_connection.py`). Kỳ vọng ≈ 50 s, nhãn giống v18.
3. Dùng `--deploy-profile l4-v19-candidate`, rồi Cập nhật AI (deploy, cần duyệt).
4. R21 ×2: đọc `new_native_files` của batch 1 và `key_seconds`. Nếu `new_native_files` > 0 ở mọi tiến trình thì giả thuyết launcher đúng, và đó là tác vụ tối ưu kế tiếp.
5. Failed.csv dòng 276–355 (80 dòng; v18 có job tham chiếu `c05_…(đã ẩn)`). Đạt khi:
   - `held_rows` > 0;
   - `length_rejects` > 0;
   - các dòng completed khớp v18 trừ nhiễu bf16.
6. Chạy lại 816 dòng. Đạt khi:
   - tổng thời gian ≤ 11 phút;
   - FAILED ≤ 642;
   - khác nhãn so với v18 ≤ 3 dòng;
   - ledger không có dòng mất khôi phục.
7. Nhánh tùy chọn: `PC_MODAL_CPU=4` cho R21, để đo verify.

Chỉ khi các bước 4–6 đạt mới đổi `RELEASE_PROFILE` sang candidate (thay đổi có review).

### 19.13 Checklist chấp nhận release
**Cài trên máy sạch**
- Chưa từng đặt biến `PC_*`. Cài bằng NSIS, mở app.
- Log có `Deploy profile: l4-v18 (source=default)`.
- Kết nối nhận diện được worker.
- Sau Cập nhật AI với profile mặc định, worker mới mang digest `e06fb567…` và kết nối lại không báo sai cấu hình.

**Đóng gói**
- `_internal\product_classifier\` có `deploy_config.py`, `user_messages.py` và thư mục `fast_v2\` đủ 12 tệp.
- Không có tệp `fast_v2` bị đặt phẳng.

**Chức năng**
- Đủ 5 export.
- Job nền chạy được khi đóng app.
- Tạm dừng / Tiếp tục.
- Khôi phục từ checkpoint.
- Intelligent Recovery cùng ledger.
- Thử lại thủ công.
- Tái sử dụng media.
- Bỏ phiên / Mở lại phiên.
- Cập nhật AI theo cấu hình.
- Kiểm tra bảo mật: approval, host scope, verify trọng số.

**Chạy toàn bộ dữ liệu**
- Đủ số dòng; mỗi dòng là PER, FIX hoặc FAILED (kỹ thuật).
- Không có dòng "Lỗi" không giải thích được.
- Tỷ lệ `QWEN_INVALID_OUTPUT` ≤ mức NF4 + 1 điểm %.
- Thời gian và chi phí ghi lại trong báo cáo.

**Quay lui**
- `deploy-profile.json` với `t4-v13` hoặc `env` hoạt động.
- Checkpoint 19.1 khôi phục được.

### 19.14 Rủi ro và giới hạn
- Host dispatch và precheck **chưa chạy trên Modal**. Mọi con số "sau" ở 19.9 là ước tính.
- Thứ tự nạp thay đổi thì thành phần batch thay đổi, kéo theo nhiễu bf16 trên dòng nằm ở biên (đã thấy giữa hai lần chạy cùng cấu hình).
- Precheck tin vào header của server. Server khai quá độ dài sẽ chuyển sang đường Recovery stream (không mất dòng, nhưng thêm thời gian).
- R21 và 100 dòng chưa đạt mục tiêu. Nút thắt còn lại là forward đầu tiên (≈ 10–12 s mỗi tiến trình), chưa xác định được cơ chế.
- Bundle đổi, nên job v18 đang tạm dừng không resume được trên worker mới (xem 19.10).
- Sửa `build.ps1` chưa được kiểm bằng một lần đóng gói thật.
- Parser V2.1 vẫn chờ PO quyết định.

## 20. Final QA và làm cứng release trên worker v19 (05/12/2026)

Báo cáo đầy đủ: `FINAL_QA_REPORT.md` (phát hiện P0–P3, cấu hình, kế hoạch trả phí, checklist, GO/NO-GO). Mục này ghi bằng chứng kỹ thuật. Không chạy Modal trả phí, không deploy, không đóng gói, không commit. Log Modal được đọc ở chế độ chỉ đọc; bản log tạm có URL đã bị xóa.

### 20.1 Checkpoint V19 và cấu hình hiệu lực
- **Thư mục:** `<thư mục archive nội bộ>\v19-checkpoint-20261205\`
  - 74 tệp; zip sha `3027883f…`; patch `a7f4a26e…`; bundle `311993b8…`.
  - Fingerprint: worker `72e3b2e8…dd9a`, job bundle `3b91e87f…8118`.
  - Đã xác minh: giải nén zip khớp từng tệp; restore sạch ra đúng fingerprint; patch qua `git apply --check`.
  - Checkpoint V18 giữ nguyên.
- **`desktop.log` (MEASURED):** `Deploy profile: l4-v19-candidate (source=argument) deploy_config=06498cf1…4d0c`, sau đó `Update AI` với 15 biến. `last-profile.json` ghi worker `72e3b2e8…`.
- **Job V19:**

  | Job | Tập | Kết quả |
  |---|---|---|
  | `c05_…(đã ẩn)` | 600–620 | 19 FIX / 2 FAILED |
  | `c05_…(đã ẩn)` | 4380–4400 | 21 FIX |
  | `c05_…(đã ẩn)` | 600–699 | 3 PER / 92 FIX / 5 FAILED |
  | `c05_…(đã ẩn)` | 816 FAILED | 5 PER / 169 FIX / 642 FAILED |
  | `c05_…(đã ẩn)` | Failed.csv dòng 600–699 | 14 FIX / 86 FAILED |

### 20.2 V18 và V19 theo từng dòng (MEASURED, 4 cặp job, 958 dòng)
- Status, nhãn, danh sách mã lỗi, `source_used` và `needs_review`: **giống hệt nhau 958/958**.
- Chỉ khác: 7 confidence (3 ở job 100 dòng, 4 ở job 816) và 9 chuỗi evidence (ở job 816). Nguyên nhân là bf16 với thành phần batch khác nhau.
- Dòng 601 vẫn trả `QWEN_INVALID_OUTPUT` ở cả V18 lẫn V19 (bf16; NF4 cho ra FIX), xem 19.5.

### 20.3 Telemetry V19 (MEASURED, 5 tiến trình)
| Tiến trình | qwen_ready | verify | Triton restore (key) | Batch đầu: dòng / giây / native mới | Batch ấm |
|---|---|---|---|---|---|
| 600–620 | 18,37 | 6,29 | 8,79 (5,83) | 12 / 14,82 / 7 | 9 / 5,74 |
| 4380–4400 | 21,43 | 20,28 | 7,16 (3,83) | 12 / 18,15 / 7 | 9 / 6,29 |
| 816 | 16,43 | 6,43 | 8,22 (5,10) | — | — |
| Failed 600–699 (Recovery) | 21,73 | 20,65 | 7,62 (4,48) | 1 / 17,34 / 7 | 8 / 7,76 |
| 600–699 | 25,73 | 20,65 | 7,43 (4,25) | 12 / 21,09 / 7 | 12 / 7,78–8,71 |

- **Giả thuyết ở 19.2 đã được xác nhận.** Mọi tiến trình đều build lại 7 launcher native ở batch đầu, kể cả batch Recovery chỉ 1 dòng. Chi phí ≈ 8–13 s mỗi tiến trình.
- `verify_overlapped` có hai cụm (≈ 6,3 s và ≈ 20,5 s), có lẽ do cache của Volume; không điều khiển được.
- **816 dòng:**
  - `length_rejects` = 197, khớp 197 `BYTE_LIMIT` của v18;
  - `held_rows` 36; HostGate chờ 522 thread-s (v18: 1.978);
  - Recovery ≈ 287 s (v18 ≈ 400 s), `large_wait` 395 s (v18 447 s);
  - ledger: `BYTE_LIMIT` khôi phục 165, rewrite khôi phục 7, `FETCH_TIMEOUT` hoãn 80, 5xx hoãn 31 (giống v18).
- **Ước tính ở 19.9 và kết quả đo:**
  - 816 dòng: ước tính 10m40–11m, **đo 9m12s**;
  - R21: ước tính ≈ 50 s, **đo 47,8 s**;
  - 100 dòng: ước tính ≈ 114 s, **đo 115 s**.

### 20.4 Chất lượng (chi tiết: FINAL_QA_REPORT mục 4)
- 597 nhãn người, ghép theo khóa chính xác (tiêu đề, designs, thumbnail), không theo vị trí.
  - Job V2 NF4 live (cùng prompt `775a6ae0…` và policy `v2-po-direction-1`): 372 nhãn khớp.
  - V18/V19: chỉ 10 nhãn khớp. So sánh V19 với ứng viên trên cùng tập nhãn: **BLOCKED**, cần chạy đủ 4.409 dòng.
- **NF4 live, 372 nhãn:** coverage 0,879; Macro-F1 0,820; PER P 0,975; PER R 0,678.
  - Chia theo nhóm (seed `pc-v2-qa20-split-1`): phần test (156) có Macro-F1 0,747, recall 0,577.
- **55 dòng PER bị đoán FIX:**
  - 53 có evidence `commercial_art`; 46 có confidence 0,95; 49 không bật review; chỉ 2 tiêu đề có dấu hiệu cá nhân hóa.
  - Nhóm FIX đúng có cùng hồ sơ, nên metadata không tách được hai nhóm.
  - Bộ chọn theo provider hoặc loại sản phẩm (chọn trên calibration) không ổn định khi đo trên test → **LOẠI**.
- **Uncovered:** 43/45 là `MEDIA_ERROR`.
- Công cụ tái lập được: `python -m verification.perf.qa_audit` (chỉ in số tổng hợp).

### 20.5 Thay đổi trong vòng này
1. **`deploy_profiles.py` (mới, chỉ Desktop dùng)**
   - Bảng profile chuyển ra khỏi `deploy_config.py` (tệp thuộc fingerprint worker). Từ nay đổi profile không đổi fingerprint nữa.
   - `RELEASE_PROFILE = "l4-v19"` (digest `06498cf1…`). Tên cũ `l4-v19-candidate` vẫn dùng được. `l4-v18`, `t4-v13`, `env` giữ để quay lui.
   - `deploy_config.py` chỉ bỏ bảng profile và hai import. Mọi digest giữ nguyên.
2. **Fingerprint**
   - Worker `4cd1b489595ff1fbfd9b58bf2f7ff031fd4a2d13097f8291b22e8a27f55f399b`; bundle **không đổi** `3b91e87f…`.
   - Trong 38 tệp thuộc fingerprint, chỉ `deploy_config.py` khác V19.
   - V19 (`72e3b2e8…`) được thêm vào `LEGACY_WORKER_SHA256` và ánh xạ tới bundle hiện tại. Kết quả: app mới chạy được ngay trên worker V19 đang deploy, và các job V19 đã lưu tiếp tục được.
3. **`packaging/windows/desktop.py`**
   - Tự thêm `<repo>/src` khi chạy từ source; không cần `PYTHONPATH` nữa.
   - `--self-check` kiểm tra các tệp nguồn của Modal image (`deploy_config.py`, `user_messages.py`, `fast_v2/*`).
4. **`local_ui.main`:** áp cùng profile như Desktop, thêm `--deploy-profile`. Trước đây "Cập nhật AI" gọi từ đây có thể deploy image mặc định đè lên production.
5. **Test**
   - `tests/perf/test_release_candidate.py`: 48 test, gồm profile V19, profile chỉ dùng ở Desktop, local_ui, khởi động không cần `PYTHONPATH`.
   - `tests/perf/test_qa_audit.py`: 3 test, mới.
   - `tests/ui/test_worker_legacy_compat.py`: cập nhật pin, thêm kiểm tra legacy V19.
6. **Không đổi mã worker thực thi.** Có chủ đích: đổi worker sẽ đổi bundle, làm các job V19 đang lưu không tiếp tục được, và đưa release lên mã chưa đo.

### 20.6 Hoãn
- **Build sẵn launcher** (`PC_FAST_PREWARM`): sau verify, chạy một lượt sinh giả trong lúc media tải. ESTIMATED −6…−10 s mỗi tiến trình. Cần đổi worker và chạy kiểm tra trả phí.
- **Khôi phục `.so` từ Volume:** **LOẠI**, vì phá ranh giới bảo mật ở mục 14.
- **Telemetry cấu trúc của `QWEN_INVALID_OUTPUT`** (để quyết Parser V2.1 cho dòng 601): làm đổi bundle, nên hoãn.
- **Lượt hai bằng ảnh để cải thiện recall PER:** cần PO duyệt chính sách và GPU.

### 20.7 Kiểm thử
| Lệnh | Kết quả |
|---|---|
| `runtime/r25-test-env`, không đặt `PYTHONPATH`: `python -m pytest -q -p no:cacheprovider tests` (full suite, một lần) | **685 passed, 1 failed** |
| Riêng test `test_local_ui_demo_mode_and_server_protections`, chạy 5 lần | 3 pass, 2 fail |
| Cùng test trên cây V19 khôi phục, chạy 6 lần | 5 pass, 1 fail |
| `desktop.py --self-check` từ source | exit 0 |

Test fail duy nhất là `test_local_ui_demo_mode_and_server_protections` (WinError 10053). Kết quả trên cây V19 cho thấy đây là test chập chờn có sẵn, không do thay đổi của vòng này.

## 21. Nghiệm thu cuối trên production và RC.26 (05/12/2026)

Nghiệm thu chỉ đọc trên job, checkpoint, export và log có sẵn. Không chạy Modal trả phí, không deploy, không thử lại URL, không đổi model hay policy. Log Modal (`modal app logs`, miễn phí, chỉ đọc) chỉ được dùng để đếm mã lỗi; bản log tạm có URL đã bị xóa. Tối ưu hiệu năng đã đóng: RC.26 không thêm tối ưu mới nào. Báo cáo nghiệm thu: `RELEASE_ACCEPTANCE_RC26.md`.

Công cụ tái lập (chỉ in số tổng hợp):

```
python -m verification.perf.rc26_acceptance --jobs-dir <...\jobs\c05_jobs> --full c05_…(đã ẩn) \
    --recovery c05_…(đã ẩn) --hist-full c05_…(đã ẩn) --hist-recovery c05_…(đã ẩn) \
    --benchmark c05_…(đã ẩn) --labels <Blind_600.xlsx>
```

### 21.1 Cấu hình hiệu lực (MEASURED)
- `desktop.log` 13:08–13:15: `Deploy profile: l4-v19 (source=default) deploy_config=06498cf1…4d0c`, rồi `Update AI` với 15 biến → deployment **v20**.
- `last-profile.json`: worker `4cd1b489…f399b`, đúng fingerprint của cây release (tính lại từ mã nguồn).
- Log container (13:19:45, 14:17:27, 14:48:49): `PC_FAST_CONFIG baked_sha256 = 06498cf1…`, `PC_MODAL_GPU = L4`, `PC_RECOVERY_POLICY = adaptive`. Tên GPU vật lý không được ghi trong log; GPU được xác định qua cấu hình image đã bake.
- Ba job (full, Recovery bổ sung, benchmark 816) đều ghi bundle `3b91e87f…8118`.

### 21.2 Kết quả production (MEASURED từ `job.json`/`summary.json`)
| Job | Rows | PER | FIX | FAILED | Worker time | Setup | Worker wall |
|---|---|---|---|---|---|---|---|
| Lịch sử: full `job#5` (v5, T4 NF4, 186 lượt) | 4.409 | 572 | 3.021 | 816 | 430m01s | 45m53s | — |
| Lịch sử: Recovery `job#6` (v9) | 816 | 6 | 159 | 651 | 38m19s | 49,2 s | — |
| **Cuối: full `job#7` (v20, L4 bf16)** | 4.409 | 543 | 3.185 | 681 | **69m26s** | 61,3 s | 72m41s |
| **Cuối: Recovery bổ sung `job#8` (v20)** | 681 | 0 | 4 | 677 | **6m31s** | 23,4 s | 6m55s |
| Benchmark V19 riêng `job#9` (816 FAILED gốc, không gộp) | 816 | 5 | 169 | 642 | 9m12s | 17,9 s | 9m37s |

- **Kết quả gộp (đã đối soát theo ID, mục 21.3):** PER 543, FIX 3.189, FAILED 677, coverage **84,65 %**, worker time **75m57s**.
- Lịch sử gộp (full + Recovery lịch sử): PER 578, FIX 3.180, FAILED 651, coverage 85,23 %, worker time 468m20s.
- Worker time nhanh hơn **6,2×** (cả full lẫn gộp). Setup 45m53s → 61 s.
- Chi phí quan sát (người dùng đo theo số dư): full ≈ $1,38 (lịch sử ≈ $7,85). Recovery bổ sung: chưa đo riêng; ESTIMATED ≈ $0,11–0,13 theo tỉ lệ worker time. Tổng ≈ $1,5 so với ≈ $8,43 lịch sử.
- **Job full bị Modal preempt một lần** (14:17:19, sau ≈ 57 phút) và tự tiếp tục từ checkpoint trong cùng attempt. Kết quả đủ 4.409 dòng, không trùng (21.3). Đây là bằng chứng production đầu tiên cho tự phục hồi sau preemption trên L4.
- Recovery trong job full (ledger, adaptive): 393 dòng đủ điều kiện, 170 được cứu (BYTE_LIMIT 163, rewrite 7). Job Recovery bổ sung: 223 dòng đủ điều kiện, cứu thêm 2; 2 FIX còn lại đến từ lượt thường.

### 21.3 Toàn vẹn dữ liệu (MEASURED, `accepted = true`)
- Mỗi job: trạng thái COMPLETED; đúng một kết quả cho mỗi `row_index` (không thiếu, không trùng); số đếm khớp `job.json` và `summary.json`; chỉ có PER/FIX hoặc `failed` có mã lỗi; SHA-256 archive khớp manifest export và `modal_artifact_sha256`.
- Full cuối và full lịch sử cùng `input_sha256` `ef3516d8…`.
- Đầu vào Recovery bổ sung (681 dòng từ `Failed.csv`) trùng **từng dòng, đúng thứ tự** với 681 dòng `failed` của job full, trên cả 6 trường đầu vào. Ánh xạ 1-1, không dòng nào ghi đè lên dòng đã phân loại; đúng 4 dòng được gộp (4 FIX).
- Recovery lịch sử (816) cũng ánh xạ 1-1 lên 816 dòng failed của full lịch sử.

### 21.4 Chuyển trạng thái theo từng dòng (MEASURED)
| Lịch sử → cuối | →PER | →FIX | →FAILED |
|---|---|---|---|
| Full: PER | 505 | 67 | 0 |
| Full: FIX | 33 | 2.951 | 37 |
| Full: FAILED | 5 | 167 | 644 |
| Gộp: PER | 510 | 68 | 0 |
| Gộp: FIX | 33 | 3.112 | 35 |
| Gộp: FAILED | 0 | 9 | 642 |

- 145/4.409 dòng (3,3 %) đổi trạng thái giữa hai kết quả gộp.
- **35 dòng FIX → FAILED đều là `QWEN_INVALID_OUTPUT`** (23 media đủ, 12 có một nguồn BYTE_LIMIT). `QWEN_INVALID_OUTPUT`: 16 dòng ở lịch sử NF4/T4 → 51 ở full cuối, 49 sau gộp. Đây là hành vi bf16 đã biết (dòng 601, mục 13.5), nay đo được trên toàn bộ dữ liệu: −0,79 điểm coverage. Không dòng nào bị gán nhãn sai: output không hợp lệ vẫn là FAILED và bật review. Không phải lỗi toàn vẹn dữ liệu; báo cáo là hạn chế P2 (`FINAL_QA_REPORT.md` mục 10).
- Lỗi media giảm: 800 (lịch sử full) → 630 (full cuối); 635 (lịch sử gộp) → 628 (gộp cuối).

### 21.5 Chất lượng trên nhãn người (MEASURED, `qa_audit`)
- 597 nhãn (loại S023/S113/S567). Khớp chính xác theo khóa: **528**. 69 nhãn không khớp vì design/thumbnail trong workbook khác dữ liệu job (tiêu đề có mặt), không nới lỏng cách ghép để tránh ghép sai. Chia nhóm calibration/test 354/243 (seed `pc-v2-qa20-split-1`).

| Kết quả | Coverage | Macro-F1 | PER P | PER R | Ghi chú |
|---|---|---|---|---|---|
| **Cuối gộp** (= full cuối trên 528 nhãn) | **0,947** | **0,860** | **0,989** | **0,726** | FIX→PER 2, PER→FIX 66, uncovered 28 |
| — calibration (320) | 0,959 | 0,895 | 0,992 | 0,803 | |
| — test (208) | 0,928 | 0,794 | 0,980 | 0,583 | |
| Lịch sử gộp | 0,949 | 0,855 | 0,972 | 0,726 | |
| Lịch sử full | 0,905 | 0,855 | 0,972 | 0,734 | |

- McNemar: cuối gộp vs lịch sử gộp 8/10, p = 0,81 (không khác biệt có ý nghĩa); cuối vs lịch sử full 8/30, p = 0,0005 (cuối tốt hơn, nhờ coverage).
- Recall tính trên dòng được phân loại. Nếu tính cả PER không được phân loại là bỏ sót: 175/261 = 0,670.
- So với mục tiêu: precision ≥ 0,97 **đạt**; recall ≥ 0,85 **không đạt**; Macro-F1 ≥ 0,90 **không đạt**; coverage ≥ 0,93 đạt trên tập nhãn nhưng **không đạt** trên toàn bộ dữ liệu (84,65 %).
- **Đính chính mục 20.4:** `qa_audit` cũ chọn archive theo thứ tự chuỗi (`result-a99.zip` đứng sau `result-a186.zip`), nên số liệu "NF4 live, 372 nhãn" ở mục 20.4 lấy từ một lượt dở dang 2.946 dòng. Đã sửa (`result_archive` đọc `attempt` trong `job.json`, có test hồi quy). Số liệu đúng của job đó là dòng "Lịch sử full" ở bảng trên. Các kết luận định tính của mục 20.4 (FN chủ yếu `commercial_art`, metadata không tách được FN) không đổi.

### 21.6 677 FAILED còn lại (MEASURED từ log chỉ đọc của job Recovery bổ sung + `rows.json`)
| Nhóm | Dòng | Tự động cứu được? |
|---|---|---|
| `HTTP_UNAVAILABLE` (404/410) | 283 | Không: nguồn không còn |
| `HTTP_ACCESS_DENIED` (401/403) | 80 | Không |
| `HTTP_ACCESS_DENIED` + `MEDIA_SCOPE_BLOCKED` | 26 | Không |
| http→https rewrite trả 403 | 83 | Không (0/83 qua mọi lượt chạy) |
| BYTE_LIMIT vượt cả giới hạn streaming | 21 | Không (giới hạn an toàn) |
| `IMAGE_DECODE_PIXEL_LIMIT` | 6 | Không (giới hạn an toàn) |
| `DECODE_ERROR` | 3 | Không |
| **Cộng: lỗi nguồn vĩnh viễn** | **502** | Cần nguồn ảnh mới |
| `MEDIA_SCOPE_BLOCKED` (host chưa duyệt) | 6 | Chỉ khi admin duyệt host (quyết định chính sách) |
| `FETCH_TIMEOUT` (host circuit 63, hết lượt 17) | 80 | Có thể thử lại thủ công; lịch sử 0/80 qua 4 lượt production |
| `HTTP_SERVER_ERROR` 5xx | 31 | Có thể thử lại thủ công; lịch sử 0/31 |
| **Cộng: tạm thời, hoãn (`manual_retry` = 111)** | **111** | |
| `QWEN_INVALID_OUTPUT` (32 media đủ, 17 media một phần) | 49 | Không bằng thử lại (output xác định); Parser V2.1 đang tắt, cần PO + kiểm chứng |
| `MEDIA_ERROR` không có mã trong log | 9 | UNVERIFIED |
| **Tổng** | **677** | |

### 21.7 Thay đổi trong RC.26 (không đổi worker, bundle, model hay policy)
1. **`local_ui` (lỗi P3, nguyên nhân của test chập chờn WinError 10053):** khi một POST bị từ chối trước khi đọc body (403/404…), server đóng socket còn dữ liệu chưa đọc nên Windows gửi RST; client nhận `ConnectionAbortedError` thay cho phản hồi lỗi. Tái hiện chắc chắn: 5 %, 22 % và 59 % request với body 100 B, 70 KB, 2 MB. Sửa: đọc bỏ phần body chưa đọc (giới hạn `MAX_BODY_BYTES`, timeout 5 s) trước khi đóng. Sau sửa: 600/600 phản hồi 403 đúng. Test hồi quy mới fail khi bỏ bản sửa và pass khi có. Không nới assertion nào.
2. **`qa_audit.result_archive`:** đọc archive của attempt hiện tại (21.5), có test.
3. **`verification/perf/rc26_acceptance.py` (mới):** công cụ nghiệm thu ở trên, 3 test tổng hợp.
4. **Đóng gói:**
   - `build.ps1`: mặc định `0.4.0-rc.26`; sinh `THIRD_PARTY_NOTICES.txt` cạnh exe (`packaging/windows/notices.py`); kiểm từng nguồn worker trong gói trùng byte với cây release; chặn PyMuPDF trong gói Desktop.
   - `desktop.py`: ghi thời gian khởi động (giây kể từ khi tạo tiến trình) vào `desktop.log` và báo cáo smoke.
5. Fingerprint không đổi: worker `4cd1b489…f399b`, bundle `3b91e87f…8118`. Worker v20 đang deploy chính là bản này: không cần Cập nhật AI.

### 21.8 Kiểm thử RC.26
| Lệnh | Kết quả |
|---|---|
| `runtime/r25-test-env` (Python 3.12.6, pytest 8.4.2), không đặt `PYTHONPATH`: `python -m pytest -q -p no:cacheprovider tests` (full suite, một lần, trên cây release cuối) | **691 passed, 0 failed** (235,7 s) |
| Tái hiện WinError 10053 (600 POST bị từ chối, 3 cỡ body) trước / sau bản sửa | 172/600 lỗi kết nối → 0/600 |
| `test_rejected_posts_answer_cleanly_without_connection_aborts` khi tạm bỏ bản sửa | fail (`ConnectionAbortedError: [WinError 10053]`), khôi phục bản sửa thì pass |
| `tests/perf/test_qa_audit.py` + `tests/perf/test_rc26_acceptance.py` | 7 passed |

Đóng gói và kiểm tra bản build: `RELEASE_ACCEPTANCE_RC26.md`.
