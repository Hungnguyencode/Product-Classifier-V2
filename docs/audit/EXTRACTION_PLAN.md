# C01 · Kế hoạch trích xuất V1

Đề xuất để PO xét tại G1. Nguồn oracle là Main/Resume đã xác minh và fixture đã review. [Bản đồ cell và chữ ký nguồn](LEGACY_AUDIT.md).

## Module và interface đề xuất

| Biên | Interface đề xuất | Hành vi V1 phải giữ |
|---|---|---|
| `io` | `load_v1_csv(path) -> Dataset`, `row_signature(fields) -> str` | Schema sáu trường theo thứ tự, UTF-8 BOM `;`, giá trị gốc, index theo dòng. Dataset hash trên byte và row hash trên JSON V1. Tách bootstrap ghi CSV nhúng khỏi import module. |
| `engine.media` | `MediaLoader.load_row(index, fields) -> FetchResult` | Thứ tự URL/page, trim/dedup, HTTP retries, giới hạn media, quy tắc chọn thumbnail sau decode. `FetchResult` giữ danh sách artwork và lỗi theo thứ tự. |
| `engine.evidence` | `ocr(image)`, `face_count(image)`, `clip(image)` | Default, sentinel, resize, 11 caption có thứ tự, score rounding và margin. Khởi tạo adapter chủ động, fail/degrade như V1 trước khi xét thay đổi. |
| `engine.qwen` | `generate(image, messages, image_limit) -> str`, `parse_v1(text) -> dict or None` | Bốn model giữ nguyên, model Qwen và processor params, generation, trim prompt, regex parse và CUDA OOM retry. Truyền dependencies qua test stub. |
| `policy.v1` | `build_messages(fields, evidence, artwork)`, `combine_row(fields, fetched, classify_image) -> RowResult` | System/user prompt chính xác, metadata giới hạn ký tự, order và tie-break, lỗi mixed, threshold, provisional label, review flag và sentinel. Duy trì chi tiết per image làm oracle. |
| `engine.cache` | `get(image_key)`, `put(image_key, detail)` | SHA-256 pixel + kích thước. Shallow copy và override source/URL/page/cache flag, không cache detail lỗi. Dựng cache theo đúng thứ tự đọc checkpoint. |
| `jobs` | `restore(dataset, run_signature, paths)`, `pending(retry_failed)`, `append_result(index, result)`, `export_snapshot()` | Pre-restore của R, first-wins trừ nâng failed, cache last-wins, append/fsync, snapshot partial và export order. Khi cần parity CSV, giữ schema V1 và đối chiếu index qua JSONL. |
| Orchestrator | `run_v1(dataset, config, adapters, store)` | Tách default Main và Resume. Prefetch 8, 4 download worker, một inference loop theo as_completed, short-circuit inference per row, không cập nhật status nếu ghi lỗi. |

Thứ tự triển khai sau gate được đề xuất là chốt test oracle, tách các hàm IO/signature và policy thuần, tách media/evidence/Qwen/cache, rồi ghép jobs và orchestrator. Chạy differential ở từng biên trước khi chạy end-to-end. Backend, SQLite, UI và remote PoC có gate riêng.

## Ranh giới thay đổi

| Nhóm | Nội dung |
|---|---|
| V1 parity | Giữ bất biến bốn model, prompt, config, cache và các corner case. Mô phỏng cả Main retry failed và Resume skip failed. So nhãn, status, review, confidence, evidence và thứ tự tác dụng phụ bằng fixture xác định. |
| V2 business | PO chốt priority/tie-break, bảo toàn bằng chứng cá nhân độc lập trong illustration/tarot/religious, xét ngữ cảnh style và artwork của thumbnail. Dùng only-valid evidence cho mixed media, failed kỹ thuật nếu toàn bộ lỗi, giữ PER/FIX với metadata review. Giữ ảnh hoặc tên cá nhân cụ thể là tín hiệu độc lập, tránh yêu cầu editable/placeholder, suy đoán public figure hay dùng lại Final QA auto-relabel. Oracle theo policy/fixture đã duyệt, không lấy số lượng final làm mục tiêu. |
| Độ bền và tối ưu | Key cache theo context và version, fingerprint đầy đủ, giới hạn RAM/decode, checkpoint transaction, bảo mật URL/export và log, batching, worker/model placement. Mỗi thay đổi có commit/test riêng sau parity. Đo số liệu trước khi chọn cấu hình. |

## Risk register và differential tests

| Rủi ro và bằng chứng | Cách xác minh trong C02 hoặc gate tiếp theo |
|---|---|
| **Cache sai ngữ cảnh**. M15:11–12,90–100 bỏ title/type, source, prompt/revision. Cache hit đổi metadata về artwork hiện tại và có thể giữ lý do cũ. | Chạy cùng RGB với hai title/type và design/thumbnail, đảo thứ tự và warm restore. V1 phải tái hiện kết quả phụ thuộc thứ tự. Kiểm thử riêng key mới gồm context thực dùng, source, policy, model/processor revision và preprocess khi được duyệt. |
| **Mixed invalid/valid**. M15:154–174 đếm detail lỗi vào uncertain nếu vẫn có detail hợp lệ. Review không ngăn provisional PER. | So valid FIX + invalid với margin dưới/bằng/trên 0,03, valid PER + lỗi trước/sau, valid uncertain + invalid, tất cả invalid, hòa confidence và confidence ngay 0,76. Khóa reason, confidence, error order, review, số lần inference. PO cung cấp oracle V2 cho mixed. |
| **Fingerprint thiếu cấu hình**. M5:35 bỏ prompt, model revisions, helper mode và một số preprocess. | Mutate từng config/row/byte, đối chiếu quy tắc V1 cho reuse và reject. Thiết kế fingerprint versioned bao gồm đầy đủ config, prompt, phiên bản packages, bốn model artifact/revision, schema/preprocess và options có tác động. Xác minh cache/checkpoint cũ trước khi migration. |
| **Helper suy giảm**. M11:5–53 cho chạy khi thiếu helper. M15:14–53 dùng sentinel khác nhau. Review kiểm tra helper object và Qwen error, nên có thể bỏ sót lỗi OCR/face/CLIP từng ảnh. | Mock init fail, sentinel, exception từng ảnh, OCR tuple/new type, YuNet box/no box, CLIP pooled/tensor/caption ties. So metadata prompt sinh ra, review flag và output. Chốt observability và mục tiêu coverage riêng. |
| **Queue/RAM và thứ tự**. M19:9–29 giữ cả future batch, tổng pixel load phụ thuộc media. Thứ tự completion đổi cache hit và batch bị giữ bởi dòng chậm. | Dùng controlled futures, so thứ tự kết quả/checkpoint, early PER và số fetch. Đo backlog, peak RAM/VRAM, disk checkpoint và throughput cold/warm trên corpus được phép. Thêm phương án byte/pixel budget ở nhánh tối ưu. |
| **Resume và export ngắt giữa chừng**. R9 rewrite trực tiếp, M17 restore first-wins cho row và last-wins cho cache. CSV replace từng tệp. | Synthetic JSONL với record trùng, signature sai, partial cuối, working vs sorted input, nâng failed, detail key trùng. Mô phỏng ngắt trước/sau fsync, giữa các lần replace, đối chiếu pending Main/Resume và trạng thái partial. Chuẩn hóa publication generation khi được duyệt. |
| **PDF/image limits và thumbnail**. M13:53–98 chỉ năm trang đầu, có thể giữ nhiều bitmap trong row. Truncated image được bật. Thiếu PDF exception-safe close. | Tạo PDF 0/1/5/6 trang, encrypted/corrupt và ảnh tổng hợp alpha/EXIF/giới hạn pixel. So bytes/pixel hash, trang đã đọc, flag lỗi/review, thứ tự trang. Test decode design thành công + inference lỗi vẫn không dùng thumbnail trong V1. |
| **URL auth và riêng tư**. M13 cho redirect, kiểm scheme bằng prefix, không có provider auth/allowlist. M7, M13, M15, M17, R21 và ZIP có thể lộ URL, OCR, tên, metadata hoặc dữ liệu lỗi trong logs/exports. | Stub session cho 401/403/404/410/5xx, redirect, timeout, response rỗng, cap boundary và lỗi đọc. Kiểm chính sách egress/redirect, quyền truy cập provider, redaction kể cả traceback và template/log/output; test formula injection cho export khi được duyệt. |
| **Drift và thiếu provenance**. Dependency ranges và model revision mở. `download` là snapshot chạy dở. Stage hậu xử lý thiếu tài liệu thực thi. | Đóng băng package/runtime/model revision, xác nhận log Kaggle và stage artifact nếu có. Cô lập final và FN78 khỏi oracle core. Không dùng kết quả benchmark C01 để suy ra inference hoặc thời gian baseline hiện tại. |

## Dữ liệu và tiêu chí G1b

1. Review A01 và lập bảng expected cho từng tình huống. Chạy legacy qua danh sách hàm đã đọc và trích xuất tối thiểu, trên cùng synthetic fixture và cùng stub. Không chạy bootstrap notebook. Kiểm spy call order, exact prompt/metadata và lựa chọn ảnh/page, per-image observations, row status/label/review, checkpoint và export. Chuẩn hóa trường thời gian/đường dẫn môi trường khi so sánh.
2. Với media thật, đợi PO và chủ dữ liệu phê duyệt bằng văn bản quyền dùng, địa điểm xử lý, thời hạn giữ và quyền xem. Chọn cohort tối thiểu đại diện thumbnail, nhiều ảnh, PDF, corrupted, lỗi tải và uncertain. Snapshot byte và content type theo index/ordinal trong vùng truy cập hạn chế, manifest hash nội bộ, đại diện lỗi tải bằng fixture, không commit/copy URL, ảnh hay token. Freeze model revisions và config, ghi versions/hardware. Hai phía chạy trên cùng snapshot, không phụ thuộc nội dung URL thay đổi.
3. Fixture xác định phải đạt 100% parity theo G1b. Lưu diff theo mã index được cấp quyền và phân loại sai khác về media, helper, generation, cache, agg hoặc restore. Tiếp tục điều tra mọi model drift. Giữ dữ liệu benchmark original immutable, FN78 chỉ dùng phát triển và preregister holdout độc lập nếu đánh giá V2.
4. Khi có PO approval riêng, đo cold/warm, wall time từ bootstrap đến export, rows/h, p50/p95 theo download/decode/OCR/YuNet/CLIP/Qwen, utilization, peak RAM/VRAM, lần retry/OOM và tỷ lệ lỗi. So cùng corpus, thay một biến mỗi lần. Chưa có bằng chứng để chọn hai GPU hoặc hứa tốc độ 5–7 giây/dòng.
