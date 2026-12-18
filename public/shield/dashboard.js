/* Roloc Context Shield — safe DOM controller (no untrusted innerHTML) */
'use strict';

(function () {
  var state = {
    selectedSid: new URLSearchParams(window.location.search).get('session') || '',
    sessions: []
  };

  function byId(id) {
    return document.getElementById(id);
  }

  function clearNode(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function setVisible(node, show) {
    if (!node) return;
    if (show) node.classList.remove('hidden');
    else node.classList.add('hidden');
  }

  function showGlobalError(msg) {
    var box = byId('globalError');
    if (!msg) {
      setVisible(box, false);
      box.textContent = '';
      return;
    }
    box.textContent = msg;
    setVisible(box, true);
  }

  function fmtInt(n) {
    return Number(n || 0).toLocaleString('en-US');
  }

  function fetchJson(url, opts) {
    var reqOpts = Object.assign({ credentials: 'same-origin' }, opts || {});
    return fetch(url, reqOpts).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (data) {
        if (res.status === 401) {
          throw new Error('Phiên đăng nhập chưa mở khóa. Vui lòng đăng nhập tại Roloc AI (/) trước.');
        }
        if (!res.ok) {
          throw new Error(data.error || ('HTTP ' + res.status));
        }
        return data;
      });
    });
  }

  function loadHealth() {
    return fetchJson('/api/shield/health').then(function (data) {
      var tracker = data.tracker || {};
      var stats = data.stats || {};
      var activeModel = tracker.active_model || 'auto';
      var known = tracker.known_models || {};
      var nCtx = tracker.active_n_ctx || known[String(activeModel).toLowerCase()] || (String(activeModel).toLowerCase().indexOf('qwen') >= 0 ? 65536 : 24576);
      byId('statModel').textContent = activeModel;
      byId('statNCtx').textContent = fmtInt(nCtx);
      byId('statCompactions').textContent = fmtInt(stats.compactions || 0);
      byId('statOverflows').textContent = fmtInt(stats.overflow_saves || 0);
      byId('upstreamReadout').textContent = 'Server GPU | ' + fmtInt(stats.artifacts || 0) + ' bản sao nguyên văn trong Vault';
    });
  }

  function renderSessions() {
    var loading = byId('sessionsLoading');
    var empty = byId('sessionsEmpty');
    var wrap = byId('sessionsTableWrap');
    var tbody = byId('sessionsTbody');
    setVisible(loading, false);
    byId('sessionCount').textContent = state.sessions.length + ' phiên';

    if (!state.sessions.length) {
      setVisible(empty, true);
      setVisible(wrap, false);
      return;
    }
    setVisible(empty, false);
    setVisible(wrap, true);
    clearNode(tbody);

    state.sessions.forEach(function (sess) {
      var tr = document.createElement('tr');
      if (sess.session_id === state.selectedSid) {
        tr.className = 'session-row-active';
      }

      var tdId = document.createElement('td');
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'session-btn';
      btn.textContent = sess.session_id;
      btn.addEventListener('click', function () {
        selectSession(sess.session_id);
      });
      tdId.appendChild(btn);

      var tdCtx = document.createElement('td');
      tdCtx.textContent = fmtInt(sess.n_ctx || 24576);

      var tdCmp = document.createElement('td');
      tdCmp.textContent = fmtInt(sess.compactions || 0);

      tr.appendChild(tdId);
      tr.appendChild(tdCtx);
      tr.appendChild(tdCmp);
      tbody.appendChild(tr);
    });
  }

  function loadSessions() {
    return fetchJson('/api/shield/sessions').then(function (data) {
      state.sessions = data.sessions || [];
      renderSessions();
      if (state.selectedSid) {
        var exists = state.sessions.some(function (s) { return s.session_id === state.selectedSid; });
        if (exists) return loadSessionDetail(state.selectedSid);
      } else if (state.sessions.length) {
        return selectSession(state.sessions[0].session_id);
      }
      return null;
    });
  }

  function selectSession(sid) {
    state.selectedSid = sid;
    var url = new URL(window.location.href);
    url.searchParams.set('session', sid);
    window.history.replaceState({}, '', url.toString());
    renderSessions();
    return loadSessionDetail(sid);
  }

  function renderAnchors(sid, anchors) {
    var list = byId('anchorsList');
    clearNode(list);
    byId('anchorCount').textContent = anchors.length + ' mục';
    if (!anchors.length) {
      var emptyLi = document.createElement('li');
      emptyLi.className = 'muted-note';
      emptyLi.textContent = 'Chưa có ràng buộc hoặc neo dữ liệu tự động nào.';
      list.appendChild(emptyLi);
      return;
    }

    anchors.forEach(function (a) {
      var li = document.createElement('li');
      li.className = 'item-row';

      var main = document.createElement('div');
      main.className = 'item-main';
      var tag = document.createElement('span');
      tag.className = 'item-meta';
      tag.textContent = (a.pinned ? 'Ghim ' : '') + '[' + a.category + ']';
      var txt = document.createElement('span');
      txt.className = 'item-text';
      txt.textContent = a.text;
      main.appendChild(tag);
      main.appendChild(txt);

      var del = document.createElement('button');
      del.type = 'button';
      del.className = 'btn btn-danger-ghost';
      del.textContent = 'Gỡ';
      del.addEventListener('click', function () {
        del.disabled = true;
        fetchJson('/api/shield/sessions/' + encodeURIComponent(sid) + '/anchors/' + a.id, { method: 'DELETE' })
          .then(function () { return loadSessionDetail(sid); })
          .catch(function (err) { showGlobalError(err.message); });
      });

      li.appendChild(main);
      li.appendChild(del);
      list.appendChild(li);
    });
  }

  function openArtifact(aid) {
    var viewer = byId('artifactViewer');
    fetchJson('/api/shield/artifacts/' + encodeURIComponent(aid))
      .then(function (art) {
        viewer.textContent = '[' + art.artifact_id + ' | ' + art.label + ' | ' + fmtInt(art.byte_len) + ' bytes]\n\n' + (art.content || '');
        setVisible(viewer, true);
      })
      .catch(function (err) {
        showGlobalError(err.message);
      });
  }

  function renderArtifacts(artifacts) {
    var list = byId('artifactsList');
    clearNode(list);
    byId('artifactCount').textContent = artifacts.length + ' tệp lưu trữ';
    artifacts.slice(0, 12).forEach(function (art) {
      var li = document.createElement('li');
      li.className = 'item-row';

      var main = document.createElement('div');
      main.className = 'item-main';
      var tag = document.createElement('span');
      tag.className = 'item-meta';
      tag.textContent = art.artifact_id;
      var txt = document.createElement('span');
      txt.className = 'item-text';
      txt.textContent = art.label + ' (' + fmtInt(art.byte_len) + 'B)';
      main.appendChild(tag);
      main.appendChild(txt);

      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'btn';
      btn.textContent = 'Xem nguyên văn';
      btn.addEventListener('click', function () {
        openArtifact(art.artifact_id);
      });

      li.appendChild(main);
      li.appendChild(btn);
      list.appendChild(li);
    });
  }

  function loadSessionDetail(sid) {
    setVisible(byId('artifactViewer'), false);
    clearNode(byId('searchResults'));
    return fetchJson('/api/shield/sessions/' + encodeURIComponent(sid)).then(function (detail) {
      var sess = detail.session;
      setVisible(byId('detailEmpty'), false);
      setVisible(byId('detailContent'), true);

      var exp = byId('btnExportMd');
      exp.href = '/api/shield/sessions/' + encodeURIComponent(sid) + '/export';
      setVisible(exp, true);
      byId('btnExportHeader').href = exp.href;

      byId('activeSessionTitle').textContent = sess.session_id;
      var cps = detail.checkpoints || [];
      var ratio = 0.08;
      if (cps.length && sess.n_ctx > 0) {
        ratio = Math.min(1, Math.max(0.05, Number(cps[0].after_tokens || 0) / Number(sess.n_ctx)));
        byId('activeBudgetText').textContent = fmtInt(cps[0].after_tokens) + ' / ' + fmtInt(sess.n_ctx) + ' tokens';
      } else {
        byId('activeBudgetText').textContent = 'Cửa sổ tối đa ' + fmtInt(sess.n_ctx) + ' tokens';
      }
      byId('budgetFill').style.transform = 'scaleX(' + ratio.toFixed(3) + ')';

      renderAnchors(sid, detail.anchors || []);
      renderArtifacts(detail.artifacts || []);
    });
  }

  function wireEvents() {
    byId('btnRefresh').addEventListener('click', refreshAll);

    byId('pinForm').addEventListener('submit', function (ev) {
      ev.preventDefault();
      if (!state.selectedSid) return;
      var textEl = byId('pinText');
      var catEl = byId('pinCategory');
      var fb = byId('pinFeedback');
      var val = textEl.value.trim();
      if (!val) return;
      byId('btnPinSubmit').disabled = true;
      fetchJson('/api/shield/sessions/' + encodeURIComponent(state.selectedSid) + '/pin', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: val, category: catEl.value })
      }).then(function () {
        textEl.value = '';
        fb.textContent = 'Đã ghim vào sổ tay phiên.';
        return loadSessionDetail(state.selectedSid);
      }).catch(function (err) {
        fb.textContent = 'Lỗi: ' + err.message;
      }).finally(function () {
        byId('btnPinSubmit').disabled = false;
      });
    });

    byId('searchForm').addEventListener('submit', function (ev) {
      ev.preventDefault();
      if (!state.selectedSid) return;
      var q = byId('searchQuery').value.trim();
      if (!q) return;
      var out = byId('searchResults');
      clearNode(out);
      fetchJson('/api/shield/sessions/' + encodeURIComponent(state.selectedSid) + '/search?q=' + encodeURIComponent(q))
        .then(function (data) {
          var hits = data.results || [];
          if (!hits.length) {
            var none = document.createElement('li');
            none.className = 'muted-note';
            none.textContent = 'Không tìm thấy đoạn khớp trong vault FTS5.';
            out.appendChild(none);
            return;
          }
          hits.forEach(function (hit) {
            var li = document.createElement('li');
            li.className = 'item-row';
            var main = document.createElement('div');
            main.className = 'item-main';
            var tag = document.createElement('span');
            tag.className = 'item-meta';
            tag.textContent = hit.ref_id + ' [' + hit.title + ']';
            var txt = document.createElement('span');
            txt.className = 'item-text';
            txt.textContent = hit.match_snippet || '';
            main.appendChild(tag);
            main.appendChild(txt);
            li.appendChild(main);
            if (String(hit.ref_id).indexOf('ctx_art_') === 0) {
              var openBtn = document.createElement('button');
              openBtn.type = 'button';
              openBtn.className = 'btn';
              openBtn.textContent = 'Mở bản đầy đủ';
              openBtn.addEventListener('click', function () { openArtifact(hit.ref_id); });
              li.appendChild(openBtn);
            }
            out.appendChild(li);
          });
        })
        .catch(function (err) {
          showGlobalError(err.message);
        });
    });
  }

  function refreshAll() {
    showGlobalError('');
    Promise.all([loadHealth(), loadSessions()]).catch(function (err) {
      setVisible(byId('sessionsLoading'), false);
      showGlobalError('Không tải được trạng thái shield cục bộ: ' + err.message);
    });
  }

  wireEvents();
  refreshAll();
})();
