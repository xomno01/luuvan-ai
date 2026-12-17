(() => {
  "use strict";

  const MD = () => window.LuuVanMarkdown;
  let callbacks = { openStudio: () => {}, toast: () => {} };
  const els = {};

  const state = {
    showSom: false,
    livePoll: false,
    pollTimer: null,
    inspectOpen: false,
    inspectTab: "elements",
    lastState: null,
  };

  function bindDom() {
    const ids = [
      "browserTabList", "btnBrowserNewTab",
      "btnBrowserBack", "btnBrowserForward", "btnBrowserReload", "btnBrowserClose",
      "browserUrlForm", "browserUrlInput",
      "btnBrowserSomToggle", "btnBrowserLiveToggle",
      "btnBrowserSaveSession", "btnBrowserLoadSession",
      "btnBrowserSavePdf", "btnBrowserExtract", "btnBrowserInspectToggle",
      "browserDownloadsCount", "browserInspectDrawer", "browserInspectBody",
      "browserViewport", "browserImg", "browserEmpty",
      "browserActionForm", "browserTypeInput",
      "btnBrowserKeyEnter", "btnBrowserKeyTab", "btnBrowserKeyEsc",
      "btnBrowserScrollUp", "btnBrowserScrollDown", "browserLogList",
    ];
    for (const id of ids) els[id] = document.getElementById(id);
  }

  function showRipple(px, py) {
    if (!els.browserViewport) return;
    const dot = document.createElement("span");
    dot.className = "browser-click-ripple";
    dot.style.left = `${px}px`;
    dot.style.top = `${py}px`;
    els.browserViewport.appendChild(dot);
    setTimeout(() => dot.remove(), 500);
  }

  function stopLivePoll() {
    state.livePoll = false;
    if (state.pollTimer) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
    if (els.btnBrowserLiveToggle) {
      els.btnBrowserLiveToggle.classList.remove("is-active");
      els.btnBrowserLiveToggle.setAttribute("aria-pressed", "false");
    }
  }

  function toggleLivePoll() {
    if (state.livePoll) {
      stopLivePoll();
      return;
    }
    state.livePoll = true;
    if (els.btnBrowserLiveToggle) {
      els.btnBrowserLiveToggle.classList.add("is-active");
      els.btnBrowserLiveToggle.setAttribute("aria-pressed", "true");
    }
    refreshState();
    state.pollTimer = setInterval(() => {
      if (!document.hidden) refreshState();
    }, 2000);
  }

  function renderInspectBody() {
    if (!els.browserInspectBody) return;
    const st = state.lastState || {};
    const md = MD();
    const esc = md ? md.escapeHtml : (s) => String(s);
    const fmtBytes = md && md.formatBytes ? md.formatBytes : (n) => `${n || 0} B`;

    if (state.inspectTab === "elements") {
      const items = Array.isArray(st.elements) ? st.elements : [];
      els.browserInspectBody.innerHTML = items.length
        ? items
            .map(
              (el) =>
                `<button type="button" class="browser-inspect-row" data-som-idx="${Number(el.index)}">` +
                  `<span>[${Number(el.index)}] &lt;${esc(el.tag)}&gt; ${esc(el.text || el.placeholder || el.href || el.type || "")}</span>` +
                  `<span>Bấm</span>` +
                `</button>`
            )
            .join("")
        : `<div>Chưa có phần tử tương tác nào.</div>`;
      return;
    }

    if (state.inspectTab === "console") {
      const logs = Array.isArray(st.console_logs) ? st.console_logs : [];
      els.browserInspectBody.innerHTML = logs.length
        ? logs
            .slice()
            .reverse()
            .map((c) => `<div class="browser-inspect-row"><span>[${esc(c.level || "log")}] ${esc(c.text || "")}</span><span>${esc(c.ts || "")}</span></div>`)
            .join("")
        : `<div>Chưa có log console từ trang web.</div>`;
      return;
    }

    if (state.inspectTab === "network") {
      const net = Array.isArray(st.network_logs) ? st.network_logs : [];
      els.browserInspectBody.innerHTML = net.length
        ? net
            .slice()
            .reverse()
            .map((n) => `<div class="browser-inspect-row"><span>${esc(n.status)} ${esc(n.method)} ${esc(n.url)}</span><span>${esc(n.resource_type || "")}</span></div>`)
            .join("")
        : `<div>Chưa ghi nhận yêu cầu mạng.</div>`;
      return;
    }

    if (state.inspectTab === "downloads") {
      const dls = Array.isArray(st.downloads) ? st.downloads : [];
      const wsId = window.LuuVanIDE ? window.LuuVanIDE.getWorkspaceId() : "default";
      els.browserInspectBody.innerHTML = dls.length
        ? dls
            .slice()
            .reverse()
            .map((d) => {
              const path = d.workspace_path || "";
              const dlUrl = `/api/workspace/${encodeURIComponent(wsId)}/download?path=${encodeURIComponent(path)}`;
              return `<div class="browser-inspect-row">` +
                `<span>${esc(d.name || path)} (${esc(fmtBytes(d.size))})</span>` +
                (path ? `<a class="btn-mini" href="${esc(dlUrl)}" download="${esc(d.name || "file")}">Tải về</a>` : "") +
              `</div>`;
            })
            .join("")
        : `<div>Chưa có tệp tải xuống từ trình duyệt.</div>`;
    }
  }

  function applyState(st) {
    if (!st || typeof st !== "object") return;
    state.lastState = st;

    if (typeof st.show_som === "boolean") {
      state.showSom = st.show_som;
      if (els.btnBrowserSomToggle) {
        els.btnBrowserSomToggle.classList.toggle("is-active", state.showSom);
        els.btnBrowserSomToggle.setAttribute("aria-pressed", String(state.showSom));
      }
    }

    if (!st.active && state.livePoll) {
      stopLivePoll();
    }

    if (els.browserUrlInput && st.url) {
      els.browserUrlInput.value = st.url;
    }

    if (els.browserImg && els.browserEmpty) {
      if (st.active && st.screenshot_b64) {
        els.browserImg.src = `data:image/jpeg;base64,${st.screenshot_b64}`;
        els.browserImg.hidden = false;
        els.browserEmpty.hidden = true;
      } else {
        els.browserImg.hidden = true;
        els.browserEmpty.hidden = false;
      }
    }

    const md = MD();
    const esc = md ? md.escapeHtml : (s) => String(s);

    if (els.browserTabList) {
      const tabs = Array.isArray(st.tabs) ? st.tabs : [];
      els.browserTabList.innerHTML = tabs.length
        ? tabs
            .map((t) => {
              const title = t.title || t.url || `Tab ${Number(t.index) + 1}`;
              return `<div class="browser-tab-btn${t.active ? " is-active" : ""}" data-btab-idx="${Number(t.index)}" role="tab" aria-selected="${t.active ? "true" : "false"}" title="${esc(t.url || title)}">` +
                `<span class="browser-tab-title">${esc(title)}</span>` +
                `<span class="browser-tab-close" data-btab-close="${Number(t.index)}" role="button" aria-label="Đóng tab">×</span>` +
              `</div>`;
            })
            .join("")
        : `<span class="hud-muted">Tab mới</span>`;
    }

    if (els.browserDownloadsCount) {
      const dls = Array.isArray(st.downloads) ? st.downloads : [];
      els.browserDownloadsCount.textContent = String(dls.length);
    }

    if (state.inspectOpen) {
      renderInspectBody();
    }

    if (els.browserLogList && Array.isArray(st.action_log)) {
      els.browserLogList.innerHTML = st.action_log
        .slice(-8)
        .reverse()
        .map((row) => `<div class="browser-log-row"><span>[${esc(row.action)}] ${esc(row.detail)}</span><span>${esc(row.ts || "")}</span></div>`)
        .join("");
    }
  }

  async function dispatchAction(payload) {
    const wsId = window.LuuVanIDE ? window.LuuVanIDE.getWorkspaceId() : "default";
    try {
      const r = await fetch("/api/browser/action", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ workspace_id: wsId, ...payload }),
      });
      const j = await r.json();
      applyState(j);
      if (!r.ok || j.ok === false) {
        if (j.error) callbacks.toast(j.error, "err");
      }
      return j;
    } catch {
      callbacks.toast("Lỗi kết nối tới Browser Automation", "err");
      return null;
    }
  }

  async function refreshState() {
    try {
      const r = await fetch("/api/browser/state");
      if (r.ok) applyState(await r.json());
    } catch {
      // ignore
    }
  }

  function bindEvents() {
    els.browserTabList?.addEventListener("click", (e) => {
      const closeBtn = e.target.closest("[data-btab-close]");
      if (closeBtn) {
        e.stopPropagation();
        dispatchAction({ action: "tabs", op: "close", tab_index: Number(closeBtn.dataset.btabClose) });
        return;
      }
      const tabBtn = e.target.closest("[data-btab-idx]");
      if (tabBtn) {
        dispatchAction({ action: "tabs", op: "switch", tab_index: Number(tabBtn.dataset.btabIdx) });
      }
    });

    els.btnBrowserNewTab?.addEventListener("click", () => {
      dispatchAction({ action: "tabs", op: "new" });
    });

    els.browserUrlForm?.addEventListener("submit", (e) => {
      e.preventDefault();
      let u = (els.browserUrlInput?.value || "").trim();
      if (!u) return;
      if (!/^https?:\/\//i.test(u)) u = `https://${u}`;
      dispatchAction({ action: "open", url: u });
    });

    els.btnBrowserBack?.addEventListener("click", () => dispatchAction({ action: "back" }));
    els.btnBrowserForward?.addEventListener("click", () => dispatchAction({ action: "forward" }));
    els.btnBrowserReload?.addEventListener("click", () => dispatchAction({ action: "reload" }));
    els.btnBrowserClose?.addEventListener("click", () => {
      stopLivePoll();
      dispatchAction({ action: "close" });
    });

    els.btnBrowserSomToggle?.addEventListener("click", () => {
      dispatchAction({ action: "toggle_som", enabled: !state.showSom });
    });
    els.btnBrowserLiveToggle?.addEventListener("click", toggleLivePoll);

    els.btnBrowserSaveSession?.addEventListener("click", async () => {
      const prof = window.prompt("Tên hồ sơ phiên đăng nhập (chữ/số):", "default");
      if (prof === null) return;
      const res = await dispatchAction({ action: "session", op: "save", profile: prof.trim() || "default" });
      if (res && res.ok) callbacks.toast(`Đã lưu phiên trình duyệt (${prof.trim() || "default"})`, "ok");
    });

    els.btnBrowserLoadSession?.addEventListener("click", async () => {
      const prof = window.prompt("Tên hồ sơ phiên cần nạp:", "default");
      if (prof === null) return;
      const res = await dispatchAction({ action: "session", op: "load", profile: prof.trim() || "default" });
      if (res && res.ok) callbacks.toast(`Đã nạp phiên trình duyệt (${prof.trim() || "default"})`, "ok");
    });

    els.btnBrowserSavePdf?.addEventListener("click", async () => {
      const res = await dispatchAction({ action: "save_pdf" });
      if (res && res.ok && res.workspace_path) {
        if (window.LuuVanIDE) window.LuuVanIDE.refreshFiles(res.workspace_path);
        callbacks.toast(`Đã lưu PDF vào workspace: ${res.workspace_path}`, "ok");
      }
    });

    els.btnBrowserExtract?.addEventListener("click", async () => {
      const res = await dispatchAction({ action: "extract", mode: "markdown" });
      if (res && res.ok) {
        state.inspectOpen = true;
        if (els.browserInspectDrawer) els.browserInspectDrawer.hidden = false;
        if (els.btnBrowserInspectToggle) els.btnBrowserInspectToggle.setAttribute("aria-expanded", "true");
        renderInspectBody();
        callbacks.toast("Đã trích xuất nội dung trang web", "ok");
      }
    });

    els.btnBrowserInspectToggle?.addEventListener("click", () => {
      state.inspectOpen = !state.inspectOpen;
      if (els.browserInspectDrawer) els.browserInspectDrawer.hidden = !state.inspectOpen;
      els.btnBrowserInspectToggle.setAttribute("aria-expanded", String(state.inspectOpen));
      if (state.inspectOpen) renderInspectBody();
    });

    document.querySelectorAll("[data-binspect]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.inspectTab = btn.dataset.binspect || "elements";
        document.querySelectorAll("[data-binspect]").forEach((b) => {
          b.classList.toggle("is-active", b === btn);
        });
        renderInspectBody();
      });
    });

    els.browserInspectBody?.addEventListener("click", (e) => {
      const somBtn = e.target.closest("[data-som-idx]");
      if (somBtn) {
        dispatchAction({ action: "click", index: Number(somBtn.dataset.somIdx) });
      }
    });

    els.browserViewport?.addEventListener("click", (e) => {
      if (!els.browserImg || els.browserImg.hidden) return;
      const rect = els.browserImg.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      const rx = e.clientX - rect.left;
      const ry = e.clientY - rect.top;
      if (rx < 0 || ry < 0 || rx > rect.width || ry > rect.height) return;
      showRipple(rx + (els.browserImg.offsetLeft || 0), ry + (els.browserImg.offsetTop || 0));
      const x1280 = Math.round((rx / rect.width) * 1280);
      const y720 = Math.round((ry / rect.height) * 720);
      dispatchAction({ action: "click", x: x1280, y: y720 });
    });

    els.browserActionForm?.addEventListener("submit", (e) => {
      e.preventDefault();
      const txt = els.browserTypeInput?.value || "";
      if (!txt) return;
      els.browserTypeInput.value = "";
      dispatchAction({ action: "type", text: txt, press_enter: true, clear_first: false });
    });

    els.btnBrowserKeyEnter?.addEventListener("click", () => dispatchAction({ action: "press_key", key: "Enter" }));
    els.btnBrowserKeyTab?.addEventListener("click", () => dispatchAction({ action: "press_key", key: "Tab" }));
    els.btnBrowserKeyEsc?.addEventListener("click", () => dispatchAction({ action: "press_key", key: "Escape" }));
    els.btnBrowserScrollUp?.addEventListener("click", () => dispatchAction({ action: "scroll", direction: "up", amount: 550 }));
    els.btnBrowserScrollDown?.addEventListener("click", () => dispatchAction({ action: "scroll", direction: "down", amount: 550 }));
  }

  function init(opts = {}) {
    callbacks = { ...callbacks, ...opts };
    bindDom();
    bindEvents();
  }

  window.LuuVanBrowser = {
    init,
    refreshState,
    applyState: (st) => {
      applyState(st);
      if (st && st.active) callbacks.openStudio("browser");
    },
  };
})();
