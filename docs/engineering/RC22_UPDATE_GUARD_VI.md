# RC.22 · Sửa guard Cập nhật AI

Kiểm chỉ đọc ngày 03/12/2026 trên `van21727 / main / pc-c05-r03-v1` (deployment v7): AppList `n_running_tasks=0`; `check_connection_scope`, `run_gpu`, `run_background` đều backlog 0, runner 0, input đang chạy 0. Không có tác vụ hay container nào giữ khóa ở trạng thái nghỉ.

## Nguyên nhân
Guard chạy ngay sau lệnh thăm dò scope. Probe CPU là `single_use_containers=True` nên container của chính nó còn nằm trong AppList khi đang tắt, còn số runner của Modal không tính nó. Điều kiện RC.21 `n_running_tasks > tổng runner` luôn đúng trong vài giây đó và báo "unaccounted container". Test RC.21 giả lập probe được tính runner nên không bắt được.

## Sửa
`_assert_update_idle` (modal_onboarding.py): backlog hoặc input đang chạy vẫn chặn ngay. Nếu chỉ còn container, chờ tối đa 60 giây (poll 3 giây) cho container thoát; hết hạn vẫn chặn, báo số container. Đối soát Dict/Volume/PARTIAL/call không đổi. Không tắt guard, không xóa job, không deploy hay chạy GPU. Recovery 140 MiB, model, policy, fingerprint giữ nguyên.

Test: `tests/ui/test_modal_update_flow.py` thêm ca container probe nằm lại rồi thoát (đạt) và ca container không thoát (vẫn chặn).
