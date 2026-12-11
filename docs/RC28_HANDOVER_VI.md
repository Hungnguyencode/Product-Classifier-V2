# RC.28 — Bàn giao (11/12/2026)

- **Nhánh:** `claude/rc28-desktop-ux` (đã push; `main` fast-forward tới nhánh này). Tag `v0.4.0-rc.28` trỏ commit build `f613215` (mục 00.10).
- **Bộ cài hiện hành:** Desktop mới, build từ `f613215` trên nhánh `claude/rc28-desktop-ux` (mục 00.5; Setup `ccdf8c04…`). **Người thử phải dùng bản này** (`docs/HUONG_DAN_NGUOI_THU_RC28_DESKTOP_VI.md`). Bản `20928da` đã đổi tên thành `…-stale-20928da`, bản `670d6c4` thành `…-stale-670d6c4`.
- **Production:** **v23** (worker `bc677a2a…`, nguồn ảnh HTTPS công khai). PO tự bấm Cập nhật AI lúc 19:02 (+07) ngày 11/12/2026; kết quả ở mục 00.9.
  - Rollback về v22: xem mục 00.7. Trước đó production là v22 (`712edee4…`, từ 12:35); rollback v22 → v21 ở mục 0.5.

## 00. Desktop mới: kết nối lúc mở app, nguồn ảnh HTTPS công khai (11/12/2026; production v23 từ 19:02)

- **Nhánh:** `claude/rc28-desktop-ux` (tạo từ `66c1abc`; đã push, xem mục 00.10).
- **Commit:**
  - `d7bc666`: kết nối đã lưu dùng được ngay khi mở app, xác minh ở nền.
  - `8b1ce25`: sửa script đo thời gian.
  - `7accc72`: chế độ nguồn ảnh HTTPS công khai; bỏ hộp xác nhận nguồn ảnh.
  - `85247d9`: không gửi phạm vi công khai tới worker cũ.
  - `f613215`: hướng dẫn người thử.
  - Commit tài liệu này.
- **Production:** **v23** (`bc677a2a…`) từ 19:02 (+07) 11/12/2026. PO cài Desktop mới rồi tự bấm Cập nhật AI; không ai khác deploy.
- **Không đổi:** Policy C, 4 model, prompt và logic PER/FIX.

### 00.1 Mục 1: kết nối khi mở app (chỉ Desktop)

Thay đổi:
- Khi mở app, nếu có kết nối đã lưu thì header hiện "Đang kết nối lại…", không hiện "Demo". Trong lúc đó Kết nối / Kiểm tra / Ngắt bị khóa.
- Kết nối đã lưu, còn hợp lệ và **đã được xác minh trước đó** thì dùng được ngay. App tiếp tục xác minh ở nền.

Một kết nối chỉ được coi là "đã xác minh trước đó" khi khớp tất cả các điều kiện sau:
- có bản ghi `verified` trong `last-profile`;
- digest hồ sơ khớp;
- có file credentials;
- phê duyệt còn hạn;
- worker nằm trong danh sách được chấp nhận;
- binding (workspace/app/env) khớp;
- không có job đang chạy.

Khi xác minh ở nền:
- Thất bại: trạng thái chuyển sang chưa kết nối, ghi lý do và hiện thông báo.
- Bấm Chạy trước khi xác minh xong: lệnh gửi chờ kết quả xác minh. Mọi kiểm tra trước khi gửi giữ nguyên.

Số đo mở app → dùng được (`scripts/rc28_measure_startup.py`, `<thư mục nghiên cứu riêng>\startup\startup_timing.jsonl`):

| Bản | Lần 1 | Lần 2 | Lần 3 | Trung vị |
|---|---|---|---|---|
| Trước (`20928da`, bản đang cài) | 17.79 s | 15.00 s | 15.46 s | **15.46 s** (UI hiện sau 1.62 s) |
| Sau (bản mới `f613215`, đã cài, worker **v22**) | 28.74 s | 21.26 s | 20.00 s | **21.26 s** (UI hiện sau 1.15 s) |
| Sau (bản mới, worker **v23**) | chưa đo | | | |

- Đo 11/12/2026 trên máy PO (n=3 mỗi bản, chỉ kiểm phạm vi trên CPU, không GPU, không gửi dữ liệu). Nhãn `after-f613215` trong `startup_timing.jsonl`.
- **Với v22, bản mới chậm hơn khoảng 6 s và chưa có chế độ "dùng được ngay":**
  - v22 là worker cũ với bản mới, nên `change_connection` không ghi bản ghi `verified`. Mỗi lần mở app phải xác minh đầy đủ.
  - Kết nối thử v23 trước rồi mới nhận v22: 3 probe thay vì 1.
- **Với v23:** dự kiến 1 probe. Bản ghi `verified` được ghi ở lần kết nối đầy đủ đầu tiên sau khi mở app, nên chế độ "dùng được ngay" bắt đầu từ lần mở sau đó.
  - Sau Cập nhật AI (19:02), `last-profile.json` đã có `worker_sha256` `bc677a2a…` nhưng chưa có `verified`, vì Cập nhật AI không đi qua `change_connection`.
  - Chưa đo; cần PO cho phép mở app thêm 3 lần.

### 00.2 Mục 2: nguồn ảnh (phương án A, PO chọn 11/12/2026)

**Allowlist cũ nằm ở đâu (trả lời 2d):**
- Danh sách tên miền là trường `media_hosts` trong phạm vi (`ProductionConfig`).
- Trên Modal: Secret `<app>-scope`, biến `C05_MODAL_ADMIN_JSON`. Container đọc biến này khi khởi động.
- Mã băm `scope_sha` của phạm vi được gắn vào kết nối và vào từng job.
- Bản sao cục bộ: `config\modal-profiles.json`, cùng các bản ghi kiểm toán trong `config\modal-scope-audit\`.
- Dict `<app>-attempts` chỉ là sổ attempt, không chứa allowlist.
- Desktop cũ báo `MEDIA_SCOPE_REQUIRED` khi tệp có tên miền mới, rồi mở hộp xác nhận và chạy Thiết lập AI.

**Chế độ mới:**
- `media_hosts` = đúng một tên `policy.public-https.internal`. Tên này nằm trong phạm vi, nên mã băm phạm vi cho biết rõ worker chạy ở chế độ nào.
- Worker tải ảnh từ mọi tên miền công khai, **chỉ https/443**.

Mọi yêu cầu, kể cả từng bước chuyển hướng, đều được kiểm lại:
- scheme, cổng, userinfo, fragment;
- mọi địa chỉ phân giải ra phải là địa chỉ công khai. Bị chặn: localhost, mạng riêng, loopback, link-local, metadata, multicast;
- kết nối đi tới đúng địa chỉ đã kiểm, nên không bị DNS rebinding.

Mỗi URL tối đa 4 yêu cầu (tức tối đa 3 lần chuyển hướng), giống v22.

**URL http:**
- Không mở http/80.
- Như v22, khi Recovery thì đường dẫn `http://` được thử lại qua `https://` cổng 443. Trước đây chỉ áp dụng cho tên miền đã duyệt; nay áp dụng cho mọi tên miền công khai.

**Số URL http trong 3 tệp đầu vào** (designs + thumbnail):

| Tệp | URL http | Ghi chú |
|---|---|---|
| bộ dữ liệu A | 97 (97 dòng, 1.3%, 7 tên miền, tất cả trong designs) | Thêm 8 mục không có scheme |
| bộ dữ liệu B | 0 | |
| bộ dữ liệu C | 0 | |

- Ở RC.27, 97 dòng này của bộ dữ liệu A ra 68 FIX, 3 PER và 26 FAILED, nhờ cơ chế http→https nói trên.

**Dòng bị chặn:**
- Ra FAILED như cũ (`MEDIA_ERROR`, `NO_DECODABLE_MEDIA`), có thêm lý do:
  - `MEDIA_ADDRESS_BLOCKED`;
  - `MEDIA_URL_BLOCKED`;
  - `MEDIA_HOST_NOT_APPROVED`: chỉ khi phạm vi vẫn là danh sách.
- Chỉ dòng FAILED không còn ảnh nào giải mã được mới có thêm lý do. Nhãn, độ tin cậy và các dòng khác không đổi.
- Checkpoint của engine không bị ghi lại; worker publish một bản sao.

**Desktop:**
- Không còn `MEDIA_SCOPE_REQUIRED`, không còn hộp "Xác nhận nguồn ảnh". Không chuyển sang Cài đặt và không chạy Thiết lập AI vì tên miền mới.
- Thiết lập AI đặt luôn chế độ công khai. Bản ghi kiểm toán có thêm `media_policy` và `scope_sha256`.

**Cập nhật AI** chỉ chuyển phạm vi do Desktop quản lý (phê duyệt dạng `audit-…`). Phạm vi do IT phê duyệt bên ngoài giữ nguyên danh sách. Thứ tự:
1. deploy;
2. xác minh worker mới trên phạm vi cũ;
3. ghi bản ghi kiểm toán `kind: media_policy`, gồm `previous_media_hosts`, `previous_scope_sha256` và `scope_sha256`;
4. cập nhật Secret;
5. xác minh lại trên phạm vi mới;
6. lưu hồ sơ.

Probe phạm vi chạy `single_use_containers`, nên mỗi lần kiểm là một container mới đọc Secret mới.

Máy khác còn giữ hồ sơ cũ sẽ gặp `SCOPE_MISMATCH` khi kết nối và tự nhận phạm vi mới từ Secret, nếu máy đó không có phiên chưa đồng bộ.

**Chặn an toàn (Desktop):**
- Phạm vi công khai + worker v22 hoặc cũ hơn (ví dụ sau rollback): không gửi, báo "Worker AI trên Modal là phiên bản cũ…". Nếu gửi, v22 sẽ chặn mọi ảnh.
- Phạm vi chỉ có `policy.auto-https.internal` (thiết lập trước bản này, chưa từng có nguồn): không gửi, báo cần Cập nhật AI.

**Tương đương v22 với phạm vi danh sách** (`tests/ui/test_rc29_public_https.py`):
- Transport vẫn là đúng lớp `ApprovedMedia`.
- Một test so sánh trực tiếp: nạp `production_recovery.py` của v22 (`git show 66c1abc:`) và bản mới. Với 8 dòng giả lập gồm https, http, Dropbox, tên miền ngoài danh sách, 404, timeout, userinfo và thumbnail, kết quả artwork / eligible / causes / oversized trùng khớp.
- `production_media`, `media`, `classifier_v2`, `fast_v2/classifier` và `engine_v2` giống byte với v22.

### 00.3 Fingerprint và tương thích

- **Worker v23 (production từ 19:02 11/12/2026):** `bc677a2a496b3afed54dbf963e96eed3a4d491e0bbc7ea89cd6ceb3b2cdc2830`
- **Job bundle:** `0b9e1d333c66292d26e602b97d6c43b4a977427e19d8fc85397c13b8c989101a` (giống RC.27, RC.28).
- **v22** `712edee498d64c7a80fbd99412f1aef39e1742c36b8c4765909ef5fac3ea243b` được thêm vào `LEGACY_WORKER_SHA256`, cùng bundle.

Desktop mới với từng worker (`tests/ui/test_rc29_compat.py`, `tests/ui/test_worker_legacy_compat.py`):

| Worker | Kết nối | Gửi phiên |
|---|---|---|
| v23 | 1 probe | Được |
| v22 | 3 probe, rồi ghim v22 | Được với phạm vi danh sách; bị chặn với phạm vi công khai |
| v21 | 4 probe | Được |
| RC.26 | 5 probe | Không (bundle khác) |

### 00.4 Kiểm thử

- Test mới: `tests/ui/test_rc28_startup_connection.py` (mục 1) và `tests/ui/test_rc29_public_https.py` (55 test, mục 2).
- Test node UI: `final_ui_cloud_connection.cjs`, đã thay kịch bản "xác nhận nguồn ảnh" bằng "không bao giờ hỏi".
- **Full suite 3 lần liên tiếp tại `85247d9`:**
  - 1057 passed, 2 skipped (327.73 s)
  - 1057 passed, 2 skipped (314.74 s)
  - 1057 passed, 2 skipped (321.10 s)
- Trước đó, tại `7accc72`: 1053 passed, 2 skipped × 3.

### 00.5 Bộ cài mới

Build từ `f613215`, cây sạch. Code giống `85247d9`; commit này chỉ thêm hướng dẫn.

**Artifact trong `dist\RC28\`** (giống hệt `runtime/r04-dist/0.4.0-rc.28`):

| File | Byte | SHA256 |
|---|---|---|
| `ProductClassifierV2-0.4.0-rc.28-x64-Setup.exe` | 21,920,904 | `ccdf8c04022796338b67968bc0c4a172bef7e151707b77e757643f89cdd68e34` |
| `ProductClassifierV2-0.4.0-rc.28-x64-Portable.zip` | 26,036,661 | `c6411be5d7076efb724359820413ac2ca8a56f28957c25efcb2d30aeccbb3248` |
| `SHA256.json` (`source_dirty` false, worker `bc677a2a…`, bundle `0b9e1d33…`) | — | `d226a5d5418086181673325e9ad76601cd78a5300f002b5e3972738c15d9018b` |
| `ProductClassifierV2.exe` | 12,201,872 | `1c8fa3c22f1bc21209f2bb6de66ec666c328ac6d81eb9707522564418f4776ef` |
| `PAYLOAD-SHA256.txt` (1,175 file) | — | `797b83bcf6c1fe1b5e7704e1859916067ed4c71646b7126d9d86c12d26edafd7` |

**Bản cũ được đổi tên, không xóa:**
- `dist/RC28-stale-20928da` và `runtime/r04-dist/0.4.0-rc.28-stale-20928da`: bản trước đó.
- `dist/RC28-stale-7accc72` và `runtime/r04-dist/0.4.0-rc.28-stale-7accc72`: bản build trung gian, chưa giao cho ai, đã được thay vì có thêm commit `85247d9`.

Hash 45 file (RC.27 và mọi bản `…-stale-*`) lấy trước và sau build khớp nhau.

**Smoke (không deploy):**
- `-DesktopSmoke` đạt: edgechromium, Demo COMPLETED, upload 2 dòng, tải về HTTP 200.
- Portable giải nén ra thư mục tạm: exe `1c8fa3c2…`, self-check exit 0.

PO đã cài bản này lên máy (exe `1c8fa3c2…` đã kiểm), kết nối production trên v22, rồi bấm Cập nhật AI lên v23 (mục 00.9). Chưa cài trên máy sạch.

### 00.6 Sau khi PO bấm Cập nhật AI

1. Kiểm tra chỉ đọc:
   - `modal app history` ra v23;
   - fingerprint `bc677a2a…`;
   - bản ghi kiểm toán `media_policy`;
   - hồ sơ chuyển sang chế độ công khai.
2. PO chạy 2 phiên: dòng 600–620 của tệp kiểm tra 1 và dòng 4101–4121 của tệp kiểm tra 2.
3. Đối chiếu từng dòng với kết quả trước. Lệch bất kỳ dòng nào thì báo PO và đề xuất rollback về v22.

### 00.7 Rollback về v22

Chỉ làm khi không có job đang chạy.

1. Quay worker về v22: `modal app rollback pc-c05-r03-v1 v22 --env main`, rồi `modal app history pc-c05-r03-v1 --env main` để kiểm.
2. **Bắt buộc:** trả Secret `<app>-scope` về danh sách tên miền cũ, lấy từ `previous_media_hosts` trong bản ghi kiểm toán `media_policy`. Lý do: v22 với phạm vi công khai chặn mọi ảnh. Desktop mới sẽ từ chối gửi trong trường hợp này, nhưng Desktop cũ thì không.

   Có hai cách:
   - (a) Dùng Desktop `20928da` (`dist/RC28-stale-20928da`, Setup `cfc6ee51…`). Lần gửi đầu tiên mở hộp xác nhận nguồn ảnh; Owner/Manager xác nhận, Thiết lập AI ghi lại danh sách.
   - (b) Admin cập nhật Secret theo bản ghi kiểm toán, rồi trên Desktop bấm Kết nối lại. Hồ sơ cục bộ tự nhận phạm vi từ Secret.
3. Job tạo trên v23 cùng bundle với v22, nhưng phạm vi khác: phiên tạm dừng trên v23 không tiếp tục được trên v22. Hoàn tất hoặc bỏ phiên trước khi rollback.

**Lệnh chuẩn bị sẵn** (`scripts/rc28_restore_v22_scope.py`, test trong `tests/ui/test_rc28_restore_scope.py`):

- **Mặc định là dry-run.** Script chỉ đọc cấu hình Desktop, không in tên host.
- **Kiểm tra trước khi ghi:** danh sách dựng lại phải cho đúng `previous_scope_sha256` trong bản ghi kiểm toán. Nếu không khớp, script dừng và không ghi gì.
- **Với `--apply --confirm-workspace <workspace>`**, script làm theo thứ tự:
  1. kiểm quyền Owner/Manager;
  2. ghi bản ghi kiểm toán `media_policy_restore`;
  3. ghi Secret;
  4. xác minh bằng 1 probe phạm vi trên CPU;
  5. lưu hồ sơ cục bộ.
- **Không deploy, không rollback.** Lệnh rollback chỉ được in ra.

```
# Bước 0 — chỉ đọc
runtime\r25-test-env\Scripts\python.exe scripts\rc28_restore_v22_scope.py
modal container list --env main

# Bước 1 — trả Secret về danh sách cũ (v23 chạy phạm vi danh sách y như v22)
runtime\r25-test-env\Scripts\python.exe scripts\rc28_restore_v22_scope.py --apply --confirm-workspace <workspace>

# Bước 2 — rollback worker
modal app history pc-c05-r03-v1 --env main
modal app rollback pc-c05-r03-v1 v22 --env main
modal app history pc-c05-r03-v1 --env main

# Bước 3 — Desktop: Kết nối lại, phải CONNECTED trên worker 712edee4… (legacy)
```

Ghi Secret trước, rollback sau. Theo thứ tự này, không có lúc nào v22 chạy với phạm vi công khai.

### 00.8 Rủi ro và giới hạn

- **Thiết lập AI ghi Secret trước khi kiểm/deploy worker** (như RC.27). Nếu deploy thất bại, v22 sẽ chạy với phạm vi công khai cho đến khi Thiết lập AI chạy lại thành công. Trong lúc đó Desktop mới không gửi phiên.
- **Đã chạy trên Modal thật** (mục 00.9): Cập nhật AI có chuyển chế độ, và 2 phiên × 21 dòng trên v23.
- **Vẫn chưa kiểm trên Modal thật:**
  - hành vi chặn, chuyển hướng và địa chỉ nội bộ mới chỉ được kiểm bằng test giả lập (DNS và kết nối giả); 2 phiên thật không có dòng nào bị chặn;
  - chưa cài trên máy sạch; bộ cài chưa ký số.
- **Chế độ công khai mở rộng phạm vi tải ảnh** từ danh sách tên miền sang mọi tên miền công khai. Phần chặn mạng nội bộ, DNS rebinding, redirect và userinfo giữ nguyên.
- **Phép đo "sau" của mục 1 mới có với v22**; với v23 chưa đo.
- **Backlog RC.29:** `docs/RC29_BACKLOG_VI.md` (B1 thứ tự ghi Secret, B2 26/97 dòng http FAILED).

### 00.9 Sau Cập nhật AI lên v23 (11/12/2026, xác minh chỉ đọc)

**Production (đã kiểm):**

| Kiểm tra | Kết quả | Nguồn |
|---|---|---|
| Phiên bản deploy | **v23** lúc 19:02 (+07). v22 lúc 12:35 vẫn còn trong lịch sử để rollback | `modal app history` |
| Fingerprint worker | `bc677a2a…`, khớp bản build | `last-profile.json` (Desktop ghi sau khi xác minh worker); job ghi `deployment_version` 23 |
| Chế độ nguồn ảnh | Công khai. Phạm vi `3afc11a4…` → `166667e4…`, có bản ghi kiểm toán `media_policy` (`via update_ai`) | `desktop.log` 19:02:19; script khôi phục chạy dry-run |
| Khôi phục về danh sách cũ | Sẵn sàng: dựng lại 2 tên miền, mã băm khớp `previous_scope_sha256` = `3afc11a4…`, đúng phạm vi của phiên v22 trước đó | `scripts/rc28_restore_v22_scope.py` (dry-run, không ghi) |
| Container | 0 container đang chạy; app có 0 task | `modal container list`, `modal app list` |
| Job / call treo | Không có. Hai phiên v23 đều COMPLETED; không có job nào đang QUEUED/RUNNING trên máy | `job.json` |
| update_guard lúc Cập nhật AI | Tự đối soát 19 attempt cũ (18 `claim_expired_worker_receipts_agree`, 1 `stale_call_not_found`), mỗi attempt có ghi audit | `desktop.log` 19:01:44 |

**Phiên trên v23** (PO chạy; không hiện hộp duyệt tên miền):

| Phiên | Dữ liệu | Kết quả | Đối chiếu |
|---|---|---|---|
| `5bb32834c5ab4121` | tệp kiểm tra 2, dòng 4101–4121 (input `57182f4c…`) | 21 FIX, 0 PER, 0 FAILED | **0/21 dòng lệch** so với phiên v22 `cc3e349835a64851` (cùng input) trên cả 8 trường: status, classification, confidence, needs_review, reason, errors, source_used, row_index |
| `d34f03aa61984d98` | một tệp khác, dòng 6200–6220 (input `edd0c421…`) | 21 FIX, 0 PER, 0 FAILED | Không có phiên nào trước đó trên dữ liệu này để đối chiếu |

- Phiên tệp kiểm tra 1, dòng 600–620, chưa chạy trên v23.

**Thời gian, cùng 21 dòng** (n=1 mỗi bên, không đủ để kết luận):

| Chỉ số (s) | v22 `cc3e3498` | v23 `5bb32834` |
|---|---|---|
| Gửi (Desktop) | 8.1 | 10.0 (probe phạm vi 5.3) |
| Queue + container | 10.7 | 12.1 |
| Setup worker | 12.5 | 20.1 |
| Suy luận | 17.7 | 22.5 |
| Elapsed worker | 30.2 | 42.6 |
| Gửi → Hoàn tất | 66.5 | 76.9 |

- Setup 12.5 s của phiên v22 thấp bất thường. Các phiên v22 khác trên 21 dòng có elapsed 42.1–46.3 s, nên 42.6 s của v23 nằm trong khoảng đó.
- Suy luận +4.8 s chưa tách được khỏi dao động. Muốn tách cần chạy lại cùng 21 dòng vài lần, tốn GPU; chỉ làm khi PO cho phép.

### 00.10 Công bố GitHub (11/12/2026)

- **Repo public.** `main` fast-forward từ `dd27822` (RC.26) tới nhánh `claude/rc28-desktop-ux`, không force-push.
- **Tag `v0.4.0-rc.28`** (annotated) trỏ commit build `f613215`. Nội dung tag ghi hash bộ cài.
- **Nhánh sao lưu đã push:** `claude/rc28-desktop-ux`, `claude/rc28-perf-research`, `claude/rc29-template-consistency`. Nhánh RC.29 không merge.
- **Các commit sau build và commit RC.29 được tạo lại bản đã che** tên dữ liệu khách và đường dẫn máy. Bản gốc chưa che chỉ giữ trên máy (`backup/…-unredacted`), không push.
- **Tài liệu từ nay không ghi tên tệp hay tên bộ dữ liệu của khách.** Dùng "tệp kiểm tra 1/2" và "bộ dữ liệu A/B/C".
- PO tự tạo GitHub Release và upload bộ cài.

## 0. Sau khi production lên v22 (11/12/2026, chỉ sửa Desktop)

### 0.1 Xác minh (chỉ đọc)

| Kiểm tra | Kết quả | Nguồn |
|---|---|---|
| Phiên bản deploy | v22 (12:35 +07), trước đó v21 (10/12 23:12) | `modal app history pc-c05-r03-v1 --env main` |
| Fingerprint worker v22 | `712edee498d64c7a80fbd99412f1aef39e1742c36b8c4765909ef5fac3ea243b` | (a) Cập nhật AI hoàn tất: bước này kiểm scope probe mới với worker và bundle `0b9e1d33…`. (b) Desktop đã ghim `worker_sha256` này trong `last-profile.json`. (c) Log của call `fc-01M9HSNSCZPR40VK6FCWKDV40J` có `PC_SETUP_STEPS`; chỉ worker `712edee4` mới in dòng này. |
| Container / call treo | Không có | `modal container list --env main` rỗng. Chạy thử guard (chỉ đọc): app không có container, backlog hay input đang chạy. Ledger có 142 attempt: 141 OUTPUT_READY, 1 RUNNING (`cd56d29f…/a1`, Modal không còn biết call này, lần ghi cuối cách đây 188.29 h). |
| 21 dòng `c893134ac8eb48b9` so với `3ea24d65c50c4119` (status, classification, confidence, needs_review) | **0 dòng lệch / 21.** Cùng input `c5c3b933…`; 21 FIX; needs_review 10. | `result-a1.zip` của hai phiên |
| Thời gian phiên v22 | Submit → Hoàn tất 76.7 s: gửi 7.9, chờ GPU + khởi động 9.5, setup 23.5, xử lý 22.8, đồng bộ 6.9. Worker 52.3 (elapsed 46.30). [prod n=1] | `desktop.log` (dòng COMPLETED) và `job.json` |
| Telemetry worker v22 | Dòng khách đầu tiên lúc 20.437 s; hash xong lúc 25.546; Qwen dùng được lúc 29.386; 8 lần build launcher, tổng 2.37 s; `effective_cpus` 18; `torch_threads` 2 [prod n=1] | `PC_SETUP_STEPS` |

### 0.2 Lỗi đỏ "Tạm mất kết nối … (UNKNOWN)" khi đã 21/21

- **Lệnh và lỗi:** `desktop.log` ghi `RUNNING -> UNKNOWN {"reason": "CALL_DONE_NO_RECEIPT"}` lúc 12:38:08.633, rồi `UNKNOWN -> COMPLETED` lúc 12:38:12.501.
  - **Không có exception nào.** `ModalTransport.poll_attempt` đọc `ledger.get("run:<key>")` (thấy RUNNING) và `volume.read_file("/<key>/receipt.json")` (chưa có).
  - Ngay sau đó worker ghi biên nhận (Volume, rồi ledger) và return.
  - Đến lượt `FunctionCall.get(timeout=0)` thì call đã kết thúc. Kết quả là "call xong mà không có biên nhận".
- **Liên quan v22 hay thứ tự dò probe?** Không.
  - Đây là race về thứ tự quan sát trong poll phía Desktop, đã có từ trước RC.28 (ở giai đoạn nghiên cứu đã thấy UNKNOWN thoáng qua cùng nguyên nhân).
  - Thứ tự dò probe chỉ chạy lúc Connect hoặc Submit, không chạy lúc poll.
- **Sửa tận gốc (commit `785b4b4`, `modal_backend.py`):** khi thấy call đã kết thúc, poll đọc lại biên nhận ledger/Volume thêm một lần, với đúng các kiểm tra danh tính như trước (key, input, call id, function id).
  - Nếu vẫn không có biên nhận thì vẫn là UNKNOWN như trước.
  - Biên nhận của call khác thì vẫn là `RECEIPT_MISMATCH`.
- **Hiển thị:**
  - Một lần poll lỗi được hiển thị như sau:
    - giữ trạng thái và tiến độ đã xác minh gần nhất;
    - hiện thông báo vàng "Đang kết nối lại…" và số lần thử;
    - không hiện lỗi đỏ, không hiện "Chưa xác định".
  - Backoff giữ nguyên: 1, 2, 4, 8, 15, 30… s.
  - **Ngưỡng chuyển đỏ (đề xuất và đã áp dụng):** từ lần thất bại liên tiếp thứ 6, tức sau 1+2+4+8+15 = 30 s không có câu trả lời xác minh, hoặc khi đã hết lượt retry. Chỉ cần một câu trả lời xác minh là bộ đếm về 0.
- **Test:** `tests/ui/test_rc28_reconnect_timing.py`.
  - Race: call kết thúc trong lúc poll, biên nhận FAILED, không có biên nhận, biên nhận lệch theo 3 trường.
  - Hiển thị: 1 lần lỗi là vàng; 5 lần vàng rồi đỏ từ lần thứ 6; hết retry là đỏ.
  - **Kiểm đột biến:** tắt phần đọc lại biên nhận thì 5 test fail.

### 0.3 "Gửi → Hoàn tất" hiện "Chưa có dữ liệu"

- **Nguyên nhân:** không phải mất mốc submit. `job.json` của phiên có đủ `submit_requested_at` và `results_ready_at`, và `desktop.log` cũng đã ghi timing lúc COMPLETED.
  - Lỗi nằm ở `EngineManagedJob.to_dict` (`local_ui.py`): hàm này chọn từng trường để gửi xuống UI và bỏ sót `timing`, nên UI luôn nhận `null`.
  - Test của commit `c9bbf53` chỉ kiểm `job_timing` và snapshot, không kiểm payload HTTP, nên không bắt được lỗi này.
- **Sửa (commit `785b4b4`):**
  - Payload UI có `timing`, và trường này được giữ qua lúc reconnect.
  - Mốc submit được ghi vào `job.json` ngay ở bản ghi đầu tiên của attempt (SUBMITTING, trước spawn), nên không mất khi mất phản hồi spawn, khi reconnect, khi app nhận lại call hay khi mở lại app.
  - Mốc này **không** gửi cho worker (`attempt.json` giữ đúng hình dạng cũ).
- **Test:** timing đi tới UI và còn sau khi mở lại app. Mốc submit có trong `job.json` khi spawn mất phản hồi, và không nằm trong payload gửi worker.

### 0.4 update_guard tự đối soát attempt quá hạn (commit `20928da`)

Một attempt `unverified` được cho qua **không cần hỏi** chỉ khi **cùng lúc** thỏa cả ba điều kiện:

1. **Tuổi vượt thời gian sống tối đa của một call:** lần ghi Volume mới nhất của attempt (thư mục attempt và `input.json` của job) cũ hơn:

   > (số retry + 1) × (`timeout_secs` + `startup_timeout_secs`) + số retry × 30 s, cộng biên an toàn 1 h

   - `timeout_secs` và `startup_timeout_secs` được **đọc từ function đã deploy** (`FunctionGet`), và function id phải khớp với function đã hydrate.
   - Trên v22 đọc được: `timeout_secs` 29100, `startup_timeout_secs` 0. Thời gian sống 116490 s = 32.36 h, cộng biên là 33.36 h.
   - Số retry (3) là giá trị duy nhất lấy từ source, vì API Modal không trả retry policy (đã kiểm `FunctionData`). `modal_app_entry` nằm trong fingerprint, và có test giữ hai giá trị này bằng nhau.
2. **Đã kết thúc:** trạng thái cục bộ trên máy này đã kết thúc (COMPLETED, PARTIAL, FAILED, CANCELLED, hoặc đã có attempt mới hơn), hoặc Modal báo `call_not_found`.
3. **App rảnh:** Modal báo app không có container, hàng đợi hay input đang chạy. Bước này luôn kiểm trước, như cũ.

Khi tự đối soát:

- Ghi audit `update_guard.jsonl` như hiện tại: `source: reconciled`, `reason: stale_call_not_found` hoặc `stale_local_ended`, kèm `stale_check` gồm tuổi, ngưỡng, trạng thái cục bộ và trạng thái app rảnh.

Các trường hợp không đổi:

- Còn trong thời gian timeout, hoặc thiếu bằng chứng (không liệt kê được Volume, không đọc được timeout) → vẫn hiện hộp thoại xác nhận.
- `running` và `conflict` → vẫn chặn.
- Bằng chứng mà người vận hành xác nhận **không chứa** giá trị thay đổi theo thời gian, nên xác nhận không bị mất hiệu lực sau vài giây. Lỗi này tôi phát hiện trong lúc test và đã sửa trước khi commit.

**Kiểm chứng:**

- **Chạy thử (chỉ đọc) trên v22:** guard pass. `cd56…/a1` → `reconciled` / `stale_call_not_found`. `8a4f…/a91` → `claim_expired_worker_receipts_agree` (như trước).
  - Phiên `19d9827b…/a1` (đã Bỏ phiên trên máy này) chỉ qua được khi truyền thông tin bỏ phiên, giống như Desktop làm.
- **Test:** `tests/ui/test_rc28_stale_attempts.py` (30 test) và kịch bản `stale_call_not_found` trong `tests/ui/test_modal_update_flow.py` (Cập nhật AI đi hết luồng, có audit).

### 0.5 Bộ cài mới, kiểm thử và rollback

**Full suite chạy 3 lần liên tiếp tại `20928da`:**

- 984 passed, 2 skipped (320.68 s)
- 984 passed, 2 skipped (320.97 s)
- 984 passed, 2 skipped (311.74 s)

**Fingerprint:** worker vẫn là `712edee4…`, bundle vẫn là `0b9e1d33…`. Không cần deploy lại.

**Artifact trong `dist\RC28\`** (giống hệt `runtime/r04-dist/0.4.0-rc.28`):

| File | Byte | SHA256 |
|---|---|---|
| `ProductClassifierV2-0.4.0-rc.28-x64-Setup.exe` | 21,908,058 | `cfc6ee51969729ffe3cba68ad5fd2d4dae4567fe7983956bcc8069cdaea093d5` |
| `ProductClassifierV2-0.4.0-rc.28-x64-Portable.zip` | 26,024,367 | `4af0c5ea66ae0a6a147ea6203febb584ba67a8dcfe8fdda9e5f1a4df9746df79` |
| `SHA256.json` (`source_commit` `20928da…`, `source_dirty` false, worker `712edee4…`) | — | `7592f66055730a3217ae2740e289b9ccaeddea0a84795b38de517c10e8c7e8af` |
| `ProductClassifierV2.exe` | 12,191,941 | `482e333b47ba259f20cfbf85f2a1795bbaf800d0bd6deaa986622be80a6501ce` |
| `PAYLOAD-SHA256.txt` (1,175 file) | — | `b5d7d023dc2b86def8181fef9c66634d9b58361e32c8f975d5b9335afa85e426` |

**Bản cũ được đổi tên, không xóa:**

- `runtime/r04-dist/0.4.0-rc.28-stale-670d6c4`
- `dist/RC28-stale-670d6c4`

Hash 21 file (RC.27 cùng bản `670d6c4`) lấy trước và sau build khớp nhau hoàn toàn.

**Smoke (không deploy):**

1. **Bản build:** self-check đạt; `-DesktopSmoke` đạt (edgechromium 159.0.4402.55, Demo COMPLETED, upload 2 dòng, 5 kiểu export, tải về HTTP 200).
2. **Portable giải nén ra thư mục tạm:** exe `482e333b…`, self-check exit 0, smoke exit 0, kết quả như trên.
3. **App đã cài:** `Setup.exe /S` cài đè bản `911d1f49…`.
   - Sau khi cài: exe `482e333b…`, DisplayVersion `0.4.0-rc.28`, self-check exit 0.
   - Smoke (thư mục dữ liệu tạm riêng) exit 0, kết quả như trên.
   - Không connect production.

**Chưa kiểm:**

- Chưa mở GUI với dữ liệu thật để nhìn dòng "Gửi → Hoàn tất" và thông báo vàng. Phần này chỉ được kiểm bằng test.
- Chưa thấy lại race UNKNOWN trên Modal thật.

**Rollback production về v21 (RC.27).** Chỉ chạy khi không có job đang chạy, bằng tài khoản có quyền deploy, Modal CLI 1.6.4:

```
modal app rollback pc-c05-r03-v1 v21 --env main
modal app history pc-c05-r03-v1 --env main   # phiên bản mới nhất (v23) là bản sao của v21
```

- Desktop RC.28 vẫn làm việc với worker v21 (legacy, cùng bundle `0b9e1d33…`).
- Job tạo trên v22 vẫn tiếp tục được trên v21.
- **Cách thay thế:** cài bộ cài RC.27 (`219f256`, Setup `4020e3ed…`), rồi bấm Cập nhật AI.

**Commit local (chưa push, chưa tag):**

- `785b4b4`: fix(desktop) race UNKNOWN, hiển thị "Đang kết nối lại…", timing
- `20928da`: feat(update-guard) tự đối soát attempt quá hạn
- Commit tài liệu này

## Quy ước nguồn số liệu

Mỗi con số trong tài liệu được gắn một trong bốn nhãn:

- **[đo n=k]**: đo k lần chạy thật.
- **[prod n=1]**: quan sát một phiên production.
- **[test]**: kiểm thử tự động.
- **[ước tính]**: suy luận, chưa đo.

Cách ghi số đo: trung vị [min–max], đơn vị giây. Không làm tròn quá 2 chữ số thập phân.

---

## 1. Kết quả theo bước

### Bước 2 — update_guard (commit `7491917`)

**Guard chạy trước mọi lệnh ghi lên Modal.** Thứ tự thực thi:

> approval → identity → lookup → kiểm scope/worker → guard → kiểm lại deployment → approval → deploy

**Phân loại từng attempt:**

| Verdict | Khi nào |
|---|---|
| verified | Như trước RC.28. |
| reconciled | Claim trên ledger đã hết hạn sau 7 ngày, nhưng receipt trên Volume khớp. |
| running | |
| conflict | |
| unverified | Không có bằng chứng kết thúc. |

**Thông báo lỗi:**

- Thông báo nêu đích danh session local đang chặn: thư mục, thời điểm tạo, số dòng, trạng thái.
- Hết lỗi "loại: —". Các mã lỗi giờ là:
  - `attempt_unverified`
  - `attempt_running`
  - `attempt_conflict`
  - `queue_active`
  - `container_active`
  - `app_state_unknown`
  - `provider_unreadable`
  - `volume_unreadable`
  - `attempt_paused`

**Attempt unverified:**

- Người vận hành có thể xác nhận đã dừng.
- Xác nhận chỉ có hiệu lực khi digest bằng chứng khớp đúng attempt đó. Bằng chứng thay đổi thì xác nhận bị bỏ.
- Mỗi lần xác nhận được ghi vào `audit/update_guard.jsonl`.

**Chạy thử guard trên production (chỉ đọc) [đo n=1]:**

- 141 attempt: 139 verified, 1 reconciled (`8a4fa1194cce4c10/a91`, chính là attempt gây lỗi trước đây), 1 unverified (`cd56d29f5e9f48b1/a1`, call_not_found).
- **Hệ quả:** bấm Cập nhật AI trên production sẽ dừng ở `ATTEMPT_UNVERIFIED` và chỉ nêu tên `cd56…/a1`. Cần PO xác nhận job này đã dừng.

### Bước 3 — telemetry và thời gian Submit → Hoàn tất (commit `a81bd32`, `c9bbf53`)

- Worker in `PC_SETUP_STEPS` cho từng bước setup (bảng ở mục 2.2).
- Desktop hiển thị dòng "Gửi → Hoàn tất", tách thành: gửi, chờ queue + container, setup, suy luận, đồng bộ.
  - Phần của worker chỉ hiện khi đó là attempt 1 và không resume. Không có số nào được ước tính.
- Fingerprint worker mới: `712edee498d64c7a80fbd99412f1aef39e1742c36b8c4765909ef5fac3ea243b`.
- Job bundle không đổi: `0b9e1d33…`. Policy C, prompt và PER/FIX không đổi [test].

### Bước 4 — benchmark staging

- **Môi trường:** env riêng `rc28-bench`, đã xóa sau khi chạy xong.
- **Model:** copy chỉ đọc từ volume production.
- **Dữ liệu:** 21 dòng 600–620 (input `c5c3b933…`), giống phiên `3ea24d65`.
- Tất cả run đều lạnh và chạy tuần tự. RC.28 và RC.27 chạy xen kẽ.

### Bước 5 — đóng gói

Mục 4 và 5.

---

## 2. Số liệu

### 2.1 Bảng so sánh RC.26 / RC.27 / RC.28

- Tất cả trên L4, profile mặc định, cùng 21 dòng.
- Hàng "Production" là phiên thật, n=1.

| Chỉ số (s) | RC.26 v19 | RC.27 v21 | **RC.28** | Smoke: Desktop RC.28 → worker RC.27 |
|---|---|---|---|---|
| Nhãn | 19 FIX, 2 FAILED | 21 FIX | **21 FIX** | 21 FIX |
| Production: setup / elapsed / wall | 20.56 / 41.16 / 46.93 [prod n=1, `1ebdcd30`] | 25.75 / 47.76 / 55.01 [prod n=1, `3ea24d65`] | chưa chạy production | — |
| Submit phía Desktop | 17.28 [16.70–17.31] [đo n=3] | 17.53 [16.92–20.51] [đo n=5] | **9.49 [8.18–9.70]** [đo n=5] | 8.18 [đo n=1] |
| Queue + khởi động container (spawn → worker bắt đầu) | 7.29 [6.25–9.14] | 8.38 [6.72–11.08] | 7.99 [7.35–10.66] | 10.35 |
| Setup worker | 26.70 [25.88–28.92] | 27.73 [27.17–32.46] | **22.69 [19.26–24.10]** | 26.92 |
| Suy luận (elapsed − setup) | 25.17 [24.94–25.82] | 22.30 [22.19–22.99] | 22.05 [21.62–22.90] | 22.51 |
| Elapsed worker | 52.52 [50.81–54.09] | 50.38 [49.47–55.16] | **44.74 [41.99–46.15]** | 49.43 |
| Wall worker | 61.17 [57.08–61.78] | 57.28 [55.19–62.06] | **51.47 [49.06–53.15]** | 58.12 |
| Spawn → COMPLETED | 77.36 [68.56–78.25] | 77.45 [69.07–81.07] | **68.37 [64.26–74.03]** | 76.14 |
| **Submit → COMPLETED** | 94.10 [84.75–94.99] | 94.45 [86.09–97.60] | **77.55 [72.30–81.98]** | 83.80 |
| Connect | 17.66 [17.53–21.91] | 17.90 [16.60–20.16] | 13.40 [12.60–13.54] | 76.23 (lỗi, đã sửa, xem 3.3) |

**Ghi chú:**

1. **Ai đo:** số staging do harness đo. Harness gọi đúng code Desktop của từng phiên bản (export từ `219f256` và `36eb2fe`), nhưng không qua GUI.
   - "Submit → COMPLETED" có sai số bằng chu kỳ poll của harness.
2. **RC.26 staging chậm hơn RC.26 production:** trên staging, RC.26 có elapsed 52.52, cao hơn phiên production 41.16 (n=1).
   - Vì vậy chỉ nên so sánh các run staging với nhau, đã chạy xen kẽ trong cùng một khung giờ.
   - Không so số staging với số production.
3. **Về độ ổn định:** với n=5, khoảng [min–max] của RC.28 và RC.27 không chồng nhau ở các chỉ số Submit, Setup, Elapsed và Submit → COMPLETED.
   - n vẫn còn nhỏ: đây là bằng chứng chiều hướng, chưa phải ước lượng thống kê chặt.

### 2.2 Các bước setup RC.28

Nguồn: `PC_SETUP_STEPS`, [đo n=5]. Trung vị từng trường tính riêng. Mốc `_at` tính từ đầu lời gọi.

| Bước | Thời lượng | Bắt đầu lúc |
|---|---|---|
| Kiểm approval/scope | 4.633 [3.511–4.89] | 2.131 |
| Hash CLIP (608,863,580 B) | 2.928 [2.354–3.068] | 4.394 |
| Hash Qwen (9,342,816,694 B) | 17.764 [17.086–18.283] | 7.462 |
| Hash xong toàn bộ | — | 25.182 [23.197–26.986] |
| Import transformers | 7.759 [7.584–9.352] | 8.354 |
| Nạp Qwen | 12.131 [12.075–12.382] | 16.418 |
| Nạp helpers (RapidOCR 0.424, CLIP model 1.038, CLIP processor 0.345) | 3.865 [3.653–3.988] | xong lúc 20.284 |
| **Dòng khách đầu tiên bắt đầu** | — | **20.324 [17.57–23.218]** |
| Qwen dùng được | — | 28.771 [26.018–31.263] |
| Khôi phục Triton cache (tính key 4.307) | 8.402 [6.523–9.195] | 2.154 |
| Build launcher Triton | 8 lần, 2.35 [2.334–2.566] | — |
| Batch đầu (12 dòng, 7 file native mới) | 17.13 [16.83–18.0], trong đó chờ Qwen 8.481 [8.102–8.533] | — |

- **Đường găng:** import transformers → nạp Qwen.
- **Hash không nằm trên đường găng:** hash Qwen xong lúc 25.2 s, còn Qwen dùng được lúc 28.8 s. Vì vậy không cần nới kiểm tra toàn vẹn (ràng buộc 4).

### 2.3 Kết quả phân loại

So sánh từng dòng theo 4 trường: status, classification, confidence, needs_review.

| Nhóm | Chuẩn so sánh | Dòng lệch |
|---|---|---|
| s5-N-1..5 (RC.28) | `3ea24d65` | **0 / 21 ở cả 5 run** |
| s5-A-1..5 (RC.27) | `3ea24d65` | 0 / 21 |
| s5-S-1 (Desktop RC.28 → worker RC.27) | `3ea24d65` | 0 / 21 |
| s5-R-1..3 (RC.26) | `1ebdcd30` | 0 / 21 |

- Không có dòng nào lệch, nên tôi tiếp tục đóng gói theo đúng điều kiện bạn đặt.
- Hai phiên chuẩn (RC.26 policy cũ và RC.27 policy C) khác nhau ở 10 dòng. Đây là khác biệt policy đã biết, không phải hồi quy.

### 2.4 Số thread đo được (mục 4)

[đo n=5, giống nhau ở cả 5 run]

| Đại lượng | Giá trị |
|---|---|
| `os_cpu_count`, `affinity_cpus`, `cgroup_cpu_quota`, `effective_cpus` | 18 |
| `torch_threads` | 2 |
| `torch_interop_threads` | 9 |
| `cv2_threads` | 18 |
| `OMP_NUM_THREADS`, `MKL_NUM_THREADS` | "2" |

- `PC_FAST_CPU_THREADS` vẫn **tắt mặc định** trong RC.28 (không có trong profile `l4-v20`).

### 2.5 Chi phí Modal (billing thật, theo giờ UTC)

| Mục | USD |
|---|---|
| Mốc trước bước 4 (đến hết giờ 03, gồm 0.026242 của phiên production) | 0.304527 |
| Bước 4: pc-rc27-bench, 6 run (5 lạnh + smoke) | 0.135774 |
| Bước 4: pc-rc28-bench, 5 run + Cập nhật AI | 0.117665 |
| Bước 4: pc-rc26-bench, 3 run | 0.066303 |
| Bước 4: các app copy model | 0.001485 |
| **Tổng bước 4** | **0.321227** (dưới trần 0.40) |

- Khoảng 0.022–0.024 USD mỗi run lạnh.
- Billing giờ 05 UTC có thể còn được cập nhật thêm vài cent lẻ, vì Modal chỉ báo đủ khi hết khoảng giờ.
- Không có run nào fail, và không lần nào chờ L4 quá 300 s.
- Sau khi dọn: `modal container list --env rc28-bench` trả rỗng, env đã xóa, production vẫn v21.

---

## 3. Trả lời 6 điểm điều chỉnh

### 3.1 Bỏ 3 run warm, thay bằng 3 run lạnh RC.26

- Đã làm: dựng `pc-rc26-bench` từ đúng commit RC.26 (`36eb2fe`, fingerprint `4cd1b489…`, bundle `3b91e87f…`), trong env staging riêng.
- Không đụng production.
- RC.26 không có `PC_SETUP_STEPS`, nên chỉ báo tổng thời gian và setup (bảng 2.1).

### 3.2 Hash từng model trước khi model đó xử lý dữ liệu khách

Vẫn kiểm theo từng model, không làm chế độ chặt. Bằng chứng trong code:

- **RapidOCR, YuNet:** trong `runtime_v2.load_helpers`, `checked_file(...)` chạy trên từng file trước khi tạo `RapidOCR(...)` hoặc `cv2.FaceDetectorYN.create(...)`. Hash sai thì raise, không có object helper nào được tạo.
  - Các file này cũng đã được kiểm lúc ghi, trong `prepare_runtime`.
- **CLIP:** `fast_load` chỉ trả helpers (CLIP, OCR, YuNet) cho engine sau khi `clip_verified` đã đạt. Engine chỉ nhận helpers qua giá trị trả về đó.
- **Qwen:** worker là một `DeferredQwen`. Nó chỉ dùng được sau khi load xong và toàn bộ hash (gồm Qwen) đã đạt (`start_deferred(after=…)`). Hash sai thì mọi lần gọi đều raise.

Test `tests/perf/test_rc28_hash_before_use.py` (4 test):

- Chạy `fast_load` / `load_helpers` / `start_deferred` thật với thư viện giả, trong đó hash cố ý chậm hơn load.
- Kiểm thứ tự sự kiện: hash → tạo model → giao cho engine, và Qwen load → hash → dùng.
- Kiểm hai trường hợp CLIP sai hash và Qwen sai hash.
- **Kiểm đột biến:** khi tắt chốt `clip_verified`, 2 test fail.

Telemetry thật [đo n=5]:

- Dòng khách đầu tiên bắt đầu lúc 20.324. Lúc này hash CLIP (xong khoảng 7.3) và kiểm scope đều đã xong.
- Qwen chỉ được dùng sau 28.771. Hash Qwen xong lúc 25.182.

### 3.3 Biên dịch sẵn launcher Triton vào image (chỉ đánh giá, chưa làm)

**Đo được:**

- 8 lần build launcher (gcc), tổng 2.35 s [2.334–2.566] mỗi run lạnh.
- Đây là mức tiết kiệm **tối đa**: khoảng 3.4 % của spawn → COMPLETED (68.37 s).
- 7 "file native mới" trong batch đầu là nhóm khác: kernel/launcher ghi vào cache.
- Batch đầu dài 17.13 s chủ yếu là **chờ Qwen** (8.48 s), không phải launcher.

**Khả thi:** có.

- Launcher là mã host (C gọi `libcuda`). Nó phụ thuộc phiên bản Python, Triton và header CUDA, nhưng **không phụ thuộc sm_89**.
- Triton tìm launcher theo hash của mã C sinh ra, trong `TRITON_CACHE_DIR`.

**Cách làm:**

1. Ghi lại các signature launcher từ một run staging (telemetry đã có `LauncherProbe`).
2. Thêm bước build image. Bước này gọi hàm sinh mã và biên dịch của đúng phiên bản Triton đã pin, rồi lưu kết quả vào một thư mục chỉ đọc trong image (không qua Volume).
3. Lúc khởi động, seed thư mục đó vào cache riêng của worker.

**Fallback:**

- Khóa cache là hash nội dung, nên nếu không khớp (đổi Triton, Python hay signature) thì Triton tự biên dịch như hiện nay.
- Kết quả không đổi; chỉ mất lợi ích tốc độ.
- Telemetry `launcher_builds` cho biết có khớp hay không, và có thể thêm test staging với điều kiện `launcher_builds == 0`.

**Công sức:** 1–2 ngày dev, cộng 1 lần kiểm GPU trên staging (khoảng 0.03 USD) [ước tính].

**Rủi ro:**

- Dùng API nội bộ của Triton (`make_launcher` / `compile_module_from_src`). API này đổi giữa các phiên bản, nên phải khóa bằng test khi nâng Triton.
- Lúc build image không có GPU và `libcuda`. Driver Triton khởi tạo thì cần GPU, nên phải gọi thẳng lớp biên dịch và link với stub `libcuda.so`.
- Thêm mã native vào image. Mã này do Modal build từ định nghĩa image đã pin, nên vẫn đúng quy tắc "Volume không cung cấp mã native".
- Thời gian build image tăng.

**Khuyến nghị:** ưu tiên thấp, vì lợi ích tối đa chỉ khoảng 2.35 s.

- Ứng viên lớn hơn là đường găng import transformers (7.76) + nạp Qwen (12.13).
- Hướng này cần thiết kế riêng và phải được PO duyệt, vì chạm vào cách nạp model.

### 3.4 `PC_FAST_CPU_THREADS`

- Giữ tắt mặc định. Số thread đo được ở mục 2.4.

### 3.5 `test_connection_expiry` flaky

**Nguyên nhân:** phụ thuộc **thời gian / lập lịch luồng**, không phụ thuộc thứ tự chạy test.

- `start_workspace_setup` khởi động luồng setup **trước** khi nhả kết nối.
- Khi máy tải nặng, luồng đó có thể chạy ngay và thấy trạng thái `CONNECTED`.
- Đây là lỗi thật của sản phẩm: setup có thể chạy khi vẫn đang kết nối, không chỉ là test flaky.

**Sửa (commit `4a4539d`):**

- Nhả kết nối trước khi tạo luồng.
- Nếu start bị từ chối, trả lại đúng kết nối cũ.

**Test hồi quy chắc chắn:**

- Ép luồng setup chạy đồng bộ.
- Trước khi sửa, test fail 100 % (`'CONNECTED' == 'DISCONNECTED'`). Sau khi sửa, test pass.

**Full suite chạy 3 lần liên tiếp ở `670d6c4`:**

- 942 passed, 2 skipped (256.59 s)
- 942 passed, 2 skipped (258.23 s)
- 942 passed, 2 skipped (253.95 s)

### 3.6 Lệnh shell fail trong báo cáo trước

| Lệnh | Vì sao fail | Ảnh hưởng |
|---|---|---|
| `ls -d …/scratchpad/code-a` (exit 1) | Kiểm bản export code RC.27 của giai đoạn trước; thư mục đó đã bị dọn. | Đã thay bằng `git archive 219f256` vào `RC28_RESEARCH/code-rc27`, đã kiểm fingerprint `997bf661…`. |
| `importlib.metadata.version('triton')` → PackageNotFoundError | Triton chỉ có trong image Modal, máy local không cài. | Không ảnh hưởng. |
| `python guard_dryrun2.py` → SyntaxError | Script nháp do sed sinh ra bị thừa dấu phẩy. | Đã sửa rồi chạy lại. Lần chạy đầu truyền `app_id=None`, lần sau dùng đúng app id. |
| Kiểm `transformers` trong torchenv → "No module named 'transformers'" | Venv test torch-CPU cố ý không cài transformers. | Không ảnh hưởng (test dùng fake). |
| `pair.sh` tải log (exit 1, FileNotFoundError) | Truyền đường dẫn dạng `/c/...` cho python Windows. | Đã đổi sang `C:/...`. Log s5-N-1 và s5-A-1 đã tải lại thủ công. |

**Lỗi mới phát hiện trong smoke và đã sửa:**

- **Triệu chứng:** Desktop RC.28 mất **76.23 s** để connect vào worker RC.27.
- **Nguyên nhân:** khi máy chưa có gợi ý worker đã nhớ (máy mới hoặc lần connect đầu), Desktop thử 14 fingerprint đã phát hành từ cũ nhất đến mới nhất. Tổng cộng là 16 probe, mỗi probe là một container lạnh khoảng 4.7 s.
- **Sửa (commit `4a4539d`):** thử từ mới nhất về cũ nhất. Worker RC.27 giờ cần 3 probe [test].
- Danh sách được chấp nhận không đổi.
- Máy của bạn đã có gợi ý từ lần trước nên không bị lỗi này. Máy sạch thì sẽ bị.

---

## 4. Đóng gói

### 4.1 Allowlist theo fingerprint đầy đủ

| | Fingerprint đầy đủ | Bundle | Vai trò |
|---|---|---|---|
| Worker RC.28 | `712edee498d64c7a80fbd99412f1aef39e1742c36b8c4765909ef5fac3ea243b` | `0b9e1d333c66292d26e602b97d6c43b4a977427e19d8fc85397c13b8c989101a` | worker hiện hành |
| Worker RC.27 (v21) | `997bf661a107c00877ee01dfd4557b63ef79ba1b875baa2a29c51e06939d1109` | `0b9e1d33…` | legacy |
| Worker RC.26 | `4cd1b489595ff1fbfd9b58bf2f7ff031fd4a2d13097f8291b22e8a27f55f399b` | `3b91e87f…` | legacy |

- Các fingerprint này được ghim trong `tests/ui/test_worker_legacy_compat.py` và `tests/ui/test_rc28_compat.py` (nay là `tests/ui/test_rc29_compat.py`, mục 00.3).
- `SHA256.json` của bản build ghi `worker_sha256`, `worker_bundle_sha256` và `release_profile=l4-v20`.

**Tương thích:**

| Cặp | Test tự động | Staging |
|---|---|---|
| Desktop RC.28 ↔ worker RC.28 | 1 probe gộp | s5-N-1..5 |
| Desktop RC.28 ↔ worker RC.27 (v21) | 3 probe, bundle `0b9e1d33` | s5-S-1, 0 dòng lệch |
| Desktop RC.28 ↔ worker RC.26 | test tự động | — |

### 4.2 Phiên bản và build (bản `670d6c4`, đã được thay bằng bản `20928da` ở mục 0.5)

- **Phiên bản:** `0.4.0-rc.28` (Windows `0.4.0.28`).
- **Bản build thử trước đó** (từ `1afcad6`, chưa nghiệm thu) đã được đổi tên, không xóa:
  - `runtime/r04-dist/0.4.0-rc.28-stale-1afcad6`
  - Đặt tên theo cùng quy ước với các bản `0.4.0-rc.27-stale-*`.
- Changelog: `RELEASE_NOTES_RC28.md`.

**Artifact bản `670d6c4`** (nay ở `dist\RC28-stale-670d6c4\` và `runtime/r04-dist/0.4.0-rc.28-stale-670d6c4`):

| File | Byte | SHA256 |
|---|---|---|
| `ProductClassifierV2-0.4.0-rc.28-x64-Setup.exe` | 21,901,598 | `eceb74fc816c12d88536f10c5d107f790c444c3580ab1b355f77c46e6c3efb11` |
| `ProductClassifierV2-0.4.0-rc.28-x64-Portable.zip` | 26,018,490 | `61f3a2b476a321309f256943dd2e47d78b938d62740b1239e0bef7d0d1b1436f` |
| `SHA256.json` | 1,332 | `48e976830269a4e81b4fb4b980bb64dc59edcddcb7b8ab7132bb739b28b6a524` |
| `ProductClassifierV2.exe` (trong payload) | 12,187,848 | `911d1f494a85d7521f190ac6dcd904c2e106f8b6fe50eb4a15df722ecd627d83` |
| `PAYLOAD-SHA256.txt` (SHA256 của 1,175 file trong payload) | — | `09a0b8356bb1bcdc1d5b3bbd3d46eea22713e8276241e63d7674e51ca1207aea` |
| `SHA256SUMS.txt` | — | sha256sum của Setup, Portable và SHA256.json |

- Bộ cài chưa ký số (`signed=false`), giống các RC trước.

### 4.3 Artifact RC.27 không đổi

- Hash 18 file trong `runtime/r04-dist/0.4.0-rc.27*` được lấy trước và sau khi build. `diff` không có khác biệt.
- Gồm:
  - Setup `4020e3ed…`
  - Portable `8cf8fc4a…`
  - SHA256.json `7ee4b802…`
- Hash lưu riêng, ngoài repo, tại `RC28_RESEARCH/rc27-artifacts-{before,after}.sha256`.

### 4.4 Smoke test (không deploy)

1. **Build:** exe frozen tự kiểm đạt. `-DesktopSmoke` đạt:
   - WebView2 edgechromium 159.0.4402.55
   - Demo COMPLETED
   - Upload 2 dòng
   - Đủ 5 kiểu export
   - Tải file về HTTP 200
2. **Portable giải nén ra thư mục tạm:** exe trùng hash `911d1f49…`, tự kiểm exit 0, smoke exit 0, kết quả giống bước 1.
3. **App đã cài:**
   - Chạy `Setup.exe /S` đè lên bản `0.4.0-rc.28` thử nghiệm đang cài trên máy này (exe cũ `96488293…`).
   - Sau khi cài:
     - exe `911d1f49…`
     - DisplayVersion `0.4.0-rc.28`
     - tự kiểm exit 0
     - smoke (thư mục dữ liệu tạm riêng) exit 0, Demo COMPLETED, đủ 5 export
   - Bộ cài giữ bản trước trong `app-backup`.
   - Không connect production, không deploy.

### 4.5 Commit (local, chưa push)

| Commit | Nội dung |
|---|---|
| `7491917` | fix(update-guard) |
| `a81bd32` | perf(worker) telemetry, CPU thread opt-in |
| `c9bbf53` | feat(desktop) Gửi → Hoàn tất |
| `4a4539d` | fix(desktop) nhả kết nối trước setup, probe worker mới nhất trước, test hash-trước-khi-dùng |
| `670d6c4` | test(release) tương thích theo fingerprint, worker trong SHA256.json |
| (commit tài liệu này) | chỉ docs, không đổi binary |

### 4.6 Kiểm thử

| Bộ test | Kết quả |
|---|---|
| Full suite, 3 lần liên tiếp tại `670d6c4` | 942 passed, 2 skipped, mỗi lần |
| Test RC.28 với torch thật (CPU venv: warm, fault, telemetry, hash-trước-khi-dùng) | 45 passed |

**Chưa chạy:**

- Cài trên máy sạch.
- Production.
- Hết hạn approval trong lúc job đang chạy trên Modal thật.

---

## 5. Kế hoạch deploy production (đã thực hiện: PO bấm Cập nhật AI, production lên v22 lúc 12:35 ngày 11/12/2026; kết quả ở mục 0.1)

### Điều kiện trước (go)

1. PO đồng ý bằng văn bản trong chat.
2. Không có job đang chạy hoặc tạm dừng.
3. Xử lý attempt `cd56d29f5e9f48b1/a1`. Guard sẽ báo `ATTEMPT_UNVERIFIED` cho attempt này. PO kiểm session local tương ứng, rồi xác nhận đã dừng trong hộp thoại.
   - Xác nhận chỉ có hiệu lực với đúng digest bằng chứng đó, và được ghi vào audit.
4. Ghi lại `modal app history pc-c05-r03-v1 --env main`. Phiên bản mới nhất phải là `v21`.

### Các bước

1. Cài `ProductClassifierV2-0.4.0-rc.28-x64-Setup.exe` (sha256 `eceb74fc…`). Máy này đã có sẵn bản này.
2. Mở app và bấm **Kết nối**. Worker v21 được chấp nhận (legacy), và app đề nghị **Cập nhật AI**.
3. Bấm **Cập nhật AI**. Thao tác này tạo deployment **v22** với:
   - worker `712edee4…`
   - profile `l4-v20` (deploy_config `2ea8e4474ebfed8676bd963065193cfe381e5c340ff5faf0414c6398e42e50ba`)
4. Kết nối lại. Không còn đề nghị cập nhật, và worker là worker hiện hành.
5. Chạy lại đúng 21 dòng 600–620.

### Tiêu chí go / no-go sau deploy

| Tiêu chí | Go | No-go |
|---|---|---|
| Kết quả 21 dòng so với `3ea24d65` (status, classification, confidence, needs_review) | Giống hệt 21/21 | Lệch bất kỳ dòng nào |
| Trạng thái job | COMPLETED, 0 FAILED | FAILED/PARTIAL không do media |
| Elapsed worker | ≤ 55 s (trần staging RC.27 là 55.16) | > 60 s ở 2 lần liên tiếp |
| Log | Có `PC_SETUP_STEPS` và dòng "Gửi → Hoàn tất" | Thiếu |

### Quay lui về v21

Chỉ làm khi không có job đang chạy. Chạy bằng tài khoản Modal có quyền deploy, CLI 1.6.4:

```
modal app rollback pc-c05-r03-v1 v21 --env main
modal app history pc-c05-r03-v1 --env main   # phiên bản mới (v23) phải là bản sao của v21
```

- Desktop RC.28 vẫn làm việc với worker v21. Đã kiểm bằng test và trên staging (s5-S-1).
- Job tạo trên v22 vẫn tiếp tục được trên v21, vì job bundle giống nhau (`0b9e1d33…`).
- Cập nhật AI chỉ deploy lại app (không đổi Secret, Dict hay Volume), nên rollback app là đủ.
- **Cách thay thế:** cài lại bộ cài RC.27 (`219f256`, Setup `4020e3ed…`), rồi bấm Cập nhật AI.

---

## 6. Rủi ro còn lại

1. **Mẫu đo nhỏ:** staging n=5 (RC.28, RC.27) và n=3 (RC.26).
   - Production có thể khác. Ví dụ: RC.26 trên staging chậm hơn phiên production n=1 của chính nó.
   - Thời gian chờ L4 do Modal quyết định. Từng đo được trên 300 s ở giai đoạn trước.
2. **Kiểm thử chưa đầy đủ:**
   - Chưa cài trên máy sạch. App chỉ được cài đè trên máy dev.
   - Chưa thử approval hết hạn trong lúc job đang chạy trên Modal thật.
3. **Attempt `cd56…/a1` trên production:** PO đã xác nhận khi lên v22. Từ bản `20928da`, attempt này được tự đối soát (quá hạn, Modal không còn biết call).
4. **Billing:** số giờ 05 UTC có thể tăng thêm chút ít. Tổng bước 4 hiện là 0.321227 USD.
5. **Ký số:** bộ cài chưa ký. Windows SmartScreen có thể cảnh báo.
6. **Mã dò legacy:** sửa thứ tự probe làm thay đổi đường dò worker legacy. Danh sách chấp nhận không đổi [test], nhưng chưa đo lại connect trên Modal thật sau khi sửa.
7. **Tài liệu cũ:** `docs/RC28_PERFORMANCE_RESEARCH_VI.md` (mục 16–22) so với bộ R21 (input `c12813ec…`), khác bộ 21 dòng 600–620 ở đây. Đừng trộn số của hai bộ.
