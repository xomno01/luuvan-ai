(() => {
  "use strict";

  const MD = () => window.LuuVanMarkdown;
  let callbacks = { toast: () => {}, openStudio: () => {} };
  let autonomyMode = "auto";
  let pendingApprovalId = "";
  let taskPollTimer = null;
  let planDismissedByUser = false;
  const els = {};

  function bindDom() {
    const ids = [
      "coworkPlanDock", "coworkPlanGoal", "coworkPlanMeta", "coworkPlanSteps", "btnCloseCoworkPlan",
      "approvalDock", "approvalText", "btnApproveAction", "btnDenyAction",
      "btnAutonomyToggle", "dotCustomInstr", "btnSaveDotConfig",
      "memForm", "memKeyInput", "memValInput", "dotMemoryList",
      "dotTaskForm", "dotTaskTitle", "dotTaskPrompt", "dotTaskInterval", "dotTaskList",
    ];
    for (const id of ids) els[id] = document.getElementById(id);
  }

  function syncAutonomyUi() {
    if (!els.btnAutonomyToggle) return;
    const isSafe = autonomyMode === "safe";
    els.btnAutonomyToggle.classList.toggle("is-safe", isSafe);
    els.btnAutonomyToggle.textContent = isSafe ? "Hỏi duyệt" : "Auto";
    els.btnAutonomyToggle.setAttribute("aria-pressed", String(isSafe));
  }

  function applyPlanEvent(ev) {
    if (!ev || ev.clear === true) {
      clearPlan();
      return;
    }
    if (!els.coworkPlanDock || !els.coworkPlanSteps) return;
    const steps = Array.isArray(ev.steps) ? ev.steps : [];
    if (!steps.length) {
      clearPlan({ keepDismiss: true });
      return;
    }
    if (planDismissedByUser) return;
    const md = MD();
    const esc = md ? md.escapeHtml : (s) => String(s);
    const done = steps.filter((s) => s.status === "done").length;
    els.coworkPlanDock.hidden = false;
    if (els.coworkPlanGoal) els.coworkPlanGoal.textContent = ev.goal || "Kế hoạch Cowork";
    if (els.coworkPlanMeta) els.coworkPlanMeta.textContent = `${done}/${steps.length} bước`;
    els.coworkPlanSteps.innerHTML = steps
      .map((s) => {
        const mark = s.status === "done" ? "✓" : s.status === "in_progress" ? "●" : s.status === "failed" ? "✕" : "○";
        return `<span class="cowork-step is-${esc(s.status)}"><span>${mark}</span><span>${esc(s.title)}</span></span>`;
      })
      .join("");
  }

  function clearPlan(opts = {}) {
    if (els.coworkPlanDock) els.coworkPlanDock.hidden = true;
    if (els.coworkPlanSteps) els.coworkPlanSteps.innerHTML = "";
    if (els.coworkPlanMeta) els.coworkPlanMeta.textContent = "0/0 bước";
    if (els.coworkPlanGoal) els.coworkPlanGoal.textContent = "Kế hoạch Cowork";
    if (opts.dismissByUser) {
      planDismissedByUser = true;
    } else if (!opts.keepDismiss) {
      planDismissedByUser = false;
    }
  }

  function clearApproval() {
    pendingApprovalId = "";
    if (els.approvalDock) els.approvalDock.hidden = true;
  }

  function showApproval(ev) {
    if (!ev || !els.approvalDock) return;
    pendingApprovalId = ev.approval_id || "";
    const argsStr = JSON.stringify(ev.args || {}).slice(0, 140);
    if (els.approvalText) {
      els.approvalText.textContent = `Xác nhận chạy công cụ "${ev.tool}" (${argsStr})`;
    }
    els.approvalDock.hidden = false;
  }

  async function resolveApproval(approved) {
    if (!pendingApprovalId) return;
    const aid = pendingApprovalId;
    pendingApprovalId = "";
    if (els.approvalDock) els.approvalDock.hidden = true;
    try {
      await fetch(`/api/approvals/${encodeURIComponent(aid)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ approved }),
      });
    } catch {
      callbacks.toast("Không gửi được phản hồi duyệt lệnh", "err");
    }
  }

  async function loadMemories() {
    if (!els.dotMemoryList) return;
    try {
      const r = await fetch("/api/memory");
      if (!r.ok) return;
      const j = await r.json();
      const items = j.memories || [];
      const md = MD();
      const esc = md ? md.escapeHtml : (s) => String(s);
      els.dotMemoryList.innerHTML = items.length
        ? items
            .map(
              (m) =>
                `<div class="dot-card"><div class="dot-card-head"><span class="dot-card-title">${esc(m.key)}</span><button type="button" class="btn-mini" data-del-mem="${esc(m.id)}">Xóa</button></div><span class="dot-card-meta">${esc(m.content)}</span></div>`
            )
            .join("")
        : `<div class="dot-card-meta">Chưa có ghi nhớ nào. AI sẽ tự lưu sở thích hoặc bạn có thể thêm thủ công ở trên.</div>`;
    } catch {
      // ignore
    }
  }

  async function loadTasks() {
    if (!els.dotTaskList) return;
    try {
      const r = await fetch("/api/dot/tasks");
      if (!r.ok) return;
      const j = await r.json();
      const tasks = j.tasks || [];
      const md = MD();
      const esc = md ? md.escapeHtml : (s) => String(s);
      let anyBusy = false;
      els.dotTaskList.innerHTML = tasks.length
        ? tasks
            .map((t) => {
              if (t.status === "running" || t.status === "queued") anyBusy = true;
              const lastRun = Array.isArray(t.runs) && t.runs[0] ? t.runs[0] : null;
              const ivLabel = t.interval_min > 0 ? `Lặp mỗi ${t.interval_min} phút` : "Chạy 1 lần";
              return `<div class="dot-card">` +
                `<div class="dot-card-head">` +
                  `<span class="dot-card-title">${esc(t.title)}</span>` +
                  `<div class="dot-row-inline">` +
                    `<button type="button" class="btn-mini" data-run-task="${esc(t.id)}">Chạy ngay</button>` +
                    `<button type="button" class="btn-mini" data-del-task="${esc(t.id)}">Xóa</button>` +
                  `</div>` +
                `</div>` +
                `<span class="dot-card-meta">${esc(ivLabel)} / Trạng thái: ${esc(t.status)}${lastRun ? ` / ${lastRun.duration_sec}s` : ""}</span>` +
                (lastRun ? `<pre class="dot-run-out">${esc(lastRun.answer || lastRun.summary || "")}</pre>` : "") +
              `</div>`;
            })
            .join("")
        : `<div class="dot-card-meta">Chưa có tác vụ nền nào. Giao việc cho Dot để máy chủ A100 tự chạy cả khi bạn tắt máy.</div>`;

      if (anyBusy && !taskPollTimer) {
        taskPollTimer = setInterval(loadTasks, 6000);
      } else if (!anyBusy && taskPollTimer) {
        clearInterval(taskPollTimer);
        taskPollTimer = null;
      }
    } catch {
      // ignore
    }
  }

  async function refreshAll() {
    try {
      const r = await fetch("/api/dot/config");
      if (r.ok) {
        const j = await r.json();
        const cfg = j.config || {};
        if (cfg.autonomy_mode === "safe" || cfg.autonomy_mode === "auto") {
          autonomyMode = cfg.autonomy_mode;
          syncAutonomyUi();
        }
        if (els.dotCustomInstr) els.dotCustomInstr.value = cfg.custom_instructions || "";
      }
    } catch {
      // ignore
    }
    await Promise.all([loadMemories(), loadTasks()]);
  }

  function bindEvents() {
    els.btnAutonomyToggle?.addEventListener("click", async () => {
      autonomyMode = autonomyMode === "auto" ? "safe" : "auto";
      syncAutonomyUi();
      callbacks.toast(
        autonomyMode === "safe"
          ? "Đã bật chế độ Hỏi duyệt cho thao tác nhạy cảm"
          : "Đã chuyển sang chế độ Tự động toàn phần",
        "info"
      );
      try {
        await fetch("/api/dot/config", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ autonomy_mode: autonomyMode }),
        });
      } catch {
        // ignore
      }
    });

    els.btnCloseCoworkPlan?.addEventListener("click", () => clearPlan({ dismissByUser: true }));
    els.btnApproveAction?.addEventListener("click", () => resolveApproval(true));
    els.btnDenyAction?.addEventListener("click", () => resolveApproval(false));

    els.btnSaveDotConfig?.addEventListener("click", async () => {
      const r = await fetch("/api/dot/config", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ custom_instructions: els.dotCustomInstr?.value || "" }),
      });
      if (r.ok) callbacks.toast("Đã lưu chỉ dẫn Dot dài hạn", "ok");
    });

    els.memForm?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const k = els.memKeyInput?.value.trim();
      const v = els.memValInput?.value.trim();
      if (!k || !v) return;
      const r = await fetch("/api/memory", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ key: k, content: v, category: "preference" }),
      });
      if (r.ok) {
        els.memKeyInput.value = "";
        els.memValInput.value = "";
        await loadMemories();
        callbacks.toast("Đã lưu bộ nhớ mới cho Dot", "ok");
      }
    });

    els.dotMemoryList?.addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-del-mem]");
      if (!btn) return;
      await fetch(`/api/memory/${encodeURIComponent(btn.dataset.delMem)}`, { method: "DELETE" });
      await loadMemories();
    });

    els.dotTaskForm?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const title = els.dotTaskTitle?.value.trim();
      const prompt = els.dotTaskPrompt?.value.trim();
      const intervalMin = Number(els.dotTaskInterval?.value || 0);
      if (!title || !prompt) return;
      const r = await fetch("/api/dot/tasks", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title,
          prompt,
          interval_min: intervalMin,
          tools_enabled: ["web_search", "fetch_webpage", "run_python", "ide_workspace", "browser_auto"],
        }),
      });
      if (r.ok) {
        els.dotTaskTitle.value = "";
        els.dotTaskPrompt.value = "";
        await loadTasks();
        callbacks.toast("Đã giao nhiệm vụ nền cho Roloc Dot", "ok");
      }
    });

    els.dotTaskList?.addEventListener("click", async (e) => {
      const runBtn = e.target.closest("[data-run-task]");
      if (runBtn) {
        await fetch(`/api/dot/tasks/${encodeURIComponent(runBtn.dataset.runTask)}/run`, { method: "POST" });
        await loadTasks();
        callbacks.toast("Dot đang bắt đầu chạy nhiệm vụ trên GPU A100", "info");
        return;
      }
      const delBtn = e.target.closest("[data-del-task]");
      if (delBtn) {
        await fetch(`/api/dot/tasks/${encodeURIComponent(delBtn.dataset.delTask)}`, { method: "DELETE" });
        await loadTasks();
      }
    });
  }

  function init(opts = {}) {
    callbacks = { ...callbacks, ...opts };
    bindDom();
    bindEvents();
    syncAutonomyUi();
  }

  window.LuuVanDot = {
    init,
    refreshAll,
    applyPlanEvent,
    clearPlan,
    clearApproval,
    showApproval,
    loadMemories,
    getAutonomyMode: () => autonomyMode,
  };
})();
