"""Vietnamese messages that the client authors for the operator and that must reach the screen unchanged.

``ui_backend.humanize_error_vi`` replaces unknown technical text with a generic "technical error". Messages that
tell the operator exactly what to do next are listed here once, raised from one place and passed through as is
(no URL, path, credential or customer data is ever part of them). Client side only: not a worker module.
"""

WORKER_BUNDLE_MISMATCH = ("Phiên này được chuẩn bị bằng mã worker khác với worker đang chạy trên Modal. "
                          "Hãy Cập nhật AI hoặc tạo lại phiên bằng đúng bản ứng dụng.")
WORKER_UPDATE_REQUIRED = "Worker Modal cần cập nhật trước khi gửi phiên mới. Chọn Cập nhật AI."
EMPTY_CHECKPOINT_OLD_WORKER = (
    "Phiên đã dừng trước khi model được nạp nên chưa có kết quả nào, và worker Modal hiện tại là bản rất cũ "
    "chưa tiếp tục được từ trạng thái này. Hãy chọn Bỏ phiên (kết quả đã lưu vẫn được giữ), rồi Cập nhật AI "
    "và chạy lại từ cùng tệp.")
JOB_ABANDONED = ("Phiên này đã được bỏ nên không thể tiếp tục. Kết quả đã lưu vẫn còn nguyên; "
                 "hãy tạo phiên mới từ cùng tệp, hoặc Mở lại phiên nếu bạn bỏ nhầm.")
ABANDON_CONFIRMATION_REQUIRED = "Cần nhập đúng mã phiên để xác nhận bỏ phiên."
ABANDON_NOT_ALLOWED = ("Chỉ bỏ được phiên đã dừng và đã có kết quả được xác minh. "
                       "Phiên đang chạy hoặc chưa rõ trạng thái phải được Theo dõi trước.")
REOPEN_NOT_ALLOWED = "Phiên này chưa bị bỏ nên không cần mở lại."
MEDIA_POLICY_UPDATE_REQUIRED = (
    "Phạm vi AI của tài khoản này chưa bật nguồn ảnh. Owner/Manager vào Cài đặt và nhấn Cập nhật AI (hoặc Thiết lập AI "
    "nếu worker đã là bản mới nhất) để bật nguồn ảnh HTTPS công khai, rồi gửi lại. Chưa có dữ liệu nào được gửi."
)
PUBLIC_POLICY_NEEDS_CURRENT_WORKER = (
    "Worker AI trên Modal là phiên bản cũ, chưa hỗ trợ chế độ nguồn ảnh HTTPS công khai: mọi ảnh sẽ bị chặn. "
    "Owner/Manager bấm Cập nhật AI trong Cài đặt rồi gửi lại. Chưa có dữ liệu nào được gửi."
)
APPROVAL_EXPIRED_OBSERVE_ONLY = (
    "Phê duyệt dùng AI của tài khoản này đã hết hạn. Kết nối hiện tại chỉ để theo dõi và tải kết quả của phiên đã "
    "gửi; không gửi phiên mới và không tiếp tục phiên. Owner/Manager nhấn Thiết lập AI để gia hạn 7 ngày, rồi "
    "Tiếp tục phiên (checkpoint được giữ nguyên).")
RENEWAL_KEEPS_PAUSED_SCOPE = (
    "Có phiên đang tạm dừng ({job}). Gia hạn lúc này giữ nguyên nguồn ảnh và worker của phiên đó để phiên Tiếp "
    "tục được; không đổi được nguồn ảnh hay cập nhật worker. Hãy bỏ tệp vừa nhập rồi gia hạn, hoặc Tiếp tục/Bỏ "
    "phiên trước.")
RESUMABLE_JOB_LOCKED = ("Có phiên đang tạm dừng ({job}). Hãy Tiếp tục để hoàn tất, hoặc Bỏ phiên "
                        "(kết quả đã lưu được giữ lại), rồi mới Cập nhật AI hoặc đổi tài khoản.")

# Prefixes that identify a client-authored message (the text may be followed by extra detail).
USER_FACING_PREFIXES = (
    WORKER_BUNDLE_MISMATCH, WORKER_UPDATE_REQUIRED, EMPTY_CHECKPOINT_OLD_WORKER, JOB_ABANDONED,
    ABANDON_CONFIRMATION_REQUIRED, ABANDON_NOT_ALLOWED, REOPEN_NOT_ALLOWED,
    RESUMABLE_JOB_LOCKED.split("{job}")[0], APPROVAL_EXPIRED_OBSERVE_ONLY, RENEWAL_KEEPS_PAUSED_SCOPE.split("{job}")[0],
)


def is_user_facing(text):
    return isinstance(text, str) and text.strip().startswith(USER_FACING_PREFIXES)
