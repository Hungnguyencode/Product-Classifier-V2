(function () {
  "use strict";

  const VIEW_META = {
    dashboard: {
      title: "Tổng quan",
      subtitle: "Theo dõi phiên phân loại, phân bổ kết quả và tiến độ đã xác minh."
    },
    new: {
      title: "Phân loại mới",
      subtitle: "Nhập CSV/XLSX, chọn bảng tính, khớp cột, chọn khoảng dòng và bắt đầu."
    },
    processing: {
      title: "Đang xử lý",
      subtitle: "Theo dõi trạng thái phiên từ điểm lưu tiến độ đã xác minh."
    },
    history: {
      title: "Lịch sử phiên",
      subtitle: "Tra cứu phiên lưu cục bộ, xem lại kết quả ngoại tuyến hoặc tiếp tục phiên tạm dừng."
    },
    results: {
      title: "Kết quả chi tiết",
      subtitle: "Lọc PER, FIX, FAILED, cờ ưu tiên rà soát và xem chi tiết từng sản phẩm."
    },
    exports: {
      title: "Trung tâm xuất tệp",
      subtitle: "Tải 5 tệp chuẩn Excel và CSV, bảo toàn dữ liệu gốc và trung hòa công thức."
    },
    settings: {
      title: "Cài đặt & Kết nối",
      subtitle: "Giao diện Sáng/Tối, quản lý kết nối Cloud và quản trị kỹ thuật."
    }
  };

  const STATE_LABELS_VI = {
    VALIDATED: "Hợp lệ",
    PREPARED: "Đã chuẩn bị",
    STARTING: "Đang khởi tạo",
    SUBMITTING: "Đang gửi phiên",
    QUEUED: "Đang chờ hàng đợi",
    RUNNING: "Đang xử lý",
    OUTPUT_READY: "Đã có kết quả",
    PARTIAL: "Hoàn tất một phần",
    INTERRUPTED: "Tạm dừng",
    COMPLETED: "Hoàn tất",
    FAILED: "Lỗi xử lý",
    CANCELLED: "Đã hủy",
    UNKNOWN: "Chưa xác định",
    INVALID: "Tệp không hợp lệ"
  };

  const MODAL_ERROR_VI = {
    INVALID_PROFILE_CONFIG: "Tệp cấu hình hồ sơ Modal (modal-profiles.json) không hợp lệ. Vui lòng liên hệ IT kiểm tra.",
    UNKNOWN_PROFILE: "Hồ sơ Modal đã chọn không tồn tại trong cấu hình IT.",
    MISSING_CREDENTIALS: "Thiếu tệp chứng thực của hồ sơ đã chọn. Vui lòng liên hệ IT cấp phát đúng kênh bảo mật.",
    INVALID_CREDENTIALS: "Tệp chứng thực của hồ sơ không đúng định dạng yêu cầu.",
    AUTHENTICATION_FAILED: "Modal từ chối token của hồ sơ này (token sai, đã bị thu hồi hoặc hết hạn). Đăng nhập lại Modal để tạo token mới hoặc nhờ IT cấp lại. Lịch sử phiên được giữ nguyên.",
    NETWORK_UNAVAILABLE: "Không kết nối được tới máy chủ Modal (mạng, proxy, tường lửa hoặc Modal đang gián đoạn). Kiểm tra Internet rồi bấm Kết nối lại. Hồ sơ và token không bị thay đổi.",
    WORKSPACE_MISMATCH: "Workspace thực tế trên Modal không khớp với workspace khai báo trong hồ sơ.",
    DEPLOYMENT_UNAVAILABLE: "Ứng dụng AI trên workspace và môi trường đích chưa sẵn sàng hoặc chưa triển khai.",
    DEPLOYMENT_CHANGED: "Phiên bản triển khai trên Modal đã thay đổi so với lúc kết nối. Hãy ngắt và kết nối lại khi không có phiên chạy.",
    SCOPE_MISMATCH: "Phạm vi phê duyệt phía máy chủ Modal không khớp hồ sơ cục bộ.",
    APPROVAL_EXPIRED: "Phê duyệt dùng AI của hồ sơ này đã hết hạn (mỗi lần xác nhận có hiệu lực 7 ngày). Token Modal không bị ảnh hưởng. Owner hoặc Manager của workspace nhấn Thiết lập AI để gia hạn; không cần nhập tệp.",
    PROFILE_CHANGED: "Hồ sơ hoặc chứng thực cục bộ đã thay đổi kể từ lúc kết nối.",
    UNSUPPORTED_SDK_CONFIG: "Cấu hình Modal SDK cục bộ không đúng phiên bản hoặc endpoint chính thức.",
    CONNECTION_CHECK_FAILED: "Không thể xác minh kết nối hiện tại với máy chủ Modal.",
    INVALID_CONNECTION_REQUEST: "Yêu cầu thay đổi kết nối không hợp lệ.",
    JOB_ACTIVE_OR_UNKNOWN: "Đang có phiên hoạt động hoặc chưa xác định (UNKNOWN). Theo dõi phiên đến khi đồng bộ xong rồi thử lại; không đổi, ngắt kết nối hay thiết lập lại trong lúc này.",
    DISCONNECTED: "Hiện chưa kết nối hồ sơ Modal nào.",
    CONNECTION_BUSY: "Đang có thao tác kết nối khác xử lý. Vui lòng đợi hoàn tất.",
    RECONNECTING: "Ứng dụng đang tự kết nối lại tài khoản Modal đã lưu. Vui lòng đợi vài giây.",
    RESTORE_FAILED: "Không tự kết nối lại được tài khoản Modal đã lưu.",
    UNAVAILABLE: "Chế độ máy chủ hiện tại không hỗ trợ quản lý kết nối Modal động.",
    RAW_CREDENTIALS_FORBIDDEN_IN_BROWSER_API: "Bị chặn vì lý do bảo mật: không được gửi token bí mật hoặc mật khẩu qua API trình duyệt.",
    PROFILE_ALREADY_EXISTS: "Tên hồ sơ này đã tồn tại. Vui lòng chọn tên hồ sơ khác.",
    PROFILE_IN_USE: "Hồ sơ đang được kết nối. Vui lòng ngắt kết nối trước khi chỉnh sửa.",
    DELETE_CONFIRMATION_REQUIRED: "Vui lòng nhập chính xác tên hồ sơ để xác nhận xóa cục bộ.",
    ADMIN_CONFIRMATION_REQUIRED: "Cần quản trị viên đánh dấu xác nhận quyền/chi phí và nhập chính xác tên workspace trước khi triển khai.",
    NATIVE_DIALOG_UNAVAILABLE: "Cửa sổ nhập chứng thực cục bộ chỉ khả dụng khi chạy từ ứng dụng Windows Desktop (ProductClassifierV2.exe).",
    ENVIRONMENT_CREATE_UNSUPPORTED: "Gói Modal hiện tại không cho phép tạo environment mới (Modal Starter mặc định dùng environment 'main'). Hãy đổi environment sang 'main' hoặc nâng cấp gói.",
    SCOPE_SECRET_SETUP_FAILED: "Không thể tạo hoặc cập nhật Secret phạm vi (<app>-scope) trên workspace Modal.",
    DEPLOY_FAILED: "Triển khai ứng dụng AI lên Modal thất bại. Kiểm tra quyền triển khai và trạng thái tài khoản Modal.",
    PREFLIGHT_FAILED: "Khởi tạo bộ nhớ đệm 4 mô hình (preflight GPU T4) thất bại hoặc bị từ chối. Kiểm tra hạn mức GPU và nhật ký Modal.",
    SETUP_BUSY: "Đang có một tiến trình thiết lập hạ tầng khác đang chạy. Vui lòng chờ hoàn tất.",
    AUTH_CANCELLED: "Đã hủy phiên đăng nhập Modal qua trình duyệt.",
    BROWSER_AUTH_FAILED: "Đăng nhập Modal qua trình duyệt không thành công. Thử lại hoặc dùng cửa sổ chứng thực cục bộ.",
    APPROVAL_REQUIRED: "Hồ sơ này chưa được phê duyệt dùng AI. Owner hoặc Manager của workspace nhấn Thiết lập AI để xác nhận.",
    MEDIA_SCOPE_REQUIRED: "Tệp này có nguồn ảnh HTTPS chưa được xác nhận. Owner/Manager tick xác nhận trong hộp thoại Thiết lập AI; ứng dụng tự kết nối lại sau đó, rồi bạn nhấn chạy lại.",
    WORKSPACE_ADMIN_REQUIRED: "Cần tài khoản Owner hoặc Manager của workspace trên Modal.",
    INVALID_SCOPE_SOURCES: "Nguồn ảnh trong tệp không hợp lệ.",
    MULTIPLE_AI_DEPLOYMENTS: "Workspace có nhiều ứng dụng AI. Chọn đích trong Nâng cao.",
    INCOMPATIBLE_DEPLOYMENT: "Đích đang có ứng dụng không tương thích. Kiểm tra trong Nâng cao.",
    RESUMABLE_JOB_SCOPE_LOCKED: "Có phiên đang tạm dừng. Gia hạn phê duyệt vẫn làm được và giữ nguyên nguồn ảnh, worker của phiên; muốn đổi nguồn ảnh, đổi tài khoản hoặc Cập nhật AI thì Tiếp tục hoặc Bỏ phiên trước (kết quả đã lưu được giữ lại).",
    SETUP_REQUIRED: "Workspace này chưa có hạ tầng AI. Nhấn Thiết lập AI để cài đặt tự động.",
    WORKER_VERSION_MISMATCH: "Worker AI trên Modal là phiên bản khác với ứng dụng này. Bấm Cập nhật AI khi không có phiên đang chạy hoặc tạm dừng. Lịch sử phiên vẫn xem được.",
    UPDATE_ACTIVITY_UNKNOWN: "Chưa xác minh được các lượt trên Modal. Đối soát trước khi cập nhật.",
    ATTEMPT_UNVERIFIED: "Đã đối soát với Modal nhưng chưa xác định được một số lần chạy cũ đã dừng hay chưa. Chưa có gì được triển khai. Nếu chắc chắn không còn phiên nào đang chạy, Owner/Manager có thể bấm Xác nhận đã dừng.",
    UPDATE_NOT_REQUIRED: "Kiểm tra kết nối lại để xác nhận phiên bản hiện tại.",
  };

  const FIELD_META = [
    { key: "provider", label: "Nhà cung cấp", required: true },
    { key: "title", label: "Tiêu đề sản phẩm", required: true },
    { key: "product_type", label: "Loại sản phẩm", required: true },
    { key: "size", label: "Kích thước", required: true },
    { key: "designs", label: "Đường dẫn thiết kế", required: false, media: true },
    { key: "thumbnail", label: "Ảnh thu nhỏ", required: false, media: true }
  ];

  const EVIDENCE_DESC_VI = {
    personal_photo: "Có ảnh chụp người thật mang tính cá nhân trên vùng in.",
    personal_text: "Có tên riêng, họ gia đình hoặc thông điệp cá nhân hóa cụ thể.",
    personal_collage: "Bố cục ghép ảnh kỷ niệm / gia đình mang tính cá nhân.",
    personal_subject: "Chủ thể cá nhân hóa kèm ngữ cảnh cá nhân.",
    commercial_art: "Đồ họa thương mại hoặc thiết kế cố định, không có dấu hiệu cá nhân.",
    generic_design: "Thiết kế mẫu chung, họa tiết lặp, phong cảnh hoặc chữ chung.",
    ambiguous: "Bằng chứng chưa rõ ràng — hệ thống gắn cờ ưu tiên rà soát.",
    V2_PERSONAL_PHOTO: "Bằng chứng ảnh chụp cá nhân.",
    V2_PERSONAL_NAME: "Bằng chứng tên riêng cá nhân hóa.",
    V2_GENERIC_ART: "Đồ họa thương mại / thiết kế cố định.",
    V2_GENERIC_TYPOGRAPHY: "Chữ trang trí chung, không mang dấu hiệu cá nhân.",
    V2_REVIEW_AMBIGUOUS: "Trường hợp nhập nhằng, nên ưu tiên kiểm tra.",
    MEDIA_UNREACHABLE: "Không truy cập hoặc tải được tệp ảnh sản phẩm.",
    NO_DECODABLE_MEDIA: "Không giải mã được bất kỳ ảnh thiết kế hay ảnh thu nhỏ nào.",
    NO_VALID_INFERENCE: "Mô hình không trả về kết quả hợp lệ.",
    MEDIA_ERROR: "Có ít nhất một đường dẫn ảnh gặp lỗi khi tải hoặc giải mã."
  };

  const PRIMARY_EXPORT_SPECS = [
    {
      key: "combined_xlsx",
      filename: "Combined.xlsx",
      title: "Sổ tính Excel tổng hợp (Khuyến nghị)",
      badgeClass: "badge-teal",
      featured: true,
      desc: "Mở trực tiếp bằng Microsoft Excel: giữ đủ cột gốc, tô màu PER/FIX/FAILED, định dạng % và bảo vệ chống công thức."
    },
    {
      key: "combined_csv",
      filename: "Combined.csv",
      title: "Tệp CSV tổng hợp",
      badgeClass: "badge-teal",
      featured: true,
      desc: "Toàn bộ sản phẩm theo thứ tự gốc (UTF-8 BOM, phân tách bằng dấu ;, trung hòa ký tự công thức đầu ô)."
    }
  ];

  const SECONDARY_EXPORT_SPECS = [
    {
      key: "personalized_csv",
      filename: "Personalized.csv",
      title: "Nhóm Cá nhân hóa (PER)",
      badgeClass: "badge-per",
      desc: "Chỉ gồm các dòng phân loại PER cùng thông tin gốc và điểm tin cậy."
    },
    {
      key: "fixed_csv",
      filename: "Fixed.csv",
      title: "Nhóm Cố định (FIX)",
      badgeClass: "badge-fix",
      desc: "Chỉ gồm các dòng thiết kế cố định FIX theo đúng thứ tự nguồn."
    },
    {
      key: "failed_csv",
      filename: "Failed.csv",
      title: "Nhóm Lỗi xử lý (FAILED)",
      badgeClass: "badge-fail",
      desc: "Các dòng lỗi kỹ thuật (ảnh hỏng/không tải được); cột phân loại để trống."
    }
  ];

  // --- Separated Application State ---
  const state = {
    view: "dashboard",
    theme: "dark",
    dashScope: "auto", // "auto" | "real" | "demo" | "all"
    config: null,
    submitting: false,
    modalConnection: {
      supported: null, // null (unknown) | true (managed API) | false (404 legacy)
      state: "DISCONNECTED",
      profiles: [],
      profile_id: null,
      binding: null,
      error: null,
      busy: false,
      lastMessage: "",
      native_credential_supported: false
    },
    modalOnboarding: {
      addOpen: false,
      adminCfgOpen: false,
      setupOpen: false,
      deleteOpen: false,
      inspecting: false,
      authFlow: null,
      authTimer: null,
      inspection: null,
      setupJob: null,
      setupTimer: null
    },
    importDraft: {
      filename: "",
      content_b64: "",
      sizeBytes: 0,
      inspect: null,
      sheet: null,
      mapping: {},
      rangeMode: "all",
      startRow: 1,
      endRow: 1,
      validated: null,
      error: ""
    },
    viewedJob: {
      mode: null,
      jobId: null,
      data: null,
      results: null,
      resultsSelection: null,
      resultsError: "",
      selectedRowIndex: null,
      filter: "ALL",
      search: ""
    },
    engineJobs: [],
    demoJobs: [],
    c03JobId: null,
    c03Timer: null,
    pollTimer: null
  };

  // --- Utilities ---
  const $ = (id) => document.getElementById(id);
  let draftRevision = 0;
  let resultRevision = 0;

  function invalidateDraft() {
    state.importDraft.validated = null;
    const prev = $("draftPreviewCard");
    if (prev) prev.classList.add("hidden");
    updateStartButtonsAvailability();
    return ++draftRevision;
  }

  function escapeHtml(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function arrayBufferToBase64(buffer) {
    const bytes = new Uint8Array(buffer);
    const chunkSize = 0x8000;
    let binary = "";
    for (let i = 0; i < bytes.length; i += chunkSize) {
      binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunkSize));
    }
    return btoa(binary);
  }

  function showToast(message, kind) {
    const container = $("toastContainer");
    if (!container) return;
    const node = document.createElement("div");
    node.className = "toast" + (kind ? " " + kind : "");
    node.textContent = message;
    container.appendChild(node);
    setTimeout(() => {
      node.remove();
    }, 4200);
  }

  function formatBytes(bytes) {
    if (typeof bytes !== "number" || !isFinite(bytes) || bytes <= 0) return "";
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KiB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MiB`;
  }

  // F13: Format ONLY real persisted timestamps; never fabricate when absent or invalid
  function formatTimestampVi(isoStr) {
    if (!isoStr || typeof isoStr !== "string") return "—";
    const d = new Date(isoStr);
    if (isNaN(d.getTime())) return "—";
    const pad = (n) => String(n).padStart(2, "0");
    return `${pad(d.getDate())}/${pad(d.getMonth() + 1)}/${d.getFullYear()} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }

  function formatModalError(code) {
    if (!code) return "";
    return MODAL_ERROR_VI[code] || `Lỗi kết nối Modal (${code}).`;
  }

  function formatStateVi(st, remoteState) {
    if (!st) return "—";
    const vi = STATE_LABELS_VI[st] || st;
    if (remoteState && remoteState !== st && remoteState !== "COMPLETED") {
      return `${vi} (${STATE_LABELS_VI[remoteState] || remoteState})`;
    }
    return vi;
  }

  function formatStateHtml(st, remoteState) {
    if (!st) return "—";
    const vi = STATE_LABELS_VI[st] || st;
    const code = remoteState && remoteState !== st ? `${st} / ${remoteState}` : st;
    return `${escapeHtml(vi)}<span class="state-code">${escapeHtml(code)}</span>`;
  }

  function stateBadgeClass(st) {
    if (st === "COMPLETED") return "badge-per";
    if (st === "RUNNING" || st === "STARTING" || st === "QUEUED" || st === "OUTPUT_READY") return "badge-teal";
    if (st === "INTERRUPTED" || st === "PARTIAL" || st === "UNKNOWN") return "badge-warn";
    if (st === "FAILED" || st === "CANCELLED") return "badge-fail";
    return "";
  }

  function formatDuration(sec) {
    if (typeof sec !== "number" || !isFinite(sec) || sec < 0) return "0.0s";
    if (sec < 60) return `${sec.toFixed(1)}s`;
    const mins = Math.floor(sec / 60);
    const rem = Math.round(sec % 60);
    return `${mins}p ${rem}s`;
  }

  function jobDuration(job) {
    const isDemo = job.mode === "demo" || job.is_demo;
    const seconds = isDemo ? job.elapsed_seconds : job.attempt_elapsed_seconds;
    const attempt = job.verified_attempt;
    const label = isDemo
      ? "Thời gian giả lập"
      : `Thời gian lượt${attempt != null ? ` #${attempt}` : ""} đã xác minh`;
    return { label, value: typeof seconds === "number" ? formatDuration(seconds) : "—" };
  }

  function formatProviderLabel(job) {
    if (!job) return "—";
    if (job.mode === "demo" || job.is_demo) return "Thử nghiệm (Giả lập)";
    const p = (job.provider || "").toLowerCase();
    if (p === "modal") {
      const ws = job.modal_connection && job.modal_connection.workspace;
      return ws ? `AI thật · Modal (${ws})` : "AI thật · Modal";
    }
    if (p === "kaggle") return "AI thật · Kaggle";
    return p || "Chưa xác định";
  }

  function formatSelectionRange(sel, rowCount) {
    if (!sel) return rowCount != null ? `Toàn bộ (${rowCount} dòng)` : "Toàn bộ tệp";
    const parts = [];
    if (sel.sheet) parts.push(`Sheet "${sel.sheet}"`);
    if (sel.start_row != null && sel.end_row != null) {
      parts.push(`dòng ${sel.start_row}–${sel.end_row}`);
    }
    return parts.join(" · ") || `Toàn bộ (${rowCount || 0} dòng)`;
  }

  function allHistoryJobs() {
    const merged = [...state.engineJobs, ...state.demoJobs];
    merged.sort((a, b) => String(b.created_at || "").localeCompare(String(a.created_at || "")));
    return merged;
  }

  function hasActiveOrUnknownEngineJob() {
    return state.engineJobs.some((j) => ["STARTING", "RUNNING", "UNKNOWN"].includes(j.state));
  }

  // Task 3: Check whether a paused Modal job matches the currently verified workspace binding
  function modalResumeCheck(job) {
    if (!job || job.mode === "demo" || job.is_demo) return { allowed: false, reason: "" };
    if (job.state !== "INTERRUPTED") return { allowed: false, reason: "" };
    if (job.abandoned) return { allowed: false, reason: "Phiên này đã được bỏ. Kết quả đã lưu vẫn còn; chọn Mở lại phiên nếu bạn bỏ nhầm." };
    const mc = state.modalConnection;
    if (mc.supported !== true || (job.provider || "").toLowerCase() !== "modal") {
      return { allowed: true, reason: "" };
    }
    const jobBinding = job.modal_connection;
    if (!jobBinding || !jobBinding.workspace) {
      return {
        allowed: false,
        reason: "Phiên lịch sử này không lưu ràng buộc workspace — chỉ xem kết quả cục bộ, không thể tiếp tục."
      };
    }
    if (mc.state !== "CONNECTED" || !mc.binding) {
      return {
        allowed: false,
        reason: `Cần kết nối lại đúng hồ sơ Modal thuộc workspace "${jobBinding.workspace}" để tiếp tục phiên.`
      };
    }
    const cur = mc.binding;
    const sameBinding =
      cur.workspace === jobBinding.workspace &&
      cur.environment === jobBinding.environment &&
      cur.app === jobBinding.app &&
      cur.app_id === jobBinding.app_id &&
      cur.deployment_version === jobBinding.deployment_version &&
      cur.function_id === jobBinding.function_id;
    if (!sameBinding) {
      return {
        allowed: false,
        reason: `Phiên thuộc workspace "${jobBinding.workspace}" (${jobBinding.app}/${jobBinding.environment}), khác kết nối hiện tại "${cur.workspace}". Không cho phép tiếp tục qua workspace khác.`
      };
    }
    return { allowed: true, reason: "" };
  }

  function updateAdminDiag(info) {
    const el = $("adminDiagLog");
    if (el) el.textContent = JSON.stringify(info, null, 2);
  }

  function describeEvidence(reasonStr) {
    if (!reasonStr) return ["Không có mã bằng chứng bổ sung."];
    const parts = String(reasonStr).split(",").map((s) => s.trim()).filter(Boolean);
    if (!parts.length) return ["Không có mã bằng chứng bổ sung."];
    return parts.map((code) => EVIDENCE_DESC_VI[code] || code);
  }

  // --- Theme Management (F17 single toggle + Settings cards) ---
  function applyTheme(theme) {
    const safe = theme === "light" ? "light" : "dark";
    state.theme = safe;
    if (document.documentElement && document.documentElement.setAttribute) {
      document.documentElement.setAttribute("data-theme", safe);
    }
    try {
      localStorage.setItem("pcv2_theme", safe);
    } catch (_) {}
    const isDark = safe === "dark";
    const topIcon = $("topbarThemeIcon");
    const topLabel = $("topbarThemeLabel");
    if (topIcon) topIcon.textContent = isDark ? "☀" : "☾";
    if (topLabel) topLabel.textContent = isDark ? "Chế độ Sáng" : "Chế độ Tối";
    const cardDark = $("themeCardDark");
    const cardLight = $("themeCardLight");
    if (cardDark) cardDark.classList.toggle("active", isDark);
    if (cardLight) cardLight.classList.toggle("active", !isDark);
  }

  function initTheme() {
    let saved = "dark";
    try {
      const stored = localStorage.getItem("pcv2_theme");
      if (stored === "light" || stored === "dark") saved = stored;
    } catch (_) {}
    applyTheme(saved);
  }

  // --- Navigation ---
  function switchView(viewName) {
    if (!VIEW_META[viewName]) return;
    state.view = viewName;
    Object.keys(VIEW_META).forEach((key) => {
      const panel = $("view-" + key);
      const navBtn = $("nav-" + key);
      const active = key === viewName;
      if (panel) panel.classList.toggle("hidden", !active);
      if (navBtn) {
        navBtn.classList.toggle("active", active);
        navBtn.setAttribute("aria-selected", active ? "true" : "false");
      }
    });
    const pt = $("pageTitle");
    const ps = $("pageSubtitle");
    if (pt) pt.textContent = VIEW_META[viewName].title;
    if (ps) ps.textContent = VIEW_META[viewName].subtitle;
    const sb = $("sidebar");
    if (sb) sb.classList.remove("open");

    if (viewName === "dashboard") renderDashboard();
    if (viewName === "new") renderConflictBanner();
    if (viewName === "processing") renderProcessing();
    if (viewName === "history") renderHistory();
    if (viewName === "results") {
      populateJobSelectors();
      if (state.viewedJob.jobId && !state.viewedJob.results) {
        loadResultsForJob(state.viewedJob.mode, state.viewedJob.jobId);
      } else {
        renderResults();
      }
    }
    if (viewName === "exports") {
      populateJobSelectors();
      renderExportCenter();
    }
    if (viewName === "settings") {
      renderSettings();
      renderCloudConnection();
      if (!selectedInspection() && !state.modalConnection.binding && !state.modalConnection.restoring) handleModalInspectProfile();
    }
  }

  // --- API Fetching ---
  async function loadAdminConfig() {
    try {
      const resp = await fetch("/api/config");
      const cfg = await resp.json();
      state.config = cfg;
      renderGlobalConfigBadges();
      renderSettings();
      updateStartButtonsAvailability();
    } catch (_) {
      showToast("Không thể đọc cấu hình từ máy chủ cục bộ.", "fail");
    }
  }

  let modalConnectionRequest = 0;
  async function loadModalConnection() {
    const sequence = ++modalConnectionRequest;
    const connectionKey = mc => [mc.state, mc.profile_id, mc.binding?.deployment_version, mc.can_start].join("|");
    const before = connectionKey(state.modalConnection);
    const wasVerifying = Boolean(state.modalConnection.verifying);
    try {
      const resp = await fetch("/api/modal/connection");
      const data = await resp.json();
      if (sequence !== modalConnectionRequest) return;
      if (resp.ok && wasVerifying && !data.verifying) {
        if (data.state !== "CONNECTED") showToast(`Xác minh lại kết nối Modal không thành công: ${formatModalError(data.restore_failure || data.error || "RESTORE_FAILED")}`, "fail");
      }
      if (resp.status === 404) {
        state.modalConnection = {
          supported: false,
          state: "UNAVAILABLE",
          profiles: [],
          profile_id: null,
          binding: null,
          error: data.error || "UNAVAILABLE",
          busy: false,
          lastMessage: ""
        };
      } else if (resp.ok) {
        state.modalConnection = {
          supported: true,
          state: data.state || "DISCONNECTED",
          profiles: Array.isArray(data.profiles) ? data.profiles : [],
          profile_id: data.profile_id || null,
          binding: data.binding || null,
          reconcile_only: Boolean(data.reconcile_only),
          observe_only: Boolean(data.observe_only),
          approval_expired: Boolean(data.approval_expired),
          can_start: data.can_start,
          setup_busy: Boolean(data.setup_busy),
          restoring: Boolean(data.restoring),
          verifying: Boolean(data.verifying),
          restore_failure: data.restore_failure || null,
          worker_update_available: Boolean(data.worker_update_available),
          error: data.error || null,
          busy: false,
          lastMessage: state.modalConnection.lastMessage || "",
          native_credential_supported: Boolean(data.native_credential_supported)
        };
      } else {
        state.modalConnection = {
          supported: true,
          state: "INVALID",
          profiles: [],
          profile_id: null,
          binding: null,
          error: data.error || "INVALID_PROFILE_CONFIG",
          busy: false,
          lastMessage: ""
        };
      }
    } catch (_) {
      if (sequence !== modalConnectionRequest) return;
      state.modalConnection.error = "CONNECTION_CHECK_FAILED";
    }
    renderGlobalConfigBadges();
    renderCloudConnection();
    updateStartButtonsAvailability();
    if (state.view === "processing") renderProcessing();
    if (state.view === "history") renderHistory();
    if (state.view === "dashboard") renderDashboard();
    // /api/config and the job list depend on the connection: refresh them when it changes on its own
    // (automatic reconnect after a restart), so no manual reload is needed.
    if (before !== connectionKey(state.modalConnection)) {
      loadAdminConfig();
      refreshJobs();
    }
  }

  async function performModalConnectionAction(action, body) {
    if (state.modalConnection.busy || state.modalConnection.supported !== true) return;
    state.modalConnection.busy = true;
    state.modalConnection.lastMessage = "";
    renderCloudConnection();

    const errBox = $("modalConnErrorBox");
    if (errBox) errBox.innerHTML = "";
    try {
      const resp = await fetch(`/api/modal/connection/${action}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body || {})
      });
      const data = await resp.json();
      if (!resp.ok) {
        let msg = formatModalError(data.error);
        const wasConnected = state.modalConnection.state === "CONNECTED" && state.modalConnection.profile_id;
        if (action === "select" && wasConnected && body?.profile_id && body.profile_id !== state.modalConnection.profile_id) {
          msg = `Chưa chuyển sang ${body.profile_id}: ${msg} Ứng dụng vẫn đang kết nối với ${state.modalConnection.profile_id}.`;
        }
        state.modalConnection.lastMessage = msg;
        if (errBox) {
          errBox.innerHTML = `<div class="banner banner-fail"><div class="banner-lead"><div>${escapeHtml(msg)}</div></div></div>`;
        }
        updateAdminDiag({ action: `modal_${action}`, status: resp.status, error: data.error || null });
        if (action === "select" && ["SETUP_REQUIRED", "APPROVAL_REQUIRED", "APPROVAL_EXPIRED"].includes(data.error) && body?.profile_id) {
          // Load the setup panel for the next step, but keep the error that explains why the connect failed.
          setTimeout(() => handleModalInspectProfile(body.profile_id, { keepError: true }), 0);
        }
      } else {
        state.modalConnection = {
          supported: true,
          state: data.state || "DISCONNECTED",
          profiles: Array.isArray(data.profiles) ? data.profiles : state.modalConnection.profiles,
          profile_id: data.profile_id || null,
          binding: data.binding || null,
          reconcile_only: Boolean(data.reconcile_only),
          observe_only: Boolean(data.observe_only),
          approval_expired: Boolean(data.approval_expired),
          can_start: data.can_start,
          setup_busy: Boolean(data.setup_busy),
          error: data.error || null,
          busy: false,
          lastMessage: ""
        };
        if (action === "select") {
          const sel = $("modalProfileSelect");
          if (sel && data.profile_id) sel.value = data.profile_id;
          const ws = data.binding && data.binding.workspace ? ` (${data.binding.workspace})` : "";
          if (data.observe_only) {
            showToast(`Kết nối giới hạn${ws}: chỉ theo dõi và tải kết quả phiên đã gửi.`, "warn");
            setTimeout(() => handleModalInspectProfile(data.profile_id, { keepError: true }), 0);
          } else {
            showToast(`Đã kết nối và xác minh Modal${ws}.`, "");
          }
        } else if (action === "check") {
          showToast("Kiểm tra kết nối Modal thành công.", "");
        } else if (action === "disconnect") {
          showToast("Đã ngắt kết nối Cloud và chuyển về Chế độ thử nghiệm.", "warn");
        }
      }
    } catch (_) {
      const msg = "Không thể liên hệ máy chủ cục bộ khi thực hiện thao tác kết nối.";
      if (errBox) {
        errBox.innerHTML = `<div class="banner banner-fail"><div class="banner-lead"><div>${escapeHtml(msg)}</div></div></div>`;
      }
      showToast(msg, "fail");
    } finally {
      state.modalConnection.busy = false;
      await loadModalConnection();
      await loadAdminConfig();
      await refreshJobs();
    }
  }

  function handleModalSelect() {
    const mc = state.modalConnection;
    const sel = $("modalProfileSelect");
    const profileId = sel ? sel.value : "";
    if (!profileId) {
      showToast("Vui lòng chọn một hồ sơ Modal trước khi kết nối.", "warn");
      return;
    }
    const isConnected = mc.state === "CONNECTED" && Boolean(mc.binding);
    if (isConnected && profileId === mc.profile_id) {
      if (hasActiveOrUnknownEngineJob()) return;
      const others = (mc.profiles || []).filter((p) => p.profile_id !== mc.profile_id);
      if (others.length > 0) {
        const nextId = others[0].profile_id;
        sel.value = nextId;
        state.modalOnboarding.deleteOpen = false;
        state.modalOnboarding.adminCfgOpen = false;
        renderCloudConnection();
        if (typeof sel.focus === "function") sel.focus();
        return handleModalInspectProfile(nextId);
      }
      state.modalOnboarding.addOpen = true;
      state.modalOnboarding.deleteOpen = false;
      state.modalOnboarding.adminCfgOpen = false;
      renderCloudOnboardingPanels();
      return;
    }
    return performModalConnectionAction("select", { profile_id: profileId });
  }

  function handleSwitchProfile(targetId) {
    const mc = state.modalConnection;
    const setupBusy = state.modalOnboarding.setupSubmitting || ["STARTING", "RUNNING"].includes(state.modalOnboarding.setupJob?.state);
    if (!targetId || mc.busy || setupBusy || hasActiveOrUnknownEngineJob()) return;
    const sel = $("modalProfileSelect");
    if (sel) sel.value = targetId;
    state.modalOnboarding.deleteOpen = false;
    state.modalOnboarding.adminCfgOpen = false;
    renderCloudConnection();
    const prof = (mc.profiles || []).find((p) => p.profile_id === targetId);
    const insp = state.modalOnboarding.inspection?.profile_id === targetId
      ? state.modalOnboarding.inspection
      : prof?.last_inspection;
    if (insp && insp.infrastructure_ready === false) {
      return handleModalInspectProfile(targetId);
    }
    return performModalConnectionAction("select", { profile_id: targetId });
  }

  function handleModalCheck() {
    return performModalConnectionAction("check", {});
  }

  function handleModalDisconnect() {
    return performModalConnectionAction("disconnect", {});
  }

  // --- Modal Account Onboarding & First-Time Workspace Setup ---
  function readOnboardingFormPayload() {
    const modal_app = $("onbModalApp")?.value.trim();
    const modal_environment = $("onbModalEnv")?.value.trim();
    return { ...(modal_app && modal_app !== "pc-c05-v2" ? { modal_app } : {}),
      ...(modal_environment && modal_environment !== "main" ? { modal_environment } : {}) };
  }

  function populateAdminScopeForm(profileId) {
    const prof = (state.modalConnection.profiles || []).find(p => p.profile_id === profileId);
    if (!prof) return;
    $("admScopeProfileLabel").textContent = prof.expected_workspace;
    $("admModalApp").value = prof.app;
    $("admModalEnv").value = prof.environment;
    $("admMaxSeconds").value = String(prof.max_seconds || 300);
  }

  function showModalError(message) {
    const box = $("modalConnErrorBox");
    if (box) box.innerHTML = message ? `<div class="banner banner-fail">${escapeHtml(message)}</div>` : "";
  }

  async function handleAdminScopeSave() {
    const profileId = $("modalProfileSelect")?.value;
    if (!profileId) return;
    const payload = { profile_id: profileId, modal_app: $("admModalApp").value.trim(),
      modal_environment: $("admModalEnv").value.trim(), max_seconds: $("admMaxSeconds").valueAsNumber };
    showModalError("");
    try {
      const resp = await fetch("/api/modal/onboarding/profile/update", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload)
      });
      const data = await resp.json();
      if (!resp.ok) return showModalError(formatModalError(data.error));
      state.modalOnboarding.adminCfgOpen = false;
      state.modalOnboarding.inspection = null;
      await loadModalConnection();
      await handleModalInspectProfile(profileId);
    } catch (_) { showModalError("Không thể lưu đích kết nối."); }
  }

  function stopAuthFlowPolling() {
    if (state.modalOnboarding.authTimer) {
      clearInterval(state.modalOnboarding.authTimer);
      state.modalOnboarding.authTimer = null;
    }
  }

  function stopSetupPolling() {
    if (state.modalOnboarding.setupTimer) {
      clearInterval(state.modalOnboarding.setupTimer);
      state.modalOnboarding.setupTimer = null;
    }
  }

  async function handleOnboardingBrowserAuthStart() {
    if (state.modalConnection.supported !== true) return;
    stopAuthFlowPolling();
    const errBox = $("modalConnErrorBox");
    if (errBox) errBox.innerHTML = "";
    const payload = readOnboardingFormPayload();
    try {
      const resp = await fetch("/api/modal/onboarding/auth/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      const data = await resp.json();
      if (!resp.ok) {
        const msg = formatModalError(data.error);
        if (errBox) errBox.innerHTML = `<div class="banner banner-fail"><div class="banner-lead"><div>${escapeHtml(msg)}</div></div></div>`;
        return;
      }
      state.modalOnboarding.authFlow = data;
      renderCloudOnboardingPanels();
      if (data.web_url && typeof window !== "undefined" && typeof window.open === "function") {
        try { window.open(data.web_url, "_blank", "noopener,noreferrer"); } catch (_) {}
      }
      if (data.state === "STARTING" || data.state === "WAITING") {
        const flowId = data.flow_id;
        state.modalOnboarding.authTimer = setInterval(async () => {
          try {
            const stResp = await fetch(`/api/modal/onboarding/auth/status/${encodeURIComponent(flowId)}`);
            if (!stResp.ok) return;
            const stData = await stResp.json();
            state.modalOnboarding.authFlow = stData;
            if (["COMPLETED", "FAILED", "CANCELLED"].includes(stData.state)) {
              stopAuthFlowPolling();
              if (stData.state === "COMPLETED") {
                state.modalOnboarding.inspection = stData.inspection || null;
                state.modalOnboarding.addOpen = false;
                await loadModalConnection();
                const sel = $("modalProfileSelect");
                if (sel && stData.profile_id) sel.value = stData.profile_id;
                await handleModalInspectProfile(stData.profile_id);
              }
            }
            renderCloudOnboardingPanels();
          } catch (_) {}
        }, 1500);
      } else if (data.state === "COMPLETED") {
        state.modalOnboarding.inspection = data.inspection || null;
        state.modalOnboarding.addOpen = false;
        await loadModalConnection();
        const sel = $("modalProfileSelect");
        if (sel && data.profile_id) sel.value = data.profile_id;
        await handleModalInspectProfile(data.profile_id);
      }
    } catch (_) {
      showToast("Không thể khởi tạo phiên đăng nhập Modal qua trình duyệt.", "fail");
    }
  }

  async function handleOnboardingBrowserAuthCancel() {
    const flow = state.modalOnboarding.authFlow;
    if (!flow || !flow.flow_id) return;
    stopAuthFlowPolling();
    try {
      const resp = await fetch("/api/modal/onboarding/auth/cancel", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ flow_id: flow.flow_id })
      });
      if (resp.ok) state.modalOnboarding.authFlow = await resp.json();
    } catch (_) {}
    renderCloudOnboardingPanels();
  }

  async function handleOnboardingNativeCredential() {
    if (state.modalConnection.supported !== true) return;
    const errBox = $("modalConnErrorBox");
    if (errBox) errBox.innerHTML = "";
    const payload = readOnboardingFormPayload();
    try {
      const resp = await fetch("/api/modal/onboarding/native-credential", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      const data = await resp.json();
      if (!resp.ok) {
        const msg = formatModalError(data.error);
        if (errBox) errBox.innerHTML = `<div class="banner banner-fail"><div class="banner-lead"><div>${escapeHtml(msg)}</div></div></div>`;
        return;
      }
      showToast("Đã mở cửa sổ bảo mật trên Windows để nhập chứng thực cục bộ. Sau khi lưu, nhấn Làm mới danh sách.", "");
    } catch (_) {
      showToast("Không thể mở cửa sổ chứng thực cục bộ.", "fail");
    }
  }

  const AUTO_POLICY_HOST = "policy.auto-https.internal";
  const OBSERVE_ONLY_VI = "Phê duyệt AI đã hết hạn. Kết nối giới hạn: chỉ theo dõi và tải kết quả của phiên đã gửi, không gửi hay tiếp tục phiên. Owner/Manager nhấn Thiết lập AI để gia hạn 7 ngày rồi Tiếp tục phiên.";

  // A guided (Thiết lập AI) profile runs a file only when every HTTPS media host in it was confirmed. The backend
  // enforces this on start; the UI uses the same rule to offer the confirmation before the user presses start.
  function draftNeedsMediaScope(profileId) {
    const profile = (state.modalConnection.profiles || []).find((p) => p.profile_id === profileId);
    const hosts = state.importDraft.validated?.media_sources?.hosts?.map((item) => item.hostname) || [];
    if (!profile?.approval?.guided || !hosts.length) return false;
    const scope = profile.media_hosts || [];
    return scope.includes(AUTO_POLICY_HOST) || hosts.some((host) => !scope.includes(host));
  }

  function selectedInspection() {
    const id = $("modalProfileSelect")?.value;
    const selected = (state.modalConnection.profiles || []).find(profile => profile.profile_id === id);
    const inspection = state.modalOnboarding.inspection;
    if (selected?.last_inspection?.readiness_state === "WORKER_VERSION_MISMATCH") return selected.last_inspection;
    return inspection?.profile_id === id ? inspection : selected?.last_inspection;
  }

  async function handleModalInspectProfile(explicitProfileId, options = {}) {
    const id = explicitProfileId || $("modalProfileSelect")?.value;
    if (!id || state.modalOnboarding.inspecting) return;
    state.modalOnboarding.inspecting = true;
    if (!options.keepError) showModalError("");
    renderCloudConnection();
    updateStartButtonsAvailability();
    try {
      const resp = await fetch("/api/modal/onboarding/inspect", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ profile_id: id })
      });
      const data = await resp.json();
      if (!resp.ok) return showModalError(formatModalError(data.error));
      state.modalOnboarding.inspection = data;
      await loadModalConnection();
      const mc = state.modalConnection;
      if (mc.state === "CONNECTED" && mc.profile_id && mc.profile_id !== id && data.workspace_matches !== false
          && data.infrastructure_ready === false && data.readiness_state !== "WORKER_VERSION_MISMATCH") {
        showModalError(`Chưa chuyển sang ${id}: ${formatModalError("SETUP_REQUIRED")} Ứng dụng vẫn đang kết nối với ${mc.profile_id}.`);
      }
    } catch (_) { showModalError("Không thể kiểm tra workspace."); }
    finally {
      state.modalOnboarding.inspecting = false;
      renderCloudConnection();
    }
  }

  async function handleModalDeleteProfile() {
    const sel = $("modalProfileSelect");
    const profileId = sel ? sel.value : "";
    const confirmInput = $("modalDeleteConfirmInput");
    const confirmVal = confirmInput ? confirmInput.value.trim() : "";
    if (!profileId || confirmVal !== profileId) {
      showToast(formatModalError("DELETE_CONFIRMATION_REQUIRED"), "warn");
      return;
    }
    const errBox = $("modalConnErrorBox");
    if (errBox) errBox.innerHTML = "";
    try {
      const resp = await fetch("/api/modal/onboarding/profile/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ profile_id: profileId, confirm_profile_id: confirmVal })
      });
      const data = await resp.json();
      if (!resp.ok) {
        const msg = formatModalError(data.error);
        if (errBox) errBox.innerHTML = `<div class="banner banner-fail"><div class="banner-lead"><div>${escapeHtml(msg)}</div></div></div>`;
        return;
      }
      state.modalOnboarding.deleteOpen = false;
      if (state.modalOnboarding.inspection && state.modalOnboarding.inspection.profile_id === profileId) {
        state.modalOnboarding.inspection = null;
      }
      if (confirmInput) confirmInput.value = "";
      showToast(`Đã xóa hồ sơ '${profileId}' và chứng thực cục bộ. Lịch sử job cục bộ vẫn được giữ nguyên.`, "warn");
      await loadModalConnection();
      await loadAdminConfig();
      await refreshJobs();
    } catch (_) {
      showToast("Không thể xóa hồ sơ cục bộ.", "fail");
    }
  }

  function openScopeDialog(action = "setup_ai") {
    const insp = selectedInspection();
    if (!insp?.workspace_matches) return;
    if (action === "update_ai_confirm") {
      const blocked = (state.modalOnboarding.setupJob?.error_attempts || []).filter((item) => item.verdict === "unverified");
      if (!blocked.length) return;
      $("modalScopeDialogBody").innerHTML = `<h2 class="card-title">Xác nhận các lần chạy cũ đã dừng</h2>
        <p>Modal không còn đủ dữ liệu để xác minh ${blocked.length} lần chạy dưới đây đã kết thúc. Hiện Modal báo không có hàng đợi, không có input đang chạy và không có container nào.</p>
        <ul class="onboarding-notes-list">${blocked.map((item) => `<li>${escapeHtml(describeBlockedAttempt(item))}</li>`).join("")}</ul>
        <p><strong>Cảnh báo:</strong> nếu một lần chạy trong số này thực ra vẫn đang chạy hoặc còn checkpoint dở dang, cập nhật worker có thể làm phiên đó không Tiếp tục được. Xác nhận được ghi vào nhật ký kiểm toán trên máy; không xóa dữ liệu, lịch sử hay biên nhận nào.</p>
        <label><input id="setupAckCheckbox" type="checkbox"> Tôi xác nhận các lần chạy trên đã dừng và chịu trách nhiệm cho lần cập nhật này.</label>`;
      state.modalOnboarding.confirmation = { action: "update_ai", insp, draft: null, hosts: [],
        confirmAttempts: blocked.map((item) => ({ key: item.key, evidence_sha256: item.evidence_sha256 })) };
      $("modalScopeDialog").showModal();
      return;
    }
    if (action === "update_ai") {
      $("modalScopeDialogBody").innerHTML = `<h2 class="card-title">Cập nhật AI</h2>
        <p>${escapeHtml(insp.actual_workspace)} · ${escapeHtml(insp.deployment.app)} / ${escapeHtml(insp.environment.target)}</p>
        <p>Cập nhật worker có thể phát sinh phí dựng image. Phạm vi, model cache và dữ liệu giữ nguyên.</p>`;
      state.modalOnboarding.confirmation = { action, insp, draft: null, hosts: [] };
      $("modalScopeDialog").showModal();
      return;
    }
    const draft = state.importDraft.validated;
    const record = (state.modalConnection.profiles || []).find((p) => p.profile_id === insp.profile_id);
    // Paused jobs: the renewal keeps exactly their media hosts and worker so each can continue from its checkpoint.
    const paused = record?.paused_jobs || [];
    const pausedHosts = [...new Set(paused.flatMap((job) => job.media_hosts || []))].sort();
    const hosts = paused.length ? [] : (draft?.media_sources?.hosts?.map(item => item.hostname) || []);
    const expiredAt = record?.expires_at;
    const mc = state.modalConnection;
    const connectedHere = mc.state === "CONNECTED" && mc.profile_id === insp.profile_id && !mc.reconcile_only;
    const scopeOnly = connectedHere && hosts.length > 0 && !insp.approval_expired;
    $("modalScopeDialogBody").innerHTML = `<h2 class="card-title">${scopeOnly ? "Xác nhận nguồn ảnh" : "Thiết lập AI cho Modal"}</h2>
      <p>Workspace: <strong>${escapeHtml(insp.actual_workspace)}</strong></p>
      ${connectedHere ? "<p>Ứng dụng tạm ngắt kết nối trong lúc xác nhận rồi tự kết nối lại. Lịch sử phiên và kết quả giữ nguyên. Phê duyệt được tính lại 7 ngày từ lúc xác nhận.</p>" : ""}
      ${insp.approval_expired ? `<p><strong>Gia hạn phê duyệt.</strong> Phê duyệt trước đã hết hạn${expiredAt ? ` lúc ${escapeHtml(formatTimestampVi(expiredAt))}` : ""}. Xác nhận lại để dùng AI thêm 7 ngày.${paused.length ? "" : " Không cần nhập tệp: nếu tệp chạy sau có nguồn ảnh mới, ứng dụng hỏi xác nhận ngay lúc bạn nhấn chạy. Nếu worker trên Modal là phiên bản cũ, bước này cũng cập nhật worker (không tải lại model)."}</p>` : ""}
      ${paused.length ? `<p><strong>${paused.length} phiên đang tạm dừng</strong> (${paused.map((job) => escapeHtml(job.job_id)).join(", ")}). Gia hạn giữ nguyên nguồn ảnh và worker của phiên để bạn bấm <strong>Tiếp tục</strong> từ checkpoint, không tạo phiên mới.${draft ? " Tệp đang nhập không dùng ở bước này." : ""}</p><details open><summary>Nguồn ảnh giữ nguyên (${pausedHosts.length})</summary><ul class="onboarding-notes-list">${pausedHosts.map(host => `<li>${host === AUTO_POLICY_HOST ? "Chính sách tự động (HTTPS đã thẩm định)" : escapeHtml(host)}</li>`).join("")}</ul></details>` : ""}
      <p>Ứng dụng chỉ triển khai và tải 4 model khi cần. Có thể phát sinh phí Modal.</p>
      ${hosts.length ? `<details open><summary>${hosts.length} nguồn HTTPS từ tệp đã chọn sẽ thay phạm vi hiện tại</summary><ul class="onboarding-notes-list">${hosts.map(host => `<li>${escapeHtml(host)}</li>`).join("")}</ul></details>` : insp.approval_expired || paused.length ? "" : "<p>Thiết lập hạ tầng trước. Nguồn ảnh cần được xác nhận sau khi nhập tệp.</p>"}
      <label><input id="setupAckCheckbox" type="checkbox"> Tôi có quyền của công ty để xác nhận chi phí và ${hosts.length || paused.length ? "các nguồn dữ liệu trên" : insp.approval_expired ? "việc gia hạn dùng AI" : "việc thiết lập hạ tầng"}.</label>`;
    state.modalOnboarding.confirmation = { action: "setup_ai", insp, draft, hosts, useDraft: !paused.length };
    $("modalScopeDialog").showModal();
  }

  async function handleWorkspaceSetupStart() {
    const confirmation = state.modalOnboarding.confirmation;
    const setupActive = state.modalOnboarding.setupSubmitting || ["STARTING", "RUNNING"].includes(state.modalOnboarding.setupJob?.state);
    if (!confirmation || setupActive) return;
    const { action, insp, draft, hosts } = confirmation;
    if (selectedInspection()?.profile_id !== insp.profile_id ||
        (confirmation.confirmAttempts && !$("setupAckCheckbox")?.checked) ||
        (action !== "update_ai" && (!$("setupAckCheckbox")?.checked || state.importDraft.validated !== draft))) return;
    $("modalScopeDialog").close();
    state.modalOnboarding.setupSubmitting = true;
    const confirmBtn = $("modalScopeConfirmBtn");
    if (confirmBtn) confirmBtn.disabled = true;
    showModalError("");
    renderCloudConnection();
    try {
      const resp = await fetch("/api/modal/onboarding/setup/start", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({
          profile_id: insp.profile_id, action, confirm_workspace: insp.actual_workspace,
          app: insp.deployment.app, environment: insp.environment.target,
          upload_job_id: confirmation.useDraft === false ? null : (draft?.job_id || null), hosts,
          acknowledge_cost_and_permissions: true,
          ...(confirmation.confirmAttempts ? { confirm_attempts: confirmation.confirmAttempts } : {})
        })
      });
      const data = await resp.json();
      if (!resp.ok) return showModalError([formatModalError(data.error), data.error_detail].filter(Boolean).join(" "));
      state.modalOnboarding.setupJob = data;
      const released = Boolean(data.released_connection);
      const finish = async (job) => {
        state.modalOnboarding.setupSubmitting = false;  // The setup itself is over; Start may follow the reconnect.
        if (job.state === "COMPLETED") {
          state.modalOnboarding.inspection = job.result?.inspection || null;
        }
        await loadModalConnection();
        // Reconnect through the normal verified Connect. After a failed setup this restores the connection the app
        // released, if the profile is still valid; the setup error stays in the panel either way.
        if ((job.state === "COMPLETED" && action !== "update_ai") || (job.state === "FAILED" && released)) {
          if (selectedInspection()?.profile_id === job.profile_id) {
            await performModalConnectionAction("select", { profile_id: job.profile_id });
          }
        }
        const resumeStart = state.modalOnboarding.resumeStartAfterScope;
        state.modalOnboarding.resumeStartAfterScope = false;
        if (resumeStart && job.state === "COMPLETED" && canStartAI() && state.importDraft.validated) {
          switchView("new");
          showToast("Đã xác nhận nguồn ảnh và kết nối lại. Nhấn chạy để bắt đầu phiên.", "");
        }
        renderCloudConnection();
        updateStartButtonsAvailability();
      };
      if (!["STARTING", "RUNNING"].includes(data.state)) return await finish(data);
      stopSetupPolling();
      state.modalOnboarding.setupTimer = setInterval(async () => {
        try {
          const status = await fetch(`/api/modal/onboarding/setup/status/${encodeURIComponent(data.setup_id)}`);
          if (!status.ok) return;
          const job = await status.json();
          if (state.modalOnboarding.setupJob?.setup_id !== data.setup_id ||
              ["COMPLETED", "FAILED"].includes(state.modalOnboarding.setupJob.state)) return;
          state.modalOnboarding.setupJob = job;
          if (["COMPLETED", "FAILED"].includes(job.state)) {
            stopSetupPolling();
            await finish(job);
          }
        } catch (_) {}
      }, 1600);
    } catch (_) { showModalError("Chưa xác nhận được trạng thái thiết lập. Kiểm tra Modal trước khi thử lại."); }
    finally {
      state.modalOnboarding.setupSubmitting = false;
      renderCloudConnection();
      renderGlobalConfigBadges();
      updateStartButtonsAvailability();
    }
  }

  async function refreshJobs() {
    try {
      const [engResp, demoResp] = await Promise.all([
        fetch("/api/engine/jobs"),
        fetch("/api/demo/jobs")
      ]);
      if (engResp.ok) {
        const d = await engResp.json();
        state.engineJobs = d.jobs || [];
      }
      if (demoResp.ok) {
        const d = await demoResp.json();
        state.demoJobs = d.jobs || [];
      }
    } catch (_) {}

    const all = allHistoryJobs();
    const hc = $("navHistoryCount");
    if (hc) hc.textContent = String(all.length);

    if (!state.viewedJob.jobId && all.length > 0) {
      state.viewedJob.mode = all[0].mode;
      state.viewedJob.jobId = all[0].job_id;
      state.viewedJob.data = all[0];
    }

    const hasActive = all.some((j) => ["STARTING", "RUNNING"].includes(j.state));
    const ld = $("navLiveDot");
    if (ld) ld.classList.toggle("hidden", !hasActive);

    renderDashboard();
    renderConflictBanner();
    renderCloudConnection();
    updateStartButtonsAvailability();
    populateJobSelectors();
    if (state.view === "history") renderHistory();
    if (state.view === "processing") renderProcessing();
    if (state.view === "exports") renderExportCenter();
  }

  // F04 & F08: Accurate provider/connection status + concise Demo banner
  function canStartAI() {
    const mc = state.modalConnection;
    const setup = state.modalOnboarding;
    if (mc.supported === true) {
      return mc.state === "CONNECTED" && !mc.reconcile_only && !mc.setup_busy &&
        !setup.setupSubmitting && !["STARTING", "RUNNING"].includes(setup.setupJob?.state) &&
        (mc.can_start ?? Boolean(state.config?.engine_available));
    }
    return Boolean(state.config?.engine_available);
  }

  function renderGlobalConfigBadges() {
    const cfg = state.config || {};
    const mc = state.modalConnection;
    const engineAvailable = canStartAI();
    const headerBadge = $("headerModeBadge");
    const noticeBanner = $("modeNoticeBanner");
    const noticeText = $("modeNoticeText");
    const noticeBtn = $("modeNoticeActionBtn");
    const sideDot = $("sidebarStatusDot");
    const sideText = $("sidebarBackendText");

    if (mc.supported === null || (mc.supported === true && mc.restoring && !mc.verifying)) {
      // Reading the connection, or reconnecting the saved account at start: not the trial mode, not "not connected".
      const text = mc.supported === null ? "Đang kiểm tra kết nối…" : "Đang kết nối lại…";
      if (headerBadge) {
        headerBadge.textContent = text;
        headerBadge.className = "badge";
      }
      if (noticeBanner) noticeBanner.className = "banner";
      if (noticeText) {
        noticeText.innerHTML = mc.supported === null ? text
          : "<strong>Đang kết nối lại</strong> tài khoản Modal đã lưu. Không cần thao tác.";
      }
      if (noticeBtn) noticeBtn.classList.add("hidden");
      if (sideDot) sideDot.className = "status-dot";
      if (sideText) sideText.textContent = text;
      return;
    }
    if (mc.supported === true) {
      if (mc.state === "CONNECTED" && mc.binding && engineAvailable) {
        const ws = mc.binding.workspace;
        const env = mc.binding.environment;
        if (headerBadge) {
          headerBadge.textContent = `AI thật · Modal (${ws})`;
          headerBadge.className = "badge badge-teal";
        }
        if (noticeBanner) noticeBanner.className = "banner banner-teal";
        if (noticeText) {
          noticeText.innerHTML =
            `<strong>AI thật sẵn sàng · Modal (${escapeHtml(ws)} / ${escapeHtml(env)}):</strong> Dữ liệu chỉ gửi lên Cloud khi bạn chọn <strong>Phân loại bằng AI thật</strong>.` +
            (mc.verifying ? " Đang xác minh lại kết nối ở chế độ nền; nếu bạn gửi phiên ngay, ứng dụng đợi xác minh xong rồi mới gửi." : "");
        }
        if (noticeBtn) noticeBtn.classList.add("hidden");
        if (sideDot) sideDot.className = "status-dot ready";
        if (sideText) sideText.textContent = mc.verifying ? `Modal · ${ws} · đang xác minh` : `Modal · ${ws}`;
        return;
      }
      if (mc.state === "INVALID") {
        if (headerBadge) {
          headerBadge.textContent = "Kết nối Cloud lỗi · Demo";
          headerBadge.className = "badge badge-fail";
        }
        if (noticeBanner) noticeBanner.className = "banner banner-fail";
        if (noticeText) {
          noticeText.innerHTML =
            `<strong>Kết nối Modal không hợp lệ:</strong> ${escapeHtml(formatModalError(mc.error))} Hiện chỉ chạy được <strong>Chế độ thử nghiệm (Giả lập)</strong>.`;
        }
        if (noticeBtn) noticeBtn.classList.remove("hidden");
        if (sideDot) sideDot.className = "status-dot error";
        if (sideText) sideText.textContent = "Modal · Lỗi kết nối";
        return;
      }
      if (mc.state === "CONNECTED" && mc.binding) {
        const updating = mc.setup_busy || state.modalOnboarding.setupSubmitting ||
          ["STARTING", "RUNNING"].includes(state.modalOnboarding.setupJob?.state);
        if (headerBadge) {
          headerBadge.textContent = updating ? "Modal · Đang cập nhật" : mc.observe_only ? "Modal · Chỉ theo dõi" : "Modal · Đã kết nối";
          headerBadge.className = "badge badge-warn";
        }
        if (noticeBanner) noticeBanner.className = "banner banner-warn";
        if (noticeText) noticeText.textContent = updating
          ? "Đang kiểm tra hoặc cập nhật worker Modal."
          : mc.observe_only ? OBSERVE_ONLY_VI
          : "Kết nối Modal vẫn còn. Xem Cài đặt & Kết nối trước khi gửi phiên mới.";
        if (noticeBtn) noticeBtn.classList.remove("hidden");
        if (sideDot) sideDot.className = "status-dot";
        if (sideText) sideText.textContent = `Modal · ${mc.binding.workspace}`;
        return;
      }
      // DISCONNECTED
      if (headerBadge) {
        headerBadge.textContent = "Chế độ thử nghiệm";
        headerBadge.className = "badge badge-warn";
      }
      if (noticeBanner) noticeBanner.className = "banner banner-warn";
      if (noticeText) {
        noticeText.innerHTML =
          `<strong>Chế độ thử nghiệm (Giả lập):</strong> Chưa kết nối Modal — kết quả thử không phải AI thật.` +
          (mc.restore_failure ? ` Không tự kết nối lại được: ${escapeHtml(formatModalError(mc.restore_failure))}` : "");
      }
      if (noticeBtn) noticeBtn.classList.remove("hidden");
      if (sideDot) sideDot.className = "status-dot";
      if (sideText) sideText.textContent = "Chưa kết nối · Demo";
      return;
    }

    // Legacy backend mode (no /api/modal/connection)
    const rawProvider = (cfg.provider || "").toLowerCase();
    const providerName = rawProvider === "modal" ? "Modal" : rawProvider === "kaggle" ? "Kaggle" : "Chưa cấu hình";
    if (engineAvailable) {
      if (headerBadge) {
        headerBadge.textContent = `AI thật · ${providerName}`;
        headerBadge.className = "badge badge-teal";
      }
      if (noticeBanner) noticeBanner.className = "banner banner-teal";
      if (noticeText) {
        noticeText.innerHTML =
          `<strong>AI thật sẵn sàng (${escapeHtml(providerName)}):</strong> Dữ liệu chỉ gửi lên Cloud khi bạn chọn <strong>Phân loại bằng AI thật</strong>.`;
      }
      if (noticeBtn) noticeBtn.classList.add("hidden");
      if (sideDot) sideDot.className = "status-dot ready";
      if (sideText) sideText.textContent = `AI thật · ${providerName}`;
    } else {
      if (headerBadge) {
        headerBadge.textContent = "Chế độ thử nghiệm";
        headerBadge.className = "badge badge-warn";
      }
      if (noticeBanner) noticeBanner.className = "banner banner-warn";
      if (noticeText) {
        noticeText.innerHTML =
          `<strong>Chế độ thử nghiệm (Giả lập):</strong> Kết quả chỉ để kiểm thử quy trình, <strong>không phải suy luận AI thật</strong>.`;
      }
      if (noticeBtn) noticeBtn.classList.remove("hidden");
      if (sideDot) sideDot.className = "status-dot";
      if (sideText) sideText.textContent = "Chưa kết nối · Demo";
    }
  }

  // --- Screen 1: Dashboard (F01 consistent scope & F12 improved hierarchy) ---
  function effectiveDashScope() {
    if (state.dashScope !== "auto") return state.dashScope;
    if (state.engineJobs.length > 0) return "real";
    if (state.demoJobs.length > 0) return "demo";
    return "real";
  }

  function renderDashboard() {
    const all = allHistoryJobs();
    const realJobs = state.engineJobs;
    const demoJobs = state.demoJobs;
    const scope = effectiveDashScope();

    const scopedJobs =
      scope === "real" ? realJobs : scope === "demo" ? demoJobs : all;

    const scopeText =
      scope === "real"
        ? "Chỉ phiên AI thật"
        : scope === "demo"
          ? "Chỉ phiên Thử nghiệm (Giả lập)"
          : "Tất cả phiên (AI thật + Giả lập)";
    const scopeBadgeCls =
      scope === "real" ? "badge-teal" : scope === "demo" ? "badge-warn" : "";

    ["real", "demo", "all"].forEach((s) => {
      const btn = $("dashScope" + s.charAt(0).toUpperCase() + s.slice(1));
      if (btn) btn.classList.toggle("active", scope === s);
    });
    const sumBadge = $("dashScopeSummaryBadge");
    if (sumBadge) {
      sumBadge.className = "badge " + scopeBadgeCls;
      sumBadge.textContent = scopeText;
    }

    let sumPer = 0;
    let sumFix = 0;
    let sumFail = 0;
    scopedJobs.forEach((j) => {
      const c = j.counts || {};
      if (typeof c.PER === "number") sumPer += c.PER;
      if (typeof c.FIX === "number") sumFix += c.FIX;
      if (typeof c.failed === "number") sumFail += c.failed;
    });

    const totalRows = sumPer + sumFix + sumFail;
    const kpiJobs = $("dashKpiJobs");
    if (kpiJobs) kpiJobs.textContent = String(scopedJobs.length);
    const realBadge = $("dashRealCountBadge");
    if (realBadge) {
      realBadge.className = "badge " + (scope === "demo" ? "badge-warn" : "badge-teal");
      realBadge.textContent = scope === "demo" ? "Giả lập" : scope === "real" ? "AI thật" : `${realJobs.length} AI · ${demoJobs.length} Demo`;
    }
    const jobsFoot = $("dashKpiJobsFoot");
    if (jobsFoot) {
      jobsFoot.textContent =
        all.length > 0
          ? `Tổng đã lưu: ${realJobs.length} AI thật · ${demoJobs.length} thử nghiệm`
          : "Chưa có phiên nào trên máy";
    }
    if ($("dashKpiPer")) $("dashKpiPer").textContent = String(sumPer);
    if ($("dashKpiFix")) $("dashKpiFix").textContent = String(sumFix);
    if ($("dashKpiFail")) $("dashKpiFail").textContent = String(sumFail);

    const rowFoot = scope === "demo" ? "Từ phiên thử nghiệm (không phải AI thật)" : scope === "real" ? "Từ phiên AI thật đã xác minh" : "Tổng hợp cả AI thật và thử nghiệm";
    if ($("dashKpiPerFoot")) $("dashKpiPerFoot").textContent = rowFoot;
    if ($("dashKpiFixFoot")) $("dashKpiFixFoot").textContent = rowFoot;
    if ($("dashKpiFailFoot")) $("dashKpiFailFoot").textContent = "Lỗi kỹ thuật — không phải nhãn phân loại";

    // Donut strictly mirrors the EXACT same Dashboard scope (F01)
    const distScope = $("dashDistScope");
    if (distScope) {
      distScope.className = "badge " + scopeBadgeCls;
      distScope.textContent = scopedJobs.length ? `${scopeText} (${scopedJobs.length})` : "Chưa có dữ liệu";
    }
    if ($("donutTotal")) $("donutTotal").textContent = String(totalRows);
    if ($("donutCaption")) $("donutCaption").textContent = scope === "demo" ? "dòng giả lập" : "dòng xác minh";

    const C = 2 * Math.PI * 46;
    const pctPer = totalRows ? (sumPer / totalRows) * 100 : 0;
    const pctFix = totalRows ? (sumFix / totalRows) * 100 : 0;
    const pctFail = totalRows ? (sumFail / totalRows) * 100 : 0;

    const lenPer = (pctPer / 100) * C;
    const lenFix = (pctFix / 100) * C;
    const lenFail = (pctFail / 100) * C;

    $("donutPer").setAttribute("stroke-dasharray", `${lenPer} ${C}`);
    $("donutPer").setAttribute("stroke-dashoffset", "0");
    $("donutFix").setAttribute("stroke-dasharray", `${lenFix} ${C}`);
    $("donutFix").setAttribute("stroke-dashoffset", String(-lenPer));
    $("donutFail").setAttribute("stroke-dasharray", `${lenFail} ${C}`);
    $("donutFail").setAttribute("stroke-dashoffset", String(-(lenPer + lenFix)));

    $("legendPer").textContent = `${sumPer} (${pctPer.toFixed(1)}%)`;
    $("legendFix").textContent = `${sumFix} (${pctFix.toFixed(1)}%)`;
    $("legendFail").textContent = `${sumFail} (${pctFail.toFixed(1)}%)`;
    $("barPer").style.width = `${pctPer}%`;
    $("barFix").style.width = `${pctFix}%`;
    $("barFail").style.width = `${pctFail}%`;

    // Current / latest job card
    const vj = state.viewedJob.data;
    const currentBox = $("dashCurrentBody");
    const currentBadge = $("dashCurrentBadge");
    if (!vj) {
      currentBadge.className = "badge";
      currentBadge.textContent = "Chưa có phiên";
      currentBox.innerHTML = `
        <div class="empty-state" style="padding:18px 10px;">
          <h3>Sẵn sàng phân loại sản phẩm</h3>
          <p>Tải tệp CSV hoặc Excel (.xlsx) để bắt đầu.</p>
          <button type="button" class="btn btn-primary" data-go="new">Bắt đầu phân loại mới</button>
        </div>`;
    } else {
      currentBadge.className = "badge " + stateBadgeClass(vj.state);
      currentBadge.textContent = STATE_LABELS_VI[vj.state] || vj.state;
      const pct =
        typeof vj.processed === "number" && vj.row_count > 0
          ? Math.round((vj.processed / vj.row_count) * 100)
          : 0;
      const progText =
        typeof vj.processed === "number"
          ? `${vj.processed} / ${vj.row_count} sản phẩm đã xác minh (${pct}%)`
          : `Chưa có số dòng xác minh / ${vj.row_count || "?"} sản phẩm`;
      const isIndeterminate = ["STARTING", "RUNNING"].includes(vj.state) && vj.processed == null;
      const resumeCheck = modalResumeCheck(vj);
      const ts = formatTimestampVi(vj.created_at);
      currentBox.innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;margin-bottom:10px;flex-wrap:wrap;">
          <div style="min-width:0;">
            <div style="font-weight:700;font-size:0.94rem;overflow-wrap:anywhere;">${escapeHtml(vj.filename)}</div>
            <div style="font-size:0.78rem;color:var(--text-muted);">${escapeHtml(formatProviderLabel(vj))} · ${escapeHtml(formatSelectionRange(vj.selection, vj.row_count))}${ts !== "—" ? ` · ${escapeHtml(ts)}` : ""}</div>
          </div>
          <code class="mono" style="color:var(--text-muted);">${escapeHtml(vj.job_id)}</code>
        </div>
        <div style="font-size:0.81rem;margin-bottom:6px;display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;" class="tnum">
          <span>${escapeHtml(progText)}</span>
          <span style="color:var(--text-muted);">${escapeHtml(jobDuration(vj).label)}: ${escapeHtml(jobDuration(vj).value)}</span>
        </div>
        <div class="progress-track" style="margin-bottom:14px;">
          <div class="progress-fill ${isIndeterminate ? "indeterminate" : ""}" style="width:${pct}%;"></div>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button type="button" class="btn btn-primary btn-sm" data-open-job="${escapeHtml(vj.mode)}:${escapeHtml(vj.job_id)}" data-target-view="processing">Xem tiến trình</button>
          ${vj.state === "INTERRUPTED" && !vj.abandoned ? `<button type="button" class="btn btn-warn btn-sm" data-resume-job="${escapeHtml(vj.job_id)}" ${state.submitting || !resumeCheck.allowed ? "disabled" : ""} title="${escapeHtml(resumeCheck.reason)}">Tiếp tục phiên</button>` : ""}
          ${["COMPLETED", "INTERRUPTED"].includes(vj.state) ? `<button type="button" class="btn btn-secondary btn-sm" data-open-job="${escapeHtml(vj.mode)}:${escapeHtml(vj.job_id)}" data-target-view="results">Xem kết quả</button>` : ""}
          ${vj.export_ready ? `<button type="button" class="btn btn-secondary btn-sm" data-open-job="${escapeHtml(vj.mode)}:${escapeHtml(vj.job_id)}" data-target-view="exports">Xuất 5 tệp</button>` : ""}
        </div>`;
    }

    const recentWrap = $("dashRecentTable");
    if (recentWrap) {
      if (!all.length) {
        recentWrap.innerHTML = `<div class="empty-state" style="padding:18px;">Chưa có phiên nào được lưu trên máy.</div>`;
      } else {
        recentWrap.innerHTML = buildJobsTableHtml(all.slice(0, 5));
      }
    }
  }

  // --- Screen 2: New Classification (F10 collapse upload + F11 streamlined flow) ---
  function renderConflictBanner() {
    const active = state.engineJobs.find((j) =>
      ["STARTING", "RUNNING", "UNKNOWN"].includes(j.state)
    );
    const banner = $("newActiveConflictBanner");
    if (!banner) return;
    if (!active) {
      banner.classList.add("hidden");
      return;
    }
    banner.classList.remove("hidden");
    $("newActiveConflictText").textContent =
      `Phiên ${active.filename} đang ở trạng thái ${formatStateVi(active.state, active.remote_state)}. Hệ thống chặn gửi trùng phiên AI thật cho đến khi phiên này hoàn tất hoặc tạm dừng.`;
    $("openConflictingJobBtn").onclick = () => openJob(active.mode, active.job_id, "processing");
  }

  function setUploadCollapsed(collapsed) {
    const dz = $("dropzone");
    const bar = $("uploadedFileBar");
    if (dz) dz.classList.toggle("hidden", collapsed);
    if (bar) bar.classList.toggle("hidden", !collapsed);
  }

  function resetImportDraft() {
    state.importDraft = {
      filename: "",
      content_b64: "",
      sizeBytes: 0,
      inspect: null,
      sheet: null,
      mapping: {},
      rangeMode: "all",
      startRow: 1,
      endRow: 1,
      validated: null,
      error: ""
    };
    if ($("fileInput")) $("fileInput").value = "";
    if ($("draftErrorBox")) $("draftErrorBox").innerHTML = "";
    if ($("startActionError")) $("startActionError").innerHTML = "";
    if ($("draftConfigCard")) $("draftConfigCard").classList.add("hidden");
    if ($("draftPreviewCard")) $("draftPreviewCard").classList.add("hidden");
    if ($("resetDraftBtn")) $("resetDraftBtn").classList.add("hidden");
    setUploadCollapsed(false);
    invalidateDraft();
  }

  async function handleFileSelected(file) {
    if (!file) return;
    const revision = invalidateDraft();
    $("draftErrorBox").innerHTML = "";
    $("startActionError").innerHTML = "";
    $("draftConfigCard").classList.add("hidden");
    $("resetDraftBtn").classList.remove("hidden");
    let buf;
    try {
      buf = await file.arrayBuffer();
    } catch (_) {
      if (revision === draftRevision) $("draftErrorBox").textContent = "Không thể đọc tệp đã chọn.";
      return;
    }
    if (revision !== draftRevision) return;
    const b64 = arrayBufferToBase64(buf);
    state.importDraft = {
      filename: file.name,
      content_b64: b64,
      sizeBytes: buf.byteLength,
      inspect: null,
      sheet: null,
      mapping: {},
      rangeMode: "all",
      startRow: 1,
      endRow: 1,
      validated: null,
      error: ""
    };
    await inspectCurrentDraft(null);
  }

  async function inspectCurrentDraft(sheetOverride) {
    const draft = state.importDraft;
    const revision = invalidateDraft();
    draft.inspect = null;
    $("mappingGrid").replaceChildren();
    const payload = { filename: draft.filename, content_b64: draft.content_b64 };
    if (sheetOverride) payload.sheet = sheetOverride;

    $("draftErrorBox").innerHTML = "";
    try {
      const resp = await fetch("/api/input/inspect", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      const data = await resp.json();
      if (revision !== draftRevision) return;
      if (!resp.ok) {
        draft.inspect = null;
        draft.validated = null;
        setUploadCollapsed(false);
        $("draftConfigCard").classList.add("hidden");
        $("draftPreviewCard").classList.add("hidden");
        $("draftErrorBox").innerHTML = `<div class="banner banner-fail"><div class="banner-lead"><div><strong>Không thể đọc tệp:</strong> ${escapeHtml(data.error || "Tệp không hợp lệ.")}</div></div></div>`;
        return;
      }
      draft.inspect = data;
      draft.sheet = data.sheet;
      draft.mapping = Object.assign({}, data.mapping || {});
      draft.rangeMode = "all";
      draft.startRow = 1;
      draft.endRow = Math.max(1, data.last_data_row || 1);
      draft.validated = null;

      $("resetDraftBtn").classList.remove("hidden");
      // F10: Collapse upload zone into compact summary bar after successful import
      setUploadCollapsed(true);
      if ($("uploadedFileName")) $("uploadedFileName").textContent = draft.filename;
      if ($("uploadedFileMeta")) {
        const sizeLabel = formatBytes(draft.sizeBytes);
        const parts = [
          `${data.nonblank_rows || 0} dòng dữ liệu`,
          `${(data.headers || []).length} cột`
        ];
        if (sizeLabel) parts.push(sizeLabel);
        $("uploadedFileMeta").textContent = parts.join(" · ");
      }
      renderDraftConfig();

      if (isDraftMappingComplete(draft.mapping) && (data.last_data_row || 0) >= 1) {
        await validateCurrentDraft();
      } else {
        $("draftPreviewCard").classList.add("hidden");
        $("draftErrorBox").innerHTML =
          `<div class="banner banner-warn"><div class="banner-lead"><div>Một số cột bắt buộc chưa tự khớp được. Vui lòng chọn cột ở Bước 2 rồi nhấn <strong>Cập nhật xem trước</strong>.</div></div></div>`;
      }
    } catch (_) {
      if (revision !== draftRevision) return;
      setUploadCollapsed(false);
      $("draftErrorBox").innerHTML = `<div class="banner banner-fail"><div class="banner-lead"><div>Lỗi kết nối máy chủ cục bộ khi đọc tệp.</div></div></div>`;
    }
  }

  function isDraftMappingComplete(mapping) {
    if (!mapping) return false;
    const reqOk = ["provider", "title", "product_type", "size"].every((k) => Boolean(mapping[k]));
    const mediaOk = Boolean(mapping.designs || mapping.thumbnail);
    const chosen = Object.values(mapping).filter(Boolean);
    const distinct = new Set(chosen).size === chosen.length;
    return reqOk && mediaOk && distinct;
  }

  function renderDraftConfig() {
    const draft = state.importDraft;
    const info = draft.inspect;
    if (!info) return;

    $("draftConfigCard").classList.remove("hidden");
    const fmt = (info.format || "").toUpperCase();
    if ($("draftFileBadge")) $("draftFileBadge").textContent = fmt || "Tệp nguồn";
    if ($("draftInspectMeta")) {
      $("draftInspectMeta").textContent =
        `${info.nonblank_rows || 0} dòng có dữ liệu (dòng cuối: ${info.last_data_row || 0}) · ${(info.headers || []).length} cột tiêu đề`;
    }

    const sheetGroup = $("sheetSelectGroup");
    const sheetSelect = $("sheetSelect");
    const sheetBadge = $("sheetCountBadge");
    if (info.worksheets && info.worksheets.length > 0) {
      if (sheetGroup) sheetGroup.classList.remove("hidden");
      sheetSelect.disabled = false;
      sheetBadge.textContent = `${info.worksheets.length} sheet`;
      sheetSelect.innerHTML = info.worksheets
        .map((s) => `<option value="${escapeHtml(s)}" ${s === draft.sheet ? "selected" : ""}>${escapeHtml(s)}</option>`)
        .join("");
    } else {
      if (sheetGroup) sheetGroup.classList.add("hidden");
      sheetSelect.disabled = true;
      sheetBadge.textContent = "CSV";
      sheetSelect.innerHTML = `<option value="">Không có bảng tính (CSV)</option>`;
    }

    $("rangeAllBtn").classList.toggle("active", draft.rangeMode === "all");
    $("rangeCustomBtn").classList.toggle("active", draft.rangeMode === "custom");
    $("rangeAllBtn").textContent = `Toàn bộ (1–${info.last_data_row || 0})`;
    $("customRangeInputs").classList.toggle("hidden", draft.rangeMode !== "custom");
    $("startRowInput").value = String(draft.startRow);
    $("startRowInput").max = String(Math.max(1, info.last_data_row || 1));
    $("endRowInput").value = String(draft.endRow);
    $("endRowInput").max = String(Math.max(1, info.last_data_row || 1));

    const grid = $("mappingGrid");
    grid.innerHTML = FIELD_META.map((f) => {
      const currentVal = draft.mapping[f.key] || "";
      const pill = currentVal
        ? `<span class="badge badge-per">Đã khớp</span>`
        : f.required
          ? `<span class="badge badge-warn">Cần chọn</span>`
          : `<span class="badge">Tùy chọn</span>`;
      const options = [
        `<option value="">${f.required ? "— Chọn cột nguồn —" : "— Bỏ qua cột này —"}</option>`,
        ...(info.headers || []).map(
          (h) => `<option value="${escapeHtml(h)}" ${h === currentVal ? "selected" : ""}>${escapeHtml(h)}</option>`
        )
      ].join("");
      return `
        <div class="field">
          <label for="map_${f.key}"><span>${escapeHtml(f.label)}</span>${pill}</label>
          <select id="map_${f.key}" class="select" data-map-field="${f.key}">${options}</select>
        </div>`;
    }).join("");

    grid.querySelectorAll("select[data-map-field]").forEach((sel) => {
      sel.addEventListener("change", () => {
        const key = sel.getAttribute("data-map-field");
        draft.mapping[key] = sel.value ? sel.value : null;
        invalidateDraft();
        renderDraftConfig();
      });
    });
  }

  async function validateCurrentDraft() {
    const draft = state.importDraft;
    if (!draft.inspect) return;
    const revision = invalidateDraft();
    $("draftErrorBox").innerHTML = "";
    $("startActionError").innerHTML = "";

    const startRow = draft.rangeMode === "custom" ? $("startRowInput").valueAsNumber : 1;
    const endRow =
      draft.rangeMode === "custom"
        ? $("endRowInput").valueAsNumber
        : draft.inspect.last_data_row;

    draft.startRow = startRow;
    draft.endRow = endRow;

    const cleanMapping = {};
    FIELD_META.forEach((f) => {
      cleanMapping[f.key] = draft.mapping[f.key] || null;
    });

    const selection = {
      mapping: cleanMapping,
      start_row: startRow,
      end_row: endRow
    };
    if (draft.sheet) selection.sheet = draft.sheet;

    try {
      const resp = await fetch("/api/validate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          filename: draft.filename,
          content_b64: draft.content_b64,
          selection
        })
      });
      const data = await resp.json();
      if (revision !== draftRevision) return;
      if (!resp.ok) {
        draft.validated = null;
        $("draftPreviewCard").classList.add("hidden");
        $("draftErrorBox").innerHTML = `<div class="banner banner-fail"><div class="banner-lead"><div><strong>Lựa chọn chưa hợp lệ:</strong> ${escapeHtml(data.error || "Vui lòng kiểm tra khớp cột và khoảng dòng.")}</div></div></div>`;
        updateStartButtonsAvailability();
        return;
      }
      draft.validated = data;
      renderDraftPreview();
      updateStartButtonsAvailability();
    } catch (_) {
      if (revision !== draftRevision) return;
      $("draftErrorBox").innerHTML = `<div class="banner banner-fail"><div class="banner-lead"><div>Lỗi xác thực lựa chọn với máy chủ cục bộ.</div></div></div>`;
    }
  }

  function renderDraftPreview() {
    const val = state.importDraft.validated;
    if (!val) return;
    $("draftPreviewCard").classList.remove("hidden");
    const sel = val.selection;
    const rows = val.preview_rows || [];
    const sourceRows = (sel && sel.source_data_rows) || [];

    $("draftSelectedCountBadge").textContent = `${val.row_count} sản phẩm`;
    $("draftPreviewSummary").textContent =
      `Xem trước tối đa 5 dòng đầu · ${formatSelectionRange(sel, val.row_count)}`;
    $("startConfirmSummary").textContent =
      `Sẵn sàng xử lý ${val.row_count} sản phẩm từ "${val.filename}" (${formatSelectionRange(sel, val.row_count)})`;

    let html = `
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Dòng</th>
              <th>Nhà cung cấp</th>
              <th>Tiêu đề sản phẩm</th>
              <th>Loại SP</th>
              <th>Kích thước</th>
              <th>Ảnh nguồn</th>
            </tr>
          </thead>
          <tbody>`;
    rows.forEach((r, i) => {
      const srcNum = sourceRows[i] != null ? sourceRows[i] : i + 1;
      const dCount = (r.designs || "").split("|").map((s) => s.trim()).filter(Boolean).length;
      const hasThumb = Boolean((r.thumbnail || "").trim());
      const mediaTag = dCount > 0
        ? `${dCount} thiết kế${hasThumb ? " + thu nhỏ" : ""}`
        : hasThumb ? "Chỉ ảnh thu nhỏ" : "Thiếu ảnh";
      html += `
        <tr>
          <td class="mono tnum">#${escapeHtml(srcNum)}</td>
          <td>${escapeHtml(r.provider)}</td>
          <td class="truncate" title="${escapeHtml(r.title)}">${escapeHtml(r.title)}</td>
          <td>${escapeHtml(r.product_type)}</td>
          <td>${escapeHtml(r.size)}</td>
          <td><span class="badge ${mediaTag === "Thiếu ảnh" ? "badge-warn" : ""}">${escapeHtml(mediaTag)}</span></td>
        </tr>`;
    });
    html += `</tbody></table></div>`;
    $("draftPreviewTable").innerHTML = html;
  }

  function updateStartButtonsAvailability() {
    const validated = state.importDraft.validated;
    const engineAvail = canStartAI();
    const hasConflict = hasActiveOrUnknownEngineJob();
    const startDemo = $("startBtn");
    const startReal = $("startEngineBtn");
    if (startDemo) startDemo.disabled = !validated || state.submitting;
    if (startReal) {
      startReal.disabled = !validated || !engineAvail || hasConflict || state.submitting;
      startReal.title = !engineAvail
        ? "Chưa kết nối hồ sơ Cloud hợp lệ — mở Cài đặt & Kết nối để bật AI thật"
        : hasConflict
          ? "Đang có phiên AI thật chưa hoàn tất"
          : "";
    }
  }

  async function openMediaScopeConfirmation() {
    const mc = state.modalConnection;
    const sel = $("modalProfileSelect");
    if (mc.state !== "CONNECTED" || !mc.profile_id || !sel) return;
    sel.value = mc.profile_id;
    switchView("settings");
    if (selectedInspection()?.profile_id !== mc.profile_id) await handleModalInspectProfile(mc.profile_id, { keepError: true });
    if (selectedInspection()?.profile_id !== mc.profile_id) return;
    state.modalOnboarding.resumeStartAfterScope = true;
    openScopeDialog("setup_ai");
  }

  async function handleStartEngineJob() {
    const val = state.importDraft.validated;
    if (!val || state.submitting || !canStartAI()) return;
    const budget = $("advMaxRowsInput");
    if (budget && budget.reportValidity && !budget.reportValidity()) return;
    state.submitting = true;
    updateStartButtonsAvailability();
    $("startActionError").innerHTML = "";

    const body = { upload_job_id: val.job_id };
    if (budget && budget.value) body.max_rows = budget.valueAsNumber;
    const autoRes = $("advAutoResumeSelect") ? $("advAutoResumeSelect").value : "default";
    if (autoRes === "true") body.auto_resume = true;
    if (autoRes === "false") body.auto_resume = false;

    const statusText = $("statusText");
    try {
      const resp = await fetch("/api/engine/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body)
      });
      const data = await resp.json();
      if (!resp.ok) {
        statusText.textContent = data.user_message_vi || data.error || "Chưa thể khởi chạy hệ thống AI thật.";
        const msg = MODAL_ERROR_VI[data.error] || statusText.textContent;
        statusText.textContent = msg;
        updateAdminDiag({ action: "start_engine", status: resp.status, error: data.error || null });
        $("startActionError").innerHTML = `<div class="banner banner-fail"><div class="banner-lead"><div>${escapeHtml(msg)}</div></div></div>`;
        if (state.modalConnection.supported === true) {
          await loadModalConnection();
          await loadAdminConfig();
        }
        if (data.error === "MEDIA_SCOPE_REQUIRED") await openMediaScopeConfirmation();
        return;
      }
      state.viewedJob = {
        mode: "v2_engine",
        jobId: data.job_id,
        data,
        results: null,
        resultsSelection: null,
        resultsError: "",
        selectedRowIndex: null,
        filter: "ALL",
        search: ""
      };
      showToast(`Đã khởi chạy phiên AI thật ${data.job_id}`, "");
      await refreshJobs();
      switchView("processing");
      startPollingViewedJob();
    } catch (_) {
      showToast("Không thể kết nối máy chủ cục bộ khi khởi chạy phiên.", "fail");
    } finally {
      state.submitting = false;
      updateStartButtonsAvailability();
    }
  }

  async function handleStartDemoJob() {
    const val = state.importDraft.validated;
    if (!val || state.submitting) return;
    state.submitting = true;
    updateStartButtonsAvailability();
    try {
      const resp = await fetch("/api/start-demo", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ job_id: val.job_id })
      });
      const data = await resp.json();
      if (!resp.ok) {
        $("startActionError").innerHTML = `<div class="banner banner-fail"><div class="banner-lead"><div>${escapeHtml(data.error || "Không thể chạy thử nghiệm.")}</div></div></div>`;
        return;
      }
      state.viewedJob = {
        mode: "demo",
        jobId: data.job_id,
        data,
        results: null,
        resultsSelection: null,
        resultsError: "",
        selectedRowIndex: null,
        filter: "ALL",
        search: ""
      };
      showToast("Đang chạy thử nghiệm (giả lập — không phải AI thật).", "warn");
      await refreshJobs();
      switchView("processing");
      startPollingViewedJob();
    } finally {
      state.submitting = false;
      updateStartButtonsAvailability();
    }
  }

  // --- Screen 3: Processing & Live Monitoring ---
  function stopPolling() {
    if (state.pollTimer) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
  }

  function startPollingViewedJob(minAttempt = null) {
    stopPolling();
    const { mode, jobId } = state.viewedJob;
    if (!mode || !jobId) return;
    const intervalMs = mode === "demo" ? 250 : 900;
    let pending = false;
    const timer = setInterval(async () => {
      if (pending || state.pollTimer !== timer) return;
      if (state.viewedJob.jobId !== jobId || state.viewedJob.mode !== mode) {
        stopPolling();
        return;
      }
      const url = mode === "v2_engine"
        ? `/api/engine/job/${encodeURIComponent(jobId)}`
        : `/api/job/${encodeURIComponent(jobId)}`;
      pending = true;
      try {
        const resp = await fetch(url);
        if (!resp.ok) return;
        const snap = await resp.json();
        if (state.pollTimer !== timer || state.viewedJob.jobId !== jobId || state.viewedJob.mode !== mode) return;
        if (snap.state === "INTERRUPTED" && minAttempt != null && snap.attempt < minAttempt) return;
        if (mode === "v2_engine") updateEngineSnapshot(snap);
        else state.viewedJob.data = snap;
        renderProcessing();
        if (!snap.coordinator_active && ["COMPLETED", "FAILED", "INTERRUPTED", "UNKNOWN", "CANCELLED"].includes(snap.state)) {
          stopPolling();
          await refreshJobs();
          if (state.viewedJob.jobId === jobId && state.viewedJob.mode === mode &&
              state.viewedJob.data === snap && ["COMPLETED", "INTERRUPTED"].includes(snap.state)) {
            await loadResultsForJob(mode, jobId);
          }
        }
      } catch (_) {
        if (state.pollTimer === timer) $("statusText").textContent = "Mất kết nối cục bộ. Đang thử đọc lại trạng thái.";
      } finally {
        pending = false;
      }
    }, intervalMs);
    state.pollTimer = timer;
  }

  function renderProcessing() {
    const job = state.viewedJob.data;
    if (!job) {
      $("processingEmpty").classList.remove("hidden");
      $("processingContent").classList.add("hidden");
      return;
    }
    $("processingEmpty").classList.add("hidden");
    $("processingContent").classList.remove("hidden");

    const isDemo = job.mode === "demo" || job.is_demo;
    $("procFilename").textContent = job.filename || job.job_id;
    const modeBadge = $("procModeBadge");
    modeBadge.textContent = formatProviderLabel(job);
    modeBadge.className = "badge " + (isDemo ? "badge-warn" : "badge-teal");
    const ts = formatTimestampVi(job.created_at);
    $("procMetaLine").textContent =
      `Mã phiên: ${job.job_id} · ${formatSelectionRange(job.selection, job.row_count)}${ts !== "—" ? ` · Tạo lúc: ${ts}` : ""}`;

    const st = job.state;
    const rst = job.remote_state || st;
    let activeIdx = 0;
    if (rst === "PREPARED") activeIdx = 0;
    else if (["STARTING", "SUBMITTING", "QUEUED"].includes(rst) || st === "STARTING") activeIdx = 1;
    else if (rst === "OUTPUT_READY") activeIdx = 3;
    else if (rst === "RUNNING" || st === "RUNNING") activeIdx = 2;
    else if (st === "COMPLETED") activeIdx = 5;
    else if (st === "INTERRUPTED") activeIdx = 3;
    else activeIdx = 2;

    $("procStepper").querySelectorAll(".step-node").forEach((node, idx) => {
      node.className = "step-node";
      if (st === "COMPLETED") {
        node.classList.add("done");
      } else if (st === "FAILED") {
        if (idx < activeIdx) node.classList.add("done");
        else if (idx === activeIdx) node.classList.add("fail");
      } else if (st === "INTERRUPTED" || st === "UNKNOWN") {
        if (idx < activeIdx) node.classList.add("done");
        else if (idx === activeIdx) node.classList.add("warn");
      } else {
        if (idx < activeIdx) node.classList.add("done");
        else if (idx === activeIdx) node.classList.add("active");
      }
    });

    const hasVerified = typeof job.processed === "number" && typeof job.row_count === "number" && job.row_count > 0;
    const pct = hasVerified ? Math.min(100, Math.round((job.processed / job.row_count) * 100)) : 0;
    const isRunningUnverified = ["STARTING", "RUNNING"].includes(st) && !hasVerified;

    $("procProgressLabel").textContent = hasVerified
      ? `${job.processed} / ${job.row_count} sản phẩm đã xác minh (${pct}%)`
      : "Đang chờ xác minh số dòng từ hệ thống xử lý";
    const barFill = $("procProgressFill");
    barFill.className = "progress-fill" + (isRunningUnverified ? " indeterminate" : "");
    barFill.style.width = `${pct}%`;
    $("procProgressBarWrap").setAttribute("aria-valuenow", String(pct));

    $("procEtaLabel").textContent =
      st === "COMPLETED" ? "Đã hoàn tất toàn bộ dòng đã chọn" : "Ước tính còn lại: Chưa có tốc độ trực tiếp";

    $("mState").innerHTML = formatStateHtml(job.state, job.remote_state);
    const duration = jobDuration(job);
    $("mElapsedLabel").textContent = duration.label;
    $("mElapsed").textContent = duration.value;
    $("mElapsed").title = isDemo ? "" : "Tổng thời gian toàn phiên không được ghi nhận.";
    const counts = job.counts || {};
    $("mPer").textContent = counts.PER == null ? "—" : String(counts.PER);
    $("mFix").textContent = counts.FIX == null ? "—" : String(counts.FIX);
    $("mFail").textContent = counts.failed == null ? "—" : String(counts.failed);

    const statusText = $("statusText");
    if (st === "COMPLETED") {
      statusText.textContent = isDemo
        ? `Hoàn tất Chế độ thử nghiệm trong ${formatDuration(job.elapsed_seconds)} (kết quả giả lập).`
        : `Phiên AI thật đã hoàn tất với ${job.processed}/${job.row_count} sản phẩm được xác minh.`;
    } else if (state.submitting && st === "INTERRUPTED") {
      statusText.textContent = "Đang gửi yêu cầu tiếp tục. Tiến độ hiện tại lấy từ checkpoint đã xác minh.";
    } else if (st === "INTERRUPTED") {
      statusText.textContent = job.stop_reason === "COMPUTE_LIMIT"
        ? "Đã lưu tiến độ khi chạm giới hạn xử lý."
        : `Phiên tạm dừng ở ${job.processed}/${job.row_count} sản phẩm. Bạn có thể tải bản xuất một phần hoặc nhấn Tiếp tục phiên.`;
    } else if (job.reconnecting) {
      // A transient status-poll failure (amber): the last verified state and progress stay shown while retrying.
      statusText.textContent = `Đang kết nối lại… (thử lại lần ${job.poll_failures || 1}; tiến độ ${job.processed ?? "?"}/${job.row_count ?? "?"} đã xác minh vẫn giữ nguyên)`;
    } else if (job.recovering) {
      statusText.textContent = "Đang kết nối lại…";
    } else if (job.pause_requested && job.coordinator_active) {
      statusText.textContent = "Đang đợi lượt hiện tại hoàn tất để tạm dừng.";
    } else if (job.recovery_active) {
      statusText.textContent = "Modal đang thử khôi phục các sản phẩm gặp lỗi tải tạm thời.";
    } else if (st === "UNKNOWN") {
      statusText.textContent = "Trạng thái từ xa chưa xác định (UNKNOWN). Không gửi lại phiên mới; hãy nhấn Theo dõi lại.";
    } else if (st === "FAILED") {
      statusText.textContent = job.user_message_vi || job.error_message || "Phiên gặp lỗi kỹ thuật.";
    } else {
      if (job.remote_background && job.remote_state === "RUNNING") {
        statusText.textContent = "Modal đang phân loại. Bạn có thể thoát ứng dụng và mở lại để tải kết quả.";
      } else if (job.remote_background && job.remote_state === "QUEUED" && job.remote_ref) {
        statusText.textContent = "Modal đã nhận phiên và đang xếp hàng. Bạn có thể thoát ứng dụng.";
      } else {
        statusText.textContent = `Đang theo dõi phiên (${formatStateVi(job.state, job.remote_state)}).`;
      }
    }

    const canMonitor = !isDemo && !job.coordinator_active && ["STARTING", "RUNNING", "UNKNOWN"].includes(st);
    const resumeCheck = modalResumeCheck(job);
    const canShowResume = !isDemo && !job.coordinator_active && !job.abandoned && (st === "INTERRUPTED" || job.can_resume_verified_parent);
    const abandonBtn = $("abandonEngineBtn");
    if (abandonBtn) {
      abandonBtn.classList.toggle("hidden", !(canShowResume && job.provider === "modal"));
      abandonBtn.disabled = state.submitting;
    }
    const reopenBtn = $("reopenEngineBtn");
    if (reopenBtn) {
      reopenBtn.classList.toggle("hidden", isDemo || job.coordinator_active || !job.abandoned);
      reopenBtn.disabled = state.submitting;
    }
    const pauseBtn = $("pauseEngineBtn");
    if (pauseBtn) {
      pauseBtn.classList.toggle("hidden", isDemo || job.provider !== "modal" || !job.coordinator_active);
      pauseBtn.disabled = Boolean(job.pause_requested);
    }
    const hasResults = ["COMPLETED", "INTERRUPTED"].includes(st);
    $("procMonitorBtn").classList.toggle("hidden", !canMonitor);
    $("resumeEngineBtn").classList.toggle("hidden", !canShowResume);
    $("resumeEngineBtn").disabled = state.submitting || !resumeCheck.allowed;
    $("resumeEngineBtn").title = resumeCheck.reason || "";
    $("procGoResultsBtn").classList.toggle("hidden", !hasResults);
    $("procGoExportsBtn").classList.toggle("hidden", !job.export_ready);

    const recBox = $("procRecoveryBox");
    if (job.abandoned) {
      recBox.innerHTML = `<div class="banner banner-warn"><div class="banner-lead"><div><strong>Phiên đã được bỏ:</strong> ${escapeHtml(job.processed ?? 0)}/${escapeHtml(job.row_count)} sản phẩm đã xác minh vẫn được giữ và xuất được. Phiên này không còn chặn Cập nhật AI. Để xử lý nốt, hãy Cập nhật AI rồi chạy lại các dòng chưa xong từ cùng tệp, hoặc chọn <strong>Mở lại phiên</strong>.</div></div></div>`;
    } else if (st === "INTERRUPTED" && !resumeCheck.allowed && resumeCheck.reason) {
      recBox.innerHTML = `<div class="banner banner-warn"><div class="banner-lead"><div><strong>Chưa thể tiếp tục trên kết nối hiện tại:</strong> ${escapeHtml(resumeCheck.reason)}</div></div></div>`;
    } else if (st === "INTERRUPTED") {
      recBox.innerHTML = `<div class="banner banner-warn"><div class="banner-lead"><div><strong>Đã lưu điểm dừng an toàn:</strong> ${escapeHtml(job.processed)}/${escapeHtml(job.row_count)} sản phẩm đã được lưu. Nhấn <strong>Tiếp tục phiên</strong> để chạy nốt phần còn lại.</div></div></div>`;
    } else if (job.reconnecting) {
      recBox.innerHTML = `<div class="banner banner-warn"><div class="banner-lead"><div><strong>Đang kết nối lại…</strong> Một lần kiểm tra trạng thái từ xa chưa nhận được trả lời; ứng dụng tự thử lại. Không cần thao tác.</div></div></div>`;
    } else if (st === "UNKNOWN" && !job.recovering) {
      recBox.innerHTML = `<div class="banner banner-warn"><div class="banner-lead"><div><strong>Cảnh báo trạng thái chưa xác định (UNKNOWN):</strong> Tạm mất xác nhận từ máy chủ. <strong>Không tạo phiên trùng</strong> — hãy nhấn <strong>Theo dõi lại</strong>.</div></div></div>`;
    } else {
      recBox.innerHTML = "";
    }

    const errMsg = job.user_message_vi || job.error_message || "";
    $("engineErrorBox").innerHTML = errMsg
      ? `<div class="banner banner-fail"><div class="banner-lead"><div>${escapeHtml(errMsg)}</div></div></div>`
      : "";

    const devicesStr = Array.isArray(job.devices) ? job.devices.map((d) => `CUDA:${d}`).join(", ") : "Không áp dụng";
    const bind = job.modal_connection;
    const bindText = bind && bind.workspace
      ? `${bind.workspace} · ${bind.app || "—"} (${bind.environment || "—"}${bind.deployment_version ? ` · v${bind.deployment_version}` : ""})`
      : !isDemo && (job.provider || "").toLowerCase() === "modal"
        ? "Phiên lịch sử (chưa lưu ràng buộc workspace)"
        : "Không áp dụng";
    $("procProviderDetails").innerHTML = `
      <dt>Chế độ / Nhà cung cấp</dt><dd>${escapeHtml(formatProviderLabel(job))}</dd>
      ${!isDemo && (job.provider || "").toLowerCase() === "modal" ? `<dt>Workspace gắn phiên</dt><dd>${escapeHtml(bindText)}</dd>` : ""}
      <dt>Lượt chạy</dt><dd>${job.attempt != null ? `Lượt #${escapeHtml(job.attempt)}` : "1"}</dd>
      <dt>Thiết bị xử lý</dt><dd>${isDemo ? "Máy cục bộ (Giả lập)" : escapeHtml(devicesStr)}</dd>
      <dt>Thời gian tạo</dt><dd>${escapeHtml(ts)}</dd>
      <dt>Setup tích lũy</dt><dd>${job.setup_seconds != null ? escapeHtml(formatDuration(job.setup_seconds)) : "Chưa có dữ liệu"}</dd>
      ${isDemo ? "" : `<dt>Thời gian worker tích lũy</dt><dd>${job.artifact_elapsed_seconds != null ? escapeHtml(formatDuration(job.artifact_elapsed_seconds)) : "Chưa có dữ liệu"}</dd>`}
      ${isDemo ? "" : `<dt>Gửi → Hoàn tất</dt><dd>${escapeHtml(formatJobTiming(job.timing))}</dd>`}
    `;

    const sel = job.selection;
    $("procSelectionDetails").innerHTML = `
      <dt>Tệp gốc</dt><dd>${escapeHtml(job.filename || "—")}</dd>
      <dt>Bảng tính</dt><dd>${escapeHtml(sel && sel.sheet ? sel.sheet : "CSV / Mặc định")}</dd>
      <dt>Khoảng dòng</dt><dd>${escapeHtml(formatSelectionRange(sel, job.row_count))}</dd>
      <dt>Số sản phẩm</dt><dd class="tnum">${escapeHtml(job.row_count != null ? job.row_count : "—")}</dd>
      <dt>Trạng thái xuất</dt><dd>${job.export_ready ? (job.is_partial_export ? "Bản xuất một phần" : "Sẵn sàng đủ 5 tệp") : "Chưa xuất"}</dd>
    `;

    if (!isDemo) {
      updateAdminDiag({
        job_id: job.job_id,
        provider: job.provider || null,
        modal_connection: job.modal_connection || null,
        state: job.state,
        remote_state: job.remote_state,
        attempt: job.attempt,
        remote_ref: job.remote_ref,
        devices: job.devices,
        processed: job.processed,
        row_count: job.row_count,
        created_at: job.created_at || null
      });
    }
  }

  function updateEngineSnapshot(snap) {
    state.viewedJob.data = snap;
    state.engineJobs = state.engineJobs.map((job) => (job.job_id === snap.job_id ? snap : job));
    if (state.view === "dashboard") renderDashboard();
    if (state.view === "history") renderHistory();
    if (state.view === "exports") renderExportCenter();
  }

  async function handleResumeEngineJob(jobId) {
    const previous = state.engineJobs.find((job) => job.job_id === jobId);
    if (!previous || (previous.state !== "INTERRUPTED" && !previous.can_resume_verified_parent) || previous.coordinator_active || state.submitting) return;
    const check = modalResumeCheck(previous);
    if (!check.allowed) {
      showToast(check.reason || "Không thể tiếp tục phiên trên kết nối hiện tại.", "fail");
      return;
    }
    stopPolling();
    ++resultRevision;
    state.submitting = true;
    state.viewedJob.mode = "v2_engine";
    state.viewedJob.jobId = jobId;
    state.viewedJob.data = previous;
    state.viewedJob.results = null;
    switchView("processing");
    try {
      const resp = await fetch(`/api/engine/resume/${encodeURIComponent(jobId)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({})
      });
      const err = await resp.json();
      if (!resp.ok) {
        if (!err.user_message_vi && MODAL_ERROR_VI[err.error]) err.user_message_vi = MODAL_ERROR_VI[err.error];
        updateAdminDiag({ action: "resume_engine", job_id: jobId, status: resp.status, error: err.error || null });
        showToast(err.user_message_vi || err.error || "Không thể tiếp tục phiên.", "fail");
        if (resp.status === 403) {
          // Cross-workspace or binding mismatch — keep paused state cleanly
          return;
        }
        if (state.viewedJob.jobId === jobId) {
          updateEngineSnapshot({ ...previous, state: "UNKNOWN", remote_state: "UNKNOWN" });
          startPollingViewedJob();
        }
        return;
      }
      if (state.viewedJob.jobId !== jobId || state.viewedJob.mode !== "v2_engine") return;
      const snap = err.state === "INTERRUPTED" && err.attempt === previous.attempt
        ? { ...err, state: "STARTING", remote_state: null }
        : err;
      updateEngineSnapshot(snap);
      showToast(`Đã tiếp tục phiên ${jobId} từ điểm dừng đã xác minh.`, "");
      startPollingViewedJob(previous.attempt == null ? null : previous.attempt + 1);
    } catch (_) {
      if (state.viewedJob.jobId === jobId) {
        updateEngineSnapshot({ ...previous, state: "UNKNOWN", remote_state: "UNKNOWN" });
        startPollingViewedJob();
      }
      showToast("Chưa xác nhận được yêu cầu tiếp tục. Hãy theo dõi phiên hiện có.", "fail");
    } finally {
      state.submitting = false;
      renderProcessing();
    }
  }

  // Explicit, confirmed, non-destructive: the saved results stay; the job just stops being resumable.
  async function handleAbandonEngineJob(jobId, reopen) {
    if (!jobId || state.submitting) return;
    if (!reopen) {
      const typed = window.prompt(
        `Bỏ phiên ${jobId}?

Kết quả đã xác minh vẫn được giữ và xuất được. Phiên sẽ không còn tiếp tục được và không còn chặn việc Cập nhật AI.

Gõ đúng mã phiên để xác nhận:`, "");
      if (typed === null) return;
      if (typed.trim() !== jobId) {
        showToast("Mã phiên không khớp nên chưa bỏ phiên.", "fail");
        return;
      }
    }
    state.submitting = true;
    try {
      const resp = await fetch(`/api/engine/${reopen ? "reopen" : "abandon"}/${encodeURIComponent(jobId)}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ confirm_job_id: jobId })
      });
      const data = await resp.json();
      if (!resp.ok) {
        showToast(data.user_message_vi || data.error || "Không thực hiện được thao tác.", "fail");
        return;
      }
      updateEngineSnapshot(data);
      showToast(reopen ? `Đã mở lại phiên ${jobId}.` : `Đã bỏ phiên ${jobId}. Kết quả đã lưu được giữ nguyên.`, "");
      await refreshJobs();
    } catch (_) {
      showToast("Chưa xác nhận được thao tác. Hãy kiểm tra lại trạng thái phiên.", "fail");
    } finally {
      state.submitting = false;
      renderProcessing();
    }
  }

  async function handleMonitorEngineJob(jobId) {
    if (!jobId || state.submitting) return;
    state.submitting = true;
    try {
      const resp = await fetch(`/api/engine/monitor/${encodeURIComponent(jobId)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({})
      });
      if (resp.ok) {
        const snap = await resp.json();
        state.viewedJob.mode = "v2_engine";
        state.viewedJob.jobId = snap.job_id;
        state.viewedJob.data = snap;
        showToast(`Đang tiếp tục theo dõi phiên ${jobId}.`, "");
        switchView("processing");
        startPollingViewedJob();
      } else {
        const data = await resp.json().catch(() => ({}));
        showToast(data.user_message_vi || MODAL_ERROR_VI[data.error] || data.error || "Không thể theo dõi phiên trên kết nối hiện tại.", "fail");
      }
    } finally {
      state.submitting = false;
    }
  }

  // --- Screen 4: History (F13 real persisted timestamps) ---
  function buildJobsTableHtml(jobs) {
    let html = `
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Tệp nguồn</th>
              <th>Thời gian tạo</th>
              <th>Chế độ</th>
              <th>Trạng thái</th>
              <th>Tiến độ &amp; Kết quả</th>
              <th>Thao tác</th>
            </tr>
          </thead>
          <tbody>`;
    jobs.forEach((j) => {
      const isDemo = j.mode === "demo" || j.is_demo;
      const prog =
        typeof j.processed === "number"
          ? `${j.processed} / ${j.row_count || "?"}`
          : `Chờ xác minh / ${j.row_count || "?"}`;
      const c = j.counts || {};
      const miniCounts =
        typeof c.PER === "number"
          ? `<div style="font-size:0.74rem;color:var(--text-muted);margin-top:2px;" class="tnum"><span style="color:var(--per);">${c.PER} PER</span> · <span style="color:var(--fix);">${c.FIX} FIX</span> · <span style="color:var(--fail);">${c.failed} lỗi</span></div>`
          : "";
      const canMonitor = !isDemo && ["STARTING", "RUNNING", "UNKNOWN"].includes(j.state);
      const resumeCheck = modalResumeCheck(j);
      const showResume = !isDemo && !j.coordinator_active && !j.abandoned && (j.state === "INTERRUPTED" || j.can_resume_verified_parent);
      const canResults = ["COMPLETED", "INTERRUPTED"].includes(j.state);
      const ts = formatTimestampVi(j.created_at);
      html += `
        <tr>
          <td>
            <div style="font-weight:600;max-width:220px;" class="truncate" title="${escapeHtml(j.filename || j.job_id)}">${escapeHtml(j.filename || j.job_id)}</div>
            <div style="color:var(--text-muted);font-size:0.74rem;">${escapeHtml(formatSelectionRange(j.selection, j.row_count))}</div>
          </td>
          <td class="tnum" style="white-space:nowrap;color:var(--text-secondary);font-size:0.79rem;">${escapeHtml(ts)}</td>
          <td><span class="badge ${isDemo ? "badge-warn" : "badge-teal"}">${escapeHtml(formatProviderLabel(j))}</span></td>
          <td><span class="badge ${stateBadgeClass(j.state)}">${escapeHtml(STATE_LABELS_VI[j.state] || j.state)}</span></td>
          <td class="tnum"><strong>${escapeHtml(prog)}</strong>${miniCounts}</td>
          <td>
            <div style="display:flex;gap:6px;flex-wrap:wrap;">
              <button type="button" class="btn btn-secondary btn-sm" data-open-job="${escapeHtml(j.mode)}:${escapeHtml(j.job_id)}" data-target-view="processing">${canMonitor ? "Theo dõi" : "Chi tiết"}</button>
              ${showResume ? `<button type="button" class="btn btn-primary btn-sm" data-resume-job="${escapeHtml(j.job_id)}" ${state.submitting || !resumeCheck.allowed ? "disabled" : ""} title="${escapeHtml(resumeCheck.reason)}">Tiếp tục</button>` : ""}
              ${canResults ? `<button type="button" class="btn btn-ghost btn-sm" data-open-job="${escapeHtml(j.mode)}:${escapeHtml(j.job_id)}" data-target-view="results">Kết quả</button>` : ""}
              ${j.export_ready ? `<button type="button" class="btn btn-ghost btn-sm" data-open-job="${escapeHtml(j.mode)}:${escapeHtml(j.job_id)}" data-target-view="exports">Xuất</button>` : ""}
            </div>
          </td>
        </tr>`;
    });
    html += `</tbody></table></div>`;
    return html;
  }

  function renderHistory() {
    const query = ($("historySearchInput").value || "").trim().toLowerCase();
    const modeFilter = $("historyModeFilter").value;
    const stateFilter = $("historyStateFilter").value;

    const filtered = allHistoryJobs().filter((j) => {
      if (modeFilter !== "all" && j.mode !== modeFilter) return false;
      if (stateFilter === "COMPLETED" && j.state !== "COMPLETED") return false;
      if (stateFilter === "INTERRUPTED" && j.state !== "INTERRUPTED") return false;
      if (stateFilter === "ACTIVE" && !["STARTING", "RUNNING"].includes(j.state)) return false;
      if (stateFilter === "ERROR" && !["FAILED", "UNKNOWN", "CANCELLED"].includes(j.state)) return false;
      if (query) {
        const ws = (j.modal_connection && j.modal_connection.workspace) || "";
        const hay = `${j.filename || ""} ${j.job_id || ""} ${(j.selection && j.selection.sheet) || ""} ${j.provider || ""} ${ws}`.toLowerCase();
        if (!hay.includes(query)) return false;
      }
      return true;
    });

    const wrap = $("historyTableContainer");
    if (!filtered.length) {
      wrap.innerHTML = `<div class="empty-state"><h3>Không tìm thấy phiên phù hợp</h3><p>Thử xóa bộ lọc hoặc tạo phiên phân loại mới.</p></div>`;
      return;
    }
    wrap.innerHTML = buildJobsTableHtml(filtered);
  }

  // --- Screen 5: Results Explorer (F02 Demo vs AI confidence, F03 needs_review, F14 layout) ---
  function populateJobSelectors() {
    const all = allHistoryJobs();
    const currentKey = state.viewedJob.jobId ? `${state.viewedJob.mode}:${state.viewedJob.jobId}` : "";
    const optionsHtml = all.length
      ? all.map((j) => {
          const val = `${j.mode}:${j.job_id}`;
          const ts = formatTimestampVi(j.created_at);
          const label = `${j.filename || j.job_id} · ${j.mode === "demo" ? "Thử nghiệm" : "AI thật"} · ${STATE_LABELS_VI[j.state] || j.state}${ts !== "—" ? ` (${ts})` : ""}`;
          return `<option value="${escapeHtml(val)}" ${val === currentKey ? "selected" : ""}>${escapeHtml(label)}</option>`;
        }).join("")
      : `<option value="">Chưa có phiên nào</option>`;

    if ($("resultsJobSelect")) $("resultsJobSelect").innerHTML = optionsHtml;
    if ($("exportsJobSelect")) $("exportsJobSelect").innerHTML = optionsHtml;
  }

  async function loadResultsForJob(mode, jobId) {
    const revision = ++resultRevision;
    const isCurrent = () => revision === resultRevision && state.viewedJob.jobId === jobId && state.viewedJob.mode === mode;
    if (!isCurrent()) return;
    state.viewedJob.resultsError = "";
    state.viewedJob.results = null;
    state.viewedJob.selectedRowIndex = null;
    if (!mode || !jobId) {
      renderResults();
      return;
    }
    const url = mode === "v2_engine"
      ? `/api/engine/results/${encodeURIComponent(jobId)}`
      : `/api/demo/results/${encodeURIComponent(jobId)}`;
    try {
      const resp = await fetch(url);
      const data = await resp.json();
      if (!isCurrent()) return;
      if (!resp.ok) {
        state.viewedJob.resultsError = data.error || "Kết quả đã xác minh chưa sẵn sàng cho phiên này.";
        renderResults();
        return;
      }
      state.viewedJob.results = data.results || [];
      state.viewedJob.resultsSelection = data.selection || null;
      if (state.viewedJob.results.length > 0) {
        state.viewedJob.selectedRowIndex = state.viewedJob.results[0].row_index;
      }
      const badge = $("navResultsCount");
      if (badge) {
        badge.textContent = String(state.viewedJob.results.length);
        badge.classList.remove("hidden");
      }
      renderResults();
    } catch (_) {
      if (!isCurrent()) return;
      state.viewedJob.resultsError = "Không thể đọc chi tiết kết quả từ máy chủ cục bộ.";
      renderResults();
    }
  }

  function renderResults() {
    const vj = state.viewedJob;
    const rows = vj.results || [];
    const job = vj.data;
    const isDemo = Boolean(job && (job.mode === "demo" || job.is_demo));

    // F02 & F03: Adapt banner clearly for Demo vs Real AI + clarify needs_review is not human approval
    const resBanner = $("resultsNoticeBanner");
    const resBannerText = $("resultsNoticeText");
    if (resBanner && resBannerText) {
      if (isDemo) {
        resBanner.className = "banner banner-warn";
        resBannerText.innerHTML =
          `<strong>Phiên thử nghiệm (Giả lập):</strong> Điểm phần trăm bên dưới là <strong>điểm giả lập cục bộ</strong>, không phải độ tin cậy AI thật và <strong>không phải độ chính xác đo kiểm thực tế</strong>. Cột <em>Cờ rà soát tự động</em> chỉ minh họa quy trình.`;
      } else {
        resBanner.className = "banner banner-teal";
        resBannerText.innerHTML =
          `<strong>Độ tin cậy AI &amp; Rà soát Pilot:</strong> Phần trăm là điểm tự ước lượng của mô hình cho artwork được chọn, <strong>không phải độ chính xác đo kiểm thực tế</strong>. <em>Cờ rà soát tự động</em> không phải phê duyệt của con người — trong pilot bắt buộc rà soát thủ công <strong>100% dòng PER, FIX và FAILED</strong>.`;
      }
    }

    const ts = job ? formatTimestampVi(job.created_at) : "—";
    $("resultsJobSubtitle").textContent = job
      ? `${job.filename} · ${formatProviderLabel(job)} · ${formatSelectionRange(job.selection, job.row_count)}${ts !== "—" ? ` · ${ts}` : ""}`
      : "Chọn một phiên có kết quả đã xác minh";

    $("resultsErrorBox").innerHTML = vj.resultsError
      ? `<div class="banner banner-warn"><div class="banner-lead"><div>${escapeHtml(vj.resultsError)}</div></div></div>`
      : "";

    const cntPer = rows.filter((r) => r.status === "completed" && r.classification === "PER").length;
    const cntFix = rows.filter((r) => r.status === "completed" && r.classification === "FIX").length;
    const cntFail = rows.filter((r) => r.status === "failed").length;
    const cntRev = rows.filter((r) => r.needs_review).length;

    $("rfAll").textContent = String(rows.length);
    $("rfPer").textContent = String(cntPer);
    $("rfFix").textContent = String(cntFix);
    $("rfFail").textContent = String(cntFail);
    $("rfReview").textContent = String(cntRev);

    $("resultsFilterPills").querySelectorAll(".filter-pill").forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-rfilter") === vj.filter);
    });

    const query = (vj.search || "").trim().toLowerCase();
    const filtered = rows.filter((r) => {
      if (vj.filter === "PER" && !(r.status === "completed" && r.classification === "PER")) return false;
      if (vj.filter === "FIX" && !(r.status === "completed" && r.classification === "FIX")) return false;
      if (vj.filter === "FAILED" && r.status !== "failed") return false;
      if (vj.filter === "REVIEW" && !r.needs_review) return false;
      if (query) {
        const src = r.source_row || {};
        const hay = `${src.title || ""} ${src.provider || ""} ${src.product_type || ""} ${r.reason || ""} ${(r.errors || []).join(" ")} ${r.source_data_row || r.row_index}`.toLowerCase();
        if (!hay.includes(query)) return false;
      }
      return true;
    });

    const wrap = $("resultsTableWrap");
    if (!rows.length) {
      wrap.innerHTML = `<div class="empty-state" style="border:1px solid var(--border);border-radius:10px;"><h3>Chưa có bản ghi kết quả</h3><p>Hoàn tất một phiên hoặc chọn phiên đã hoàn tất ở góc phải phía trên.</p></div>`;
      renderResultInspector(null);
      return;
    }
    if (!filtered.length) {
      wrap.innerHTML = `<div class="empty-state" style="border:1px solid var(--border);border-radius:10px;"><h3>Không có dòng nào khớp bộ lọc</h3></div>`;
      renderResultInspector(null);
      return;
    }

    const confColTitle = isDemo ? "Điểm giả lập" : "Độ tin cậy AI";
    let html = `
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Dòng</th>
              <th>Sản phẩm</th>
              <th>Phân loại</th>
              <th>${escapeHtml(confColTitle)}</th>
              <th title="Cờ gợi ý tự động của hệ thống, không phải phê duyệt thủ công">Cờ rà soát tự động</th>
            </tr>
          </thead>
          <tbody>`;
    filtered.forEach((r) => {
      const src = r.source_row || {};
      const rowNum = r.source_data_row != null ? `#${r.source_data_row}` : `#${r.row_index + 1}`;
      const isSelected = r.row_index === vj.selectedRowIndex;
      const clsBadge =
        r.status === "failed"
          ? `<span class="badge badge-fail">FAILED</span>`
          : r.classification === "PER"
            ? `<span class="badge badge-per">PER · Cá nhân hóa</span>`
            : `<span class="badge badge-fix">FIX · Cố định</span>`;
      const confVal = typeof r.confidence === "number" && isFinite(r.confidence) ? Math.round(r.confidence * 100) : null;
      const confHtml = confVal != null
        ? `<span class="conf-meter"><span class="conf-bar ${isDemo ? "demo-bar" : ""}"><span style="width:${confVal}%;"></span></span><span class="mono">${confVal}%</span></span>`
        : `<span style="color:var(--text-muted);">—</span>`;
      const reviewCell = r.needs_review
        ? `<span class="badge badge-warn">Ưu tiên rà soát</span>`
        : `<span style="color:var(--text-muted);font-size:0.79rem;">Không gắn cờ</span>`;
      html += `
        <tr class="clickable ${isSelected ? "selected-row" : ""}" tabindex="0" data-result-row="${r.row_index}">
          <td class="mono tnum">${escapeHtml(rowNum)}</td>
          <td>
            <div class="truncate" style="font-weight:600;max-width:220px;" title="${escapeHtml(src.title || "")}">${escapeHtml(src.title || `Dòng #${r.row_index}`)}</div>
            <div style="font-size:0.74rem;color:var(--text-muted);">${escapeHtml(src.provider || "")}${src.product_type ? " · " + escapeHtml(src.product_type) : ""}</div>
          </td>
          <td>${clsBadge}</td>
          <td>${confHtml}</td>
          <td>${reviewCell}</td>
        </tr>`;
    });
    html += `</tbody></table></div>`;
    wrap.innerHTML = html;

    const selectedObj = filtered.find((r) => r.row_index === vj.selectedRowIndex) || filtered[0];
    vj.selectedRowIndex = selectedObj.row_index;
    renderResultInspector(selectedObj);
  }

  function renderResultInspector(row) {
    const body = $("resultInspectorBody");
    if (!row) {
      body.innerHTML = "Chọn một dòng trong bảng để xem chi tiết, bằng chứng và thông tin media.";
      return;
    }
    const job = state.viewedJob.data;
    const isDemo = Boolean(job && (job.mode === "demo" || job.is_demo));
    const src = row.source_row || {};
    const confLabel = isDemo ? "Điểm giả lập (Demo)" : "Độ tin cậy AI";
    const confVal = typeof row.confidence === "number" && isFinite(row.confidence) ? `${(row.confidence * 100).toFixed(1)}%` : "Không áp dụng";
    const descList = describeEvidence(row.reason).map((d) => `<li>${escapeHtml(d)}</li>`).join("");
    const hasErrors = Array.isArray(row.errors) && row.errors.length > 0;
    const errBadges = hasErrors
      ? row.errors.map((e) => `<span class="badge badge-fail mono" style="margin:2px 4px 2px 0;">${escapeHtml(e)}</span>`).join("")
      : `<span style="color:var(--text-muted);">Không có lỗi</span>`;
    const { design_count: designCount = 0, has_thumbnail: thumbPresent = false, hosts = [] } = row.media || {};
    const srcUsedVi =
      row.source_used === "design" ? "Ảnh thiết kế (design)" :
      row.source_used === "thumbnail" ? "Ảnh thu nhỏ dự phòng (thumbnail)" : "Không có ảnh hợp lệ";

    body.innerHTML = `
      <div style="margin-bottom:10px;display:flex;gap:6px;flex-wrap:wrap;">
        ${row.status === "failed"
          ? `<span class="badge badge-fail">Lỗi xử lý (FAILED)</span>`
          : row.classification === "PER"
            ? `<span class="badge badge-per">Cá nhân hóa (PER)</span>`
            : `<span class="badge badge-fix">Cố định (FIX)</span>`}
        ${row.needs_review ? `<span class="badge badge-warn">Cờ ưu tiên rà soát</span>` : `<span class="badge">Chưa gắn cờ tự động</span>`}
      </div>
      <dl class="detail-kv">
        <dt>Vị trí nguồn</dt><dd class="mono">${row.source_sheet ? `Sheet "${escapeHtml(row.source_sheet)}" · ` : ""}Dòng ${escapeHtml(row.source_data_row != null ? row.source_data_row : row.row_index + 1)}</dd>
        <dt>Tiêu đề</dt><dd>${escapeHtml(src.title || "—")}</dd>
        <dt>Nhà cung cấp</dt><dd>${escapeHtml(src.provider || "—")}</dd>
        <dt>Loại / Kích thước</dt><dd>${escapeHtml(src.product_type || "—")} · ${escapeHtml(src.size || "—")}</dd>
        <dt>${escapeHtml(confLabel)}</dt><dd class="tnum"><strong>${escapeHtml(confVal)}</strong></dd>
        <dt>Ảnh đã dùng</dt><dd>${escapeHtml(srcUsedVi)}</dd>
      </dl>
      <div style="margin-top:10px;">
        <strong style="font-size:0.8rem;color:var(--text-primary);">Giải thích phân loại:</strong>
        <ul style="margin:5px 0 0 18px;padding:0;color:var(--text-secondary);">${descList}</ul>
      </div>
      ${hasErrors ? `
      <div style="margin-top:10px;">
        <strong style="font-size:0.8rem;color:var(--text-primary);">Lỗi kỹ thuật:</strong>
        <div style="margin-top:4px;">${errBadges}</div>
      </div>` : ""}
      <div style="margin-top:12px;padding:10px;border-radius:8px;border:1px solid var(--border);background:var(--bg-canvas);font-size:0.78rem;">
        <strong style="color:var(--text-primary);display:block;margin-bottom:4px;">Ranh giới media an toàn</strong>
        <div>Thiết kế: <strong>${escapeHtml(designCount)}</strong> · Ảnh thu nhỏ: <strong>${thumbPresent ? "Có" : "Không"}</strong></div>
        <div>Tên miền: <span class="mono">${escapeHtml(hosts.length ? hosts.join(", ") : "Không có")}</span></div>
        <div style="color:var(--text-muted);margin-top:4px;">Không tải ảnh trực tiếp từ trình duyệt để bảo vệ ranh giới media.</div>
      </div>`;
  }

  // --- Screen 6: Export Center (F15 prioritize Combined.xlsx & Combined.csv) ---
  function renderExportCard(spec, job, count) {
    const href = `/api/export/${encodeURIComponent(job.mode)}/${encodeURIComponent(job.job_id)}/${encodeURIComponent(spec.key)}`;
    const available = Boolean(job.export_files && job.export_files[spec.key]);
    return `
      <div class="export-card ${spec.featured ? "featured" : ""}">
        <div class="export-card-top">
          <div>
            <div class="export-filename">${escapeHtml(spec.filename)}</div>
            <div style="font-size:0.8rem;color:var(--text-secondary);margin-top:2px;">${escapeHtml(spec.title)}</div>
          </div>
          <span class="badge ${spec.badgeClass} tnum">${count != null ? `${escapeHtml(count)} dòng` : "—"}</span>
        </div>
        <p style="margin:0;font-size:0.8rem;color:var(--text-muted);flex:1;">${escapeHtml(spec.desc)}</p>
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
          <span class="badge">${job.is_partial_export ? "Một phần" : "Đầy đủ"}</span>
          ${available
            ? `<a class="btn ${spec.featured ? "btn-primary" : "btn-secondary"} btn-sm" href="${href}" download="${escapeHtml(spec.filename)}">Tải xuống</a>`
            : `<button class="btn btn-secondary btn-sm" disabled>Chưa sẵn sàng</button>`}
        </div>
      </div>`;
  }

  function renderExportCenter() {
    const job = state.viewedJob.data;
    const banners = $("exportStatusBanners");
    const grid = $("exportCenterGrid");
    if (!job) {
      banners.innerHTML = "";
      grid.innerHTML = `<div class="empty-state"><h3>Chưa chọn phiên để xuất tệp</h3><p>Hoàn tất một phiên hoặc chọn phiên từ danh sách phía trên.</p></div>`;
      return;
    }

    const isDemo = job.mode === "demo" || job.is_demo;
    let bannerHtml = "";
    if (isDemo) {
      bannerHtml += `<div class="banner banner-warn"><div class="banner-lead"><div><strong>Tệp xuất từ Chế độ thử nghiệm (Giả lập):</strong> Không phải kết quả AI thật.</div></div></div>`;
    }
    if (!job.export_ready) {
      bannerHtml += `<div class="banner banner-warn"><div class="banner-lead"><div>Phiên <strong>${escapeHtml(job.filename)}</strong> đang ở trạng thái <strong>${escapeHtml(STATE_LABELS_VI[job.state] || job.state)}</strong> và chưa có tệp xuất.</div></div></div>`;
      banners.innerHTML = bannerHtml;
      grid.innerHTML = "";
      return;
    }
    if (job.is_partial_export) {
      bannerHtml += `<div class="banner banner-warn"><div class="banner-lead"><div><strong>Kết quả một phần:</strong> Các tệp hiện chứa <strong>${escapeHtml(job.processed)} / ${escapeHtml(job.row_count)}</strong> dòng đã xác minh. Tiếp tục phiên để xuất đủ 100%.</div></div></div>`;
    } else {
      const c = job.counts || {};
      bannerHtml += `<div class="banner banner-per"><div class="banner-lead"><div><strong>Bảo toàn số dòng:</strong> ${escapeHtml(c.PER || 0)} PER + ${escapeHtml(c.FIX || 0)} FIX + ${escapeHtml(c.failed || 0)} FAILED = <strong>${escapeHtml(job.processed)} / ${escapeHtml(job.row_count)}</strong> sản phẩm.</div></div></div>`;
    }
    banners.innerHTML = bannerHtml;

    const expCounts = job.export_counts || {};
    const c = job.counts || {};
    const fallbackCounts = {
      personalized_csv: c.PER,
      fixed_csv: c.FIX,
      failed_csv: c.failed,
      combined_csv: job.processed,
      combined_xlsx: job.processed
    };
    const getCount = (key) => (expCounts[key] != null ? expCounts[key] : fallbackCounts[key]);

    grid.innerHTML = `
      <div class="export-section-label">Tệp tổng hợp khuyến nghị (mở trực tiếp trong Excel / bảng tính)</div>
      <div class="export-primary-grid">
        ${PRIMARY_EXPORT_SPECS.map((s) => renderExportCard(s, job, getCount(s.key))).join("")}
      </div>
      <div class="export-section-label">Tệp tách riêng theo từng nhóm kết quả</div>
      <div class="export-secondary-grid">
        ${SECONDARY_EXPORT_SPECS.map((s) => renderExportCard(s, job, getCount(s.key))).join("")}
      </div>`;
  }

  // --- Screen 7: Cloud Connection Management (Task 3) & Settings (F16) ---
  function renderCloudConnection() {
    const badge = $("modalConnBadge");
    const reasonEl = $("modalConnReason");
    const lockNotice = $("modalConnLockNotice");
    const sel = $("modalProfileSelect");
    const connectBtn = $("modalConnectBtn");
    const checkBtn = $("modalCheckBtn");
    const disconnectBtn = $("modalDisconnectBtn");
    const bindingDl = $("modalConnBinding");
    if (!badge || !sel) return;

    const mc = state.modalConnection;
    const lockedByJob = hasActiveOrUnknownEngineJob();
    const busy = Boolean(mc.busy);

    if (lockNotice) lockNotice.classList.toggle("hidden", !lockedByJob || mc.supported !== true);

    if (mc.supported === null) {
      badge.className = "badge";
      badge.textContent = "Đang kiểm tra...";
      reasonEl.textContent = "Đang đọc trạng thái kết nối Cloud từ máy chủ cục bộ.";
      sel.disabled = true;
      connectBtn.disabled = true;
      checkBtn.disabled = true;
      disconnectBtn.disabled = true;
      bindingDl.innerHTML = `<dt>Trạng thái</dt><dd>Đang tải...</dd>`;
      return;
    }

    if (mc.supported === false) {
      badge.className = "badge";
      badge.textContent = "Không khả dụng";
      reasonEl.textContent = "Máy chủ hiện chạy ở chế độ cấu hình cũ (không có API quản lý hồ sơ Modal động). Xem chi tiết ở mục Quản trị kỹ thuật bên dưới.";
      sel.innerHTML = `<option value="">Không khả dụng trên chế độ máy chủ này</option>`;
      sel.disabled = true;
      connectBtn.disabled = true;
      checkBtn.disabled = true;
      disconnectBtn.disabled = true;
      bindingDl.innerHTML = `<dt>Quản lý kết nối</dt><dd>Không khả dụng (chế độ legacy)</dd>`;
      return;
    }

    const lockedJobs = state.engineJobs.filter(j => ["STARTING", "RUNNING", "UNKNOWN"].includes(j.state));
    const reconnectOnly = lockedByJob && mc.state === "DISCONNECTED" && !mc.binding;
    const profiles = (mc.profiles || []).filter(p => !reconnectOnly || lockedJobs.every(job => {
      const binding = job.modal_connection;
      return binding && p.expected_workspace === binding.workspace &&
        p.app === binding.app && p.environment === binding.environment;
    }));
    const prevVal = sel.value;
    let preferredId = "";
    if (profiles.length === 0) {
      sel.innerHTML = `<option value="">Chưa có hồ sơ Modal do IT cấu hình</option>`;
      sel.value = "";
    } else {
      preferredId = profiles.some((p) => p.profile_id === prevVal)
        ? prevVal
        : (profiles.some((p) => p.profile_id === mc.profile_id) ? mc.profile_id : profiles[0].profile_id);
      sel.innerHTML = profiles.map((p) => {
        const exp = formatTimestampVi(p.expires_at);
        const label = `${p.profile_id} · ${p.expected_workspace} · ${p.app}/${p.environment}${exp !== "—" ? ` (hạn ${exp})` : ""}`;
        const selected = p.profile_id === preferredId ? "selected" : "";
        return `<option value="${escapeHtml(p.profile_id)}" ${selected}>${escapeHtml(label)}</option>`;
      }).join("");
      sel.value = preferredId;
    }

    const isConnected = mc.state === "CONNECTED" && Boolean(mc.binding);
    const isInvalid = mc.state === "INVALID";
    const selectingOtherAccount = isConnected && Boolean(preferredId) && preferredId !== mc.profile_id;
    const restoring = Boolean(mc.restoring);

    if (restoring && !mc.verifying) {
      badge.className = "badge";
      badge.textContent = "Đang kết nối lại…";
      reasonEl.textContent = "Ứng dụng đang tự kết nối lại tài khoản Modal đã lưu. Không cần thao tác.";
      connectBtn.textContent = "Đang kết nối lại…";
    } else if (isConnected && mc.verifying) {
      badge.className = "badge badge-per";
      badge.textContent = "Đã kết nối · đang xác minh";
      reasonEl.textContent = "Dùng được ngay: kết nối đã lưu được xác minh lại ở chế độ nền. Nếu xác minh không thành công, ứng dụng báo lý do. Khi gửi phiên, ứng dụng đợi xác minh xong rồi kiểm tra như thường lệ.";
      connectBtn.textContent = "Đang xác minh…";
    } else if (isConnected) {
      badge.className = "badge badge-per";
      badge.textContent = "Đã kết nối · Modal";
      const viewed = profiles.find((p) => p.profile_id === preferredId);
      const viewedInsp = selectedInspection();
      reasonEl.textContent = !selectingOtherAccount
        ? (canStartAI() ? "Đã sẵn sàng phân loại bằng AI thật. Nhấn Mở Phân loại mới để nhập tệp CSV hoặc Excel."
          : mc.observe_only ? OBSERVE_ONLY_VI : "Đã kết nối Modal. Chưa thể gửi phiên mới.")
        : (viewedInsp && viewedInsp.workspace_matches !== false && viewedInsp.infrastructure_ready === false
          ? `Đang xem ${preferredId} (${viewed ? viewed.expected_workspace : ""}). Tài khoản này chưa có hạ tầng AI nên chưa chuyển được; ứng dụng vẫn đang kết nối với ${mc.profile_id}. Nhấn Thiết lập AI để cài đặt cho tài khoản đang xem.`
          : `Đang xem ${preferredId}. Ứng dụng vẫn đang kết nối với ${mc.profile_id}; nhấn Chuyển sang tài khoản này để đổi kết nối.`);
      connectBtn.textContent = busy
        ? "Đang xử lý..."
        : (selectingOtherAccount ? "Chuyển sang tài khoản này" : "Đổi tài khoản");
    } else if (isInvalid) {
      badge.className = "badge badge-fail";
      badge.textContent = "Cần kết nối lại";
      reasonEl.textContent = `${formatModalError(mc.error)} Nhấn Kết nối lại để tiếp tục.`;
      connectBtn.textContent = busy ? "Đang xử lý..." : "Kết nối lại";
    } else {
      badge.className = "badge badge-warn";
      badge.textContent = "Chưa kết nối";
      reasonEl.textContent = profiles.length > 0
        ? (mc.restore_failure
          ? `Không tự kết nối lại được: ${formatModalError(mc.restore_failure)} Chọn tài khoản rồi nhấn Kết nối.`
          : "Chọn tài khoản Modal rồi nhấn Kết nối.")
        : "Nhấn + Thêm tài khoản để đăng nhập Modal. Chế độ thử nghiệm (Demo) vẫn dùng được ngay.";
      connectBtn.textContent = busy ? "Đang xử lý..." : "Kết nối";
    }

    if (reconnectOnly && profiles.length > 0) {
      reasonEl.textContent = "Chọn lại tài khoản gốc rồi nhấn Kết nối để tiếp tục theo dõi phiên đang chạy.";
    }
    sel.disabled = busy || restoring || (lockedByJob && !reconnectOnly) || profiles.length === 0;
    const selected = selectedInspection();
    const setupBusy = state.modalOnboarding.setupSubmitting || ["STARTING", "RUNNING"].includes(state.modalOnboarding.setupJob?.state);
    sel.disabled = sel.disabled || setupBusy || state.modalOnboarding.inspecting;
    const hideConnectForSetup = Boolean(
      selected && !selected.infrastructure_ready && !reconnectOnly && (!isConnected || selectingOtherAccount)
    );
    connectBtn.classList.toggle("hidden", hideConnectForSetup);
    connectBtn.disabled = setupBusy || busy || restoring || (lockedByJob && !reconnectOnly) || profiles.length === 0;
    const scopeConfirmBtn = $("modalScopeConfirmBtn");
    if (scopeConfirmBtn) scopeConfirmBtn.disabled = setupBusy;
    if (checkBtn) checkBtn.disabled = busy || restoring || (!isConnected && !isInvalid);
    disconnectBtn.disabled = busy || restoring || lockedByJob || (!isConnected && !isInvalid);
    const goNewBtn = $("modalGoNewBtn");
    if (goNewBtn) goNewBtn.classList.toggle("hidden", !isConnected);

    const b = mc.binding;
    const activeProfile = profiles.find((p) => p.profile_id === mc.profile_id);
    if (b) {
      bindingDl.innerHTML = `
        <dt>Nhà cung cấp</dt><dd><strong>Modal</strong></dd>
        <dt>Tài khoản đang kết nối</dt><dd class="mono">${escapeHtml(mc.profile_id || "—")}</dd>
        ${isConnected && preferredId && preferredId !== mc.profile_id ? `<dt>Tài khoản đang xem</dt><dd class="mono">${escapeHtml(preferredId)} · ${escapeHtml((profiles.find((p) => p.profile_id === preferredId) || {}).expected_workspace || "—")} (chưa kết nối)</dd>` : ""}
        <dt>Workspace xác minh</dt><dd><strong>${escapeHtml(b.workspace || "—")}</strong></dd>
        <dt>Môi trường</dt><dd class="mono">${escapeHtml(b.environment || "—")}</dd>
        <dt>Ứng dụng triển khai</dt><dd class="mono">${escapeHtml(b.app || "—")}${b.deployment_version != null ? ` (v${escapeHtml(b.deployment_version)})` : ""}</dd>
        <dt>Hạn phê duyệt</dt><dd class="tnum">${escapeHtml(activeProfile ? formatTimestampVi(activeProfile.expires_at) : "—")}</dd>
        <dt>Bảo mật</dt><dd>Chứng thực đọc từ tệp IT cục bộ — không lưu hoặc hiển thị token trên trình duyệt.</dd>
      `;
    } else {
      bindingDl.innerHTML = `
        <dt>Nhà cung cấp</dt><dd>Chưa kết nối (đang ở Chế độ thử nghiệm)</dd>
        <dt>Hồ sơ khả dụng</dt><dd>${escapeHtml(profiles.length)} hồ sơ đã cấu hình cục bộ</dd>
        <dt>Chứng thực</dt><dd>Không tự dùng chứng thực cá nhân mặc định; chỉ dùng tệp chứng thực của hồ sơ đã chọn.</dd>
      `;
    }

    const addBtn = $("modalToggleAddBtn");
    const inspectBtn = $("modalInspectBtn");
    const adminCfgBtn = $("modalToggleAdminCfgBtn");
    const delBtn = $("modalToggleDeleteBtn");
    const nativeBtn = $("onbOpenNativeCredBtn");
    if (addBtn) addBtn.disabled = busy || setupBusy || lockedByJob;
    if (inspectBtn) {
      inspectBtn.disabled = busy || state.modalOnboarding.inspecting || profiles.length === 0;
      inspectBtn.textContent = state.modalOnboarding.inspecting ? "Đang kiểm tra..." : "Kiểm tra workspace";
    }
    if (adminCfgBtn) adminCfgBtn.disabled = busy || setupBusy || lockedByJob || isConnected || profiles.length === 0;
    if (delBtn) delBtn.disabled = busy || setupBusy || lockedByJob || profiles.length === 0;
    if (nativeBtn) {
      nativeBtn.disabled = busy || lockedByJob || !mc.native_credential_supported;
      nativeBtn.title = mc.native_credential_supported
        ? "Mở cửa sổ bảo mật trên Windows (không truyền token qua trình duyệt)"
        : "Chỉ khả dụng khi chạy ứng dụng Windows Desktop (ProductClassifierV2.exe)";
    }

    renderCloudOnboardingPanels();
  }

  function renderCloudOnboardingPanels() {
    const mc = state.modalConnection;
    const onb = state.modalOnboarding;
    const addPanel = $("modalAddAccountPanel");
    const adminCfgPanel = $("modalAdminScopePanel");
    const delPanel = $("modalDeleteConfirmBox");
    const authBox = $("onbAuthFlowBox");
    const inspBox = $("modalInspectionBox");
    const listBox = $("modalProfilesList");
    const sel = $("modalProfileSelect");
    const selectedId = sel ? sel.value : "";

    if (addPanel) addPanel.classList.toggle("hidden", !onb.addOpen || mc.supported !== true);
    if (adminCfgPanel) adminCfgPanel.classList.toggle("hidden", !onb.adminCfgOpen || !selectedId || mc.supported !== true);
    if (delPanel) {
      const showDel = onb.deleteOpen && Boolean(selectedId) && mc.supported === true;
      delPanel.classList.toggle("hidden", !showDel);
      if (showDel) {
        const sum = $("modalDeleteSummary");
        if (sum) sum.innerHTML = `Xóa hồ sơ cục bộ <code class="mono">${escapeHtml(selectedId)}</code> và tệp chứng thực trên máy này.`;
        const inp = $("modalDeleteConfirmInput");
        const btn = $("modalDeleteConfirmBtn");
        if (btn && inp) btn.disabled = inp.value.trim() !== selectedId;
      }
    }

    if (authBox) {
      const flow = onb.authFlow;
      if (!flow) {
        authBox.classList.add("hidden");
        authBox.innerHTML = "";
      } else {
        authBox.classList.remove("hidden");
        if (flow.state === "WAITING" || flow.state === "STARTING") {
          authBox.innerHTML = `
            <div class="banner banner-warn">
              <div class="banner-lead">
                <div>
                  <strong>Đang chờ đăng nhập trên Modal...</strong>
                  ${flow.web_url ? `<a href="${escapeHtml(flow.web_url)}" target="_blank" rel="noopener noreferrer" class="btn btn-primary btn-sm" style="margin-left:8px;">Mở trang Modal</a>` : ""}
                  ${flow.code ? `<span style="margin-left:8px;">Mã: <strong class="mono">${escapeHtml(flow.code)}</strong></span>` : ""}
                  <button type="button" class="btn btn-ghost btn-sm" style="margin-left:8px;" data-cancel-auth="1">Hủy</button>
                </div>
              </div>
            </div>`;
        } else if (flow.state === "COMPLETED") {
          authBox.innerHTML = `<div class="banner banner-per"><div class="banner-lead"><div>Đã liên kết tài khoản <strong class="mono">${escapeHtml(flow.workspace || "")}</strong> (<code class="mono">${escapeHtml(flow.profile_id || "")}</code>).</div></div></div>`;
        } else {
          authBox.innerHTML = `<div class="banner banner-fail"><div class="banner-lead"><div>${escapeHtml(formatModalError(flow.error || "BROWSER_AUTH_FAILED"))}</div></div></div>`;
        }
      }
    }

    if (inspBox) {
      const insp = selectedInspection();
      inspBox.classList.toggle("hidden", !insp);
      inspBox.innerHTML = "";
      if (insp) {
        const job = onb.setupJob?.profile_id === insp.profile_id ? onb.setupJob : null;
        const locked = hasActiveOrUnknownEngineJob() || onb.setupSubmitting || ["STARTING", "RUNNING"].includes(job?.state);
        const updateAvail = Boolean(insp.worker_update_available);
        const connected = mc.state === "CONNECTED" && mc.profile_id === insp.profile_id && !mc.reconcile_only;
        const outdated = insp.readiness_state === "WORKER_VERSION_MISMATCH";
        const ready = insp.infrastructure_ready && insp.worker_compatible !== false;
        const needsScope = connected && draftNeedsMediaScope(insp.profile_id);
        const title = !insp.workspace_matches ? formatModalError(insp.readiness_state)
          : needsScope && canStartAI() ? "Đã kết nối · Tệp đã nhập có nguồn ảnh mới cần Owner/Manager xác nhận"
          : connected ? (canStartAI() ? "Đã kết nối · Sẵn sàng phân loại AI"
            : (outdated ? "Đã kết nối · Cần cập nhật AI để gửi phiên mới" : "Đã kết nối · Chưa thể gửi phiên mới"))
            : insp.approval_expired ? "Phê duyệt AI đã hết hạn · Owner/Manager nhấn Thiết lập AI để gia hạn 7 ngày"
            : outdated ? "Worker Modal cần cập nhật"
              : ready && insp.approval_ready === false ? "Chưa được phê duyệt dùng AI · Owner/Manager nhấn Thiết lập AI"
              : ready ? "Đã có hạ tầng AI · Nhấn Kết nối để sử dụng"
              : "Chưa có hạ tầng AI · Nhấn Thiết lập AI";
        const button = !locked && needsScope && !updateAvail && insp.workspace_matches
          ? `<button type="button" class="btn btn-primary btn-sm" data-setup-action="setup_ai">Xác nhận nguồn ảnh</button>`
          : !locked && (!connected || updateAvail) && insp.workspace_matches && (!ready || !insp.approval_ready || insp.approval_expired || state.importDraft.validated)
          ? `<button type="button" class="btn btn-primary btn-sm" data-setup-action="${outdated ? "update_ai" : "setup_ai"}">${outdated ? "Cập nhật AI" : "Thiết lập AI"}</button>` : "";
        inspBox.innerHTML = `<div class="onboarding-panel">
          <div class="onboarding-panel-header"><strong>${escapeHtml(insp.actual_workspace || insp.expected_workspace)}</strong><span>${escapeHtml(title)}</span></div>
          ${button}${job ? renderSetupJobStatusHtml(job) : ""}
        </div>`;
      }
    }

    if (listBox) {
      const profiles = mc.profiles || [];
      if (mc.supported !== true || profiles.length === 0) {
        listBox.innerHTML = "";
      } else {
        const isConnected = mc.state === "CONNECTED" && Boolean(mc.binding);
        const setupBusy = onb.setupSubmitting || ["STARTING", "RUNNING"].includes(onb.setupJob?.state);
        const lockedByJob = hasActiveOrUnknownEngineJob();
        const rows = profiles.map((p) => {
          const isActive = isConnected && mc.profile_id === p.profile_id;
          const statusBadge = isActive
            ? `<span class="badge badge-per">Đã kết nối</span>`
            : p.has_credentials === false
              ? `<span class="badge badge-fail">Thiếu chứng thực</span>`
              : p.approval?.expired
                ? `<span class="badge badge-fail" title="Hết hạn lúc ${escapeHtml(formatTimestampVi(p.expires_at))}">Hết hạn phê duyệt</span>`
                : p.approval && p.approval.approved_for_ai === false
                  ? `<span class="badge">Chưa phê duyệt AI</span>`
                  : `<span class="badge">Sẵn sàng</span>`;
          const actionDisabled = Boolean(mc.busy || setupBusy || lockedByJob || p.has_credentials === false);
          const actionCell = isActive
            ? `<span style="font-size:0.78rem;color:var(--text-muted);">Đang dùng</span>`
            : `<button type="button" class="btn btn-secondary btn-sm" data-switch-profile="${escapeHtml(p.profile_id)}" ${actionDisabled ? "disabled" : ""}>${isConnected ? "Chuyển sang" : "Kết nối"}</button>`;
          return `
            <tr>
              <td class="mono"><strong>${escapeHtml(p.profile_id)}</strong></td>
              <td class="mono">${escapeHtml(p.expected_workspace)}</td>
              <td>${statusBadge}</td>
              <td>${actionCell}</td>
            </tr>`;
        }).join("");
        listBox.innerHTML = `
          <div style="font-size:0.8rem;font-weight:600;color:var(--text-secondary);margin-bottom:6px;">Tài khoản đã lưu (${profiles.length})</div>
          <div class="table-wrap">
            <table class="data-table">
              <thead><tr><th>Tài khoản</th><th>Workspace</th><th>Trạng thái</th><th>Thao tác</th></tr></thead>
              <tbody>${rows}</tbody>
            </table>
          </div>`;
      }
    }
  }

  function renderSetupJobStatusHtml(job) {
    const update = job.action === "update_ai";
    if (job.state === "RUNNING" || job.state === "STARTING") {
      if (update) return `<div class="banner banner-warn">Đang cập nhật worker Modal. Giữ ứng dụng mở.</div>`;
      return `<div class="banner banner-warn">Đang thiết lập AI (cài ứng dụng và tải 4 mô hình). Giữ ứng dụng mở đến khi hoàn tất.</div>`;
    }
    if (job.state === "COMPLETED") {
      if (update) return `<div class="banner banner-per">Đã cập nhật AI và xác minh worker. Có thể tiếp tục kết nối.</div>`;
      return `<div class="banner banner-per">Đã thiết lập AI hoàn tất. Bạn có thể vào Phân loại mới ngay.</div>`;
    }
    const diag = job.error_stage || job.error_type
      ? ` (bước: ${job.error_stage || "—"}, loại: ${job.error_type || "—"})`
      : "";
    const attempts = Array.isArray(job.error_attempts) ? job.error_attempts : [];
    const detailLine = attempts.length
      ? `<ul style="margin:4px 0 0;font-size:0.82rem;opacity:0.92;">${attempts.slice(0, 8).map((item) => `<li>${escapeHtml(describeBlockedAttempt(item))}</li>`).join("")}${attempts.length > 8 ? `<li>… và ${attempts.length - 8} lần chạy khác</li>` : ""}</ul>`
      : job.error_detail
      ? `<div style="margin-top:4px;font-size:0.82rem;opacity:0.92;">Chi tiết từ Modal: ${escapeHtml(job.error_detail)}</div>`
      : "";
    const confirmBtn = update && job.error === "ATTEMPT_UNVERIFIED" && attempts.some((item) => item.verdict === "unverified")
      ? `<div style="margin-top:6px;"><button type="button" class="btn btn-secondary btn-sm" data-setup-action="update_ai_confirm">Xác nhận đã dừng…</button></div>` : "";
    return `<div class="banner banner-fail"><div class="banner-lead"><div>${escapeHtml(formatModalError(job.error || "DEPLOY_FAILED"))}${escapeHtml(diag)}${detailLine}${confirmBtn}</div></div></div>`;
  }

  function formatJobTiming(timing) {
    // Measured on this machine (total) and by the worker (setup, processing); "?" = not known, never estimated.
    if (!timing || timing.submit_to_completed_seconds == null) return "Chưa có dữ liệu (chỉ đo cho lượt gửi từ RC.28)";
    const part = (label, value) => `${label} ${value == null ? "?" : `${String(value).replace(".", ",")} s`}`;
    return `${formatDuration(timing.submit_to_completed_seconds)} (${[
      part("gửi", timing.submit_seconds), part("chờ GPU + khởi động", timing.queue_and_container_seconds),
      part("setup", timing.setup_seconds), part("xử lý", timing.inference_seconds),
      part("đồng bộ", timing.sync_seconds)].join(" · ")})`;
  }

  function describeBlockedAttempt(item) {
    const what = { running: "đang chạy trên Modal", conflict: "biên nhận không nhất quán",
      unverified: "không xác định được đã dừng", paused: "còn checkpoint có thể Tiếp tục" }[item.verdict] || "chưa xác minh";
    const local = item.local_session;
    const where = local
      ? `phiên cục bộ ${local.folder || "?"}, tạo ${formatTimestampVi(local.created_at) || "?"}, ${local.row_count ?? "?"} dòng, trạng thái cục bộ ${local.state || "?"}`
      : "không có phiên cục bộ tương ứng trên máy này";
    return `Phiên ${item.job_id} lần chạy a${item.attempt} (${where}): ${what}${item.reason ? ` [${item.reason}]` : ""}`;
  }

  function renderSettings() {
    const cfg = state.config;
    if (!cfg) return;
    const badge = $("adminBadge");
    const note = $("adminNote");
    const rawProvider = (cfg.provider || "").toLowerCase();
    const providerName = rawProvider === "modal" ? "Modal" : rawProvider === "kaggle" ? "Kaggle" : "Chưa kết nối";
    const gpuLabel = cfg.gpu_mode === "dual" ? "Đa GPU (2× T4)" : "Đơn GPU (CUDA:0)";

    if (cfg.production_authorized) {
      badge.className = "badge badge-per";
      badge.textContent = `Đã cấp quyền AI thật (${providerName})`;
      note.textContent = `Hệ thống sẵn sàng chạy AI thật trên ${providerName} (${gpuLabel}) với ${cfg.media_hosts_count} tên miền HTTPS được phê duyệt.`;
    } else if (cfg.remote_configured) {
      badge.className = "badge badge-teal";
      badge.textContent = "Đã cấp quyền kiểm thử C03";
      note.textContent = "Chỉ cấu hình kiểm thử kỹ thuật C03 (24 dòng tổng hợp).";
    } else {
      badge.className = "badge badge-warn";
      badge.textContent = "Chưa bật AI thật";
      note.textContent = state.modalConnection.supported === true
        ? "Chọn và xác minh một hồ sơ Modal ở thẻ Kết nối Cloud phía trên để bật AI thật."
        : "Cần quản trị viên cấu hình quyền truy cập hợp lệ trước khi bật AI thật.";
    }

    if ($("c03StartBtn")) $("c03StartBtn").disabled = !cfg.remote_configured;

    const hosts = Array.isArray(cfg.media_hosts) && cfg.media_hosts.length
      ? cfg.media_hosts.join(", ")
      : "Chưa khai báo";
    $("settingsBackendSummary").innerHTML = `
      <dt>Nhà cung cấp</dt><dd><strong>${escapeHtml(providerName)}</strong>${rawProvider === "modal" && cfg.modal_app ? ` (${escapeHtml(cfg.modal_app)} / ${escapeHtml(cfg.modal_environment || "main")})` : ""}</dd>
      <dt>Chế độ GPU</dt><dd>${escapeHtml(gpuLabel)}</dd>
      <dt>Phê duyệt chạy thật</dt><dd>${cfg.production_authorized ? "Sẵn sàng" : "Chưa bật"}</dd>
      <dt>Cờ kiểm tra</dt><dd>Owner: ${cfg.owner_configured ? "✓" : "✗"} · Provider: ${cfg.provider_permitted ? "✓" : "✗"} · Approval: ${cfg.approval_configured ? "✓" : "✗"} · Data: ${cfg.data_approval_configured ? "✓" : "✗"}</dd>
      <dt>Tên miền HTTPS</dt><dd class="mono">${escapeHtml(hosts)}</dd>
      <dt>Giới hạn lượt</dt><dd>Tự động resume: ${cfg.auto_resume ? "Bật" : "Tắt"} · Chu kỳ cập nhật: ${escapeHtml(cfg.poll_interval_seconds)}s · Tối đa: ${escapeHtml(cfg.max_seconds || 1800)}s</dd>
      <dt>Bảo mật bí mật</dt><dd>Token &amp; mã phê duyệt được ẩn hoàn toàn khỏi giao diện và API trình duyệt.</dd>
    `;
  }

  // --- Admin C03 Synthetic Verification (Collapsed Technical Admin) ---
  function updateRemoteMetrics(data) {
    $("c03Metrics").classList.remove("hidden");
    $("rState").textContent = formatStateVi(data.state);
    $("rElapsed").textContent = formatDuration(Number(data.elapsed_seconds || 0));
    $("rPer").textContent = data.counts.PER == null ? "—" : data.counts.PER;
    $("rFix").textContent = data.counts.FIX == null ? "—" : data.counts.FIX;
    $("rFail").textContent = data.counts.failed == null ? "—" : data.counts.failed;
    const procText = data.processed == null ? "Đang chờ kết quả xác minh" : `Đã xử lý ${data.processed} / ${data.row_count}`;
    $("c03ProgressNote").textContent = `Lượt ${data.attempt} · ${procText}`;
    $("c03ErrorBox").innerHTML = data.error_message
      ? `<div class="banner banner-fail"><div class="banner-lead"><div>${escapeHtml(data.error_message)}</div></div></div>` : "";
    $("c03ResumeBtn").classList.toggle("hidden", data.state !== "PARTIAL");
    if (data.export_ready) {
      $("c03ExportLinks").innerHTML = Object.entries(data.export_files).map(([key, name]) =>
        `<a class="btn btn-secondary btn-sm" href="/api/export/c03_remote/${encodeURIComponent(data.job_id)}/${encodeURIComponent(key)}" download="${escapeHtml(name)}">Tải ${escapeHtml(name)}</a>`
      ).join("");
    }
  }

  async function pollC03Job() {
    if (!state.c03JobId) return;
    const resp = await fetch(`/api/remote/job/${encodeURIComponent(state.c03JobId)}`);
    const d = await resp.json();
    updateRemoteMetrics(d);
    if (["COMPLETED", "FAILED", "CANCELLED"].includes(d.state) || d.error_message) {
      clearInterval(state.c03Timer);
      state.c03Timer = null;
      $("c03StartBtn").disabled = false;
      $("c03StatusText").textContent = `Phiên C03 kết thúc: ${formatStateVi(d.state)}`;
    }
  }

  // --- Open Saved Job Helper ---
  async function openJob(mode, jobId, targetView) {
    stopPolling();
    ++resultRevision;
    const found = allHistoryJobs().find((j) => j.mode === mode && j.job_id === jobId);
    state.viewedJob.mode = mode;
    state.viewedJob.jobId = jobId;
    state.viewedJob.data = found || null;
    state.viewedJob.results = null;
    state.viewedJob.resultsError = "";
    state.viewedJob.selectedRowIndex = null;

    if (mode === "v2_engine" && found && ["STARTING", "RUNNING", "UNKNOWN"].includes(found.state)) {
      await handleMonitorEngineJob(jobId);
      return;
    }

    switchView(targetView || "processing");
    if (found && ["STARTING", "RUNNING"].includes(found.state)) {
      startPollingViewedJob();
    }
    if (targetView === "results" || (found && ["COMPLETED", "INTERRUPTED"].includes(found.state))) {
      await loadResultsForJob(mode, jobId);
    }
  }

  // --- Event Binding ---
  function bindEvents() {
    document.querySelectorAll("[data-nav]").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.getAttribute("data-nav")));
    });

    $("topbarNewBtn").addEventListener("click", () => switchView("new"));
    $("mobileMenuBtn").addEventListener("click", () => $("sidebar").classList.toggle("open"));

    // Theme controls (F17)
    const toggleTheme = () => applyTheme(state.theme === "dark" ? "light" : "dark");
    $("topbarThemeBtn").addEventListener("click", toggleTheme);
    document.querySelectorAll("[data-theme-choice]").forEach((btn) => {
      btn.addEventListener("click", () => applyTheme(btn.getAttribute("data-theme-choice")));
    });

    // Dashboard scope switcher (F01)
    document.querySelectorAll("[data-dash-scope]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.dashScope = btn.getAttribute("data-dash-scope");
        renderDashboard();
      });
    });

    $("modalScopeCancelBtn")?.addEventListener("click", () => {
      state.modalOnboarding.resumeStartAfterScope = false;
      $("modalScopeDialog").close();
    });
    $("modalScopeDialog")?.addEventListener("cancel", () => { state.modalOnboarding.resumeStartAfterScope = false; });
    $("modalScopeConfirmBtn")?.addEventListener("click", handleWorkspaceSetupStart);

    // Cloud Connection Management & Account Onboarding controls
    if ($("modalConnectBtn")) $("modalConnectBtn").addEventListener("click", handleModalSelect);
    if ($("modalCheckBtn")) $("modalCheckBtn").addEventListener("click", handleModalCheck);
    if ($("modalDisconnectBtn")) $("modalDisconnectBtn").addEventListener("click", handleModalDisconnect);
    if ($("modalProfileSelect")) $("modalProfileSelect").addEventListener("change", () => {
      state.modalOnboarding.deleteOpen = false;
      state.modalOnboarding.adminCfgOpen = false;
      state.modalOnboarding.setupOpen = false;
      renderCloudConnection();
      handleModalInspectProfile();
    });
    if ($("modalToggleAddBtn")) $("modalToggleAddBtn").addEventListener("click", () => {
      state.modalOnboarding.addOpen = !state.modalOnboarding.addOpen;
      if (state.modalOnboarding.addOpen) {
        state.modalOnboarding.deleteOpen = false;
        state.modalOnboarding.adminCfgOpen = false;
      }
      renderCloudOnboardingPanels();
    });
    if ($("modalCloseAddBtn")) $("modalCloseAddBtn").addEventListener("click", () => {
      state.modalOnboarding.addOpen = false;
      renderCloudOnboardingPanels();
    });
    if ($("modalToggleAdminCfgBtn")) $("modalToggleAdminCfgBtn").addEventListener("click", () => {
      state.modalOnboarding.adminCfgOpen = !state.modalOnboarding.adminCfgOpen;
      if (state.modalOnboarding.adminCfgOpen) {
        state.modalOnboarding.addOpen = false;
        state.modalOnboarding.deleteOpen = false;
        const sel = $("modalProfileSelect");
        if (sel && sel.value) populateAdminScopeForm(sel.value);
      }
      renderCloudOnboardingPanels();
    });
    if ($("modalCloseAdminCfgBtn")) $("modalCloseAdminCfgBtn").addEventListener("click", () => {
      state.modalOnboarding.adminCfgOpen = false;
      renderCloudOnboardingPanels();
    });
    if ($("admSaveScopeBtn")) $("admSaveScopeBtn").addEventListener("click", handleAdminScopeSave);
    if ($("modalInspectBtn")) $("modalInspectBtn").addEventListener("click", () => handleModalInspectProfile());
    if ($("modalRefreshConnBtn")) $("modalRefreshConnBtn").addEventListener("click", () => loadModalConnection());
    if ($("modalToggleDeleteBtn")) $("modalToggleDeleteBtn").addEventListener("click", () => {
      state.modalOnboarding.deleteOpen = !state.modalOnboarding.deleteOpen;
      if (state.modalOnboarding.deleteOpen) {
        state.modalOnboarding.addOpen = false;
        state.modalOnboarding.adminCfgOpen = false;
      }
      const inp = $("modalDeleteConfirmInput");
      if (inp) inp.value = "";
      renderCloudOnboardingPanels();
    });
    if ($("modalCancelDeleteBtn")) $("modalCancelDeleteBtn").addEventListener("click", () => {
      state.modalOnboarding.deleteOpen = false;
      renderCloudOnboardingPanels();
    });
    if ($("modalDeleteConfirmInput")) $("modalDeleteConfirmInput").addEventListener("input", renderCloudOnboardingPanels);
    if ($("modalDeleteConfirmBtn")) $("modalDeleteConfirmBtn").addEventListener("click", handleModalDeleteProfile);
    if ($("onbStartBrowserAuthBtn")) $("onbStartBrowserAuthBtn").addEventListener("click", handleOnboardingBrowserAuthStart);
    if ($("onbOpenNativeCredBtn")) $("onbOpenNativeCredBtn").addEventListener("click", handleOnboardingNativeCredential);

    document.addEventListener("click", (ev) => {
      const goBtn = ev.target.closest("[data-go]");
      if (goBtn) {
        switchView(goBtn.getAttribute("data-go"));
        return;
      }
      const openBtn = ev.target.closest("[data-open-job]");
      if (openBtn) {
        const [mode, jobId] = openBtn.getAttribute("data-open-job").split(":");
        openJob(mode, jobId, openBtn.getAttribute("data-target-view") || "processing");
        return;
      }
      const resBtn = ev.target.closest("[data-resume-job]");
      if (resBtn) {
        handleResumeEngineJob(resBtn.getAttribute("data-resume-job"));
        return;
      }
      const cancelAuthBtn = ev.target.closest("[data-cancel-auth]");
      if (cancelAuthBtn) {
        handleOnboardingBrowserAuthCancel();
        return;
      }
      const setupBtn = ev.target.closest("[data-setup-action]");
      if (setupBtn) {
        openScopeDialog(setupBtn.getAttribute("data-setup-action"));
        return;
      }
      const switchProfileBtn = ev.target.closest("[data-switch-profile]");
      if (switchProfileBtn) {
        handleSwitchProfile(switchProfileBtn.getAttribute("data-switch-profile"));
        return;
      }
      const resultRow = ev.target.closest("tr[data-result-row]");
      if (resultRow) {
        state.viewedJob.selectedRowIndex = parseInt(resultRow.getAttribute("data-result-row"), 10);
        renderResults();
      }
    });

    document.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape") {
        $("sidebar").classList.remove("open");
      }
      if (ev.altKey && !ev.ctrlKey && !ev.metaKey) {
        const map = { "1": "dashboard", "2": "new", "3": "processing", "4": "history", "5": "results", "6": "exports", "7": "settings" };
        if (map[ev.key]) {
          ev.preventDefault();
          switchView(map[ev.key]);
        }
      }
      if (ev.key === "Enter" && document.activeElement && document.activeElement.matches("tr[data-result-row]")) {
        state.viewedJob.selectedRowIndex = parseInt(document.activeElement.getAttribute("data-result-row"), 10);
        renderResults();
      }
    });

    // New Classification
    const dropzone = $("dropzone");
    const fileInput = $("fileInput");
    $("browseBtn").addEventListener("click", (e) => { e.stopPropagation(); fileInput.click(); });
    dropzone.addEventListener("click", () => fileInput.click());
    dropzone.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fileInput.click(); }
    });
    fileInput.addEventListener("change", () => {
      if (fileInput.files.length > 0) handleFileSelected(fileInput.files[0]);
    });
    dropzone.addEventListener("dragover", (e) => { e.preventDefault(); dropzone.classList.add("dragover"); });
    dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
    dropzone.addEventListener("drop", (e) => {
      e.preventDefault();
      dropzone.classList.remove("dragover");
      if (e.dataTransfer.files.length > 0) handleFileSelected(e.dataTransfer.files[0]);
    });

    $("resetDraftBtn").addEventListener("click", resetImportDraft);
    $("sheetSelect").addEventListener("change", () => {
      const sheet = $("sheetSelect").value;
      if (sheet) inspectCurrentDraft(sheet);
    });
    $("rangeAllBtn").addEventListener("click", () => {
      if (!state.importDraft.inspect) return;
      invalidateDraft();
      state.importDraft.rangeMode = "all";
      renderDraftConfig();
      if (isDraftMappingComplete(state.importDraft.mapping)) validateCurrentDraft();
    });
    $("rangeCustomBtn").addEventListener("click", () => {
      if (!state.importDraft.inspect) return;
      invalidateDraft();
      state.importDraft.rangeMode = "custom";
      renderDraftConfig();
    });
    for (const [id, key] of [["startRowInput", "startRow"], ["endRowInput", "endRow"]]) {
      $(id).addEventListener("input", (event) => {
        if (!state.importDraft.inspect) return;
        state.importDraft[key] = event.target.value;
        invalidateDraft();
      });
    }
    $("validateSelectionBtn").addEventListener("click", validateCurrentDraft);
    $("startEngineBtn").addEventListener("click", handleStartEngineJob);
    $("startBtn").addEventListener("click", handleStartDemoJob);

    // Processing
    $("pauseEngineBtn")?.addEventListener("click", async () => {
      const button = $("pauseEngineBtn");
      const id = state.viewedJob.jobId;
      if (!id || button.disabled) return;
      button.disabled = true;
      try {
        const response = await fetch(`/api/engine/pause/${encodeURIComponent(id)}`, {
          method: "POST", headers: { "Content-Type": "application/json" }, body: "{}"
        });
        if (!response.ok) throw new Error("pause");
        const snapshot = await response.json();
        if (state.viewedJob.jobId === id) {
          updateEngineSnapshot(snapshot);
          renderProcessing();
        }
      } catch (_) {
        button.disabled = false;
        showToast("Chưa xác nhận được tạm dừng an toàn.", "fail");
      }
    });
    $("resumeEngineBtn").addEventListener("click", () => handleResumeEngineJob(state.viewedJob.jobId));
    $("abandonEngineBtn")?.addEventListener("click", () => handleAbandonEngineJob(state.viewedJob.jobId, false));
    $("reopenEngineBtn")?.addEventListener("click", () => handleAbandonEngineJob(state.viewedJob.jobId, true));
    $("procMonitorBtn").addEventListener("click", () => handleMonitorEngineJob(state.viewedJob.jobId));
    $("procGoResultsBtn").addEventListener("click", () => switchView("results"));
    $("procGoExportsBtn").addEventListener("click", () => switchView("exports"));

    // History
    $("refreshHistoryBtn").addEventListener("click", refreshJobs);
    $("historySearchInput").addEventListener("input", renderHistory);
    $("historyModeFilter").addEventListener("change", renderHistory);
    $("historyStateFilter").addEventListener("change", renderHistory);

    // Results
    $("resultsJobSelect").addEventListener("change", () => {
      const val = $("resultsJobSelect").value;
      if (!val) return;
      const [mode, jobId] = val.split(":");
      openJob(mode, jobId, "results");
    });
    $("resultsFilterPills").querySelectorAll(".filter-pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.viewedJob.filter = btn.getAttribute("data-rfilter");
        renderResults();
      });
    });
    $("resultsSearchInput").addEventListener("input", () => {
      state.viewedJob.search = $("resultsSearchInput").value;
      renderResults();
    });

    // Exports
    $("exportsJobSelect").addEventListener("change", () => {
      const val = $("exportsJobSelect").value;
      if (!val) return;
      const [mode, jobId] = val.split(":");
      const found = allHistoryJobs().find((j) => j.mode === mode && j.job_id === jobId);
      state.viewedJob.mode = mode;
      state.viewedJob.jobId = jobId;
      state.viewedJob.data = found || null;
      renderExportCenter();
    });

    // Admin C03 synthetic verification
    $("c03StartBtn").addEventListener("click", async () => {
      $("c03StartBtn").disabled = true;
      $("c03StatusText").textContent = "Đang gửi phiên kiểm thử C03...";
      const resp = await fetch("/api/remote/start-synthetic", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({})
      });
      const data = await resp.json();
      if (!resp.ok) {
        $("c03ErrorBox").innerHTML = `<div class="banner banner-fail"><div class="banner-lead"><div>${escapeHtml(data.error)}</div></div></div>`;
        $("c03StartBtn").disabled = false;
        return;
      }
      state.c03JobId = data.job_id;
      updateRemoteMetrics(data);
      state.c03Timer = setInterval(pollC03Job, 1000);
    });

    $("c03ResumeBtn").addEventListener("click", async () => {
      if (!state.c03JobId) return;
      $("c03ResumeBtn").classList.add("hidden");
      const resp = await fetch(`/api/remote/resume/${encodeURIComponent(state.c03JobId)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({})
      });
      if (resp.ok) {
        updateRemoteMetrics(await resp.json());
        if (!state.c03Timer) state.c03Timer = setInterval(pollC03Job, 1000);
      }
    });
  }

  // --- Bootstrap ---
  initTheme();
  bindEvents();
  loadAdminConfig();
  loadModalConnection();
  refreshJobs();

  // Keep Modal jobs and the saved-profile auto-reconnect in sync without a manual reload.
  const bootedAt = Date.now();
  let updateFlagChecks = 0;
  setInterval(() => {
    if (document.hidden) return;
    const mc = state.modalConnection;
    if (mc.supported && (mc.state !== "CONNECTED" || mc.verifying) && !mc.busy && !state.modalOnboarding.inspecting &&
        (mc.restoring || Date.now() - bootedAt < 120000)) loadModalConnection();
    if (mc.supported && mc.state === "CONNECTED" && mc.worker_update_available && !mc.busy && updateFlagChecks < 8 &&
        !(mc.profiles || []).some((p) => p.profile_id === mc.profile_id && p.last_inspection?.worker_update_available)) {
      updateFlagChecks += 1;  // The optional-update flag is computed in the background after connecting.
      loadModalConnection();
    }
    if (hasActiveOrUnknownEngineJob()) {
      refreshJobs();
      const viewed = state.viewedJob;
      if (!state.pollTimer && viewed.mode === "v2_engine" && viewed.jobId &&
          state.engineJobs.some((j) => j.job_id === viewed.jobId && ["STARTING", "RUNNING", "UNKNOWN"].includes(j.state))) {
        startPollingViewedJob();
      }
    }
  }, 2000);
})();
