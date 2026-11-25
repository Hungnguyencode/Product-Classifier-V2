# C07 · Smoke test GPU với ảnh đóng gói

C07 dùng đúng sáu sản phẩm do C06 sinh, gồm một dòng nhiều artwork, một dòng dùng thumbnail và một dòng thiếu media. Sáu PNG và manifest đã được đóng băng. Các alias `c07.example.test` chỉ dùng để tra ảnh trong bundle, nên không cần host ảnh, dataset Kaggle hay upload file đầu vào riêng. Lệnh `prepare` tạo local job và bundle từ source đã review. Khi PO được phép gửi, mỗi lượt được đóng thành một private script tự chứa qua CLI Kaggle chính thức.

## Chuẩn bị Windows

Mở PowerShell tại thư mục gốc repo, dùng môi trường Python của ứng dụng với `openpyxl`. Nếu tạo môi trường mới, cài `openpyxl==3.1.5` và CLI Kaggle chính thức. Đặt credential ngoài repo theo cơ chế xác thực của Kaggle. Dùng file quản trị **riêng cho C07**, lưu local bên ngoài repo. Có thể chuẩn bị job local khi chưa có quyền.

```json
{
  "kaggle_owner": "your-kaggle-owner",
  "written_approval": "",
  "provider_permitted": false,
  "data_approval": "",
  "media_hosts": [],
  "qwen_devices": [0],
  "max_seconds": 1800
}
```

Điền username Kaggle thật. Chỉ đặt các mã phê duyệt không bí mật và đổi `provider_permitted` thành `true` sau khi admin đã có quyền dùng provider và quyền gửi fixture synthetic, source, checkpoint và kết quả. Giữ nguyên `media_hosts: []` để dùng chế độ C07. [CLI và xác thực Kaggle](https://github.com/Kaggle/kaggle-cli/blob/main/docs/README.md).

```powershell
$env:PYTHONPATH = "src"
$admin = "C:/private/c07-admin.json"
$job = "runtime/jobs/c07-synthetic-01"
python -X utf8 -m verification.c07.smoke --admin $admin prepare $job
python -X utf8 -m verification.c07.smoke --admin $admin status $job
```

## Lượt 1 · Hai dòng

Sau khi có quyền, chạy các lệnh sau. Lặp `poll` mỗi 30–60 giây, rồi gọi `fetch` khi thấy `OUTPUT_READY`.

```powershell
kaggle --version
python -X utf8 -m verification.c07.smoke --admin $admin submit $job
python -X utf8 -m verification.c07.smoke --admin $admin poll $job
python -X utf8 -m verification.c07.smoke --admin $admin fetch $job
```

Điều kiện qua lượt 1 gồm `PARTIAL`, `processed=2`, `pending=4`, `devices=[0]`. Giữ `result-a1.zip` trong thư mục job. Nếu push trả kết quả mơ hồ hoặc poll trả `UNKNOWN`, kiểm tra ref đã lưu và tiếp tục poll ref đó trước khi cân nhắc gửi lại. [Lệnh kernel Kaggle](https://github.com/Kaggle/kaggle-cli/blob/main/docs/kernels.md).

## Lượt 2 · Bốn dòng còn lại

Giữ cùng repo commit, config và thư mục job. `resume` lấy đúng SQLite từ ZIP đã kiểm tra để nối lượt hai. Lặp `poll` rồi gọi `fetch` khi thấy `OUTPUT_READY`.

```powershell
python -X utf8 -m verification.c07.smoke --admin $admin resume $job
python -X utf8 -m verification.c07.smoke --admin $admin poll $job
python -X utf8 -m verification.c07.smoke --admin $admin fetch $job
python -X utf8 -m verification.c07.smoke --admin $admin verify $job
```

`verify` chạy local, yêu cầu `COMPLETED` với đủ 6 dòng. Lệnh đối chiếu ID SQLite, SHA-256 cha, hai bản ghi đã commit và các index 0–5. Năm dòng có ảnh phải suy luận thành công, dòng thumbnail phải dùng nguồn thumbnail và dòng thiếu ảnh phải failed kỹ thuật. Lệnh đọc lại cả `Personalized.csv`, `Fixed.csv`, `Failed.csv`, `Combined.csv`, `Combined.xlsx` để kiểm tra nhãn, trường nguồn và dữ liệu từng dòng. Kết quả phải bảo toàn sáu dòng. Số PER/FIX lấy từ suy luận thực tế.

Giao cho PO `verification.json`, hai ZIP kết quả và thư mục `exports`. Báo cáo ghi runtime, pin model, hash fixture, hash bundle, hash checkpoint và hash của năm file export. Nếu job báo `FAILED` hoặc verify từ chối, giữ ZIP và kiểm tra `summary.json` cùng `rows.json` trong ZIP trước khi tạo job mới. Hai lượt là ngân sách của một phép thử C07.

## Phạm vi bằng chứng

Một lượt GPU đạt xác minh inference V2 qua worker C05, private script qua CLI, nhận artifact, resume SQLite và export. Host ảnh được thay bằng fixture cố định trong worker C07. Nghiệm thu tải HTTPS thật theo allowlist và thao tác UI đến remote vẫn cần một lượt riêng với media được cấp quyền. Sáu dòng synthetic dùng để kiểm tra vòng đời. Kế hoạch đo chất lượng nằm ở [kế hoạch 600 dòng và holdout](../../docs/engineering/C07_QUALITY_PLAN.md).
