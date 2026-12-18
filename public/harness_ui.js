(() => {
  "use strict";

  const EFFORT_MODES = {
    fast: {
      id: "fast",
      label: "Nhanh",
      agentMode: "single",
      think: false,
      svg: '<path d="M13 2 4 14h7l-1 8 9-12h-7z"/>',
    },
    balanced: {
      id: "balanced",
      label: "Vừa",
      agentMode: "single",
      think: false,
      svg: '<path d="M12 14l4-4"/><path d="M3.34 19a10 10 0 1 1 17.32 0"/>',
    },
    deep: {
      id: "deep",
      label: "Đợi chút",
      agentMode: "single",
      think: true,
      svg: '<circle cx="12" cy="6" r="2.5"/><circle cx="6" cy="17" r="2.5"/><circle cx="18" cy="17" r="2.5"/><path d="M10.8 8.2 7.2 14.8M13.2 8.2l3.6 6.6M8.5 17h7"/>',
    },
    thorough: {
      id: "thorough",
      label: "Hơi lâu á",
      agentMode: "multi_2",
      think: true,
      svg: '<circle cx="9" cy="8" r="3"/><path d="M3 19c0-2.8 2.7-4.5 6-4.5s6 1.7 6 4.5"/><circle cx="17" cy="9" r="2.2"/><path d="M17.5 14.7c2 .4 3.5 1.7 3.5 3.8"/>',
    },
    max: {
      id: "max",
      label: "Ngủ 1 giấc đi",
      agentMode: "multi_3",
      think: true,
      svg: '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9z"/><path d="M19 3v4M21 5h-4"/>',
    },
  };

  const hooks = {
    toast: null,
    onHealthRefresh: null,
    onModelSelected: null,
    onEffortModeChange: null,
    onCloseOtherPopovers: null,
    getReflectPayload: null,
  };

  const localState = {
    engineStatus: null,
    harnessState: null,
    pollTimer: null,
    reflecting: false,
    effortMode: "balanced",
    agentMode: "single",
    effortPopoverOpen: false,
  };

  const els = {
    switchGroup: null,
    btnQwen: null,
    btnDeepSeek: null,
    banner: null,
    bannerPhase: null,
    bannerPct: null,
    bannerBarFill: null,
    hooksToggle: null,
    retrievalToggle: null,
    statSyntax: null,
    statLoop: null,
    statLessons: null,
    statRuns: null,
    btnReflectNow: null,
    lessonsList: null,
    btnEffortMode: null,
    effortModeLabel: null,
    effortTriggerIcon: null,
    effortPopover: null,
  };

  function esc(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function showToast(msg, kind = "info") {
    if (typeof hooks.toast === "function") {
      hooks.toast(msg, kind);
    }
  }

  function bindDom() {
    els.switchGroup = document.getElementById("engineSwitchGroup");
    els.btnQwen = document.getElementById("btnEngineQwen");
    els.btnDeepSeek = document.getElementById("btnEngineDeepSeek");
    els.banner = document.getElementById("engineSwitchBanner");
    els.bannerPhase = document.getElementById("engineSwitchPhase");
    els.bannerPct = document.getElementById("engineSwitchPct");
    els.bannerBarFill = document.getElementById("engineSwitchBarFill");

    els.hooksToggle = document.getElementById("harnessHooksToggle");
    els.retrievalToggle = document.getElementById("harnessRetrievalToggle");
    els.statSyntax = document.getElementById("harnessStatSyntax");
    els.statLoop = document.getElementById("harnessStatLoop");
    els.statLessons = document.getElementById("harnessStatLessons");
    els.statRuns = document.getElementById("harnessStatRuns");
    els.btnReflectNow = document.getElementById("btnHarnessReflectNow");
    els.lessonsList = document.getElementById("harnessLessonsList");
    els.btnEffortMode = document.getElementById("btnEffortMode");
    els.effortModeLabel = document.getElementById("effortModeLabel");
    els.effortTriggerIcon = document.getElementById("effortTriggerIcon");
    els.effortPopover = document.getElementById("effortPopover");
    try {
      const savedEffort = localStorage.getItem("luuvan_effort_mode");
      if (savedEffort && Object.prototype.hasOwnProperty.call(EFFORT_MODES, savedEffort)) {
        localState.effortMode = savedEffort;
      } else {
        const legacyAgent = localStorage.getItem("luuvan_agent_mode");
        if (legacyAgent === "multi_2") localState.effortMode = "thorough";
        else if (legacyAgent === "multi_3") localState.effortMode = "max";
      }
    } catch {
      // ignore storage errors
    }
    localState.agentMode = EFFORT_MODES[localState.effortMode].agentMode;
    syncEffortUi();
  }

  function syncEffortUi() {
    const meta = EFFORT_MODES[localState.effortMode] || EFFORT_MODES.balanced;
    if (els.btnEffortMode) {
      els.btnEffortMode.dataset.effort = meta.id;
    }
    if (els.effortModeLabel) {
      els.effortModeLabel.textContent = meta.label;
    }
    if (els.effortTriggerIcon) {
      els.effortTriggerIcon.innerHTML = meta.svg;
    }
    if (els.effortPopover) {
      const opts = els.effortPopover.querySelectorAll("[data-effort-mode]");
      opts.forEach((btn) => {
        const act = btn.dataset.effortMode === meta.id;
        btn.classList.toggle("is-active", act);
        btn.setAttribute("aria-checked", String(act));
      });
    }
  }

  function setEffortPopoverOpen(open) {
    localState.effortPopoverOpen = Boolean(open);
    if (localState.effortPopoverOpen && typeof hooks.onCloseOtherPopovers === "function") {
      hooks.onCloseOtherPopovers();
    }
    if (els.effortPopover) {
      els.effortPopover.hidden = !localState.effortPopoverOpen;
    }
    if (els.btnEffortMode) {
      els.btnEffortMode.setAttribute("aria-expanded", String(localState.effortPopoverOpen));
      els.btnEffortMode.classList.toggle("is-open", localState.effortPopoverOpen);
    }
  }

  function setEffortMode(mode, opts = {}) {
    const clean = Object.prototype.hasOwnProperty.call(EFFORT_MODES, mode) ? mode : "balanced";
    const meta = EFFORT_MODES[clean];
    localState.effortMode = clean;
    localState.agentMode = meta.agentMode;
    try {
      localStorage.setItem("luuvan_effort_mode", clean);
      localStorage.setItem("luuvan_agent_mode", meta.agentMode);
    } catch {
      // ignore storage errors
    }
    syncEffortUi();
    if (!opts.silentSync && typeof hooks.onEffortModeChange === "function") {
      hooks.onEffortModeChange(clean, meta);
    }
  }

  function getEffortMode() {
    return localState.effortMode || "balanced";
  }

  function getEffortMeta() {
    return { ...(EFFORT_MODES[getEffortMode()] || EFFORT_MODES.balanced) };
  }

  function setAgentMode(mode) {
    const targetEffort = mode === "multi_2" ? "thorough" : mode === "multi_3" ? "max" : "balanced";
    setEffortMode(targetEffort);
  }

  function getAgentMode() {
    return localState.agentMode || "single";
  }

  function renderEngineUi(st) {
    if (!st || typeof st !== "object") return;
    localState.engineStatus = st;
    const active = st.active_engine || "ollama";
    const switching = st.state === "switching";
    const dsAvail = Boolean(st.deepseek_available);
    const locked = Boolean(st.deepseek_locked);

    if (els.switchGroup) {
      els.switchGroup.hidden = false;
    }
    if (els.btnQwen) {
      els.btnQwen.hidden = locked;
      const qActive = !locked && active === "ollama" && !switching;
      els.btnQwen.classList.toggle("is-active", qActive);
      els.btnQwen.setAttribute("aria-pressed", String(qActive));
      els.btnQwen.disabled = locked || switching;
    }
    if (els.btnDeepSeek) {
      const dActive = locked || (active === "deepseek" && !switching);
      els.btnDeepSeek.classList.toggle("is-active", dActive);
      els.btnDeepSeek.setAttribute("aria-pressed", String(dActive));
      els.btnDeepSeek.disabled = locked || switching || !dsAvail;
      els.btnDeepSeek.title = locked
        ? "Khóa cố định DeepSeek-V4.1-Flash trên GPU để giữ nóng VRAM"
        : dsAvail
          ? "Chuyển GPU sang DeepSeek-V4.1-Flash 748B Uncensored (~2-3 phút nạp)"
          : "Chưa phát hiện trọng số DeepSeek-V4.1 trên /mnt/local-scratch";
    }

    if (els.banner) {
      els.banner.hidden = !switching;
      if (switching) {
        const pct = Math.max(4, Math.min(100, Number(st.progress_pct || 10)));
        if (els.bannerPhase) {
          els.bannerPhase.textContent = st.phase || "Đang hoán đổi VRAM trên Colab A100…";
        }
        if (els.bannerPct) {
          els.bannerPct.textContent = `${Math.round(pct)}%`;
        }
        if (els.bannerBarFill) {
          els.bannerBarFill.style.transform = `scaleX(${(pct / 100).toFixed(3)})`;
        }
      }
    }

    if (switching && !localState.pollTimer) {
      startPolling();
    } else if (!switching && localState.pollTimer) {
      stopPolling();
    }
  }

  function stopPolling() {
    if (localState.pollTimer) {
      clearInterval(localState.pollTimer);
      localState.pollTimer = null;
    }
  }

  function startPolling() {
    if (localState.pollTimer) return;
    localState.pollTimer = setInterval(async () => {
      try {
        const res = await fetch("/api/engine/status");
        if (!res.ok) return;
        const data = await res.json();
        renderEngineUi(data);
        if (data.state !== "switching") {
          stopPolling();
          if (data.state === "error" && data.error) {
            showToast(`Chuyển engine gặp lỗi: ${data.error}`, "err");
          } else {
            const label = data.active_engine === "deepseek" ? "DeepSeek-V4.1-Flash 748B" : "Qwen 4 35B (100% GPU)";
            showToast(`Đã kích hoạt ${label}`, "ok");
          }
          if (typeof hooks.onHealthRefresh === "function") {
            await hooks.onHealthRefresh();
          }
          if (data.state === "ready" && data.model_id && typeof hooks.onModelSelected === "function") {
            hooks.onModelSelected(data.model_id);
          }
        }
      } catch {
        // transient network poll error
      }
    }, 2500);
  }

  async function requestSwitch(targetEngine) {
    const target = targetEngine === "deepseek" ? "deepseek" : "ollama";
    const cur = localState.engineStatus;
    if (cur && cur.deepseek_locked && target !== "deepseek") {
      showToast("Hệ thống đang khóa cố định ở DeepSeek V4.1 để giữ nóng VRAM.", "info");
      return;
    }
    if (cur && cur.state === "switching") {
      showToast("Hệ thống đang chuyển engine, vui lòng đợi hoàn tất.", "info");
      return;
    }
    if (cur && cur.active_engine === target && cur.state === "ready") {
      if (target === "deepseek" && cur.deepseek_healthy) {
        showToast("DeepSeek-V4.1-Flash đang chạy sẵn trên GPU.", "info");
        if (typeof hooks.onModelSelected === "function") hooks.onModelSelected(cur.deepseek_model_id);
        return;
      }
      if (target === "ollama" && !cur.deepseek_healthy) {
        showToast("Qwen 4 35B đang chạy sẵn trên 100% GPU.", "info");
        if (typeof hooks.onModelSelected === "function") hooks.onModelSelected(cur.qwen_model_id);
        return;
      }
    }

    try {
      const res = await fetch("/api/engine/switch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ engine: target }),
      });
      const data = await res.json();
      if (data.engine_status) {
        renderEngineUi(data.engine_status);
      }
      if (!res.ok) {
        showToast(data.error || "Không thể chuyển đổi engine.", "err");
        return;
      }
      if (data.already_ready && data.engine_status) {
        const label = target === "deepseek" ? "DeepSeek-V4.1-Flash 748B" : "Qwen 4 35B";
        showToast(`Đã chuyển sang ${label}`, "ok");
        if (typeof hooks.onHealthRefresh === "function") await hooks.onHealthRefresh();
        if (typeof hooks.onModelSelected === "function" && data.engine_status.model_id) {
          hooks.onModelSelected(data.engine_status.model_id);
        }
        return;
      }
      const eta = target === "deepseek" ? "~2-3 phút để nạp 208 GiB trọng số" : "~20 giây";
      showToast(`Đang chuyển engine (${eta})…`, "info");
      startPolling();
    } catch {
      showToast("Mất kết nối khi gửi yêu cầu chuyển engine.", "err");
    }
  }

  function renderHarnessDrawer(st) {
    if (!st || typeof st !== "object") return;
    localState.harnessState = st;
    const cfg = st.config || {};
    const stats = st.stats || {};
    const lessons = Array.isArray(st.lessons) ? st.lessons : [];

    if (els.hooksToggle) els.hooksToggle.checked = Boolean(cfg.hooks_enabled);
    if (els.retrievalToggle) els.retrievalToggle.checked = Boolean(cfg.experience_retrieval);
    if (els.statSyntax) els.statSyntax.textContent = String(Number(stats.syntax_catches || 0));
    if (els.statLoop) els.statLoop.textContent = String(Number(stats.loop_breaks || 0));
    if (els.statLessons) els.statLessons.textContent = String(Number(stats.lessons_applied || 0));
    if (els.statRuns) els.statRuns.textContent = String(Number(stats.harness_runs || 0));

    if (!els.lessonsList) return;
    if (!lessons.length) {
      els.lessonsList.innerHTML = `<p class="skills-meta-note">Chưa có bài học thực chiến nào. Chạy <code>/harness &lt;yêu cầu&gt;</code> hoặc bấm <code>/reflect</code> để tích lũy kinh nghiệm.</p>`;
      return;
    }

    els.lessonsList.innerHTML = lessons
      .map((item) => {
        const lid = esc(item.id || "");
        const dom = esc(item.domain || "general");
        const conf = esc(item.confidence || "medium");
        const hits = Number(item.hits || 0);
        return `<div class="harness-lesson-item" data-lesson-id="${lid}">` +
          `<div class="harness-lesson-head">` +
            `<span class="harness-lesson-meta">` +
              `<span class="harness-domain-chip">${dom}</span>` +
              `<span class="hud-muted num">${conf} · dùng ${hits} lần</span>` +
            `</span>` +
            `<button type="button" class="btn-mini" data-delete-lesson="${lid}">Xóa</button>` +
          `</div>` +
          `<div class="harness-lesson-cue"><strong>Khi gặp:</strong> ${esc(item.cue || "")}</div>` +
          `<div class="harness-lesson-op">${esc(item.lesson || "")}</div>` +
          `<div class="harness-lesson-ev">Bằng chứng: ${esc(item.evidence || "")}</div>` +
        `</div>`;
      })
      .join("");
  }

  async function refreshHarnessState() {
    try {
      const res = await fetch("/api/harness");
      if (!res.ok) return;
      const data = await res.json();
      if (data && data.ok) {
        renderHarnessDrawer(data);
      }
    } catch {
      // ignore transient drawer load error
    }
  }

  async function updateHarnessConfig(patch) {
    try {
      const res = await fetch("/api/harness/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(patch),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        renderHarnessDrawer(data);
        showToast("Đã cập nhật cấu hình Harness²", "ok");
      } else {
        showToast(data.error || "Không thể lưu cấu hình Harness²", "err");
      }
    } catch {
      showToast("Lỗi kết nối khi cập nhật Harness²", "err");
    }
  }

  async function triggerReflectNow() {
    if (localState.reflecting) return;
    const payload = typeof hooks.getReflectPayload === "function" ? hooks.getReflectPayload() : {};
    if (!payload.messages || !payload.messages.length) {
      showToast("Cuộc trò chuyện hiện tại chưa có dữ liệu để phản chiếu.", "info");
      return;
    }
    localState.reflecting = true;
    if (els.btnReflectNow) {
      els.btnReflectNow.disabled = true;
      els.btnReflectNow.textContent = "Đang phản chiếu…";
    }
    try {
      const res = await fetch("/api/harness/reflect", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) {
        showToast(data.error || "Không thể chạy phản chiếu Experience Library.", "err");
        return;
      }
      if (data.state) renderHarnessDrawer(data.state);
      if (data.saved && data.lesson) {
        showToast(`Đã lưu bài học Harness² (${data.lesson.domain})`, "ok");
      } else {
        showToast(data.reason || "NO_ENTRY: chưa có tương phản đủ mạnh để lưu bài học mới.", "info");
      }
    } catch {
      showToast("Lỗi kết nối khi phản chiếu kinh nghiệm.", "err");
    } finally {
      localState.reflecting = false;
      if (els.btnReflectNow) {
        els.btnReflectNow.disabled = false;
        els.btnReflectNow.textContent = "Rút kinh nghiệm (/reflect)";
      }
    }
  }

  async function deleteLessonById(lessonId) {
    if (!lessonId) return;
    try {
      const res = await fetch(`/api/harness/lessons/${encodeURIComponent(lessonId)}`, {
        method: "DELETE",
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        showToast("Đã xóa bài học khỏi Experience Library", "info");
        await refreshHarnessState();
      } else {
        showToast(data.error || "Không thể xóa bài học.", "err");
      }
    } catch {
      showToast("Lỗi mạng khi xóa bài học.", "err");
    }
  }

  function renderHookBadgesHtml(tools) {
    if (!Array.isArray(tools) || !tools.length) return "";
    const badges = [];
    for (const t of tools) {
      if (!t || !Array.isArray(t.hooks) || !t.hooks.length) continue;
      for (const h of t.hooks) {
        if (!h || !h.detail) continue;
        const cls = h.status === "warn" ? "is-warn" : h.status === "pass" ? "is-pass" : "is-info";
        const label =
          h.hook === "syntax_check"
            ? "Kiểm tra cú pháp"
            : h.hook === "loop_breaker"
            ? "Ngắt vòng lặp"
            : "Gọn ngữ cảnh";
        badges.push(
          `<div class="harness-hook-item ${cls}">` +
            `<span class="harness-hook-tag">${esc(label)}</span>` +
            `<span class="harness-hook-detail">${esc(h.detail)}</span>` +
          `</div>`
        );
      }
    }
    return badges.length ? `<div class="harness-hook-row" aria-label="Kiểm định PostToolUse">${badges.join("")}</div>` : "";
  }

  function renderMatchedLessonsHtml(lessons) {
    if (!Array.isArray(lessons) || !lessons.length) return "";
    const chips = lessons
      .map((l) => `<span class="harness-matched-chip" title="${esc(l.lesson || "")}">${esc(l.domain || "general")}: ${esc(String(l.cue || "").slice(0, 42))}</span>`)
      .join("");
    return `<div class="harness-matched-row" aria-label="Kinh nghiệm Harness² đã kích hoạt"><span class="harness-matched-k">Kinh nghiệm áp dụng</span>${chips}</div>`;
  }

  function renderHarnessPhasesHtml(phases) {
    if (!Array.isArray(phases) || !phases.length) return "";
    const rows = phases
      .map((p) => {
        const isDone = p.status === "done";
        const cls = isDone ? "is-done" : p.status === "stopped" ? "is-stopped" : "is-running";
        return `<div class="harness-phase-item ${cls}">` +
          `<span class="harness-phase-dot" aria-hidden="true"></span>` +
          `<span class="harness-phase-title">${esc(p.title || p.phase || "")}</span>` +
          (p.detail ? `<span class="harness-phase-detail">${esc(p.detail)}</span>` : "") +
        `</div>`;
      })
      .join("");
    return `<div class="harness-phase-strip" aria-label="Tiến trình Harness² đệ quy">${rows}</div>`;
  }

  function renderHarnessLessonHtml(lesson) {
    if (!lesson || typeof lesson !== "object") return "";
    return `<div class="harness-saved-note">` +
      `<div class="harness-saved-head">Đã lưu bài học mới vào Experience Library (${esc(lesson.domain || "general")})</div>` +
      `<div class="harness-saved-body"><strong>Khi gặp:</strong> ${esc(lesson.cue || "")} · <strong>Thao tác:</strong> ${esc(lesson.lesson || "")}</div>` +
    `</div>`;
  }

  function renderAgentTeamHtml(team) {
    if (!team || typeof team !== "object" || !Array.isArray(team.agents) || !team.agents.length) {
      return "";
    }
    const modeLabel = team.mode === "multi_2" ? "2 Agents Phối hợp" : "Hội đồng 3 Agents";
    const execHint = team.parallel ? "Chạy song song" : "Chạy tuần tự";
    const synthCls = team.completed ? "is-done" : "is-synth";
    const synthRow = team.synthTitle
      ? `<div class="agent-member-row ${synthCls}">` +
          `<span class="harness-phase-dot" aria-hidden="true"></span>` +
          `<span class="agent-member-role">${esc(team.synthTitle)}</span>` +
        `</div>`
      : "";

    const rows = team.agents
      .map((ag) => {
        const st = ag.status || "pending";
        const cls = st === "done" ? "is-done" : st === "error" ? "is-err" : st === "running" ? "is-running" : "";
        const durTxt = typeof ag.duration_ms === "number" && ag.duration_ms > 0 ? `${(ag.duration_ms / 1000).toFixed(1)}s` : "";
        return `<div class="agent-member-row ${cls}">` +
          `<span class="harness-phase-dot" aria-hidden="true"></span>` +
          `<span class="agent-member-role">${esc(ag.role || ag.id || "Agent")}</span>` +
          (durTxt ? `<span class="agent-member-dur num">${esc(durTxt)}</span>` : "") +
          (ag.summary ? `<span class="agent-member-sum">${esc(ag.summary)}</span>` : "") +
        `</div>`;
      })
      .join("");

    return `<div class="agent-team-panel" aria-label="Tiến trình phối hợp đa Agent">` +
      `<div class="agent-team-head"><span>${esc(modeLabel)}</span><span class="agent-team-meta">${esc(execHint)}</span></div>` +
      `${rows}${synthRow}` +
    `</div>`;
  }

  function wireDomEvents() {
    bindDom();
    els.btnQwen?.addEventListener("click", () => requestSwitch("ollama"));
    els.btnDeepSeek?.addEventListener("click", () => requestSwitch("deepseek"));
    els.btnEffortMode?.addEventListener("click", (e) => {
      e.stopPropagation();
      setEffortPopoverOpen(!localState.effortPopoverOpen);
    });
    els.effortPopover?.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-effort-mode]");
      if (btn) {
        setEffortMode(btn.dataset.effortMode);
        setEffortPopoverOpen(false);
      }
    });
    document.addEventListener("click", (e) => {
      if (
        localState.effortPopoverOpen &&
        !e.target.closest("#effortPopover") &&
        !e.target.closest("#btnEffortMode")
      ) {
        setEffortPopoverOpen(false);
      }
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && localState.effortPopoverOpen) {
        setEffortPopoverOpen(false);
      }
    });
    els.hooksToggle?.addEventListener("change", () => {
      updateHarnessConfig({ hooks_enabled: els.hooksToggle.checked });
    });
    els.retrievalToggle?.addEventListener("change", () => {
      updateHarnessConfig({ experience_retrieval: els.retrievalToggle.checked });
    });
    els.btnReflectNow?.addEventListener("click", triggerReflectNow);
    els.lessonsList?.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-delete-lesson]");
      if (btn) {
        deleteLessonById(btn.dataset.deleteLesson);
      }
    });
  }

  window.LuuVanHarness = {
    init: (opts = {}) => {
      hooks.toast = opts.toast || null;
      hooks.onHealthRefresh = opts.onHealthRefresh || null;
      hooks.onModelSelected = opts.onModelSelected || null;
      hooks.onEffortModeChange = opts.onEffortModeChange || null;
      hooks.onCloseOtherPopovers = opts.onCloseOtherPopovers || null;
      hooks.getReflectPayload = opts.getReflectPayload || null;
      wireDomEvents();
    },
    syncFromHealth: (health) => {
      if (health && health.engine_status) {
        renderEngineUi(health.engine_status);
      }
      if (health && health.harness_stats && localState.harnessState) {
        localState.harnessState.stats = health.harness_stats;
        renderHarnessDrawer(localState.harnessState);
      }
    },
    requestSwitch,
    refreshHarnessState,
    renderHookBadgesHtml,
    renderMatchedLessonsHtml,
    renderHarnessPhasesHtml,
    renderHarnessLessonHtml,
    renderAgentTeamHtml,
    getEffortMode,
    setEffortMode,
    getEffortMeta,
    closeEffortPopover: () => setEffortPopoverOpen(false),
    getAgentMode,
    setAgentMode,
    getEngineStatus: () => localState.engineStatus,
  };
})();
