# RC.28: nghiên cứu hiệu suất, giai đoạn 1 (11/12/2026, $0)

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
