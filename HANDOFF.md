# HANDOFF — Product Classifier V2, bản ứng viên bàn giao RC.23

Cập nhật 04/12/2026. Quyết định của PO: **T4 là cấu hình bàn giao**. RC.23 (`d8602ea`) là nền tảng bàn giao. RC.24 (chọn T4/L4) chỉ giữ làm nghiên cứu GPU. Bản này **chưa phải phát hành production**; công ty tự nghiệm thu theo [hướng dẫn sử dụng](docs/HUONG_DAN_SU_DUNG_CONG_TY_RC23_VI.md).

## 1. Bàn giao gì
| Mục | Giá trị |
|---|---|
| Commit nền tảng | `d8602eae6eea889851571d80223c098a093a1ebd` (nhánh `claude/rc23-recovery-decode-parity`; nhánh `claude/rc23-handoff` = cùng commit + tài liệu bàn giao) |
| Gói Windows (dùng lại, không build lại) | `runtime/r04-dist/0.4.0-rc.23/` (thư mục `runtime/` không nằm trong Git) |
| `ProductClassifierV2-0.4.0-rc.23-x64-Setup.exe` | 23.399.808 byte, sha256 `1e127e14cbc17e9ded36bea573cd919fc7327dcd88c976cb49320bc577c20a0e` |
| `ProductClassifierV2-0.4.0-rc.23-x64-Portable.zip` | 30.376.386 byte, sha256 `610d8c345616cdf006bf31eea28e855b6a04bde28781d7c9e3c5dbc46b47bbe9` |
| `ProductClassifierV2.exe` (trong gói) | sha256 `fe2a6ecde883611b2ba5ba8cfc41c3cc0b1ff14f9d34ec187939205d464c4c61` |
| Manifest | `SHA256.json`: `source_commit=d8602ea…`, `source_dirty=false`, `signed=false` (chưa ký số) |
| Fingerprint worker (compatibility) | `39f90a4ee65a732ce7bb487b6d9b3f47b0013f30a2fb6157d691533f3c73f4bd` |
| Fingerprint bundle job | `f0393884a4070175c335d97229ef5748865faefd6a507f75529db4bcebaf32d8` |
| GPU | **T4, một GPU (`CUDA:0`)**, không có lựa chọn GPU trong giao diện |
| Model/policy/Recovery | 4 model đã ghim (Qwen3.5-4B NF4, CLIP, YuNet, RapidOCR), chỉ `PER`/`FIX` nghiệp vụ, `FAILED` là trạng thái kỹ thuật. Không đổi so với RC.23 |

## 2. Đã xác minh (04/12/2026, chỉ đọc và offline)
- Ba artifact khớp `SHA256.json` về kích thước và sha256.
- 36 tệp nguồn (`.py/.js/.html/.css`) trong gói khớp từng byte với `git show d8602ea` (bỏ qua khác biệt xuống dòng).
- Gói Portable: 1.127 mục, `testzip` sạch, không có `admin.json`, `kaggle.json`, `.env`, `.sqlite*`, `.csv`, `.xlsx`, `.key`.
- Tính lại từ cây `d8602ea`: fingerprint worker và bundle đúng như bảng trên.
- `python -m pytest -q tests` trên `d8602ea`: **383 passed**.
- Benchmark 100 dòng do PO báo cáo: **T4 636 s / ~$0,15**; L4 589 s / ~$0,17; cùng kết quả 4 PER, 92 FIX, 4 FAILED. Chênh lệch tốc độ nhỏ, chi phí L4 cao hơn nên chốt T4.

## 3. Chưa xác minh (NOT TESTED)
- Chạy RC.23 trên máy sạch của công ty, đăng nhập Modal từ bản cài, deploy và inference end-to-end bằng bản cài đóng gói.
- Quay Modal từ worker RC.24 (v10) về RC.23 trên workspace thật (chỉ phân tích code và mô phỏng offline, xem mục 5).
- Ký số Authenticode, mở `Combined.xlsx` bằng Excel gốc, G5-B/G6/G7 trong [R06](docs/R06_PRODUCT_HANDOVER_GUIDE_VI.md) mục 14.
- Chất lượng phân loại ngoài mẫu đã đo: giữ nguyên giới hạn nghiên cứu ở R06 mục 14. **Nhân viên phải rà soát 100% PER/FIX/FAILED.**

## 4. Hạn chế đã biết
- Tải file media lớn (>30 MiB) phụ thuộc nguồn ảnh và mạng. Một lần chạy 8 dòng mẫu (RC.24 nghiên cứu, cùng logic Recovery với RC.23) gặp hai chu kỳ `FETCH_TIMEOUT` ~6,5 phút ở một file PDF, kết thúc `PARTIAL`; bấm Tiếp tục thì hoàn tất 8/8. Cùng mẫu chạy trước đó mất ~2 phút. Không phải lỗi GPU hay model. Xem `docs/engineering/RC24_GPU_PROFILE_VI.md` và báo cáo log trong lịch sử phiên làm việc.
- Dòng media lỗi hoặc Qwen trả kết quả không hợp lệ vẫn là `FAILED` có chủ đích (ví dụ cùng một dòng lỗi giống hệt trên T4 và L4).
- Bản sửa Recovery RC.23 chỉ có hiệu lực sau khi worker trên Modal được **Cập nhật AI**. Worker RC.20/RC.22 (v8) vẫn nhận phiên mới nhưng chưa có bản sửa; worker v6/v7 chỉ dùng để theo dõi và tải kết quả phiên cũ, phiên mới yêu cầu Cập nhật AI.

## 5. Quay Modal v10 (RC.24) về RC.23
Chi tiết, bằng chứng và checklist: [RC23_HANDOFF_ROLLBACK_VI.md](docs/engineering/RC23_HANDOFF_ROLLBACK_VI.md). Tóm tắt: cài gói RC.23 đè lên RC.24 (dữ liệu cục bộ nằm ngoài thư mục cài), kết nối → ứng dụng báo "Worker Modal cũ" → **Cập nhật AI**. Điều kiện: không có phiên đang chạy, không có phiên `PARTIAL`/có checkpoint chờ Resume. Không đổi Secret, Volume, Dict, model cache; không xóa lịch sử. **Không Resume phiên L4 bằng RC.23.** Workspace chưa từng chạy RC.24 (ví dụ workspace mới của công ty) không cần quay lại, chỉ cần **Thiết lập AI** với RC.23.

## 6. Bản đồ nhánh
| Nhánh | Commit | Vai trò |
|---|---|---|
| `claude/rc23-recovery-decode-parity` | `d8602ea` | Nền tảng bàn giao (RC.23), không đổi |
| `claude/rc23-handoff` | `d8602ea` + tài liệu | Bản ứng viên bàn giao: HANDOFF, hướng dẫn công ty, tài liệu quay lui |
| `claude/rc24-gpu-profile` | `d15743b` | Nghiên cứu GPU T4/L4 theo phiên. **Không bàn giao.** Gói `runtime/r04-dist/0.4.0-rc.24/` (Setup sha256 `3acfda79…8a8f`) |

Không merge và không deploy bởi agent. PO quyết định merge và mọi thao tác Modal.

## 7. Bước tiếp theo
1. PO xem xét nhánh `claude/rc23-handoff`; nếu đồng ý thì merge theo quy trình của PO.
2. IT công ty tải gói RC.23, đối chiếu sha256 ở mục 1 và chạy checklist trong hướng dẫn sử dụng.
3. Nếu workspace dev của PO còn worker v10, thực hiện mục 5 một lần, ghi kết quả vào `docs/engineering/RC23_HANDOFF_ROLLBACK_VI.md`.

Tham chiếu: [hướng dẫn sử dụng cho công ty](docs/HUONG_DAN_SU_DUNG_CONG_TY_RC23_VI.md), [R06](docs/R06_PRODUCT_HANDOVER_GUIDE_VI.md) (đầu vào, nhãn, tệp xuất, cấu hình quản trị), [RC.20](docs/engineering/RC20_LARGE_MEDIA_RECOVERY_VI.md) đến [RC.23](docs/engineering/RC23_RECOVERY_DECODE_PARITY_VI.md), [Onboarding Modal](docs/engineering/MODAL_ACCOUNT_ONBOARDING_GUIDE_VI.md). Chính sách nằm ở `CLASSIFICATION_POLICY.md`, tiêu chí ở `ACCEPTANCE_CRITERIA.md`.
