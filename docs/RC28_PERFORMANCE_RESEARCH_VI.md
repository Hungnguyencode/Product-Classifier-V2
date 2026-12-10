# RC.28: nghiên cứu hiệu suất — giai đoạn 1 ($0) và giai đoạn 2 (A/B trên GPU, $0,637), 11/12/2026

Nhánh `claude/rc28-perf-research` tách từ `f43c559` (RC.27), chỉ ở máy local. Baseline để quay lui: bộ cài `219f256` và production deployment v21, cả hai giữ nguyên. Giai đoạn này không deploy, không gọi GPU. Lần gọi Modal duy nhất là đọc log của hai lệnh gọi RC.27 (chỉ đọc, $0).

Mức tin cậy của số liệu:
- **ĐO**: đọc từ `job.json`, checkpoint hoặc log Modal.
- **SUY RA**: tính từ số đo.
- **ƯỚC TÍNH**: chưa chạy.

## 1. Người dùng thực sự chờ bao lâu (ĐO)

Mốc thời gian lấy từ `job.json`: spawn, `worker_started_at`, `worker_wall_seconds`, và lúc lưu COMPLETED.

| Đoạn | RC.26 (v19) | RC.27 lần 1 (v21) | RC.27 lần 2 (v21) |
|---|---|---|---|
| Spawn tới lúc worker bắt đầu (cấp GPU, khởi động container, import) | 7,9 s | 65,8 s | **117,3 s** |
| Worker (elapsed) | 41,2 s | 51,4 s | 64,8 s |
| Worker kết thúc (wall) tới khi Desktop lưu COMPLETED | 6,2 s | 7,1 s | 10,6 s |
| **Từ spawn tới COMPLETED** | **≈ 61 s** | **≈ 131 s** | **≈ 204 s** |

Phần chờ tăng nhiều nhất là trước khi worker chạy. Từ RC.26 sang RC.27 lần 2, tổng chờ tăng 143 s, trong đó 109 s thuộc đoạn này. Log Modal không ghi gì trước dòng `PC_FAST_CONFIG`, nên chưa tách được thời gian **cấp GPU** với thời gian **tải image và khởi động tiến trình**.

Hai giả thuyết, **chưa chứng minh**:
- Image v21 mới chưa nằm sẵn trong cache của máy chủ GPU. Image v19 đã dùng nhiều ngày.
- Nhu cầu L4 thay đổi theo giờ: RC.26 chạy lúc 03:22 UTC, hai lần RC.27 lúc 16:22 và 17:48 UTC.

Telemetry mới (mục 4) đo trực tiếp được hai thành phần này.

## 2. Bên trong worker (ĐO, log Modal `PC_FAST_*`; số RC.26 lấy từ PERFORMANCE_OPTIMIZATION mục 20.3)

| Giai đoạn (s) | RC.26 | RC.27-1 | RC.27-2 |
|---|---|---|---|
| Kiểm scope lần đầu, **tuần tự trước khi nạp model** (`PC_FAST_CONFIG` tới lúc bắt đầu setup) | n/a | ≈ 5 | ≈ 9 |
| `prepare` (gói, helper) | n/a | 3,9 | 6,5 |
| `verify_overlapped` (SHA-256 9,9 GB từ Volume) | **6,3** | 20,2 | 26,0 |
| `qwen_load` (đọc lại cùng 9,9 GB) | n/a | 11,8 | 19,5 |
| Triton restore (song song, ngoài đường găng) | 8,8 | 8,2 | 10,2 |
| `qwen_ready` | 18,4 | 25,0 | 36,2 |
| Batch đầu, 7 launcher native build lại | 14,8 | 17,6 | 20,9 |
| Batch sau | 5,7 | 5,9 | 5,2 |

Kết luận:
1. **Đường găng** là kiểm scope, rồi đọc trọng số (hash và nạp), rồi batch đầu (có build launcher), rồi batch sau. Media và OCR/CLIP không nằm trên đường găng: batch đầu luôn bắt đầu ngay khi Qwen sẵn sàng.
2. **Setup bị giới hạn bởi I/O của Volume.** 9,9 GB đọc ở 0,38–0,49 GB/s (RC.27) so với 1,57 GB/s (RC.26). Ngoài ra trọng số bị **đọc hai lần**: một lần để hash, một lần để nạp.
3. **Không nạp lại model giữa các job khi container còn ấm?** Có nạp lại. `PC_FAST_WARM_REUSE` đã có mã và test nhưng **chưa bật** ở production, và `scaledown_window` đang là 10 s. Mỗi job đều nạp lại, kiểm hash lại và build lại launcher.
4. **CPU:** container chỉ đặt trước 2 core (`cpu=2`, có thể dùng vượt nếu máy chủ còn dư), trong khi cấu hình chạy 24 luồng classify, 12 luồng media, 8 luồng đọc hash, và OCR onnxruntime trên CPU. Thông số 24 luồng được tinh chỉnh trên container 4 CPU (mục 13.3). Giai đoạn đặc trưng ở RC.27-2 chậm khoảng 9 lần so với RC.27-1 dù cùng mã và cùng ảnh, khớp với tranh chấp CPU trên máy chủ (SUY RA).
5. **Đồng bộ COMPLETED** mất 6–11 s; UNKNOWN ở lần 2 có thể nằm trong đoạn này. Trước bản này, Desktop không ghi lại chuyển trạng thái nào.

## 3. Tài liệu Modal (đọc 11/12/2026)

- **GPU Memory Snapshot:**
  - Còn **alpha**; tài liệu không nói gì về L4.
  - Không hợp với đa GPU; `torch.compile`/Triton "can interact poorly".
  - Phải đổi sang `@app.cls` với `@modal.enter(snap=True)`.
  - Tài liệu không nói secret và biến môi trường có bị chụp vào snapshot hay không.
  - Bản chụp được tạo một lần, nên kiểm hash từng container (yêu cầu toàn vẹn hiện tại) sẽ thành kiểm một lần lúc tạo snapshot. Đây là thay đổi mô hình bảo mật.
  - Báo cáo của Modal: khởi động nhanh hơn 4–10 lần.
- **CPU snapshot:** GPU không dùng được trong pha chụp, nên không giảm được phần nạp trọng số lên GPU.
- **`cpu`:** là mức đặt trước tối thiểu, có thể dùng vượt (giới hạn mặc định là mức đặt trước + 16 core). Tính phí theo mức lớn hơn giữa đặt trước và thực dùng.
- **`scaledown_window`:** từ 2 s tới 60 phút; thời gian container rảnh vẫn bị tính phí GPU.
- **`gpu`:** chấp nhận danh sách ưu tiên (ví dụ `["L4", "A10"]`).

## 4. Đã làm trên nhánh nghiên cứu ($0, có test, chưa deploy)

1. **Telemetry container** (`modal_app_entry.container_timing`): dòng `PC_CONTAINER` gồm `process_started_at` (từ `/proc`), `imported_at`, `call_started_at` và `call_index` (container lạnh hay ấm). So với `modal_spawn_started_at` của Desktop, dòng này tách được thời gian cấp tài nguyên với thời gian khởi động Python. Chỉ ghi timestamp và bộ đếm.
2. **Telemetry Desktop** (`desktop.log`, logger `product_classifier.timeline`): mỗi lần đổi trạng thái ghi một dòng `Job <id>: A -> B {"since_spawn_s", "fetch_s", "processed", "reason"}`. UNKNOWN có nguyên nhân: tên loại lỗi, `ARTIFACT_FETCH`, `RECEIPT_MISMATCH` hoặc `CALL_DONE_NO_RECEIPT`. Không ghi URL, host hay nội dung.
3. **Kiểm scope song song** (opt-in `PC_FAST_PARALLEL_SCOPE=1`):
   - Lượt kiểm scope đầu tiên chạy cùng lúc với việc nạp model. Phần nạp chỉ đọc trọng số đã ghim, không đụng dữ liệu khách.
   - Engine, và mọi yêu cầu media của khách, chỉ bắt đầu sau khi scope đạt.
   - Luồng nạp sớm không ghi trạng thái checkpoint (`apply_loaded` chạy trên luồng chính, sau khi scope đạt). Vì vậy Tạm dừng trước khi nạp model vẫn ghi `{"initialized": false}`.
   - Chi phí đã biết: khi job dừng trước setup (hết phê duyệt, Tạm dừng), phần model đã nạp bị bỏ.
   - **ƯỚC TÍNH −5…−9 s.**

Kiểm thử:
- 13 test mới (`tests/perf/test_rc28_parallel_scope.py`, `tests/ui/test_rc28_timeline.py`). Bộ `test_modal_background`, `test_large_media_recovery`, `test_renewed_scope_resume` cũng chạy lại với `PC_ENGINE=fast` và chế độ song song bật.
- Toàn bộ suite: **839 passed, 1 failed**. Test fail là `test_worker_fingerprint_change_must_be_released_deliberately`, một cổng chủ đích: fingerprint worker đổi `997bf661…` thành `d058a432…`, phải được "phát hành" có chủ đích khi deploy.
- **Bundle job không đổi** (`0b9e1d33…`), nên phiên RC.27 đang tạm dừng vẫn chạy tiếp được trên worker mới.

## 5. Xếp hạng phương án

| # | Phương án | Lợi ích (ƯỚC TÍNH, job 21 dòng) | Độ phức tạp | Rủi ro | Chi phí vận hành |
|---|---|---|---|---|---|
| P1 | Telemetry container và Desktop (**đã làm**) | Bắt buộc để quyết P7–P9 | Thấp | Rất thấp | 0 |
| P2 | Kiểm scope song song (**đã làm**, opt-in) | −5…−9 s worker | Thấp | Thấp | Một lần nạp bị bỏ khi dừng trước setup |
| P3 | Build sẵn launcher và kernel FLA trên tensor giả trong lúc Qwen nạp (GPU chỉ đang nhận trọng số, chưa tính toán) | −8…−12 s batch đầu, mỗi container | Trung bình | Trung bình: phải ra đúng signature (đo bằng `new_native_files = 0`) | 0 |
| P4 | `PC_MODAL_CPU=4` (đã có, chỉ đổi profile) | −3…−8 s (prepare, helper, hash, đặc trưng); giảm dao động | Không cần mã | Thấp | ≈ +$0,002/job (giá CPU) |
| P5 | Đọc trọng số một lần: hash và nạp từ cùng một lượt đọc | −5…−10 s khi Volume chậm | Cao (bộ nạp safetensors riêng, bộ nhớ 8 GiB) | Trung bình–cao (đụng đường kiểm toàn vẹn) | 0 |
| P6 | Tái sử dụng container ấm (`PC_FAST_WARM_REUSE=1`, `PC_MODAL_WARM_SECONDS=120`, đã có) | Job kế tiếp trong cửa sổ: không chờ cấp GPU, setup ≈ 0, worker ≈ 16–20 s | Không cần mã | Thấp | GPU rảnh tối đa 120 s sau mỗi job ≈ $0,027 |
| P7 | Khởi động trước theo ý định: Desktop làm ấm container khi tệp đã được kiểm và đã kết nối | Giấu 60–150 s cấp GPU và setup sau thời gian người dùng xem tệp | Trung bình (Desktop và lối vào prewarm, không có dữ liệu khách) | Chi phí khi người dùng bỏ ngang: setup + cửa sổ ≈ $0,03–0,04 mỗi lần | PO quyết chính sách |
| P8 | GPU Memory Snapshot | Setup có thể chỉ còn vài giây (gồm cả launcher) | Cao (`@app.cls`, vòng đời mới) | Cao: alpha, L4 chưa nêu, Triton/FLA, secret trong snapshot, đổi mô hình kiểm toàn vẹn | Lưu trữ snapshot chưa rõ |
| P9 | Danh sách GPU dự phòng (`["L4", "A10"]`) | Chỉ có ích nếu P1 cho thấy chờ cấp GPU | Thấp | Cần A/B nhãn trên A10; Triton biên dịch lạnh lần đầu | A10 đắt hơn |
| P10 | Rút ngắn đồng bộ COMPLETED (tải lại ngay khi OUTPUT_READY) | −3…−6 s | Thấp | Thấp | 0 |

Đã loại:
- `min_containers ≥ 1` (GPU chạy 24/7).
- Cache kết quả phân loại.
- Bỏ hoặc lấy mẫu kiểm hash.
- Build `causal_conv1d` (không có wheel cu130, phải build CUDA).
- `torch.compile` / CUDA graphs.

**Mục tiêu nào đạt được (ƯỚC TÍNH, nói thẳng):**
- **Setup dưới 15–20 s trên container lạnh không đạt được** nếu vẫn hash 9,9 GB mỗi container ở tốc độ Volume đo được 0,38–0,49 GB/s. Riêng lượt đọc đã tốn 20–26 s. Đạt được khi container ấm (P6/P7), hoặc với P8, hoặc với P5 khi Volume nhanh.
- **Worker 21 dòng, container lạnh:** P2 + P3 + P4 cho khoảng 40–48 s. **Dưới 30 s** chỉ đạt khi container ấm.
- **Thời gian người dùng chờ** phụ thuộc chủ yếu vào đoạn chờ trước worker. P1 sẽ cho biết đó là cấp GPU hay image. P6/P7 là cách duy nhất giấu đoạn này mà không giữ GPU 24/7.
- **Throughput 160 dòng:** các thay đổi trên không chạm batch ổn định. Cần đo để xác nhận không giảm.

## 6. Đề xuất ứng viên và kế hoạch giai đoạn 2 (cần duyệt ngân sách)

**Ứng viên B:** mã nhánh nghiên cứu, cộng P3 (làm local, $0, trước khi benchmark), cộng `PC_FAST_PARALLEL_SCOPE=1` và `PC_MODAL_CPU=4`.

**Ứng viên C:** B cộng P6 (`PC_FAST_WARM_REUSE=1`, `PC_MODAL_WARM_SECONDS=120`).

P7 và P8 làm sau, tùy kết quả P1 và quyết định của PO.

Điều kiện:
- Một Modal environment thử nghiệm riêng, xóa sau khi xong. Production v21 không bị chạm.
- Cùng L4, BF16, FLA, batch 12, 4 model, policy C, JSON prefix, Fast V2.

| Bước | Arm | Chạy | Đo |
|---|---|---|---|
| 1 | A: worker RC.27 (`219f256`), profile `l4-v19` | R21 lạnh × 3 (cách nhau > 10 s) | Từ spawn tới COMPLETED (telemetry Desktop), `PC_CONTAINER`, setup, batch, elapsed |
| 2 | B | R21 lạnh × 3 | Như trên, cộng `PC_SCOPE_CHECK`, `new_native_files` của batch đầu |
| 3 | C | R21 × 4 liên tiếp trong 120 s (lần 1 lạnh, 3 lần ấm) | `call_index`, `warm_reuse`, elapsed lúc ấm |
| 4 | A và B | Benchmark đóng băng 160 dòng × 1 mỗi arm, cùng ngày | s/20 dòng, nhãn, FAILED, `needs_review`, độ đúng trên nhãn tham chiếu |

Báo cáo gồm:
- median, min và max từng đoạn;
- tổng từ spawn tới COMPLETED (không bỏ chờ cấp tài nguyên hay setup);
- chi phí theo billing.

Tiêu chí:
- Nhãn từng dòng giống arm A, 0 FAILED trên R21.
- Trên 160 dòng: chất lượng không giảm, throughput ≥ 16,9 s/20.

**Ngân sách GPU (ƯỚC TÍNH):**
- R21: 13 lần × ≈ $0,02–0,025 ≈ $0,30.
- Cửa sổ ấm của arm C ≈ $0,03.
- 160 dòng: 2 lần ≈ $0,12–0,15.
- Build image và deploy 3 lần ≈ $0,05.
- **Tổng ≈ $0,50–0,55. Xin trần $1,00.**
- Spike P8 (GPU snapshot) nếu muốn: trần riêng $0,50, chỉ trên môi trường thử nghiệm.

**Trước khi chạy:** phát hành fingerprint mới có chủ đích (thêm `997bf661…` vào danh sách legacy) trên nhánh. Không đụng production và bộ cài chính thức.

## 7. Rủi ro

- Mọi lợi ích ở mục 5 là ƯỚC TÍNH. Số đo thật chỉ có ở mục 1–2.
- Tốc độ đọc Volume dao động 4 lần giữa các lần chạy. Không kiểm soát được, nên cần lặp lại và báo dải giá trị.
- P2 nạp model trước khi biết kết quả kiểm scope. Nếu job dừng ngay, phần nạp bị bỏ (tốn GPU vài chục giây).
- Đổi fingerprint worker cần Cập nhật AI. Bundle job không đổi, nên phiên đang tạm dừng vẫn chạy tiếp được.

---

# Giai đoạn 2: thực nghiệm A/B trên GPU (11/12/2026, PO duyệt trần $1,00)

## 8. Điều kiện

- **Môi trường:** environment Modal riêng `rc28-bench` (app `pc-rc28-bench`, Volume, Dict, Secret riêng). Trọng số, helper và Triton cache được chép từ Volume production ở chế độ chỉ đọc (CPU, 10,09 GB, 66 s). Production `pc-c05-r03-v1` giữ nguyên deployment v21 trước và sau thử nghiệm. Đã xóa toàn bộ environment khi xong và xác nhận không còn container nào.
- **Cố định giữa các arm:** L4, BF16, FLA, batch 12, 4 model, policy C, JSON prefix, Fast V2, cùng dữ liệu, cùng trọng số và cùng Triton cache. Mỗi job được gửi đúng như Desktop gửi (`connect` và `ProductionBackend`): kiểm worker, scope, host scope và phê duyệt như production.
- **Các arm:**

| Arm | Mã worker | Cấu hình | Worker |
|---|---|---|---|
| A | RC.27 (`219f256`) | profile `l4-v19` | `997bf661…` |
| B | nhánh này | `l4-v19` + `PC_FAST_PARALLEL_SCOPE=1`, `PC_FAST_PREWARM=1`, `PC_MODAL_CPU=4` | `e2fba0df…` |
| C | nhánh này (sửa warm reuse) | B + `PC_FAST_WARM_REUSE=1`, `PC_MODAL_WARM_SECONDS=120` | `13869db2…` |

- **Dữ liệu:**
  - R21 là các dòng 600–620 của job production RC.27.
  - Bộ 160 dòng là bộ đóng băng của RC.27 (140 dòng có nhãn người). Với bộ này, Desktop nạp tệp ở chế độ `auto_https_fallback` (như với phê duyệt `audit-`), vì 2 dòng có URL `http`. A và B dùng chế độ giống nhau.
  - Media được worker tải trực tiếp, không đóng băng.
- **Cold start:** mỗi lần chạy lạnh chỉ bắt đầu khi environment không còn container nào. Ba lần A chạy trên ba container khác nhau.
- **Không cache kết quả:** cache đặc trưng nằm trong thư mục riêng của từng job. Warm reuse chỉ giữ model.

## 9. Kết quả R21 (ĐO, median [min–max] giây)

| Đoạn | A lạnh (n=3) | B lạnh (n=3) | C lạnh (n=1) | C container ấm (n=3) |
|---|---|---|---|---|
| Bấm gửi tới spawn (phía Desktop) | 18,2 [17,4–19,3] | 20,4 [17,8–33,8] | 17,5 | 17,7 [17,3–17,8] |
| Spawn tới worker bắt đầu (cấp GPU, khởi động container) | 11,9 [8,6–12,1] | 24,2 [13,4–37,5] | 23,9 | 3,5 [3,2–3,8] |
| Setup (`setup_seconds`) | 28,4 [28,4–37,0] | 36,5 [32,1–37,0] | 35,0 | 14,9 [14,5–15,2] |
| Qwen sẵn sàng (`qwen_ready`) | 25,7 [25,5–33,2] | 37,9 [36,2–38,5] | 36,3 | 18,8 [18,3–19,4] |
| Kiểm phê duyệt (song song ở B và C) | tuần tự, ≈ 4–5 | 4,6 [3,8–5,5] | 4,1 | 4,3 |
| Prewarm | n/a | 23,9 [22,9–25,4] | 23,0 | 4,0 [3,5–4,1] |
| Batch đầu | 17,4 [17,4–17,9], 7 launcher | 7,4 [7,2–7,5], 0 launcher | 7,5 | 6,0 [6,0–7,4] |
| Batch cuối xong (tính từ lúc batcher bắt đầu) | 31,2 [30,5–31,3] | 31,0 [30,6–33,4] | 30,9 | 25,6 [25,3–27,3] |
| Inference (elapsed − setup) | 22,3 [22,2–22,7] | 12,3 [12,1–12,4] | 12,3 | 10,9 [10,8–12,5] |
| Worker elapsed | 50,7 [50,6–59,7] | 48,8 [44,1–49,3] | 47,3 | 26,0 [25,3–27,3] |
| Worker wall | 59,3 [57,1–72,7] | 55,6 [53,5–56,3] | 54,5 | 32,4 [31,6–33,3] |
| Worker xong tới COMPLETED | 8,0 [7,9–12,9] | 7,4 [7,4–7,5] | 5,4 | 7,0 [5,8–7,2] |
| **Spawn tới COMPLETED** | **79,3 [73,7–97,6]** | **87,3 [77,1–98,4]** | 83,9 | **43,4 [40,9–43,5]** |
| **Bấm gửi tới COMPLETED** | **98,6 [91,1–115,8]** | **111,0 [105,1–118,9]** | 101,4 | **61,2 [58,2–61,2]** |

Kết luận (ĐO, trừ khi ghi khác):

1. **Kiểm phê duyệt song song (P2) có hiệu quả thật:** 3,8–5,5 s kiểm phê duyệt được giấu sau lúc nạp model. Worker wall giảm khoảng 4 s (median 59,3 → 55,6). Engine và mọi yêu cầu media vẫn chờ kết quả kiểm.
2. **Build sẵn launcher (P3) chỉ dời thời gian, không giảm đường găng:**
   - Batch đầu bỏ được 7 launcher, nhanh hơn khoảng 10 s (17,4 → 7,4 s).
   - Nhưng bản thân prewarm mất 23–25 s. Nó chỉ bắt đầu được sau khi transformers đã import và Triton cache đã khôi phục (khoảng 15–17 s), và gcc phải tranh CPU với lúc nạp Qwen. Vì job phải đợi prewarm xong, `qwen_ready` trễ thêm khoảng 11–12 s.
   - Batch cuối kết thúc gần như cùng thời điểm ở A và B (31,2 so với 31,0 s).
   - **Không đề xuất P3.**
3. **CPU 4 (P4):** không tách riêng được lợi ích. Spawn tới worker của B chậm hơn A (median 24,2 so với 11,9 s, n=3). Có thể do container 4 CPU khó cấp hơn, nhưng cũng có thể chỉ là dao động; chưa đủ mẫu (SUY RA). **Không đề xuất** nếu chưa có thêm bằng chứng.
4. **Từ phía người dùng, B lạnh không nhanh hơn A lạnh:** từ bấm gửi tới COMPLETED, median là 111,0 so với 98,6 s. Phần chờ trước worker dao động lớn hơn phần tiết kiệm được trong worker.
5. **Container ấm nhanh gấp khoảng 2 lần:** từ spawn tới COMPLETED mất 43 s so với 79–87 s; worker 26 s so với 47–51 s. **Nhưng lợi ích này không đến từ warm reuse (xem mục 11).**
6. **Phát hiện mới:**
   - **Trước spawn mất 17–20 s ở phía Desktop** (từ lúc gọi `submit` tới lúc spawn: lấy function, ghi ledger, tải input lên Volume). Đây là khoảng 20% thời gian chờ của một job nhỏ và chưa từng được đo. Cần đo chi tiết từng bước (chỉ cần CPU, không cần GPU).
   - Trên staging hôm nay, chờ từ spawn tới worker chỉ 9–38 s, so với 66–117 s ở production hôm qua. Điều này khẳng định đoạn chờ đó chủ yếu do hạ tầng dao động.

## 10. Chất lượng (ĐO)

- **R21, so từng dòng với A1:** mọi lần A, B, C lạnh và hai lần C ấm đầu tiên cho **cùng nhãn, cùng confidence (chênh 0,0) và cùng `needs_review`**, 21 FIX và 0 FAILED. **Ngoại lệ là lần C ấm thứ ba: 21/21 FAILED** (xem mục 11).
- **Bộ 160 dòng:**

| Chỉ số | A | B |
|---|---|---|
| Nhãn | 50 PER / 96 FIX / 14 failed | 51 PER / 95 FIX / 14 failed |
| `needs_review` | 56 | 57 |
| PER precision / recall / F1 (trên nhãn người) | 0,980 / 0,645 / 0,778 | 0,980 / 0,658 / 0,787 |
| Accuracy (136 dòng có kết quả) | 0,794 | 0,801 |
| Inference / 20 dòng | 16,69 s | 15,60 s |
| Elapsed / 20 dòng (gồm setup) | 20,41 s | 19,87 s |

- Khác biệt duy nhất là 1 dòng: FIX ở A, PER ở B, nhãn người là PER. Trên các dòng cùng nhãn, confidence chênh nhiều nhất 0,1.
- Prewarm chỉ chạy trên dữ liệu ngẫu nhiên và không chạm model thật, còn kiểm phê duyệt song song không chạm suy luận. Chênh 1 dòng vì vậy nằm trong mức không tất định đã ghi nhận ở RC.27 (RC.26 hai lượt cùng ngày cũng lệch 2/160).
- Chất lượng không giảm. Throughput đạt mục tiêu ≥ 16,9 s/20 dòng: inference 16,7 s ở A và 15,6 s ở B.

## 11. Warm reuse (`PC_FAST_WARM_REUSE`): ba lỗi sẵn có, không an toàn để bật

Tính năng này có từ RC.25 nhưng chưa từng chạy trên GPU.

1. **Volume reload bị từ chối (ĐO, đã sửa trên nhánh).** Lần đầu chạy C, cả ba job ấm FAILED ngay khi bắt đầu, mỗi job sau 4 lần thử của Modal (`Background worker interrupted (RuntimeError)`), trước cả `PC_FAST_CONFIG`.
   - Nguyên nhân gần như chắc chắn: Modal SDK ném `RuntimeError` khi `Volume.reload()` gặp file đang mở, mà runtime được giữ ấm thì vẫn mở trọng số.
   - Lỗi xảy ra trước khối dọn `_WARM`, nên container hỏng tiếp tục làm hỏng mọi job tới trong cửa sổ ấm.
   - Bản sửa (`_reload_models`): chỉ khi container đang giữ runtime đã kiểm hash, worker bỏ qua lần reload đó và ghi `PC_FAST_WARM`. Không giữ runtime ấm thì lỗi vẫn được ném ra như cũ.
2. **Khóa warm không bao giờ khớp (ĐO).** Sau bản sửa, không lần ấm nào có `warm_reuse: 1.0`. Cả ba đều nạp và kiểm hash lại toàn bộ trong cùng tiến trình (prepare 0,3 s, qwen_load 7–8 s nhờ page cache, verify 18–19 s). Suy ra (chưa kiểm chứng): `_warm_key` chứa `repr(config)`, mà trong đó có đường dẫn thư mục tạm riêng của từng lời gọi.
3. **Lần ấm thứ ba hỏng 21/21 dòng nhưng job vẫn COMPLETED (ĐO).** Các dòng gặp `QWEN_ERROR`/`QWEN_RETRY_ERROR`/`NO_VALID_INFERENCE`. Suy ra: mỗi lần nạp lại trong cùng tiến trình chất thêm một bản Qwen lên GPU trong khi `_WARM` vẫn giữ bản trước, và tới lần thứ ba thì hết bộ nhớ.

Hệ quả:
- Không bật warm reuse.
- Lợi ích "container ấm" ở mục 9 có thật, nhưng phải làm lại tính năng này (khóa không phụ thuộc đường dẫn tạm, giải phóng runtime cũ trước khi nạp, kiểm bộ nhớ GPU) và chạy lại trên GPU. Việc đó cần duyệt riêng.
- Với cấu hình production hiện tại (không bật warm reuse, cửa sổ 10 s), hai job liên tiếp có thể rơi vào cùng một container. Trong các lần chạy A hôm nay điều đó không xảy ra. Rủi ro bộ nhớ tương tự chưa được kiểm.

## 12. Tương thích checkpoint RC.27 và fingerprint (ĐO)

- Job 96 dòng tạo bằng client RC.27 trên worker RC.27, được tạm dừng giữa chừng: PARTIAL, pha Recovery chưa chạy, 19 dòng failed chờ Recovery.
- **Cập nhật AI bị từ chối** (`JOB_ACTIVE_OR_UNKNOWN`: "phiên có checkpoint, Tiếp tục để hoàn tất hoặc Bỏ phiên"). Đây là chốt chặn có chủ đích; tôi giữ nguyên, không vượt qua.
- **Client RC.28 chạy tiếp phiên RC.27 trên worker RC.27:** attempt 2 COMPLETED, Recovery khôi phục thêm 5 dòng (failed 19 → 14), bundle `0b9e1d33` giữ nguyên.
- Sau đó Cập nhật AI sang worker mới thành công.
- Client RC.27 từ chối worker mới (`WORKER_VERSION_MISMATCH`), đúng thiết kế: quay lui cần Cập nhật AI từ RC.27.
- **Phát hành fingerprint có chủ đích (trên nhánh, chưa phát hành RC.28):**
  - `997bf661…` (RC.27, v21) được thêm vào `LEGACY_WORKER_SHA256` cùng bundle `0b9e1d33…`.
  - Pin test cập nhật sang `13869db2…`.
  - Test chốt chặn vẫn hoạt động và kiểm cả hai điều trên; không bị tắt.
- Telemetry Desktop mới đã bắt được nguyên nhân của trạng thái UNKNOWN tạm thời: `CALL_DONE_NO_RECEIPT`. Modal đã báo lệnh gọi kết thúc nhưng biên nhận chưa hiển thị; 2,5 s sau trạng thái chuyển sang OUTPUT_READY. Đây là một race vô hại, khớp với UNKNOWN trong job production RC.27.

## 13. Chi phí (billing Modal, environment `rc28-bench`)

- **Tổng: $0,637** (trần $1,00), gồm $0,636 cho app thử nghiệm (mọi lần chạy GPU, deploy và cửa sổ ấm/rảnh) và $0,001 cho bước sao chép trọng số. Đọc lúc 19:59 UTC; giờ cuối có thể được cộng thêm một chút.
- **Các lần chạy GPU:**
  - R21: 3 × A, 3 × B, 4 + 4 × C (lần đầu C có 3 job hỏng, mỗi job thử 4 lần);
  - 160 dòng: 1 × A, 1 × B;
  - tương thích: 1 × 48 dòng, 1 × 96 dòng + 1 lần chạy tiếp.
- **Ước tính theo thời gian container**, với giá L4 $0,74/h, CPU $0,0473/core/h, RAM $0,008/GiB/h:

| Job | Chi phí ước tính | Mỗi sản phẩm |
|---|---|---|
| R21, A lạnh | ≈ $0,020 | ≈ $0,0010 |
| R21, B lạnh (4 CPU) | ≈ $0,025 | ≈ $0,0012 |
| R21, C ấm (gồm cửa sổ rảnh 120 s sau job cuối, ≈ $0,033) | ≈ $0,01 | |
| 160 dòng, A | ≈ $0,07 | ≈ $0,00045 |
| 160 dòng, B | ≈ $0,055 | ≈ $0,00034 |

- **Giới hạn:** billing chỉ chia theo giờ và theo app, nên không tách được chính xác chi phí từng arm.

## 14. Giới hạn của đợt đo

- n=3 mỗi arm lạnh; thời gian chờ hạ tầng dao động mạnh.
- Không lấy được dòng `PC_CONTAINER` của các lần chạy thành công qua bộ lọc `--function-call`; nó chỉ có ở các lời gọi lỗi. Vì vậy chưa tách được thời gian cấp GPU với thời gian khởi động tiến trình. Environment đã xóa nên không lấy lại được.
- Bộ 160 dòng chỉ chạy 1 lần mỗi arm.
- Không chạy qua `ProductClassifierV2.exe`.
- Không đo T4/A10.
- GPU Memory Snapshot chưa được duyệt nên không thử.

## 15. Đề xuất cấu hình cuối (chờ PO duyệt; chưa phát hành RC.28)

1. **Giữ profile `l4-v19`, thêm `PC_FAST_PARALLEL_SCOPE=1`.** Đã đo giảm khoảng 4 s worker, nhãn giống hệt, bảo mật giữ nguyên, chi phí không đổi. Đây là thay đổi duy nhất có lợi đã được chứng minh.
2. **Giữ telemetry** (stage `_at`, `PC_SCOPE_CHECK`, timeline và nguyên nhân UNKNOWN phía Desktop) để đo tiếp ở production.
3. **Không bật** `PC_FAST_PREWARM` (chỉ dời thời gian), `PC_MODAL_CPU=4` (chưa có lợi ích tách riêng) và `PC_FAST_WARM_REUSE` (ba lỗi ở mục 11; một lỗi mới sửa trên nhánh).
4. **Việc tiếp theo có lợi lớn nhất, cần duyệt riêng:**
   - đo và rút ngắn 17–20 s trước spawn ở phía Desktop (không cần GPU);
   - làm lại warm reuse cho đúng (khóa, giải phóng bộ nhớ) rồi chạy lại trên GPU. Đây là cách duy nhất đã đo được tới mức worker khoảng 26 s và từ spawn tới COMPLETED khoảng 43 s.
5. Phát hành cần: chốt cấu hình, cập nhật pin fingerprint lần cuối, chạy lại toàn bộ suite, build bộ cài mới (không ghi đè bộ `219f256`) và Cập nhật AI ở production sau khi người dùng hoàn tất các phiên đang tạm dừng.

# Giai đoạn 3: điểm nghẽn phía Desktop và warm reuse (local/mock, $0, base `8416719`)

PO yêu cầu ngày 11/12/2026: đo và tối ưu 17–20 s phía Desktop trước spawn, sửa tận gốc warm reuse; không gọi GPU; giữ
production v21 và bộ cài `219f256`; không push, không phát hành. Không có lệnh Modal nào được gọi trong giai đoạn này.

## 16. 17–20 s trước spawn: phân rã

Nguồn: dữ liệu ĐO của giai đoạn 2 (19 lần submit/resume) cộng đếm từng lượt gọi trong mã.

- Spawn RPC đo từ Desktop: 0,51–0,54 s. Đây là độ trễ một lượt round trip tới API Modal.
- Submit có 2 lần gọi `check_connection_scope`: 17,0–21,1 s (median khoảng 17,7 s).
- Resume trên worker RC.27 (chỉ 1 lần gọi, vì không kiểm cấu hình legacy): 13,1 s.
- Hệ quả: mỗi lần gọi probe tốn khoảng 4,6 s. Probe là container CPU `single_use`, luôn lạnh, và phải nạp module app; trong
  container GPU, riêng bước import mất 3,2 s. Phần còn lại khoảng 8,5 s là khoảng 17 round trip tuần tự, khoảng 0,5 s mỗi lượt.

Đường submit cũ (`transport.check()` rồi `submit_attempt`):

| Bước | Round trip | Probe |
|---|---|---|
| `check`: workspace, deployment (2), 3 hydrate, hydrate scope function | 7 tuần tự | |
| `check`: phạm vi + fingerprint worker, rồi cấu hình baked | | 2 |
| `check`: tra deployment lần cuối | 2 tuần tự | |
| `submit_attempt`: 3 hydrate, hydrate worker, claim, upload (2), spawn | 9 tuần tự | |

Release Desktop luôn áp profile `l4-v19`, nên luôn có kiểm cấu hình. Vì vậy mọi submit production đều trả 2 probe.

## 17. Thay đổi phía Desktop (không bỏ bước kiểm nào)

1. **Gộp hai probe thành một** khi worker đã xác nhận là worker hiện tại:
   `check_connection_scope(scope, worker, None, config)` chỉ trả True khi cả ba điều kiện cùng đúng, đúng bằng hội của hai lần
   gọi cũ. Nếu kết quả là False, gặp lỗi, hoặc gặp worker có chữ ký cũ, Desktop chạy lại đúng chuỗi cũ. Nhờ vậy lỗi vẫn được
   phân loại như trước (`WORKER_VERSION_MISMATCH` stage `deploy_config`, `SCOPE_MISMATCH`, legacy). Worker legacy và các chế
   độ `reconcile_only` / observe giữ nguyên lần gọi cũ. Từ RC.26 trở đi, worker đều nhận đủ 4 tham số.
2. **Gửi các lookup chỉ đọc cùng lúc:** workspace, deployment, 3 handle storage và scope function. Kết quả vẫn kiểm theo thứ
   tự cũ nên lỗi đầu tiên vẫn ra mã cũ. Probe chỉ được gửi sau khi mọi lookup đã đạt; test kiểm rằng khi lookup hỏng thì
   không có probe nào được gửi.
3. **`lookup_deployment` dùng `app_id` đã bind:** tên app và lịch sử deployment được hỏi trong cùng một round trip. Nếu tên
   app trỏ sang app khác, hàm trả id khác, không bao giờ bằng binding.
4. **`submit_attempt`:** resolve storage, ledger và worker cùng lúc, vẫn so với binding. Claim, upload và spawn giữ tuần
   tự, vì claim bảo vệ khỏi ghi đè attempt.
5. **Telemetry Desktop:** dòng log `PC_SUBMIT_TIMING` ghi thời lượng check (lookups, probe, final lookup) và submit
   (resolve, claim, upload, spawn). Chỉ có thời lượng, không có dữ liệu.

Không đổi: `single_use_containers=True` của probe. Container ấm sẽ giữ Secret cũ, làm chậm hiệu lực thu hồi phạm vi, nên
phương án này bị loại vì lý do bảo mật.

**Đo bằng mock** (`scripts/rc28_presubmit_mock_bench.py`): SDK giả chèn 0,5 s mỗi round trip và 4,6 s mỗi probe, hiệu
chỉnh theo số đo ở trên. Mã cũ là bản export của `8416719`; mã mới là nhánh hiện tại. Mỗi bên chạy 3 lần.

| Đo (giây) | Cũ `8416719` | Mới |
|---|---|---|
| Connect | 20,1–20,2 (lần đầu 28,6, khởi động) | 11,5–12,3 |
| Check lúc submit | 14,6 (2 probe) | 5,85 (1 probe) |
| `submit_attempt` | 4,55 | 3,05 |
| **Submit tới spawn** | **19,09 / 19,13 / 19,15** | **8,90 / 9,00 / 9,05** |

Mock cũ (19,1 s) khớp khoảng đo thật (17–21 s). Ước tính giảm khoảng 10 s mỗi job (khoảng 53%); đây là ƯỚC TÍNH, chưa đo
thật. Phần còn lại gồm probe bắt buộc (4,6 s) và 9 round trip tuần tự cần thiết. Hướng tiếp có thể làm là rút ngắn thời
gian import của container probe (openpyxl và numpy kéo theo qua `production` → `io`); cần đo trên Modal CPU, chưa làm.

## 18. Warm reuse: nguyên nhân gốc (bằng chứng từ log giai đoạn 2)

1. **Khóa không bao giờ khớp.** `_warm_key` chứa `repr(RuntimeConfig)`, mà `model_dir` là thư mục tạm ngẫu nhiên của từng
   call (`/tmp/c05-background-…/models`). Log c2: mọi call ấm vẫn `qwen_load` 6,9–8,4 s và băm lại trọng số khoảng 18 s.
   Không có dòng `warm_reuse`. Test cũ truyền `config="cfg"` cố định nên không thấy lỗi này.
2. **Hai bản Qwen trên GPU.** Runtime cũ được giữ trong `_WARM` suốt lúc call mới nạp bản mới. Đỉnh bộ nhớ là hai bản
   cộng activation trên L4 24 GB. Call ấm thứ ba: batch 1 chạy 7,4 s rồi mọi batch, kể cả batch retry 1 dòng (0,2 s),
   đều lỗi `QWEN_ERROR`, 21/21 FAILED. Khả năng cao là hết hoặc phân mảnh bộ nhớ CUDA (SUY LUẬN; log không ghi loại lỗi).
3. **Volume reload bị từ chối** vì runtime thường trú còn mở file trên Volume models. Bản vá ở giai đoạn 2 chỉ nuốt lỗi.
4. **Triton:** mỗi call ấm restore lại cache vào thư mục tạm mới (4,2–4,8 s).

## 19. Thiết kế lại (`fast_v2/warm.py`, chỉ bật khi `PC_FAST_WARM_REUSE=1`)

- **Khóa:** gồm bundle worker, mọi biến `PC_*` của container, mọi trường runtime trừ `model_dir`, và revision model đã
  pin. Không có đường dẫn, dòng dữ liệu hay digest input.
- **Vòng đời:** tối đa một runtime thường trú. `begin_call` chạy trước Volume reload và trước khi đọc dữ liệu khách. Nếu
  không dùng lại, runtime cũ được giải phóng trước (bỏ tham chiếu, `gc`, `empty_cache`) rồi mới nạp; không bao giờ nạp khi
  còn runtime khác.
- **Volume reload:** chỉ bỏ qua khi dùng lại runtime đã kiểm, vì trọng số của nó không đọc lại từ Volume. Mọi trường hợp
  khác reload nghiêm ngặt như container mới. Nếu reload vẫn bị từ chối, container được cho nghỉ.
- **Trọng số:** khi giữ runtime, ghi checksum bitwise (tổng nguyên chính xác của byte) của mọi tensor Qwen và CLIP. Trước
  mỗi lần dùng lại phải khớp lại. Nếu lệch hoặc không tính được, runtime bị giải phóng và job nạp lạnh với đầy đủ bước kiểm
  SHA-256 file. Lỗ hổng còn lại, ghi rõ: checksum lấy lúc giữ (cuối job 1), không phải ngay sau lúc nạp. Biến đổi trọng số
  trong job 1, nếu có, cũng ảnh hưởng chính job 1 giống đường lạnh. Mã chỉ suy luận trong `inference_mode`.
- **VRAM:** nếu sau khi giải phóng vẫn còn hơn 512 MiB, hoặc khi dùng lại thấy nhiều hơn lúc giữ, hoặc CUDA context
  hỏng, thì gọi `stop_fetching_inputs` rồi báo lỗi trước khi đọc dữ liệu. Retry của Modal chạy trên container mới.
- **Cô lập:** chỉ giữ `Runtime` (model), báo cáo dependency và view Triton cache của container (chỉ artefact trình biên
  dịch). Dòng dữ liệu, media, feature cache, classification cache, checkpoint, engine và batcher đều theo từng call.
- **Triton:** thư mục cache theo container khi bật warm. Lần nạp lạnh restore một lần; khi dùng lại thì không restore nữa.
- Job hỏng thì không giữ gì. Đổi cấu hình thì giải phóng trước khi nạp. Resume vẫn kiểm runtime pin.
- Profile ứng viên chỉ dùng phía Desktop, không phải mặc định: `l4-v20-candidate` (V19 + parallel scope) và
  `l4-v20-warm-candidate` (thêm warm reuse, scaledown 120 s). Prewarm và 4 CPU tắt. `RELEASE_PROFILE` vẫn là `l4-v19`.

## 20. Kiểm thử (đã chạy)

| Lệnh | Kết quả |
|---|---|
| `runtime/r25-test-env` python `-m pytest tests` | 878 passed, 1 skipped, 0 failed (241 s) |
| `tests/perf/test_rc28_warm.py` với torch 2.11 CPU thật (venv tạm) | 17 passed (gồm checksum bf16/fp32/uint8/byte lẻ) |
| `tests/ui/test_rc28_presubmit.py` | 15 passed |

Test end-to-end chạy qua `execute_background` với fast engine:
- 2 job liên tiếp chỉ nạp model 1 lần, phân loại lại mọi dòng, kết quả giống hệt nhau, chỉ có 1 lần bỏ qua reload;
- đổi cấu hình thì runtime cũ đã được giải phóng trước khi nạp;
- call hỏng thì không giữ runtime.

Ghi chú khác:
- Python hệ thống thiếu pythonnet nên test self-check packaging lỗi ở đó. Môi trường test chuẩn đạt.
- Pin fingerprint đổi sang `083e96c2…`. `13869db2…` chỉ chạy trên app staging đã xóa nên không thêm vào danh sách legacy.

## 21. Kế hoạch benchmark GPU tối thiểu (CHƯA chạy, cần PO duyệt)

Mục tiêu: xác nhận trên L4 thật rằng warm reuse đúng (không nạp trùng, VRAM ổn định, kết quả giống hệt cold) và đo mức
giảm thật phía Desktop.

Điều kiện:
- Environment staging riêng `rc28-bench`, `min_containers=0`, `max_containers=1`.
- Sao chép trọng số chỉ đọc như giai đoạn 2.
- Cùng 21 dòng R21. Production v21 không bị chạm tới.
- Xóa toàn bộ sau khi chạy và xác nhận không còn container nào.

| Bước | Lần | Đo |
|---|---|---|
| Deploy `l4-v20-warm-candidate` | 1 | `PC_SUBMIT_TIMING` thật cho mọi submit |
| R21 lạnh (container mới) | 1 | so với A/B giai đoạn 2 |
| R21 nối tiếp trong cửa sổ 120 s | 4 | `warm_reuse`, `PC_FAST_WARM` allocated_mb, setup, spawn→COMPLETED, nhãn/confidence/needs_review so với lạnh và A1 |
| 160 dòng trên container ấm | 1 | chất lượng so với A/B giai đoạn 2 |
| Deploy `l4-v20-candidate` và R21 lạnh (scaledown 10 s) | 2 | ứng viên không warm |

Ước tính chi phí theo đơn giá giai đoạn 2 (L4 $0,74/h, CPU và RAM khoảng $0,16/h):

| Khoản | Ước tính |
|---|---|
| Chuỗi lạnh + 4 ấm (khoảng 380 s GPU, gồm 120 s rảnh cuối) | khoảng $0,10 |
| 160 dòng | khoảng $0,04 |
| 2 R21 lạnh không warm | khoảng $0,04 |
| Build image, probe, sao chép | khoảng $0,02 |
| **Cộng** | **khoảng $0,20–0,25** |

Đề xuất trần **$0,40**. Dừng sớm nếu bất kỳ call ấm nào nạp model lần hai, VRAM tăng, hoặc kết quả lệch với lạnh.
