# Nghiệm thu tích hợp RC.6 · Bản vá đóng gói RC.7

**02/12/2026. RC.6 gốc bị chặn cho Thiết lập AI. RC.7 là bản thay thế để tiếp tục nghiệm thu nội bộ.** Cả hai bản được lưu độc lập. RC.7 chỉ sửa lỗi cản trở nghiệm thu. PO đang kiểm thử live theo phiên riêng. Biên bản này dùng bằng chứng Codex kiểm chứng cục bộ.

## Nguồn và kết quả kiểm toán

Nhánh `qa/final-rc6` trong worktree Codex nhận đúng `e090e0f67f8ee8a5f3c74870d7bf6afaa786f1f8` qua Git cục bộ. `ffcdda9` là tổ tiên. Bản vá và build source sạch `0c4387d3af295d6051fecf8167fae8320836c9c2`. Giữ cả chín fixture riêng. Không sửa worktree Anti hoặc `main`.

| Mục | Bằng chứng và kết quả |
|---|---|
| Hạ tầng deploy từ executable | RC.6 trỏ `torchvision==2.26.0+cu130` trong cả lệnh pip và constraints. Hai pin này cũng xuất hiện trong Portable gốc. Khôi phục `0.26.0+cu130`, đúng bản đã nghiệm thu trên Modal. Test sinh Dockerfile bằng SDK 1.6.4 xác nhận lệnh một dòng, wheel Linux x64 và source path tách biệt với mã Windows. [Chỉ mục wheel CUDA 13.0 của PyTorch](https://download.pytorch.org/whl/cu130/torchvision/). |
| Phạm vi và hạn | RC.6 kiểm chuỗi phê duyệt và allowlist khi Setup nhưng chưa kiểm hạn ở nhánh deploy/bootstrap. Bản vá từ chối `APPROVAL_EXPIRED` ngay tại Setup và trước thao tác thay đổi của hai runner. Test dùng scope giả làm chứng cứ offline. Chuỗi vượt kiểm tra định dạng vẫn cần đối chiếu phê duyệt thật của IT. |
| Onboarding và phân tách | TokenFlow giao tiếp với SDK, hoặc nhập token qua cửa sổ native. Browser chỉ nhận meta/URL đăng nhập và trạng thái đã lọc. Hồ sơ liên kết mặc định chưa được phép AI. Mỗi thao tác dùng client mở từ token tường minh, xác minh workspace từ server. Resume yêu cầu binding gốc. Kiểm kê hạ tầng/cache khác xác minh scope server. Các ca OAuth/native, thiếu credential, sai workspace, scope và hồ sơ cũ được kiểm offline hoặc bằng mock theo bộ test. |
| Setup, preflight và lifecycle | `--self-check` chạy trong cả executable đã cài và Portable. Đã đọc được builder SDK, mount nguồn, import TokenFlow và app entry. Kiểm thử Windows cục bộ xác minh refusal thư mục thiếu ownership, cài Unicode, chặn trong lúc app mở, gỡ/cài lại cùng thư mục, dọn registry/shortcut và giữ lịch sử Demo. Deploy thật, Secret, preflight T4, token xác thực thật và billing ở workspace đích chờ bằng chứng PO/IT. |
| Phân loại và export | 21 nguồn worker C05 và `modal_worker.py` khớp baseline `f339d88`. Không đổi model, pipeline, rule, HTTPS guard hoặc cấu trúc kết quả. Năm tệp export, 14 cột cũ và 16 cột khi có metadata nguồn. Chỉ PER/FIX là lớp. FAILED là lỗi kỹ thuật, ô phân loại trống. |

## Hồi quy

| Lệnh / phạm vi | Thu thập / đạt / lỗi / bỏ qua |
|---|---|
| `python -X utf8 -m pytest -q tests -ra --tb=short` RC.6 gốc, đủ chín fixture riêng | **324 / 324 / 0 / 0**, 73,58 giây |
| Cùng lệnh sau bản vá, gồm các ca legacy | **325 / 325 / 0 / 0**, 64,03 giây |
| `node --test tests/ui/*.cjs` RC.6 và sau bản vá | **11 / 11 / 0 / 0** mỗi lượt |
| Installer/Portable RC.6 và RC.7, máy phát triển | **R04 12/12, R05 6/6** mỗi bản. Mỗi installer giải nén chính xác 1.122 tệp khớp SHA-256 từng tệp trong Portable tương ứng. |

Checkout có `core.autocrlf=true`, `.gitattributes` áp dụng `text eol=lf` và cả notebook G1b/C06 đều `i/lf w/lf`. Hồi quy chạy đầy đủ các assertion so khớp notebook. Không sửa notebook hay nới điều kiện so byte.

## CSV nguồn, chỉ đối chiếu cục bộ

`merged_designs_02-11-26.csv` khớp manifest gốc. Dung lượng 1.361.771 byte, nhỏ hơn ngưỡng upload cục bộ 15 MiB. CSV `;` đủ **4.409** dòng và đúng sáu trường `provider`, `title`, `product_type`, `size`, `thumbnail`, `designs`. Import toàn tệp khớp loader cổ điển, chọn 2–4 giữ đúng ba dòng nguồn. Đếm theo tập URL đã tách và khử trùng trong từng dòng, tính cả Design và Thumbnail, có 7.935 tham chiếu HTTPS, 207 HTTP và 4 mục khác. Đây là kiểm hình thức, chưa xác minh quyền trên bất kỳ host nào. Bộ guard thử ngoại tuyến từ chối HTTP và HTTPS ngoài allowlist. Start AI sẽ từ chối snapshot chứa URL trái guard, thay vì tự nâng lên HTTPS. Với URL đã được phép nhưng xử lý media thất bại, kết quả FAILED có nhãn trống. Root CSV không được truyền đi hoặc đóng gói.

## Các artifact

Status Authenticode `NotSigned`. Checksum xác nhận nguồn và toàn vẹn; IT phụ trách phê duyệt phân phối. RC.6 gốc được giữ trong `runtime/r06-signoff/distribution/`. Bản vá nằm trong `runtime/r04-dist/0.4.0-rc.7/` và gói bàn giao. Kiểm cấu trúc ZIP/AMD64, nội dung builder/worker và danh mục tệp không phát hiện credential, dữ liệu, workbook, checkpoint, log hay trọng số.

| Artifact | Byte | SHA-256 |
|---|---:|---|
| RC.6 Setup.exe | 23.316.272 | `40fb2b114dba79c1907596a184e740778b0bac97531cb84856145b384005812c` |
| RC.6 Portable.zip | 30.291.516 | `6fa76af7162e7eb8cba5b790d76eaa4e9feaa0817912e5929fa76c0d6ee84e7f` |
| RC.6 SHA256.json | 1.104 | `37c2bef697af9f16f569e9cea854154a01c0f9b27444c0c659dc971617edcf99` |
| RC.7 Setup.exe | 23.336.830 | `4da19b6c8c711209e2c02f066fb19ee8cd2da700df3906687ca1cb29e2f53386` |
| RC.7 Portable.zip | 30.868.406 | `5e037b079d78e9a33cceee37c9e0df0c8af7d9a598680f1aa53abd4351c09c4b` |
| RC.7 SHA256.json | 770 | `9a119a1ad8504dc8b749c488fa825b13f16371d9a9c60c6d9e0b7066477bf42f` |

## Chất lượng, ranh giới nghiệm thu

- V2 Baseline giữ nguyên. Trên mẫu C08 600 dòng có nhãn PO, V2 đạt accuracy conditional có trọng số **84,58%**, accuracy all-cohort có trọng số **78,34%**, coverage raw **94,00%**. Trên H03 200 dòng, V2 đạt weighted conditional accuracy/precision/recall/F1 **90,52/97,19/65,91/78,55%**. H03 dùng 167 nhãn tham chiếu do AI sinh chưa được người duyệt, 33 nhãn thiếu, coverage raw/weighted **83,00/76,96%**. Hai tập khác nhau về mẫu, nhãn và điều kiện media. [Báo cáo đóng nghiên cứu](R01_RESEARCH_CLOSEOUT.md).
- Kiểm mọi PER, FIX và FAILED trong pilot. Mục tiêu recall, F1 và coverage H03 chưa đạt. Điểm tự ước lượng của model không đo độ chính xác. G6 và G7 thuộc bên tiếp nhận.
- PO đang kiểm live trên bản RC.6 gốc. Chưa ghi PASS cho liên kết tài khoản thật, deploy lần đầu từ binary, preflight hay luồng AI trên bản vá. Ghi riêng artifact hash/phiên bản ở từng kết quả PO. Workspace/billing công ty chỉ được xác nhận bằng bằng chứng bên tiếp nhận. Không thực hiện deploy, gọi GPU, gửi dữ liệu, đổi Secret hay billing trong đợt này.
