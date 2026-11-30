(function () {
  "use strict";

  const VIEW_META = {
    dashboard: {
      title: "Tổng quan",
      subtitle: "Theo dõi phiên phân loại, phân bổ PER/FIX và tiến độ đã xác minh."
    },
    new: {
      title: "Phân loại mới",
      subtitle: "Nhập CSV/XLSX, chọn worksheet, ánh xạ cột, khoảng dòng và bắt đầu phiên mới."
    },
    processing: {
      title: "Đang xử lý",
      subtitle: "Giám sát trạng thái phiên từ checkpoint đã xác minh (không bịa tiến độ thời gian thực)."
    },
    history: {
      title: "Lịch sử phiên",
      subtitle: "Tra cứu phiên đã lưu cục bộ, mở lại kết quả hoặc tiếp tục từ checkpoint."
    },
    results: {
      title: "Kết quả chi tiết",
      subtitle: "Lọc theo PER, FIX, FAILED, cờ cần rà soát và xem giải thích bằng chứng."
    },
    exports: {
      title: "Trung tâm xuất tệp",
      subtitle: "Tải đầy đủ 5 tệp chuẩn CSV/XLSX bảo toàn dữ liệu gốc và chống công thức độc hại."
    },
    settings: {
      title: "Cài đặt & Quản trị",
      subtitle: "Giao diện Sáng/Tối, trạng thái backend đã cấu hình và chẩn đoán kỹ thuật."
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
    UNKNOWN: "Không xác định",
    INVALID: "Tệp không hợp lệ"
  };

  const FIELD_META = [
    { key: "provider", label: "Nhà cung cấp (provider)", required: true },
    { key: "title", label: "Tiêu đề sản phẩm (title)", required: true },
    { key: "product_type", label: "Loại sản phẩm (product_type)", required: true },
    { key: "size", label: "Kích thước (size)", required: true },
    { key: "designs", label: "Đường dẫn thiết kế (designs)", required: false, media: true },
    { key: "thumbnail", label: "Ảnh thu nhỏ (thumbnail)", required: false, media: true }
  ];

  const EVIDENCE_DESC_VI = {
    personal_photo: "Có ảnh chụp người thật mang tính cá nhân trên vùng in.",
    personal_text: "Có tên riêng, họ gia đình hoặc thông điệp cá nhân hóa cụ thể.",
    personal_collage: "Bố cục ghép ảnh kỷ niệm / gia đình mang tính cá nhân.",
    personal_subject: "Chủ thể cá nhân hóa (người/thú cưng riêng kèm ngữ cảnh cá nhân).",
    commercial_art: "Đồ họa thương mại hoặc fan art cố định, không có dấu hiệu cá nhân.",
    generic_design: "Thiết kế mẫu chung, họa tiết lặp, phong cảnh hoặc chữ chung.",
    ambiguous: "Bằng chứng chưa thật rõ ràng — đã gắn cờ cần nhân viên rà soát.",
    V2_PERSONAL_PHOTO: "Bằng chứng ảnh chụp cá nhân (V2).",
    V2_PERSONAL_NAME: "Bằng chứng tên riêng cá nhân hóa (V2).",
    V2_GENERIC_ART: "Đồ họa thương mại / thiết kế cố định (V2).",
    V2_GENERIC_TYPOGRAPHY: "Typography chung không mang dấu hiệu cá nhân (V2).",
    V2_REVIEW_AMBIGUOUS: "Trường hợp nhập nhằng, nên rà soát thủ công.",
    MEDIA_UNREACHABLE: "Không truy cập hoặc tải được tệp media sản phẩm.",
    NO_DECODABLE_MEDIA: "Không giải mã được bất kỳ ảnh thiết kế hay thumbnail nào.",
    NO_VALID_INFERENCE: "Mô hình không trả về kết quả suy luận hợp lệ.",
    MEDIA_ERROR: "Có ít nhất một đường dẫn ảnh gặp lỗi khi tải/giải mã."
  };

  const EXPORT_SPECS = [
    {
      key: "personalized_csv",
      filename: "Personalized.csv",
      title: "Cá nhân hóa (PER)",
      badgeClass: "badge-per",
      desc: "Danh sách sản phẩm được phân loại Cá nhân hóa (PER), đầy đủ 6 cột gốc và độ tin cậy."
    },
    {
      key: "fixed_csv",
      filename: "Fixed.csv",
      title: "Cố định (FIX)",
      badgeClass: "badge-fix",
      desc: "Danh sách sản phẩm thiết kế Cố định (FIX), giữ nguyên thứ tự index gốc."
    },
    {
      key: "failed_csv",
      filename: "Failed.csv",
      title: "Lỗi xử lý (FAILED)",
      badgeClass: "badge-fail",
      desc: "Các dòng lỗi kỹ thuật (thiếu/hỏng media hoặc lỗi suy luận). Cột classification để trống."
    },
    {
      key: "combined_csv",
      filename: "Combined.csv",
      title: "Tổng hợp CSV",
      badgeClass: "badge-teal",
      desc: "Toàn bộ dòng đã xử lý theo thứ tự gốc (UTF-8 BOM, dấu ;, chống công thức độc hại)."
    },
    {
      key: "combined_xlsx",
      filename: "Combined.xlsx",
      title: "Tổng hợp Excel",
      badgeClass: "badge-teal",
      desc: "Sổ tính Excel chuẩn mở trực tiếp bằng Microsoft Excel, bảo toàn tiếng Việt và 6 cột gốc."
    }
  ];

  // --- Separated Application State ---
  const state = {
    view: "dashboard",
    theme: "dark",
    config: null,
    submitting: false,
    // Separate state #1: New file import draft (never mixed with viewedJob)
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
    // Separate state #2: Currently viewed/monitored saved or active job
    viewedJob: {
      mode: null, // "v2_engine" | "demo"
      jobId: null,
      data: null,
      results: null,
      resultsSelection: null,
      resultsError: "",
      selectedRowIndex: null,
      filter: "ALL",
      search: ""
    },
    // Separate state #3: Saved jobs history (C05 persisted + in-session demo)
    engineJobs: [],
    demoJobs: [],
    // Separate state #4: Admin C03 synthetic verification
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
    $("draftPreviewCard").classList.add("hidden");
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

  function formatStateVi(st, remoteState) {
    if (!st) return "—";
    const vi = STATE_LABELS_VI[st] || st;
    const code = remoteState && remoteState !== st ? `${st} / ${remoteState}` : st;
    return `${vi} (${code})`;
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
    const label = isDemo ? "Thời gian Demo" :
      `Thời gian lượt${attempt != null ? ` #${attempt}` : ""} đã xác minh`;
    return { label, value: typeof seconds === "number" ? formatDuration(seconds) : "—" };
  }

  function formatProviderLabel(job) {
    if (!job) return "—";
    if (job.mode === "demo" || job.is_demo) return "Giả lập cục bộ (Demo)";
    const p = (job.provider || "").toLowerCase();
    if (p === "modal") return "Modal (AI thật · C05)";
    if (p === "kaggle") return "Kaggle (AI thật · C05)";
    return p || "Nhà cung cấp chưa xác định";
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

  // --- Theme Management ---
  function applyTheme(theme) {
    const safe = theme === "light" ? "light" : "dark";
    state.theme = safe;
    document.documentElement.setAttribute("data-theme", safe);
    try {
      localStorage.setItem("pcv2_theme", safe);
    } catch (_) {}
    const isDark = safe === "dark";
    const topLabel = $("topbarThemeLabel");
    if (topLabel) topLabel.textContent = isDark ? "Giao diện Tối" : "Giao diện Sáng";
    const sideIcon = $("sidebarThemeIcon");
    const sideLabel = $("sidebarThemeLabel");
    if (sideIcon) sideIcon.textContent = isDark ? "☀" : "☾";
    if (sideLabel) sideLabel.textContent = isDark ? "Chuyển sang giao diện Sáng" : "Chuyển sang giao diện Tối";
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
    $("pageTitle").textContent = VIEW_META[viewName].title;
    $("pageSubtitle").textContent = VIEW_META[viewName].subtitle;
    $("sidebar").classList.remove("open");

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
    if (viewName === "settings") renderSettings();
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
    } catch (err) {
      showToast("Không thể đọc cấu hình cục bộ từ máy chủ.", "fail");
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
    $("navHistoryCount").textContent = String(all.length);

    if (!state.viewedJob.jobId && all.length > 0) {
      // Pre-select the latest job for Dashboard/History context without polluting New Classification draft
      state.viewedJob.mode = all[0].mode;
      state.viewedJob.jobId = all[0].job_id;
      state.viewedJob.data = all[0];
    }

    const hasActive = all.some((j) => ["STARTING", "RUNNING"].includes(j.state));
    $("navLiveDot").classList.toggle("hidden", !hasActive);

    renderDashboard();
    renderConflictBanner();
    populateJobSelectors();
    if (state.view === "history") renderHistory();
    if (state.view === "processing") renderProcessing();
    if (state.view === "exports") renderExportCenter();
  }

  function renderGlobalConfigBadges() {
    const cfg = state.config || {};
    const engineAvailable = Boolean(cfg.engine_available);
    const providerName = (cfg.provider || "kaggle") === "modal" ? "Modal" : "Kaggle";
    const gpuLabel = cfg.gpu_mode === "dual" ? "Đa GPU (2× T4)" : "Đơn GPU (CUDA:0)";

    const headerBadge = $("headerModeBadge");
    const noticeBanner = $("modeNoticeBanner");
    const noticeText = $("modeNoticeText");
    const sideDot = $("sidebarStatusDot");
    const sideText = $("sidebarBackendText");

    if (engineAvailable) {
      headerBadge.textContent = `Phân loại bằng AI thật · ${providerName}`;
      headerBadge.className = "badge badge-teal";
      noticeBanner.className = "banner banner-teal";
      noticeText.innerHTML =
        `<strong>Phân loại bằng AI thật đã sẵn sàng (${escapeHtml(providerName)} · ${escapeHtml(gpuLabel)}):</strong> Dữ liệu thật chỉ gửi qua đường C05 đã phê duyệt. <strong>Chế độ thử nghiệm</strong> luôn được tách riêng cho kiểm thử cục bộ.`;
      sideDot.classList.add("ready");
      sideText.textContent = `AI thật sẵn sàng · ${providerName}`;
    } else {
      headerBadge.textContent = "Chế độ thử nghiệm";
      headerBadge.className = "badge badge-warn";
      noticeBanner.className = "banner banner-warn";
      noticeText.innerHTML =
        `<strong>Đang ở Chế độ thử nghiệm:</strong> Kết quả chạy thử là dữ liệu giả lập cục bộ, <strong>không phải suy luận AI thật</strong>. Để bật <strong>Phân loại bằng AI thật</strong>, quản trị viên cần hoàn tất cấu hình một lần tại mục <em>Cài đặt &amp; Quản trị</em>.`;
      sideDot.classList.remove("ready");
      sideText.textContent = "Chỉ chế độ thử nghiệm";
    }
  }

  // --- Screen 1: Dashboard ---
  function renderDashboard() {
    const all = allHistoryJobs();
    const realJobs = state.engineJobs;
    $("dashKpiJobs").textContent = String(all.length);
    $("dashRealCountBadge").textContent = `${realJobs.length} AI thật`;
    $("dashKpiJobsFoot").textContent =
      state.demoJobs.length > 0
        ? `${realJobs.length} phiên AI thật · ${state.demoJobs.length} phiên thử nghiệm`
        : "Tất cả phiên đã xác minh trên máy";

    let sumPer = 0;
    let sumFix = 0;
    let sumFail = 0;
    realJobs.forEach((j) => {
      const c = j.counts || {};
      if (typeof c.PER === "number") sumPer += c.PER;
      if (typeof c.FIX === "number") sumFix += c.FIX;
      if (typeof c.failed === "number") sumFail += c.failed;
    });

    $("dashKpiPer").textContent = String(sumPer);
    $("dashKpiFix").textContent = String(sumFix);
    $("dashKpiFail").textContent = String(sumFail);

    // Donut shows viewed job if it has verified counts, otherwise aggregate
    const vj = state.viewedJob.data;
    let dPer = sumPer;
    let dFix = sumFix;
    let dFail = sumFail;
    let scopeLabel = realJobs.length ? `Tổng hợp ${realJobs.length} phiên AI thật` : "Chưa có kết quả AI thật";
    if (vj && vj.counts && typeof vj.counts.PER === "number") {
      dPer = vj.counts.PER || 0;
      dFix = vj.counts.FIX || 0;
      dFail = vj.counts.failed || 0;
      scopeLabel = `${formatProviderLabel(vj)} · ${vj.filename}`;
    }
    const dTotal = dPer + dFix + dFail;
    $("dashDistScope").textContent = scopeLabel;
    $("donutTotal").textContent = String(dTotal);

    const C = 2 * Math.PI * 46; // ~289.03
    const pctPer = dTotal ? (dPer / dTotal) * 100 : 0;
    const pctFix = dTotal ? (dFix / dTotal) * 100 : 0;
    const pctFail = dTotal ? (dFail / dTotal) * 100 : 0;

    const lenPer = (pctPer / 100) * C;
    const lenFix = (pctFix / 100) * C;
    const lenFail = (pctFail / 100) * C;

    $("donutPer").setAttribute("stroke-dasharray", `${lenPer} ${C}`);
    $("donutPer").setAttribute("stroke-dashoffset", "0");
    $("donutFix").setAttribute("stroke-dasharray", `${lenFix} ${C}`);
    $("donutFix").setAttribute("stroke-dashoffset", String(-lenPer));
    $("donutFail").setAttribute("stroke-dasharray", `${lenFail} ${C}`);
    $("donutFail").setAttribute("stroke-dashoffset", String(-(lenPer + lenFix)));

    $("legendPer").textContent = `${dPer} (${pctPer.toFixed(1)}%)`;
    $("legendFix").textContent = `${dFix} (${pctFix.toFixed(1)}%)`;
    $("legendFail").textContent = `${dFail} (${pctFail.toFixed(1)}%)`;
    $("barPer").style.width = `${pctPer}%`;
    $("barFix").style.width = `${pctFix}%`;
    $("barFail").style.width = `${pctFail}%`;

    // Current / latest job card
    const currentBox = $("dashCurrentBody");
    const currentBadge = $("dashCurrentBadge");
    if (!vj) {
      currentBadge.className = "badge";
      currentBadge.textContent = "Chưa có phiên";
      currentBox.innerHTML = `
        <div class="empty-state" style="padding:18px 10px;">
          <h3>Sẵn sàng phân loại sản phẩm</h3>
          <p>Tải lên tệp CSV hoặc XLSX để ánh xạ cột, chọn khoảng dòng và khởi chạy.</p>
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
      currentBox.innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;margin-bottom:10px;flex-wrap:wrap;">
          <div>
            <div style="font-weight:700;font-size:0.95rem;">${escapeHtml(vj.filename)}</div>
            <div style="font-size:0.78rem;color:var(--text-muted);">${escapeHtml(formatProviderLabel(vj))} · ${escapeHtml(formatSelectionRange(vj.selection, vj.row_count))}</div>
          </div>
          <code class="mono">${escapeHtml(vj.job_id)}</code>
        </div>
        <div style="font-size:0.81rem;margin-bottom:6px;display:flex;justify-content:space-between;">
          <span>${escapeHtml(progText)}</span>
          <span style="color:var(--text-muted);">${escapeHtml(jobDuration(vj).label)}: ${escapeHtml(jobDuration(vj).value)}</span>
        </div>
        <div class="progress-track" style="margin-bottom:14px;">
          <div class="progress-fill ${isIndeterminate ? "indeterminate" : ""}" style="width:${pct}%;"></div>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button type="button" class="btn btn-primary btn-sm" data-open-job="${escapeHtml(vj.mode)}:${escapeHtml(vj.job_id)}" data-target-view="processing">Xem tiến trình</button>
          ${vj.state === "INTERRUPTED" ? `<button type="button" class="btn btn-warn btn-sm" data-resume-job="${escapeHtml(vj.job_id)}" ${state.submitting ? "disabled" : ""}>Tiếp tục phiên</button>` : ""}
          ${["COMPLETED", "INTERRUPTED"].includes(vj.state) ? `<button type="button" class="btn btn-secondary btn-sm" data-open-job="${escapeHtml(vj.mode)}:${escapeHtml(vj.job_id)}" data-target-view="results">Kết quả chi tiết</button>` : ""}
          ${vj.export_ready ? `<button type="button" class="btn btn-secondary btn-sm" data-open-job="${escapeHtml(vj.mode)}:${escapeHtml(vj.job_id)}" data-target-view="exports">Xuất 5 tệp</button>` : ""}
        </div>`;
    }

    // Recent jobs table
    const recentWrap = $("dashRecentTable");
    if (!all.length) {
      recentWrap.innerHTML = `<div class="empty-state" style="padding:18px;">Chưa có phiên nào được lưu trên máy.</div>`;
    } else {
      recentWrap.innerHTML = buildJobsTableHtml(all.slice(0, 5));
    }
  }

  // --- Screen 2: New Classification (R03-UX-01) ---
  function renderConflictBanner() {
    const active = state.engineJobs.find((j) =>
      ["STARTING", "RUNNING", "UNKNOWN"].includes(j.state)
    );
    const banner = $("newActiveConflictBanner");
    if (!active) {
      banner.classList.add("hidden");
      return;
    }
    banner.classList.remove("hidden");
    $("newActiveConflictText").textContent =
      `Phiên ${active.filename} (${active.job_id}) đang ở trạng thái ${formatStateVi(active.state, active.remote_state)}. Hệ thống chặn gửi trùng phiên AI thật cho đến khi phiên này hoàn tất hoặc tạm dừng.`;
    $("openConflictingJobBtn").onclick = () => openJob(active.mode, active.job_id, "processing");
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
    $("fileInput").value = "";
    $("draftErrorBox").innerHTML = "";
    $("startActionError").innerHTML = "";
    $("draftConfigCard").classList.add("hidden");
    $("draftPreviewCard").classList.add("hidden");
    $("resetDraftBtn").classList.add("hidden");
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
        $("draftConfigCard").classList.add("hidden");
        $("draftPreviewCard").classList.add("hidden");
        $("draftErrorBox").innerHTML = `<div class="banner banner-fail"><div><strong>Không thể đọc tệp:</strong> ${escapeHtml(data.error || "Tệp không hợp lệ.")}</div></div>`;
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
      renderDraftConfig();

      // Auto-validate immediately if required columns are already matched so employee flow is minimal steps
      if (isDraftMappingComplete(draft.mapping) && (data.last_data_row || 0) >= 1) {
        await validateCurrentDraft();
      } else {
        $("draftPreviewCard").classList.add("hidden");
        $("draftErrorBox").innerHTML =
          `<div class="banner banner-warn"><div>Một số cột bắt buộc chưa thể tự động khớp. Vui lòng chọn cột tương ứng ở Bước 2 rồi nhấn <strong>Cập nhật xem trước &amp; Xác thực</strong>.</div></div>`;
      }
    } catch (err) {
      if (revision !== draftRevision) return;
      $("draftErrorBox").innerHTML = `<div class="banner banner-fail"><div>Lỗi kết nối máy chủ cục bộ khi khảo sát tệp.</div></div>`;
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
    $("draftFileBadge").textContent = `${draft.filename} (${info.format})`;
    $("draftInspectMeta").textContent =
      `Tìm thấy ${info.nonblank_rows} dòng dữ liệu không trống (dòng dữ liệu cuối: ${info.last_data_row}), ${info.headers.length} cột tiêu đề.`;

    const sheetSelect = $("sheetSelect");
    const sheetBadge = $("sheetCountBadge");
    if (info.worksheets && info.worksheets.length > 0) {
      sheetSelect.disabled = false;
      sheetBadge.textContent = `${info.worksheets.length} sheet`;
      sheetSelect.innerHTML = info.worksheets
        .map((s) => `<option value="${escapeHtml(s)}" ${s === draft.sheet ? "selected" : ""}>${escapeHtml(s)}</option>`)
        .join("");
    } else {
      sheetSelect.disabled = true;
      sheetBadge.textContent = "CSV";
      sheetSelect.innerHTML = `<option value="">Không có worksheet (CSV)</option>`;
    }

    $("rangeAllBtn").classList.toggle("active", draft.rangeMode === "all");
    $("rangeCustomBtn").classList.toggle("active", draft.rangeMode === "custom");
    $("rangeAllBtn").textContent = `Toàn bộ tệp (1–${info.last_data_row || 0})`;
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
        `<option value="">${f.required ? "— Chọn cột nguồn —" : "— Bỏ qua cột này (null) —"}</option>`,
        ...info.headers.map(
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
        $("draftErrorBox").innerHTML = `<div class="banner banner-fail"><div><strong>Lựa chọn chưa hợp lệ:</strong> ${escapeHtml(data.error || "Vui lòng kiểm tra ánh xạ cột và khoảng dòng.")}</div></div>`;
        updateStartButtonsAvailability();
        return;
      }
      draft.validated = data;
      renderDraftPreview();
      updateStartButtonsAvailability();
    } catch (_) {
      if (revision !== draftRevision) return;
      $("draftErrorBox").innerHTML = `<div class="banner banner-fail"><div>Lỗi xác thực lựa chọn với máy chủ cục bộ.</div></div>`;
    }
  }

  function renderDraftPreview() {
    const val = state.importDraft.validated;
    if (!val) return;
    $("draftPreviewCard").classList.remove("hidden");
    const sel = val.selection;
    const rows = val.preview_rows || [];
    const sourceRows = (sel && sel.source_data_rows) || [];

    $("draftSelectedCountBadge").textContent = `${val.row_count} sản phẩm được chọn`;
    $("draftPreviewSummary").textContent =
      `Hiển thị tối đa 5 dòng đầu tiên · ${formatSelectionRange(sel, val.row_count)}`;
    $("startConfirmSummary").textContent =
      `Xác nhận phân loại ${val.row_count} sản phẩm từ "${val.filename}" (${formatSelectionRange(sel, val.row_count)})`;

    let html = `
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Dòng nguồn</th>
              <th>Nhà cung cấp</th>
              <th>Tiêu đề sản phẩm</th>
              <th>Loại SP</th>
              <th>Kích thước</th>
              <th>Nguồn media</th>
            </tr>
          </thead>
          <tbody>`;
    rows.forEach((r, i) => {
      const srcNum = sourceRows[i] != null ? sourceRows[i] : i + 1;
      const dCount = (r.designs || "").split("|").map((s) => s.trim()).filter(Boolean).length;
      const hasThumb = Boolean((r.thumbnail || "").trim());
      const mediaTag = dCount > 0
        ? `${dCount} design${hasThumb ? " + thumb" : ""}`
        : hasThumb ? "Chỉ thumbnail" : "Thiếu media";
      html += `
        <tr>
          <td class="mono">#${escapeHtml(srcNum)}</td>
          <td>${escapeHtml(r.provider)}</td>
          <td class="truncate" title="${escapeHtml(r.title)}">${escapeHtml(r.title)}</td>
          <td>${escapeHtml(r.product_type)}</td>
          <td>${escapeHtml(r.size)}</td>
          <td><span class="badge ${mediaTag === "Thiếu media" ? "badge-warn" : ""}">${escapeHtml(mediaTag)}</span></td>
        </tr>`;
    });
    html += `</tbody></table></div>`;
    $("draftPreviewTable").innerHTML = html;
  }

  function updateStartButtonsAvailability() {
    const validated = state.importDraft.validated;
    const cfg = state.config || {};
    const engineAvail = Boolean(cfg.engine_available);
    const hasConflict = state.engineJobs.some((j) =>
      ["STARTING", "RUNNING", "UNKNOWN"].includes(j.state)
    );
    $("startBtn").disabled = !validated || state.submitting;
    $("startEngineBtn").disabled = !validated || !engineAvail || hasConflict || state.submitting;
    $("startEngineBtn").title = !engineAvail
      ? "Cần quản trị viên cấu hình C05 trước khi chạy AI thật"
      : hasConflict
        ? "Đang có phiên AI thật chưa hoàn tất"
        : "";
  }

  async function handleStartEngineJob() {
    const val = state.importDraft.validated;
    if (!val || state.submitting) return;
    const budget = $("advMaxRowsInput");
    if (!budget.reportValidity()) return;
    state.submitting = true;
    updateStartButtonsAvailability();
    $("startActionError").innerHTML = "";

    const body = { upload_job_id: val.job_id };
    if (budget.value) body.max_rows = budget.valueAsNumber;
    const autoRes = $("advAutoResumeSelect").value;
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
        updateAdminDiag({ action: "start_engine", status: resp.status });
        $("startActionError").innerHTML = `<div class="banner banner-fail"><div>${escapeHtml(statusText.textContent)}</div></div>`;
        showToast(statusText.textContent, "fail");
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
    } catch (err) {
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
        $("startActionError").innerHTML = `<div class="banner banner-fail"><div>${escapeHtml(data.error || "Không thể chạy thử nghiệm.")}</div></div>`;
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
      showToast("Đang chạy thử nghiệm (dữ liệu giả lập — không phải AI thật).", "warn");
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
        if (["COMPLETED", "FAILED", "INTERRUPTED", "UNKNOWN", "CANCELLED"].includes(snap.state)) {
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
    modeBadge.textContent = isDemo ? "Chế độ thử nghiệm (Giả lập)" : formatProviderLabel(job);
    modeBadge.className = "badge " + (isDemo ? "badge-warn" : "badge-teal");
    $("procMetaLine").textContent = `Mã phiên: ${job.job_id} · ${formatSelectionRange(job.selection, job.row_count)}`;

    // Honest Stepper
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

    // Verified Progress & Honest ETA
    const hasVerified = typeof job.processed === "number" && typeof job.row_count === "number" && job.row_count > 0;
    const pct = hasVerified ? Math.min(100, Math.round((job.processed / job.row_count) * 100)) : 0;
    const isRunningUnverified = ["STARTING", "RUNNING"].includes(st) && !hasVerified;

    $("procProgressLabel").textContent = hasVerified
      ? `${job.processed} / ${job.row_count} sản phẩm đã xác minh (${pct}%)`
      : "Chưa có số dòng xác minh (chờ kết quả từ hệ thống từ xa)";
    const barFill = $("procProgressFill");
    barFill.className = "progress-fill" + (isRunningUnverified ? " indeterminate" : "");
    barFill.style.width = `${pct}%`;
    $("procProgressBarWrap").setAttribute("aria-valuenow", String(pct));

    // Honest ETA — NEVER fabricate when remote worker doesn't stream per-row checkpoints
    let etaText = "Ước tính còn lại: Chưa có tốc độ xử lý trực tiếp";
    if (st === "COMPLETED") {
      etaText = "Đã hoàn tất toàn bộ dòng đã chọn";
    }
    $("procEtaLabel").textContent = etaText;

    // Metrics
    $("mState").innerHTML = formatStateHtml(job.state, job.remote_state);
    const duration = jobDuration(job);
    $("mElapsedLabel").textContent = duration.label;
    $("mElapsed").textContent = duration.value;
    $("mElapsed").title = isDemo ? "" : "Tổng thời gian toàn phiên không được ghi nhận.";
    const counts = job.counts || {};
    $("mPer").textContent = counts.PER == null ? "—" : String(counts.PER);
    $("mFix").textContent = counts.FIX == null ? "—" : String(counts.FIX);
    $("mFail").textContent = counts.failed == null ? "—" : String(counts.failed);

    // Honest job-specific status line (NEVER "waiting for valid input"!)
    const statusText = $("statusText");
    if (st === "COMPLETED") {
      statusText.textContent = isDemo
        ? `Hoàn tất Chế độ thử nghiệm trong ${formatDuration(job.elapsed_seconds)} (kết quả giả lập).`
        : `Phiên phân loại AI thật đã hoàn tất với ${job.processed}/${job.row_count} sản phẩm được xác minh.`;
    } else if (state.submitting && st === "INTERRUPTED") {
      statusText.textContent = "Đang gửi yêu cầu tiếp tục. Tiến độ hiện tại lấy từ checkpoint đã xác minh.";
    } else if (st === "INTERRUPTED") {
      statusText.textContent = `Phiên tạm dừng sạch ở checkpoint ${job.processed}/${job.row_count}. Có thể tải kết quả một phần hoặc nhấn Tiếp tục phiên.`;
    } else if (st === "UNKNOWN") {
      statusText.textContent = "Trạng thái từ xa chưa xác định (UNKNOWN). Không gửi lại phiên mới; hãy nhấn Theo dõi lại để kiểm tra phiên hiện có.";
    } else if (st === "FAILED") {
      statusText.textContent = job.user_message_vi || job.error_message || "Phiên gặp lỗi kỹ thuật.";
    } else {
      statusText.textContent = `Đang theo dõi phiên (${formatStateVi(job.state, job.remote_state)}) · ${job.mode_notice || ""}`;
    }

    // Action buttons
    const canMonitor = !isDemo && ["STARTING", "RUNNING", "UNKNOWN"].includes(st);
    const canResume = !isDemo && st === "INTERRUPTED";
    const hasResults = ["COMPLETED", "INTERRUPTED"].includes(st);
    $("procMonitorBtn").classList.toggle("hidden", !canMonitor);
    $("resumeEngineBtn").classList.toggle("hidden", !canResume);
    $("resumeEngineBtn").disabled = state.submitting;
    $("procGoResultsBtn").classList.toggle("hidden", !hasResults);
    $("procGoExportsBtn").classList.toggle("hidden", !job.export_ready);

    // Recovery & error boxes
    const recBox = $("procRecoveryBox");
    if (st === "INTERRUPTED") {
      recBox.innerHTML = `<div class="banner banner-warn"><div><strong>Hướng dẫn phục hồi (PARTIAL):</strong> ${escapeHtml(job.processed)}/${escapeHtml(job.row_count)} dòng đã được khóa an toàn trong checkpoint SQLite. Nhấn <strong>Tiếp tục phiên</strong> để xử lý phần còn lại mà không chạy lại các dòng đã hoàn tất.</div></div>`;
    } else if (st === "UNKNOWN") {
      recBox.innerHTML = `<div class="banner banner-warn"><div><strong>Cảnh báo trạng thái UNKNOWN:</strong> Tạm mất xác nhận từ máy chủ từ xa. <strong>Tuyệt đối không tạo phiên trùng.</strong> Nhấn <strong>Theo dõi lại</strong> để kiểm tra lại lượt chạy cũ.</div></div>`;
    } else {
      recBox.innerHTML = "";
    }

    const errMsg = job.user_message_vi || job.error_message || "";
    $("engineErrorBox").innerHTML = errMsg
      ? `<div class="banner banner-fail"><div>${escapeHtml(errMsg)}</div></div>`
      : "";

    // Details panels
    const devicesStr = Array.isArray(job.devices) ? job.devices.map((d) => `CUDA:${d}`).join(", ") : "Không áp dụng";
    $("procProviderDetails").innerHTML = `
      <dt>Nhà cung cấp</dt><dd>${escapeHtml(formatProviderLabel(job))}</dd>
      <dt>Lượt chạy</dt><dd>${job.attempt != null ? `Lượt #${escapeHtml(job.attempt)}` : "1"}</dd>
      <dt>Thiết bị GPU</dt><dd>${isDemo ? "CPU cục bộ (Giả lập)" : escapeHtml(devicesStr)}</dd>
      <dt>Tham chiếu từ xa</dt><dd class="mono">${escapeHtml(job.remote_ref || "—")}</dd>
      <dt>Setup tích lũy đã xác minh</dt><dd>${job.setup_seconds != null ? escapeHtml(formatDuration(job.setup_seconds)) : "Chưa có dữ liệu"}</dd>
      ${isDemo ? "" : `<dt>Thời gian worker tích lũy</dt><dd>${job.artifact_elapsed_seconds != null ? escapeHtml(formatDuration(job.artifact_elapsed_seconds)) : "Chưa có dữ liệu"}</dd>`}
      ${isDemo ? "" : "<dt>Tổng thời gian toàn phiên</dt><dd>Không được ghi nhận</dd>"}
    `;

    const sel = job.selection;
    $("procSelectionDetails").innerHTML = `
      <dt>Tệp gốc</dt><dd>${escapeHtml(job.filename || "—")}</dd>
      <dt>Worksheet</dt><dd>${escapeHtml(sel && sel.sheet ? sel.sheet : "Không có (CSV / Mặc định)")}</dd>
      <dt>Khoảng dòng</dt><dd>${escapeHtml(formatSelectionRange(sel, job.row_count))}</dd>
      <dt>Số sản phẩm</dt><dd>${escapeHtml(job.row_count != null ? job.row_count : "—")}</dd>
      <dt>Trạng thái xuất</dt><dd>${job.export_ready ? (job.is_partial_export ? "Có bản xuất một phần (PARTIAL)" : "Sẵn sàng đủ 5 tệp") : "Chưa xuất"}</dd>
    `;

    if (!isDemo) {
      updateAdminDiag({
        job_id: job.job_id,
        provider: job.provider || null,
        state: job.state,
        remote_state: job.remote_state,
        attempt: job.attempt,
        remote_ref: job.remote_ref,
        devices: job.devices,
        processed: job.processed,
        row_count: job.row_count
      });
    }
  }

  function updateEngineSnapshot(snap) {
    state.viewedJob.data = snap;
    state.engineJobs = state.engineJobs.map(job => job.job_id === snap.job_id ? snap : job);
    if (state.view === "dashboard") renderDashboard();
    if (state.view === "history") renderHistory();
    if (state.view === "exports") renderExportCenter();
  }

  async function handleResumeEngineJob(jobId) {
    const previous = state.engineJobs.find(job => job.job_id === jobId);
    if (!previous || previous.state !== "INTERRUPTED" || state.submitting) return;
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
        updateAdminDiag({ action: "resume_engine", job_id: jobId, status: resp.status });
        showToast(err.user_message_vi || err.error || "Không thể tiếp tục phiên.", "fail");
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
      showToast(`Đã tiếp tục phiên ${jobId} từ checkpoint đã xác minh.`, "");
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
      }
    } finally {
      state.submitting = false;
    }
  }

  // --- Screen 4: History ---
  function buildJobsTableHtml(jobs) {
    let html = `
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Tệp nguồn</th>
              <th>Phạm vi đã chọn</th>
              <th>Nhà cung cấp / Chế độ</th>
              <th>Trạng thái</th>
              <th>Tiến độ đã xác minh</th>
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
          ? `<div style="font-size:0.74rem;color:var(--text-muted);margin-top:2px;"><span style="color:var(--per);">${c.PER} PER</span> · <span style="color:var(--fix);">${c.FIX} FIX</span> · <span style="color:var(--fail);">${c.failed} lỗi</span></div>`
          : "";
      const canMonitor = !isDemo && ["STARTING", "RUNNING", "UNKNOWN"].includes(j.state);
      const canResume = !isDemo && j.state === "INTERRUPTED";
      const canResults = ["COMPLETED", "INTERRUPTED"].includes(j.state);
      html += `
        <tr>
          <td>
            <div style="font-weight:600;">${escapeHtml(j.filename || j.job_id)}</div>
            <div class="mono" style="color:var(--text-muted);font-size:0.73rem;">${escapeHtml(j.job_id)}</div>
          </td>
          <td>${escapeHtml(formatSelectionRange(j.selection, j.row_count))}</td>
          <td><span class="badge ${isDemo ? "badge-warn" : "badge-teal"}">${escapeHtml(formatProviderLabel(j))}</span></td>
          <td><span class="badge ${stateBadgeClass(j.state)}">${escapeHtml(STATE_LABELS_VI[j.state] || j.state)}</span></td>
          <td><strong>${escapeHtml(prog)}</strong>${miniCounts}</td>
          <td>
            <div style="display:flex;gap:6px;flex-wrap:wrap;">
              <button type="button" class="btn btn-secondary btn-sm" data-open-job="${escapeHtml(j.mode)}:${escapeHtml(j.job_id)}" data-target-view="processing">${canMonitor ? "Theo dõi" : "Mở lại"}</button>
              ${canResume ? `<button type="button" class="btn btn-primary btn-sm" data-resume-job="${escapeHtml(j.job_id)}" ${state.submitting ? "disabled" : ""}>Tiếp tục</button>` : ""}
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
        const hay = `${j.filename || ""} ${j.job_id || ""} ${(j.selection && j.selection.sheet) || ""} ${j.provider || ""}`.toLowerCase();
        if (!hay.includes(query)) return false;
      }
      return true;
    });

    const wrap = $("historyTableContainer");
    if (!filtered.length) {
      wrap.innerHTML = `<div class="empty-state"><h3>Không tìm thấy phiên phù hợp</h3><p>Thử xóa bộ lọc hoặc tạo một phiên phân loại mới.</p></div>`;
      return;
    }
    wrap.innerHTML = buildJobsTableHtml(filtered);
  }

  // --- Screen 5: Results Explorer ---
  function populateJobSelectors() {
    const all = allHistoryJobs();
    const currentKey = state.viewedJob.jobId ? `${state.viewedJob.mode}:${state.viewedJob.jobId}` : "";
    const optionsHtml = all.length
      ? all.map((j) => {
          const val = `${j.mode}:${j.job_id}`;
          const label = `${j.filename || j.job_id} · ${j.mode === "demo" ? "Thử nghiệm" : "AI thật"} · ${STATE_LABELS_VI[j.state] || j.state}`;
          return `<option value="${escapeHtml(val)}" ${val === currentKey ? "selected" : ""}>${escapeHtml(label)}</option>`;
        }).join("")
      : `<option value="">Chưa có phiên nào</option>`;

    $("resultsJobSelect").innerHTML = optionsHtml;
    $("exportsJobSelect").innerHTML = optionsHtml;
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
      badge.textContent = String(state.viewedJob.results.length);
      badge.classList.remove("hidden");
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

    $("resultsJobSubtitle").textContent = job
      ? `${job.filename} (${formatProviderLabel(job)}) · ${formatSelectionRange(job.selection, job.row_count)}`
      : "Chọn một phiên đã hoàn tất hoặc tạm dừng có kết quả xác minh";

    $("resultsErrorBox").innerHTML = vj.resultsError
      ? `<div class="banner banner-warn"><div>${escapeHtml(vj.resultsError)}</div></div>`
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
      wrap.innerHTML = `<div class="empty-state" style="border:1px solid var(--border);border-radius:10px;"><h3>Chưa có bản ghi kết quả</h3><p>Hoàn tất một phiên phân loại hoặc chọn phiên đã hoàn tất từ danh sách phía trên.</p></div>`;
      renderResultInspector(null);
      return;
    }
    if (!filtered.length) {
      wrap.innerHTML = `<div class="empty-state" style="border:1px solid var(--border);border-radius:10px;"><h3>Không có dòng nào khớp bộ lọc</h3></div>`;
      renderResultInspector(null);
      return;
    }

    let html = `
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Dòng</th>
              <th>Sản phẩm (nguồn gốc)</th>
              <th>Phân loại</th>
              <th>Độ tin cậy AI</th>
              <th>Rà soát</th>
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
        ? `<span class="conf-meter"><span class="conf-bar"><span style="width:${confVal}%;"></span></span><span class="mono">${confVal}%</span></span>`
        : `<span style="color:var(--text-muted);">—</span>`;
      html += `
        <tr class="clickable ${isSelected ? "selected-row" : ""}" tabindex="0" data-result-row="${r.row_index}">
          <td class="mono">${escapeHtml(rowNum)}</td>
          <td>
            <div class="truncate" style="font-weight:600;max-width:230px;" title="${escapeHtml(src.title || "")}">${escapeHtml(src.title || `Dòng #${r.row_index}`)}</div>
            <div style="font-size:0.74rem;color:var(--text-muted);">${escapeHtml(src.provider || "")}${src.product_type ? " · " + escapeHtml(src.product_type) : ""} · <span class="mono">${escapeHtml(r.source_used || "none")}</span></div>
          </td>
          <td>${clsBadge}</td>
          <td>${confHtml}</td>
          <td>${r.needs_review ? `<span class="badge badge-warn">Cần rà soát</span>` : `<span style="color:var(--text-muted);">Không</span>`}</td>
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
      body.innerHTML = "Chọn một dòng trong bảng bên trái để xem thông tin gốc, giải thích bằng chứng và trạng thái media.";
      return;
    }
    const src = row.source_row || {};
    const confVal = typeof row.confidence === "number" && isFinite(row.confidence) ? `${(row.confidence * 100).toFixed(1)}%` : "Không áp dụng";
    const descList = describeEvidence(row.reason).map((d) => `<li>${escapeHtml(d)}</li>`).join("");
    const errBadges = (row.errors && row.errors.length)
      ? row.errors.map((e) => `<span class="badge badge-fail mono" style="margin:2px 4px 2px 0;">${escapeHtml(e)}</span>`).join("")
      : `<span style="color:var(--text-muted);">Không có lỗi kỹ thuật</span>`;
    const { design_count: designCount = 0, has_thumbnail: thumbPresent = false, hosts = [] } = row.media || {};

    body.innerHTML = `
      <div style="margin-bottom:10px;display:flex;gap:6px;flex-wrap:wrap;">
        ${row.status === "failed"
          ? `<span class="badge badge-fail">Lỗi xử lý (FAILED)</span>`
          : row.classification === "PER"
            ? `<span class="badge badge-per">Cá nhân hóa (PER)</span>`
            : `<span class="badge badge-fix">Cố định (FIX)</span>`}
        ${row.needs_review ? `<span class="badge badge-warn">Cần rà soát</span>` : ""}
      </div>
      <dl class="detail-kv">
        <dt>Vị trí nguồn</dt><dd class="mono">${row.source_sheet ? `Sheet "${escapeHtml(row.source_sheet)}" · ` : ""}Dòng ${escapeHtml(row.source_data_row != null ? row.source_data_row : row.row_index + 1)} (index ${escapeHtml(row.row_index)})</dd>
        <dt>Tiêu đề</dt><dd>${escapeHtml(src.title || "—")}</dd>
        <dt>Nhà cung cấp</dt><dd>${escapeHtml(src.provider || "—")}</dd>
        <dt>Loại / Size</dt><dd>${escapeHtml(src.product_type || "—")} · ${escapeHtml(src.size || "—")}</dd>
        <dt>Độ tin cậy AI</dt><dd><strong>${escapeHtml(confVal)}</strong> <span style="font-size:0.74rem;color:var(--text-muted);">(không phải accuracy đo thực tế)</span></dd>
        <dt>Nguồn đã dùng</dt><dd class="mono">${escapeHtml(row.source_used || "none")}</dd>
        <dt>Mã lý do thô</dt><dd class="mono">${escapeHtml(row.reason || "—")}</dd>
      </dl>
      <div style="margin-top:10px;">
        <strong style="font-size:0.8rem;color:var(--text-primary);">Giải thích bằng chứng:</strong>
        <ul style="margin:6px 0 0 18px;padding:0;color:var(--text-secondary);">${descList}</ul>
      </div>
      <div style="margin-top:10px;">
        <strong style="font-size:0.8rem;color:var(--text-primary);">Mã lỗi kỹ thuật:</strong>
        <div style="margin-top:4px;">${errBadges}</div>
      </div>
      <div style="margin-top:12px;padding:10px;border-radius:8px;border:1px solid var(--border);background:var(--bg-canvas);font-size:0.77rem;">
        <strong style="color:var(--text-primary);display:block;margin-bottom:4px;">Thông tin media (đã bảo vệ)</strong>
        <div>Số đường dẫn Design: <strong>${escapeHtml(designCount)}</strong> · Thumbnail: <strong>${thumbPresent ? "Có" : "Không"}</strong></div>
        <div>Tên miền: <span class="mono">${escapeHtml(hosts.length ? hosts.join(", ") : "Không có")}</span></div>
        <div style="color:var(--text-muted);margin-top:4px;">Không tải ảnh trực tiếp từ trình duyệt để bảo vệ ranh giới media được phê duyệt.</div>
      </div>`;
  }

  // --- Screen 6: Export Center ---
  function renderExportCenter() {
    const job = state.viewedJob.data;
    const banners = $("exportStatusBanners");
    const grid = $("exportCenterGrid");
    if (!job) {
      banners.innerHTML = "";
      grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1;"><h3>Chưa chọn phiên để xuất tệp</h3><p>Hãy hoàn tất một phiên phân loại hoặc chọn phiên từ Lịch sử.</p></div>`;
      return;
    }

    const isDemo = job.mode === "demo" || job.is_demo;
    let bannerHtml = "";
    if (isDemo) {
      bannerHtml += `<div class="banner banner-warn"><div><strong>Tệp xuất từ Chế độ thử nghiệm (Giả lập):</strong> Đây không phải kết quả suy luận AI thật.</div></div>`;
    }
    if (!job.export_ready) {
      bannerHtml += `<div class="banner banner-warn"><div>Phiên <strong>${escapeHtml(job.filename)}</strong> đang ở trạng thái <strong>${escapeHtml(STATE_LABELS_VI[job.state] || job.state)}</strong> và chưa có tệp xuất đã xác minh.</div></div>`;
      banners.innerHTML = bannerHtml;
      grid.innerHTML = "";
      return;
    }
    if (job.is_partial_export) {
      bannerHtml += `<div class="banner banner-warn"><div><strong>Kết quả một phần (PARTIAL):</strong> Các tệp bên dưới chỉ chứa <strong>${escapeHtml(job.processed)} / ${escapeHtml(job.row_count)}</strong> dòng đã xác minh trong checkpoint hiện tại. Tiếp tục phiên để xuất đủ 100%.</div></div>`;
    } else {
      const c = job.counts || {};
      bannerHtml += `<div class="banner banner-per"><div><strong>Đối chiếu bảo toàn dòng đạt chuẩn:</strong> ${escapeHtml(c.PER || 0)} PER + ${escapeHtml(c.FIX || 0)} FIX + ${escapeHtml(c.failed || 0)} FAILED = <strong>${escapeHtml(job.processed)} / ${escapeHtml(job.row_count)}</strong> dòng đầu vào.</div></div>`;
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

    grid.innerHTML = EXPORT_SPECS.map((spec) => {
      const count = expCounts[spec.key] != null ? expCounts[spec.key] : fallbackCounts[spec.key];
      const href = `/api/export/${encodeURIComponent(job.mode)}/${encodeURIComponent(job.job_id)}/${encodeURIComponent(spec.key)}`;
      const available = Boolean(job.export_files && job.export_files[spec.key]);
      return `
        <div class="export-card">
          <div class="export-card-top">
            <div>
              <div class="export-filename">${escapeHtml(spec.filename)}</div>
              <div style="font-size:0.79rem;color:var(--text-secondary);margin-top:2px;">${escapeHtml(spec.title)}</div>
            </div>
            <span class="badge ${spec.badgeClass}">${count != null ? `${escapeHtml(count)} dòng` : "—"}</span>
          </div>
          <p style="margin:0;font-size:0.8rem;color:var(--text-muted);flex:1;">${escapeHtml(spec.desc)}</p>
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
            <span class="badge">${job.is_partial_export ? "PARTIAL" : "COMPLETED"}</span>
            ${available
              ? `<a class="btn btn-primary btn-sm" href="${href}" download="${escapeHtml(spec.filename)}">Tải xuống</a>`
              : `<button class="btn btn-secondary btn-sm" disabled>Chưa sẵn sàng</button>`}
          </div>
        </div>`;
    }).join("");
  }

  // --- Screen 7: Settings & Admin ---
  function renderSettings() {
    const cfg = state.config;
    if (!cfg) return;
    const badge = $("adminBadge");
    const note = $("adminNote");
    const providerName = (cfg.provider || "kaggle") === "modal" ? "Modal" : "Kaggle";
    const gpuLabel = cfg.gpu_mode === "dual" ? "Đa GPU (2× T4)" : "Đơn GPU (CUDA:0)";

    if (cfg.production_authorized) {
      badge.className = "badge badge-per";
      badge.textContent = `Đã cấp quyền AI thật (C05 · ${providerName})`;
      note.textContent = `Quản trị viên đã hoàn tất cấu hình một lần cho ${providerName} (${gpuLabel}) với ${cfg.media_hosts_count} tên miền HTTPS được phê duyệt. Nhân viên không cần nhập token hay mã phê duyệt.`;
    } else if (cfg.remote_configured) {
      badge.className = "badge badge-teal";
      badge.textContent = "Đã cấp quyền kiểm thử C03";
      note.textContent = "Đã cấu hình quyền kiểm thử C03 (24 dòng tổng hợp). Cần bổ sung data_approval và media_hosts trong admin_config.json để bật AI thật (C05).";
    } else {
      badge.className = "badge badge-warn";
      badge.textContent = "Cần quản trị viên cấu hình";
      note.textContent = "Cần quản trị viên cấu hình một lần tệp runtime/local_ui/admin_config.json trước khi bật Phân loại bằng AI thật.";
    }

    $("c03StartBtn").disabled = !cfg.remote_configured;

    const hosts = Array.isArray(cfg.media_hosts) && cfg.media_hosts.length
      ? cfg.media_hosts.join(", ")
      : "Chưa khai báo";
    $("settingsBackendSummary").innerHTML = `
      <dt>Nhà cung cấp</dt><dd><strong>${escapeHtml(providerName)}</strong>${cfg.provider === "modal" && cfg.modal_app ? ` (${escapeHtml(cfg.modal_app)} / ${escapeHtml(cfg.modal_environment || "main")})` : ""}</dd>
      <dt>Chế độ GPU</dt><dd>${escapeHtml(gpuLabel)}</dd>
      <dt>Phê duyệt C05</dt><dd>${cfg.production_authorized ? "Đầy đủ (chỉ xác nhận cờ cấu hình cục bộ)" : "Chưa đầy đủ"}</dd>
      <dt>Cờ kiểm tra</dt><dd>Owner: ${cfg.owner_configured ? "✓" : "✗"} · Provider: ${cfg.provider_permitted ? "✓" : "✗"} · Approval: ${cfg.approval_configured ? "✓" : "✗"} · Data: ${cfg.data_approval_configured ? "✓" : "✗"}</dd>
      <dt>Tên miền HTTPS</dt><dd class="mono">${escapeHtml(hosts)}</dd>
      <dt>Tự động resume</dt><dd>${cfg.auto_resume ? "Bật" : "Tắt"} · Chu kỳ poll: ${escapeHtml(cfg.poll_interval_seconds)}s · Giới hạn lượt: ${escapeHtml(cfg.max_seconds || 1800)}s</dd>
      <dt>Bảo mật bí mật</dt><dd>Token &amp; mã phê duyệt được ẩn hoàn toàn khỏi giao diện và API trình duyệt.</dd>
    `;
  }

  // --- Admin C03 Synthetic Verification (Collapsed Details) ---
  function updateRemoteMetrics(data) {
    $("c03Metrics").classList.remove("hidden");
    $("rState").textContent = formatStateVi(data.state);
    $("rElapsed").textContent = formatDuration(Number(data.elapsed_seconds || 0));
    $("rPer").textContent = data.counts.PER == null ? "—" : data.counts.PER;
    $("rFix").textContent = data.counts.FIX == null ? "—" : data.counts.FIX;
    $("rFail").textContent = data.counts.failed == null ? "—" : data.counts.failed;
    const procText = data.processed == null ? "Đang chờ artifact xác minh" : `Đã xử lý ${data.processed} / ${data.row_count}`;
    $("c03ProgressNote").textContent = `Lượt ${data.attempt} · ${procText}`;
    $("c03ErrorBox").innerHTML = data.error_message
      ? `<div class="banner banner-fail"><div>${escapeHtml(data.error_message)}</div></div>` : "";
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
    // Sidebar nav & shortcut buttons
    document.querySelectorAll("[data-nav]").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.getAttribute("data-nav")));
    });

    $("topbarNewBtn").addEventListener("click", () => switchView("new"));
    $("mobileMenuBtn").addEventListener("click", () => $("sidebar").classList.toggle("open"));

    // Theme toggles
    const toggleTheme = () => applyTheme(state.theme === "dark" ? "light" : "dark");
    $("topbarThemeBtn").addEventListener("click", toggleTheme);
    $("sidebarThemeToggle").addEventListener("click", toggleTheme);
    document.querySelectorAll("[data-theme-choice]").forEach((btn) => {
      btn.addEventListener("click", () => applyTheme(btn.getAttribute("data-theme-choice")));
    });

    // Global delegated clicks for dynamic job cards & tables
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
      const resultRow = ev.target.closest("tr[data-result-row]");
      if (resultRow) {
        state.viewedJob.selectedRowIndex = parseInt(resultRow.getAttribute("data-result-row"), 10);
        renderResults();
      }
    });

    // Keyboard accessibility (Alt+1..7, Escape, Enter on result rows)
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

    // New Classification: Dropzone & file input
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

    // Processing buttons
    $("resumeEngineBtn").addEventListener("click", () => handleResumeEngineJob(state.viewedJob.jobId));
    $("procMonitorBtn").addEventListener("click", () => handleMonitorEngineJob(state.viewedJob.jobId));
    $("procGoResultsBtn").addEventListener("click", () => switchView("results"));
    $("procGoExportsBtn").addEventListener("click", () => switchView("exports"));

    // History filters
    $("refreshHistoryBtn").addEventListener("click", refreshJobs);
    $("historySearchInput").addEventListener("input", renderHistory);
    $("historyModeFilter").addEventListener("change", renderHistory);
    $("historyStateFilter").addEventListener("change", renderHistory);

    // Results selectors & filters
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

    // Export selector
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
        $("c03ErrorBox").innerHTML = `<div class="banner banner-fail"><div>${escapeHtml(data.error)}</div></div>`;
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
  refreshJobs();
})();
