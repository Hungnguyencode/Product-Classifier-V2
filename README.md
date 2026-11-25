# Product Classifier V2 — Foundation v0.1
Ngày: 2026-11-25 | Trạng thái: bản nền tảng chờ Product Owner duyệt. Không phải codebase đã chạy.

## Bắt đầu
1. Giải nén bộ này vào repository local mới hoặc repository V2 đã được xác nhận. Không ghi đè file hiện hữu chưa review.
2. Đặt 9 file từ `New folder.zip` vào `legacy/private/` (giữ nguyên tên, không sửa). File `download` là JSON notebook dù không có đuôi .ipynb. Kiểm tra SHA-256 theo `evidence/SOURCE_MANIFEST.json`.
3. Đọc `PROJECT_SPEC.md`, `CLASSIFICATION_POLICY.md`, `ACCEPTANCE_CRITERIA.md`, `AGENTS.md`; xác nhận Phase 0.
4. Tạo branch `audit/legacy-pipeline` cho Codex; gửi `agent_tasks/CODEX_C01.md`. Tạo branch/worktree `research/test-fixtures` cho Antigravity; gửi `agent_tasks/ANTIGRAVITY_A01.md`. Cả hai bắt đầu từ cùng commit đã duyệt.
5. Gửi lại báo cáo, test log và diff/commit. Chưa merge hoặc triển khai UI/GPU thật trước gate audit.

## Cấu trúc mục tiêu (chưa tạo implementation)
```text
product-classifier-v2/
  AGENTS.md, PROJECT_SPEC.md, CLASSIFICATION_POLICY.md
  ARCHITECTURE.md, TASK_BOARD.md, ACCEPTANCE_CRITERIA.md
  BENCHMARK_BASELINE.md, DECISION_LOG.md, HANDOFF.md
  docs/                       # audit và quyết định thiết kế
  agent_tasks/                # prompt có phạm vi rõ
  evidence/                   # manifest và bằng chứng đã khử nhạy cảm
  legacy/private/             # nguồn gốc, không commit
  src/product_classifier/     # engine, policy, io, jobs, backends, ui (tương lai)
  tests/                     # unit, regression, integration, performance (tương lai)
  runtime/                   # SQLite, cache, outputs; không commit
```
Bộ tài liệu không đính kèm CSV, artwork, checkpoint hoặc notebook gốc để tránh nhân bản dữ liệu công ty. Không đưa chúng lên GitHub/cloud nếu chưa có quyền. `.gitignore` chỉ là lớp bảo vệ bổ sung; kiểm tra staging trước commit. Không có code model, chưa tải model, chưa chạy GPU.
