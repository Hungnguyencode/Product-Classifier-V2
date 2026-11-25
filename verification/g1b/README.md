# G1b · Chạy đối chiếu V1 trên Kaggle

## Chạy với bộ synthetic

1. Import `G1b_Kaggle_Verification.ipynb` vào một notebook **Private** trên Kaggle. Chọn accelerator **T4** và bật Internet để cài gói và tải model công khai. Nếu cấu hình T4 hiển thị hai GPU, kit vẫn chỉ chạy trên `cuda:0`. [Tài liệu Kaggle Notebooks](https://www.kaggle.com/docs/notebooks).
2. Mở session mới, giữ nguyên ba thiết lập `None`, chọn **Run All** một lần. Notebook tự tạo 24 dòng artwork vẽ bằng mã. Lần đầu cần tải khoảng 10 GB trọng số Qwen và CLIP. Hai lượt dùng chung các model đã nạp. [Qwen snapshot](https://huggingface.co/Qwen/Qwen3.5-4B/tree/851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a), [CLIP snapshot](https://huggingface.co/openai/clip-vit-base-patch32/tree/3d74acf9a28c67741b2f4f2ea7635f0aaf6f0268).
3. Tải **G1b_verification_report.zip** từ link cuối notebook hoặc từ thư mục output `/kaggle/working`. Mở `verification.json`. Nếu notebook dừng ở bước cài đặt hoặc nạp model, báo cáo ghi stage, loại lỗi và trạng thái từng model đã nạp. [Hướng dẫn tải output của Kaggle](https://www.youtube.com/watch?v=qBKd-3sbSZU).

`scope: synthetic` là smoke test với artefact tự tạo và model thật nếu lượt chạy hoàn tất. Các hình có tên hư cấu, đồ họa chung, họa tiết, thumbnail và PDF nhiều trang. Bộ test cũng có design trùng, nhiều artwork và media hỏng, thiếu hoặc rỗng. Không đặt nhãn kỳ vọng hay số lượng mục tiêu. Khi xem báo cáo, kiểm tra `models`, `passes`, rồi `rows` để thấy dòng lệch và sự kiện model, gồm OOM ngay cả khi retry thành công và lỗi JSON. `run_status: completed` chỉ cho biết đã thu đủ kết quả đối chiếu.

## Tùy chọn snapshot được cấp quyền

Chỉ gắn snapshot khi PO và chủ dữ liệu đã cho phép dùng media đó trên Kaggle. Đặt manifest JSON cùng các tệp media trong input riêng tư. Giữ 20–30 dòng, mỗi trường là chuỗi, và dùng alias để nối thiết kế với tệp đã đóng băng. Lấy SHA-256 cho từng tệp bằng `Get-FileHash -Algorithm SHA256` hoặc công cụ tương đương. Mỗi asset tối đa 30 MiB. Mẫu dưới đây rút gọn còn một dòng.

```json
{
  "scope": "authorized",
  "authorization_id": "approval-reference",
  "assets": {
    "a01": {"path": "media/a01.png", "content_type": "image/png", "sha256": "<64 hex>"}
  },
  "rows": [
    {"provider": "", "title": "", "product_type": "print", "size": "", "thumbnail": "", "designs": "a01"}
  ]
}
```

Điền `AUTHORIZED_MANIFEST` bằng đường dẫn tuyệt đối của manifest đã gắn và `AUTHORIZATION_ID` bằng mã tham chiếu không bí mật. Có thể nối nhiều alias bằng `|`. Alias `missing` mô phỏng lỗi đọc. Giữ thứ tự manifest để đối chiếu `row_index` zero-based với báo cáo. Kit kiểm tra hash, đọc đúng các local asset rồi giữ byte trong bộ nhớ cho cả hai lượt. Giữ snapshot và ánh xạ dòng ở nơi được duyệt.

## Phạm vi phép đo

- Reference chỉ dùng caption M11 và hàm chọn, giải mã, inference, aggregation ở M13/M15 của notebook đã xác minh SHA-256. Kit dùng V1 C02 nguyên trạng. Cả hai lượt thay transport HTTP bằng cùng snapshot local và xử lý index theo cùng thứ tự với image cache riêng.
- Các gói trực tiếp dùng phiên bản chính xác trong `locks.py`. Kit giữ bản PyTorch CUDA do Kaggle cung cấp, ràng buộc pip giữ nguyên bản đó, yêu cầu PyTorch ≥2.6, và ghi Python/Torch/CUDA/driver cùng các GPU thấy được. Để lặp lại, sao giá trị nền tảng từ báo cáo đầu vào `EXPECTED_PLATFORM`. Tương thích của tổ hợp pin với image Kaggle thực tế sẽ được xác nhận ở lượt chạy đó. [Kaggle Docker](https://github.com/Kaggle/docker-python/blob/main/Dockerfile.tmpl), [Transformers 5.20.2](https://pypi.org/project/transformers/5.20.2/).
- Qwen và CLIP dùng revision đầy đủ. YuNet dùng revision và SHA-256. RapidOCR 3.7.0 dùng ba ONNX PP-OCRv4 mặc định của release, khóa SHA-256 và giữ các tham số mặc định khác. Kit dừng nếu một model không nạp được. [YuNet pinned artifact](https://huggingface.co/opencv/opencv_zoo/blob/d4938dfc9d4ec5d098bfa33e98b3f3345a236586/models/face_detection_yunet/face_detection_yunet_2023mar.onnx), [RapidOCR v3.7.0 model registry](https://github.com/RapidAI/RapidOCR/blob/v3.7.0/python/rapidocr/default_models.yaml).
- Báo cáo ghi thời gian setup, thời gian hai lượt, throughput, đỉnh bộ nhớ CUDA allocated/reserved và đỉnh RSS tiến trình. V1 reference chạy trước và engine chạy sau trên cùng model instance. Số đo có ảnh hưởng warm-up và không đủ để kết luận tốc độ tương đối. Không đưa byte ảnh, OCR thô, tên, prompt, URL hay nguyên văn exception từ dòng dữ liệu vào report.

## Tái tạo tại repo

```powershell
python -X utf8 verification/g1b/build_notebook.py
python -X utf8 -m pytest -q tests/audit tests/parity tests/fixture_checks -ra
```

Tái tạo notebook cần đúng Main notebook riêng trong `legacy/private/`. Chạy bản notebook đã tạo trên Kaggle chỉ cần chính file notebook khi dùng synthetic. Không đưa nguồn private lên Kaggle.
