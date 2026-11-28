# R01 · Handoff và checklist Phase 7

Nhánh `feature/h01-independent-holdout`, base `9ad39a325ef9930ffc6c4cfdcbf04876c37f0e3a`. R01 ghi quyết định giữ V2 Baseline và đóng nghiên cứu AI. Tài liệu này chuyển giao sang QA độc lập trước khi PO quyết định merge, nghiệm thu hoặc phát hành. [Quyết định engine và các benchmark](R01_RESEARCH_CLOSEOUT.md).

## Hợp đồng nhị phân

| Lớp hệ thống | Hợp đồng đã đối chiếu | Bằng chứng trong repo |
|---|---|---|
| API production và worker | `completed` chỉ đi cùng `classification=PER\|FIX`. `failed` đi cùng `classification=null` và confidence null. Trạng thái job `FAILED` thuộc vòng đời remote. | [Validator artifact](../../src/product_classifier/production_artifacts.py), [API C05](C05_CONTRACT.md), [kiểm thử backend](../../tests/parity/test_production_backend.py) |
| UI | PER và FIX là nhãn sản phẩm, bộ đếm FAILED hiển thị “Lỗi xử lý”. Demo tách riêng với nút chạy AI thật. Chỉ cập nhật đếm theo dòng từ artifact đã xác minh. | [Local UI](../../src/product_classifier/local_ui.py), [kiểm thử UI](../../tests/ui/test_local_ui.py), [hướng dẫn tiếng Việt](../LOCAL_UI_GUIDE.md) |
| Xuất tệp | PER vào `Personalized.csv`, FIX vào `Fixed.csv`, lỗi vào `Failed.csv` với classification trống. Combined CSV/XLSX giữ đủ dòng kết quả theo index gốc. Tệp complete thỏa PER + FIX + failed = tổng input, đúng một bản ghi mỗi index. Xuất partial cần bật rõ ràng và chỉ gồm dòng đã xử lý. Sáu trường gốc được ghép theo index, với escape chống công thức tại bước xuất. | [IO và export](../../src/product_classifier/io.py), [kiểm thử conservation, partial và formula](../../tests/io/test_io.py) |
| Nhãn nghiên cứu | `UNABLE_NO_MEDIA` chỉ đánh dấu thiếu nhãn tham chiếu H03. Fixture kiểm tra evaluator báo thiếu nhãn và lỗi riêng. | [Evaluator H03](../../verification/holdout/evaluate.py), [kiểm thử holdout](../../tests/parity/test_independent_holdout.py) |

## Nghiệm thu vận hành

| Hạng mục | Bằng chứng có sẵn | Việc còn phải xác minh |
|---|---|---|
| CSV/XLSX | Kiểm thử CSV dấu chấm phẩy/dấu phẩy, BOM, đối chiếu XLSX, lỗi schema, sáu trường và thứ tự. | Trên máy Windows đích, nhập một CSV và một XLSX được duyệt, kiểm tra import và thông báo lỗi bằng tiếng Việt. |
| Employee Start | UI localhost đã tích hợp C05, với chế độ giả lập tách riêng. Kiểm thử nối UI → backend C05 bằng provider giả lập. | Nhân viên bấm **Phân loại bằng AI thật** và đi hết một lượt UI → private job C05 → artifact → tải năm tệp. |
| Remote GPU và HTTPS | C07 GPU synthetic đã xác minh private script, worker C05, SQLite resume và export. H03 chạy gói nghiên cứu với media đóng băng. Kiểm thử offline kiểm host, redirect và DNS. | Nghiệm thu đường C05 thật với HTTPS đã duyệt, gồm design, nhiều artwork, thumbnail fallback, từ chối host/redirect ngoài phạm vi và ca media không truy cập được. |
| Progress | UI poll trạng thái, hiển thị số dòng đã xác minh. `UNKNOWN` được biểu diễn riêng. | Đối chiếu trạng thái UI với provider khi đợi, đang chạy, đã có artifact, partial và complete. Xác nhận UI không báo thêm dòng đang xử lý khi chưa có artifact và không gửi lại mù sau `UNKNOWN`. |
| Checkpoint và phục hồi | C07 GPU synthetic đi 2/6 rồi 4/6. Kiểm thử A04 bao phủ restart, trùng submit/resume, checkpoint gần nhất và export stale. | Tạo một partial có chủ đích trên đường UI, thoát/mở lại app và resume từ checkpoint đã xác minh. Kiểm hash cha, giữ bản ghi đã commit, kiểm đủ index. Với hard kill, xác minh chỉ phần từ checkpoint hợp lệ gần nhất được phục hồi. |
| PER/FIX/FAILED exports | Kiểm thử round-trip và C07 xác minh đủ năm tệp. | Mở năm tệp trên máy đích, đối chiếu số dòng, index, nhãn rỗng của failed, sáu trường và chữ tiếng Việt. Kiểm xuất partial khi có chủ đích. |
| Cấu hình admin | C05 dùng config local bị Git ignore, tham chiếu phê duyệt, allowlist và credential CLI bên ngoài repo. Single GPU mặc định. | Admin xác minh provider, dữ liệu, host, retention và quyền vận hành production theo phạm vi thật. Kiểm credential lỗi, quota, cấu hình thiếu và log đã bỏ thông tin nhạy cảm. Quyền cho H03 chỉ áp dụng theo phạm vi của lượt nghiên cứu. |
| Tài liệu tiếng Việt | Guide nhân viên/admin có trong repo, có runbook kỹ thuật C05. | Rà lại hướng dẫn trên bản Windows giao thực tế, gồm cài đặt, quyền truy cập, khôi phục, vị trí export và kênh hỗ trợ. |
| Đóng gói Windows | Có `scripts/launch_local_ui.bat`, dùng Python trên PATH và mở browser localhost. Chưa có installer Windows hoặc bằng chứng install/upgrade/rollback trên máy đích. | Chốt hình thức giao bản Windows. Tạo gói có phiên bản, hướng dẫn và nguồn tái lập. Kiểm trên máy sạch, không có checkout riêng của developer. Ghi SHA-256, phụ thuộc, rollback và cách giữ dữ liệu job/credential ngoài gói. |

Nguồn vận hành [C05 runbook](C05_RUNBOOK.md), [phạm vi smoke C07](../../verification/c07/README.md), [cổng G5–G7](../../ACCEPTANCE_CRITERIA.md).

## Kiểm thử offline R01

Windows, Python 3.12.6, pytest 8.4.2. Bộ kiểm thử chính thức nằm trong `tests/`.

| Lệnh và phạm vi | Kết quả |
|---|---|
| `python -X utf8 -m pytest -q tests -ra --tb=short`, cho phép loopback ngoài sandbox | **240 đạt, 0 lỗi, 0 bỏ qua**, 66,74 s. |
| `python -m pytest -ra tests`, trong sandbox | 232 đạt, 8 lỗi, 0 bỏ qua. Tám ca UI không kết nối được localhost (`WinError 10013`), rồi đều qua trong lần chạy có loopback. |
| `python -X utf8 -m pytest -q runtime/c08-final-qa --tb=short`, bản QA lưu cục bộ ngoài Git | 8 đạt, 2 lỗi, 0 bỏ qua. Hai ca của bộ A07 gốc dùng chunk resume thay đổi giữa hai lượt và record prediction thiếu `media_cohort`. Cả hai bị chặn bởi hợp đồng hiện hành. |
| `python -m pytest -ra`, discovery mặc định trong sandbox | 240 đạt, 10 lỗi, 0 bỏ qua. Discovery thu thêm 10 ca A07 ngoài Git và kết quả gộp đúng tám lỗi loopback cùng hai ca A07 gốc. |

Đã kiểm các liên kết nguồn và sáu SHA-256 báo cáo tổng hợp. R01 giữ nguyên mã runtime, UI và các ca kiểm thử.

## Kế hoạch merge đề xuất

1. Antigravity review độc lập commit R01, tái kiểm chứng số liệu H03 từ output được phép đọc, so phạm vi diff và chạy suite offline. Giữ handoff này riêng để integrator cập nhật HANDOFF/TASK_BOARD sau review.
2. Tại thời điểm R01, local `main` là `4f90976` và là tổ tiên của nhánh hiện tại. Khi PO cho phép, kiểm lại ancestry, diff và tình trạng nhánh đích. Review các commit đang chờ từ C09 đến H03/R01 theo thứ tự, chỉ nhập source/tài liệu công khai trong repo. Sau review đã ký, ưu tiên fast-forward từ nhánh đã kiểm nếu ancestry còn giữ. Nếu main đã tiến, dùng nhánh tích hợp riêng và chạy lại regression để QA review diff hợp nhất.
3. Trên ứng viên Phase 7, admin và QA thực hiện một nghiệm thu chức năng C05 qua UI với bộ media HTTPS được cấp quyền, gồm phục hồi và export. Đây là kiểm tra vận hành, không thêm benchmark hoặc tối ưu AI. Chủ dự án chốt ngoại lệ G6 và phạm vi dùng được trước khi ký G7.
4. Chuẩn bị bản Windows có phiên bản, kiểm máy đích sạch, diễn tập rollback và ghi lại commit, artifact hash, owner hỗ trợ. Chỉ phát hành khi PO/công ty ký G7.

R01 dừng tại review độc lập. G5 vận hành HTTPS/UI-to-remote, chấp nhận ngoại lệ G6 và nghiệm thu G7 vẫn mở.
