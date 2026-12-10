<div align="center">

# PRODUCT CLASSIFIER V2

### Từ bảng dữ liệu sản phẩm đến kết quả phân loại bằng AI

**Performance Edition · Windows x64 · Cloud GPU**

![Release](https://img.shields.io/badge/release-0.4.0--rc.26-0F766E?style=flat-square)
![Platform](https://img.shields.io/badge/platform-Windows%20x64-2563EB?style=flat-square)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square)
![GPU](https://img.shields.io/badge/Modal-NVIDIA%20L4-76B900?style=flat-square)
![Tests](https://img.shields.io/badge/tests-691%20passed-15803D?style=flat-square)
![Status](https://img.shields.io/badge/status-pre--release-D97706?style=flat-square)

Ứng dụng phân loại thiết kế sản phẩm cá nhân hóa và sản phẩm cố định,<br>
kết hợp bốn mô hình AI với quy trình xử lý dữ liệu có thể tiếp tục và kiểm tra lại.

[**Tải ứng dụng RC.26**](https://github.com/Hungnguyencode/Product-Classifier-V2/releases/tag/v0.4.0-rc.26)
 · [Ghi chú phát hành](RELEASE_NOTES_RC26.md)
 · [Chạy demo từ mã nguồn](RUN_DEMO.md)
 · [Tài liệu kỹ thuật](docs/README.md)
 · [Trạng thái bàn giao](HANDOFF.md)
 · [Changelog](CHANGELOG.md)

</div>

> **RC.27 (`0.4.0-rc.27`) là ứng viên bàn giao, chưa phát hành.** Policy C, ép đầu câu trả lời JSON, vá CVE worker; benchmark L4 nhanh hơn và đúng hơn RC.26 trên mẫu 160 dòng. Còn chờ kiểm thử cài trên máy sạch. Bản tải chính thức vẫn là RC.26. Xem [RELEASE_NOTES_RC27.md](RELEASE_NOTES_RC27.md).

---

## 01 · Tổng quan

Product Classifier V2 là ứng dụng Windows hỗ trợ đội ngũ vận hành xử lý danh sách sản phẩm in theo đơn hàng (print-on-demand). Hệ thống đọc bảng CSV/Excel, lấy ảnh hoặc PDF thiết kế từ nguồn được phép truy cập, phân tích nội dung bằng AI và xuất kết quả để nhân viên rà soát.

Thay vì phải mở từng thiết kế và đánh giá thủ công từ đầu, nhân viên có thể xử lý hàng loạt, theo dõi tiến độ, xem lý do phân loại và tập trung vào những dòng gặp lỗi hoặc cần kiểm tra kỹ.

**RC.26 (Performance Edition)** giữ nguyên bốn mô hình, chính sách phân loại và toàn bộ tính năng Desktop của RC.25. Phần thay đổi là engine xử lý: engine `fast_v2` chạy theo lô trên **một GPU NVIDIA L4**, kèm Recovery thích ứng.

| Toàn bộ 4.409 sản phẩm | Tổng worker time | Chi phí quan sát | Coverage toàn bộ dữ liệu |
| :---: | :---: | :---: | :---: |
| **69m26s** | **75m57s** | **≈ $1,38** | **84,65%** |
| lịch sử: 430m01s | lịch sử: 468m20s (**nhanh hơn ≈ 6,2×**) | lịch sử: ≈ $7,85 | 543 PER · 3.189 FIX · 677 FAILED |

> Đây là bản **pre-release 0.4.0-rc.26**, **chưa ký số** và **chưa nghiệm thu trên máy sạch**. Recall PER (72,6%) vẫn thấp hơn mục tiêu nghiên cứu nên nhân viên phải rà soát 100% kết quả. Số liệu ở đây là kết quả đo trên một bộ dữ liệu cụ thể, không phải cam kết SLA hay cam kết độ chính xác.

![Giao diện tổng quan Product Classifier V2](docs/assets/01-tong-quan.png)

*Ảnh giao diện thực tế (chụp ở RC.25, bố cục RC.26 không đổi) đã che thông tin nội bộ. Dashboard tổng hợp nhiều phiên đã lưu, có thể gồm các lượt chạy lặp; số liệu trên dashboard không phải kết quả duy nhất của bộ 4.409 sản phẩm.*

## 02 · Bài toán & đối tượng sử dụng

### Phạm vi phân loại

| Kết quả | Ý nghĩa | Ví dụ minh họa (giả định) |
| --- | --- | --- |
| **PER — Personalized** | Thiết kế có dấu hiệu cá nhân hóa, chẳng hạn ảnh người thật mang tính cá nhân hoặc tên riêng được in trên artwork | Ảnh gia đình, thiết kế quà tặng có tên người nhận |
| **FIX — Fixed** | Thiết kế cố định, không có đủ bằng chứng cá nhân hóa theo chính sách | Hoa văn, phong cảnh, hình minh họa chung |
| **FAILED — Technical failure** | Không hoàn tất xử lý do lỗi kỹ thuật, chẳng hạn không lấy hoặc giải mã được media | URL hết hạn, tệp lỗi, lỗi suy luận |

**PER và FIX là hai nhãn nghiệp vụ duy nhất.** FAILED chỉ là trạng thái kỹ thuật; không được diễn giải thành FIX hoặc một nhãn nghiệp vụ thứ ba. Hệ thống đánh giá artwork thực tế, không chỉ dựa vào tiêu đề sản phẩm. Quy tắc chi tiết được duy trì trong [CLASSIFICATION_POLICY.md](CLASSIFICATION_POLICY.md).

### Dành cho ai?

- Nhân viên vận hành, kiểm tra dữ liệu và xử lý đơn hàng sản phẩm in.
- Đội ngũ cần phân loại danh sách thiết kế hàng loạt và xuất báo cáo Excel/CSV.
- Kỹ sư muốn tích hợp hoặc bảo trì một pipeline AI đa mô hình có backend GPU từ xa.

Sản phẩm hỗ trợ quyết định của con người, không thay thế bước nghiệm thu nghiệp vụ. Theo quy trình bàn giao, nhân viên vẫn cần rà soát 100% kết quả.

## 03 · Tính năng nổi bật

| Nhóm | Khả năng |
| --- | --- |
| **Nhập dữ liệu** | CSV/XLSX, chọn bảng tính, tự nhận diện và khớp cột, chọn phạm vi dòng |
| **AI phân tích thiết kế** | Kết hợp Qwen3.5-4B, CLIP, RapidOCR và YuNet; xử lý ảnh/PDF theo giới hạn tài nguyên |
| **Engine `fast_v2`** *(mới)* | Suy luận theo lô (bf16) trên GPU L4, khởi động theo giai đoạn, cache Triton có kiểm tra hash, tải media song song theo host |
| **Cloud GPU** | Modal Cloud, một GPU NVIDIA L4 (profile `l4-v19`); quản lý nhiều tài khoản, Thiết lập/Cập nhật AI ngay trong ứng dụng |
| **Quản lý phiên** | Theo dõi tiến độ, checkpoint, tạm dừng, tiếp tục, tự tiếp tục khi container bị thu hồi; **Bỏ phiên / Mở lại phiên** *(mới)* |
| **Recovery thích ứng** *(mới)* | Chỉ thử lại lỗi có khả năng khôi phục, có sổ ghi (ledger) từng dòng, hoãn lỗi tạm thời thay vì thử lại vô hạn |
| **Báo cáo** | Chi tiết phân loại, thống kê theo phiên, xuất năm tệp CSV/XLSX có chống chèn công thức |
| **Desktop** | Cửa sổ Windows WebView2, giao diện sáng/tối, Local Web dự phòng; người dùng không cần Python hay lệnh terminal |

Ứng dụng hỗ trợ tải media tới 140 MiB và giới hạn giải mã tới 120 triệu pixel trong đường xử lý Recovery phù hợp; giới hạn thực tế còn phụ thuộc định dạng, tài nguyên và tính hợp lệ của nguồn dữ liệu. Không phải mọi tệp dưới các ngưỡng này đều xử lý được.

## 04 · Trải nghiệm sử dụng

**1. Nhập dữ liệu → 2. Khớp cột & chọn dòng → 3. Phân loại → 4. Rà soát → 5. Xuất tệp**

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/assets/02-nhap-du-lieu.png" alt="Màn hình nhập CSV hoặc XLSX">
      <br><strong>01 / Nhập dữ liệu</strong><br>
      Chọn tệp, xem trước cấu trúc và xác định phạm vi cần xử lý.
    </td>
    <td width="50%" valign="top">
      <img src="docs/assets/03-tien-trinh.png" alt="Màn hình theo dõi một phiên hoàn tất">
      <br><strong>02 / Theo dõi phiên</strong><br>
      Xem tiến độ, thời gian, số nhãn và trạng thái đã xác minh.
    </td>
  </tr>
</table>

![Trung tâm xuất năm tệp kết quả](docs/assets/04-xuat-ket-qua.png)

*Trung tâm xuất tệp: một bảng tổng hợp và các nhóm kết quả riêng. Ảnh chụp ở RC.25 từ một phiên minh họa; thông tin nội bộ đã được che.*

### Năm tệp đầu ra

| Tệp | Nội dung |
| --- | --- |
| `Combined.xlsx` | Bảng tổng hợp định dạng Excel, thuận tiện rà soát và bàn giao |
| `Combined.csv` | Bảng tổng hợp dạng CSV phục vụ xử lý tiếp |
| `Personalized.csv` | Các dòng được gán PER |
| `Fixed.csv` | Các dòng được gán FIX |
| `Failed.csv` | Các dòng lỗi kỹ thuật, cần xử lý lại hoặc kiểm tra thủ công |

Khi hợp nhất kết quả của nhiều phiên (ví dụ lượt chính và một lượt Recovery chạy trên `Failed.csv`), cần đối soát định danh dòng gốc để tránh mất hoặc trùng sản phẩm. Tổng số dòng PER, FIX và FAILED phải bằng phạm vi đầu vào được chọn.

## 05 · Kiến trúc hệ thống

```mermaid
flowchart TD
    U["Người dùng / Windows Desktop"] --> UI["WebView2 UI"]
    UI --> B["Local backend · Python · SQLite"]
    W["Local Web dự phòng / Demo"] --> B
    B -->|"AI thật · tài khoản được cấp quyền"| M["Modal Cloud · NVIDIA L4 · engine fast_v2"]
    M --> P["Tải media song song theo host · tiền xử lý ảnh/PDF"]
    P --> Q["Qwen3.5-4B · bf16 · theo lô"]
    P --> C["CLIP ViT-B/32"]
    P --> O["RapidOCR"]
    P --> Y["YuNet"]
    Q --> D["AI Engine · chính sách PER/FIX"]
    C --> D
    O --> D
    Y --> D
    P -->|"Lỗi media"| F["FAILED"]
    D -->|"Lỗi suy luận"| F
    D -->|"Thành công"| S["PER / FIX"]
    F --> R["Recovery thích ứng · lỗi đủ điều kiện · ledger"]
    R -->|"Khôi phục được"| S
    R -->|"Không khôi phục / hoãn"| E["FAILED còn lại"]
    S --> K["Checkpoint · hợp nhất kết quả"]
    E --> K
    K --> B
    B --> X["Rà soát · 5 tệp CSV/XLSX"]
```

*Sơ đồ logic cấp cao, không thể hiện thứ tự gọi mô hình nội bộ hoặc tất cả nhánh lỗi.*

**Logic PER/FIX.** CLIP, RapidOCR và YuNet trích tín hiệu (đặc trưng ảnh, chữ, số khuôn mặt) đưa vào ngữ cảnh. **Qwen3.5-4B** nhìn artwork và tự quyết nhãn theo policy, trả một đối tượng JSON (`classification`, `confidence`, `needs_review`, `evidence`). Từ RC.27, câu trả lời được ép bắt đầu bằng `{"classification":"`, nhưng PER/FIX vẫn do mô hình sinh. Khi sản phẩm có nhiều artwork, một artwork PER làm cả dòng là PER. Quy tắc ca khó chỉ bật cờ rà soát, không đổi nhãn. Không có quy tắc theo loại sản phẩm, tiêu đề, nhà cung cấp hay URL. Lỗi tải, giải mã hoặc JSON không hợp lệ là FAILED, không bao giờ bị tự gán nhãn.

| Thành phần | Vai trò |
| --- | --- |
| **Qwen3.5-4B** | Phân tích ngữ cảnh và nội dung artwork bằng mô hình đa phương thức; RC.26 chạy bf16 theo lô trên L4 (RC.25: NF4 trên T4) |
| **CLIP ViT-B/32** | Trích xuất đặc trưng hình ảnh, cung cấp tín hiệu bổ trợ |
| **RapidOCR** | Nhận diện chữ trên thiết kế |
| **YuNet** | Cung cấp tín hiệu phát hiện khuôn mặt |
| **`fast_v2`** | Engine nhanh: batching, khởi động theo giai đoạn, cache Triton có kiểm hash, media song song, Recovery thích ứng |
| **Deploy profile** | `l4-v19` (digest `06498cf1…`) là cấu hình mặc định đã kiểm chứng; profile cũ `l4-v18`, `t4-v13` dùng để quay lui |
| **Modal Cloud** | Thực thi inference và xử lý nền trên GPU |
| **Python / SQLite** | Backend local, quản lý phiên và dữ liệu vận hành |
| **JavaScript / HTML / CSS / WebView2** | Giao diện ứng dụng Windows |
| **PowerShell / NSIS / PyInstaller** | Công cụ đóng gói và tạo bộ cài |

Mô hình được chạy trên cloud khi chọn AI thật. Máy người dùng không cần GPU rời để inference. Phiên cloud chạy nền khi máy tắt và tự tiếp tục khi container bị thu hồi (đã xảy ra một lần trong lượt chạy 4.409 sản phẩm); khả năng tiếp tục vẫn phụ thuộc trạng thái job, quyền truy cập và tài nguyên Modal. Không dùng các tài khoản hoặc nguồn dữ liệu khi chưa được cấp quyền. Chi tiết: [ARCHITECTURE.md](ARCHITECTURE.md).

## 06 · Đánh giá trên dữ liệu thực tế

Nhãn số liệu: **ĐO** = đo trên job, log hoặc checkpoint thật; **LỊCH SỬ** = kết quả đo của các bản trước, giữ để so sánh; **ƯỚC TÍNH** = suy ra, chưa đo trực tiếp.

### 6.1. Xử lý toàn bộ bộ dữ liệu 4.409 sản phẩm

| Chỉ số | Lịch sử (worker T4 NF4) | **RC.26 (L4, fast_v2) · ĐO** |
| --- | ---: | ---: |
| Lượt chính: PER / FIX / FAILED | 572 / 3.021 / 816 | 543 / 3.185 / 681 |
| Lượt chính: worker time | 430m01s (186 lượt thực thi) | **69m26s** (1 lượt, tự tiếp tục sau một lần bị thu hồi container) |
| Lượt chính: thời gian khởi động | 45m53s | **61 s** |
| Recovery bổ sung | 38m19s · +6 PER / +159 FIX | **6m31s** · +4 FIX |
| **Kết quả gộp PER / FIX / FAILED** | 578 / 3.180 / 651 | **543 / 3.189 / 677** |
| **Coverage** | 85,23% | **84,65%** |
| **Tổng worker time** | 468m20s | **75m57s** |

**Coverage = số dòng có nhãn PER hoặc FIX / tổng số dòng đầu vào.** Đây là tỷ lệ xử lý được, không phải tỷ lệ dự đoán đúng.

- Kết quả gộp RC.26 đã được đối soát theo định danh dòng gốc: không thiếu, không trùng; lượt Recovery ghép đúng 1-1 lên các dòng FAILED; năm tệp xuất khớp từng dòng với kết quả đã xác minh.
- RC.26 phân loại được ít hơn lịch sử 26 dòng (−0,58 điểm %). Nguyên nhân chính: 35 dòng từng là FIX nay là FAILED do mô hình trả kết quả không hợp lệ (`QWEN_INVALID_OUTPUT`, nhiều hơn khi chạy bf16). Các dòng này giữ trạng thái FAILED để rà soát, không bao giờ bị tự gán nhãn.

### 6.2. Recovery

| Lượt | Đầu vào | Phục hồi | Thời gian | Ghi chú |
| --- | ---: | ---: | ---: | --- |
| Recovery thích ứng trong lượt chính RC.26 · ĐO | 393 dòng đủ điều kiện | 170 | nằm trong 69m26s | ghi ledger từng dòng |
| Recovery bổ sung RC.26 · ĐO | 681 | 4 FIX | 6m31s | kết quả được dùng cho số liệu gộp |
| Benchmark Recovery riêng (worker V19) · ĐO | 816 FAILED của lượt lịch sử | **174** (5 PER, 169 FIX) | **9m12s** | bài đo riêng, **không** gộp vào số liệu production |
| Recovery lịch sử · LỊCH SỬ | 816 | 165 (6 PER, 159 FIX) | 38m19s | worker đời trước |

Recovery không tự động biến các dòng lỗi thành FIX. Cơ chế chỉ thử lại lỗi đủ điều kiện, không vượt quyền truy cập của nguồn dữ liệu.

**677 dòng FAILED còn lại (ĐO):** 502 lỗi nguồn vĩnh viễn (404/410, bị từ chối truy cập, vượt giới hạn an toàn, không giải mã được) · 111 lỗi tạm thời đã hoãn (timeout, 5xx; lịch sử chưa từng phục hồi được) · 49 `QWEN_INVALID_OUTPUT` · 6 host chưa được duyệt · 9 chưa xác định mã lỗi.

### 6.3. So sánh các mốc nghiên cứu

| Mốc | Thành công | FAILED | Coverage |
| --- | ---: | ---: | ---: |
| V1 Kaggle ban đầu | 3.716 | 693 | 84,28% |
| V1 sau Postprocessing | 3.730 | 679 | 84,60% |
| V2 trước Recovery (lịch sử) | 3.593 | 816 | 81,49% |
| V2 sau Recovery (lịch sử) | 3.758 | 651 | 85,23% |
| **RC.26 sau Recovery (ĐO, đã đối soát)** | **3.732** | **677** | **84,65%** |
| V1 Kaggle Final | 3.882 | 527 | 88,05% |

RC.26 vẫn thấp hơn V1 Final 150 sản phẩm xử lý thành công. Giá trị của RC.26 là tốc độ và chi phí (mục 08) với chất lượng phân loại tương đương bản trước, không phải tuyên bố vượt V1 về mọi chỉ số.

### 6.4. Chất lượng phân loại (đánh giá bằng nhãn người)

Đánh giá trên benchmark 600 mẫu gán nhãn thủ công, đối chiếu với kết quả production RC.26 đã gộp. **528/597** nhãn khớp chính xác dòng dữ liệu; 69 nhãn có tham chiếu media khác dữ liệu job nên không được ghép (không nới cách ghép).

| Chỉ số (ĐO) | Lịch sử (gộp) | **RC.26** | Mục tiêu nghiên cứu |
| --- | ---: | ---: | ---: |
| Precision PER | 97,2% | **98,9%** | ≥ 97% · đạt |
| Recall PER | 72,6% | **72,6%** | ≥ 85% · **chưa đạt** |
| Macro-F1 | 85,5% | **86,0%** | ≥ 90% · **chưa đạt** |
| Coverage trên tập benchmark | 94,9% | **94,7%** | ≥ 93% · đạt |

- Khác biệt giữa RC.26 và lịch sử không có ý nghĩa thống kê (McNemar, p = 0,81).
- Trên tập kiểm tra theo nhóm (208 mẫu), recall PER chỉ 58,3% và Macro-F1 79,4%. **Recall PER thấp là hạn chế đã biết**: hệ thống bỏ sót khoảng một phần tư số PER, nên rà soát của con người là bắt buộc.
- Phương pháp và đường cơ sở: [BENCHMARK_BASELINE.md](BENCHMARK_BASELINE.md). Confidence do hệ thống xuất không nên được hiểu mặc định là xác suất đã hiệu chỉnh.

### 6.5. RC.27 · Policy C (thí nghiệm 11.965 sản phẩm và mẫu nhãn người)

| Nguồn | Kết quả | Ghi chú |
| --- | --- | --- |
| Thí nghiệm C, 11.965 sản phẩm (notebook GPU NF4, ngoài ứng dụng) | 1.933 PER / 7.933 FIX / 2.099 FAILED (coverage 82,5%) | Bộ dữ liệu khác bộ 4.409 ở mục 6.1; không so trực tiếp |
| QA-84: 74 dòng hai policy bất đồng | Policy C đúng 57, RC.26 đúng 50 | **AI-assisted QA**, mẫu chọn lọc, không phải ground truth |
| QA-544: 520 dòng đổi FIX→PER | Cờ rà soát mới bắt 149/154 dòng QA không đồng ý | AI-assisted QA |
| **Mẫu 160 dòng nhãn người, L4 (ĐO)** | RC.27 đúng **112/140**, RC.26 84/140 | Sau quyết định PO về 7 dòng Key Fob (athlete merch = FIX); nhãn gốc: 105 so với 89. Mẫu chọn có chủ đích |

Trên mẫu 160 dòng, recall PER tăng từ 0,43 lên 0,75 với precision PER 0,98. Cờ `needs_review` chỉ bắt 3/18 lỗi, nên rà soát của con người vẫn bắt buộc.

## 07 · Benchmark GPU

### RC.27 · A/B 160 dòng trên L4 (ĐO, benchmark)

| Chỉ số | RC.26 | **RC.27** |
| --- | ---: | ---: |
| Giây mỗi 20 sản phẩm | 19,0 | **16,9** |
| `QWEN_INVALID_OUTPUT` | 1 | **0** |
| Token ra mỗi lượt | 53 | 24 |
| VRAM đỉnh | 13,9 GiB | 14,1 GiB |

Cùng container, cùng media đóng băng, 4 luồng giải mã, không có độ trễ mạng. **Không phải tốc độ production**; tốc độ production của RC.27 chưa đo (RC.26 production ≈ 23 s/20 sản phẩm).

### RC.26 · L4 với engine `fast_v2` (ĐO)

| Bài thử | RC.24/RC.25 trên T4 (LỊCH SỬ, worker time) | **L4 + `fast_v2` (ĐO, thời gian người dùng chờ)** | PER / FIX / FAILED trên L4 |
| --- | ---: | ---: | --- |
| 21 sản phẩm · dòng 600–620 | 2m17s | **41,2 s** | 0 / 19 / 2 |
| 100 sản phẩm · dòng 600–699 | 10m36s | **115 s** · ≈ $0,04 | 3 / 92 / 5 |
| 4.409 sản phẩm | 430m01s | **69m26s** · ≈ $1,38 | 543 / 3.185 / 681 |

Bài 21 và 100 sản phẩm chạy trên worker V19, có mã thực thi trùng từng byte với worker RC.26. Hai cách đo khác nhau (worker time so với thời gian người dùng chờ, đã gồm khởi động), nên hệ số tăng tốc của từng bài chỉ mang tính tham khảo; so sánh chính xác nhất là bài 4.409 sản phẩm ở mục 6.1.

**Quyết định RC.26:** chuyển sang **một GPU NVIDIA L4**. Với pipeline RC.24, L4 chỉ nhanh hơn T4 khoảng 7% nhưng tốn hơn khoảng 13% nên RC.25 chọn T4. Engine `fast_v2` (bf16, chạy theo lô, cần bộ nhớ 24 GB) khai thác được L4, nên trên L4 nó vừa nhanh hơn vừa rẻ hơn rõ rệt.

<details>
<summary><strong>Benchmark lịch sử RC.24 · T4 vs L4 (pipeline cũ, giữ để tham chiếu)</strong></summary>

| GPU | Kiến trúc | VRAM | Giá GPU tham chiếu tại thời điểm nghiên cứu |
| --- | --- | ---: | ---: |
| NVIDIA T4 | Turing | 16 GB | $0,54/giờ |
| NVIDIA L4 | Ada Lovelace | 24 GB | $0,7416/giờ |

| Bài thử 100 sản phẩm (600–699) | T4 | L4 |
| --- | ---: | ---: |
| Worker time | 10m 36s | 9m 49s |
| Modal execution | 11m 48s | 10m 27s |
| PER / FIX / FAILED | 4 / 92 / 4 | 4 / 92 / 4 |
| Credit ước tính | $0,15 | $0,17 |

Bài thử 21 sản phẩm (600–620): T4 2m17s, L4 2m33s, cùng 0 / 20 / 1. Giá GPU tham chiếu không bao gồm mọi thành phần compute; credit được ước tính từ biến động số dư, không phải hóa đơn tách riêng theo job.

</details>

## 08 · Chi phí & thời gian vận hành

| Hạng mục | Lịch sử | RC.26 | Nguồn số liệu RC.26 |
| --- | ---: | ---: | --- |
| Phân loại 4.409 sản phẩm | ≈ $7,85 · 430m01s | **≈ $1,38 · 69m26s** | ĐO (chênh lệch credit workspace) |
| Recovery bổ sung | ≈ $0,58 · 38m19s | ≈ $0,11–0,13 · 6m31s | thời gian ĐO, chi phí ƯỚC TÍNH theo worker time |
| **Tổng** | **≈ $8,43 · 468m20s** | **≈ $1,5 · 75m57s** | giảm ≈ 82% chi phí, nhanh hơn ≈ 6,2× |
| Khởi động lượt chính | 45m53s | 61 s | ĐO |

Chi phí quan sát được ước tính từ biến động credit của workspace Modal, không phải hóa đơn tách riêng theo job hay giá niêm yết hiện hành. Chưa tính nhân sự, máy tính và các dịch vụ khác.

Chi phí Modal cho nghiên cứu và nghiệm thu RC.27 (benchmark, chẩn đoán, môi trường thử nghiệm): **$0,663** theo billing (ĐO).

### Dự toán lô sản phẩm mới (ƯỚC TÍNH)

| Số sản phẩm | Thời gian ước tính | Credit ước tính | Cơ sở |
| ---: | ---: | ---: | --- |
| 100 | ≈ 2 phút | ≈ $0,04 | ĐO: 115 s, dòng 600–699 |
| 1.000 | ≈ 17 phút | ≈ $0,31–0,40 | ngoại suy |
| 4.409 | ≈ 70 phút | ≈ $1,38 | ĐO: lượt chính |
| 10.000 | ≈ 2h40m | ≈ $3,1–4,0 | ngoại suy |

Công thức ngoại suy: `thời gian ≈ 61 s khởi động + n × 0,95 s`; `credit ≈ n × $0,0003–0,0004` (cận dưới theo lượt 4.409 sản phẩm, cận trên theo bài 100 sản phẩm). Không tính chính xác hàng đợi, container bị thu hồi, retry hay khác biệt giữa các bộ dữ liệu (tỷ lệ media lỗi, kích thước tệp). Với tỷ giá giả định 26.000 VND/USD, lô 100 sản phẩm khoảng **1.040 đồng**; tỷ giá chỉ dùng minh họa.

## 09 · Tải và trải nghiệm

### Cách 1 — Dùng ứng dụng Windows (khuyến nghị cho người dùng cuối)

Tải từ [GitHub Releases · v0.4.0-rc.26](https://github.com/Hungnguyencode/Product-Classifier-V2/releases/tag/v0.4.0-rc.26).

| Tệp | Kích thước | SHA-256 |
| --- | ---: | --- |
| `ProductClassifierV2-0.4.0-rc.26-x64-Setup.exe` | 25.899.792 byte (≈ 25,9 MB) | `2ff131099aefbb95e049042f2db4a82740a267456c767d090065daeb06ab2f96` |
| `ProductClassifierV2-0.4.0-rc.26-x64-Portable.zip` | 33.124.314 byte (≈ 33,1 MB) | `5f57606515d064f1fbd9a38eb21a548a91b9f1285914fa2fa0e49101d51490b2` |
| `SHA256.json` | 1.108 byte | manifest kiểm tra tính toàn vẹn và nguồn build |

- **Setup:** cài cho người dùng hiện tại, không cần quyền admin, tạo shortcut Desktop và Start Menu. Cài đè lên RC.25 giữ nguyên tài khoản, phiên, job và tệp xuất.
- **Portable:** giải nén và chạy `ProductClassifierV2.exe`.
- Không cần Python, PowerShell, `PYTHONPATH` hay biến môi trường. Lần đầu mở: **Cài đặt & Kết nối** → kết nối tài khoản Modal của bạn → **Thiết lập AI**.
- Cả hai bản **chưa ký số**; Windows SmartScreen có thể cảnh báo. Đối chiếu SHA-256 trước khi chạy: `Get-FileHash .\<tên tệp> -Algorithm SHA256`.

Yêu cầu: Windows 10/11 x64, WebView2 Runtime (không có thì ứng dụng mở giao diện bằng trình duyệt mặc định), kết nối mạng và tài khoản Modal được cấp quyền nếu dùng AI thật.

Cài đặt, cập nhật và quay lui: [RELEASE_NOTES_RC26.md](RELEASE_NOTES_RC26.md).

### Cách 2 — Chạy từ mã nguồn (dành cho kỹ sư)

Chế độ demo local cho phép trải nghiệm luồng ứng dụng mà không cần chạy GPU thật. Demo là mô phỏng kỹ thuật, không dùng để đánh giá mô hình.

Xem **[RUN_DEMO.md](RUN_DEMO.md)** để tạo môi trường Python 3.12, chạy Local Web hoặc cửa sổ Desktop và thực hiện kiểm thử cơ bản.

### Cách 3 — Triển khai AI thật

Tham khảo [mục lục tài liệu vận hành](docs/README.md) và [HANDOFF.md](HANDOFF.md) để thiết lập Modal, kết nối workspace hợp lệ, kiểm tra phiên bản worker và quy trình rollback. Không lưu credential vào repository; chỉ gửi dữ liệu được phép xử lý trên cloud.

## 10 · Cấu trúc repository

```text
Product-Classifier-V2/
├── src/product_classifier/   # AI Engine, policy, backend, UI, fast_v2, deploy profile
├── packaging/windows/       # Desktop shell, build.ps1, NSIS, third-party notices
├── verification/            # Kiểm chứng, benchmark, qa_audit, Modal worker
├── tests/                   # Kiểm thử, fixture tổng hợp
├── scripts/                 # Công cụ chạy local
├── docs/                    # Hướng dẫn vận hành và kỹ thuật
│   └── assets/              # Ảnh giao diện công khai
├── evidence/                # Manifest và bằng chứng đã kiểm tra
├── README.md · RUN_DEMO.md · HANDOFF.md · RELEASE_NOTES_RC26.md
└── pyproject.toml
```

Mã nguồn và tài liệu bảo trì nằm trên `main`. Bộ cài được phân phối qua GitHub Releases, không commit vào cây mã nguồn.

**Nguồn gốc bản build RC.26:** bộ cài được build từ commit nội bộ `36eb2fe1fc57ed60f478da69a2d30e3a5b9b7ada` (`SHA256.json`: `source_commit`, `source_dirty=false`). Commit đó không được công bố vì tài liệu nội bộ kèm theo chứa định danh workspace và máy phát triển. Tag `v0.4.0-rc.26` trỏ về commit công khai có **toàn bộ mã nguồn, test, công cụ đóng gói và kiểm chứng trùng từng byte** với commit build (cùng tree hash); chỉ tài liệu được khử nhạy cảm. Cách tự kiểm tra: [RELEASE_NOTES_RC26.md](RELEASE_NOTES_RC26.md#nguồn-gốc-bản-build).

Dữ liệu khách hàng, notebook gốc, model weights, checkpoint, môi trường Python và credential không thuộc cây mã nguồn.

| Tài liệu | Nội dung |
| --- | --- |
| [PROJECT_SPEC.md](PROJECT_SPEC.md) | Phạm vi sản phẩm |
| [CLASSIFICATION_POLICY.md](CLASSIFICATION_POLICY.md) | Chính sách phân loại |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Thiết kế hệ thống |
| [BENCHMARK_BASELINE.md](BENCHMARK_BASELINE.md) | Đường cơ sở nghiên cứu |
| [ACCEPTANCE_CRITERIA.md](ACCEPTANCE_CRITERIA.md) | Tiêu chí nghiệm thu |
| [RELEASE_NOTES_RC27.md](RELEASE_NOTES_RC27.md) | RC.27 (ứng viên): benchmark, audit, checklist máy sạch, chuẩn bị phát hành |
| [CHANGELOG.md](CHANGELOG.md) | Thay đổi theo phiên bản |
| [RELEASE_NOTES_RC26.md](RELEASE_NOTES_RC26.md) | Ghi chú phát hành, cài đặt, cập nhật, quay lui |
| [RELEASE_ACCEPTANCE_RC26.md](RELEASE_ACCEPTANCE_RC26.md) | Biên bản nghiệm thu RC.26 |
| [FINAL_QA_REPORT.md](FINAL_QA_REPORT.md) | Báo cáo QA, phát hiện và trạng thái |
| [PERFORMANCE_OPTIMIZATION.md](PERFORMANCE_OPTIMIZATION.md) | Nhật ký kỹ thuật tối ưu hiệu năng |
| [HANDOFF.md](HANDOFF.md) | Bàn giao, hash, giới hạn còn tồn tại |
| [docs/README.md](docs/README.md) | Mục lục tài liệu vận hành |

## 11 · Trạng thái kiểm thử & phát hành

| Hạng mục | Kết quả RC.26 (ĐO) |
| --- | --- |
| Full suite (CPython 3.12.6, không `PYTHONPATH`) | **691 passed, 0 failed** |
| Test chập chờn WinError 10053 | Là lỗi thật của server; đã sửa, không nới assertion (tái hiện 172/600 → 0/600) |
| Kiểm thử cửa sổ Desktop thật (nhập CSV/XLSX, lưu tệp xuất, liên kết ngoài, hộp thoại đăng nhập, chặn đóng) | pass (chạy từ mã nguồn RC.26) |
| Build | `source_dirty=false`; 47 tệp nguồn worker trong gói trùng nội dung với commit build (28 trùng byte, 19 chỉ khác ký tự xuống dòng CRLF của checkout Windows); không có PyMuPDF trong gói Desktop; có `THIRD_PARTY_NOTICES.txt` |
| Khởi chạy Portable | giao diện sẵn sàng sau **1,6–2,1 s**; `--self-check` pass; Demo + xuất tệp pass |
| Cài đè lên RC.25 đang dùng | pass; mở lại bằng shortcut sau **2,2 s**; giữ nguyên **845/845** tệp dữ liệu người dùng và **46** phiên |
| Máy sạch · ký số · mở `Combined.xlsx` bằng Excel | **Chưa thực hiện** |

**RC.27 (ứng viên, ĐO trên máy phát triển):** 785 passed, 0 failed; build `source_dirty=false`, self-check, smoke Desktop, quét gói đạt; Cập nhật AI, job thật và quay lui đạt trên môi trường Modal thử nghiệm riêng. **Chưa thực hiện:** cài trên máy sạch, ký số.

Kết quả trên đo trên máy phát triển, không phải CI. Danh sách việc còn lại trên máy sạch: [RELEASE_ACCEPTANCE_RC26.md](RELEASE_ACCEPTANCE_RC26.md) mục 7.

<details>
<summary><strong>Trạng thái RC.25 (lịch sử)</strong></summary>

| Hạng mục | Kết quả báo cáo |
| --- | --- |
| Suite offline trước dọn repo | 397/397 ở lần chạy cuối được báo cáo |
| Sau dọn repo | 333 PASS, 1 FAIL do thiếu `clr_loader` ở môi trường đó |
| Kiểm thử tập trung Desktop / packaging / lifecycle | 24/24 PASS |
| Portable | 1.178 mục, kiểm tra ZIP và hash đạt |
| Windows sạch / nghiệm thu nghiệp vụ | Chưa hoàn tất |

RC.25 được phát hành dưới nhãn Pre-release ngày 04/12/2026 và vẫn có trên trang Releases để quay lui.

</details>

## 12 · Hành trình phát triển

| Giai đoạn | Kết quả |
| --- | --- |
| Nghiên cứu dữ liệu | Làm sạch, enrichment và thu hẹp phạm vi bài toán |
| V1 · Kaggle Notebook | Pipeline đa mô hình, Postprocessing, Final Recovery |
| Benchmark & V2 | Thực nghiệm, refactor, chuyển sang cloud application |
| RC.01–RC.19 | Quản lý phiên, giao diện, checkpoint, xử lý nền |
| RC.20–RC.23 | Recovery và cải thiện xử lý media lớn |
| RC.24 | Benchmark T4/L4, lựa chọn GPU triển khai |
| RC.25 | Desktop WebView2, đóng gói Windows và phát hành GitHub |
| **RC.26** | **Engine `fast_v2` trên L4, Recovery thích ứng: 4.409 sản phẩm từ 430 phút xuống 69 phút** |
| RC.27 (ứng viên) | Policy C, ép đầu JSON, vá CVE worker; benchmark 16,9 s/20 sản phẩm, 0 output lỗi |

---

<div align="center">

**PRODUCT CLASSIFIER V2**

*Từ nghiên cứu AI đến ứng dụng có thể bàn giao.*

[Repository](https://github.com/Hungnguyencode/Product-Classifier-V2)
 · [Release RC.26](https://github.com/Hungnguyencode/Product-Classifier-V2/releases/tag/v0.4.0-rc.26)
 · [Release RC.25](https://github.com/Hungnguyencode/Product-Classifier-V2/releases/tag/v0.4.0-rc.25)
 · [Demo](RUN_DEMO.md)

</div>
