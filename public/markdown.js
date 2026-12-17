(() => {
  "use strict";

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function sanitizeUrl(rawUrl) {
    const val = String(rawUrl || "").trim();
    if (!/^https?:\/\//i.test(val)) return "";
    try {
      const parsed = new URL(val);
      if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return "";
      return parsed.href;
    } catch {
      return "";
    }
  }

  function sanitizeDownloadUrl(rawUrl) {
    const val = String(rawUrl || "").trim();
    if (!val) return "";
    if (val.startsWith("/api/workspace/")) return val;
    return sanitizeUrl(val);
  }

  function hostFromUrl(rawUrl) {
    try {
      return new URL(rawUrl).hostname.replace(/^www\./i, "");
    } catch {
      return "nguon";
    }
  }

  function formatBytes(bytes) {
    const n = Number(bytes || 0);
    if (!Number.isFinite(n) || n <= 0) return "0 B";
    if (n < 1024) return `${n} B`;
    if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
    return `${(n / (1024 * 1024)).toFixed(2)} MB`;
  }

  /* Lightweight XSS-Safe Syntax Highlighter (Token CSS Classes Only) */
  const LANG_KEYWORDS = {
    python: /\b(def|class|return|if|elif|else|for|while|in|import|from|as|try|except|finally|with|async|await|yield|lambda|None|True|False|and|or|not|pass|break|continue|raise|global|nonlocal|assert|del)\b/g,
    js: /\b(const|let|var|function|return|if|else|for|while|of|in|switch|case|break|continue|try|catch|finally|throw|async|await|class|extends|new|this|super|import|export|default|from|true|false|null|undefined|typeof|instanceof|void)\b/g,
    bash: /\b(if|then|else|fi|for|do|done|while|case|esac|export|local|return|exit|echo|cd|curl|python|python3|node|npm|pip|git|sudo|chmod|mkdir)\b/g,
    sql: /\b(SELECT|FROM|WHERE|JOIN|LEFT|RIGHT|INNER|OUTER|ON|GROUP|BY|ORDER|LIMIT|INSERT|INTO|VALUES|UPDATE|SET|DELETE|CREATE|TABLE|INDEX|AS|AND|OR|NOT|NULL|DISTINCT|COUNT|SUM|AVG|CASE|WHEN|THEN|ELSE|END)\b/gi,
    rust: /\b(fn|let|mut|pub|struct|enum|impl|trait|for|while|loop|if|else|match|return|use|mod|crate|async|await|move|ref|const|static|where|true|false|Some|None|Ok|Err)\b/g,
    cpp: /\b(auto|const|constexpr|class|struct|enum|namespace|using|template|typename|public|private|protected|virtual|override|return|if|else|for|while|switch|case|break|continue|new|delete|nullptr|true|false|void|int|long|double|float|bool|char|size_t)\b/g,
  };

  function normalizeLang(lang) {
    const l = String(lang || "").toLowerCase().trim();
    if (l === "py" || l === "python3") return "python";
    if (l === "javascript" || l === "ts" || l === "typescript" || l === "jsx" || l === "tsx") return "js";
    if (l === "sh" || l === "shell" || l === "zsh" || l === "powershell" || l === "ps1") return "bash";
    if (l === "rs") return "rust";
    if (l === "c" || l === "c++" || l === "cc" || l === "hpp" || l === "h") return "cpp";
    if (l === "html" || l === "htm" || l === "svg" || l === "xml") return "xml";
    return l;
  }

  function highlightCode(rawCode, lang) {
    const escaped = escapeHtml(rawCode);
    const norm = normalizeLang(lang);
    if (!norm || norm === "text" || norm === "plaintext") return escaped;

    const slots = [];
    const stash = (html) => {
      const idx = slots.length;
      slots.push(html);
      return `\u0001TOK${idx}\u0001`;
    };

    let work = escaped;

    if (norm === "python" || norm === "bash") {
      work = work.replace(/(^|\s)(#[^\n]*)/gm, (_, lead, com) => `${lead}${stash(`<span class="tok-com">${com}</span>`)}`);
    } else if (norm === "sql") {
      work = work.replace(/(--[^\n]*)/g, (com) => stash(`<span class="tok-com">${com}</span>`));
    } else if (norm === "xml") {
      work = work.replace(/(&lt;!--[\s\S]*?--&gt;)/g, (com) => stash(`<span class="tok-com">${com}</span>`));
      work = work.replace(/(&lt;\/?[A-Za-z][A-Za-z0-9-]*)/g, (tag) => stash(`<span class="tok-kw">${tag}</span>`));
    } else if (norm === "js" || norm === "rust" || norm === "cpp" || norm === "css") {
      work = work.replace(/(\/\/[^\n]*|\/\*[\s\S]*?\*\/)/g, (com) => stash(`<span class="tok-com">${com}</span>`));
    }

    work = work.replace(/(&quot;(?:\\.|[^&]|&(?!quot;))*?&quot;|&#39;(?:\\.|[^&]|&(?!#39;))*?&#39;)/g, (str) =>
      stash(`<span class="tok-str">${str}</span>`)
    );

    if (norm === "json") {
      work = work.replace(/\b(true|false|null)\b/g, (kw) => stash(`<span class="tok-kw">${kw}</span>`));
    } else if (LANG_KEYWORDS[norm]) {
      work = work.replace(LANG_KEYWORDS[norm], (kw) => stash(`<span class="tok-kw">${kw}</span>`));
    }

    work = work.replace(/\b([A-Za-z_][A-Za-z0-9_]*)(?=\s*\()/g, (fn) => stash(`<span class="tok-fn">${fn}</span>`));
    work = work.replace(/\b(\d+(?:\.\d+)?)\b/g, (num) => stash(`<span class="tok-num">${num}</span>`));

    return work.replace(/\u0001TOK(\d+)\u0001/g, (_, i) => slots[Number(i)]);
  }

  /* Inline Markdown Formatting (Strict XSS Escape First) */
  function formatInlineMarkdown(text) {
    const tokens = [];
    let work = String(text || "").replace(/`([^`\n]+)`/g, (_, code) => {
      const idx = tokens.length;
      tokens.push(`<code class="inline-code">${escapeHtml(code)}</code>`);
      return `\u0000CODE${idx}\u0000`;
    });

    work = escapeHtml(work);

    work = work.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, (_, label, rawUrl) => {
      const safe = sanitizeUrl(rawUrl.replace(/&amp;/g, "&"));
      if (!safe) return label;
      return `<a href="${escapeHtml(safe)}" target="_blank" rel="noopener noreferrer">${label}</a>`;
    });

    work = work.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    work = work.replace(/~~([^~]+)~~/g, "<del>$1</del>");
    work = work.replace(/(^|[\s(])\*([^*\n]+)\*(?=[\s).,!?:;]|$)/g, "$1<em>$2</em>");

    return work.replace(/\u0000CODE(\d+)\u0000/g, (_, i) => tokens[Number(i)]);
  }

  function renderMarkdown(rawText) {
    const src = String(rawText || "").replace(/\r\n/g, "\n");
    if (!src.trim()) return "";

    const codeBlocks = [];
    const withPlaceholders = src.replace(
      /```([A-Za-z0-9_+.-]*)\n([\s\S]*?)(?:```|$)/g,
      (_, lang, code) => {
        const idx = codeBlocks.length;
        const cleanLang = (lang || "text").trim();
        const trimmedCode = code.replace(/\n$/, "");
        const highlighted = highlightCode(trimmedCode, cleanLang);
        codeBlocks.push(
          `<div class="code-block">` +
            `<div class="code-head">` +
              `<span class="code-lang">${escapeHtml(cleanLang)}</span>` +
              `<div class="code-head-actions">` +
                `<button type="button" class="btn-mini btn-run-ide" data-lang="${escapeHtml(cleanLang)}">Chạy trong IDE</button>` +
                `<button type="button" class="btn-mini btn-copy-code">Sao chép</button>` +
              `</div>` +
            `</div>` +
            `<pre><code>${highlighted}</code></pre>` +
          `</div>`
        );
        return `\n\u0000BLOCK${idx}\u0000\n`;
      }
    );

    const lines = withPlaceholders.split("\n");
    const htmlParts = [];
    let i = 0;

    while (i < lines.length) {
      const trimmed = lines[i].trim();
      if (!trimmed) {
        i += 1;
        continue;
      }

      const blockMatch = /^\u0000BLOCK(\d+)\u0000$/.exec(trimmed);
      if (blockMatch) {
        htmlParts.push(codeBlocks[Number(blockMatch[1])]);
        i += 1;
        continue;
      }

      if (/^([-*_])\1{2,}$/.test(trimmed)) {
        htmlParts.push("<hr>");
        i += 1;
        continue;
      }

      if (/^#{1,4}\s+/.test(trimmed)) {
        const level = Math.min(4, Math.max(2, trimmed.match(/^#+/)[0].length));
        const content = trimmed.replace(/^#+\s+/, "");
        htmlParts.push(`<h${level}>${formatInlineMarkdown(content)}</h${level}>`);
        i += 1;
        continue;
      }

      if (trimmed.startsWith(">")) {
        const quoteLines = [];
        while (i < lines.length && lines[i].trim().startsWith(">")) {
          quoteLines.push(lines[i].trim().replace(/^>\s?/, ""));
          i += 1;
        }
        htmlParts.push(`<blockquote><p>${formatInlineMarkdown(quoteLines.join(" "))}</p></blockquote>`);
        continue;
      }

      if (
        trimmed.includes("|") &&
        i + 1 < lines.length &&
        /^\s*\|?[\s:-]+\|[\s|:-]*$/.test(lines[i + 1])
      ) {
        const parseRow = (row) =>
          row
            .trim()
            .replace(/^\|/, "")
            .replace(/\|$/, "")
            .split("|")
            .map((cell) => cell.trim());
        const headers = parseRow(trimmed);
        i += 2;
        const bodyRows = [];
        while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
          bodyRows.push(parseRow(lines[i]));
          i += 1;
        }
        const ths = headers.map((h) => `<th>${formatInlineMarkdown(h)}</th>`).join("");
        const trs = bodyRows
          .map(
            (r) =>
              `<tr>${headers
                .map((_, idx) => `<td>${formatInlineMarkdown(r[idx] || "")}</td>`)
                .join("")}</tr>`
          )
          .join("");
        htmlParts.push(`<div class="table-scroll"><table><thead><tr>${ths}</tr></thead><tbody>${trs}</tbody></table></div>`);
        continue;
      }

      if (/^[-*+]\s+/.test(trimmed)) {
        const items = [];
        while (i < lines.length) {
          const cur = lines[i].trim();
          if (/^[-*+]\s+/.test(cur)) {
            items.push(`<li>${formatInlineMarkdown(cur.replace(/^[-*+]\s+/, ""))}</li>`);
            i += 1;
            continue;
          }
          if (!cur) {
            let look = i + 1;
            while (look < lines.length && !lines[look].trim()) look += 1;
            if (look < lines.length && /^[-*+]\s+/.test(lines[look].trim())) {
              i = look;
              continue;
            }
          }
          break;
        }
        htmlParts.push(`<ul>${items.join("")}</ul>`);
        continue;
      }

      if (/^\d+\.\s+/.test(trimmed)) {
        const startNum = Number(/^(\d+)\.\s+/.exec(trimmed)[1]);
        const items = [];
        while (i < lines.length) {
          const cur = lines[i].trim();
          if (/^\d+\.\s+/.test(cur)) {
            items.push(`<li>${formatInlineMarkdown(cur.replace(/^\d+\.\s+/, ""))}</li>`);
            i += 1;
            continue;
          }
          if (!cur) {
            let look = i + 1;
            while (look < lines.length && !lines[look].trim()) look += 1;
            if (look < lines.length && /^\d+\.\s+/.test(lines[look].trim())) {
              i = look;
              continue;
            }
          }
          break;
        }
        const openOl = startNum !== 1 ? `<ol start="${startNum}">` : "<ol>";
        htmlParts.push(`${openOl}${items.join("")}</ol>`);
        continue;
      }

      const paraLines = [];
      while (
        i < lines.length &&
        lines[i].trim() &&
        !/^\u0000BLOCK(\d+)\u0000$/.test(lines[i].trim()) &&
        !/^#{1,4}\s+/.test(lines[i].trim()) &&
        !/^([-*_])\1{2,}$/.test(lines[i].trim()) &&
        !lines[i].trim().startsWith(">") &&
        !/^[-*+]\s+/.test(lines[i].trim()) &&
        !/^\d+\.\s+/.test(lines[i].trim())
      ) {
        paraLines.push(lines[i].trim());
        i += 1;
      }
      htmlParts.push(`<p>${formatInlineMarkdown(paraLines.join(" "))}</p>`);
    }

    return htmlParts.join("");
  }

  function splitThinkTags(content, explicitThinking) {
    let thinkText = explicitThinking || "";
    let answer = content || "";
    const openIdx = answer.indexOf("<think>");
    if (openIdx !== -1) {
      const closeIdx = answer.indexOf("</think>", openIdx + 7);
      if (closeIdx !== -1) {
        const inner = answer.slice(openIdx + 7, closeIdx);
        thinkText = thinkText ? `${thinkText}\n${inner}` : inner;
        answer = answer.slice(0, openIdx) + answer.slice(closeIdx + 8);
      } else {
        const inner = answer.slice(openIdx + 7);
        thinkText = thinkText ? `${thinkText}\n${inner}` : inner;
        answer = answer.slice(0, openIdx);
      }
    }
    return {
      thinking: thinkText.trim(),
      answer: answer.trimStart(),
    };
  }

  /* Agentic Tool Status Pills */
  function describeToolRun(toolCall) {
    const args = toolCall.args || {};
    if (toolCall.status === "running") {
      if (toolCall.tool === "web_search") {
        const q = args.query ? `: "${args.query}"` : "…";
        return `Đang tìm kiếm web${q}`;
      }
      if (toolCall.tool === "fetch_webpage") {
        const host = args.url ? hostFromUrl(args.url) : "trang web";
        return `Đang đọc trang ${host}…`;
      }
      if (toolCall.tool === "run_python") return "Đang chạy mã Python…";
      if (toolCall.tool === "get_current_time") return "Đang kiểm tra thời gian thực…";
      if (toolCall.tool === "ide_write_file") return `Đang ghi ${args.path || "tệp"} vào IDE…`;
      if (toolCall.tool === "ide_edit_file") return `Đang sửa ${args.path || "tệp"} trong IDE…`;
      if (toolCall.tool === "ide_read_file") return `Đang đọc ${args.path || "tệp"}…`;
      if (toolCall.tool === "ide_list_files") return "Đang kiểm tra tệp trong workspace…";
      if (toolCall.tool === "ide_run_command") return `Đang chạy ${args.entry || args.command || "sandbox"}…`;
      if (toolCall.tool === "ws_mkdir") return `Đang tạo thư mục ${args.path || ""}…`;
      if (toolCall.tool === "ws_rename") return `Đang đổi tên ${args.old_path || ""}…`;
      if (toolCall.tool === "ws_search_files") return `Đang tìm trong dự án: "${args.query || ""}"…`;
      if (toolCall.tool === "ws_compress") return `Đang nén ${args.output_path || "tệp"}…`;
      if (toolCall.tool === "ws_extract") return `Đang giải nén ${args.archive_path || "tệp"}…`;
      if (toolCall.tool === "ws_read_document") return `Đang đọc tài liệu ${args.path || ""}…`;
      if (toolCall.tool === "ws_send_file") return `Đang đính kèm ${args.path || "tệp"}…`;
      if (toolCall.tool === "browser_open") return `Đang mở trình duyệt: ${hostFromUrl(args.url || "")}…`;
      if (toolCall.tool === "browser_click") return "Đang bấm phần tử trên web…";
      if (toolCall.tool === "browser_type") return "Đang nhập liệu trên web…";
      if (toolCall.tool === "browser_select") return "Đang chọn giá trị trên web…";
      if (toolCall.tool === "browser_hover") return "Đang di chuột tới phần tử…";
      if (toolCall.tool === "browser_press_key") return `Đang nhấn phím ${args.key || ""}…`;
      if (toolCall.tool === "browser_scroll") return "Đang cuộn trang web…";
      if (toolCall.tool === "browser_wait") return "Đang chờ trang web cập nhật…";
      if (toolCall.tool === "browser_tabs") return "Đang chuyển tab trình duyệt…";
      if (toolCall.tool === "browser_back") return "Đang quay lại trang trước…";
      if (toolCall.tool === "browser_forward") return "Đang tiến tới trang sau…";
      if (toolCall.tool === "browser_reload") return "Đang tải lại trang web…";
      if (toolCall.tool === "browser_upload_file") return "Đang tải tệp lên trang web…";
      if (toolCall.tool === "browser_extract") return "Đang trích xuất dữ liệu trang web…";
      if (toolCall.tool === "browser_save_pdf") return "Đang lưu trang thành PDF…";
      if (toolCall.tool === "browser_eval_js") return "Đang kiểm tra trang web…";
      if (toolCall.tool === "browser_session") return "Đang cập nhật phiên trình duyệt…";
      if (toolCall.tool === "plan_update") return "Đang cập nhật kế hoạch Cowork…";
      if (toolCall.tool === "memory_save") return `Đang ghi nhớ: ${args.key || "dữ liệu"}…`;
      return `Đang chạy ${toolCall.tool}…`;
    }
    if (toolCall.summary) return toolCall.summary;
    return toolCall.ok ? `Hoàn tất ${toolCall.tool}` : `Lỗi ${toolCall.tool}`;
  }

  function renderToolTimeline(tools) {
    if (!Array.isArray(tools) || !tools.length) return "";
    const pills = tools
      .map((t) => {
        const isRunning = t.status === "running";
        const cls = isRunning ? "is-running" : t.ok ? "is-done" : "is-error";
        const icon = isRunning
          ? `<svg class="spin-svg" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" aria-hidden="true"><path d="M21 12a9 9 0 1 1-6.219-8.56"/></svg>`
          : t.ok
          ? `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>`
          : `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><line x1="15" y1="9" x2="9" y2="15"/><line x1="9" y1="9" x2="15" y2="15"/></svg>`;
        const msHtml =
          !isRunning && typeof t.duration_ms === "number"
            ? `<span class="tool-pill-ms num">${Math.round(t.duration_ms)}ms</span>`
            : "";
        return `<span class="tool-pill ${cls}">${icon}<span class="tool-pill-text">${escapeHtml(
          describeToolRun(t)
        )}</span>${msHtml}</span>`;
      })
      .join("");
    return `<div class="tool-timeline">${pills}</div>`;
  }

  /* Native Download Cards for file_attachment SSE events */
  function renderFileAttachments(files) {
    if (!Array.isArray(files) || !files.length) return "";
    const rows = files
      .map((f) => {
        const href = sanitizeDownloadUrl(f.download_url);
        if (!href) return "";
        const name = String(f.name || f.path || "tep");
        const subParts = [formatBytes(f.size)];
        if (f.caption) subParts.push(String(f.caption));
        return `<div class="file-attachment-row">` +
          `<div class="file-attachment-meta">` +
            `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>` +
            `<div class="file-attachment-text">` +
              `<span class="file-attachment-name">${escapeHtml(name)}</span>` +
              `<span class="file-attachment-sub">${escapeHtml(subParts.join(" / "))}</span>` +
            `</div>` +
          `</div>` +
          `<a class="file-attachment-dl" href="${escapeHtml(href)}" download="${escapeHtml(name)}">Tải xuống</a>` +
        `</div>`;
      })
      .filter(Boolean)
      .join("");
    return rows ? `<div class="file-attachments-list">${rows}</div>` : "";
  }

  /* Horizontal Source Citation Cards */
  function renderCitations(tools) {
    if (!Array.isArray(tools) || !tools.length) return "";
    const seen = new Set();
    const sources = [];
    for (const t of tools) {
      if (!Array.isArray(t.sources)) continue;
      for (const s of t.sources) {
        const safeUrl = sanitizeUrl(s && s.url);
        if (!safeUrl || seen.has(safeUrl)) continue;
        seen.add(safeUrl);
        sources.push({
          url: safeUrl,
          domain: String(s.domain || hostFromUrl(safeUrl)),
          title: String(s.title || hostFromUrl(safeUrl)),
          snippet: String(s.snippet || ""),
        });
      }
    }
    if (!sources.length) return "";

    const cards = sources
      .slice(0, 8)
      .map((s) => {
        const badgeChar = (s.domain.replace(/^www\./i, "")[0] || "W").toUpperCase();
        return `<a class="citation-card" href="${escapeHtml(
          s.url
        )}" target="_blank" rel="noopener noreferrer">` +
          `<span class="citation-head">` +
            `<span class="citation-domain-wrap">` +
              `<span class="citation-badge" aria-hidden="true">${escapeHtml(badgeChar)}</span>` +
              `<span class="citation-domain">${escapeHtml(s.domain)}</span>` +
            `</span>` +
            `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/></svg>` +
          `</span>` +
          `<span class="citation-title">${escapeHtml(s.title)}</span>` +
          (s.snippet ? `<span class="citation-snippet">${escapeHtml(s.snippet)}</span>` : "") +
        `</a>`;
      })
      .join("");
    return `<div class="citations-strip" aria-label="Nguồn trích dẫn web">${cards}</div>`;
  }

  /* Expandable Python Sandbox Execution Cards */
  function renderPythonCards(tools, openKeys, msgIdx) {
    if (!Array.isArray(tools) || !tools.length) return "";
    const pyRuns = tools.filter((t) => t.tool === "run_python" && t.status !== "running");
    if (!pyRuns.length) return "";

    return pyRuns
      .map((run, rIdx) => {
        const key = `py-${msgIdx}-${rIdx}`;
        const isOpen = openKeys.has(key);
        const codeText = run.args && run.args.code ? String(run.args.code) : "";
        const outText = run.output ? String(run.output) : "(Không có dữ liệu đầu ra)";
        const statusText = run.ok ? "Kết quả thực thi Python" : "Lỗi thực thi Python";
        const durText = typeof run.duration_ms === "number" ? ` (${Math.round(run.duration_ms)}ms)` : "";
        return `<div class="accordion-block${isOpen ? " is-open" : ""}" data-acc-key="${key}">` +
          `<button type="button" class="accordion-trigger" aria-expanded="${isOpen ? "true" : "false"}">` +
            `<span class="accordion-title-wrap">` +
              `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg>` +
              `<span>${escapeHtml(statusText + durText)}</span>` +
            `</span>` +
            `<svg class="accordion-chevron" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="6 9 12 15 18 9"/></svg>` +
          `</button>` +
          `<div class="accordion-body"><div class="accordion-inner"><div class="python-card-body">` +
            (codeText
              ? `<span class="python-io-label">Mã đã chạy</span><pre class="python-pre"><code>${highlightCode(codeText, "python")}</code></pre>`
              : "") +
            `<span class="python-io-label">Đầu ra chuẩn</span><pre class="python-pre"><code>${escapeHtml(outText)}</code></pre>` +
          `</div></div></div>` +
        `</div>`;
      })
      .join("");
  }

  /* Smooth Grid-Template-Rows Thinking Accordion */
  function renderThoughtAccordion(thinking, isStreaming, hasAnswer, thinkSeconds, openKeys, msgIdx) {
    if (!thinking) return "";
    const key = `think-${msgIdx}`;
    const autoOpen = isStreaming && !hasAnswer && !openKeys.has(`closed:${key}`);
    const isOpen = openKeys.has(key) || autoOpen;
    const secs = thinkSeconds > 0 ? ` (${thinkSeconds.toFixed(1)}s)` : "";
    const label = isStreaming && !hasAnswer ? `Đang suy luận…${secs}` : `Quá trình suy luận${secs}`;

    return `<div class="accordion-block${isOpen ? " is-open" : ""}" data-acc-key="${key}">` +
      `<button type="button" class="accordion-trigger" aria-expanded="${isOpen ? "true" : "false"}">` +
        `<span class="accordion-title-wrap">` +
          `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4M4.93 19.07l2.83-2.83M16.24 7.76l2.83-2.83"/></svg>` +
          `<span>${escapeHtml(label)}</span>` +
        `</span>` +
        `<svg class="accordion-chevron" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="6 9 12 15 18 9"/></svg>` +
      `</button>` +
      `<div class="accordion-body"><div class="accordion-inner">` +
        `<div class="thought-content">${escapeHtml(thinking)}</div>` +
      `</div></div>` +
    `</div>`;
  }

  window.LuuVanMarkdown = {
    escapeHtml,
    sanitizeUrl,
    formatBytes,
    highlightCode,
    renderMarkdown,
    splitThinkTags,
    renderToolTimeline,
    renderFileAttachments,
    renderCitations,
    renderPythonCards,
    renderThoughtAccordion,
  };
})();
