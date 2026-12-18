(() => {
  "use strict";

  const STORAGE_CHATS_KEY = "luuvan_ai_chats_v1";
  const STORAGE_THEME_KEY = "luuvan_theme_v4";
  const STORAGE_PREFS_KEY = "luuvan_ai_prefs_v1";
  const STORAGE_SIDEBAR_KEY = "luuvan_sidebar_v5";

  const LIDAR_LABELS = {
    auto: "Tự động",
    building: "Tòa nhà & Cần trục",
    car: "Siêu xe thể thao",
    motorcycle: "Mô tô thể thao",
    robot: "Robot hình người",
    human: "Hình thể con người",
    rocket: "Tên lửa không gian",
    city: "Cầu & Đô thị",
  };

  const DEFAULT_SLASH_COMMANDS = [
    { command: "/plan", title: "Lập kế hoạch & Kiến trúc", description: "Phân tích yêu cầu, thiết kế kiến trúc và lập checklist đa bước trước khi code." },
    { command: "/code", title: "Lập trình chuẩn Production", description: "Viết mã trực tiếp vào workspace theo TDD và tự chạy kiểm thử xác minh." },
    { command: "/harness", title: "Harness² Tự Tối Ưu Đệ Quy", description: "Chạy Propose-Probe-Compose + chọn ẩn danh Alpha/Beta và lưu Experience Library." },
    { command: "/reflect", title: "Rút Kinh Nghiệm Experience Library", description: "Phản chiếu hội thoại vừa qua để rút bài học có bằng chứng (hoặc NO_ENTRY)." },
    { command: "/goal", title: "Mục tiêu Tự chủ (20 vòng)", description: "Chạy chuỗi đa bước tối đa 20 lượt tool tự sửa lỗi cho tới khi hoàn thành mục tiêu." },
    { command: "/debug", title: "Điều tra Lỗi Tận gốc", description: "Truy tìm nguyên nhân gốc bằng Systematic Debugging & Trace Log trước khi vá." },
    { command: "/review", title: "Thẩm định Code & Bảo mật", description: "Kiểm tra bug logic, lỗ hổng OWASP/SSRF, lộ key và test hồi quy." },
    { command: "/ecc", title: "Everything Claude Code (ECC)", description: "Kích hoạt bộ kỹ năng ECC: kiến trúc, clean code, bảo mật và kiểm thử." },
    { command: "/superpowers", title: "Obra Superpowers Workflow", description: "Quy trình Brainstorm -> TDD -> Systematic Debugging -> Verification." },
    { command: "/ui", title: "Thiết kế UI Cao cấp", description: "Dựng giao diện chuẩn token, chống AI slop, responsive và tối ưu rendering." },
    { command: "/research", title: "Nghiên cứu Sâu Đa nguồn", description: "Tìm kiếm web đa truy vấn, đọc trang gốc và tổng hợp báo cáo có trích dẫn." },
    { command: "/browser", title: "Tự động hóa Trình duyệt", description: "Điều khiển Chromium Set-of-Mark [index], đa tab, trích xuất dữ liệu và xuất PDF." },
    { command: "/doc", title: "Xử lý & Soạn Tài liệu", description: "Đọc PDF/DOCX/XLSX/CSV, phân tích số liệu và biên tập tài liệu kỹ thuật." },
    { command: "/ceo", title: "Cố vấn Điều hành & Chiến lược CEO", description: "Hoạch định OKR, P&L, báo cáo cấp điều hành và xuất Word/Excel." },
    { command: "/marketing", title: "Chiến lược Marketing & Tăng trưởng", description: "Phễu chuyển đổi, nội dung Ads/TikTok/SEO và KPI chiến dịch." },
    { command: "/copy", title: "Copywriting Chốt đơn & Proposal", description: "Thư chào giá, Landing copy, email B2B và xuất đề xuất Word/PDF." },
    { command: "/office", title: "Trợ lý Văn phòng & Xuất DOCX/PDF", description: "Soạn công văn, biên bản, báo cáo và xuất tệp Word/PDF tải ngay." },
    { command: "/excel", title: "Mô hình Tài chính & Excel Động", description: "Bảng tính Excel đa sheet với công thức =SUM/=IF và phân tích bảng." },
    { command: "/slides", title: "Thiết kế Pitch Deck & Slide 16:9", description: "Tạo bộ slide trình chiếu tương tác 16:9 xem ngay trên Studio Canvas." },
    { command: "/swarm", title: "Đa Agent Hợp tác (3 Chuyên gia)", description: "Kích hoạt 3 Agent phối hợp song song, phản biện chéo và tổng hợp." },
    { command: "/compact", title: "Nén Ngữ cảnh Không Mất Dữ liệu", description: "Tóm tắt các lượt hội thoại giữa, bảo toàn mục tiêu gốc và dữ kiện đã ghim." },
    { command: "/remember", title: "Ghim Ràng buộc vào Phiên", description: "Ghim quy tắc, quyết định hoặc sở thích vào bộ nhớ phiên hiện tại." },
    { command: "/skills", title: "Kho Kỹ năng & Bộ nhớ Phiên", description: "Mở bảng quản lý kỹ năng, nhập SKILL.md từ GitHub và xem bộ nhớ phiên." },
    { command: "/clear", title: "Tạo Cuộc Trò chuyện Mới", description: "Làm mới khung chat và khởi tạo phiên hội thoại sạch." },
  ];

  const SKILL_CAT_ORDER = ["gemini", "superpowers", "ecc", "business", "office", "agentic", "custom"];
  const SKILL_CAT_LABELS = {
    gemini: "Gemini Built-in",
    superpowers: "Obra Superpowers",
    ecc: "Everything Claude Code (ECC)",
    business: "Điều hành CEO & Marketing",
    office: "Văn phòng, Excel & Slide",
    agentic: "Agentic & Coding",
    custom: "Custom (GitHub)",
  };
  const PIN_CAT_LABELS = {
    constraint: "Ràng buộc",
    decision: "Quyết định",
    fact: "Sự kiện",
    preference: "Sở thích",
  };

  const DEFAULT_PREFS = {
    webSearch: true,
    think: false,
    python: true,
    python: true,
    ide: true,
    office: true,
    browser: false,
    cowork: true,
    temperature: 0.7,
    top_p: 0.9,
    num_ctx: 65536,
    num_predict: 4096,
  };

  const MD = window.LuuVanMarkdown;
  const MOTION = window.LuuVanMotion;
  const IDE = () => window.LuuVanIDE;
  const BROWSER = () => window.LuuVanBrowser;
  const DOT = () => window.LuuVanDot;
  const HARNESS = () => window.LuuVanHarness;

  const state = {
    chats: [],
    activeChatId: null,
    models: [],
    selectedModel: "deepseek-v4.1-flash-uncensored",
    defaultModel: "deepseek-v4.1-flash-uncensored",
    deepseekLocked: false,
    health: null,
    prefs: { ...DEFAULT_PREFS },
    pendingImages: [],
    pendingWorkspaceFiles: [],
    toolsPopoverOpen: false,
    abortController: null,
    confirmDeleteId: null,
    autoScroll: true,
    searchQuery: "",
    openAccordionKeys: new Set(),
    activeDrawer: null,
    activeSnippetTab: "openai",
    studioOpen: false,
    studioTab: "ide",
    sidebarOpen: false,
    skills: [],
    slashCommands: DEFAULT_SLASH_COMMANDS.map((item) => ({ ...item })),
    skillsSearch: "",
    slashMenuOpen: false,
    slashSelectedIdx: 0,
    slashFiltered: [],
    sessionLedger: null,
    contextMeta: null,
    cmdOpen: false,
    cmdSelectedIdx: 0,
    cmdItems: [],
    telemetrySupported: true,
  };

  const els = {
    authOverlay: document.getElementById("authOverlay"),
    authCard: document.getElementById("authCard"),
    authHostLabel: document.getElementById("authHostLabel"),
    authForm: document.getElementById("authForm"),
    authKeyInput: document.getElementById("authKeyInput"),
    btnToggleKeyVis: document.getElementById("btnToggleKeyVis"),
    authError: document.getElementById("authError"),
    btnLogin: document.getElementById("btnLogin"),

    appShell: document.getElementById("appShell"),
    sidebar: document.getElementById("sidebar"),
    sidebarScrim: document.getElementById("sidebarScrim"),
    btnToggleSidebar: document.getElementById("btnToggleSidebar"),
    btnNewChat: document.getElementById("btnNewChat"),
    searchChats: document.getElementById("searchChats"),
    chatList: document.getElementById("chatList"),

    runtimeStateWrap: document.getElementById("runtimeStateWrap"),
    runtimeDot: document.getElementById("runtimeDot"),
    runtimeState: document.getElementById("runtimeState"),
    runtimeCtxBadge: document.getElementById("runtimeCtxBadge"),
    runtimeGpu: document.getElementById("runtimeGpu"),
    runtimeVram: document.getElementById("runtimeVram"),
    vramProgress: document.getElementById("vramProgress"),
    vramBarFill: document.getElementById("vramBarFill"),
    runtimeUtil: document.getElementById("runtimeUtil"),
    runtimeTemp: document.getElementById("runtimeTemp"),
    btnExportChats: document.getElementById("btnExportChats"),
    btnLogout: document.getElementById("btnLogout"),

    workspace: document.getElementById("workspace"),
    activeChatTitle: document.getElementById("activeChatTitle"),
    topbarHostChip: document.getElementById("topbarHostChip"),
    modelPickerWrap: document.getElementById("modelPickerWrap"),
    modelSelect: document.getElementById("modelSelect"),
    btnCommandPalette: document.getElementById("btnCommandPalette"),
    btnToggleStudio: document.getElementById("btnToggleStudio"),
    btnToggleSkills: document.getElementById("btnToggleSkills"),
    skillsCountBadge: document.getElementById("skillsCountBadge"),
    btnToggleApi: document.getElementById("btnToggleApi"),
    btnToggleSettings: document.getElementById("btnToggleSettings"),
    btnToggleTheme: document.getElementById("btnToggleTheme"),
    themeIconSun: document.getElementById("themeIconSun"),
    themeIconMoon: document.getElementById("themeIconMoon"),

    workspaceSplit: document.getElementById("workspaceSplit"),
    studioResizer: document.getElementById("studioResizer"),
    studioDock: document.getElementById("studioDock"),
    btnCloseStudio: document.getElementById("btnCloseStudio"),
    studioTabs: Array.from(document.querySelectorAll("[data-studio-tab]")),
    studioPanels: {
      ide: document.getElementById("panelStudioIde"),
      canvas: document.getElementById("panelStudioCanvas"),
      browser: document.getElementById("panelStudioBrowser"),
      dot: document.getElementById("panelStudioDot"),
    },

    errorBanner: document.getElementById("errorBanner"),
    errorBannerDetail: document.getElementById("errorBannerDetail"),
    btnRetryHealth: document.getElementById("btnRetryHealth"),

    chatScroll: document.getElementById("chatScroll"),
    emptyHero: document.getElementById("emptyHero"),
    heroScanHud: document.getElementById("heroScanHud"),
    heroHardwareText: document.getElementById("heroHardwareText"),
    heroSkillsSummary: document.getElementById("heroSkillsSummary"),
    heroCtxSummary: document.getElementById("heroCtxSummary"),
    lidarModelReadout: document.getElementById("lidarModelReadout"),
    lidarPointsReadout: document.getElementById("lidarPointsReadout"),
    lidarControls: document.getElementById("lidarControls"),
    lidarBtns: Array.from(document.querySelectorAll("[data-lidar-model]")),
    messageList: document.getElementById("messageList"),
    composerDock: document.getElementById("composerDock"),
    composerForm: document.getElementById("composerForm"),
    slashMenu: document.getElementById("slashMenu"),
    dropHint: document.getElementById("dropHint"),
    imagePreviewList: document.getElementById("imagePreviewList"),
    workspaceAttachList: document.getElementById("workspaceAttachList"),
    promptInput: document.getElementById("promptInput"),
    btnToolsPopover: document.getElementById("btnToolsPopover"),
    toolsPopover: document.getElementById("toolsPopover"),
    toolsCountBadge: document.getElementById("toolsCountBadge"),
    btnCtxMeter: document.getElementById("btnCtxMeter"),
    ctxMeterText: document.getElementById("ctxMeterText"),
    btnToolWeb: document.getElementById("btnToolWeb"),
    btnToolThink: document.getElementById("btnToolThink"),
    btnToolPython: document.getElementById("btnToolPython"),
    btnToolIde: document.getElementById("btnToolIde"),
    btnToolOffice: document.getElementById("btnToolOffice"),
    btnToolBrowser: document.getElementById("btnToolBrowser"),
    btnToolCowork: document.getElementById("btnToolCowork"),
    imageInput: document.getElementById("imageInput"),
    btnAttachImage: document.getElementById("btnAttachImage"),
    btnSend: document.getElementById("btnSend"),
    btnStop: document.getElementById("btnStop"),
    bentoPrompts: document.getElementById("bentoPrompts"),

    drawerScrim: document.getElementById("drawerScrim"),
    apiDrawer: document.getElementById("apiDrawer"),
    settingsDrawer: document.getElementById("settingsDrawer"),
    skillsDrawer: document.getElementById("skillsDrawer"),
    btnCompactNow: document.getElementById("btnCompactNow"),
    skillsCtxUsageLabel: document.getElementById("skillsCtxUsageLabel"),
    skillsCtxProgress: document.getElementById("skillsCtxProgress"),
    skillsCtxBarFill: document.getElementById("skillsCtxBarFill"),
    skillsCompactMeta: document.getElementById("skillsCompactMeta"),
    sessionPinForm: document.getElementById("sessionPinForm"),
    sessionPinInput: document.getElementById("sessionPinInput"),
    sessionPinCategory: document.getElementById("sessionPinCategory"),
    sessionPinnedList: document.getElementById("sessionPinnedList"),
    skillImportForm: document.getElementById("skillImportForm"),
    skillGithubUrl: document.getElementById("skillGithubUrl"),
    btnSkillImport: document.getElementById("btnSkillImport"),
    skillsSearchInput: document.getElementById("skillsSearchInput"),
    skillsDrawerTotal: document.getElementById("skillsDrawerTotal"),
    skillsListBody: document.getElementById("skillsListBody"),
    shareWebUrl: document.getElementById("shareWebUrl"),
    shareApiUrl: document.getElementById("shareApiUrl"),
    shareModelId: document.getElementById("shareModelId"),
    shareApiSnippet: document.getElementById("shareApiSnippet"),
    btnCopySnippet: document.getElementById("btnCopySnippet"),
    apiUsageRequests: document.getElementById("apiUsageRequests"),
    apiUsagePrompt: document.getElementById("apiUsagePrompt"),
    apiUsageCompletion: document.getElementById("apiUsageCompletion"),
    btnRefreshApiKeys: document.getElementById("btnRefreshApiKeys"),
    apiKeyCreateForm: document.getElementById("apiKeyCreateForm"),
    apiKeyNameInput: document.getElementById("apiKeyNameInput"),
    apiKeyRpmSelect: document.getElementById("apiKeyRpmSelect"),
    apiKeyAgenticCheck: document.getElementById("apiKeyAgenticCheck"),
    apiKeyCreatedBox: document.getElementById("apiKeyCreatedBox"),
    apiKeyCreatedValue: document.getElementById("apiKeyCreatedValue"),
    btnCopyCreatedKey: document.getElementById("btnCopyCreatedKey"),
    apiKeyList: document.getElementById("apiKeyList"),

    systemPrompt: document.getElementById("systemPrompt"),
    ctxSlider: document.getElementById("ctxSlider"),
    ctxValue: document.getElementById("ctxValue"),
    tempSlider: document.getElementById("tempSlider"),
    tempValue: document.getElementById("tempValue"),
    topPSlider: document.getElementById("topPSlider"),
    topPValue: document.getElementById("topPValue"),
    maxTokensSelect: document.getElementById("maxTokensSelect"),
    drawerWebToggle: document.getElementById("drawerWebToggle"),
    drawerThinkToggle: document.getElementById("drawerThinkToggle"),
    drawerPythonToggle: document.getElementById("drawerPythonToggle"),
    btnResetSettings: document.getElementById("btnResetSettings"),

    cmdPalette: document.getElementById("cmdPalette"),
    cmdInput: document.getElementById("cmdInput"),
    cmdList: document.getElementById("cmdList"),

    imageLightbox: document.getElementById("imageLightbox"),
    lightboxSlot: document.getElementById("lightboxSlot"),
    btnCloseLightbox: document.getElementById("btnCloseLightbox"),
  };

  function toast(msg, kind = "ok") {
    if (MOTION && typeof MOTION.toast === "function") {
      MOTION.toast(msg, kind);
    }
  }

  function generateUuid() {
    if (window.crypto && typeof window.crypto.randomUUID === "function") {
      return window.crypto.randomUUID();
    }
    return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
      const r = (Math.random() * 16) | 0;
      const v = c === "x" ? r : (r & 0x3) | 0x8;
      return v.toString(16);
    });
  }

  function normalizeSearchText(str) {
    return String(str || "")
      .toLowerCase()
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/đ/g, "d");
  }

  function formatNumber(n) {
    return Number(n || 0).toLocaleString("en-US");
  }

  function shortGpuChip(gpuLabel) {
    const raw = String(gpuLabel || "GPU riêng");
    if (/RTX PRO 6000/i.test(raw)) return "Host local / G4 96 GB";
    if (/A100/i.test(raw)) return "Host local / A100 80 GB";
    if (/H100/i.test(raw)) return "Host local / H100";
    if (/L4/i.test(raw)) return "Host local / NVIDIA L4";
    if (/T4/i.test(raw)) return "Host local / NVIDIA T4";
    return `Host local / ${raw.slice(0, 22)}`;
  }

  function loadPrefs() {
    try {
      const raw = localStorage.getItem(STORAGE_PREFS_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        state.prefs = { ...DEFAULT_PREFS, ...parsed };
      }
    } catch {
      state.prefs = { ...DEFAULT_PREFS };
    }
  }

  function savePrefs() {
    try {
      localStorage.setItem(STORAGE_PREFS_KEY, JSON.stringify(state.prefs));
    } catch {
      // ignore quota overflow
    }
  }

  function syncEffortWithThinkToggle() {
    if (HARNESS() && HARNESS().getEffortMode && HARNESS().setEffortMode) {
      const curEff = HARNESS().getEffortMode();
      if (state.prefs.think && (curEff === "fast" || curEff === "balanced")) {
        HARNESS().setEffortMode("deep", { silentSync: true });
      } else if (!state.prefs.think && curEff === "deep") {
        HARNESS().setEffortMode("balanced", { silentSync: true });
      }
    }
  }

  function syncToolControlsUi() {
    const setChip = (btn, active) => {
      if (!btn) return;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", String(active));
      btn.textContent = active ? "Bật" : "Tắt";
    };
    setChip(els.btnToolWeb, state.prefs.webSearch);
    setChip(els.btnToolThink, state.prefs.think);
    setChip(els.btnToolPython, state.prefs.python);
    setChip(els.btnToolIde, state.prefs.ide);
    setChip(els.btnToolOffice, state.prefs.office !== false);
    setChip(els.btnToolBrowser, state.prefs.browser);
    setChip(els.btnToolCowork, state.prefs.cowork);

    if (els.toolsCountBadge) {
      const enabledCnt = [
        state.prefs.webSearch,
        state.prefs.think,
        state.prefs.python,
        state.prefs.ide,
        state.prefs.office !== false,
        state.prefs.browser,
        state.prefs.cowork,
      ].filter(Boolean).length;
      els.toolsCountBadge.textContent = String(enabledCnt);
    }

    els.drawerWebToggle.checked = state.prefs.webSearch;
    els.drawerThinkToggle.checked = state.prefs.think;
    els.drawerPythonToggle.checked = state.prefs.python;

    els.ctxSlider.value = String(state.prefs.num_ctx);
    els.ctxValue.textContent = formatNumber(state.prefs.num_ctx);
    els.tempSlider.value = String(state.prefs.temperature);
    els.tempValue.textContent = Number(state.prefs.temperature).toFixed(1);
    els.topPSlider.value = String(state.prefs.top_p);
    els.topPValue.textContent = Number(state.prefs.top_p).toFixed(2);
    els.maxTokensSelect.value = String(state.prefs.num_predict);
    els.runtimeCtxBadge.textContent = `${Math.round(state.prefs.num_ctx / 1024)}K ctx`;
    if (els.heroCtxSummary) {
      els.heroCtxSummary.textContent = `${Math.round(state.prefs.num_ctx / 1024)}K`;
    }
    if (typeof renderContextHud === "function") {
      renderContextHud();
    }
  }

  function setToolsPopoverOpen(open) {
    state.toolsPopoverOpen = Boolean(open);
    if (els.toolsPopover) els.toolsPopover.hidden = !state.toolsPopoverOpen;
    if (els.btnToolsPopover) {
      els.btnToolsPopover.setAttribute("aria-expanded", String(state.toolsPopoverOpen));
      els.btnToolsPopover.classList.toggle("is-open", state.toolsPopoverOpen);
    }
  }

  function getEnabledToolsArray() {
    const list = [];
    if (state.prefs.webSearch) {
      list.push("web_search", "fetch_webpage", "get_current_time");
    }
    if (state.prefs.python) {
      list.push("run_python");
    }
    if (state.prefs.ide) {
      list.push("ide_workspace");
    }
    if (state.prefs.office !== false) {
      list.push("office_suite");
    }
    if (state.prefs.browser) {
      list.push("browser_auto");
    }
    if (state.prefs.cowork) {
      list.push("cowork_dot");
    }
    return list;
  }

  /* Split-Screen Studio Controller (IDE Code / Canvas Preview / Browser Live / Cowork & Dot) */
  function switchStudioTab(tabName) {
    const valid = ["ide", "canvas", "browser", "dot"];
    const target = valid.includes(tabName) ? tabName : "ide";
    state.studioTab = target;
    for (const btn of els.studioTabs) {
      const act = btn.dataset.studioTab === target;
      btn.classList.toggle("is-active", act);
      btn.setAttribute("aria-selected", String(act));
    }
    for (const [k, panel] of Object.entries(els.studioPanels)) {
      if (panel) panel.hidden = k !== target;
    }
    if (target === "ide" && IDE()) IDE().refreshEditor();
    if (target === "canvas" && IDE()) IDE().loadPreview();
    if (target === "browser" && BROWSER()) BROWSER().refreshState();
    if (target === "dot" && DOT()) DOT().refreshAll();
  }

  function openStudio(tabName) {
    state.studioOpen = true;
    els.appShell.classList.add("is-studio-open");
    if (els.studioDock) els.studioDock.hidden = false;
    if (els.studioResizer) els.studioResizer.hidden = false;
    if (els.btnToggleStudio) {
      els.btnToggleStudio.classList.add("is-active");
      els.btnToggleStudio.setAttribute("aria-expanded", "true");
    }
    if (state.sidebarOpen) {
      setSidebarOpen(false, true);
    }
    switchStudioTab(tabName || state.studioTab);
    syncLidarDensityMode();
  }

  function closeStudio() {
    state.studioOpen = false;
    els.appShell.classList.remove("is-studio-open");
    if (els.studioDock) els.studioDock.hidden = true;
    if (els.studioResizer) els.studioResizer.hidden = true;
    if (els.btnToggleStudio) {
      els.btnToggleStudio.classList.remove("is-active");
      els.btnToggleStudio.setAttribute("aria-expanded", "false");
    }
    syncLidarDensityMode();
  }

  function syncLidarUi(snap) {
    if (!snap) return;
    const sel = snap.selection || (snap.autoCycle ? "auto" : snap.targetModel) || "auto";
    for (const btn of els.lidarBtns) {
      const act = btn.dataset.lidarModel === sel;
      btn.classList.toggle("is-active", act);
      btn.setAttribute("aria-pressed", String(act));
    }
    if (els.lidarModelReadout) {
      const key = snap.targetModel || snap.activeModel || "building";
      els.lidarModelReadout.textContent = snap.modelLabel || LIDAR_LABELS[key] || "Tòa nhà";
    }
    if (els.lidarPointsReadout) {
      const pts = Number(snap.pointCount || 16384);
      els.lidarPointsReadout.textContent = `${formatNumber(pts)} điểm`;
    }
  }

  function syncLidarDensityMode() {
    const lidar = window.LuuVanLidar;
    if (!lidar || typeof lidar.setDensityMode !== "function") return;
    if (els.authOverlay && !els.authOverlay.hidden) {
      lidar.setDensityMode("lock");
    } else if (els.workspace && els.workspace.classList.contains("is-empty") && !state.studioOpen) {
      lidar.setDensityMode("hero");
    } else {
      lidar.setDensityMode("ambient");
    }
  }

  /* Theme Handling (Vantage Obsidian Dark default <-> Vantage Daylight Survey Light) */
  function normalizeTheme(raw) {
    if (raw === "light" || raw === "day" || raw === "survey") return "light";
    return "dark";
  }

  function applyTheme(theme) {
    const norm = normalizeTheme(theme);
    if (norm === "light") {
      document.documentElement.setAttribute("data-theme", "light");
      els.themeIconSun.hidden = true;
      els.themeIconMoon.hidden = false;
      els.btnToggleTheme.setAttribute("aria-label", "Chuyển sang giao diện tối Vantage");
      els.btnToggleTheme.title = "Chuyển sang giao diện tối Vantage";
    } else {
      document.documentElement.setAttribute("data-theme", "dark");
      els.themeIconSun.hidden = false;
      els.themeIconMoon.hidden = true;
      els.btnToggleTheme.setAttribute("aria-label", "Chuyển sang giao diện sáng Survey");
      els.btnToggleTheme.title = "Chuyển sang giao diện sáng Survey";
    }
    try {
      localStorage.setItem(STORAGE_THEME_KEY, norm);
    } catch {
      // ignore
    }
    if (window.LuuVanLidar && typeof window.LuuVanLidar.setTheme === "function") {
      window.LuuVanLidar.setTheme(norm);
    }
    if (MOTION && typeof MOTION.refreshTheme === "function") {
      MOTION.refreshTheme(norm);
    }
  }

  /* Sidebar & Slide-Over Drawers (Default-Collapsed Fixed Drawer Across All Viewports) */
  let sidebarHideTimer = null;

  function setSidebarOpen(open, persist = true, immediate = false) {
    state.sidebarOpen = Boolean(open);
    if (sidebarHideTimer) {
      clearTimeout(sidebarHideTimer);
      sidebarHideTimer = null;
    }
    if (els.btnToggleSidebar) {
      els.btnToggleSidebar.setAttribute("aria-expanded", String(state.sidebarOpen));
    }
    if (persist) {
      try {
        localStorage.setItem(STORAGE_SIDEBAR_KEY, state.sidebarOpen ? "true" : "false");
      } catch {
        // ignore storage restrictions
      }
    }
    if (state.sidebarOpen) {
      if (els.sidebar) els.sidebar.hidden = false;
      if (els.sidebarScrim) els.sidebarScrim.hidden = false;
      const show = () => {
        if (!state.sidebarOpen) return;
        els.appShell.classList.add("is-sidebar-open");
        if (els.sidebarScrim) els.sidebarScrim.classList.add("is-open");
      };
      if (immediate) show();
      else requestAnimationFrame(show);
    } else {
      els.appShell.classList.remove("is-sidebar-open");
      if (els.sidebarScrim) els.sidebarScrim.classList.remove("is-open");
      const hide = () => {
        if (!state.sidebarOpen) {
          if (els.sidebar) els.sidebar.hidden = true;
          if (els.sidebarScrim) els.sidebarScrim.hidden = true;
        }
      };
      if (immediate) hide();
      else sidebarHideTimer = setTimeout(hide, 260);
    }
  }

  function initSidebarState() {
    let saved = "false";
    try {
      const existing = localStorage.getItem(STORAGE_SIDEBAR_KEY);
      if (existing === null) {
        localStorage.setItem(STORAGE_SIDEBAR_KEY, "false");
        saved = "false";
      } else {
        saved = existing;
      }
    } catch {
      saved = "false";
    }
    setSidebarOpen(saved === "true", false, true);
  }

  function toggleSidebar() {
    setSidebarOpen(!state.sidebarOpen, true, false);
  }

  function closeMobileSidebar() {
    setSidebarOpen(false, true, false);
  }

  function drawerPanelFor(which) {
    if (which === "api") return els.apiDrawer;
    if (which === "skills") return els.skillsDrawer;
    return els.settingsDrawer;
  }

  function drawerButtonFor(which) {
    if (which === "api") return els.btnToggleApi;
    if (which === "skills") return els.btnToggleSkills;
    return els.btnToggleSettings;
  }

  function openDrawer(which) {
    if (state.activeDrawer === which) {
      closeDrawers();
      return;
    }
    closeDrawers(true);
    if (state.sidebarOpen) {
      setSidebarOpen(false, true);
    }
    state.activeDrawer = which;
    const panel = drawerPanelFor(which);
    if (which === "api") {
      updateShareFields();
      refreshApiKeys();
    }
    if (which === "skills") {
      renderContextHud();
      renderSessionMemoryUi();
      renderSkillsDrawer();
      refreshSkills();
      refreshSessionContext();
      if (HARNESS()) HARNESS().refreshHarnessState();
    }

    els.drawerScrim.hidden = false;
    if (panel) panel.hidden = false;
    if (els.btnToggleApi) els.btnToggleApi.setAttribute("aria-expanded", String(which === "api"));
    if (els.btnToggleSettings) els.btnToggleSettings.setAttribute("aria-expanded", String(which === "settings"));
    if (els.btnToggleSkills) els.btnToggleSkills.setAttribute("aria-expanded", String(which === "skills"));

    requestAnimationFrame(() => {
      els.drawerScrim.classList.add("is-open");
      if (panel) panel.classList.add("is-open");
    });
  }

  function closeDrawers(immediate = false) {
    if (!state.activeDrawer) return;
    const prev = state.activeDrawer;
    state.activeDrawer = null;
    if (els.btnToggleApi) els.btnToggleApi.setAttribute("aria-expanded", "false");
    if (els.btnToggleSettings) els.btnToggleSettings.setAttribute("aria-expanded", "false");
    if (els.btnToggleSkills) els.btnToggleSkills.setAttribute("aria-expanded", "false");
    els.drawerScrim.classList.remove("is-open");
    if (els.apiDrawer) els.apiDrawer.classList.remove("is-open");
    if (els.settingsDrawer) els.settingsDrawer.classList.remove("is-open");
    if (els.skillsDrawer) els.skillsDrawer.classList.remove("is-open");

    const hideAll = () => {
      if (!state.activeDrawer) {
        els.drawerScrim.hidden = true;
        if (els.apiDrawer) els.apiDrawer.hidden = true;
        if (els.settingsDrawer) els.settingsDrawer.hidden = true;
        if (els.skillsDrawer) els.skillsDrawer.hidden = true;
      }
    };
    if (immediate) hideAll();
    else setTimeout(hideAll, 320);

    if (!immediate) {
      const trigger = drawerButtonFor(prev);
      if (trigger) trigger.focus();
    }
  }

  /* Skills Catalog, Session Memory & Slash Command Helpers */
  function activeSessionId() {
    return state.activeChatId || "default";
  }

  function estimateChatTokensLocal(chat) {
    const msgs = chat && Array.isArray(chat.messages) ? chat.messages : [];
    let totalChars = (els.systemPrompt && els.systemPrompt.value ? els.systemPrompt.value.length : 0) + 600;
    for (const m of msgs) {
      totalChars += String(m.content || "").length;
      if (m.thinking) totalChars += String(m.thinking).length * 0.5;
      if (Array.isArray(m.images)) totalChars += m.images.length * 1024;
    }
    if (state.sessionLedger && state.sessionLedger.compacted_summary) {
      totalChars += String(state.sessionLedger.compacted_summary).length;
    }
    return msgs.length ? Math.max(120, Math.round(totalChars / 3.4)) : 0;
  }

  function renderContextHud() {
    const maxCtx = Math.max(
      8192,
      Number((state.contextMeta && state.contextMeta.max_ctx) || state.prefs.num_ctx || 65536)
    );
    const chat = getActiveChat();
    const estTokens =
      state.contextMeta && typeof state.contextMeta.est_tokens === "number"
        ? Math.max(0, state.contextMeta.est_tokens)
        : estimateChatTokensLocal(chat);
    const pctRaw =
      state.contextMeta && typeof state.contextMeta.usage_pct === "number"
        ? state.contextMeta.usage_pct
        : (estTokens / maxCtx) * 100;
    const pct = Math.max(0, Math.min(100, pctRaw));
    const roundedPct = Math.round(pct);

    if (els.ctxMeterText) {
      els.ctxMeterText.textContent = `${roundedPct}%`;
    }
    if (els.btnCtxMeter) {
      els.btnCtxMeter.title = `Ngữ cảnh phiên: ${formatNumber(estTokens)} / ${formatNumber(maxCtx)} token (${roundedPct}%) — bấm để nén (/compact)`;
      els.btnCtxMeter.classList.toggle("is-warn", roundedPct >= 50 && roundedPct < 75);
      els.btnCtxMeter.classList.toggle("is-high", roundedPct >= 75);
    }
    if (els.skillsCtxUsageLabel) {
      els.skillsCtxUsageLabel.textContent = `${formatNumber(estTokens)} / ${formatNumber(maxCtx)} token (${roundedPct}%)`;
    }
    if (els.skillsCtxProgress) {
      els.skillsCtxProgress.setAttribute("aria-valuenow", String(roundedPct));
    }
    if (els.skillsCtxBarFill) {
      els.skillsCtxBarFill.style.transform = `scaleX(${(pct / 100).toFixed(3)})`;
    }
    if (els.skillsCompactMeta) {
      const ledger = state.sessionLedger;
      const compactedTurns = Number((ledger && ledger.compacted_turn_count) || 0);
      const summary = ledger && ledger.compacted_summary ? String(ledger.compacted_summary).trim() : "";
      if (summary || compactedTurns > 0) {
        const preview = summary.length > 130 ? `${summary.slice(0, 128).trimEnd()}…` : summary;
        els.skillsCompactMeta.textContent =
          compactedTurns > 0
            ? `Đã nén ${compactedTurns} lượt giữa${preview ? `: ${preview}` : "."}`
            : preview;
      } else {
        els.skillsCompactMeta.textContent = "Chưa có tóm tắt nén cho phiên này.";
      }
    }
  }

  function renderSessionMemoryUi() {
    renderContextHud();
    if (!els.sessionPinnedList) return;
    const ledger = state.sessionLedger;
    const facts = ledger && Array.isArray(ledger.pinned_facts) ? ledger.pinned_facts : [];
    if (!facts.length) {
      els.sessionPinnedList.innerHTML = `<p class="skills-meta-note">Chưa có sự kiện hoặc ràng buộc nào được ghim trong phiên này.</p>`;
      return;
    }
    els.sessionPinnedList.innerHTML = facts
      .map((item, idx) => {
        const text = typeof item === "string" ? item : String((item && item.text) || "");
        const cat = typeof item === "object" && item ? String(item.category || "constraint") : "constraint";
        const catLabel = PIN_CAT_LABELS[cat] || cat;
        return `<div class="skills-pin-card">` +
          `<div class="skills-pin-text-wrap">` +
            `<span class="skills-pin-cat">${MD.escapeHtml(catLabel)}</span>` +
            `<span class="skills-pin-text">${MD.escapeHtml(text)}</span>` +
          `</div>` +
          `<button type="button" class="btn-mini" data-unpin-idx="${idx}">Bỏ ghim</button>` +
        `</div>`;
      })
      .join("");
  }

  async function refreshSessionContext(sidOverride) {
    if (els.authOverlay && !els.authOverlay.hidden) return;
    const sid = sidOverride || activeSessionId();
    try {
      const resp = await fetch(`/api/session/${encodeURIComponent(sid)}/context`);
      if (!resp.ok) return;
      const data = await resp.json();
      if (sid !== activeSessionId()) return;
      if (data && data.ok !== false) {
        state.sessionLedger = data.state || data;
        if (data.context_meta) state.contextMeta = data.context_meta;
        renderSessionMemoryUi();
      }
    } catch {
      renderSessionMemoryUi();
    }
  }

  async function pinSessionFact(factText, category = "constraint") {
    const clean = String(factText || "").trim();
    if (!clean) return false;
    const sid = activeSessionId();
    try {
      const resp = await fetch(`/api/session/${encodeURIComponent(sid)}/pin`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ fact: clean, category }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || data.ok === false) {
        toast(data.error || "Không thể ghim ràng buộc vào phiên", "err");
        return false;
      }
      state.sessionLedger = data.state || {
        ...(state.sessionLedger || {}),
        pinned_facts: data.pinned_facts || [],
      };
      renderSessionMemoryUi();
      toast("Đã ghim ghi nhớ vào phiên", "ok");
      return true;
    } catch {
      toast("Không kết nối được tới API bộ nhớ phiên", "err");
      return false;
    }
  }

  async function unpinSessionFact(idx) {
    const sid = activeSessionId();
    try {
      const resp = await fetch(`/api/session/${encodeURIComponent(sid)}/pin/${idx}`, {
        method: "DELETE",
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || data.ok === false) {
        toast(data.error || "Không bỏ ghim được mục này", "err");
        return;
      }
      state.sessionLedger = data.state || {
        ...(state.sessionLedger || {}),
        pinned_facts: data.pinned_facts || [],
      };
      renderSessionMemoryUi();
      toast("Đã bỏ ghim khỏi bộ nhớ phiên", "info");
    } catch {
      toast("Lỗi kết nối khi bỏ ghim", "err");
    }
  }

  async function compactActiveSession() {
    const sid = activeSessionId();
    const chat = getActiveChat();
    const apiMessages = [];
    if (chat && Array.isArray(chat.messages)) {
      for (const m of chat.messages) {
        apiMessages.push({ role: m.role, content: m.content || "" });
      }
    }
    if (els.btnCompactNow) els.btnCompactNow.disabled = true;
    if (els.btnCtxMeter) els.btnCtxMeter.disabled = true;
    try {
      const resp = await fetch(`/api/session/${encodeURIComponent(sid)}/compact`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          messages: apiMessages,
          model: state.selectedModel || state.defaultModel || "",
        }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || data.ok === false) {
        toast(data.error || "Không nén được ngữ cảnh phiên", "err");
        return;
      }
      if (data.state) state.sessionLedger = data.state;
      const maxCtx = Math.max(8192, Number(state.prefs.num_ctx || 65536));
      const afterTokens = Number(data.after_tokens || 0);
      state.contextMeta = {
        est_tokens: afterTokens,
        max_ctx: maxCtx,
        usage_pct: (afterTokens / maxCtx) * 100,
        compacted: Boolean(data.compacted),
        compacted_turns: Number(data.compacted_turns || 0),
        ledger: data.state || state.sessionLedger,
      };
      renderSessionMemoryUi();
      if (data.compacted) {
        toast(`Đã nén ngữ cảnh (${formatNumber(data.before_tokens)} -> ${formatNumber(afterTokens)} token)`, "ok");
      } else {
        toast(`Ngữ cảnh đang gọn (${formatNumber(afterTokens)} token)`, "info");
      }
    } catch {
      toast("Chưa kết nối được API nén ngữ cảnh", "err");
    } finally {
      if (els.btnCompactNow) els.btnCompactNow.disabled = false;
      if (els.btnCtxMeter) els.btnCtxMeter.disabled = false;
    }
  }

  function updateSkillsCountBadges() {
    const count = state.skills.length || 36;
    if (els.skillsCountBadge) els.skillsCountBadge.textContent = String(count);
    if (els.heroSkillsSummary) els.heroSkillsSummary.textContent = `${count} Skills`;
  }

  function renderSkillsDrawer() {
    if (!els.skillsListBody) return;
    const total = state.skills.length;
    const q = normalizeSearchText(state.skillsSearch.trim());
    const filtered = state.skills.filter((sk) => {
      if (!q) return true;
      const hay = normalizeSearchText(
        `${sk.name || ""} ${sk.slug || ""} ${sk.source || ""} ${sk.summary || ""} ${(sk.triggers || []).join(" ")}`
      );
      return hay.includes(q);
    });

    if (els.skillsDrawerTotal) {
      els.skillsDrawerTotal.textContent = q
        ? `${filtered.length}/${total} kỹ năng`
        : `${total || 36} kỹ năng`;
    }

    if (!total) {
      els.skillsListBody.innerHTML = `<p class="skills-meta-note">Đang tải danh sách kỹ năng từ máy chủ…</p>`;
      return;
    }

    if (!filtered.length) {
      els.skillsListBody.innerHTML = `<p class="skills-meta-note">Không có kỹ năng nào khớp từ khóa tìm kiếm.</p>`;
      return;
    }

    const byCat = new Map();
    for (const cat of SKILL_CAT_ORDER) byCat.set(cat, []);
    for (const sk of filtered) {
      const cat = SKILL_CAT_ORDER.includes(sk.category) ? sk.category : "custom";
      byCat.get(cat).push(sk);
    }

    const groupsHtml = [];
    for (const cat of SKILL_CAT_ORDER) {
      const items = byCat.get(cat) || [];
      if (!items.length) continue;
      const cardsHtml = items
        .map((sk) => {
          const mode = sk.mode || "auto";
          const slugEsc = MD.escapeHtml(sk.slug);
          const deleteBtn = sk.builtin
            ? ""
            : `<button type="button" class="btn-mini" data-delete-skill="${slugEsc}">Xóa</button>`;
          return `<article class="skill-card" data-skill-card="${slugEsc}">` +
            `<div class="skill-card-head">` +
              `<div class="skill-card-info">` +
                `<span class="skill-card-title">${MD.escapeHtml(sk.name || sk.slug)}</span>` +
                `<span class="skill-card-source">${MD.escapeHtml(sk.source || "built-in")}</span>` +
              `</div>` +
              `<div class="skill-card-actions">` +
                `<div class="skill-mode-pills" role="group" aria-label="Chế độ ${MD.escapeHtml(sk.name || sk.slug)}">` +
                  `<button type="button" class="skill-mode-btn${mode === "auto" ? " is-active" : ""}" data-skill-slug="${slugEsc}" data-skill-mode="auto">Auto</button>` +
                  `<button type="button" class="skill-mode-btn${mode === "pinned" ? " is-pinned" : ""}" data-skill-slug="${slugEsc}" data-skill-mode="pinned">Ghim</button>` +
                  `<button type="button" class="skill-mode-btn${mode === "off" ? " is-off" : ""}" data-skill-slug="${slugEsc}" data-skill-mode="off">Tắt</button>` +
                `</div>` +
                deleteBtn +
              `</div>` +
            `</div>` +
            `<p class="skill-card-summary">${MD.escapeHtml(sk.summary || "")}</p>` +
          `</article>`;
        })
        .join("");

      groupsHtml.push(
        `<div class="skills-cat-group">` +
          `<div class="skills-cat-heading">${MD.escapeHtml(SKILL_CAT_LABELS[cat] || cat)} (${items.length})</div>` +
          cardsHtml +
        `</div>`
      );
    }

    els.skillsListBody.innerHTML = groupsHtml.join("");
  }

  async function refreshSkills() {
    if (els.authOverlay && !els.authOverlay.hidden) return;
    try {
      const resp = await fetch("/api/skills");
      if (!resp.ok) return;
      const data = await resp.json();
      const list = Array.isArray(data) ? data : data.skills;
      if (Array.isArray(list)) {
        state.skills = list;
        updateSkillsCountBadges();
        renderSkillsDrawer();
      }
      if (data && Array.isArray(data.slash_commands) && data.slash_commands.length) {
        state.slashCommands = data.slash_commands;
      }
    } catch {
      // keep existing skill list / defaults when server offline
    }
  }

  async function setSkillMode(slug, mode) {
    try {
      const resp = await fetch("/api/skills/toggle", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ slug, mode }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || data.ok === false) {
        toast(data.error || "Không đổi được trạng thái kỹ năng", "err");
        return;
      }
      const target = state.skills.find((s) => s.slug === slug);
      if (target) {
        target.mode = data.mode || mode;
      }
      renderSkillsDrawer();
      const modeText = mode === "pinned" ? "Ghim" : mode === "off" ? "Tắt" : "Auto";
      toast(`Đã chuyển "${slug}" sang ${modeText}`, "info");
    } catch {
      toast("Không kết nối được API kỹ năng", "err");
    }
  }

  async function deleteCustomSkill(slug) {
    try {
      const resp = await fetch(`/api/skills/${encodeURIComponent(slug)}`, { method: "DELETE" });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || data.ok === false) {
        toast(data.error || "Không xóa được kỹ năng tùy chỉnh", "err");
        return;
      }
      state.skills = state.skills.filter((s) => s.slug !== slug);
      updateSkillsCountBadges();
      renderSkillsDrawer();
      toast(`Đã xóa kỹ năng "${slug}"`, "info");
    } catch {
      toast("Lỗi kết nối khi xóa kỹ năng", "err");
    }
  }

  async function importGithubSkill(url) {
    const cleanUrl = String(url || "").trim();
    if (!cleanUrl) return;
    if (els.btnSkillImport) {
      els.btnSkillImport.disabled = true;
      els.btnSkillImport.textContent = "Đang nhập…";
    }
    try {
      const resp = await fetch("/api/skills/import-github", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: cleanUrl }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || data.ok === false) {
        toast(data.error || "Không nhập được Skill từ GitHub", "err");
        return;
      }
      if (els.skillGithubUrl) els.skillGithubUrl.value = "";
      await refreshSkills();
      const name = (data.skill && (data.skill.name || data.skill.slug)) || "Skill mới";
      toast(`Đã nhập kỹ năng "${name}" từ GitHub`, "ok");
    } catch {
      toast("Lỗi kết nối khi tải SKILL.md từ GitHub", "err");
    } finally {
      if (els.btnSkillImport) {
        els.btnSkillImport.disabled = false;
        els.btnSkillImport.textContent = "Nhập Skill";
      }
    }
  }

  function closeSlashMenu() {
    state.slashMenuOpen = false;
    state.slashFiltered = [];
    state.slashSelectedIdx = 0;
    if (els.slashMenu) {
      els.slashMenu.hidden = true;
      els.slashMenu.innerHTML = "";
    }
  }

  function renderSlashMenu() {
    if (!els.slashMenu) return;
    if (!state.slashMenuOpen || !state.slashFiltered.length) {
      els.slashMenu.hidden = true;
      els.slashMenu.innerHTML = "";
      return;
    }
    if (state.slashSelectedIdx >= state.slashFiltered.length) state.slashSelectedIdx = 0;
    if (state.slashSelectedIdx < 0) state.slashSelectedIdx = state.slashFiltered.length - 1;

    els.slashMenu.innerHTML = state.slashFiltered
      .map((cmd, idx) => {
        const selected = idx === state.slashSelectedIdx;
        return `<button type="button" class="slash-item${selected ? " is-selected" : ""}" role="option" aria-selected="${selected}" data-slash-cmd="${MD.escapeHtml(cmd.command)}">` +
          `<span class="slash-item-main">` +
            `<code class="slash-cmd-code">${MD.escapeHtml(cmd.command)}</code>` +
            `<span class="slash-cmd-desc">${MD.escapeHtml(cmd.description || "")}</span>` +
          `</span>` +
          `<span class="slash-cmd-title">${MD.escapeHtml(cmd.title || "")}</span>` +
        `</button>`;
      })
      .join("");
    els.slashMenu.hidden = false;

    const selectedEl = els.slashMenu.querySelector(".slash-item.is-selected");
    if (selectedEl && typeof selectedEl.scrollIntoView === "function") {
      selectedEl.scrollIntoView({ block: "nearest" });
    }
  }

  function updateSlashAutocomplete() {
    if (!els.promptInput || !els.slashMenu) return;
    const val = els.promptInput.value || "";
    const match = val.match(/^\/([a-zA-Z0-9_-]*)$/);
    if (!match) {
      if (state.slashMenuOpen) closeSlashMenu();
      return;
    }
    const q = normalizeSearchText(match[1]);
    const list = state.slashCommands.filter((item) => {
      if (!q) return true;
      const hay = normalizeSearchText(`${item.command} ${item.title} ${item.description}`);
      return hay.includes(q);
    });
    if (!list.length) {
      closeSlashMenu();
      return;
    }
    state.slashFiltered = list;
    if (state.slashSelectedIdx >= list.length) state.slashSelectedIdx = 0;
    state.slashMenuOpen = true;
    renderSlashMenu();
  }

  function selectSlashCommand(cmdItem) {
    if (!cmdItem) return;
    const cmd = cmdItem.command;
    closeSlashMenu();
    if (cmd === "/skills") {
      els.promptInput.value = "";
      autoResizePrompt();
      openDrawer("skills");
      return;
    }
    if (cmd === "/clear") {
      els.promptInput.value = "";
      autoResizePrompt();
      startNewChat();
      toast("Đã bắt đầu cuộc trò chuyện mới", "info");
      return;
    }
    if (cmd === "/compact") {
      els.promptInput.value = "";
      autoResizePrompt();
      compactActiveSession();
      return;
    }
    els.promptInput.value = `${cmd} `;
    autoResizePrompt();
    els.promptInput.focus();
    const pos = els.promptInput.value.length;
    els.promptInput.setSelectionRange(pos, pos);
  }

  function handleClientOnlySlash(rawText) {
    const trimmed = String(rawText || "").trim();
    if (!trimmed.startsWith("/")) return false;
    const lower = trimmed.toLowerCase();
    if (lower === "/skills") {
      openDrawer("skills");
      return true;
    }
    if (lower === "/clear") {
      startNewChat();
      toast("Đã bắt đầu cuộc trò chuyện mới", "info");
      return true;
    }
    if (lower === "/compact") {
      compactActiveSession();
      return true;
    }
    if (lower === "/remember") {
      openDrawer("skills");
      setTimeout(() => {
        if (els.sessionPinInput) els.sessionPinInput.focus();
      }, 60);
      return true;
    }
    return false;
  }

  /* API & Chia sẻ Snippets + Multi-Key Portal */
  function updateShareFields() {
    const origin = window.location.origin;
    const modelId = state.selectedModel || state.defaultModel;
    els.shareWebUrl.value = origin;
    els.shareApiUrl.value = `${origin}/v1`;
    els.shareModelId.value = modelId;

    const tab = state.activeSnippetTab || "openai";
    if (tab === "codex") {
      els.shareApiSnippet.textContent =
        `# ~/.codex/config.toml (OpenAI Responses API)\n` +
        `model_provider = "luuvan"\n` +
        `model = "${modelId}"\n\n` +
        `[model_providers.luuvan]\n` +
        `name = "Roloc AI"\n` +
        `base_url = "${origin}/v1"\n` +
        `env_key = "LUUVAN_API_KEY"\n` +
        `wire_api = "responses"`;
    } else if (tab === "claude") {
      els.shareApiSnippet.textContent =
        `# Claude Code CLI (Anthropic /v1/messages)\n` +
        `export ANTHROPIC_BASE_URL="${origin}"\n` +
        `export ANTHROPIC_AUTH_TOKEN="YOUR_ACCESS_KEY"\n` +
        `export ANTHROPIC_MODEL="${modelId}"\n` +
        `claude`;
    } else if (tab === "gemini") {
      els.shareApiSnippet.textContent =
        `curl "${origin}/v1beta/models/${modelId}:generateContent" \\\n` +
        `  -H "x-goog-api-key: YOUR_ACCESS_KEY" \\\n` +
        `  -H "Content-Type: application/json" \\\n` +
        `  -d '{"contents":[{"role":"user","parts":[{"text":"Chào Roloc AI"}]}]}'`;
    } else if (tab === "agentic") {
      els.shareApiSnippet.textContent =
        `curl "${origin}/v1/chat/completions" \\\n` +
        `  -H "Authorization: Bearer YOUR_ACCESS_KEY" \\\n` +
        `  -H "Content-Type: application/json" \\\n` +
        `  -d '{"model":"${modelId}","effort_mode":"deep","luuvan_tools":"auto","messages":[{"role":"user","content":"Tìm tin mới về GPU NVIDIA hôm nay kèm link."}]}'`;
    } else {
      els.shareApiSnippet.textContent =
        `from openai import OpenAI\n\n` +
        `client = OpenAI(\n` +
        `    base_url="${origin}/v1",\n` +
        `    api_key="YOUR_ACCESS_KEY",\n` +
        `)\n` +
        `resp = client.chat.completions.create(\n` +
        `    model="${modelId}",\n` +
        `    messages=[{"role": "user", "content": "Chào Roloc AI"}],\n` +
        `)\n` +
        `print(resp.choices[0].message.content)`;
    }
  }

  function renderApiKeysSummary(data) {
    const totals = (data && data.totals) || {};
    if (els.apiUsageRequests) els.apiUsageRequests.textContent = formatNumber(totals.requests || 0);
    if (els.apiUsagePrompt) els.apiUsagePrompt.textContent = formatNumber(totals.prompt_tokens || 0);
    if (els.apiUsageCompletion) els.apiUsageCompletion.textContent = formatNumber(totals.completion_tokens || 0);

    if (!els.apiKeyList) return;
    const keys = Array.isArray(data && data.keys) ? data.keys : [];
    if (!keys.length) {
      els.apiKeyList.innerHTML = `<div class="api-key-sub">Chưa tạo khóa API phụ nào. Tạo khóa phụ bên trên để chia sẻ giới hạn RPM theo từng ứng dụng.</div>`;
      return;
    }
    els.apiKeyList.innerHTML = keys
      .map((k) => {
        const rev = Boolean(k.revoked);
        const toolsLbl = k.allow_agentic_tools ? "47 Tools" : "Chat thuần";
        const actionHtml = rev
          ? `<span class="api-key-sub">Đã thu hồi</span>`
          : `<button type="button" class="btn-mini" data-revoke-key="${MD.escapeHtml(k.id)}">Thu hồi</button>`;
        return (
          `<div class="api-key-item${rev ? " is-revoked" : ""}">` +
            `<div class="api-key-meta">` +
              `<span class="api-key-name">${MD.escapeHtml(k.name)} <span class="mono-input">(${MD.escapeHtml(k.key_prefix)})</span></span>` +
              `<span class="api-key-sub num">${MD.escapeHtml(String(k.rpm_limit || 60))} req/p · ${toolsLbl} · ${formatNumber(k.requests || 0)} req · ${formatNumber((k.prompt_tokens || 0) + (k.completion_tokens || 0))} tok</span>` +
            `</div>` +
            actionHtml +
          `</div>`
        );
      })
      .join("");
  }

  async function refreshApiKeys() {
    if (!els.apiKeyList) return;
    try {
      const r = await fetch("/api/keys");
      if (!r.ok) return;
      const d = await r.json();
      if (d && d.ok) renderApiKeysSummary(d);
    } catch {
      // ignore offline poll
    }
  }

  async function createApiKeySubmit(e) {
    e.preventDefault();
    const name = els.apiKeyNameInput ? els.apiKeyNameInput.value.trim() : "";
    if (!name) return;
    const rpm = els.apiKeyRpmSelect ? Number(els.apiKeyRpmSelect.value) : 60;
    const allowTools = els.apiKeyAgenticCheck ? Boolean(els.apiKeyAgenticCheck.checked) : true;
    try {
      const r = await fetch("/api/keys", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, rpm_limit: rpm, allow_agentic_tools: allowTools }),
      });
      const d = await r.json();
      if (!r.ok || !d.ok) {
        toast((d && d.error) || "Không thể tạo khóa API", "err");
        return;
      }
      if (els.apiKeyNameInput) els.apiKeyNameInput.value = "";
      await refreshApiKeys();
      if (els.apiKeyCreatedBox && els.apiKeyCreatedValue && d.secret_once) {
        els.apiKeyCreatedValue.value = d.secret_once;
        els.apiKeyCreatedBox.hidden = false;
      }
      toast(`Đã tạo khóa phụ "${name}"`, "ok");
    } catch {
      toast("Lỗi mạng khi tạo khóa API", "err");
    }
  }

  async function revokeApiKeyById(keyId) {
    if (!keyId) return;
    try {
      const r = await fetch(`/api/keys/${encodeURIComponent(keyId)}`, { method: "DELETE" });
      const d = await r.json();
      if (r.ok && d.ok) {
        await refreshApiKeys();
        toast("Đã thu hồi khóa API phụ", "info");
      } else {
        toast((d && d.error) || "Không thể thu hồi khóa", "err");
      }
    } catch {
      toast("Lỗi mạng khi thu hồi khóa", "err");
    }
  }

  async function copyToClipboard(text, okMsg) {
    try {
      await navigator.clipboard.writeText(String(text || ""));
      toast(okMsg || "Đã sao chép vào khay nhớ tạm", "ok");
      return true;
    } catch {
      toast("Trình duyệt không cho phép sao chép tự động", "err");
      return false;
    }
  }

  /* Local Chat Persistence */
  function getActiveChat() {
    return state.chats.find((c) => c.id === state.activeChatId) || null;
  }

  function saveChatsLocal() {
    try {
      localStorage.setItem(STORAGE_CHATS_KEY, JSON.stringify(state.chats));
    } catch {
      // ignore quota overflow
    }
  }

  function applySettingsFromChat(chat) {
    if (!chat) return;
    els.systemPrompt.value = chat.system_prompt || "";
    const s = chat.settings || {};
    if (typeof s.temperature === "number") state.prefs.temperature = s.temperature;
    if (typeof s.top_p === "number") state.prefs.top_p = s.top_p;
    if (typeof s.num_ctx === "number") state.prefs.num_ctx = Math.min(65536, Math.max(8192, s.num_ctx));
    if (typeof s.num_predict === "number") state.prefs.num_predict = s.num_predict;
    if (typeof s.think === "boolean") state.prefs.think = s.think;
    syncToolControlsUi();
    if (state.deepseekLocked) {
      state.selectedModel = state.defaultModel || "deepseek-v4.1-flash-uncensored";
      if (els.modelSelect) els.modelSelect.value = state.selectedModel;
      updateShareFields();
    } else if (chat.model && state.models.some((m) => m.name === chat.model)) {
      state.selectedModel = chat.model;
      els.modelSelect.value = chat.model;
      updateShareFields();
    }
  }

  function currentOptions() {
    return {
      temperature: Number(state.prefs.temperature),
      top_p: Number(state.prefs.top_p),
      num_ctx: Number(state.prefs.num_ctx),
      num_predict: Number(state.prefs.num_predict),
      think: Boolean(state.prefs.think),
    };
  }

  function persistChat(chat) {
    chat.model = state.selectedModel || chat.model || state.defaultModel;
    chat.system_prompt = els.systemPrompt.value;
    chat.settings = currentOptions();
    chat.updated_at = Date.now() / 1000;
    state.chats.sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0));
    saveChatsLocal();
    renderChatList();
  }

  function loadChatsLocal() {
    try {
      const raw = localStorage.getItem(STORAGE_CHATS_KEY);
      const parsed = raw ? JSON.parse(raw) : [];
      state.chats = Array.isArray(parsed) ? parsed : [];
    } catch {
      state.chats = [];
    }
    state.chats.sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0));
    // Start fresh on flagship empty stage if user has no active selection
    renderAll(getActiveChat(), false, false);
  }

  function renderAll(chat, animateMorph = false, syncServer = true) {
    if (!state.abortController && DOT()) {
      DOT().clearPlan();
      DOT().clearApproval();
    }
    renderChatList();
    renderMessages(chat, animateMorph);
    state.contextMeta = null;
    state.sessionLedger = null;
    renderSessionMemoryUi();
    if (syncServer) {
      refreshSessionContext(chat ? chat.id : "default");
    }
  }

  /* Chat List Rendering */
  function renderChatList() {
    const q = normalizeSearchText(state.searchQuery.trim());
    const filtered = state.chats.filter((c) => {
      if (!q) return true;
      if (normalizeSearchText(c.title).includes(q)) return true;
      return (c.messages || []).some((m) => normalizeSearchText(m.content).includes(q));
    });

    if (!filtered.length) {
      els.chatList.innerHTML = `<p class="chat-empty-note">${
        q
          ? "Không tìm thấy hội thoại khớp từ khóa."
          : "Chưa có lịch sử. Mọi cuộc trò chuyện lưu riêng ngay trên trình duyệt này."
      }</p>`;
      return;
    }

    els.chatList.innerHTML = filtered
      .map((c) => {
        const active = c.id === state.activeChatId ? " is-active" : "";
        const confirming = state.confirmDeleteId === c.id;
        const fullTitle = c.title || "Cuộc trò chuyện mới";
        const shortTitle =
          fullTitle.length > 26 ? `${fullTitle.slice(0, 25).trimEnd()}…` : fullTitle;
        return `<div class="chat-item${active}" data-id="${MD.escapeHtml(c.id)}">` +
          `<button type="button" class="chat-item-select" title="${MD.escapeHtml(fullTitle)}">${MD.escapeHtml(shortTitle)}</button>` +
          `<div class="chat-item-actions">` +
            `<button type="button" class="btn-icon btn-rename-chat" aria-label="Đổi tên ${MD.escapeHtml(fullTitle)}" title="Đổi tên">` +
              `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 1 1 3 3L7 19l-4 1 1-4Z"/></svg>` +
            `</button>` +
            `<button type="button" class="${confirming ? "btn-mini btn-delete-chat" : "btn-icon btn-delete-chat"}" aria-label="Xóa ${MD.escapeHtml(fullTitle)}" title="${confirming ? "Nhấn lần nữa để xóa" : "Xóa"}">` +
              (confirming
                ? "Xóa?"
                : `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6h18"/><path d="M8 6V4h8v2"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/></svg>`) +
            `</button>` +
          `</div>` +
        `</div>`;
      })
      .join("");
  }

  /* Message Stream Rendering & Empty Stage Morph */
  function setWorkspaceEmpty(isEmpty, animateFlip = false) {
    const wasEmpty = els.workspace.classList.contains("is-empty");
    const apply = () => {
      els.workspace.classList.toggle("is-empty", isEmpty);
      els.appShell.classList.toggle("has-messages", !isEmpty);
      els.emptyHero.hidden = !isEmpty;
      els.bentoPrompts.hidden = !isEmpty;
    };
    if (animateFlip && wasEmpty && !isEmpty && MOTION) {
      MOTION.flipElementY(els.composerDock, apply);
    } else {
      apply();
    }
    syncLidarDensityMode();
  }

  function renderMessages(chat, animateMorph = false) {
    const messages = chat ? chat.messages || [] : [];
    els.activeChatTitle.textContent = chat ? chat.title : "Roloc AI";

    if (!messages.length) {
      setWorkspaceEmpty(true, false);
      els.messageList.innerHTML = "";
      return;
    }

    setWorkspaceEmpty(false, animateMorph);

    els.messageList.innerHTML = messages
      .map((msg, idx) => {
        if (msg.role === "user") {
          const imgsHtml =
            Array.isArray(msg.images) && msg.images.length
              ? `<div class="msg-images">${msg.images
                  .map(
                    (b64, imgIdx) =>
                      `<img class="msg-thumb" src="data:image/png;base64,${MD.escapeHtml(b64)}" alt="Ảnh đính kèm ${imgIdx + 1}">`
                  )
                  .join("")}</div>`
              : "";
          return `<div class="msg-row msg-row-user" data-idx="${idx}">` +
            `<div class="msg-user-bubble">${imgsHtml}<div>${MD.escapeHtml(msg.content || "")}</div></div>` +
          `</div>`;
        }

        const parsed = MD.splitThinkTags(msg.content || "", msg.thinking || "");
        const isLast = idx === messages.length - 1;
        const isStreaming = Boolean(msg.streaming);
        const matchedHtml = HARNESS() ? HARNESS().renderMatchedLessonsHtml(msg.harnessMatched || []) : "";
        const agentTeamHtml = HARNESS() && HARNESS().renderAgentTeamHtml ? HARNESS().renderAgentTeamHtml(msg.agentTeam) : "";
        const phasesHtml = HARNESS() ? HARNESS().renderHarnessPhasesHtml(msg.harnessPhases || []) : "";
        const hookBadgesHtml = HARNESS() ? HARNESS().renderHookBadgesHtml(msg.tools) : "";
        const savedLessonHtml = HARNESS() ? HARNESS().renderHarnessLessonHtml(msg.harnessLesson) : "";
        const toolsHtml = MD.renderToolTimeline(msg.tools);
        const citationsHtml = MD.renderCitations(msg.tools);
        const pythonHtml = MD.renderPythonCards(msg.tools, state.openAccordionKeys, idx);
        const filesHtml = MD.renderFileAttachments ? MD.renderFileAttachments(msg.files || []) : "";
        const thoughtHtml = MD.renderThoughtAccordion(
          parsed.thinking,
          isStreaming,
          Boolean(parsed.answer),
          msg.thinkSeconds || 0,
          state.openAccordionKeys,
          idx
        );

        let proseHtml = "";
        if (parsed.answer) {
          proseHtml = `<div class="prose">${MD.renderMarkdown(parsed.answer)}</div>`;
        } else if (isStreaming) {
          const hasRunningTool = Array.isArray(msg.tools) && msg.tools.some((t) => t.status === "running");
          const waitText = hasRunningTool
            ? "Đang tổng hợp kết quả từ công cụ…"
            : parsed.thinking
            ? "Đang hoàn thiện câu trả lời…"
            : "Đang sinh phản hồi trên GPU…";
          proseHtml = `<div class="streaming-placeholder">` +
            `<svg class="spin-svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" aria-hidden="true"><path d="M21 12a9 9 0 1 1-6.219-8.56"/></svg>` +
            `<span>${waitText}</span>` +
          `</div>`;
        }

        const statParts = [];
        if (msg.stats && msg.stats.evalCount) {
          statParts.push(`${msg.stats.evalCount} token`);
          statParts.push(`${msg.stats.tokPerSec.toFixed(1)} tok/s`);
        }
        if (msg.stats && msg.stats.toolRounds > 0) {
          statParts.push(`${msg.stats.toolRounds} vòng công cụ`);
        }
        const statsHtml = statParts.length
          ? `<span class="msg-stats num">${MD.escapeHtml(statParts.join(", "))}</span>`
          : "";

        const regenBtn =
          isLast && !isStreaming
            ? `<button type="button" class="btn-mini btn-regen">Tạo lại</button>`
            : "";

        const actionsHtml = isStreaming
          ? ""
          : `<div class="msg-meta-bar">` +
              `<button type="button" class="btn-mini btn-copy-msg" data-idx="${idx}">Sao chép</button>` +
              `${regenBtn}${statsHtml}` +
            `</div>`;

        const skillsList = Array.isArray(msg.skills) ? msg.skills : [];
        const skillsHtml = skillsList.length
          ? `<div class="msg-skills-row">${skillsList
              .map((sk) => {
                const label = typeof sk === "string" ? sk : String((sk && (sk.name || sk.slug)) || "");
                return label ? `<span class="msg-skill-chip">${MD.escapeHtml(label)}</span>` : "";
              })
              .join("")}</div>`
          : "";

        return `<div class="msg-row msg-row-assistant" data-idx="${idx}">` +
          `<div class="msg-assistant-body">` +
            `<div class="msg-assistant-head">` +
              `<span class="msg-avatar" aria-hidden="true">` +
                `<svg width="14" height="14" viewBox="0 0 48 48" fill="none" aria-hidden="true"><path d="M24 6L40 15V33L24 42L8 33V15L24 6Z" stroke="currentColor" stroke-width="2.6" stroke-linejoin="round"/></svg>` +
              `</span>` +
              `<span>Roloc AI</span>` +
            `</div>` +
            `${skillsHtml}${matchedHtml}${agentTeamHtml}${phasesHtml}${toolsHtml}${hookBadgesHtml}${citationsHtml}${pythonHtml}${thoughtHtml}${proseHtml}${savedLessonHtml}${filesHtml}${actionsHtml}` +
          `</div>` +
        `</div>`;
      })
      .join("");

    if (state.autoScroll) {
      els.chatScroll.scrollTop = els.chatScroll.scrollHeight;
    }
  }

  /* Live GPU Telemetry HUD */
  function updateTelemetryHud(telemetry, fallbackGpuLabel, runningModels) {
    const gpuName =
      (telemetry && (telemetry.gpu_name || telemetry.name)) ||
      fallbackGpuLabel ||
      "NVIDIA A100 80 GB";
    els.runtimeGpu.textContent = gpuName;
    els.topbarHostChip.textContent = shortGpuChip(gpuName);
    els.heroHardwareText.textContent = `Host local / ${gpuName}`;
    els.authHostLabel.textContent = `Host local / ${gpuName}`;

    if (telemetry && telemetry.ctx_default) {
      els.runtimeCtxBadge.textContent = `${Math.round(Number(telemetry.ctx_default) / 1024)}K ctx`;
    }

    let usedGb = null;
    let totalGb = null;

    if (telemetry && typeof telemetry.vram_used_mb === "number" && typeof telemetry.vram_total_mb === "number" && telemetry.vram_total_mb > 0) {
      usedGb = telemetry.vram_used_mb / 1024;
      totalGb = telemetry.vram_total_mb / 1024;
    } else if (Array.isArray(runningModels) && runningModels.length && runningModels[0].size_vram) {
      usedGb = runningModels[0].size_vram / (1024 * 1024 * 1024);
      totalGb = /80\s*GB/i.test(gpuName) ? 80 : 24;
    }

    if (usedGb !== null && totalGb !== null && totalGb > 0) {
      const pct = Math.max(0, Math.min(1, usedGb / totalGb));
      els.runtimeVram.textContent = `${usedGb.toFixed(1)} / ${totalGb.toFixed(0)} GB`;
      els.vramBarFill.style.transform = `scaleX(${pct.toFixed(3)})`;
      els.vramProgress.setAttribute("aria-valuenow", String(Math.round(pct * 100)));
    } else {
      els.runtimeVram.textContent = "Chờ kết nối GPU";
      els.vramBarFill.style.transform = "scaleX(0)";
      els.vramProgress.setAttribute("aria-valuenow", "0");
    }

    if (telemetry && typeof telemetry.gpu_util_pct === "number") {
      els.runtimeUtil.textContent = `${Math.round(telemetry.gpu_util_pct)}%`;
    } else {
      els.runtimeUtil.textContent = "N/A";
    }

    if (telemetry && typeof telemetry.temp_c === "number") {
      els.runtimeTemp.textContent = `${Math.round(telemetry.temp_c)}°C`;
    } else {
      els.runtimeTemp.textContent = "N/A";
    }
  }

  function updateHealthUi(health) {
    state.health = health;
    if (health && health.default_model) {
      state.defaultModel = health.default_model;
    }
    if (HARNESS()) {
      HARNESS().syncFromHealth(health);
    }
    if (health.ok) {
      els.runtimeState.textContent = "Đang hoạt động";
      els.runtimeStateWrap.className = "hud-status";
      els.runtimeDot.className = "live-dot";
      els.errorBanner.hidden = true;
    } else {
      els.runtimeState.textContent = "Chưa nối Ollama";
      els.runtimeStateWrap.className = "hud-status is-err";
      els.runtimeDot.className = "live-dot is-err";
      const rawErr = String(health.error || "");
      els.errorBannerDetail.textContent =
        /WinError|Connection refused|URLError|urlopen/i.test(rawErr)
          ? "Máy chủ GPU chưa phản hồi cổng Ollama. Vui lòng thử lại sau vài giây."
          : rawErr || "Không gọi được cổng Ollama trên máy chủ GPU.";
      els.errorBanner.hidden = false;
    }

    updateTelemetryHud(health.gpu_telemetry, health.gpu_label, health.running_models);

    const models = Array.isArray(health.models) ? health.models : [];
    state.models = models;
    const dsLocked = Boolean(health.engine_status && health.engine_status.deepseek_locked);
    state.deepseekLocked = dsLocked;
    if (els.modelPickerWrap) {
      els.modelPickerWrap.hidden = dsLocked;
    }
    if (!models.length) {
      els.modelSelect.innerHTML = `<option value="">Chưa có mô hình khả dụng</option>`;
      els.modelSelect.disabled = dsLocked;
      updateShareFields();
      return;
    }

    const preferred = models.find((m) => m.name === state.defaultModel);
    if (dsLocked) {
      state.selectedModel = preferred ? preferred.name : (state.defaultModel || models[0].name);
    } else if (!state.selectedModel || !models.some((m) => m.name === state.selectedModel)) {
      state.selectedModel = preferred ? preferred.name : models[0].name;
    }

    els.modelSelect.innerHTML = models
      .map((m) => {
        const sizeGb = m.size ? ` (${(m.size / (1024 * 1024 * 1024)).toFixed(1)} GB)` : "";
        return `<option value="${MD.escapeHtml(m.name)}">${MD.escapeHtml(m.name + sizeGb)}</option>`;
      })
      .join("");
    els.modelSelect.value = state.selectedModel;
    els.modelSelect.disabled = dsLocked || Boolean(state.abortController);
    updateShareFields();
  }

  async function refreshHealth() {
    try {
      const res = await fetch("/api/health");
      if (res.status === 401) {
        showAuthOverlay(true);
        return;
      }
      if (!res.ok) return;
      const data = await res.json();
      updateHealthUi(data);
    } catch {
      updateHealthUi({
        ok: false,
        gpu_label: "NVIDIA A100 80 GB",
        models: [],
        running_models: [],
        gpu_telemetry: null,
        error: "Không gọi được API máy chủ.",
      });
    }
  }

  async function pollTelemetry() {
    if (!state.telemetrySupported || !els.authOverlay.hidden || document.hidden) return;
    try {
      const res = await fetch("/api/telemetry");
      if (res.status === 404) {
        state.telemetrySupported = false;
        return;
      }
      if (res.status === 401) {
        showAuthOverlay(true);
        return;
      }
      if (!res.ok) return;
      const data = await res.json();
      if (data && data.gpu_telemetry) {
        updateTelemetryHud(
          data.gpu_telemetry,
          state.health?.gpu_label,
          state.health?.running_models
        );
      }
    } catch {
      // silent transient telemetry error
    }
  }

  /* Auth Lock Screen */
  function showAuthOverlay(locked, animateUnlock = false) {
    if (locked) {
      closeDrawers(true);
      closeCommandPalette();
      if (DOT()) {
        DOT().clearPlan();
        DOT().clearApproval();
      }
      els.authOverlay.classList.remove("is-unlocking");
      els.authOverlay.hidden = false;
      els.appShell.hidden = true;
      syncLidarDensityMode();
      els.authKeyInput.focus();
      return;
    }

    if (animateUnlock && !els.authOverlay.hidden) {
      els.authOverlay.classList.add("is-unlocking");
      els.appShell.hidden = false;
      if (window.LuuVanLidar && typeof window.LuuVanLidar.setDensityMode === "function") {
        const nextMode = els.workspace && els.workspace.classList.contains("is-empty") && !state.studioOpen
          ? "hero"
          : "ambient";
        window.LuuVanLidar.setDensityMode(nextMode);
      }
      setTimeout(() => {
        els.authOverlay.hidden = true;
        els.authOverlay.classList.remove("is-unlocking");
        syncLidarDensityMode();
        els.promptInput.focus();
      }, 220);
    } else {
      els.authOverlay.hidden = true;
      els.appShell.hidden = false;
      syncLidarDensityMode();
    }
  }

  /* Images & Composer */
  function autoResizePrompt() {
    els.promptInput.style.height = "auto";
    els.promptInput.style.height = `${Math.min(els.promptInput.scrollHeight, 200)}px`;
  }

  function renderImagePreviews() {
    if (!state.pendingImages.length) {
      els.imagePreviewList.hidden = true;
      els.imagePreviewList.innerHTML = "";
      return;
    }
    els.imagePreviewList.hidden = false;
    els.imagePreviewList.innerHTML = state.pendingImages
      .map(
        (img, idx) =>
          `<div class="image-chip">` +
            `<img src="${MD.escapeHtml(img.dataUrl)}" alt="Ảnh đính kèm ${idx + 1}">` +
            `<button type="button" class="btn-remove-img" data-idx="${idx}" aria-label="Bỏ ảnh ${idx + 1}">` +
              `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>` +
            `</button>` +
          `</div>`
      )
      .join("");
  }

  function renderWorkspaceAttachments() {
    if (!els.workspaceAttachList) return;
    if (!state.pendingWorkspaceFiles.length) {
      els.workspaceAttachList.hidden = true;
      els.workspaceAttachList.innerHTML = "";
      return;
    }
    const fmt = MD.formatBytes ? MD.formatBytes : (n) => `${n || 0} B`;
    els.workspaceAttachList.hidden = false;
    els.workspaceAttachList.innerHTML = state.pendingWorkspaceFiles
      .map(
        (f, idx) =>
          `<div class="ws-file-chip">` +
            `<span class="ws-file-path" title="${MD.escapeHtml(f.path)}">${MD.escapeHtml(f.path)}</span>` +
            `<span class="ws-file-num">${MD.escapeHtml(fmt(f.size))}</span>` +
            `<button type="button" class="btn-remove-img" data-ws-idx="${idx}" aria-label="Bỏ tệp ${MD.escapeHtml(f.path)}">` +
              `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>` +
            `</button>` +
          `</div>`
      )
      .join("");
  }

  async function addImageFiles(files) {
    const all = Array.from(files || []);
    if (!all.length) return;
    const imgFiles = all.filter((f) => f.type.startsWith("image/"));
    const wsFiles = all.filter((f) => !f.type.startsWith("image/"));

    let addedImgs = 0;
    for (const file of imgFiles) {
      if (state.pendingImages.length >= 4) {
        toast("Chỉ đính kèm tối đa 4 ảnh mỗi lượt gửi", "info");
        break;
      }
      const dataUrl = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result || ""));
        reader.onerror = reject;
        reader.readAsDataURL(file);
      });
      const b64 = dataUrl.includes(",") ? dataUrl.split(",", 2)[1] : dataUrl;
      state.pendingImages.push({ dataUrl, b64 });
      addedImgs += 1;
    }
    if (addedImgs > 0) {
      renderImagePreviews();
      toast(`Đã đính kèm ${addedImgs} hình ảnh`, "ok");
    }

    if (wsFiles.length && IDE() && typeof IDE().uploadWorkspaceFile === "function") {
      let addedDocs = 0;
      for (const file of wsFiles) {
        const uploaded = await IDE().uploadWorkspaceFile(file);
        if (uploaded && uploaded.path) {
          if (!state.pendingWorkspaceFiles.some((x) => x.path === uploaded.path)) {
            state.pendingWorkspaceFiles.push({
              path: uploaded.path,
              name: file.name,
              size: uploaded.size || file.size,
            });
          }
          addedDocs += 1;
        }
      }
      if (addedDocs > 0) {
        renderWorkspaceAttachments();
        toast(`Đã tải ${addedDocs} tệp lên Workspace`, "ok");
      }
    }
  }

  function setStreamingUi(isStreaming) {
    els.btnSend.hidden = isStreaming;
    els.btnSend.disabled = isStreaming;
    els.btnStop.hidden = !isStreaming;
    els.modelSelect.disabled = Boolean(state.deepseekLocked) || isStreaming;
    if (MOTION) {
      MOTION.setAuroraMode(isStreaming ? "streaming" : "idle");
    }
  }

  /* Agentic Streaming Chat Execution */
  async function sendMessage(promptText, imagesToSend) {
    if (state.abortController) return;
    if (!state.selectedModel) {
      els.errorBanner.hidden = false;
      els.errorBannerDetail.textContent = "Chưa có mô hình khả dụng trên máy chủ.";
      toast("Chưa kết nối tới mô hình trên máy chủ", "err");
      return;
    }

    const wasEmptyStage = els.workspace.classList.contains("is-empty");
    let chat = getActiveChat();
    if (!chat) {
      chat = {
        id: generateUuid(),
        title: promptText.slice(0, 52) || "Cuộc trò chuyện mới",
        model: state.selectedModel,
        system_prompt: els.systemPrompt.value,
        settings: currentOptions(),
        messages: [],
        created_at: Date.now() / 1000,
        updated_at: Date.now() / 1000,
      };
      state.chats.unshift(chat);
      state.activeChatId = chat.id;
    } else if (!chat.messages.length) {
      chat.title = promptText.slice(0, 52) || chat.title;
    }

    const userMsg = {
      role: "user",
      content: promptText,
      ...(imagesToSend.length ? { images: imagesToSend.map((im) => im.b64) } : {}),
    };
    const assistantMsg = {
      role: "assistant",
      content: "",
      thinking: "",
      tools: [],
      files: [],
      skills: [],
      harnessMatched: [],
      harnessPhases: [],
      harnessLesson: null,
      streaming: true,
      thinkSeconds: 0,
    };

    chat.messages.push(userMsg, assistantMsg);
    state.autoScroll = true;
    renderChatList();
    renderMessages(chat, wasEmptyStage);
    renderContextHud();

    const apiMessages = [];
    const sysPrompt = els.systemPrompt.value.trim();
    if (sysPrompt) {
      apiMessages.push({ role: "system", content: sysPrompt });
    }
    for (let idx = 0; idx < chat.messages.length - 1; idx += 1) {
      const m = chat.messages[idx];
      apiMessages.push({
        role: m.role,
        content: m.content || "",
        ...(Array.isArray(m.images) && m.images.length ? { images: m.images } : {}),
      });
    }

    const opts = currentOptions();
    const bodyPayload = {
      model: state.selectedModel,
      session_id: chat.id,
      messages: apiMessages,
      think: opts.think,
      workspace_id: IDE() ? IDE().getWorkspaceId() : "default",
      autonomy_mode: DOT() ? DOT().getAutonomyMode() : "auto",
      effort_mode: HARNESS() && HARNESS().getEffortMode ? HARNESS().getEffortMode() : "balanced",
      agent_mode: HARNESS() && HARNESS().getAgentMode ? HARNESS().getAgentMode() : "single",
      tools_enabled: getEnabledToolsArray(),
      options: {
        temperature: opts.temperature,
        top_p: opts.top_p,
        num_ctx: opts.num_ctx,
        num_predict: opts.num_predict,
      },
    };

    if (DOT()) {
      DOT().clearPlan();
      DOT().clearApproval();
    }
    state.abortController = new AbortController();
    setStreamingUi(true);
    const thinkStartMs = performance.now();
    let streamAbortedOrErrored = false;

    try {
      const resp = await fetch("/api/chat/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(bodyPayload),
        signal: state.abortController.signal,
      });

      if (resp.status === 401) {
        streamAbortedOrErrored = true;
        showAuthOverlay(true);
        return;
      }

      if (!resp.ok || !resp.body) {
        streamAbortedOrErrored = true;
        let errTxt = `HTTP ${resp.status}`;
        try {
          const j = await resp.json();
          if (j.error) errTxt = j.error;
        } catch {
          // ignore
        }
        assistantMsg.content = `Lỗi gọi mô hình: ${errTxt}`;
        assistantMsg.streaming = false;
        renderMessages(chat);
        persistChat(chat);
        toast(`Lỗi gọi mô hình (${errTxt})`, "err");
        return;
      }

      const reader = resp.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buffer = "";
      let renderScheduled = false;

      const scheduleRender = () => {
        if (renderScheduled) return;
        renderScheduled = true;
        requestAnimationFrame(() => {
          renderScheduled = false;
          renderMessages(chat);
        });
      };

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const events = buffer.split("\n\n");
        buffer = events.pop() || "";

        for (const ev of events) {
          const lines = ev.split("\n").filter((l) => l.startsWith("data: "));
          for (const line of lines) {
            const rawJson = line.slice(6).trim();
            if (!rawJson) continue;
            let chunk;
            try {
              chunk = JSON.parse(rawJson);
            } catch {
              continue;
            }

            if (chunk.type === "tool_start") {
              assistantMsg.tools.push({
                call_id: chunk.call_id || generateUuid(),
                tool: chunk.tool || "tool",
                args: chunk.args || {},
                status: "running",
                ok: true,
                sources: [],
                output: "",
              });
              if (MOTION) MOTION.setAuroraMode("tool");
              scheduleRender();
              continue;
            }

            if (chunk.type === "tool_result") {
              let entry = assistantMsg.tools.find(
                (t) => chunk.call_id && t.call_id === chunk.call_id
              );
              if (!entry) {
                entry = [...assistantMsg.tools]
                  .reverse()
                  .find((t) => t.tool === chunk.tool && t.status === "running");
              }
              if (!entry) {
                entry = {
                  call_id: chunk.call_id || generateUuid(),
                  tool: chunk.tool || "tool",
                  args: {},
                };
                assistantMsg.tools.push(entry);
              }
              entry.status = "done";
              entry.ok = Boolean(chunk.ok);
              entry.duration_ms = typeof chunk.duration_ms === "number" ? chunk.duration_ms : null;
              entry.summary = chunk.summary || "";
              entry.sources = Array.isArray(chunk.sources) ? chunk.sources : [];
              entry.hooks = Array.isArray(chunk.hook_events) ? chunk.hook_events : [];
              entry.output = chunk.output || "";

              const stillRunning = assistantMsg.tools.some((t) => t.status === "running");
              if (MOTION) MOTION.setAuroraMode(stillRunning ? "tool" : "streaming");
              scheduleRender();
              continue;
            }

            if ((chunk.type === "tool_notice" || chunk.type === "notice") && chunk.message) {
              toast(chunk.message, "info");
              continue;
            }

            if (chunk.type === "workspace_update") {
              if (IDE()) IDE().handleWorkspaceEvent(chunk);
              continue;
            }

            if (chunk.type === "file_attachment") {
              if (!Array.isArray(assistantMsg.files)) assistantMsg.files = [];
              assistantMsg.files.push({
                workspace_id: chunk.workspace_id || "",
                path: chunk.path || "",
                name: chunk.name || chunk.path || "tep",
                size: Number(chunk.size || 0),
                mime: chunk.mime || "",
                caption: chunk.caption || "",
                download_url: chunk.download_url || "",
              });
              scheduleRender();
              continue;
            }

            if (chunk.type === "browser_frame" && chunk.state) {
              if (BROWSER()) BROWSER().applyState(chunk.state);
              continue;
            }

            if (chunk.type === "plan_update") {
              if (DOT()) DOT().applyPlanEvent(chunk);
              continue;
            }

            if (chunk.type === "plan_clear") {
              if (DOT()) DOT().clearPlan();
              continue;
            }

            if (chunk.type === "approval_required") {
              if (DOT()) DOT().showApproval(chunk);
              toast(`Chờ xác nhận công cụ "${chunk.tool}"`, "info");
              continue;
            }

            if (chunk.type === "skills_activated") {
              const incomingSkills = Array.isArray(chunk.skills) ? chunk.skills : [];
              assistantMsg.skills = incomingSkills;
              if (chunk.slash_command) assistantMsg.slashCommand = chunk.slash_command;
              scheduleRender();
              continue;
            }

            if (chunk.type === "context_update") {
              state.contextMeta = {
                est_tokens: Number(chunk.est_tokens || 0),
                max_ctx: Number(chunk.max_ctx || state.prefs.num_ctx || 65536),
                usage_pct: Number(chunk.usage_pct || 0),
                compacted: Boolean(chunk.compacted),
                compacted_turns: Number(chunk.compacted_turns || 0),
                pinned_count: Number(chunk.pinned_count || 0),
                ledger: chunk.ledger || state.sessionLedger,
              };
              if (chunk.ledger) state.sessionLedger = chunk.ledger;
              renderSessionMemoryUi();
              if (chunk.compacted) {
                toast("Ngữ cảnh đã được tự động nén không mất dữ liệu", "info");
              }
              continue;
            }

            if (chunk.type === "session_pinned") {
              if (chunk.state) {
                state.sessionLedger = chunk.state;
                renderSessionMemoryUi();
              } else {
                refreshSessionContext(chat.id);
              }
              toast("Đã ghim thông tin mới vào bộ nhớ phiên", "info");
              continue;
            }

            if (chunk.type === "harness_context") {
              assistantMsg.harnessMatched = Array.isArray(chunk.lessons) ? chunk.lessons : [];
              scheduleRender();
              continue;
            }

            if (chunk.type === "harness_phase") {
              if (!Array.isArray(assistantMsg.harnessPhases)) assistantMsg.harnessPhases = [];
              const idxPhase = assistantMsg.harnessPhases.findIndex((p) => p.phase === chunk.phase);
              const nextPhase = {
                phase: chunk.phase || "",
                title: chunk.title || chunk.phase || "",
                detail: chunk.detail || "",
                status: chunk.status || "running",
              };
              if (idxPhase >= 0) assistantMsg.harnessPhases[idxPhase] = nextPhase;
              else assistantMsg.harnessPhases.push(nextPhase);
              scheduleRender();
              continue;
            }

            if (chunk.type === "harness_lesson") {
              assistantMsg.harnessLesson = chunk.lesson || null;
              if (HARNESS()) HARNESS().refreshHarnessState();
              toast("Harness² vừa rút & lưu bài học mới", "ok");
              scheduleRender();
              continue;
            }

            if (chunk.type === "agent_team_start") {
              assistantMsg.agentTeam = {
                mode: chunk.mode || "multi_2",
                domain: chunk.domain || "general",
                parallel: Boolean(chunk.parallel),
                agents: Array.isArray(chunk.agents) ? chunk.agents : [],
                synthTitle: "",
              };
              if (MOTION) MOTION.setAuroraMode("tool");
              scheduleRender();
              continue;
            }

            if (chunk.type === "agent_update") {
              if (!assistantMsg.agentTeam) {
                assistantMsg.agentTeam = { mode: "multi_2", agents: [], synthTitle: "" };
              }
              const list = assistantMsg.agentTeam.agents || [];
              const existing = list.find((a) => a.id === chunk.agent_id);
              if (existing) {
                existing.status = chunk.status || existing.status;
                if (chunk.summary) existing.summary = chunk.summary;
                if (typeof chunk.duration_ms === "number") existing.duration_ms = chunk.duration_ms;
                if (chunk.role) existing.role = chunk.role;
              } else {
                list.push({
                  id: chunk.agent_id || "",
                  role: chunk.role || chunk.agent_id || "Agent",
                  status: chunk.status || "running",
                  summary: chunk.summary || "",
                  duration_ms: chunk.duration_ms || 0,
                });
              }
              scheduleRender();
              continue;
            }

            if (chunk.type === "agent_synthesis_start") {
              if (assistantMsg.agentTeam) {
                assistantMsg.agentTeam.synthTitle = chunk.title || "Tổng hợp kết quả đa Agent";
              }
              if (MOTION) MOTION.setAuroraMode("streaming");
              scheduleRender();
              continue;
            }

            if (chunk.error) {
              assistantMsg.content += `\n\nLỗi từ Ollama: ${chunk.error}`;
              scheduleRender();
              continue;
            }

            const msgChunk = chunk.message || {};
            if (msgChunk.thinking) {
              assistantMsg.thinking += msgChunk.thinking;
              assistantMsg.thinkSeconds = (performance.now() - thinkStartMs) / 1000;
            }
            if (msgChunk.content) {
              assistantMsg.content += msgChunk.content;
            }
            if (chunk.done) {
              const evalCount = Number(chunk.eval_count || 0);
              const evalSec = Number(chunk.eval_duration || 0) / 1e9;
              assistantMsg.stats = {
                evalCount: evalCount > 0 ? evalCount : 0,
                tokPerSec: evalCount > 0 && evalSec > 0 ? evalCount / evalSec : 0,
                toolRounds: Number(chunk.tool_rounds || 0),
              };
            }
            scheduleRender();
          }
        }
      }
    } catch (err) {
      streamAbortedOrErrored = true;
      if (err && err.name === "AbortError") {
        if (!assistantMsg.content && !assistantMsg.thinking) {
          assistantMsg.content = "(Đã dừng phản hồi theo yêu cầu)";
        }
        toast("Đã dừng luồng phản hồi", "info");
      } else {
        assistantMsg.content = `Lỗi kết nối stream: ${String(err)}`;
        toast("Kết nối luồng phản hồi bị gián đoạn", "err");
      }
    } finally {
      assistantMsg.streaming = false;
      for (const t of assistantMsg.tools) {
        if (t.status === "running") {
          t.status = "done";
          t.ok = false;
          t.summary = "Đã dừng giữa chừng";
        }
      }
      if (Array.isArray(assistantMsg.harnessPhases)) {
        for (const p of assistantMsg.harnessPhases) {
          if (p && p.status === "running") {
            p.status = streamAbortedOrErrored ? "stopped" : "done";
          }
        }
      }
      if (assistantMsg.agentTeam && Array.isArray(assistantMsg.agentTeam.agents)) {
        for (const ag of assistantMsg.agentTeam.agents) {
          if (ag && (ag.status === "running" || ag.status === "pending")) {
            ag.status = streamAbortedOrErrored ? "error" : "done";
          }
        }
        assistantMsg.agentTeam.completed = true;
      }
      if (DOT()) {
        DOT().clearPlan();
        DOT().clearApproval();
      }
      state.abortController = null;
      setStreamingUi(false);
      renderMessages(chat);
      persistChat(chat);
      refreshHealth();
    }
  }

  function startNewChat() {
    if (state.abortController) return;
    if (DOT()) {
      DOT().clearPlan();
      DOT().clearApproval();
    }
    state.activeChatId = null;
    state.confirmDeleteId = null;
    state.openAccordionKeys.clear();
    closeSlashMenu();
    renderAll(null, false);
    closeMobileSidebar();
    els.promptInput.focus();
  }

  function exportChatsJson() {
    const blob = new Blob([JSON.stringify(state.chats, null, 2)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "luuvan-ai-chats.json";
    a.click();
    URL.revokeObjectURL(url);
    toast("Đã xuất lịch sử trò chuyện ra tệp JSON", "ok");
  }

  /* Instant Command Palette (Ctrl+K / Cmd+K) */
  function buildCommandCatalog() {
    const items = [
      {
        id: "new-chat",
        label: "Cuộc trò chuyện mới",
        state: "",
        keywords: "new chat moi tao hoi thoai",
        run: () => startNewChat(),
      },
      {
        id: "open-studio-ide",
        label: "Mở Studio IDE & Chạy mã nguồn",
        state: state.studioOpen ? "Đang mở" : "Ctrl \\",
        keywords: "ide code studio editor sandbox",
        run: () => openStudio("ide"),
      },
      {
        id: "open-studio-canvas",
        label: "Mở Canvas Preview trực tiếp",
        state: "Sandbox",
        keywords: "canvas preview html live app",
        run: () => openStudio("canvas"),
      },
      {
        id: "open-studio-browser",
        label: "Mở Browser Live Automation (Chromium)",
        state: "Chromium",
        keywords: "browser auto trinh duyet muse spark",
        run: () => openStudio("browser"),
      },
      {
        id: "open-studio-dot",
        label: "Mở Cowork & Roloc Dot (Memory + Tác vụ nền)",
        state: "24/7",
        keywords: "cowork dot memory nhiem vu nen",
        run: () => openStudio("dot"),
      },
      {
        id: "toggle-web",
        label: "Bật hoặc tắt Tìm kiếm Web (Web Search)",
        state: state.prefs.webSearch ? "Đang bật" : "Đang tắt",
        keywords: "web search internet tim kiem nguon",
        run: () => {
          state.prefs.webSearch = !state.prefs.webSearch;
          savePrefs();
          syncToolControlsUi();
          toast(state.prefs.webSearch ? "Đã bật Tìm kiếm Web" : "Đã tắt Tìm kiếm Web", "info");
        },
      },
      {
        id: "toggle-python",
        label: "Bật hoặc tắt Chạy mã Python Sandbox",
        state: state.prefs.python ? "Đang bật" : "Đang tắt",
        keywords: "python code sandbox tinh toan",
        run: () => {
          state.prefs.python = !state.prefs.python;
          savePrefs();
          syncToolControlsUi();
          toast(state.prefs.python ? "Đã bật Python Sandbox" : "Đã tắt Python Sandbox", "info");
        },
      },
      {
        id: "toggle-think",
        label: "Bật hoặc tắt Suy luận sâu (Thinking)",
        state: state.prefs.think ? "Đang bật" : "Đang tắt",
        keywords: "think suy luan sau reasoning",
        run: () => {
          state.prefs.think = !state.prefs.think;
          savePrefs();
          syncToolControlsUi();
          toast(state.prefs.think ? "Đã bật Suy luận sâu" : "Đã tắt Suy luận sâu", "info");
        },
      },
      {
        id: "toggle-theme",
        label: document.documentElement.getAttribute("data-theme") === "light"
          ? "Chuyển sang giao diện Tối (Vantage Obsidian)"
          : "Chuyển sang giao diện Sáng (Daylight Survey)",
        state: document.documentElement.getAttribute("data-theme") === "light" ? "Sáng" : "Tối",
        keywords: "theme dark light sang toi giao dien vantage survey obsidian",
        run: () => {
          const isLight = document.documentElement.getAttribute("data-theme") === "light";
          applyTheme(isLight ? "dark" : "light");
          toast(isLight ? "Đã chuyển sang giao diện tối Vantage" : "Đã chuyển sang giao diện sáng Survey", "info");
        },
      },
      {
        id: "open-skills",
        label: "Mở Kho Kỹ năng & Lõi Harness² (Skills)",
        state: `${state.skills.length || 28} Skills`,
        keywords: "skills ky nang github slash memory compact harness experience",
        run: () => openDrawer("skills"),
      },
      {
        id: "switch-engine-qwen",
        label: "Chuyển Engine GPU -> Qwen 4 35B (100% GPU)",
        state: "55.8 tok/s",
        keywords: "engine qwen 4 chuyen doi model gpu",
        run: () => { if (HARNESS()) HARNESS().requestSwitch("ollama"); },
      },
      {
        id: "switch-engine-deepseek",
        label: "Chuyển Engine GPU -> DeepSeek-V4.1-Flash 748B",
        state: "Hybrid 7.5 tok/s",
        keywords: "engine deepseek v4.1 flash 748b chuyen doi model gpu",
        run: () => { if (HARNESS()) HARNESS().requestSwitch("deepseek"); },
      },
      {
        id: "insert-harness-slash",
        label: "Kích hoạt lệnh /harness (Propose–Probe–Compose)",
        state: "Harness²",
        keywords: "harness de quy tu toi uu propose probe compose",
        run: () => {
          els.promptInput.value = "/harness ";
          autoResizePrompt();
          els.promptInput.focus();
        },
      },
      {
        id: "run-reflect-slash",
        label: "Rút kinh nghiệm phiên vào Experience Library (/reflect)",
        state: "Reflect",
        keywords: "reflect rut kinh nghiem harness experience",
        run: () => sendMessage("/reflect", []),
      },
      {
        id: "compact-session",
        label: "Nén ngữ cảnh cuộc trò chuyện (/compact)",
        state: "Lossless",
        keywords: "compact nen ngu canh context ledger memory",
        run: () => compactActiveSession(),
      },
      {
        id: "open-api",
        label: "Mở bảng API & Chia sẻ OpenAI",
        state: "Drawer",
        keywords: "api share chia se curl openai sdk",
        run: () => openDrawer("api"),
      },
      {
        id: "open-settings",
        label: "Mở Tham số mô hình (64K Context, Temperature)",
        state: `${Math.round(state.prefs.num_ctx / 1024)}K ctx`,
        keywords: "settings tham so context temperature top-p",
        run: () => openDrawer("settings"),
      },
      {
        id: "export-json",
        label: "Xuất toàn bộ lịch sử hội thoại (JSON)",
        state: `${state.chats.length} mục`,
        keywords: "export xuat json backup sao luu",
        run: () => exportChatsJson(),
      },
      {
        id: "logout",
        label: "Khóa phiên đăng nhập Roloc AI",
        state: "Bảo mật",
        keywords: "lock logout khoa dang xuat",
        run: async () => {
          await fetch("/api/auth/logout", { method: "POST" });
          showAuthOverlay(true);
          toast("Đã khóa phiên làm việc", "info");
        },
      },
    ];

    for (const chat of state.chats.slice(0, 6)) {
      items.push({
        id: `chat-${chat.id}`,
        label: `Mở hội thoại: ${chat.title || "Cuộc trò chuyện mới"}`,
        state: "Lịch sử",
        keywords: `chat hoi thoai ${chat.title || ""}`,
        run: () => {
          if (state.abortController) return;
          state.activeChatId = chat.id;
          applySettingsFromChat(chat);
          renderAll(chat, false);
          closeMobileSidebar();
        },
      });
    }
    return items;
  }

  function renderCommandList() {
    const q = normalizeSearchText(els.cmdInput.value.trim());
    const catalog = buildCommandCatalog();
    state.cmdItems = q
      ? catalog.filter(
          (item) =>
            normalizeSearchText(item.label).includes(q) ||
            normalizeSearchText(item.keywords).includes(q)
        )
      : catalog;

    if (state.cmdSelectedIdx >= state.cmdItems.length) {
      state.cmdSelectedIdx = 0;
    }

    if (!state.cmdItems.length) {
      els.cmdList.innerHTML = `<p class="chat-empty-note">Không có lệnh nào phù hợp.</p>`;
      return;
    }

    els.cmdList.innerHTML = state.cmdItems
      .map(
        (item, idx) =>
          `<button type="button" role="option" aria-selected="${idx === state.cmdSelectedIdx ? "true" : "false"}" class="cmd-item${
            idx === state.cmdSelectedIdx ? " is-selected" : ""
          }" data-cmd-idx="${idx}">` +
            `<span class="cmd-item-main"><span class="cmd-item-label">${MD.escapeHtml(item.label)}</span></span>` +
            (item.state ? `<span class="cmd-item-state">${MD.escapeHtml(item.state)}</span>` : "") +
          `</button>`
      )
      .join("");
  }

  function openCommandPalette() {
    if (!els.authOverlay.hidden) return;
    closeDrawers(true);
    state.cmdOpen = true;
    state.cmdSelectedIdx = 0;
    els.cmdInput.value = "";
    els.cmdPalette.hidden = false;
    renderCommandList();
    els.cmdInput.focus();
  }

  function closeCommandPalette() {
    if (!state.cmdOpen) return;
    state.cmdOpen = false;
    els.cmdPalette.hidden = true;
  }

  function executeCommandItem(idx) {
    const item = state.cmdItems[idx];
    if (!item) return;
    closeCommandPalette();
    item.run();
  }

  /* Lightbox */
  function openLightbox(src) {
    if (!src) return;
    els.lightboxSlot.innerHTML = "";
    const img = document.createElement("img");
    img.className = "lightbox-img";
    img.alt = "Ảnh đính kèm phóng to";
    img.src = src;
    els.lightboxSlot.appendChild(img);
    els.imageLightbox.hidden = false;
    els.btnCloseLightbox.focus();
  }

  function closeLightbox() {
    els.imageLightbox.hidden = true;
    els.lightboxSlot.innerHTML = "";
  }

  /* Event Wiring */
  function initEvents() {
    // Auth form & password reveal
    els.btnToggleKeyVis.addEventListener("click", () => {
      const showing = els.authKeyInput.type === "text";
      els.authKeyInput.type = showing ? "password" : "text";
    });

    els.authForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const key = els.authKeyInput.value.trim();
      if (!key) return;
      els.btnLogin.disabled = true;
      els.authError.hidden = true;
      try {
        const res = await fetch("/api/auth/login", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ key }),
        });
        const data = await res.json();
        if (!res.ok) {
          els.authError.textContent = data.error || "Mã truy cập chưa đúng.";
          els.authError.hidden = false;
          if (MOTION) MOTION.triggerShake(els.authCard);
          els.authKeyInput.select();
          return;
        }
        els.authKeyInput.value = "";
        showAuthOverlay(false, true);
        toast("Đã mở khóa Roloc AI", "ok");
        await refreshHealth();
        refreshSkills();
        refreshSessionContext();
        if (HARNESS()) HARNESS().refreshHarnessState();
        if (IDE()) IDE().bootData();
        if (DOT()) DOT().refreshAll();
      } catch {
        els.authError.textContent = "Không kết nối được tới máy chủ.";
        els.authError.hidden = false;
        if (MOTION) MOTION.triggerShake(els.authCard);
      } finally {
        els.btnLogin.disabled = false;
      }
    });

    els.btnLogout.addEventListener("click", async () => {
      try {
        await fetch("/api/auth/logout", { method: "POST" });
      } catch {
        // ignore network error on lock
      }
      showAuthOverlay(true);
      toast("Đã khóa phiên đăng nhập", "info");
    });

    // Shell navigation
    els.btnToggleSidebar.addEventListener("click", toggleSidebar);
    els.sidebarScrim.addEventListener("click", closeMobileSidebar);
    els.btnNewChat.addEventListener("click", startNewChat);
    els.btnRetryHealth.addEventListener("click", refreshHealth);
    els.btnExportChats.addEventListener("click", exportChatsJson);

    els.searchChats.addEventListener("input", () => {
      state.searchQuery = els.searchChats.value;
      renderChatList();
    });

    // Drawers & Theme
    els.btnCommandPalette.addEventListener("click", openCommandPalette);
    if (els.btnToggleSkills) {
      els.btnToggleSkills.addEventListener("click", () => openDrawer("skills"));
    }
    els.btnToggleApi.addEventListener("click", () => openDrawer("api"));
    els.btnToggleSettings.addEventListener("click", () => openDrawer("settings"));
    els.drawerScrim.addEventListener("click", () => closeDrawers(false));
    document.querySelectorAll("[data-close-drawer]").forEach((btn) => {
      btn.addEventListener("click", () => closeDrawers(false));
    });

    if (els.btnCtxMeter) {
      els.btnCtxMeter.addEventListener("click", compactActiveSession);
    }
    if (els.btnCompactNow) {
      els.btnCompactNow.addEventListener("click", compactActiveSession);
    }
    if (els.skillsSearchInput) {
      els.skillsSearchInput.addEventListener("input", () => {
        state.skillsSearch = els.skillsSearchInput.value;
        renderSkillsDrawer();
      });
    }
    if (els.sessionPinForm) {
      els.sessionPinForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const text = els.sessionPinInput ? els.sessionPinInput.value.trim() : "";
        const cat = els.sessionPinCategory ? els.sessionPinCategory.value : "constraint";
        if (!text) return;
        const ok = await pinSessionFact(text, cat);
        if (ok && els.sessionPinInput) els.sessionPinInput.value = "";
      });
    }
    if (els.sessionPinnedList) {
      els.sessionPinnedList.addEventListener("click", (e) => {
        const btn = e.target.closest("[data-unpin-idx]");
        if (!btn) return;
        unpinSessionFact(Number(btn.dataset.unpinIdx));
      });
    }
    if (els.skillImportForm) {
      els.skillImportForm.addEventListener("submit", (e) => {
        e.preventDefault();
        const url = els.skillGithubUrl ? els.skillGithubUrl.value.trim() : "";
        if (url) importGithubSkill(url);
      });
    }
    if (els.skillsListBody) {
      els.skillsListBody.addEventListener("click", (e) => {
        const modeBtn = e.target.closest("[data-skill-mode]");
        if (modeBtn) {
          setSkillMode(modeBtn.dataset.skillSlug, modeBtn.dataset.skillMode);
          return;
        }
        const delBtn = e.target.closest("[data-delete-skill]");
        if (delBtn) {
          deleteCustomSkill(delBtn.dataset.deleteSkill);
        }
      });
    }
    if (els.slashMenu) {
      els.slashMenu.addEventListener("mousedown", (e) => {
        const item = e.target.closest("[data-slash-cmd]");
        if (!item) return;
        e.preventDefault();
        const found = state.slashFiltered.find((c) => c.command === item.dataset.slashCmd);
        if (found) selectSlashCommand(found);
      });
    }

    els.btnToggleTheme.addEventListener("click", () => {
      const isLight = document.documentElement.getAttribute("data-theme") === "light";
      applyTheme(isLight ? "dark" : "light");
    });

    if (els.lidarControls) {
      els.lidarControls.addEventListener("click", (e) => {
        const btn = e.target.closest("[data-lidar-model]");
        if (!btn) return;
        const modelKey = btn.dataset.lidarModel || "auto";
        const lidar = window.LuuVanLidar;
        if (lidar && typeof lidar.setModel === "function") {
          const next = lidar.setModel(modelKey);
          syncLidarUi(next);
        }
      });
    }

    // Tools popover toggle & outside click
    els.btnToolsPopover?.addEventListener("click", (e) => {
      e.stopPropagation();
      if (!state.toolsPopoverOpen && HARNESS() && HARNESS().closeEffortPopover) {
        HARNESS().closeEffortPopover();
      }
      setToolsPopoverOpen(!state.toolsPopoverOpen);
    });
    els.toolsPopover?.addEventListener("click", (e) => {
      const row = e.target.closest(".tool-popover-row");
      if (row && !e.target.closest("button")) {
        const innerBtn = row.querySelector("button.tool-chip");
        if (innerBtn) innerBtn.click();
      }
    });
    document.addEventListener("click", (e) => {
      if (
        state.toolsPopoverOpen &&
        !e.target.closest("#toolsPopover") &&
        !e.target.closest("#btnToolsPopover")
      ) {
        setToolsPopoverOpen(false);
      }
    });

    // API drawer actions
    els.apiDrawer.addEventListener("click", async (e) => {
      const copyBtn = e.target.closest(".btn-copy-field");
      if (copyBtn) {
        const input = document.getElementById(copyBtn.dataset.target);
        if (input && (await copyToClipboard(input.value, "Đã sao chép đường dẫn"))) {
          copyBtn.textContent = "Đã chép";
          setTimeout(() => {
            copyBtn.textContent = "Sao chép";
          }, 1400);
        }
        return;
      }

      const tabBtn = e.target.closest("[data-snippet-tab]");
      if (tabBtn) {
        state.activeSnippetTab = tabBtn.dataset.snippetTab || "openai";
        els.apiDrawer.querySelectorAll("[data-snippet-tab]").forEach((btn) => {
          const act = btn.dataset.snippetTab === state.activeSnippetTab;
          btn.classList.toggle("is-active", act);
          btn.setAttribute("aria-selected", String(act));
        });
        updateShareFields();
        return;
      }

      const revokeBtn = e.target.closest("[data-revoke-key]");
      if (revokeBtn) {
        revokeApiKeyById(revokeBtn.dataset.revokeKey);
      }
    });

    els.btnRefreshApiKeys?.addEventListener("click", refreshApiKeys);
    els.apiKeyCreateForm?.addEventListener("submit", createApiKeySubmit);
    els.btnCopyCreatedKey?.addEventListener("click", async () => {
      if (els.apiKeyCreatedValue && (await copyToClipboard(els.apiKeyCreatedValue.value, "Đã sao chép khóa phụ"))) {
        els.btnCopyCreatedKey.textContent = "Đã chép";
        setTimeout(() => {
          els.btnCopyCreatedKey.textContent = "Sao chép";
        }, 1400);
      }
    });

    els.btnCopySnippet.addEventListener("click", async () => {
      if (await copyToClipboard(els.shareApiSnippet.textContent || "", "Đã sao chép đoạn mã gọi API")) {
        els.btnCopySnippet.textContent = "Đã chép";
        setTimeout(() => {
          els.btnCopySnippet.textContent = "Sao chép mã";
        }, 1400);
      }
    });

    // Settings drawer controls
    els.ctxSlider.addEventListener("input", () => {
      state.prefs.num_ctx = Number(els.ctxSlider.value);
      syncToolControlsUi();
      savePrefs();
    });
    els.tempSlider.addEventListener("input", () => {
      state.prefs.temperature = Number(els.tempSlider.value);
      syncToolControlsUi();
      savePrefs();
    });
    els.topPSlider.addEventListener("input", () => {
      state.prefs.top_p = Number(els.topPSlider.value);
      syncToolControlsUi();
      savePrefs();
    });
    els.maxTokensSelect.addEventListener("change", () => {
      state.prefs.num_predict = Number(els.maxTokensSelect.value);
      savePrefs();
    });
    els.drawerWebToggle.addEventListener("change", () => {
      state.prefs.webSearch = els.drawerWebToggle.checked;
      syncToolControlsUi();
      savePrefs();
    });
    els.drawerThinkToggle.addEventListener("change", () => {
      state.prefs.think = els.drawerThinkToggle.checked;
      syncEffortWithThinkToggle();
      syncToolControlsUi();
      savePrefs();
    });
    els.drawerPythonToggle.addEventListener("change", () => {
      state.prefs.python = els.drawerPythonToggle.checked;
      syncToolControlsUi();
      savePrefs();
    });
    els.btnResetSettings.addEventListener("click", () => {
      state.prefs = { ...DEFAULT_PREFS };
      els.systemPrompt.value = "";
      if (HARNESS() && HARNESS().setEffortMode) {
        HARNESS().setEffortMode("balanced", { silentSync: true });
      }
      syncToolControlsUi();
      savePrefs();
      toast("Đã khôi phục cấu hình mặc định", "ok");
    });

    // Composer inline tool toggles
    els.btnToolWeb.addEventListener("click", () => {
      state.prefs.webSearch = !state.prefs.webSearch;
      syncToolControlsUi();
      savePrefs();
    });
    els.btnToolThink.addEventListener("click", () => {
      state.prefs.think = !state.prefs.think;
      syncEffortWithThinkToggle();
      syncToolControlsUi();
      savePrefs();
    });
    els.btnToolPython.addEventListener("click", () => {
      state.prefs.python = !state.prefs.python;
      syncToolControlsUi();
      savePrefs();
    });
    els.btnToolIde?.addEventListener("click", () => {
      state.prefs.ide = !state.prefs.ide;
      syncToolControlsUi();
      savePrefs();
    });
    els.btnToolOffice?.addEventListener("click", () => {
      state.prefs.office = !(state.prefs.office !== false);
      syncToolControlsUi();
      savePrefs();
    });
    els.btnToolBrowser?.addEventListener("click", () => {
      state.prefs.browser = !state.prefs.browser;
      syncToolControlsUi();
      savePrefs();
    });
    els.btnToolCowork?.addEventListener("click", () => {
      state.prefs.cowork = !state.prefs.cowork;
      syncToolControlsUi();
      savePrefs();
    });

    // Studio Split-Screen UI events & draggable gutter
    els.btnToggleStudio?.addEventListener("click", () => {
      if (state.studioOpen) closeStudio();
      else openStudio(state.studioTab);
    });
    els.btnCloseStudio?.addEventListener("click", closeStudio);
    for (const tabBtn of els.studioTabs) {
      tabBtn.addEventListener("click", () => switchStudioTab(tabBtn.dataset.studioTab));
    }
    if (els.studioResizer && els.workspaceSplit) {
      let dragging = false;
      els.studioResizer.addEventListener("pointerdown", (e) => {
        dragging = true;
        els.studioResizer.setPointerCapture(e.pointerId);
      });
      els.studioResizer.addEventListener("pointermove", (e) => {
        if (!dragging) return;
        const rect = els.workspaceSplit.getBoundingClientRect();
        if (rect.width < 600) return;
        const pct = Math.max(30, Math.min(70, ((e.clientX - rect.left) / rect.width) * 100));
        els.workspaceSplit.style.setProperty("--studio-split-left", `${pct.toFixed(1)}%`);
      });
      const stopDrag = () => { dragging = false; };
      els.studioResizer.addEventListener("pointerup", stopDrag);
      els.studioResizer.addEventListener("pointercancel", stopDrag);
    }

    els.modelSelect.addEventListener("change", () => {
      state.selectedModel = els.modelSelect.value;
      updateShareFields();
      const chat = getActiveChat();
      if (chat) persistChat(chat);
      const eng = HARNESS() ? HARNESS().getEngineStatus() : null;
      if (eng && eng.state !== "switching") {
        const pickedDeepSeek = String(state.selectedModel || "").toLowerCase().startsWith("deepseek-v4.1");
        if (pickedDeepSeek && eng.active_engine !== "deepseek") {
          HARNESS().requestSwitch("deepseek");
        } else if (!pickedDeepSeek && eng.active_engine === "deepseek") {
          HARNESS().requestSwitch("ollama");
        }
      }
    });

    // Chat history actions
    els.chatList.addEventListener("click", (e) => {
      const row = e.target.closest(".chat-item");
      if (!row) return;
      const id = row.dataset.id;

      if (e.target.closest(".btn-delete-chat")) {
        if (state.confirmDeleteId !== id) {
          state.confirmDeleteId = id;
          renderChatList();
          return;
        }
        state.confirmDeleteId = null;
        state.chats = state.chats.filter((c) => c.id !== id);
        if (state.activeChatId === id) {
          state.activeChatId = state.chats[0] ? state.chats[0].id : null;
          applySettingsFromChat(getActiveChat());
        }
        saveChatsLocal();
        renderAll(getActiveChat(), false);
        toast("Đã xóa cuộc trò chuyện", "info");
        return;
      }

      if (e.target.closest(".btn-rename-chat")) {
        const chat = state.chats.find((c) => c.id === id);
        if (!chat) return;
        const nextTitle = window.prompt("Nhập tên mới cho cuộc trò chuyện:", chat.title);
        if (nextTitle && nextTitle.trim()) {
          chat.title = nextTitle.trim().slice(0, 120);
          saveChatsLocal();
          renderChatList();
          if (state.activeChatId === id) {
            els.activeChatTitle.textContent = chat.title;
          }
        }
        return;
      }

      if (e.target.closest(".chat-item-select")) {
        if (state.abortController) return;
        state.activeChatId = id;
        state.confirmDeleteId = null;
        state.openAccordionKeys.clear();
        const chat = getActiveChat();
        applySettingsFromChat(chat);
        renderAll(chat, false);
        closeMobileSidebar();
      }
    });

    // Bento prompt starters
    els.bentoPrompts.addEventListener("click", (e) => {
      const card = e.target.closest(".bento-card");
      if (!card || state.abortController) return;
      const toolHint = card.dataset.tools || "";
      if (toolHint === "web" && !state.prefs.webSearch) {
        state.prefs.webSearch = true;
        syncToolControlsUi();
        savePrefs();
      } else if (toolHint === "python" && !state.prefs.python) {
        state.prefs.python = true;
        syncToolControlsUi();
        savePrefs();
      } else if (toolHint === "ide" && !state.prefs.ide) {
        state.prefs.ide = true;
        syncToolControlsUi();
        savePrefs();
      } else if (toolHint === "browser" && !state.prefs.browser) {
        state.prefs.browser = true;
        syncToolControlsUi();
        savePrefs();
      }
      const prompt = card.dataset.prompt || "";
      if (prompt) sendMessage(prompt, []);
    });

    // Chat scroll & message interactive delegation
    els.chatScroll.addEventListener("scroll", () => {
      const dist =
        els.chatScroll.scrollHeight - els.chatScroll.scrollTop - els.chatScroll.clientHeight;
      state.autoScroll = dist < 56;
    });

    els.messageList.addEventListener("click", async (e) => {
      // Accordion toggle (Thinking & Python Execution Output)
      const accBtn = e.target.closest(".accordion-trigger");
      if (accBtn) {
        const block = accBtn.closest(".accordion-block");
        const key = block?.dataset.accKey;
        if (block && key) {
          const nextOpen = !block.classList.contains("is-open");
          block.classList.toggle("is-open", nextOpen);
          accBtn.setAttribute("aria-expanded", String(nextOpen));
          if (nextOpen) {
            state.openAccordionKeys.add(key);
            state.openAccordionKeys.delete(`closed:${key}`);
          } else {
            state.openAccordionKeys.delete(key);
            state.openAccordionKeys.add(`closed:${key}`);
          }
        }
        return;
      }

      // Open & run code block directly in Studio IDE / Canvas (zero copy-paste)
      const runIdeBtn = e.target.closest(".btn-run-ide");
      if (runIdeBtn && IDE()) {
        const codeEl = runIdeBtn.closest(".code-block")?.querySelector("pre code");
        if (codeEl) {
          IDE().openCodeFromChat(codeEl.textContent || "", runIdeBtn.dataset.lang || "text");
        }
        return;
      }

      // Copy code block
      const copyCodeBtn = e.target.closest(".btn-copy-code");
      if (copyCodeBtn) {
        const codeEl = copyCodeBtn.closest(".code-block")?.querySelector("pre code");
        if (codeEl && (await copyToClipboard(codeEl.textContent || "", "Đã sao chép đoạn mã"))) {
          copyCodeBtn.textContent = "Đã chép";
          setTimeout(() => {
            copyCodeBtn.textContent = "Sao chép";
          }, 1400);
        }
        return;
      }

      // Copy full message
      const copyMsgBtn = e.target.closest(".btn-copy-msg");
      if (copyMsgBtn) {
        const chat = getActiveChat();
        const msg = chat?.messages?.[Number(copyMsgBtn.dataset.idx)];
        if (msg && (await copyToClipboard(msg.content || "", "Đã sao chép phản hồi"))) {
          copyMsgBtn.textContent = "Đã chép";
          setTimeout(() => {
            copyMsgBtn.textContent = "Sao chép";
          }, 1400);
        }
        return;
      }

      // Regenerate last turn
      if (e.target.closest(".btn-regen") && !state.abortController) {
        const chat = getActiveChat();
        if (!chat || chat.messages.length < 2) return;
        const lastAssistant = chat.messages[chat.messages.length - 1];
        const lastUser = chat.messages[chat.messages.length - 2];
        if (lastAssistant.role === "assistant" && lastUser.role === "user") {
          chat.messages.pop();
          chat.messages.pop();
          const imgs = Array.isArray(lastUser.images)
            ? lastUser.images.map((b64) => ({ b64 }))
            : [];
          sendMessage(lastUser.content || "", imgs);
        }
        return;
      }

      // Thumbnail lightbox preview
      const thumb = e.target.closest(".msg-thumb");
      if (thumb) {
        openLightbox(thumb.src);
      }
    });

    // Image attachments: click, paste, drag-drop, preview remove & lightbox
    els.btnAttachImage.addEventListener("click", () => els.imageInput.click());

    els.imageInput.addEventListener("change", async () => {
      await addImageFiles(els.imageInput.files);
      els.imageInput.value = "";
    });

    els.imagePreviewList.addEventListener("click", (e) => {
      const rmBtn = e.target.closest(".btn-remove-img");
      if (rmBtn) {
        state.pendingImages.splice(Number(rmBtn.dataset.idx), 1);
        renderImagePreviews();
        return;
      }
      const img = e.target.closest("img");
      if (img) openLightbox(img.src);
    });

    els.workspaceAttachList?.addEventListener("click", (e) => {
      const rmBtn = e.target.closest("[data-ws-idx]");
      if (rmBtn) {
        state.pendingWorkspaceFiles.splice(Number(rmBtn.dataset.wsIdx), 1);
        renderWorkspaceAttachments();
      }
    });

    let dragDepth = 0;
    els.composerForm.addEventListener("dragenter", (e) => {
      if (!e.dataTransfer || !Array.from(e.dataTransfer.types || []).includes("Files")) return;
      e.preventDefault();
      dragDepth += 1;
      els.composerForm.classList.add("is-dragover");
      els.dropHint.hidden = false;
    });
    els.composerForm.addEventListener("dragover", (e) => {
      if (!e.dataTransfer || !Array.from(e.dataTransfer.types || []).includes("Files")) return;
      e.preventDefault();
    });
    els.composerForm.addEventListener("dragleave", () => {
      dragDepth = Math.max(0, dragDepth - 1);
      if (dragDepth === 0) {
        els.composerForm.classList.remove("is-dragover");
        els.dropHint.hidden = true;
      }
    });
    els.composerForm.addEventListener("drop", async (e) => {
      e.preventDefault();
      dragDepth = 0;
      els.composerForm.classList.remove("is-dragover");
      els.dropHint.hidden = true;
      if (e.dataTransfer?.files?.length) {
        await addImageFiles(e.dataTransfer.files);
      }
    });

    els.promptInput.addEventListener("paste", async (e) => {
      const items = e.clipboardData?.items;
      if (!items) return;
      const imgFiles = [];
      for (const item of items) {
        if (item.type.startsWith("image/")) {
          const f = item.getAsFile();
          if (f) imgFiles.push(f);
        }
      }
      if (imgFiles.length) {
        e.preventDefault();
        await addImageFiles(imgFiles);
      }
    });

    els.promptInput.addEventListener("input", () => {
      autoResizePrompt();
      updateSlashAutocomplete();
    });
    els.promptInput.addEventListener("keydown", (e) => {
      if (state.slashMenuOpen && state.slashFiltered.length) {
        if (e.key === "ArrowDown") {
          e.preventDefault();
          state.slashSelectedIdx = (state.slashSelectedIdx + 1) % state.slashFiltered.length;
          renderSlashMenu();
          return;
        }
        if (e.key === "ArrowUp") {
          e.preventDefault();
          state.slashSelectedIdx =
            (state.slashSelectedIdx - 1 + state.slashFiltered.length) % state.slashFiltered.length;
          renderSlashMenu();
          return;
        }
        if (e.key === "Tab") {
          e.preventDefault();
          selectSlashCommand(state.slashFiltered[state.slashSelectedIdx]);
          return;
        }
        if (e.key === "Enter" && !e.shiftKey) {
          e.preventDefault();
          selectSlashCommand(state.slashFiltered[state.slashSelectedIdx]);
          return;
        }
        if (e.key === "Escape") {
          e.preventDefault();
          closeSlashMenu();
          return;
        }
      }
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        els.composerForm.requestSubmit();
      }
    });

    els.composerForm.addEventListener("submit", (e) => {
      e.preventDefault();
      if (state.abortController) return;
      closeSlashMenu();
      const rawText = els.promptInput.value.trim();
      const wsFiles = [...state.pendingWorkspaceFiles];
      if (!rawText && !state.pendingImages.length && !wsFiles.length) return;
      if (!state.pendingImages.length && !wsFiles.length && handleClientOnlySlash(rawText)) {
        els.promptInput.value = "";
        autoResizePrompt();
        return;
      }
      setToolsPopoverOpen(false);
      const imgs = [...state.pendingImages];
      els.promptInput.value = "";
      state.pendingImages = [];
      state.pendingWorkspaceFiles = [];
      autoResizePrompt();
      renderImagePreviews();
      renderWorkspaceAttachments();
      let finalPrompt = rawText;
      if (wsFiles.length) {
        const wsNote = `[Tệp đã tải lên Workspace: ${wsFiles.map((f) => f.path).join(", ")}]`;
        finalPrompt = rawText ? `${wsNote}\n\n${rawText}` : `${wsNote}\n\nHãy đọc và xử lý các tệp vừa tải lên trong Workspace.`;
      }
      sendMessage(finalPrompt || "Hãy mô tả chi tiết và phân tích hình ảnh này.", imgs);
    });

    els.btnStop.addEventListener("click", () => {
      if (state.abortController) {
        state.abortController.abort();
      }
    });

    // Command Palette events
    els.cmdPalette.addEventListener("click", (e) => {
      if (e.target === els.cmdPalette) {
        closeCommandPalette();
        return;
      }
      const btn = e.target.closest("[data-cmd-idx]");
      if (btn) executeCommandItem(Number(btn.dataset.cmdIdx));
    });
    els.cmdInput.addEventListener("input", () => {
      state.cmdSelectedIdx = 0;
      renderCommandList();
    });
    els.cmdInput.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        if (state.cmdItems.length) {
          state.cmdSelectedIdx = (state.cmdSelectedIdx + 1) % state.cmdItems.length;
          renderCommandList();
        }
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        if (state.cmdItems.length) {
          state.cmdSelectedIdx =
            (state.cmdSelectedIdx - 1 + state.cmdItems.length) % state.cmdItems.length;
          renderCommandList();
        }
      } else if (e.key === "Enter") {
        e.preventDefault();
        executeCommandItem(state.cmdSelectedIdx);
      } else if (e.key === "Escape") {
        e.preventDefault();
        closeCommandPalette();
      }
    });

    // Lightbox close
    els.btnCloseLightbox.addEventListener("click", closeLightbox);
    els.imageLightbox.addEventListener("click", (e) => {
      if (e.target === els.imageLightbox) closeLightbox();
    });

    // Global Keyboard Shortcuts (Ctrl+K / Cmd+K, Ctrl+Shift+F & Escape)
    document.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === "\\") {
        e.preventDefault();
        if (state.studioOpen) closeStudio();
        else openStudio(state.studioTab);
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === "f") {
        e.preventDefault();
        openStudio("ide");
        if (IDE() && typeof IDE().toggleSearchPanel === "function") {
          IDE().toggleSearchPanel(true);
        }
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        if (state.cmdOpen) closeCommandPalette();
        else openCommandPalette();
        return;
      }
      if (e.key === "Escape") {
        if (state.slashMenuOpen) {
          closeSlashMenu();
        } else if (state.toolsPopoverOpen) {
          setToolsPopoverOpen(false);
        } else if (!els.imageLightbox.hidden) {
          closeLightbox();
        } else if (state.cmdOpen) {
          closeCommandPalette();
        } else if (state.activeDrawer) {
          closeDrawers(false);
        } else if (state.sidebarOpen || els.appShell.classList.contains("is-sidebar-open")) {
          closeMobileSidebar();
        }
      }
    });
  }

  async function boot() {
    loadPrefs();
    initSidebarState();
    const urlParams = new URLSearchParams(window.location.search);
    const themeOverride = urlParams.get("theme");
    applyTheme(themeOverride || localStorage.getItem(STORAGE_THEME_KEY) || "dark");
    syncToolControlsUi();
    updateSkillsCountBadges();

    if (MOTION && typeof MOTION.init === "function") {
      MOTION.init();
    }
    if (window.LuuVanLidar) {
      if (typeof window.LuuVanLidar.onModelChange === "function") {
        window.LuuVanLidar.onModelChange(syncLidarUi);
      }
      if (typeof window.LuuVanLidar.getState === "function") {
        syncLidarUi(window.LuuVanLidar.getState());
      }
    }
    syncLidarDensityMode();
    if (IDE()) {
      IDE().init({
        openStudio,
        switchTab: switchStudioTab,
        toast,
        askAiToFix: (fixPrompt) => {
          if (!state.prefs.ide) {
            state.prefs.ide = true;
            syncToolControlsUi();
            savePrefs();
          }
          sendMessage(fixPrompt, []);
        },
      });
    }
    if (BROWSER()) {
      BROWSER().init({ openStudio, toast });
    }
    if (DOT()) {
      DOT().init({ openStudio, toast });
    }
    if (HARNESS()) {
      HARNESS().init({
        toast,
        onHealthRefresh: refreshHealth,
        onModelSelected: (modelId) => {
          if (!modelId) return;
          if (state.models.some((m) => m.name === modelId)) {
            state.selectedModel = modelId;
            els.modelSelect.value = modelId;
            updateShareFields();
          }
        },
        onEffortModeChange: (_mode, meta) => {
          if (meta && typeof meta.think === "boolean") {
            state.prefs.think = meta.think;
            syncToolControlsUi();
            savePrefs();
          }
        },
        onCloseOtherPopovers: () => {
          if (state.toolsPopoverOpen) setToolsPopoverOpen(false);
        },
        getReflectPayload: () => {
          const c = getActiveChat();
          return {
            session_id: c ? c.id : "default",
            model: state.selectedModel || state.defaultModel,
            messages: c
              ? (c.messages || []).slice(-10).map((m) => ({
                  role: m.role,
                  content: m.content || "",
                }))
              : [],
          };
        },
      });
      if (HARNESS().getEffortMeta) {
        const bootEffortMeta = HARNESS().getEffortMeta();
        state.prefs.think = Boolean(bootEffortMeta.think);
        syncToolControlsUi();
      }
    }
    initEvents();
    loadChatsLocal();
    updateShareFields();

    if (urlParams.get("preview") === "lock") {
      showAuthOverlay(true);
      return;
    }

    try {
      const res = await fetch("/api/auth/me");
      if (res.ok) {
        const me = await res.json();
        if (me.default_model) state.defaultModel = me.default_model;
        if (me.gpu_label) {
          updateTelemetryHud(null, me.gpu_label, []);
        }
        if (me.authenticated) {
          showAuthOverlay(false);
          await refreshHealth();
          refreshSkills();
          refreshSessionContext();
          if (HARNESS()) HARNESS().refreshHarnessState();
          if (IDE()) IDE().bootData();
          if (DOT()) DOT().refreshAll();
        } else {
          showAuthOverlay(true);
        }
      } else {
        showAuthOverlay(false);
        refreshSkills();
        refreshSessionContext();
        if (IDE()) IDE().bootData();
        if (DOT()) DOT().refreshAll();
      }
    } catch {
      showAuthOverlay(false);
    }

    setInterval(() => {
      if (els.authOverlay.hidden && !document.hidden) refreshHealth();
    }, 15000);

    setInterval(() => {
      pollTelemetry();
    }, 6500);
  }

  boot();
})();
