/* Shluz extras: WARP hop availability check button, full hop refresh,
 * and windowed rendering for the 1000+ node table (kills the UI lag).
 * Loaded from index.html after the main bundle; talks to the local API
 * with the same bearer token the React app uses.
 */
(function () {
  'use strict';

  var FIRST_PAGE = 150;
  var LIMIT_STEP = 200;
  var probeCache = null;

  function token() {
    var m = document.querySelector('meta[name="shluz-token"]');
    return m ? m.content : '';
  }

  function api(path, method, body) {
    var headers = { 'Content-Type': 'application/json' };
    var t = token();
    if (t) headers.Authorization = 'Bearer ' + t;
    return fetch(path, {
      method: method || 'GET',
      headers: headers,
      body: body === undefined ? undefined : JSON.stringify(body)
    }).then(function (res) {
      return res.text().then(function (text) {
        var data = null;
        try { data = text ? JSON.parse(text) : null; } catch (e) { data = null; }
        if (!res.ok) throw new Error((data && data.error) || ('HTTP ' + res.status));
        return data;
      });
    });
  }

  /* ---------------------------------------------------------------- helpers */

  function el(tag, css, text) {
    var node = document.createElement(tag);
    if (css) node.style.cssText = css;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function button(label, title) {
    var b = el('button', [
      'display:inline-flex', 'align-items:center', 'gap:6px',
      'padding:6px 12px', 'border-radius:10px', 'font-size:12px', 'font-weight:600',
      'background:rgba(255,255,255,.08)', 'border:1px solid rgba(255,255,255,.12)',
      'color:#F4F4F6', 'cursor:pointer', 'transition:background .15s'
    ].join(';'), label);
    if (title) b.title = title;
    b.addEventListener('mouseenter', function () { b.style.background = 'rgba(255,255,255,.16)'; });
    b.addEventListener('mouseleave', function () { b.style.background = 'rgba(255,255,255,.08)'; });
    return b;
  }

  function busy(isBusy) {
    document.documentElement.dataset.shluzExtraBusy = isBusy ? '1' : '';
  }

  /* ------------------------------------------- WARP hops: availability check */

  var hopsBar = null;
  var hopsResult = null;

  function renderHopsResult(payload) {
    probeCache = payload;
    if (!hopsResult || !document.body.contains(hopsResult)) {
      hopsResult = el('div', 'margin:8px 0 4px;font-size:12px;line-height:1.5;display:flex;flex-direction:column;gap:2px');
    }
    hopsResult.innerHTML = '';
    var head = el('div', 'opacity:.7;margin-bottom:4px',
      'Доступность хопов: ' + payload.alive + ' из ' + payload.total +
      (payload.checked_at ? ' · ' + payload.checked_at : ''));
    hopsResult.appendChild(head);
    (payload.hops || []).forEach(function (hop) {
      var ok = hop.ok;
      var row = el('div', 'display:flex;gap:8px;align-items:baseline');
      var dot = el('span', 'display:inline-block;width:7px;height:7px;border-radius:999px;flex:0 0 auto;' +
        'background:' + (ok ? '#34d399' : (hop.tcp ? '#f59e0b' : '#f87171')));
      var name = el('span', 'font-family:ui-monospace,monospace;font-size:11px;opacity:.9',
        (hop.scheme || 'http').toUpperCase() + ' ' + (hop.endpoint || hop.url));
      var state = el('span', 'opacity:.65;font-size:11px',
        ok ? (hop.latency_ms != null ? hop.latency_ms + ' ms' : 'отвечает')
           : (hop.tcp ? 'TCP открыт, но запрос не прошёл: ' + (hop.error || '')
                      : 'недоступен: ' + (hop.error || '')));
      row.appendChild(dot); row.appendChild(name); row.appendChild(state);
      hopsResult.appendChild(row);
    });
    if (hopsBar && hopsBar.parentElement && !hopsResult.parentElement) {
      hopsBar.parentElement.appendChild(hopsResult);
    }
  }

  function ensureHopsBar() {
    var refresh = null;
    var buttons = document.querySelectorAll('button');
    for (var i = 0; i < buttons.length; i++) {
      if ((buttons[i].textContent || '').trim().indexOf('Обновить хопы') === 0) { refresh = buttons[i]; break; }
    }
    if (!refresh) {
      if (hopsBar && !document.body.contains(hopsBar)) hopsBar = null;
      return;
    }
    if (hopsBar && document.body.contains(hopsBar)) return;

    hopsBar = el('div', 'display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:8px 0 2px');
    var checkBtn = button('Проверить доступность', 'Прозвонить каждый WARP-хоп: TCP + реальный запрос через него');
    var fullBtn = button('Полное обновление WARP', 'Пересобрать список хопов из всех источников и прозвонить их');

    checkBtn.addEventListener('click', function () {
      checkBtn.disabled = true;
      var old = checkBtn.textContent;
      checkBtn.textContent = 'Проверяю...';
      api('/api/hops/check', 'POST', {}).then(function (data) {
        renderHopsResult(data);
      }).catch(function (err) {
        renderHopsResult({ alive: 0, total: 0, hops: [], error: String(err.message || err) });
      }).then(function () {
        checkBtn.disabled = false;
        checkBtn.textContent = old;
      });
    });

    fullBtn.addEventListener('click', function () {
      fullBtn.disabled = true;
      var old = fullBtn.textContent;
      fullBtn.textContent = 'Обновляю WARP...';
      busy(true);
      api('/api/hops/refresh-all', 'POST', {}).catch(function () { /* the task reports through events */ })
        .then(function () {
          var deadline = Date.now() + 120000;
          function wait() {
            api('/api/state').then(function (st) {
              if ((st && st.busy) && Date.now() < deadline) { setTimeout(wait, 1500); return; }
              fullBtn.disabled = false;
              fullBtn.textContent = old;
              busy(false);
              return api('/api/hops/check', 'POST', {}).then(renderHopsResult);
            }).catch(function () {
              fullBtn.disabled = false; fullBtn.textContent = old; busy(false);
            });
          }
          setTimeout(wait, 1200);
        });
    });

    refresh.parentElement.appendChild(hopsBar);
    hopsBar.appendChild(checkBtn);
    hopsBar.appendChild(fullBtn);
    if (probeCache) renderHopsResult(probeCache);
  }

  /* ------------------------------------ servers page: window the node table */

  var windowLimit = FIRST_PAGE;
  var lastApplied = { rows: null, limit: 0 };

  function applyWindow() {
    var tables = document.querySelectorAll('table');
    var table = null;
    for (var t = 0; t < tables.length; t++) {
      var tb = tables[t].tBodies && tables[t].tBodies[0];
      if (tb && tb.rows.length > 300) { table = tables[t]; break; }
    }
    var foot = document.getElementById('shluz-extra-more');
    if (!table) {
      if (foot) foot.remove();
      lastApplied = { rows: null, limit: 0 };
      return;
    }
    var body = table.tBodies[0];
    var rows = body.rows;
    if (lastApplied.rows === rows && lastApplied.limit === windowLimit) return;
    lastApplied = { rows: rows, limit: windowLimit };

    var shown = Math.min(windowLimit, rows.length);
    for (var i = 0; i < rows.length; i++) {
      var want = i < shown ? '' : 'none';
      if (rows[i].style.display !== want) rows[i].style.display = want;
    }

    if (shown >= rows.length) {
      if (foot) foot.remove();
      return;
    }
    if (!foot) {
      foot = el('div', 'display:flex;align-items:center;gap:10px;padding:10px 2px');
      foot.id = 'shluz-extra-more';
      var card = table.closest('section') || table.parentElement;
      card.appendChild(foot);
    }
    foot.innerHTML = '';
    var more = button('Показать ещё ' + Math.min(LIMIT_STEP, rows.length - shown),
      'Остальные узлы не рисуются, чтобы список не тормозил');
    more.addEventListener('click', function () {
      windowLimit += LIMIT_STEP;
      applyWindow();
    });
    var info = el('span', 'font-size:11px;opacity:.6', 'показано ' + shown + ' из ' + rows.length);
    foot.appendChild(more);
    foot.appendChild(info);
  }

  /* ---------------------------------------------------------------- wiring */

  var scheduled = false;
  function schedule() {
    if (scheduled) return;
    scheduled = true;
    setTimeout(function () {
      scheduled = false;
      try { ensureHopsBar(); } catch (e) { /* ignore */ }
      try { applyWindow(); } catch (e) { /* ignore */ }
    }, 120);
  }

  var observer = new MutationObserver(schedule);
  function start() {
    observer.observe(document.body, { childList: true, subtree: true });
    var inputWatcher = function (ev) {
      var t = ev.target;
      if (t && t.tagName === 'INPUT' && t.placeholder && t.placeholder.indexOf('Поиск') === 0) {
        windowLimit = FIRST_PAGE; lastApplied = { rows: null, limit: 0 };
        setTimeout(applyWindow, 250);
      }
    };
    document.addEventListener('input', inputWatcher, true);
    schedule();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start);
  } else {
    start();
  }
})();
