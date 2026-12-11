# RC.29 — Hướng A: kiểm tra nhất quán theo template (chỉ cảnh báo)

Nhánh `claude/rc29-template-consistency`, tách từ `66c1abc` (RC.28 mới nhất). Chưa push, chưa tag.

## Phạm vi (theo quyết định PO 2026-12-11)

- Chạy offline, chỉ CPU, đọc file kết quả đã xuất (Combined.csv) cùng ảnh artwork.
- Chỉ đưa ra cảnh báo. Không đổi nhãn, confidence hay needs_review. Không đụng Policy C, prompt, model, worker hay production.
- `template_consistency` không nằm trong `production.WORKER_MODULES`, và không module worker nào import nó. Fingerprint worker giữ nguyên `712edee4…` (production v22); test có khóa điều này.
- Gom nhóm chỉ dựa vào pixel artwork. Không dùng title, provider, product_type, size, row_index hay URL. Đây là điều kiện của CLASSIFICATION_POLICY.
- Chưa làm hướng B và C. QA dòng 10719 và nhóm "Momma + họ" giữ nguyên, chờ lead quyết.

## Cách chạy

```
python -m product_classifier.template_consistency --results Combined.csv --images <thư mục ảnh> --out <thư mục báo cáo> [--sheets] [--approved-hosts hosts.txt]
```

- Ảnh lấy từ `<row_index>.png` trong `--images`, nếu không có thì lấy từ cache theo URL.
- Chỉ khi có `--approved-hosts`, công cụ mới tải ảnh còn thiếu qua `ApprovedMedia`: HTTPS, khớp đúng host, chặn IP nội bộ, kiểm tra redirect, giới hạn 30 MB. Mặc định không có kết nối mạng nào.
- Đầu ra:
  - `template_warnings.csv`: mỗi dòng một cảnh báo; dùng `;`, UTF-8 BOM, ô được làm sạch chống công thức.
  - `template_groups.csv`: tóm tắt theo nhóm bố cục.
  - `template_summary.json`: luôn có `labels_changed: 0`. Nếu có trường kết quả nào bị đổi, chương trình dừng với lỗi.
  - `sheets/*.png` (tùy chọn): mỗi nhóm bị cảnh báo một ảnh ghép, dòng bị cảnh báo có viền đỏ.
- File kết quả đầu vào chỉ được đọc, không bao giờ bị ghi.

## Hai loại cảnh báo

| Mã | Khi nào | Ý nghĩa với người duyệt |
|---|---|---|
| `TEMPLATE_MIXED_LABELS` | Cùng một artwork (bản sao chỉ khác vùng nhỏ) có cả PER lẫn FIX; hoặc cùng một bố cục artwork trên nền trơn, ≥5 dòng, trong đó nhãn thiểu số chiếm ≤20%. | Xem cả nhóm, quyết định một lần. Dòng thiểu số được đánh dấu; nếu hai nhãn bằng nhau thì đánh dấu cả nhóm. |
| `TEMPLATE_VARIABLE_AREA_FIX` | Một artwork lặp lại ≥3 dòng, ≥3 biến thể, số biến thể/số dòng ≥0.6, trung vị vùng thay đổi so với bản đầu nằm trong 0.5%–25% diện tích, và tất cả đều FIX. | Thường là tên/số do khách đặt trên cùng một mẫu. Theo tiêu chí của lead ("chỉ dành cho một người nhận → PER"), cần người kiểm tra. |

Thiết kế tràn nền (hoa văn, ảnh full) chỉ được so từng bản sao một, không so theo bố cục. Lý do: chúng giống nhau ở khung ngoài nhưng nội dung khác hẳn.

## Đánh giá trên dữ liệu RC.27 có sẵn (không chạy GPU)

Bộ đánh giá gồm 2155 dòng của RC.27 (Policy C, nf4), nhãn giữ nguyên như đã lưu. Ảnh lấy từ các host đã duyệt của từng lô. Dữ liệu và kết quả nằm ngoài repo, không commit. Thời gian chạy khoảng 70 giây trên CPU.

| Nhóm (đã gắn thẻ bằng mắt) | Số dòng | Bị cảnh báo |
|---|---|---|
| Áo/quần thể thao có tên/số do khách đặt (RC.27: 671 FIX) | 672 | VARIABLE 558/671 FIX (83%) |
| Quần short chỉ có logo đội, không tên/số (FIX) | 469 | 0 |
| Key Fob vận động viên + tên/số (9 PER / 227 FIX) | 236 | MIXED 6/9 PER |
| Key Fob "Mom/Momma" (7 PER / 7 FIX) | 14 | MIXED 5/7 PER |
| Mẫu ngẫu nhiên (190 PER / 559 FIX) | 749 | MIXED 25 PER, VARIABLE 10 FIX (3,3% và 1,3% của 749 dòng) |

## Giới hạn và rủi ro

- **Chỉ là cảnh báo.** Cảnh báo VARIABLE cho áo đội không tự kết luận đó là PER. Lead/PO phải quyết, áp dụng tiêu chí "bán cho nhiều người → FIX; một người nhận → PER".
- **Recall chưa đủ:** khoảng 17% áo đổi tên/số không bị cảnh báo. Các trường hợp gồm: nhóm nhỏ dưới 3 dòng, nhiều biến thể không đủ khác nhau, hoặc tên/số nằm ngoài vùng 0.5–25%. Với Key Fob PER, công cụ bắt được 11/16.
- **Nhiễu:** khoảng 3,3% dòng ngẫu nhiên nhận MIXED ở mức bố cục, vì nhiều thiết kế khác nhau tình cờ có cùng hình dạng. Ảnh ghép giúp người duyệt loại bỏ nhanh.
- **Chiều ngược lại.** Cảnh báo MIXED ở mức bố cục với Key Fob đánh dấu các dòng PER (nhãn thiểu số). Theo làm rõ Policy C (merch VĐV bán cho fan → FIX), các dòng này đúng hơn là "PER có thể sai". Công cụ chỉ chỉ ra chỗ không nhất quán, không nói nhãn nào đúng.
- **Ngưỡng được chỉnh trên chính bộ đánh giá này,** nên số liệu trên có thể lạc quan. Cần đánh giá lại trên dữ liệu mới (ví dụ bộ dữ liệu B khi có kết quả; lần này toàn bộ 544 dòng đều FAILED trong RC.27).
- Chưa chạy trên máy sạch, chưa tích hợp vào Desktop UI. Đây là công cụ CLI riêng.

## Kiểm thử

- `tests/consistency/test_template_consistency.py`: 16 test, toàn bộ dùng fixture tổng hợp. Các test kiểm tra:
  - không đổi kích thước/vị trí;
  - tên/số là vùng nhỏ thay đổi;
  - cờ VARIABLE;
  - không cờ cho bản giống hệt hoặc chỉ 2 biến thể;
  - MIXED ở mức artwork và mức bố cục, kể cả giới hạn tỷ lệ thiểu số;
  - thiết kế tràn nền;
  - bỏ qua dòng FAILED và dòng không có ảnh;
  - không dùng metadata khi gom nhóm;
  - CLI không ghi vào file kết quả;
  - làm sạch CSV injection;
  - fetcher chỉ gọi mỗi URL một lần;
  - row_index không bao giờ thành đường dẫn;
  - ảnh hỏng bị bỏ qua;
  - module nằm ngoài worker và fingerprint không đổi.
- Toàn bộ `tests/`: 995 pass, 2 skip, 4 fail. Cả 4 lỗi nằm ở `tests/perf/test_release_candidate.py::test_desktop_applies_the_profile_before_the_backend_reads_the_environment`. Nguyên nhân: ứng dụng Desktop thật đang mở trên máy, nên mutex chỉ-một-bản trả về 2. Lỗi không liên quan đến thay đổi này, và tôi không đóng ứng dụng của người dùng.
