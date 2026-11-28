# R03 · Nghiệm thu vận hành production

Nhánh `feature/r03-operational-acceptance`, base `5c3569be346255526e7d1ade84fddab635b1c642`. Giữ V2 Baseline `v2-po-direction-1`, model revisions hiện hành và `CUDA:0`. A/B/C/B2 chỉ dùng cho nghiên cứu đã đóng. Production có hai nhãn PER/FIX. Dòng `failed` có classification rỗng.

| Cổng | Trạng thái R03 | Điều kiện chốt |
|---|---|---|
| G5 `production_https_media` và `ui_to_remote` | **NOT TESTED** trên đường production thật | PO/admin thực hiện một job dưới đây, hai lượt, lưu bằng chứng HTTPS, UI, checkpoint và export. C07 GPU synthetic là bằng chứng vòng đời với media đóng gói. |
| G6 pilot giới hạn | **BLOCKED · Chờ PO ký** | PO xem bằng chứng và quyết định chấp nhận ngoại lệ theo dự thảo cuối tài liệu. |
| G7 | **Chờ R04** | Đóng gói, cài đặt máy đích, rollback và ký phát hành thuộc R04. |

## 1. Chuẩn bị một bộ tám dòng

Admin xác nhận quyền Kaggle và quyền gửi sáu trường input, URL, checkpoint, output, cũng như quyền truy cập hai ảnh production qua HTTPS. Người quản trị HTTPS chuẩn bị các đường dẫn riêng với response ổn định và log có thể đối chiếu theo thời điểm. Giữ cả hai host của redirect hợp lệ trong allowlist. Host đích của redirect bị chặn phải nằm ngoài allowlist và nên là host kiểm soát được để xác nhận không có request đến đích. Không dùng token trong lệnh, hình chụp hoặc biên bản đưa lên Git. Kiểm tra 403/404 qua cấu hình và log của host kiểm thử, tránh đọc lại nguồn đã từ chối.

| Index | `designs` | `thumbnail` | Bằng chứng cần thu |
|---:|---|---|---|
| 0 | Ảnh production được cấp quyền, nội dung cá nhân hóa rõ | Trống | HTTPS 200 và `completed/design`, kỳ vọng PER nếu khả thi. |
| 1 | Ảnh production được cấp quyền, đồ họa thương mại rõ | Trống | HTTPS 200 và `completed/design`, kỳ vọng FIX nếu khả thi. |
| 2 | Hai URL ảnh trên, nối bằng `\|` | Trống | Cả hai request 200, một kết quả duy nhất cho dòng. |
| 3 | Trống | Một trong hai URL ảnh | `completed/thumbnail`. |
| 4 | URL thử trả 302 đến ảnh HTTPS trên host được duyệt | Trống | Log 302 và 200 ở đích, `completed/design`. |
| 5 | URL thử trả 302 đến host HTTPS ngoài allowlist | Trống | Log 302 ở nguồn, không có request của worker ở đích, kết quả `failed`. |
| 6 | URL thử trả 403 | Trống | Log 403, kết quả `failed`. |
| 7 | URL thử trả 404 | Trống | Log 404, kết quả `failed`. |

C05 từ chối URL đầu vào ngoài allowlist trước submit. Dòng 5 vì vậy dùng **URL đầu vào được duyệt** rồi redirect khi worker tải. Artifact chỉ công bố mã chuẩn hóa `MEDIA_ERROR` và `NO_DECODABLE_MEDIA` cho ba ca hỏng, đối chiếu log host để phân biệt nguyên nhân. Nếu có thể, dùng đường dẫn hoặc mốc thời gian riêng cho các lượt thử để tách log. Kiểm thử này đánh giá tích hợp và bảo toàn dòng. Ghi nhận nhãn thực tế, không sửa policy hoặc lặp chạy để ép tỷ lệ.

Chạy PowerShell tại root repo trên máy Windows. Tạo hai tệp JSON riêng ngoài Git. `media.json` là object đúng sáu key `per`, `fix`, `redirect_ok`, `redirect_denied`, `forbidden`, `missing`, mỗi giá trị là URL đầu vào thật đã được duyệt. `admin.json` dùng schema sau, điền giá trị thực trước khi chạy. Credential Kaggle quản lý ngoài repo theo cấu hình CLI đã được admin cấp. Cần Kaggle T4, private script, Internet để lấy dependency/model đã pin và media trong phạm vi đã duyệt. H03 approval chỉ bao phủ H03.

```json
{
  "kaggle_owner": "",
  "written_approval": "",
  "provider_permitted": false,
  "data_approval": "",
  "media_hosts": [],
  "qwen_devices": [0],
  "max_seconds": 1800,
  "poll_interval_seconds": 30,
  "auto_resume": false
}
```

```powershell
Set-Location 'C:/Users/Admin/Product-Classifier-V2-Codex'
$env:PYTHONPATH = "$PWD/src"
$r03 = 'C:/private/r03'
$admin = "$r03/admin.json"
$uiWork = "$r03/ui"
kaggle --version
if ($LASTEXITCODE) { throw 'Kaggle CLI unavailable' }
@'
import csv, json, sys
from pathlib import Path
from openpyxl import Workbook
from product_classifier.config import SOURCE_FIELDS
from product_classifier.production_media import approved_target
from product_classifier.ui_backend import AdminRemoteConfig

root = Path(sys.argv[1])
settings = AdminRemoteConfig.load(root / "admin.json")
config = settings.to_production_config()
if config is None or config.qwen_devices != (0,) or settings.auto_resume:
    raise SystemExit("Require approved C05 admin, CUDA:0 and auto_resume=false")
media = json.loads((root / "media.json").read_text(encoding="utf-8-sig"))
keys = {"per", "fix", "redirect_ok", "redirect_denied", "forbidden", "missing"}
if media.keys() != keys or len(set(media.values())) != len(keys):
    raise SystemExit("Require six distinct approved input URLs")
for url in media.values():
    if "|" in url:
        raise SystemExit("Single HTTPS URL per media key")
    approved_target(url, config.media_hosts)
cases = [
    ("Ảnh cá nhân", media["per"], ""),
    ("Đồ họa thương mại", media["fix"], ""),
    ("Nhiều artwork", f'{media["per"]}|{media["fix"]}', ""),
    ("Thumbnail fallback", "", media["fix"]),
    ("Redirect hợp lệ", media["redirect_ok"], ""),
    ("Redirect bị chặn", media["redirect_denied"], ""),
    ("Kiểm tra 403", media["forbidden"], ""),
    ("Kiểm tra 404", media["missing"], ""),
]
rows = [dict(provider="R03", title=title, product_type="smoke", size="standard",
             thumbnail=thumbnail, designs=designs) for title, designs, thumbnail in cases]
with (root / "smoke.csv").open("x", encoding="utf-8-sig", newline="") as stream:
    writer = csv.DictWriter(stream, fieldnames=SOURCE_FIELDS, delimiter=";")
    writer.writeheader()
    writer.writerows(rows)
book = Workbook()
book.active.append(list(SOURCE_FIELDS))
for row in rows:
    book.active.append([row[field] for field in SOURCE_FIELDS])
book.save(root / "smoke.xlsx")
book.close()
'@ | python -X utf8 - $r03
if ($LASTEXITCODE) { throw 'Fixture preparation failed' }
Get-FileHash "$r03/smoke.csv","$r03/smoke.xlsx"
python -X utf8 -m product_classifier.local_ui --host 127.0.0.1 --port 8501 --work-dir $uiWork --admin-config $admin
```

## 2. Thực hiện một job từ UI

1. Mở `http://127.0.0.1:8501`. Nhập `smoke.xlsx`, xác nhận tám dòng và nút AI thật sẵn sàng. Nhập lại `smoke.csv`, xác nhận vẫn tám dòng. Chỉ khởi chạy với CSV.
2. Để buộc partial xác định, mở DevTools Console của tab localhost và đặt đoạn dưới **trước** khi bấm **Phân loại bằng AI thật** đúng một lần. Đoạn này chỉ bổ sung ngân sách hai dòng cho request Start tiếp theo do chính nút UI phát. Nó tự gỡ sau request đó. Không thêm thanh điều khiển vào sản phẩm và không dùng timeout để đoán số dòng.

```javascript
(() => {
  const originalFetch = window.fetch;
  window.fetch = function (url, options) {
    if (url === "/api/engine/start" && options?.method === "POST") {
      window.fetch = originalFetch;
      const body = { ...JSON.parse(options.body), max_rows: 2, auto_resume: false };
      return originalFetch.call(window, url, { ...options, body: JSON.stringify(body) });
    }
    return originalFetch.apply(window, arguments);
  };
})();
```

3. Kiểm tra POST Start duy nhất trong DevTools Network, ghi job ID và `remote_ref` lượt 1 trong phần quản trị. Theo dõi trạng thái từ xa và chỉ ghi số dòng UI đã xác minh. Đợi UI **Tạm dừng** (`INTERRUPTED`), backend `PARTIAL`, 2/8 processed, còn 6. Nếu `UNKNOWN`, dùng **Theo dõi** phiên đã lưu và xác minh ref đã ghi. Không bấm Start lại.
4. Từ cửa sổ PowerShell khác, lưu trạng thái lượt 1 trước khi đóng server. Ghi riêng mốc thời gian theo dõi job. Giữ `result-a1.zip` tại chỗ.

```powershell
$r03 = 'C:/private/r03'
$jobId = Read-Host 'Ma phien C05 hien thi trong UI'
if ($jobId -notmatch '^[a-zA-Z0-9_-]+$') { throw 'Invalid job ID' }
$job = "$r03/ui/c05_jobs/$jobId"
Copy-Item -LiteralPath "$job/job.json" -Destination "$r03/attempt-1.json"
Get-FileHash "$job/result-a1.zip"
```

5. Dừng server bằng Ctrl+C, đóng tab, rồi chạy lại cùng lệnh khởi động và cùng `--work-dir` / `--admin-config`. Trong danh sách phiên đã lưu, xác minh đúng ID và 2/8. Bấm **Tiếp tục** đúng một lần. Đợi `COMPLETED` 8/8 và ghi ref lượt 2. Đối chiếu lịch sử private kernel với đúng hai ref và đúng một version gửi mỗi lượt. Không tạo job khác để cứu lượt đang chạy.
6. Tải năm tệp qua UI vào một thư mục trống `C:/private/r03/downloads`. Chạy kiểm tra bên dưới trước khi mở và lưu chỉnh sửa bằng Excel. Mở `Combined.xlsx` và các CSV trong Excel Windows. Xác nhận đọc đúng UTF-8, dấu `;`, đủ cột, lỗi có nhãn rỗng và không có cảnh báo sửa workbook.

## 3. Đối chiếu checkpoint và năm bản tải

Script dùng kiểm tra artifact C05 và hàm đọc lại export C07. Giữ runbook và dữ liệu nghiệm thu trong thư mục private. Không in URL, credential hay nội dung media.

```powershell
$r03 = 'C:/private/r03'
$env:PYTHONPATH = "$PWD/src"
@'
import json, sys
from pathlib import Path
from product_classifier.io import prepare_export_rows, read_products
from product_classifier.production_artifacts import read_artifact
from product_classifier.remote_artifacts import sha256
from verification.c07.smoke import check_exports

root = Path(sys.argv[1])
job = Path(sys.argv[2])
first = json.loads((root / "attempt-1.json").read_bytes())
last = json.loads((job / "job.json").read_bytes())
assert first["state"] == "PARTIAL" and last["state"] == "COMPLETED"
assert first["attempt"] == 1 and last["attempt"] == 2
assert first["remote_ref"] != last["remote_ref"]
for key in ("job_id", "input_sha256", "bundle_sha256", "media_hosts", "scope", "qwen_devices"):
    assert first[key] == last[key], key
assert last["scope"] == "classification_v2" and last["qwen_devices"] == [0]
frozen = (job / "input.json").read_bytes()
assert sha256(frozen) == last["input_sha256"]
assert sha256((job / "bundle.json").read_bytes()) == last["bundle_sha256"]
sources = json.loads(frozen)["rows"]
assert sources == read_products(root / "smoke.csv").rows == read_products(root / "smoke.xlsx").rows
a1, a2 = job / "result-a1.zip", job / "result-a2.zip"
partial, _, prior = read_artifact(a1, first, sources)
final, _, rows = read_artifact(a2, last, sources)
assert (partial["outcome"], partial["processed"], partial["pending"]) == ("PARTIAL", 2, 6)
assert (final["outcome"], final["processed"], final["pending"]) == ("COMPLETED", 8, 0)
assert partial["devices"] == final["devices"] == [0]
assert partial["runtime"] == final["runtime"]
assert partial["engine_job_id"] == final["engine_job_id"]
assert last["resume_from"]["archive_sha256"] == sha256(a1.read_bytes())
assert last["resume_from"]["attempt"] == 1
assert final["parent_checkpoint_sha256"] == partial["checkpoint_sha256"]
assert [row["row_index"] for row in rows] == list(range(8))
assert all(rows[row["row_index"]] == row for row in prior)
for index in (0, 1, 2, 3, 4):
    expected_source = "thumbnail" if index == 3 else "design"
    assert rows[index]["status"] == "completed" and rows[index]["source_used"] == expected_source, index
    assert not rows[index]["errors"], index
for row in rows[5:]:
    assert row["status"] == "failed" and row["classification"] is None
    assert {"MEDIA_ERROR", "NO_DECODABLE_MEDIA"} <= set(row["errors"]), row["row_index"]
names = {"personalized_csv": "Personalized.csv", "fixed_csv": "Fixed.csv",
         "failed_csv": "Failed.csv", "combined_csv": "Combined.csv", "combined_xlsx": "Combined.xlsx"}
exports = check_exports({k: root / "downloads" / name for k, name in names.items()},
                        prepare_export_rows(sources, rows))
print(json.dumps({"input_sha256": last["input_sha256"], "bundle_sha256": last["bundle_sha256"],
                  "a1_checkpoint": partial["checkpoint_sha256"], "a2_checkpoint": final["checkpoint_sha256"],
                  "counts": final["counts"], "exports": exports}, indent=2))
'@ | python -X utf8 - $r03 $job
if ($LASTEXITCODE) { throw 'Artifact or export verification failed' }
```

Để chốt G5, nối kết quả script với log HTTPS, hai biên nhận remote, bằng chứng khôi phục UI và xác nhận mở Excel. Ghi số request 403/404 và xác nhận worker không truy cập đích redirect bị chặn. Nếu chỉ quan sát được một nhãn kinh doanh, ghi rõ nhánh xuất còn lại chưa có dòng thật và kiểm tra tệp rỗng đúng schema. Kiểm thêm thông báo tiếng Việt khi cấu hình thiếu bằng một work dir riêng và cấu hình rỗng, giữ backend thật tắt. Diagnostics quản trị vẫn giữ lỗi kỹ thuật. Một sai lệch hash, index, số lượt hoặc host mục tiêu làm bộ nghiệm thu trượt.

## 4. Dự thảo G6 dành cho PO

**Trạng thái chờ quyết định.** Báo cáo H03 dùng tham chiếu AI chưa được người rà soát, 75 PER, 92 FIX, 33 thiếu nhãn, không có người gán nhãn độc lập. V2 conditional weighted accuracy **90,517401%**, precision **97,189084%**, recall **65,908549%**, F1 **78,549166%**. Submitted coverage **83,00% raw**, **76,96% weighted** trên 200 dòng. Recall, F1 và coverage dưới mục tiêu 80%, 84% và 88,05%. Nhóm leakage gồm 149 qua sàng lọc theo media quan sát được, 48 chưa đủ media để xác minh, 3 trùng tập phát triển. Kết quả nhóm 149 mang tính mô tả. [Căn cứ R01](R01_RESEARCH_CLOSEOUT.md).

Đề xuất chỉ dùng trong pilot nội bộ có giám sát sau G5 và G7. Người được phân công rà cả PER/FIX trước hành động nghiệp vụ, ưu tiên kết quả có cờ review và đối chiếu media khi có nghi vấn. Tách `Failed.csv` để xử lý thủ công hoặc xử lý lại có chủ đích sau khi nguyên nhân đã được giải quyết và media còn được phép. Giữ nhãn failed rỗng. Dừng pilot khi mất quyền dữ liệu/provider, có nghi vấn lộ dữ liệu, mất/trùng dòng, lỗi checkpoint hoặc lỗi phân loại lặp lại vượt khả năng rà soát. Khôi phục quy trình thủ công đã duyệt, giữ các job và export đã xác minh để điều tra. PO điền phạm vi, đầu mối, hạn pilot, quyết định chấp nhận/từ chối ngoại lệ và ngày ký. R03 không ký thay PO.

## 5. Hồi quy offline và yêu cầu fixture

| Lệnh hoặc phép kiểm | Đạt / lỗi assertion / errors / bỏ qua |
|---|---:|
| `python -X utf8 -m pytest -q tests -ra --tb=short` với fixture private hiện có và localhost cho UI | **241 / 0 / 0 / 0**, 70,66 s |
| `python -X utf8 -m pytest -q tests/parity/test_performance_qa.py::test_notebook_is_reproducible_and_standalone tests/parity/test_production_backend.py tests/io -ra --tb=short` | **16 / 0 / 0 / 0**, 8,39 s |
| Export Git index sang thư mục mới bằng `git -c core.autocrlf=true checkout-index --all --prefix=...`, chạy riêng `test_notebook_is_reproducible_and_standalone` | **1 / 0 / 0 / 0**, 2,40 s |

Hai đoạn Python trong runbook đã chạy offline với fixture media và Kaggle CLI giả lập. Kiểm tra bảo toàn 2/8 → 8/8, hash checkpoint cha, hai lần submit giả lập và năm tệp. Đây là xác minh thủ tục. Bằng chứng HTTPS, UI-to-remote và Excel trên máy đích vẫn chờ chạy thật.

`.gitattributes` chỉ ép LF cho notebook sinh trong `verification/`. Không có byte notebook được sửa. Manifest C07 có thuộc tính bảo toàn byte riêng từ trước. UI ưu tiên `user_message_vi` trên Start, Resume và lỗi cuối lượt Start, giữ lỗi gốc ở diagnostics. Hồi quy cấu hình xác minh C05 trực tiếp từ chối trường candidate, đường cấu hình UI không truyền trường đó vào job, và engine config production chọn baseline với cả bốn giá trị A/B/C/B2 thử chèn.

- `tests/audit/test_c01.py` cần chín tệp ở `legacy/private/` đúng SHA-256 trong [manifest nguồn](../../evidence/SOURCE_MANIFEST.json).
- Các ca parity dùng oracle notebook riêng nằm trong `test_adapters.py`, `test_checkpoint_engine.py`, `test_classification.py`, `test_dataset_media.py`, `test_kaggle_kit.py` và `test_remote_backend.py`. Đặt hai notebook nguyên bản theo `SOURCES` trong [oracle](../../tests/parity/oracle.py). Một số test trong các tệp này dùng fixture public và vẫn chạy được.
- Checkout thiếu quyền đọc nguồn riêng có thể báo `FAILED` hoặc `ERROR` do thiếu file. Ghi nguyên kết quả pytest, đánh dấu ca phụ thuộc nguồn riêng **NOT TESTED** và kiểm tra riêng mọi lỗi khác như CRLF hoặc localhost. R03 không thêm skip, không nới assertion. Dùng `pytest tests` để tránh thu bản QA lưu ngoài Git dưới `runtime/`.
