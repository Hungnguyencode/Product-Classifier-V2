# HANDOFF — Product Classifier V2, RC.26 (Performance Edition)
> **RC.27 (10/12/2026): đạt benchmark L4 160 dòng (ép JSON, Pillow 13); CVE Pillow/PyMuPDF/requests đã vá; Cập nhật AI, job thật và quay lui đã chạy trên Modal environment thử nghiệm riêng. CHƯA phát hành, release chưa PASS:** chưa thử cài trên máy sạch, PO chưa quyết nhãn Key Fob. Nhánh `claude/rc27-policy-c`. Xem [RELEASE_NOTES_RC27.md](RELEASE_NOTES_RC27.md) mục 7, 7b. Bản bàn giao đã nghiệm thu vẫn là RC.26 bên dưới.

Cập nhật 05/12/2026. **RC.26 (`0.4.0-rc.26`) là bản ứng viên bàn giao hiện hành.** RC.26 = RC.25 Desktop Edition + engine nhanh `fast_v2` trên **một GPU L4** (profile `l4-v19`) + Recovery thích ứng. Bản này đã chạy production trên toàn bộ 4.409 sản phẩm, và phần tối ưu hiệu năng đã đóng.
- Ghi chú phát hành: [RELEASE_NOTES_RC26.md](RELEASE_NOTES_RC26.md)
- Nghiệm thu: [RELEASE_ACCEPTANCE_RC26.md](RELEASE_ACCEPTANCE_RC26.md)
- QA: [FINAL_QA_REPORT.md](FINAL_QA_REPORT.md)
- Kỹ thuật: [PERFORMANCE_OPTIMIZATION.md](PERFORMANCE_OPTIMIZATION.md) mục 13–21

Các tài liệu này là bản công khai đã khử nhạy cảm.

## 1. Bàn giao gì
| Mục | Giá trị |
|---|---|
| Commit build | `36eb2fe1fc57ed60f478da69a2d30e3a5b9b7ada`, nội bộ, không công bố. `SHA256.json`: `source_dirty=false`, `signed=false` |
| Tag công khai | `v0.4.0-rc.26` → `42e4c71`. Mã nguồn, test, đóng gói và kiểm chứng trùng tree hash với commit build (`RELEASE_NOTES_RC26.md`, mục Nguồn gốc) |
| `ProductClassifierV2-0.4.0-rc.26-x64-Setup.exe` | 25.899.792 byte, sha256 `2ff131099aefbb95e049042f2db4a82740a267456c767d090065daeb06ab2f96` |
| `ProductClassifierV2-0.4.0-rc.26-x64-Portable.zip` | 33.124.314 byte, sha256 `5f57606515d064f1fbd9a38eb21a548a91b9f1285914fa2fa0e49101d51490b2` |
| `ProductClassifierV2.exe` (trong gói) | sha256 `07718498b885c9e61304cdf730a6d9beff0b6784dfaced0647f111f9d1c2958a` |
| Phân phối | GitHub Releases (pre-release); không commit bộ cài vào cây mã nguồn |
| Fingerprint worker | `4cd1b489595ff1fbfd9b58bf2f7ff031fd4a2d13097f8291b22e8a27f55f399b` |
| Fingerprint bundle job | `3b91e87ffa98d79bb151af9af14df81d4046d2dd69a53bcf3502e38a8e5b8118` (giống V19: job đã lưu tiếp tục được) |
| Profile mặc định | `l4-v19`, digest `06498cf15ea226ec2e2f04d74923968caa4297268cfa3e2271252d035cc04d0c` (15 biến, `FINAL_QA_REPORT.md` mục 6) |
| GPU | **L4, một GPU** |
| Model/policy | 4 model đã ghim (Qwen3.5-4B, CLIP, YuNet, RapidOCR); policy `v2-po-direction-1`; chỉ `PER`/`FIX` là nhãn nghiệp vụ, `FAILED` là trạng thái kỹ thuật. Parser V2.1, Prewarm, Hybrid: **tắt** |

## 2. Kết quả production (ĐO, 05/12/2026)
| | Lịch sử | RC.26 |
|---|---|---|
| Lượt chính 4.409 dòng: worker time | 430m01s (186 lượt), khởi động 45m53s | **69m26s**, khởi động 61 s |
| Lượt chính: PER / FIX / FAILED | 572 / 3.021 / 816 | 543 / 3.185 / 681 |
| Recovery bổ sung | 38m19s: 6 PER / 159 FIX / 651 FAILED | 6m31s: 0 PER / 4 FIX / 677 FAILED |
| **Gộp** | 578 / 3.180 / 651, coverage 85,23% | **543 / 3.189 / 677, coverage 84,65%, worker time 75m57s** |
| Chi phí quan sát | ≈ $7,85 + $0,58 | ≈ $1,38 + Recovery (chưa đo riêng, ƯỚC TÍNH ≈ $0,11–0,13) |
| Chất lượng (528 nhãn người) | P 0,972 / R 0,726 / Macro-F1 0,855 | **P 0,989 / R 0,726 / Macro-F1 0,860**, coverage nhãn 0,947 |

- **Đối soát theo ID:** không thiếu, không trùng dòng; Recovery gộp đúng 1-1 lên dòng FAILED; 5 tệp xuất khớp từng dòng.
- **Preempt:** lượt chính bị Modal thu hồi container một lần và tự tiếp tục.
- **Benchmark riêng, không gộp vào số liệu trên:** Recovery 816 FAILED gốc, 9m12s, 5 PER / 169 FIX / 642 FAILED.

## 3. Hạn chế đã biết
- **Recall PER thấp (0,726; tập kiểm tra 0,583).** Nhân viên phải rà soát 100% PER/FIX/FAILED. Không tự suy ra PER từ khuôn mặt, tên hay thú cưng.
- 677 dòng FAILED (`RELEASE_ACCEPTANCE_RC26.md` mục 3):
  - 502 lỗi nguồn vĩnh viễn;
  - 111 lỗi tạm thời đã hoãn;
  - 49 `QWEN_INVALID_OUTPUT`;
  - 6 host chưa duyệt;
  - 9 chưa rõ mã.
- `QWEN_INVALID_OUTPUT` trên L4 bf16 nhiều hơn so với NF4/T4 (51 so với 16 dòng). Các dòng này vẫn là FAILED, không bị gán nhãn. Muốn xử lý thì cần PO duyệt Parser V2.1 và một lượt kiểm chứng có trả phí.
- Mỗi tiến trình GPU tốn thêm 8–13 s ở batch đầu (build launcher Triton). Việc này được hoãn có chủ đích.
- Máy không có WebView2 tự mở UI trong trình duyệt mặc định. Bộ cài chưa ký số nên SmartScreen sẽ cảnh báo.
- Mã Desktop job (ngẫu nhiên, cục bộ) của hai sự cố cũ còn trong comment mã nguồn. Các mã này không có giá trị truy cập.

## 4. Chưa xác minh (NOT TESTED)
- Cài và chạy trên **máy sạch** (chưa từng có Python hay `PC_*`); đăng nhập tài khoản Modal mới qua UI và chạy job thật từ bản đóng gói.
- Ký số; mở `Combined.xlsx` bằng Excel.
- Chất lượng ngoài 528 nhãn đã khớp.

## 5. Cài đặt, cập nhật, quay lui
Chi tiết ở [RELEASE_NOTES_RC26.md](RELEASE_NOTES_RC26.md). Tóm tắt:
- **Cập nhật:** đóng ứng dụng, cài Setup.exe đè lên bản cũ. Dữ liệu ở `%LOCALAPPDATA%\ProductClassifierV2` (tài khoản Modal, phiên, job, tệp xuất) được giữ nguyên. Sau đó Cập nhật AI khi không có job đang chạy hoặc tạm dừng.
- **Quay lui cấu hình (ưu tiên):** giữ ứng dụng RC.26, tạo `config\deploy-profile.json` với `{"profile": "l4-v18"}` hoặc `{"profile": "t4-v13"}`, rồi Cập nhật AI.
- **Quay lui ứng dụng về RC.25:** cài lại bộ cài RC.25 (vẫn có trên GitHub Releases), rồi Cập nhật AI.
  - RC.25 không nhận worker RC.26 và sẽ deploy worker T4 của nó.
  - Job RC.26 đang tạm dừng không tiếp tục được trên worker RC.25, nên hoàn tất hoặc bỏ các job đó trước khi quay lui.

## 6. Kiểm thử
- **Full suite** (CPython 3.12.6, pytest 8.4.2, không đặt `PYTHONPATH`): **691 passed, 0 failed**.
- **Bản đóng gói:**
  - `--self-check`, smoke Demo/xuất tệp;
  - khởi chạy thật Portable (UI sẵn sàng sau 1,6–2,1 s);
  - cài đè lên RC.25 (mở lại sau 2,2 s; giữ nguyên 845/845 tệp dữ liệu người dùng và 46 phiên).
- Chi tiết: `RELEASE_ACCEPTANCE_RC26.md` mục 4–5.

## 7. Bước tiếp theo
1. IT chạy checklist máy sạch (`RELEASE_ACCEPTANCE_RC26.md` mục 7) và đối chiếu sha256.
2. Ký số trước khi phát hành rộng.
3. PO quyết định có ưu tiên cải thiện recall PER hay không (việc này cần thay đổi policy và chạy GPU).
