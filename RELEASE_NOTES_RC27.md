# RC.27 (`0.4.0-rc.27`): Policy C và cờ rà soát cho ca khó

**Trạng thái: ứng viên bàn giao nội bộ, chưa đo trên GPU, chưa deploy, chưa phát hành.** Nền là RC.26 (`v0.4.0-rc.26`), giữ nguyên để quay lui.

## 1. Thay đổi

| Nội dung | Chi tiết |
|---|---|
| Policy | `v2-rc27-qa-refined-3` (Experiment C), SHA256 `5c304bc3f1b97572aff76aaf31d5ee4799cee6e08570a7470d0ed9e2582af0d8`, đúng từng byte bản đã chạy trên 11.965 sản phẩm |
| FIX | Thiết kế bán lại nguyên trạng, gồm Athlete Merch, Celebrity Merch, fan art |
| PER | Thiết kế chứa ảnh, tên, monogram, lời nhắn, số áo hoặc nội dung tùy chỉnh riêng cho khách |
| FAILED | Không đổi: lỗi kỹ thuật, không có nhãn |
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
- **Chưa đo trên nhãn người.** Bộ 597 nhãn người thuộc dữ liệu 4.409 sản phẩm, chỉ 10 dòng trùng với 11.965 sản phẩm của thí nghiệm. Số precision/recall của RC.26 **không áp dụng** cho RC.27.
- Lỗi còn lại do chính policy/mô hình, RC.27 chỉ gắn cờ chứ không sửa nhãn: merchandise kiểu catalogue (ví dụ trên Key Fob) bị PER; một phần teamwear đặt riêng bị FIX. Sửa nhãn cần đổi prompt và đo lại trên GPU; việc đó cần PO duyệt.

## 4. Hiệu năng và chi phí: CHƯA KIỂM CHỨNG
- Không đổi mã engine. System prompt dài thêm 1.181 ký tự (ước tính khoảng 270 token/dòng), **có thể làm chậm và đắt hơn RC.26**. Chưa đo.
- Mốc RC.26: 4.409 sản phẩm, 75m57s, ≈ $1,50, 20,67 s mỗi 20 sản phẩm.
- Log T4 của thí nghiệm không so sánh được với L4 production (batch trung bình ≈ 5/12 do chỉ chạy 8 thread).

## 5. Benchmark nhỏ đã chuẩn bị (cần duyệt chi phí; chưa chạy)
Mẫu 160 dòng từ job production: 40 PER mà RC.26 bỏ sót, 40 PER khác, 60 FIX (đều có nhãn người), 10 PDF, 10 FAILED.

```powershell
# 1) Cục bộ, miễn phí: đóng băng media. Thiếu --host thì công cụ chỉ liệt kê host cần duyệt rồi dừng.
python -m verification.perf.rc27_sample --job <job 4.409 dòng> --labels <Blind_600.xlsx> --out <thư mục riêng ngoài repo> --host <host> ...
# 2) Chạy thử (không tốn phí), rồi thêm --yes sau khi được duyệt.
python -m verification.perf.rc27_bench <thư mục>\snapshot.json <thư mục>\work --usd-per-hour 1.20
```
An toàn: trần cứng **$0,50**, chi phí xấu nhất được ghi trước mỗi lượt; mỗi lượt tối đa 12 phút rồi bị hủy; một container, không retry; lượt đã xong được lưu và không chạy lại. Đơn giá `1.20` suy ra từ RC.26 ($1,38 / 69m26s), hãy đối chiếu bảng giá Modal hiện hành. Công cụ in latency, throughput, GPU utilization, media time, token, số nhãn đổi và điểm theo nhãn người. Recovery không nằm trong benchmark này (mã không đổi, có unit test).

Đề xuất tiêu chí chấp nhận (PO quyết): trên tập `test` theo nhãn người, precision PER ≥ 0,97 và recall PER không thấp hơn RC.26; thời gian xử lý không quá RC.26 + 5%.

## 6. Cập nhật và quay lui
- Cài đè RC.26, rồi bấm **Cập nhật AI**. Worker RC.26 vẫn kết nối được để xem lịch sử nhưng **không nhận job RC.27**, nên không thể âm thầm chạy policy cũ.
- **Trước khi Cập nhật AI:** hoàn tất hoặc bỏ job RC.26 đang tạm dừng; chúng không tiếp tục được trên worker RC.27.
- Quay lui: cài lại bộ cài RC.26 rồi Cập nhật AI khi không có job đang chạy hoặc tạm dừng.

## 7. Rủi ro còn tồn tại
- Worker image (giải mã media của khách) vẫn ghim `Pillow 12.3.0`, `requests 2.32.5`, `PyMuPDF 1.26.5`, `accelerate 1.12.0`, pip-audit báo có lỗ hổng đã công bố. Không nâng trong RC.27 vì đổi cách giải mã có thể đổi nhãn và cần đo trên GPU. **Cần PO/IT lên kế hoạch.**
- Tỷ lệ dòng bị cờ do quy tắc 4 chưa đo.
- Bộ cài chưa ký số; chưa thử trên máy sạch.

## 8. Bản đóng gói và kiểm thử

Build từ commit `7d5efa708fcec4dddbcd78031563ccd106685015` (`source_dirty=false`, `signed=false`), thư mục `runtime/r04-dist/0.4.0-rc.27/` (ngoài Git).

| Tệp | Byte | SHA256 |
|---|---|---|
| `ProductClassifierV2-0.4.0-rc.27-x64-Setup.exe` | 21.831.359 | `35a267a4facef8ac3d9ef9bb28b946ac4eab02ca3cb8ca8d9aa72e2b2247eb33` |
| `ProductClassifierV2-0.4.0-rc.27-x64-Portable.zip` | 25.938.334 | `ae5c362a7da7c7e2e2f5c4eba89c7ffc705a4736c066abb7812ed526137c5d80` |
| `ProductClassifierV2.exe` | 12.133.021 | `388cbb7b0f4e37620fe6d53d2b418a0c4393dddf1ee7494364fa658311327f2f` |

| Kiểm thử | Kết quả |
|---|---|
| Toàn bộ `pytest tests` (CPU, `runtime/r25-test-env`) | PASS 733 / FAIL 0 |
| Build: self-check bản đóng băng và smoke cửa sổ Desktop (Demo, dữ liệu tổng hợp) | PASS |
| Nhập XLSX, xuất 5 tệp khi PIL bị chặn (chạy từ mã nguồn) | PASS |
| Quét gói Portable: không có `.env`, token, `admin.json`, CSV/XLSX/SQLite, dữ liệu QA; prompt đóng gói đúng SHA256 | PASS |
| Cài đè bằng Setup, chạy Portable trên máy sạch | **NOT TESTED** |
| Cập nhật AI, job thật, benchmark GPU, công cụ `rc27_sample` tải media | **NOT RUN** (không deploy, không gọi Modal) |

Chi phí phát sinh: **$0** (không dùng GPU hay API trả phí).
