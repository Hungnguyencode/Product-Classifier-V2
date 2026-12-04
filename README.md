<div align="center">

# PRODUCT CLASSIFIER V2

### Từ bảng dữ liệu sản phẩm đến kết quả phân loại bằng AI

**Desktop Edition · Windows x64 · Cloud GPU**

![Release](https://img.shields.io/badge/release-0.4.0--rc.25-0F766E?style=flat-square)
![Platform](https://img.shields.io/badge/platform-Windows%20x64-2563EB?style=flat-square)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square)
![GPU](https://img.shields.io/badge/Modal-NVIDIA%20T4-76B900?style=flat-square)
![Status](https://img.shields.io/badge/status-release%20candidate-D97706?style=flat-square)

Ứng dụng phân loại thiết kế sản phẩm cá nhân hóa và sản phẩm cố định,<br>
kết hợp bốn mô hình AI với quy trình xử lý dữ liệu có thể tiếp tục và kiểm tra lại.

[**Tải ứng dụng RC.25**](https://github.com/Hungnguyencode/Product-Classifier-V2/releases/tag/v0.4.0-rc.25)
 · [Chạy demo từ mã nguồn](RUN_DEMO.md)
 · [Tài liệu kỹ thuật](docs/README.md)
 · [Trạng thái bàn giao](HANDOFF.md)

</div>

---

## 01 · Tổng quan

Product Classifier V2 là ứng dụng Windows hỗ trợ đội ngũ vận hành xử lý danh sách sản phẩm in theo đơn hàng (print-on-demand). Hệ thống đọc bảng CSV/Excel, lấy ảnh hoặc PDF thiết kế từ nguồn được phép truy cập, phân tích nội dung bằng AI và xuất kết quả để nhân viên rà soát.

Thay vì phải mở từng thiết kế và đánh giá thủ công từ đầu, nhân viên có thể xử lý hàng loạt, theo dõi tiến độ, xem lý do phân loại và tập trung vào những dòng gặp lỗi hoặc cần kiểm tra kỹ.

| Quy mô thực nghiệm | Kết quả Recovery | GPU triển khai | Chi phí tham chiếu |
| :---: | :---: | :---: | :---: |
| **4.409** sản phẩm | **165/816** dòng được phục hồi | **NVIDIA T4** · 16 GB | **~$0,03** / 20 sản phẩm |
| Bộ dữ liệu gốc | 20,22% nhóm FAILED | Cloud GPU trên Modal | Dựa trên benchmark RC.24 |

> Đây là bản ứng viên bàn giao **0.4.0-rc.25**, chưa ký số và chưa nghiệm thu đầy đủ trên máy sạch. Các số liệu thực nghiệm trong README được tổng hợp từ các lần chạy trước RC.25; không phải cam kết SLA hay độ chính xác của bản phát hành.

![Giao diện tổng quan Product Classifier V2](docs/assets/01-tong-quan.png)

*Ảnh giao diện thực tế đã che thông tin nội bộ. Dashboard tổng hợp nhiều phiên đã lưu, có thể gồm các lượt chạy lặp; số liệu trên dashboard không phải kết quả duy nhất của bộ 4.409 sản phẩm.*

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
| **AI phân tích thiết kế** | Kết hợp Qwen3.5, CLIP, RapidOCR và YuNet; xử lý ảnh/PDF theo giới hạn tài nguyên |
| **Cloud GPU** | Modal Cloud, một GPU NVIDIA T4; quản lý nhiều cấu hình tài khoản và thiết lập AI từ ứng dụng |
| **Quản lý phiên** | Theo dõi tiến độ, lưu checkpoint, tạm dừng, tiếp tục, lịch sử xử lý |
| **Automatic Recovery** | Thử lại lỗi có khả năng khôi phục, bảo toàn kết quả đã thành công |
| **Báo cáo** | Chi tiết phân loại, thống kê theo phiên, xuất năm tệp CSV/XLSX |
| **Desktop** | Cửa sổ Windows WebView2, giao diện sáng/tối và Local Web dự phòng |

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

*Trung tâm xuất tệp: một bảng tổng hợp và các nhóm kết quả riêng. Ảnh là một phiên minh họa khác với benchmark GPU ở mục 07; thông tin nội bộ đã được che.*

### Năm tệp đầu ra

| Tệp | Nội dung |
| --- | --- |
| `Combined.xlsx` | Bảng tổng hợp định dạng Excel, thuận tiện rà soát và bàn giao |
| `Combined.csv` | Bảng tổng hợp dạng CSV phục vụ xử lý tiếp |
| `Personalized.csv` | Các dòng được gán PER |
| `Fixed.csv` | Các dòng được gán FIX |
| `Failed.csv` | Các dòng lỗi kỹ thuật, cần xử lý lại hoặc kiểm tra thủ công |

Khi hợp nhất kết quả, cần đối soát định danh dòng gốc để tránh mất hoặc trùng sản phẩm. Tổng số dòng PER, FIX và FAILED phải bằng phạm vi đầu vào được chọn.

## 05 · Kiến trúc hệ thống

```mermaid
flowchart TD
    U["Người dùng / Windows Desktop"] --> UI["WebView2 UI"]
    UI --> B["Local backend · Python · SQLite"]
    W["Local Web dự phòng / Demo"] --> B
    B -->|"AI thật · tài khoản được cấp quyền"| M["Modal Cloud · NVIDIA T4"]
    M --> P["Tải media hợp lệ · tiền xử lý ảnh/PDF"]
    P --> Q["Qwen3.5-4B NF4"]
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
    F --> R["Automatic Recovery · lỗi đủ điều kiện"]
    R -->|"Khôi phục được"| S
    R -->|"Không khôi phục"| E["FAILED còn lại"]
    S --> K["Checkpoint · hợp nhất kết quả"]
    E --> K
    K --> B
    B --> X["Rà soát · 5 tệp CSV/XLSX"]
```

*Sơ đồ logic cấp cao, không thể hiện thứ tự gọi mô hình nội bộ hoặc tất cả nhánh lỗi.*

| Thành phần | Vai trò |
| --- | --- |
| **Qwen3.5-4B NF4** | Phân tích ngữ cảnh và nội dung artwork bằng mô hình đa phương thức |
| **CLIP ViT-B/32** | Trích xuất đặc trưng hình ảnh, cung cấp tín hiệu bổ trợ |
| **RapidOCR** | Nhận diện chữ trên thiết kế |
| **YuNet** | Cung cấp tín hiệu phát hiện khuôn mặt |
| **Modal Cloud** | Thực thi inference và xử lý nền trên GPU |
| **Python / SQLite** | Backend local, quản lý phiên và dữ liệu vận hành |
| **JavaScript / HTML / CSS / WebView2** | Giao diện ứng dụng Windows |
| **PowerShell / NSIS** | Công cụ đóng gói và tạo bộ cài |

Mô hình được chạy trên cloud khi chọn AI thật. Máy người dùng không cần GPU rời để inference. Các phiên cloud đã được thử nghiệm chạy nền khi máy tắt; khả năng tiếp tục phụ thuộc trạng thái job, quyền truy cập, hạ tầng và tài nguyên Modal. Không dùng các tài khoản hoặc nguồn dữ liệu khi chưa được cấp quyền.

## 06 · Đánh giá trên dữ liệu thực tế

### 6.1. Xử lý toàn bộ bộ dữ liệu 4.409 sản phẩm

| Chỉ số | V2 trước Recovery | V2 sau Recovery* | Thay đổi |
| --- | ---: | ---: | ---: |
| PER | 572 | 578 | +6 |
| FIX | 3.021 | 3.180 | +159 |
| FAILED | 816 | 651 | −165 |
| **Phân loại thành công** | **3.593** | **3.758** | **+165** |
| **Coverage** | **81,49%** | **85,23%** | **+3,74 điểm %** |

\* Kết quả cộng gộp dự kiến từ lần chạy chính và Recovery. Cần đối soát định danh dòng gốc trước khi sử dụng như bộ kết quả chính thức. Chưa đo lại toàn bộ 4.409 dòng bằng kiến trúc RC.25.

**Coverage = số dòng có nhãn PER hoặc FIX / tổng số dòng đầu vào.** Đây là tỷ lệ xử lý được, không phải tỷ lệ dự đoán đúng.

### 6.2. Automatic Recovery

| Chỉ số | Kết quả đã báo cáo |
| --- | ---: |
| Đầu vào Recovery | 816 |
| Phục hồi thành công | **165 (20,22%)** |
| Chưa phục hồi | 651 |
| Worker time | 38 phút 19 giây |
| Modal execution | 40 phút 13 giây |
| Số lượt gọi GPU | 1 |

Recovery không tự động biến các dòng lỗi thành FIX. Cơ chế chỉ thử lại lỗi đủ điều kiện, chẳng hạn lỗi media có thể phục hồi, và giữ các lỗi còn lại dưới dạng FAILED. Không vượt quyền truy cập của nguồn dữ liệu.

### 6.3. So sánh các mốc nghiên cứu

| Mốc | Thành công | FAILED | Coverage |
| --- | ---: | ---: | ---: |
| V1 Kaggle ban đầu | 3.716 | 693 | 84,28% |
| V1 sau Postprocessing | 3.730 | 679 | 84,60% |
| V2 trước Recovery | 3.593 | 816 | 81,49% |
| **V2 sau Recovery*** | **3.758** | **651** | **85,23%** |
| V1 Kaggle Final | 3.882 | 527 | 88,05% |

V2 sau Recovery vẫn thấp hơn V1 Final 124 sản phẩm xử lý thành công. Giá trị của V2 là chuyển quy trình nghiên cứu trên notebook thành ứng dụng desktop có quản lý phiên, xử lý nền, Recovery và xuất tệp thống nhất — không phải tuyên bố vượt V1 về mọi chỉ số.

### 6.4. Chất lượng phân loại và giới hạn đánh giá

Dự án đã có benchmark nghiên cứu 600 mẫu gán nhãn thủ công. Xem [BENCHMARK_BASELINE.md](BENCHMARK_BASELINE.md) để hiểu phương pháp đánh giá và đường cơ sở. README này không gán các chỉ số accuracy, precision, recall hoặc F1 của một bản nghiên cứu cho RC.25, vì chưa có bảng đánh giá độc lập đầy đủ của bản bàn giao trong số liệu tổng kết.

Các chỉ số coverage, throughput và tính nhất quán GPU ở đây không thay thế đánh giá chất lượng nhãn. Confidence do hệ thống xuất cũng không nên được hiểu mặc định là xác suất đã hiệu chỉnh.

## 07 · Benchmark GPU — T4 vs L4

Hai GPU được thử trên cùng pipeline RC.24. T4 là cấu hình bàn giao của RC.25; L4 là phương án nghiên cứu.

| GPU | Kiến trúc | VRAM | Giá GPU tham chiếu tại thời điểm nghiên cứu |
| --- | --- | ---: | ---: |
| **NVIDIA T4** | Turing | 16 GB | $0,54/giờ |
| NVIDIA L4 | Ada Lovelace | 24 GB | $0,7416/giờ |

Giá GPU tham chiếu không bao gồm mọi thành phần compute. Chi phí quan sát bên dưới được ước tính từ biến động credit workspace, không phải giá niêm yết hiện hành hay hóa đơn tách riêng theo job.

### Bài thử 21 sản phẩm · dòng 600–620

| Chỉ số | T4 | L4 |
| --- | ---: | ---: |
| Worker time | **2m 17s** | 2m 33s |
| Modal execution | **2m 38s** | 2m 52s |
| Credit ước tính | $0,03 | $0,03 |
| PER / FIX / FAILED | 0 / 20 / 1 | 0 / 20 / 1 |
| Coverage | 95,24% | 95,24% |

Nhãn và confidence được báo cáo trùng nhau ở cả 21 dòng.

### Bài thử 100 sản phẩm · dòng 600–699

| Chỉ số | T4 | L4 |
| --- | ---: | ---: |
| Worker time | 10m 36s | **9m 49s** |
| Modal execution | 11m 48s | **10m 27s** |
| Thời gian worker / sản phẩm | 6,36 s | **5,89 s** |
| Throughput worker | 566 SP/giờ | **611 SP/giờ** |
| PER / FIX / FAILED | 4 / 92 / 4 | 4 / 92 / 4 |
| Coverage | 96% | 96% |
| Credit ước tính | **$0,15** | $0,17 |

L4 giảm khoảng **7,39% worker time** so với T4, nhưng mức credit quan sát tăng khoảng **13,33%**. Hai GPU có cùng số lượng nhãn trong bài thử 100 dòng, chưa đối chiếu đầy đủ từng dòng. Hai bài thử cũng có phạm vi dữ liệu chồng lấp; không xem chúng như hai mẫu độc lập.

**Quyết định:** chọn NVIDIA T4 để cân bằng tốc độ, chi phí và độ ổn định trong phạm vi thử nghiệm. Không suy rộng kết quả sang mọi loại dữ liệu hay mọi GPU.

## 08 · Chi phí & thời gian vận hành

### Lần chạy toàn bộ và Recovery (số liệu lịch sử)

| Hạng mục | Worker time | Credit ước tính |
| --- | ---: | ---: |
| Phân loại 4.409 sản phẩm | ~7h 10m | $7,85 |
| Recovery 816 sản phẩm | 38m 19s | $0,58 |
| **Tổng** | **~7h 48m** | **$8,43** |

Lần chạy chính dùng worker đời trước: 186 lượt thực thi, wall-clock khoảng 11h 37m. Worker time chỉ tính thời gian worker được ghi nhận; không đồng nhất với thời gian người dùng chờ hoàn tất.

Chi phí bình quân theo tổng credit ước tính: khoảng $1,91/1.000 sản phẩm đầu vào. Chi phí riêng Recovery có thể bao gồm các lần chạy mẫu liên quan. Tổng credit phát triển và thử nghiệm được báo cáo ở mốc tổng kết là $10,08; không phải toàn bộ chi phí dự án (chưa tính nhân sự, máy tính và các dịch vụ khác).

### Dự toán lô sản phẩm mới

| GPU | Lô 20 sản phẩm | Worker time ngoại suy | Khoảng thời gian tham chiếu |
| --- | ---: | ---: | ---: |
| **T4** | **~$0,03** | ~2m 07s | ~2–3 phút |
| L4 | ~$0,034 | ~1m 58s | ~2–3 phút |

Dự toán theo benchmark 100 dòng, đối chiếu bài thử 21 dòng. Với tỷ giá giả định 26.000 VND/USD, $0,03 tương đương **780 đồng**; khoảng 39 đồng trên mỗi sản phẩm đầu vào. Tỷ giá này chỉ dùng minh họa, không phải tỷ giá hiện hành.

<details>
<summary><strong>Bảng ngoại suy theo quy mô — NVIDIA T4</strong></summary>

| Số sản phẩm | Worker time ước tính | Credit ước tính |
| ---: | ---: | ---: |
| 20 | ~2m 07s | $0,03 |
| 50 | ~5m 18s | $0,075 |
| 100 | 10m 36s | $0,15 |
| 500 | ~53m | $0,75 |
| 1.000 | ~1h 46m | $1,50 |
| 4.409 | ~7h 47m | $6,61 |
| 10.000 | ~17h 40m | $15,00 |

Công thức: `worker_seconds ≈ n × 6,36`; `credit_USD ≈ n × 0,0015`.

Không tính chính xác cold start, queue, lưu trữ, CPU, RAM, retry hay các yếu tố có thể thay đổi giữa lô. Đây là ngoại suy tuyến tính, không phải benchmark toàn bộ RC.25.

</details>

## 09 · Tải và trải nghiệm

### Cách 1 — Dùng ứng dụng Windows (khuyến nghị cho người dùng cuối)

Tải từ [GitHub Releases · v0.4.0-rc.25](https://github.com/Hungnguyencode/Product-Classifier-V2/releases/tag/v0.4.0-rc.25).

| Tệp | Dung lượng hiển thị trên GitHub | Mục đích |
| --- | ---: | --- |
| `ProductClassifierV2-0.4.0-rc.25-x64-Setup.exe` | 24,5 MB | Bản cài đặt |
| `ProductClassifierV2-0.4.0-rc.25-x64-Portable.zip` | 31,4 MB | Bản giải nén và sử dụng |
| `SHA256.json` | ~1,08 KB | Manifest kiểm tra tính toàn vẹn và nguồn build |

Portable đã được kiểm tra ZIP và danh sách tệp trong phạm vi kiểm tra cục bộ. Setup khớp hash với manifest nhưng chưa được kiểm tra trực tiếp toàn bộ nội dung nhúng. Cả hai bản chưa ký số; Windows có thể hiển thị cảnh báo. Chỉ sử dụng artifact từ nguồn tin cậy, kiểm tra hash, quét bảo mật và tuân thủ chính sách thiết bị của tổ chức.

Yêu cầu: Windows x64, WebView2 Runtime tương thích cho Desktop, kết nối mạng và tài khoản Modal được cấp quyền nếu sử dụng AI thật. Không cần tự cài Python cho bản đóng gói.

### Cách 2 — Chạy từ mã nguồn (dành cho kỹ sư)

Chế độ demo local cho phép trải nghiệm luồng ứng dụng mà không cần chạy GPU thật. Demo là mô phỏng kỹ thuật, không dùng để đánh giá mô hình.

Xem **[RUN_DEMO.md](RUN_DEMO.md)** để tạo môi trường Python 3.12, chạy Local Web và thực hiện kiểm thử cơ bản.

### Cách 3 — Triển khai AI thật

Tham khảo [mục lục tài liệu vận hành](docs/README.md) và [HANDOFF.md](HANDOFF.md) để thiết lập Modal, kết nối workspace hợp lệ, kiểm tra phiên bản worker và quy trình rollback. Không lưu credential vào repository; chỉ gửi dữ liệu được phép xử lý trên cloud.

## 10 · Cấu trúc repository

```text
Product-Classifier-V2/
├── src/product_classifier/   # AI Engine, policy, backend, UI
├── packaging/windows/       # Desktop shell, build.ps1, NSIS
├── verification/            # Kiểm chứng, bundle và Modal worker
├── tests/                   # Kiểm thử, fixture tổng hợp
├── scripts/                 # Công cụ chạy local
├── docs/                    # Hướng dẫn vận hành và kỹ thuật
│   └── assets/              # Ảnh giao diện công khai
├── evidence/                # Manifest và bằng chứng đã kiểm tra
├── README.md
├── RUN_DEMO.md
├── HANDOFF.md
└── pyproject.toml
```

Mã nguồn và các tài liệu bảo trì nằm trên `main`. Bộ cài được phân phối qua GitHub Releases, không commit vào cây mã nguồn. Tag `v0.4.0-rc.25` trỏ về commit nguồn build `236f2596a6673a33953da2283249618754efd110`; vì vậy snapshot source của Release không bao gồm các chỉnh sửa tài liệu sau build.

Tài liệu nghiên cứu đã lưu trữ, dữ liệu khách hàng, notebook gốc, model weights, checkpoint, môi trường Python và credential không thuộc cây mã nguồn phát hành hiện tại.

| Tài liệu | Nội dung |
| --- | --- |
| [PROJECT_SPEC.md](PROJECT_SPEC.md) | Phạm vi sản phẩm |
| [CLASSIFICATION_POLICY.md](CLASSIFICATION_POLICY.md) | Chính sách phân loại |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Thiết kế hệ thống |
| [BENCHMARK_BASELINE.md](BENCHMARK_BASELINE.md) | Đường cơ sở nghiên cứu |
| [ACCEPTANCE_CRITERIA.md](ACCEPTANCE_CRITERIA.md) | Tiêu chí nghiệm thu |
| [HANDOFF.md](HANDOFF.md) | Bàn giao, hash, giới hạn còn tồn tại |
| [docs/README.md](docs/README.md) | Mục lục tài liệu vận hành |

## 11 · Trạng thái kiểm thử & phát hành

| Hạng mục | Kết quả báo cáo |
| --- | --- |
| Suite offline trước dọn repo | 397/397 ở lần chạy cuối được báo cáo trong tổng kết |
| Sau dọn repo | 333 PASS, 1 FAIL do thiếu `clr_loader` ở môi trường đó |
| Kiểm thử tập trung Desktop / packaging / lifecycle với dependencies đầy đủ | **24/24 PASS** |
| Portable | 1.178 mục, kiểm tra ZIP và hash đạt |
| Setup | Hash khớp; chưa kiểm tra trực tiếp payload nhúng |
| Chạy từ source | Local UI khởi động, HTTP 200 được ghi nhận |
| Windows sạch / nghiệm thu nghiệp vụ | Chưa hoàn tất |

Các suite trên có phạm vi khác nhau, không cộng số test hoặc dùng kết quả tập trung để tuyên bố toàn bộ suite sau dọn repo đã PASS. Số liệu được tổng hợp từ báo cáo phát triển, không phải kết quả CI trực tiếp của README.

Bản **RC.25** đã được phát hành dưới nhãn **Pre-release** ngày 04/12/2026. Phần phát triển bản ứng viên đã hoàn thành; vẫn cần nghiệm thu trên môi trường sử dụng thực tế.

## 12 · Hành trình phát triển

| Giai đoạn | Kết quả |
| --- | --- |
| Nghiên cứu dữ liệu | Làm sạch, enrichment và thu hẹp phạm vi bài toán |
| V1 · Kaggle Notebook | Pipeline đa mô hình, Postprocessing, Final Recovery |
| Benchmark & V2 | Thực nghiệm, refactor, chuyển sang cloud application |
| RC.01–RC.19 | Quản lý phiên, giao diện, checkpoint, xử lý nền |
| RC.20–RC.23 | Recovery và cải thiện xử lý media lớn |
| RC.24 | Benchmark T4/L4, lựa chọn GPU triển khai |
| **RC.25** | **Desktop WebView2, đóng gói Windows và phát hành GitHub** |

---

<div align="center">

**PRODUCT CLASSIFIER V2**

*Từ nghiên cứu AI đến ứng dụng có thể bàn giao.*

[Repository](https://github.com/Hungnguyencode/Product-Classifier-V2)
 · [Release RC.25](https://github.com/Hungnguyencode/Product-Classifier-V2/releases/tag/v0.4.0-rc.25)
 · [Demo](RUN_DEMO.md)

</div>
