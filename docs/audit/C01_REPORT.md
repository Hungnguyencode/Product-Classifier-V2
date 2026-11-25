# C01 · Báo cáo và bàn giao G1

Ngày 2026-11-25. Nhánh `audit/legacy-pipeline`. Base `c5ed898140325aa38a6e622cdeb348ec47bc0bc5`. Audit đọc offline. Báo cáo này nằm trong commit C01, nên lấy hash commit bằng `git log -1 --format=%H -- docs/audit/C01_REPORT.md`.

## Tệp bàn giao

- `docs/audit/LEGACY_AUDIT.md` — provenance, cell/function map, exact prompt, checkpoint và benchmark.
- `docs/audit/EXTRACTION_PLAN.md` — biên module đề xuất, V1/V2/optimization và differential test plan.
- `docs/audit/C01_REPORT.md` — kết quả kiểm thử và trạng thái gate.
- `tests/audit/test_c01.py` — kiểm thử dữ liệu, static code và synthetic fixtures.
- `tests/audit/README.md` — cách chạy và dependency offline.

## Kiểm tra nguồn và dữ liệu

**PASS.** 9/9 tệp khớp manifest. Final bảo toàn 4.409 index theo đúng sáu field. 514 PER, 3.368 FIX, 527 failed. Checkpoint 4.015 chữ ký hợp lệ với 336 PER, 2.987 FIX, 692 failed. Có 394 index chưa xuất hiện. So checkpoint với final, 165 failed chuyển sang nhãn và 90 FIX chuyển sang PER. Nguồn hiện có chỉ chứng minh hai đầu của biến đổi.

## Kiểm tra notebook và fixture

**PASS.** 11/11 cell code Main khớp `download`. Chín cell code Main/Resume khớp chính xác. Ba điểm khác được truy vết gồm flag retry, restore chèn thêm và vòng lặp log. Fixture chạy chính các hàm legacy đã rà soát với stub, gồm mixed invalid/valid, cache chung pixel khác context, parser và CUDA OOM retry, dừng tại PER, lỗi toàn bộ, thiếu helper và fallback thumbnail.

## Kiểm tra benchmark

**PASS.** 600 nhãn Scoring đối chiếu Blind, final và 10 strata. Raw TP/FP/FN/TN là 190/10/78/322. Accuracy/precision/recall/F1 raw lần lượt 85,33%/95,00%/70,90%/81,20%. Weighted là 82,61%/95,89%/42,97%/59,35%. Coverage ở final 88,05%. FN78 khớp tập false negative của benchmark. Workbook và nhãn không đổi.

## Lệnh và kết quả

| Lệnh | Kết quả |
|---|---|
| `git status --short --branch`, `git rev-parse HEAD` | PASS. Đúng nhánh và base, worktree sạch trước khi thay đổi. |
| `python --version`, `python -m pip show openpyxl` | PASS. Python 3.12.6, openpyxl 3.1.5 có sẵn. |
| `python -X utf8 -m unittest discover -s tests/audit -p 'test_*.py' -v` | PASS. 16 pass, 0 fail, 0 skip. 9 check nguồn/dữ liệu và 7 fixture synthetic. |
| Đối chiếu bằng Python từ notebook với `LEGACY_AUDIT.md` | PASS. System prompt, user metadata template và cả 11 CLIP caption nguyên văn. |
| `python -m pip install --no-index --find-links ... "openpyxl==3.1.5"` | SKIP. Dependency đã có sẵn. |
| Runtime inference/GPU, fetch URL, cloud, recovery replay, profiling, benchmark độc lập | Chưa chạy. Các bằng chứng runtime trong audit lấy từ output/metadata đã lưu. |

## Giới hạn và blocker

- Đủ nguồn trong manifest. Còn thiếu notebook, output và log Postprocess/Recovery/Final QA, các Kaggle run log hoàn chỉnh gồm Resume, stage timings và workbook acceptance riêng nếu có. Vì vậy chưa xác minh thuật toán/từng bước của hậu xử lý, timing tổng, timing theo stage hoặc kết quả trên cohort độc lập.
- `download` ghi nhận T4 và đủ helper khởi tạo. Cell chạy chính thiếu trạng thái hoàn tất và thời lượng. Chưa xác minh model revision, artifact checksum và package lock đủ để replay GPU.
- Các lỗi đã tái hiện và giữ trong V1 gồm cache bỏ ngữ cảnh và detail Qwen lỗi có thể chuyển FIX sang provisional PER. Những rủi ro chưa tái hiện gồm stale checkpoint, helper suy giảm im lặng, giới hạn PDF/bộ nhớ, resume order và rò rỉ thông tin qua URL/log/export. [Danh mục rủi ro và test plan](EXTRACTION_PLAN.md).

## Quyết định tại cổng

**G1 sẵn sàng để PO rà soát C01. NO-GO khởi động C02 ở thời điểm bàn giao.** Cần PO chấp thuận G1 và A01 đã review theo Task Board. Sau phê duyệt, ưu tiên differential synthetic V1. Đối với parity trên media thật hoặc cloud, cần quyền bằng văn bản và snapshot đã đóng băng trước khi chạy. Nhà tích hợp có thể cập nhật HANDOFF trung tâm sau review. C01 kết thúc tại đây.
