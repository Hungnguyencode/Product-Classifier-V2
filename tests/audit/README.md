# Chạy kiểm thử ngoại tuyến C01

Chạy từ thư mục gốc repo trên Python 3.12. Cần `openpyxl==3.1.5` để đọc XLSX. Nếu cần cài, dùng wheelhouse local chứa wheel của `openpyxl` và dependency `et_xmlfile`.

```powershell
python -m pip install --no-index --find-links C:/path/to/wheelhouse "openpyxl==3.1.5"
python -X utf8 -m unittest discover -s tests/audit -p 'test_*.py' -v
```

Đặt đủ chín nguồn đúng tên trong `legacy/private/` theo `evidence/SOURCE_MANIFEST.json`. Thiếu nguồn hoặc dependency làm suite báo lỗi. Các kiểm thử dữ liệu xác minh kích thước và SHA-256 trước khi parse. XLSX được đọc ở chế độ chỉ đọc, dùng giá trị lưu trong tệp và tắt liên kết ngoài. Các metric tính trực tiếp từ `Scoring`, đối chiếu `Blind_600`, `Sampling` và CSV cuối.

Kiểm thử synthetic khóa SHA-256 của hai cell nguồn rồi chỉ nạp các khai báo hàm đã rà soát. Stub cung cấp fetch, decode và inference. Các phép thử dùng dữ liệu tự tạo và giữ nguyên cả corner case V1. Suite chỉ đọc đầu vào, không cần GPU, mạng, mô hình, URL artwork hay chạy toàn bộ cell. Kết quả kiểm thử không chứa dữ liệu từng dòng.
