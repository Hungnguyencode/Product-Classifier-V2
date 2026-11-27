# C09 · Bàn giao thử nghiệm V2.1

Nhánh `feature/c09-ai-quality` từ `4f90976`. Đối chiếu báo cáo A09 tại `d4ad58b` với CSV chẩn đoán private, cohort, nhãn PO, artefact V1/V2, SQLite và snapshot C08. Không dùng holdout độc lập.

## Bằng chứng thực tế

- C08 V2 tái tính đúng TP 192 / TN 296 / FP 7 / FN 69 / failed 36. Trong 36 failed, 34 không có media giải mã được và 2 có `QWEN_INVALID_OUTPUT` cùng `NO_VALID_INFERENCE`. Manifest xác minh 986/1.089 tham chiếu có byte. Bản predictions V2 trùng byte bản tải về từ attempt. SQLite C08 khớp chữ ký baseline và kiểm đủ 600 dòng với mã mới.
- Baseline weighted conditional đạt accuracy 84,577514%, precision 93,708434%, recall 53,425228% và F1 68,052332%. Weighted accuracy toàn cohort 78,342247%. Coverage raw 94%. Thông lượng baseline 562,13 dòng/giờ.
- Đối chiếu đủ 112/112 mục CSV A09 với nhãn PO, trọng số, mapping và loại lỗi từ predictions lưu. Kiểm byte trước decode. 9/9 ảnh nhóm mực trắng dùng alpha và đổi khi compositing nền tương phản. Trong 30 ảnh từ nhóm TN so pixel được, 28 giữ nguyên và 2 đổi. Bốn tham chiếu TN không có byte và bốn PDF không nằm trong kiểm pixel này. Không có phép đo nhãn mới từ kiểm pixel.
- Hai lỗi Qwen chỉ còn mã lỗi và timing. Parser V2 thực sự từ chối mã evidence ngoài danh sách và văn bản bao quanh không phải fence hợp lệ. Nguyên nhân cụ thể của hai dòng vẫn chưa biết. Timing không loại trừ bị cắt ở giới hạn token. Cơ chế prompt gây FN trên ảnh đời thường và chữ nhỏ cũng là giả thuyết từ các mẫu A09.

## Triển khai và giới hạn

| Candidate | Thay đổi |
| --- | --- |
| A | Nền trung tính quyết định từ độ sáng và alpha, giữ nguyên màu pixel opaque. Parser chỉ phục hồi một JSON hợp lệ với wrapper lành tính đã hỗ trợ. Mã evidence ngoài schema bị bỏ kèm cờ review. Chỉ các alias tường minh được chuẩn hóa. Diagnostic dùng mã cố định, không ghi raw Qwen. |
| B | A cộng hướng dẫn về tên/ngữ cảnh cá nhân trong artwork, ảnh thường ngày và thú cưng, kèm các đối chứng thương mại, chữ ký nghệ sĩ, fandom và mockup. |
| C | B cộng giả thuyết chân dung chuyển tranh và nhiều thú cưng có bằng chứng cụ thể. Chỉ chạy ở lane thử nghiệm. |

V1 và V2 mặc định giữ hành vi cũ. Package production vẫn dùng policy V2. Candidate có fingerprint riêng theo prompt, parser và alpha, dùng cache theo ảnh đã compositing và checkpoint riêng. Qwen dùng cùng số lần gọi theo pipeline hiện tại, bao gồm đường retry OOM đã có. Mã model, giới hạn media, hợp đồng remote, UI và export giữ nguyên. Bundle notebook C06 được dựng lại để kèm module import mới. Bằng chứng GPU C06 đã ghi giữ nguyên.

Manifest private `runtime/c09/challenge-v1.json` có 95 dòng, gồm 40 TN, 8 TP, 38 FN, 7 FP và 2 lỗi parser. Tập gồm toàn bộ ca alpha, nhóm FN có trọng số cao, và đối chứng từ A09. SHA-256 `8dc03a909e74352cb3698a0e394cf115cd74decf283cd6d855391ffc89b07689`. Bundle challenge chỉ gửi media và input đã chọn khi có scope khớp hash. Nhãn, trọng số và nhóm lỗi ở local. Evaluator chiếu baseline đã lưu, giữ conditional/all-cohort, và đối chiếu hash, policy, model, mapping, runtime và media. C08 là dữ liệu phát triển sau A09.

## Kiểm thử và bước tiếp theo

`python -X utf8 -m pytest -q tests/fixture_checks tests/parity tests/io -ra --tb=short` đạt 200. Bao gồm V1 parity, alpha, parser, cache, resume/checkpoint, C08 và export. Fixture đi qua pack → lane B → partial/resume → chấm local với model giả lập. Chưa có kết quả chất lượng hay thời gian V2.1 trên GPU.

Chạy A/B trên cùng challenge khi được cấp quyền, chạy C nếu cần kiểm giả thuyết chân dung. Chọn một candidate để chạy đủ 600 dòng. Cần cùng môi trường C08 để mở so sánh chính thức. Đánh giá precision trên đối chứng vì nền mới có thể đổi focus thị giác, parser có thể nhận một nhãn đúng schema nhưng sai ngữ nghĩa và prompt nhạy hơn có thể tăng FP. Chưa chạy GPU, upload hay merge. [Lệnh PowerShell và quy trình Kaggle](../../verification/c09/README.md).
