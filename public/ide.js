(() => {
  "use strict";

  const MD = () => window.LuuVanMarkdown;
  let callbacks = {
    openStudio: () => {},
    switchTab: () => {},
    toast: () => {},
    askAiToFix: () => {},
  };

  const state = {
    wsId: "default",
    workspaces: [],
    files: [],
    dirs: [],
    collapsedDirs: new Set(),
    openTabs: [],
    activePath: "",
    buffers: new Map(), // path -> { content, dirty, readonly }
    deviceMode: "desktop",
    consoleLogs: [],
    errorCount: 0,
    artifacts: [],
    historyOpen: false,
    searchOpen: false,
    termHistory: [],
    termHistIdx: -1,
    cm: null,
    suppressChange: false,
    diffCache: null,
  };

  const els = {};

  function bindDom() {
    const ids = [
      "wsSelect", "btnNewWorkspace", "btnExportZip",
      "ideTreeList", "ideTabsStrip", "ideFileCount", "ideBodyDropZone",
      "ideEditorHost", "ideTextarea",
      "btnIdeSave", "btnIdeRun", "btnIdeNewFile", "ideNewFolderBtn",
      "ideUploadBtn", "ideUploadInput", "btnIdeHistory", "btnIdeDelete",
      "ideRenameBtn", "ideDownloadBtn", "ideArchiveBtn", "ideExtractBtn", "ideConvertBtn",
      "ideSearchToggleBtn", "ideSearchPanel", "ideSearchForm", "ideSearchInput",
      "ideSearchGlob", "ideSearchRegex", "ideSearchCloseBtn", "ideSearchResults",
      "ideHistoryBox", "ideTermOut", "btnIdeClearTerm", "btnIdeFixErr",
      "ideTermForm", "ideTermCmd",
      "canvasEntrySelect", "btnCanvasReload", "btnCanvasNewTab", "canvasAutoReload",
      "btnCanvasClearConsole", "btnCanvasFixErr", "btnToggleConsole", "canvasConsole",
      "canvasConsoleList", "canvasConsoleCount", "canvasFrameBox", "canvasFrame", "canvasArtifacts",
      "btnDevDesktop", "btnDevTablet", "btnDevMobile",
    ];
    for (const id of ids) {
      els[id] = document.getElementById(id);
    }
  }

  function extToCmMode(path) {
    const low = String(path || "").toLowerCase();
    if (low.endsWith(".html") || low.endsWith(".htm")) return "htmlmixed";
    if (low.endsWith(".xml") || low.endsWith(".svg")) return "xml";
    if (low.endsWith(".js") || low.endsWith(".mjs") || low.endsWith(".jsx")) return "javascript";
    if (low.endsWith(".ts") || low.endsWith(".tsx")) return { name: "javascript", typescript: true };
    if (low.endsWith(".json")) return { name: "javascript", json: true };
    if (low.endsWith(".css")) return "css";
    if (low.endsWith(".py")) return "python";
    if (low.endsWith(".sh") || low.endsWith(".bash")) return "shell";
    if (low.endsWith(".md") || low.endsWith(".markdown")) return "markdown";
    if (low.endsWith(".sql")) return "sql";
    return null;
  }

  function extToLang(path) {
    const low = String(path || "").toLowerCase();
    if (low.endsWith(".py")) return "python";
    if (low.endsWith(".js") || low.endsWith(".mjs") || low.endsWith(".ts")) return "js";
    if (low.endsWith(".css")) return "css";
    if (low.endsWith(".json")) return "json";
    if (low.endsWith(".sh")) return "bash";
    if (low.endsWith(".html") || low.endsWith(".htm") || low.endsWith(".svg")) return "xml";
    return "text";
  }

  function defaultFilenameForLang(lang) {
    const l = String(lang || "").toLowerCase();
    if (l === "html" || l === "htm") return "index.html";
    if (l === "css") return "styles.css";
    if (l === "js" || l === "javascript") return "app.js";
    if (l === "ts" || l === "typescript") return "app.ts";
    if (l === "py" || l === "python" || l === "python3") return "main.py";
    if (l === "svg") return "canvas.svg";
    if (l === "json") return "data.json";
    if (l === "sh" || l === "bash") return "run.sh";
    return "snippet.txt";
  }

  function initCodeMirror() {
    if (!els.ideTextarea || typeof window.CodeMirror !== "function") return;
    const cm = window.CodeMirror.fromTextArea(els.ideTextarea, {
      theme: "luuvan",
      lineNumbers: true,
      styleActiveLine: true,
      matchBrackets: true,
      autoCloseBrackets: true,
      foldGutter: true,
      gutters: ["CodeMirror-linenumbers", "CodeMirror-foldgutter"],
      indentUnit: 2,
      tabSize: 2,
      indentWithTabs: false,
      extraKeys: {
        "Ctrl-S": () => saveActiveFile(),
        "Cmd-S": () => saveActiveFile(),
        "Ctrl-Enter": () => runActive(),
        "Cmd-Enter": () => runActive(),
        "Ctrl-Shift-F": () => toggleSearchPanel(true),
        "Cmd-Shift-F": () => toggleSearchPanel(true),
        "Ctrl-/": "toggleComment",
        "Cmd-/": "toggleComment",
        Tab: (editor) => {
          if (editor.somethingSelected()) editor.indentSelection("add");
          else editor.replaceSelection("  ", "end");
        },
      },
    });
    cm.on("change", () => {
      if (state.suppressChange) return;
      if (state.activePath) {
        const cur = state.buffers.get(state.activePath) || {};
        if (!cur.readonly) {
          state.buffers.set(state.activePath, { content: cm.getValue(), dirty: true, readonly: false });
          renderTreeAndTabs();
        }
      }
    });
    state.cm = cm;
  }

  function getEditorValue() {
    if (state.cm) return state.cm.getValue();
    return els.ideTextarea ? els.ideTextarea.value : "";
  }

  function setEditorValue(content, path, readonly = false) {
    if (state.cm) {
      state.suppressChange = true;
      state.cm.setOption("mode", extToCmMode(path));
      state.cm.setOption("readOnly", Boolean(readonly));
      state.cm.setValue(String(content || ""));
      state.cm.clearHistory();
      state.suppressChange = false;
      requestAnimationFrame(() => state.cm && state.cm.refresh());
    } else if (els.ideTextarea) {
      els.ideTextarea.value = String(content || "");
      els.ideTextarea.readOnly = Boolean(readonly);
    }
  }

  function refreshEditor() {
    if (state.cm) {
      requestAnimationFrame(() => state.cm && state.cm.refresh());
    }
  }

  function jumpToLine(lineNo) {
    const ln = Math.max(0, Number(lineNo || 1) - 1);
    if (state.cm) {
      state.cm.focus();
      state.cm.setCursor({ line: ln, ch: 0 });
      state.cm.scrollIntoView({ line: ln, ch: 0 }, 120);
    }
  }

  function syncContextualButtons() {
    const low = String(state.activePath || "").toLowerCase();
    const isArchive = /\.(zip|tar\.gz|tgz)$/i.test(low);
    const isConvertible = /\.(pdf|docx?|xlsx?|csv|html?|xml)$/i.test(low);
    if (els.ideExtractBtn) els.ideExtractBtn.hidden = !isArchive;
    if (els.ideConvertBtn) els.ideConvertBtn.hidden = !isConvertible;
    if (els.btnIdeSave) {
      const buf = state.buffers.get(state.activePath);
      els.btnIdeSave.disabled = !state.activePath || Boolean(buf && buf.readonly);
    }
    if (els.ideRenameBtn) els.ideRenameBtn.disabled = !state.activePath;
    if (els.ideDownloadBtn) els.ideDownloadBtn.disabled = !state.activePath;
    if (els.btnIdeDelete) els.btnIdeDelete.disabled = !state.activePath;
  }

  function buildFolderTree(files, dirs) {
    const root = { name: "", path: "", dirs: new Map(), files: [] };
    const ensureDir = (dirPath) => {
      const parts = String(dirPath || "").split("/").filter(Boolean);
      let node = root;
      let acc = "";
      for (const part of parts) {
        acc = acc ? `${acc}/${part}` : part;
        if (!node.dirs.has(part)) {
          node.dirs.set(part, { name: part, path: acc, dirs: new Map(), files: [] });
        }
        node = node.dirs.get(part);
      }
      return node;
    };
    for (const d of dirs || []) {
      if (d) ensureDir(d);
    }
    for (const f of files || []) {
      const parts = String(f.path || "").split("/").filter(Boolean);
      const fname = parts.pop() || "";
      const parent = ensureDir(parts.join("/"));
      parent.files.push({ ...f, name: fname });
    }
    return root;
  }

  function renderTreeNode(node, depth, esc) {
    const rows = [];
    const indentHtml = Array.from({ length: depth }, () => `<span class="ide-tree-indent"></span>`).join("");
    const dirNames = [...node.dirs.keys()].sort((a, b) => a.localeCompare(b));
    for (const dn of dirNames) {
      const child = node.dirs.get(dn);
      const collapsed = state.collapsedDirs.has(child.path);
      const chev = collapsed
        ? `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><polyline points="9 6 15 12 9 18"/></svg>`
        : `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><polyline points="6 9 12 15 18 9"/></svg>`;
      rows.push(
        `<button type="button" class="ide-tree-dir" data-dir="${esc(child.path)}" title="${esc(child.path)}">` +
          `${indentHtml}${chev}` +
          `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" aria-hidden="true"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>` +
          `<span class="ide-tree-name">${esc(child.name)}</span>` +
        `</button>`
      );
      if (!collapsed) {
        rows.push(renderTreeNode(child, depth + 1, esc));
      }
    }
    const filesSorted = [...node.files].sort((a, b) => a.name.localeCompare(b.name));
    for (const f of filesSorted) {
      const active = f.path === state.activePath ? " is-active" : "";
      const dirty = state.buffers.get(f.path)?.dirty ? " •" : "";
      rows.push(
        `<button type="button" class="ide-tree-row${active}" data-path="${esc(f.path)}" title="${esc(f.path)}">` +
          `${indentHtml}` +
          `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>` +
          `<span class="ide-tree-name">${esc(f.name + dirty)}</span>` +
        `</button>`
      );
    }
    return rows.join("");
  }

  function renderTreeAndTabs() {
    if (!els.ideTreeList || !els.ideTabsStrip) return;
    if (els.ideFileCount) {
      els.ideFileCount.textContent = `${state.files.length} tệp`;
    }
    const md = MD();
    const esc = md ? md.escapeHtml : (s) => String(s);

    const treeRoot = buildFolderTree(state.files, state.dirs);
    const treeHtml = renderTreeNode(treeRoot, 0, esc);
    els.ideTreeList.innerHTML = treeHtml || `<div class="chat-empty-note">Workspace trống.</div>`;

    els.ideTabsStrip.innerHTML = state.openTabs
      .map((p) => {
        const active = p === state.activePath ? " is-active" : "";
        const dirty = state.buffers.get(p)?.dirty ? " •" : "";
        const label = p.split("/").pop() || p;
        return `<div class="ide-file-tab${active}" data-tab-path="${esc(p)}" title="${esc(p)}">` +
          `<span class="ide-tab-label">${esc(label + dirty)}</span>` +
          `<span class="ide-tab-close" data-close-tab="${esc(p)}" role="button" aria-label="Đóng tab ${esc(p)}">×</span>` +
        `</div>`;
      })
      .join("");

    if (els.canvasEntrySelect) {
      const htmls = state.files.filter((f) => /\.(html?|svg)$/i.test(f.path)).map((f) => f.path);
      const cur = els.canvasEntrySelect.value;
      els.canvasEntrySelect.innerHTML = htmls.length
        ? htmls.map((p) => `<option value="${esc(p)}">${esc(p)}</option>`).join("")
        : `<option value="index.html">index.html</option>`;
      if (htmls.includes(cur)) els.canvasEntrySelect.value = cur;
      else if (htmls.includes("index.html")) els.canvasEntrySelect.value = "index.html";
      else if (htmls.length) els.canvasEntrySelect.value = htmls[0];
    }
    syncContextualButtons();
  }

  function renderArtifacts() {
    if (!els.canvasArtifacts) return;
    const imgArts = state.artifacts.filter((a) => /\.(png|jpe?g|svg|webp)$/i.test(a.path || a));
    if (!imgArts.length) {
      els.canvasArtifacts.hidden = true;
      els.canvasArtifacts.innerHTML = "";
      return;
    }
    const md = MD();
    const esc = md ? md.escapeHtml : (s) => String(s);
    els.canvasArtifacts.hidden = false;
    els.canvasArtifacts.innerHTML = imgArts
      .map((a) => {
        const p = a.path || a;
        const src = `/api/workspace/${encodeURIComponent(state.wsId)}/artifact?path=${encodeURIComponent(p)}&t=${Date.now()}`;
        return `<div class="canvas-artifact-card"><img class="canvas-artifact-img" src="${src}" alt="${esc(p)}"><span class="canvas-artifact-name">${esc(p)}</span></div>`;
      })
      .join("");
  }

  function renderConsole() {
    if (!els.canvasConsoleList || !els.canvasConsoleCount) return;
    const md = MD();
    const esc = md ? md.escapeHtml : (s) => String(s);
    els.canvasConsoleCount.textContent = String(state.errorCount);
    els.canvasConsoleCount.hidden = state.errorCount === 0;
    els.canvasConsoleList.innerHTML = state.consoleLogs.length
      ? state.consoleLogs
          .map((c) => `<div class="console-line is-${esc(c.level)}">[${esc(c.level)}] ${esc(c.text)}</div>`)
          .join("")
      : `<div class="console-line">Chưa có log từ sandbox Canvas.</div>`;
  }

  function applyFilesPayload(j) {
    if (!j || typeof j !== "object") return;
    if (Array.isArray(j.files)) {
      state.files = j.files;
      state.artifacts = state.files.filter((f) => f.is_artifact && /\.(png|jpe?g|svg|webp)$/i.test(f.path));
    }
    if (Array.isArray(j.dirs)) {
      state.dirs = j.dirs;
    }
  }

  async function refreshWorkspaces() {
    try {
      const r = await fetch("/api/workspaces");
      if (!r.ok) return;
      const j = await r.json();
      state.workspaces = j.workspaces || [];
      if (els.wsSelect) {
        const md = MD();
        const esc = md ? md.escapeHtml : (s) => String(s);
        els.wsSelect.innerHTML = state.workspaces
          .map((w) => `<option value="${esc(w.id)}">${esc(w.id)}</option>`)
          .join("");
        els.wsSelect.value = state.wsId;
      }
    } catch {
      // ignore offline probe
    }
  }

  async function refreshFiles(preferredPath) {
    try {
      const r = await fetch(`/api/workspace/${encodeURIComponent(state.wsId)}/files`);
      if (!r.ok) return;
      const j = await r.json();
      applyFilesPayload(j);
      renderTreeAndTabs();
      renderArtifacts();
      const target =
        preferredPath ||
        (state.activePath && state.files.some((f) => f.path === state.activePath)
          ? state.activePath
          : state.files.find((f) => !f.is_artifact)?.path || state.files[0]?.path || "");
      if (target && target !== state.activePath) {
        await openFile(target);
      }
    } catch {
      // ignore
    }
  }

  async function openFile(relPath, lineNo = null) {
    if (!relPath) return;
    if (!state.openTabs.includes(relPath)) state.openTabs.push(relPath);
    state.activePath = relPath;

    if (state.buffers.has(relPath)) {
      const buf = state.buffers.get(relPath);
      setEditorValue(buf.content, relPath, buf.readonly);
      renderTreeAndTabs();
      if (lineNo) jumpToLine(lineNo);
      return;
    }

    try {
      const r = await fetch(`/api/workspace/${encodeURIComponent(state.wsId)}/file?path=${encodeURIComponent(relPath)}`);
      const j = await r.json();
      if (j.ok) {
        const content = j.content || "";
        state.buffers.set(relPath, { content, dirty: false, readonly: false });
        setEditorValue(content, relPath, false);
      } else if (j.is_binary) {
        const placeholder = `// Tệp nhị phân: ${relPath}\n// Bấm "Tải xuống", "Giải nén" (nếu là tệp nén) hoặc "Đọc MD" (nếu là PDF/DOCX/XLSX) ở thanh công cụ phía trên.`;
        state.buffers.set(relPath, { content: placeholder, dirty: false, readonly: true });
        setEditorValue(placeholder, relPath, true);
      } else {
        const errText = `// ${j.error || "Không đọc được tệp"}`;
        state.buffers.set(relPath, { content: errText, dirty: false, readonly: true });
        setEditorValue(errText, relPath, true);
      }
      renderTreeAndTabs();
      if (lineNo) jumpToLine(lineNo);
    } catch {
      callbacks.toast("Không đọc được tệp trong workspace", "err");
    }
  }

  async function saveActiveFile(quiet = false) {
    if (!state.activePath) return false;
    const buf = state.buffers.get(state.activePath);
    if (buf && buf.readonly) return false;
    const content = getEditorValue();
    try {
      const r = await fetch(`/api/workspace/${encodeURIComponent(state.wsId)}/file`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: state.activePath, content }),
      });
      const j = await r.json();
      if (!r.ok || !j.ok) {
        callbacks.toast(j.error || "Lưu tệp thất bại", "err");
        return false;
      }
      state.buffers.set(state.activePath, { content, dirty: false, readonly: false });
      applyFilesPayload(j);
      renderTreeAndTabs();
      if (els.canvasAutoReload?.checked && /\.(html?|css|js|svg)$/i.test(state.activePath)) {
        loadPreview();
      }
      if (!quiet) callbacks.toast(`Đã lưu ${state.activePath}`, "ok");
      return true;
    } catch {
      callbacks.toast("Lỗi kết nối khi lưu tệp", "err");
      return false;
    }
  }

  async function loadPreview() {
    if (!els.canvasFrame) return;
    if (state.buffers.get(state.activePath)?.dirty) {
      await saveActiveFile(true);
    }
    const entry = (els.canvasEntrySelect && els.canvasEntrySelect.value) || "index.html";
    state.consoleLogs = [];
    state.errorCount = 0;
    renderConsole();
    els.canvasFrame.removeAttribute("srcdoc");
    els.canvasFrame.src = `/api/workspace/${encodeURIComponent(state.wsId)}/sandbox?entry=${encodeURIComponent(entry)}&_t=${Date.now()}`;
  }

  async function runActive(explicitCmd = "") {
    if (state.buffers.get(state.activePath)?.dirty) {
      await saveActiveFile(true);
    }
    if (explicitCmd) {
      if (state.termHistory[state.termHistory.length - 1] !== explicitCmd) {
        state.termHistory.push(explicitCmd);
        if (state.termHistory.length > 40) state.termHistory.shift();
      }
      state.termHistIdx = state.termHistory.length;
    }
    const ext = String(state.activePath || "").toLowerCase();
    if (!explicitCmd && /\.(html?|svg)$/i.test(ext)) {
      callbacks.openStudio("canvas");
      if (els.canvasEntrySelect) els.canvasEntrySelect.value = state.activePath;
      await loadPreview();
      return;
    }
    if (els.ideTermOut) els.ideTermOut.textContent = "Đang thực thi trên máy chủ GPU A100…\n";
    try {
      const payload = explicitCmd
        ? { command: explicitCmd, language: "bash" }
        : { entry: state.activePath };
      const r = await fetch(`/api/workspace/${encodeURIComponent(state.wsId)}/run`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const j = await r.json();
      if (els.ideTermOut) {
        els.ideTermOut.textContent = `[exit ${j.exit_code} / ${j.duration_ms || 0}ms]\n${j.output || ""}`;
      }
      applyFilesPayload(j);
      if (Array.isArray(j.files)) {
        renderTreeAndTabs();
        renderArtifacts();
        if (state.artifacts.length && !explicitCmd) {
          callbacks.openStudio("canvas");
        }
      }
      if (!j.ok) callbacks.toast("Mã trả về lỗi trong Terminal IDE", "err");
    } catch {
      if (els.ideTermOut) els.ideTermOut.textContent = "Lỗi kết nối tới sandbox thực thi.";
    }
  }

  function arrayBufferToBase64(buffer) {
    const bytes = new Uint8Array(buffer);
    const chunkSize = 0x8000;
    const chunks = [];
    for (let i = 0; i < bytes.length; i += chunkSize) {
      chunks.push(String.fromCharCode.apply(null, bytes.subarray(i, i + chunkSize)));
    }
    return btoa(chunks.join(""));
  }

  async function uploadWorkspaceFile(file, prefixDir = "") {
    if (!file) return null;
    if (file.size > 15 * 1024 * 1024) {
      callbacks.toast(`${file.name} vượt quá giới hạn 15 MB`, "err");
      return null;
    }
    const cleanPrefix = String(prefixDir || "").replace(/^\/+|\/+$/g, "");
    const relPath = cleanPrefix ? `${cleanPrefix}/${file.name}` : file.name;
    try {
      const buf = await file.arrayBuffer();
      const contentB64 = arrayBufferToBase64(buf);
      const r = await fetch(`/api/workspace/${encodeURIComponent(state.wsId)}/upload`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: relPath, content_b64: contentB64 }),
      });
      const j = await r.json();
      if (!r.ok || !j.ok) {
        callbacks.toast(j.error || `Không tải lên được ${file.name}`, "err");
        return null;
      }
      applyFilesPayload(j);
      state.buffers.delete(j.path || relPath);
      renderTreeAndTabs();
      renderArtifacts();
      return j;
    } catch {
      callbacks.toast(`Lỗi kết nối khi tải lên ${file.name}`, "err");
      return null;
    }
  }

  async function handleIdeUploadFiles(fileList) {
    const arr = Array.from(fileList || []);
    if (!arr.length) return;
    let lastPath = "";
    let count = 0;
    for (const f of arr) {
      const res = await uploadWorkspaceFile(f);
      if (res && res.path) {
        lastPath = res.path;
        count += 1;
      }
    }
    if (count > 0) {
      callbacks.toast(`Đã tải ${count} tệp lên workspace ${state.wsId}`, "ok");
      if (lastPath) await openFile(lastPath);
    }
  }

  function toggleSearchPanel(forceOpen = null) {
    if (!els.ideSearchPanel) return;
    state.searchOpen = forceOpen === null ? !state.searchOpen : Boolean(forceOpen);
    els.ideSearchPanel.hidden = !state.searchOpen;
    if (state.searchOpen && els.ideSearchInput) {
      els.ideSearchInput.focus();
      els.ideSearchInput.select();
    }
  }

  async function runWorkspaceSearch() {
    if (!els.ideSearchInput || !els.ideSearchResults) return;
    const q = els.ideSearchInput.value.trim();
    const glob = els.ideSearchGlob ? els.ideSearchGlob.value.trim() : "";
    const regex = els.ideSearchRegex && els.ideSearchRegex.checked ? "1" : "0";
    if (!q) {
      els.ideSearchResults.innerHTML = "";
      return;
    }
    try {
      const url = `/api/workspace/${encodeURIComponent(state.wsId)}/search?q=${encodeURIComponent(q)}&glob=${encodeURIComponent(glob)}&regex=${regex}`;
      const r = await fetch(url);
      const j = await r.json();
      const md = MD();
      const esc = md ? md.escapeHtml : (s) => String(s);
      if (!r.ok || !j.ok) {
        els.ideSearchResults.innerHTML = `<div class="chat-empty-note">${esc(j.error || "Lỗi tìm kiếm")}</div>`;
        return;
      }
      const matches = Array.isArray(j.matches) ? j.matches : [];
      els.ideSearchResults.innerHTML = matches.length
        ? matches
            .map(
              (m) =>
                `<button type="button" class="ide-search-hit" data-hit-path="${esc(m.path)}" data-hit-line="${Number(m.line || 1)}">` +
                  `<span class="ide-search-hit-loc">${esc(m.path)}:${Number(m.line || 1)}</span>` +
                  `<span class="ide-search-hit-preview">${esc(m.preview || "")}</span>` +
                `</button>`
            )
            .join("")
        : `<div class="chat-empty-note">Không tìm thấy kết quả khớp trong dự án.</div>`;
    } catch {
      callbacks.toast("Lỗi kết nối khi tìm trong dự án", "err");
    }
  }

  async function openCodeFromChat(code, lang, filenameHint = "") {
    const cleanName = filenameHint || defaultFilenameForLang(lang);
    try {
      const r = await fetch(`/api/workspace/${encodeURIComponent(state.wsId)}/file`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: cleanName, content: code }),
      });
      const j = await r.json();
      if (!r.ok || !j.ok) {
        callbacks.toast(j.error || "Không mở được code trong IDE", "err");
        return;
      }
      state.buffers.set(j.path, { content: code, dirty: false, readonly: false });
      applyFilesPayload(j);
      await openFile(j.path);
      if (/\.(html?|svg)$/i.test(j.path)) {
        callbacks.openStudio("canvas");
        if (els.canvasEntrySelect) els.canvasEntrySelect.value = j.path;
        await loadPreview();
      } else {
        callbacks.openStudio("ide");
        refreshEditor();
        if (/\.(py|js|mjs|ts|sh)$/i.test(j.path)) {
          await runActive();
        }
      }
      callbacks.toast(`Đã mở ${j.path} trong IDE`, "ok");
    } catch {
      callbacks.toast("Lỗi khi đưa mã vào IDE", "err");
    }
  }

  async function handleWorkspaceEvent(ev) {
    if (!ev) return;
    if (ev.workspace_id && ev.workspace_id === state.wsId) {
      applyFilesPayload(ev);
      if (ev.active_file) {
        state.buffers.delete(ev.active_file);
        await openFile(ev.active_file);
      } else {
        renderTreeAndTabs();
      }
      renderArtifacts();
      if (ev.run_result && els.ideTermOut) {
        const rr = ev.run_result;
        els.ideTermOut.textContent = `[exit ${rr.exit_code} / ${rr.duration_ms || 0}ms]\n${rr.output || ""}`;
      }
      if (ev.preview_ready) {
        callbacks.openStudio("canvas");
        await loadPreview();
      } else if (ev.active_file) {
        callbacks.openStudio("ide");
        refreshEditor();
      }
    }
  }

  function setDevice(mode) {
    state.deviceMode = mode;
    if (els.canvasFrameBox) {
      els.canvasFrameBox.classList.toggle("is-tablet", mode === "tablet");
      els.canvasFrameBox.classList.toggle("is-mobile", mode === "mobile");
    }
    const map = { desktop: els.btnDevDesktop, tablet: els.btnDevTablet, mobile: els.btnDevMobile };
    for (const [k, b] of Object.entries(map)) {
      if (b) b.classList.toggle("is-active", k === mode);
    }
  }

  function renderDiffLines(diffText, esc) {
    const lines = String(diffText || "").split("\n");
    if (!lines.length || (lines.length === 1 && !lines[0])) {
      return `<div class="ide-diff-line">Không có thay đổi so với phiên bản hiện tại.</div>`;
    }
    return lines
      .map((ln) => {
        let cls = "";
        if (ln.startsWith("+") && !ln.startsWith("+++")) cls = " is-add";
        else if (ln.startsWith("-") && !ln.startsWith("---")) cls = " is-del";
        else if (ln.startsWith("@@")) cls = " is-hunk";
        return `<div class="ide-diff-line${cls}">${esc(ln)}</div>`;
      })
      .join("");
  }

  function bindEvents() {
    els.ideTreeList?.addEventListener("click", (e) => {
      const dirBtn = e.target.closest("[data-dir]");
      if (dirBtn) {
        const d = dirBtn.dataset.dir;
        if (state.collapsedDirs.has(d)) state.collapsedDirs.delete(d);
        else state.collapsedDirs.add(d);
        renderTreeAndTabs();
        return;
      }
      const btn = e.target.closest("[data-path]");
      if (btn) openFile(btn.dataset.path);
    });

    els.ideTabsStrip?.addEventListener("click", (e) => {
      const closeBtn = e.target.closest("[data-close-tab]");
      if (closeBtn) {
        e.stopPropagation();
        const tp = closeBtn.dataset.closeTab;
        state.openTabs = state.openTabs.filter((p) => p !== tp);
        if (state.activePath === tp) {
          state.activePath = state.openTabs[state.openTabs.length - 1] || "";
          if (state.activePath) openFile(state.activePath);
          else setEditorValue("", "", false);
        }
        renderTreeAndTabs();
        return;
      }
      const tab = e.target.closest("[data-tab-path]");
      if (tab) openFile(tab.dataset.tabPath);
    });

    els.btnIdeSave?.addEventListener("click", () => saveActiveFile());
    els.btnIdeRun?.addEventListener("click", () => runActive());
    els.btnIdeClearTerm?.addEventListener("click", () => {
      if (els.ideTermOut) els.ideTermOut.textContent = "";
    });

    els.btnIdeNewFile?.addEventListener("click", async () => {
      const name = window.prompt("Tên tệp mới (ví dụ: src/app.py, utils.js, page.html):");
      if (!name || !name.trim()) return;
      await openCodeFromChat("", extToLang(name), name.trim());
    });

    els.ideNewFolderBtn?.addEventListener("click", async () => {
      const dir = window.prompt("Tên thư mục mới (ví dụ: src/components):");
      if (!dir || !dir.trim()) return;
      try {
        const r = await fetch(`/api/workspace/${encodeURIComponent(state.wsId)}/mkdir`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ path: dir.trim() }),
        });
        const j = await r.json();
        if (!r.ok || !j.ok) {
          callbacks.toast(j.error || "Không tạo được thư mục", "err");
          return;
        }
        applyFilesPayload(j);
        renderTreeAndTabs();
        callbacks.toast(`Đã tạo thư mục ${j.path || dir.trim()}`, "ok");
      } catch {
        callbacks.toast("Lỗi kết nối khi tạo thư mục", "err");
      }
    });

    els.ideUploadBtn?.addEventListener("click", () => els.ideUploadInput?.click());
    els.ideUploadInput?.addEventListener("change", async () => {
      await handleIdeUploadFiles(els.ideUploadInput.files);
      els.ideUploadInput.value = "";
    });

    if (els.ideBodyDropZone) {
      let ideDrag = 0;
      els.ideBodyDropZone.addEventListener("dragenter", (e) => {
        if (!e.dataTransfer || !Array.from(e.dataTransfer.types || []).includes("Files")) return;
        e.preventDefault();
        ideDrag += 1;
        els.ideBodyDropZone.classList.add("is-dragover");
      });
      els.ideBodyDropZone.addEventListener("dragover", (e) => {
        if (!e.dataTransfer || !Array.from(e.dataTransfer.types || []).includes("Files")) return;
        e.preventDefault();
      });
      els.ideBodyDropZone.addEventListener("dragleave", () => {
        ideDrag = Math.max(0, ideDrag - 1);
        if (ideDrag === 0) els.ideBodyDropZone.classList.remove("is-dragover");
      });
      els.ideBodyDropZone.addEventListener("drop", async (e) => {
        e.preventDefault();
        ideDrag = 0;
        els.ideBodyDropZone.classList.remove("is-dragover");
        if (e.dataTransfer?.files?.length) {
          await handleIdeUploadFiles(e.dataTransfer.files);
        }
      });
    }

    els.ideRenameBtn?.addEventListener("click", async () => {
      if (!state.activePath) return;
      const nextPath = window.prompt("Đổi tên / chuyển đường dẫn mới:", state.activePath);
      if (!nextPath || !nextPath.trim() || nextPath.trim() === state.activePath) return;
      try {
        const r = await fetch(`/api/workspace/${encodeURIComponent(state.wsId)}/rename`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ old_path: state.activePath, new_path: nextPath.trim() }),
        });
        const j = await r.json();
        if (!r.ok || !j.ok) {
          callbacks.toast(j.error || "Không đổi tên được tệp", "err");
          return;
        }
        const oldPath = state.activePath;
        const newPath = j.new_path || nextPath.trim();
        state.buffers.delete(oldPath);
        state.openTabs = state.openTabs.map((p) => (p === oldPath ? newPath : p));
        state.activePath = newPath;
        applyFilesPayload(j);
        await openFile(newPath);
        callbacks.toast(`Đã đổi tên thành ${newPath}`, "ok");
      } catch {
        callbacks.toast("Lỗi kết nối khi đổi tên tệp", "err");
      }
    });

    els.ideDownloadBtn?.addEventListener("click", () => {
      if (!state.activePath) return;
      window.open(`/api/workspace/${encodeURIComponent(state.wsId)}/download?path=${encodeURIComponent(state.activePath)}`, "_blank", "noopener");
    });

    els.ideArchiveBtn?.addEventListener("click", async () => {
      const defName = `${state.wsId}.zip`;
      const outPath = window.prompt("Tên tệp nén (.zip hoặc .tar.gz):", defName);
      if (!outPath || !outPath.trim()) return;
      const fmt = outPath.trim().toLowerCase().endsWith(".tar.gz") ? "tar.gz" : "zip";
      const paths = state.files.map((f) => f.path).filter((p) => p !== outPath.trim());
      try {
        const r = await fetch(`/api/workspace/${encodeURIComponent(state.wsId)}/archive`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ paths, output_path: outPath.trim(), fmt }),
        });
        const j = await r.json();
        if (!r.ok || !j.ok) {
          callbacks.toast(j.error || "Nén tệp thất bại", "err");
          return;
        }
        applyFilesPayload(j);
        renderTreeAndTabs();
        callbacks.toast(`Đã nén ${j.path || outPath.trim()}`, "ok");
      } catch {
        callbacks.toast("Lỗi kết nối khi nén tệp", "err");
      }
    });

    els.ideExtractBtn?.addEventListener("click", async () => {
      if (!state.activePath) return;
      const dest = window.prompt("Giải nén vào thư mục (để trống nếu giải nén tại gốc):", "");
      if (dest === null) return;
      try {
        const r = await fetch(`/api/workspace/${encodeURIComponent(state.wsId)}/extract`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ archive_path: state.activePath, dest_dir: dest.trim() }),
        });
        const j = await r.json();
        if (!r.ok || !j.ok) {
          callbacks.toast(j.error || "Giải nén thất bại", "err");
          return;
        }
        applyFilesPayload(j);
        renderTreeAndTabs();
        callbacks.toast(`Đã giải nén ${j.count || 0} tệp`, "ok");
      } catch {
        callbacks.toast("Lỗi kết nối khi giải nén", "err");
      }
    });

    els.ideConvertBtn?.addEventListener("click", async () => {
      if (!state.activePath) return;
      try {
        const r = await fetch(`/api/workspace/${encodeURIComponent(state.wsId)}/convert`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ path: state.activePath }),
        });
        const j = await r.json();
        if (!r.ok || !j.ok) {
          callbacks.toast(j.error || "Không chuyển đổi được tài liệu", "err");
          return;
        }
        const mdPath = `${state.activePath}.md`;
        state.buffers.set(mdPath, { content: j.markdown || "", dirty: true, readonly: false });
        await openFile(mdPath);
        callbacks.toast(`Đã chuyển sang Markdown (${j.engine || "fallback"})`, "ok");
      } catch {
        callbacks.toast("Lỗi kết nối khi chuyển đổi tài liệu", "err");
      }
    });

    els.btnIdeDelete?.addEventListener("click", async () => {
      if (!state.activePath) return;
      const r = await fetch(`/api/workspace/${encodeURIComponent(state.wsId)}/file?path=${encodeURIComponent(state.activePath)}`, { method: "DELETE" });
      if (r.ok) {
        state.buffers.delete(state.activePath);
        state.openTabs = state.openTabs.filter((p) => p !== state.activePath);
        state.activePath = state.openTabs[0] || "";
        await refreshFiles(state.activePath);
        if (!state.activePath) setEditorValue("", "", false);
        callbacks.toast("Đã xóa tệp khỏi workspace", "info");
      }
    });

    els.ideSearchToggleBtn?.addEventListener("click", () => toggleSearchPanel());
    els.ideSearchCloseBtn?.addEventListener("click", () => toggleSearchPanel(false));
    els.ideSearchForm?.addEventListener("submit", (e) => {
      e.preventDefault();
      runWorkspaceSearch();
    });
    els.ideSearchResults?.addEventListener("click", async (e) => {
      const hit = e.target.closest("[data-hit-path]");
      if (!hit) return;
      await openFile(hit.dataset.hitPath, Number(hit.dataset.hitLine || 1));
    });

    els.btnIdeHistory?.addEventListener("click", async () => {
      if (!state.activePath || !els.ideHistoryBox) return;
      state.historyOpen = !state.historyOpen;
      els.ideHistoryBox.hidden = !state.historyOpen;
      if (!state.historyOpen) return;
      try {
        const r = await fetch(`/api/workspace/${encodeURIComponent(state.wsId)}/history?path=${encodeURIComponent(state.activePath)}`);
        const j = await r.json();
        const hist = j.history || [];
        const md = MD();
        const esc = md ? md.escapeHtml : (s) => String(s);
        els.ideHistoryBox.innerHTML = hist.length
          ? hist
              .slice()
              .reverse()
              .map((h, i) => {
                const revIdx = hist.length - 1 - i;
                return `<div class="ide-history-item">` +
                  `<span>Phiên bản #${revIdx + 1} (${new Date(h.ts * 1000).toLocaleTimeString()})</span>` +
                  `<div class="ide-actions-row">` +
                    `<button type="button" class="btn-mini" data-diff-rev="${revIdx}">Xem Diff</button>` +
                    `<button type="button" class="btn-mini" data-restore-rev="${revIdx}">Khôi phục</button>` +
                  `</div>` +
                `</div>`;
              })
              .join("") + `<div id="ideDiffContainer"></div>`
          : `<div class="ide-history-item">Chưa có lịch sử sửa tệp này.</div>`;

        els.ideHistoryBox.onclick = async (ev) => {
          const diffBtn = ev.target.closest("[data-diff-rev]");
          if (diffBtn) {
            const revIdx = Number(diffBtn.dataset.diffRev);
            const dr = await fetch(`/api/workspace/${encodeURIComponent(state.wsId)}/diff?path=${encodeURIComponent(state.activePath)}&rev=${revIdx}`);
            const dj = await dr.json();
            const container = els.ideHistoryBox.querySelector("#ideDiffContainer");
            if (container) {
              container.innerHTML = dj.ok
                ? `<div class="ide-diff-viewer">${renderDiffLines(dj.diff || "", esc)}</div>`
                : `<div class="chat-empty-note">${esc(dj.error || "Không tạo được diff")}</div>`;
            }
            return;
          }
          const restoreBtn = ev.target.closest("[data-restore-rev]");
          if (restoreBtn) {
            const revIdx = Number(restoreBtn.dataset.restoreRev);
            const rr = await fetch(`/api/workspace/${encodeURIComponent(state.wsId)}/restore`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ path: state.activePath, rev: revIdx }),
            });
            const rj = await rr.json();
            if (rr.ok && rj.ok) {
              applyFilesPayload(rj);
              state.buffers.delete(state.activePath);
              await openFile(state.activePath);
              els.ideHistoryBox.hidden = true;
              state.historyOpen = false;
              callbacks.toast(`Đã khôi phục phiên bản #${revIdx + 1}`, "ok");
            } else {
              callbacks.toast(rj.error || "Khôi phục thất bại", "err");
            }
          }
        };
      } catch {
        callbacks.toast("Không tải được lịch sử tệp", "err");
      }
    });

    els.ideTermForm?.addEventListener("submit", (e) => {
      e.preventDefault();
      const cmd = els.ideTermCmd?.value.trim();
      if (cmd) {
        els.ideTermCmd.value = "";
        runActive(cmd);
      }
    });

    els.ideTermCmd?.addEventListener("keydown", (e) => {
      if (!state.termHistory.length) return;
      if (e.key === "ArrowUp") {
        e.preventDefault();
        state.termHistIdx = Math.max(0, state.termHistIdx - 1);
        els.ideTermCmd.value = state.termHistory[state.termHistIdx] || "";
      } else if (e.key === "ArrowDown") {
        e.preventDefault();
        state.termHistIdx = Math.min(state.termHistory.length, state.termHistIdx + 1);
        els.ideTermCmd.value = state.termHistory[state.termHistIdx] || "";
      }
    });

    document.querySelectorAll(".ide-term-preset").forEach((btn) => {
      btn.addEventListener("click", () => {
        const cmd = btn.dataset.termCmd;
        if (cmd) runActive(cmd);
      });
    });

    els.wsSelect?.addEventListener("change", async () => {
      state.wsId = els.wsSelect.value || "default";
      state.openTabs = [];
      state.activePath = "";
      state.buffers.clear();
      state.collapsedDirs.clear();
      await refreshFiles();
      await loadPreview();
    });

    els.btnNewWorkspace?.addEventListener("click", async () => {
      const name = window.prompt("Tên workspace mới (chỉ chữ, số, _ hoặc -):");
      if (!name || !name.trim()) return;
      const r = await fetch("/api/workspaces", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: name.trim() }),
      });
      const j = await r.json();
      if (!r.ok || !j.ok) {
        callbacks.toast(j.error || "Không tạo được workspace", "err");
        return;
      }
      state.wsId = j.id;
      state.openTabs = [];
      state.activePath = "";
      state.buffers.clear();
      await refreshWorkspaces();
      await refreshFiles();
      await loadPreview();
    });

    els.btnExportZip?.addEventListener("click", () => {
      window.open(`/api/workspace/${encodeURIComponent(state.wsId)}/export.zip`, "_blank", "noopener");
    });

    els.btnCanvasReload?.addEventListener("click", loadPreview);
    els.canvasEntrySelect?.addEventListener("change", loadPreview);
    els.btnCanvasNewTab?.addEventListener("click", async () => {
      const entry = (els.canvasEntrySelect && els.canvasEntrySelect.value) || "index.html";
      try {
        const r = await fetch(`/api/workspace/${encodeURIComponent(state.wsId)}/preview?entry=${encodeURIComponent(entry)}`);
        const j = await r.json();
        if (!r.ok || !j.ok || !j.html) {
          callbacks.toast(j.error || "Chưa có HTML để tải", "err");
          return;
        }
        const blob = new Blob([j.html], { type: "text/html;charset=utf-8" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = "luuvan-canvas-preview.html";
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      } catch {
        callbacks.toast("Lỗi khi tải tệp HTML Canvas", "err");
      }
    });

    els.btnToggleConsole?.addEventListener("click", () => {
      if (els.canvasConsole) els.canvasConsole.hidden = !els.canvasConsole.hidden;
    });
    els.btnCanvasClearConsole?.addEventListener("click", () => {
      state.consoleLogs = [];
      state.errorCount = 0;
      renderConsole();
    });

    const sendFixPrompt = () => {
      const errs = state.consoleLogs.filter((c) => c.level === "error").map((c) => c.text).join("\n");
      const term = els.ideTermOut?.textContent || "";
      const prompt = `Sửa lỗi trong workspace \`${state.wsId}\` (tệp đang mở \`${state.activePath}\`) bằng \`ide_edit_file\` hoặc \`ide_write_file\` rồi chạy kiểm tra lại:\n\nLỗi console Canvas:\n${errs || "(không có)"}\n\nĐầu ra Terminal:\n${term.slice(0, 1800)}`;
      callbacks.askAiToFix(prompt);
    };
    els.btnIdeFixErr?.addEventListener("click", sendFixPrompt);
    els.btnCanvasFixErr?.addEventListener("click", sendFixPrompt);

    els.btnDevDesktop?.addEventListener("click", () => setDevice("desktop"));
    els.btnDevTablet?.addEventListener("click", () => setDevice("tablet"));
    els.btnDevMobile?.addEventListener("click", () => setDevice("mobile"));

    window.addEventListener("message", (ev) => {
      if (els.canvasFrame && ev.source !== els.canvasFrame.contentWindow) return;
      if (ev.data && ev.data.type === "luuvan-sandbox-console") {
        state.consoleLogs.push({ level: String(ev.data.level || "log"), text: String(ev.data.text || "") });
        if (state.consoleLogs.length > 80) state.consoleLogs.shift();
        if (ev.data.level === "error") {
          state.errorCount += 1;
          if (els.canvasConsole) els.canvasConsole.hidden = false;
        }
        renderConsole();
      }
    });
  }

  function init(opts = {}) {
    callbacks = { ...callbacks, ...opts };
    bindDom();
    initCodeMirror();
    bindEvents();
  }

  async function bootData() {
    await refreshWorkspaces();
    await refreshFiles();
    await loadPreview();
  }

  window.LuuVanIDE = {
    init,
    bootData,
    getWorkspaceId: () => state.wsId,
    refreshFiles,
    refreshEditor,
    uploadWorkspaceFile,
    toggleSearchPanel,
    openCodeFromChat,
    handleWorkspaceEvent,
    loadPreview,
    runActive,
  };
})();
