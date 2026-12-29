/* ==========================================================================
   AI热榜 (aihot.bt199.com) — Shared Client Runtime
   - Adaptive Dark/Light Theme Toggle (meta[name="color-scheme"])
   - Responsive Navbar (ResizeObserver + Popover fallback)
   - Global Command Palette (<dialog> + IME-safe Enter + light-dismiss fallback)
   - Shared Async Search Index Loader & Directory Filter/Sort Engine
   ========================================================================== */
(function () {
  'use strict';

  const ROOT_BASE = document.documentElement.dataset.baseUrl || '/';
  const SEARCH_INDEX_URL = document.documentElement.dataset.searchIndexUrl || (ROOT_BASE + 'search-index.json');
  const SEARCH_PAGE_URL = document.documentElement.dataset.searchPageUrl || (ROOT_BASE + 'search/');
  const TOOLS_BASE_URL = document.documentElement.dataset.toolsBaseUrl || (ROOT_BASE + 'tools/');
  const NEWS_BASE_URL = document.documentElement.dataset.newsBaseUrl || (ROOT_BASE + 'news/');

  const HISTORY_KEY = 'aihot_search_history';
  const THEME_KEY = 'color-scheme';

  /* ---------- Utilities ---------- */
  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function highlight(text, query) {
    const safe = esc(text);
    const q = String(query || '').trim();
    if (!q) return safe;
    const escapedQ = q.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    try {
      return safe.replace(new RegExp('(' + escapedQ + ')', 'gi'), '<mark class="hl">$1</mark>');
    } catch (_) {
      return safe;
    }
  }

  function formatStars(n) {
    const num = Number(n);
    if (!Number.isFinite(num) || num <= 0) return '';
    if (num >= 100000) return Math.round(num / 1000) + 'K';
    if (num >= 1000) return (num / 1000).toFixed(1).replace(/\.0$/, '') + 'K';
    return String(num);
  }

  function isImeEnter(event) {
    return event.isComposing || event.keyCode === 229;
  }

  function getHistory() {
    try {
      const raw = JSON.parse(localStorage.getItem(HISTORY_KEY) || '[]');
      return Array.isArray(raw) ? raw.slice(0, 8) : [];
    } catch (_) {
      return [];
    }
  }

  function saveHistory(query) {
    const q = String(query || '').trim();
    if (!q) return;
    try {
      const next = [q].concat(getHistory().filter(function (x) { return x !== q; })).slice(0, 8);
      localStorage.setItem(HISTORY_KEY, JSON.stringify(next));
    } catch (_) {}
  }

  function clearHistory() {
    try {
      localStorage.removeItem(HISTORY_KEY);
    } catch (_) {}
  }

  function copyText(text, btn, statusEl) {
    const targetText = text || window.location.href;
    const onSuccess = function () {
      if (btn) {
        const orig = btn.dataset.origText || btn.textContent;
        btn.dataset.origText = orig;
        btn.textContent = '✓ 已复制';
        window.setTimeout(function () {
          btn.textContent = orig;
        }, 1800);
      }
      if (statusEl) {
        statusEl.textContent = '链接已复制到剪贴板';
      }
    };

    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(targetText).then(onSuccess).catch(function () {
        fallbackCopy(targetText, onSuccess);
      });
    } else {
      fallbackCopy(targetText, onSuccess);
    }
  }

  function fallbackCopy(text, cb) {
    try {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
      cb();
    } catch (_) {}
  }

  /* ---------- Shared Search Index Loader ---------- */
  let searchDataCache = {
    tools: [],
    models: [],
    models_curated: [],
    agents: [],
    providers: [],
    news: []
  };
  let searchIndexPromise = null;

  function ensureSearchIndex(customUrl) {
    if (!searchIndexPromise) {
      searchIndexPromise = fetch(customUrl || SEARCH_INDEX_URL)
        .then(function (r) {
          if (!r.ok) throw new Error('HTTP ' + r.status);
          return r.json();
        })
        .then(function (data) {
          searchDataCache = Object.assign(
            { tools: [], models: [], models_curated: [], agents: [], providers: [], news: [] },
            data || {}
          );
          return searchDataCache;
        })
        .catch(function (err) {
          console.warn('搜索索引加载失败:', err);
          return searchDataCache;
        });
    }
    return searchIndexPromise;
  }

  function scoreMatch(query, fields) {
    let score = 0;
    const q = query.toLowerCase();
    for (let i = 0; i < fields.length; i++) {
      const val = String(fields[i].text || '').toLowerCase();
      if (!val) continue;
      if (val === q) score += fields[i].weight * 2;
      else if (val.startsWith(q)) score += fields[i].weight * 1.5;
      else if (val.includes(q)) score += fields[i].weight;
    }
    return score;
  }

  function searchAllTypes(data, query, opts) {
    const q = String(query || '').trim().toLowerCase();
    const out = { tools: [], models: [], agents: [], providers: [], news: [] };
    if (!q || !data) return out;
    const limitPerType = (opts && opts.limitPerType) || 100;

    // Tools -> internal /tools/<id>/
    (data.tools || []).forEach(function (t) {
      const tagsStr = Array.isArray(t.tags) ? t.tags.join(' ') : '';
      const score = scoreMatch(q, [
        { text: t.name, weight: 12 },
        { text: t.id, weight: 8 },
        { text: t.category, weight: 5 },
        { text: tagsStr, weight: 4 },
        { text: t.description, weight: 4 },
        { text: t.free_quota, weight: 3 },
        { text: t.pricing, weight: 2 }
      ]);
      if (score > 0) {
        out.tools.push({
          type: 'tool',
          name: t.name || t.id || '',
          sub: [t.category, t.description].filter(Boolean).join(' · '),
          meta: t.pricing || '',
          stars: t.stars || 0,
          url: t.id ? (TOOLS_BASE_URL + encodeURIComponent(t.id) + '/') : (t.url || '#'),
          external: !t.id,
          score: score,
          raw: t
        });
      }
    });

    // Models: combine models_curated (higher priority) + models (dedup by url/name)
    const seenModels = new Set();
    (data.models_curated || []).forEach(function (m) {
      const tagsStr = Array.isArray(m.tags) ? m.tags.join(' ') : '';
      const score = scoreMatch(q, [
        { text: m.name, weight: 14 },
        { text: m.provider, weight: 7 },
        { text: m.badge, weight: 5 },
        { text: m.why, weight: 4 },
        { text: m.category, weight: 3 },
        { text: tagsStr, weight: 3 }
      ]);
      if (score > 0) {
        const key = String(m.url || m.name || '').toLowerCase();
        seenModels.add(key);
        out.models.push({
          type: 'model',
          curated: true,
          name: m.name || '',
          sub: [m.provider, m.badge, m.why].filter(Boolean).join(' · '),
          meta: m.meta || m.pricing_display || '',
          likes: 999999,
          url: m.url || (ROOT_BASE + 'models/'),
          external: Boolean(m.url && /^https?:/.test(m.url)),
          score: score + 6,
          raw: m
        });
      }
    });

    (data.models || []).forEach(function (m) {
      const displayName = m.display_name || m.name || '';
      const key = String(m.url || displayName).toLowerCase();
      if (seenModels.has(key)) return;
      const score = scoreMatch(q, [
        { text: displayName, weight: 11 },
        { text: m.name, weight: 10 },
        { text: m.author, weight: 6 },
        { text: m.pipeline_tag, weight: 4 }
      ]);
      if (score > 0) {
        seenModels.add(key);
        out.models.push({
          type: 'model',
          curated: false,
          name: displayName,
          sub: [m.author, m.pipeline_tag].filter(Boolean).join(' · '),
          meta: m.likes ? ('♥ ' + formatStars(m.likes)) : '',
          likes: m.likes || 0,
          url: m.url || (ROOT_BASE + 'models/'),
          external: Boolean(m.url && /^https?:/.test(m.url)),
          score: score,
          raw: m
        });
      }
    });

    // Agents
    (data.agents || []).forEach(function (a) {
      const score = scoreMatch(q, [
        { text: a.name, weight: 12 },
        { text: a.type, weight: 5 },
        { text: a.description, weight: 4 },
        { text: a.pricing, weight: 2 }
      ]);
      if (score > 0) {
        out.agents.push({
          type: 'agent',
          name: a.name || '',
          sub: [a.type, a.description].filter(Boolean).join(' · '),
          meta: a.stars ? ('★ ' + formatStars(a.stars)) : (a.pricing || ''),
          stars: a.stars || 0,
          url: a.url || (ROOT_BASE + 'agents/'),
          external: Boolean(a.url && /^https?:/.test(a.url)),
          score: score,
          raw: a
        });
      }
    });

    // Providers
    (data.providers || []).forEach(function (p) {
      const modelsStr = Array.isArray(p.latest_models) ? p.latest_models.join(' ')
        : (Array.isArray(p.models) ? p.models.join(' ') : '');
      const score = scoreMatch(q, [
        { text: p.name, weight: 12 },
        { text: p.type, weight: 5 },
        { text: modelsStr, weight: 5 },
        { text: p.live_summary, weight: 4 },
        { text: p.pricing, weight: 2 }
      ]);
      if (score > 0) {
        out.providers.push({
          type: 'provider',
          name: p.name || '',
          sub: [p.type, p.live_summary || p.pricing].filter(Boolean).join(' · '),
          meta: p.pricing || '',
          url: p.url || (ROOT_BASE + 'providers/'),
          external: Boolean(p.url && /^https?:/.test(p.url)),
          score: score,
          raw: p
        });
      }
    });

    // News -> internal /news/<id>/ when id present
    (data.news || []).forEach(function (n) {
      const title = n.title_zh || n.title || '';
      const score = scoreMatch(q, [
        { text: title, weight: 12 },
        { text: n.title, weight: 10 },
        { text: n.ai_summary, weight: 5 },
        { text: n.summary, weight: 4 },
        { text: n.source, weight: 3 }
      ]);
      if (score > 0) {
        const published = String(n.published || '').replace('T', ' ').slice(0, 10);
        out.news.push({
          type: 'news',
          name: title,
          sub: n.ai_summary || n.summary || [n.source, published].filter(Boolean).join(' · '),
          meta: [n.source, published].filter(Boolean).join(' · '),
          published: n.published || '',
          url: n.id ? (NEWS_BASE_URL + encodeURIComponent(n.id) + '/') : (n.url || '#'),
          external: !n.id,
          score: score,
          raw: n
        });
      }
    });

    const sortBy = (opts && opts.sortBy) || 'relevance';
    const cmp = {
      relevance: function (a, b) { return b.score - a.score; },
      hot: function (a, b) {
        const scoreOf = (x) => (x.raw && (x.raw.heat_score || x.raw.rank_score || x.raw.provider_score)) || 0;
        return ((b.stars || b.likes || scoreOf(b)) - (a.stars || a.likes || scoreOf(a)))
          || String(b.published || '').localeCompare(String(a.published || ''))
          || (b.score - a.score);
      },
      time: function (a, b) {
        return String(b.published || '').localeCompare(String(a.published || ''))
          || (b.score - a.score);
      },
      name: function (a, b) { return String(a.name).localeCompare(String(b.name), 'zh-CN'); }
    }[sortBy] || function (a, b) { return b.score - a.score; };

    Object.keys(out).forEach(function (k) {
      out[k].sort(cmp);
      if (out[k].length > limitPerType) out[k] = out[k].slice(0, limitPerType);
    });

    return out;
  }

  /* ---------- Theme Toggle (Modern Web Guidance two-state pattern) ---------- */
  function initThemeToggle() {
    const meta = document.querySelector('meta[name="color-scheme"]');
    const toggleBtn = document.getElementById('themeToggle');
    if (!meta) return;

    const darkMq = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : { matches: true };

    function readStored() {
      try {
        const v = localStorage.getItem(THEME_KEY);
        return (v === 'light' || v === 'dark') ? v : null;
      } catch (_) {
        return null;
      }
    }

    function applyMeta(val) {
      meta.setAttribute('content', val === 'light' || val === 'dark' ? val : 'light dark');
    }

    if (toggleBtn) {
      toggleBtn.addEventListener('click', function () {
        const stored = readStored();
        const systemScheme = darkMq.matches ? 'dark' : 'light';
        const renderedScheme = stored || systemScheme;
        const target = renderedScheme === 'dark' ? 'light' : 'dark';

        if (target === systemScheme) {
          try { localStorage.removeItem(THEME_KEY); } catch (_) {}
          applyMeta(null);
        } else {
          try { localStorage.setItem(THEME_KEY, target); } catch (_) {}
          applyMeta(target);
        }
      });
    }

    window.addEventListener('storage', function (e) {
      if (e.key === THEME_KEY) {
        applyMeta(e.newValue);
      }
    });
  }

  /* ---------- Responsive Site Navigation (ResizeObserver + Popover) ---------- */
  function initNavbar() {
    const header = document.querySelector('.site-header');
    const inner = header && header.querySelector('.header-inner');
    const menu = document.getElementById('site-menu');
    const menuBtn = header && header.querySelector('.menu-button');
    if (!header || !inner || !menu || !menuBtn) return;

    const supportsPopover = Object.prototype.hasOwnProperty.call(HTMLElement.prototype, 'popover');
    if (!supportsPopover) {
      menuBtn.addEventListener('click', function () {
        const open = menu.classList.toggle(':popover-open');
        menuBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
      });
      document.addEventListener('click', function (e) {
        if (!menu.contains(e.target) && !menuBtn.contains(e.target)) {
          menu.classList.remove(':popover-open');
          menuBtn.setAttribute('aria-expanded', 'false');
        }
      });
    }

    let lastHeaderWidth = 0;

    function updateLayout(force) {
      const currentWidth = header.clientWidth;
      const isWideNow = header.classList.contains('is-wide');
      if (!force && !isWideNow && currentWidth <= lastHeaderWidth) {
        lastHeaderWidth = currentWidth;
        return;
      }
      lastHeaderWidth = currentWidth;

      let wasOpen = false;
      try {
        wasOpen = supportsPopover ? menu.matches(':popover-open') : menu.classList.contains(':popover-open');
      } catch (_) {}

      header.classList.add('is-measuring', 'is-wide');
      menu.removeAttribute('popover');

      const fits = inner.scrollWidth <= inner.clientWidth + 1;

      if (fits) {
        header.classList.add('is-wide');
        menu.removeAttribute('popover');
        menu.classList.remove(':popover-open');
        menuBtn.setAttribute('aria-expanded', 'false');
      } else {
        header.classList.remove('is-wide');
        menu.setAttribute('popover', 'auto');
        if (wasOpen) {
          if (supportsPopover) {
            try { menu.showPopover(); } catch (_) {}
          } else {
            menu.classList.add(':popover-open');
          }
        }
      }

      window.requestAnimationFrame(function () {
        header.classList.remove('is-measuring');
      });
    }

    updateLayout(true);

    if (typeof ResizeObserver !== 'undefined') {
      const ro = new ResizeObserver(function () {
        updateLayout(false);
      });
      ro.observe(header);
      ro.observe(menu);
    } else {
      window.addEventListener('resize', function () { updateLayout(true); });
    }
  }

  /* ---------- Global Command Palette (<dialog>) ---------- */
  function initCommandPalette() {
    const dialog = document.getElementById('cmdDialog');
    if (!dialog) return;

    const input = document.getElementById('cmdInput');
    const body = document.getElementById('cmdBody');
    const fullSearchLink = document.getElementById('cmdFullSearchLink');
    const tabs = Array.prototype.slice.call(dialog.querySelectorAll('.cmd-tab'));
    const closeBtn = document.getElementById('cmdCloseBtn');

    let activeType = 'all';
    let selectedIdx = -1;
    let debounceTimer = null;

    const QUICK_SHORTCUTS = [
      { icon: '🔥', title: '今日 AI 热榜', sub: '实时聚合行业头条与动态速览', url: ROOT_BASE },
      { icon: '🧠', title: '前沿大模型精选榜', sub: '通用、编程、多模态、生图、视频与开源旗舰', url: ROOT_BASE + 'models/' },
      { icon: '🛠️', title: 'AI 工具库', sub: '按分类、免费额度、开源与评分筛选实用工具', url: ROOT_BASE + 'tools/' },
      { icon: '🤖', title: 'AI Agent 导航', sub: '编程、自动化、研究与浏览器 Agent 榜单', url: ROOT_BASE + 'agents/' },
      { icon: '🏢', title: 'AI API 提供商', sub: '模型作者与聚合云平台能力对比', url: ROOT_BASE + 'providers/' },
      { icon: '⚔️', title: 'AI 工具并排对比', sub: '价格、免费额度、优缺点横向对比', url: ROOT_BASE + 'compare/' },
      { icon: '📰', title: 'AI 行业快讯', sub: '最新中文摘要与深度解读文章', url: ROOT_BASE + 'news/' }
    ];

    // Fallback light-dismiss when closedBy is unsupported (Modern Web Guidance dialog guide)
    if (!('closedBy' in HTMLDialogElement.prototype)) {
      const isOutside = function (e) {
        const r = dialog.getBoundingClientRect();
        return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
      };
      let pressedOutside = false;
      dialog.addEventListener('pointerdown', function (e) { pressedOutside = isOutside(e); });
      dialog.addEventListener('pointerup', function (e) {
        if (pressedOutside && isOutside(e)) dialog.close();
      });
    }

    function openPalette(prefill) {
      if (!dialog.open) {
        if (typeof dialog.showModal === 'function') {
          dialog.showModal();
        } else {
          dialog.setAttribute('open', '');
        }
      }
      ensureSearchIndex();
      if (typeof prefill === 'string') {
        input.value = prefill;
      }
      renderPalette();
      input.focus();
      input.select();
    }

    function setSelected(nextIndex) {
      const items = body.querySelectorAll('.cmd-item');
      if (!items.length) {
        selectedIdx = -1;
        return;
      }
      selectedIdx = ((nextIndex % items.length) + items.length) % items.length;
      items.forEach(function (el, idx) {
        el.classList.toggle('is-selected', idx === selectedIdx);
      });
      items[selectedIdx].scrollIntoView({ block: 'nearest' });
    }

    function renderGroup(label, icon, items, query) {
      if (!items.length) return '';
      let html = '<div class="cmd-group-label">' + esc(label) + ' (' + items.length + ')</div>';
      items.forEach(function (item) {
        const targetAttr = item.external ? ' target="_blank" rel="noopener noreferrer"' : '';
        html += '<a class="cmd-item" href="' + esc(item.url) + '"' + targetAttr + '>'
          + '<span class="cmd-item-icon" aria-hidden="true">' + icon + '</span>'
          + '<span class="cmd-item-main">'
          + '<span class="cmd-item-title">' + highlight(item.name, query) + '</span>'
          + (item.sub ? '<span class="cmd-item-sub">' + highlight(item.sub, query) + '</span>' : '')
          + '</span>'
          + (item.meta ? '<span class="pill">' + esc(item.meta) + '</span>' : '')
          + '</a>';
      });
      return html;
    }

    async function renderPalette() {
      const q = (input.value || '').trim();
      selectedIdx = -1;

      if (fullSearchLink) {
        fullSearchLink.href = q ? (SEARCH_PAGE_URL + '?q=' + encodeURIComponent(q)) : SEARCH_PAGE_URL;
      }

      if (!q) {
        const history = getHistory();
        let html = '';
        if (history.length) {
          html += '<div class="cmd-group-label">最近搜索</div>';
          history.slice(0, 4).forEach(function (h) {
            html += '<button type="button" class="cmd-item" style="width:100%;border:0;background:transparent;text-align:start;cursor:pointer" data-cmd-query="' + esc(h) + '">'
              + '<span class="cmd-item-icon" aria-hidden="true">🕐</span>'
              + '<span class="cmd-item-main"><span class="cmd-item-title">' + esc(h) + '</span></span>'
              + '</button>';
          });
        }
        html += '<div class="cmd-group-label">快速直达</div>';
        QUICK_SHORTCUTS.forEach(function (s) {
          html += '<a class="cmd-item" href="' + esc(s.url) + '">'
            + '<span class="cmd-item-icon" aria-hidden="true">' + s.icon + '</span>'
            + '<span class="cmd-item-main">'
            + '<span class="cmd-item-title">' + esc(s.title) + '</span>'
            + '<span class="cmd-item-sub">' + esc(s.sub) + '</span>'
            + '</span></a>';
        });
        body.innerHTML = html;
        return;
      }

      const data = await ensureSearchIndex();
      if ((input.value || '').trim() !== q) return;

      const res = searchAllTypes(data, q, { limitPerType: activeType === 'all' ? 5 : 18 });
      let html = '';
      if (activeType === 'all' || activeType === 'tool') html += renderGroup('AI 工具', '🛠️', res.tools, q);
      if (activeType === 'all' || activeType === 'model') html += renderGroup('AI 模型', '🧠', res.models, q);
      if (activeType === 'all' || activeType === 'agent') html += renderGroup('AI Agent', '🤖', res.agents, q);
      if (activeType === 'all' || activeType === 'provider') html += renderGroup('API 提供商', '🏢', res.providers, q);
      if (activeType === 'all' || activeType === 'news') html += renderGroup('AI 资讯', '📰', res.news, q);

      if (!html) {
        html = '<div style="padding:2rem 1rem;text-align:center;color:var(--ink-muted)">'
          + '未找到与「<strong>' + esc(q) + '</strong>」直接匹配的内容，按 Enter 前往完整搜索页试试。'
          + '</div>';
      }

      body.innerHTML = html;
    }

    document.querySelectorAll('[data-open-cmd]').forEach(function (btn) {
      btn.addEventListener('click', function () { openPalette(); });
    });

    if (closeBtn) {
      closeBtn.addEventListener('click', function () { dialog.close(); });
    }

    tabs.forEach(function (tab) {
      tab.addEventListener('click', function () {
        activeType = tab.dataset.cmdType || 'all';
        tabs.forEach(function (t) {
          t.setAttribute('aria-selected', t === tab ? 'true' : 'false');
        });
        renderPalette();
        input.focus();
      });
    });

    input.addEventListener('input', function () {
      window.clearTimeout(debounceTimer);
      debounceTimer = window.setTimeout(renderPalette, 120);
    });

    input.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        setSelected(selectedIdx + 1);
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        setSelected(selectedIdx <= 0 ? -1 : selectedIdx - 1);
      } else if (e.key === 'Enter') {
        if (isImeEnter(e)) return;
        e.preventDefault();
        const items = body.querySelectorAll('.cmd-item');
        if (selectedIdx >= 0 && items[selectedIdx]) {
          items[selectedIdx].click();
          return;
        }
        const q = (input.value || '').trim();
        if (q) {
          saveHistory(q);
          window.location.href = SEARCH_PAGE_URL + '?q=' + encodeURIComponent(q);
        }
      }
    });

    body.addEventListener('click', function (e) {
      const btn = e.target.closest('[data-cmd-query]');
      if (btn) {
        input.value = btn.dataset.cmdQuery || '';
        renderPalette();
        input.focus();
      }
    });

    document.addEventListener('keydown', function (e) {
      if ((e.ctrlKey || e.metaKey) && String(e.key).toLowerCase() === 'k') {
        e.preventDefault();
        if (dialog.open) dialog.close();
        else openPalette();
      }
    });

    window.AIHotOpenCmd = openPalette;
  }

  /* ---------- Directory Filter & Momentum Sort Engine ---------- */
  function initDirectoryFilters() {
    const root = document.querySelector('[data-dir-scope]');
    if (!root) return;

    const searchInput = root.querySelector('[data-dir-search]');
    const sortSelect = root.querySelector('[data-dir-sort]');
    const chipBtns = Array.from(root.querySelectorAll('[data-dir-filter]'));
    const roleBtns = Array.from(root.querySelectorAll('[data-dir-role]'));
    const tabBtns = Array.from(root.querySelectorAll('[data-dir-tab]'));
    const statusEl = root.querySelector('[data-dir-status]');
    const sortStatusEl = root.querySelector('[data-dir-sort-status]');
    const emptyEl = document.querySelector('[data-dir-empty]');
    const resetBtn = document.querySelector('[data-dir-reset]');
    const sections = Array.from(document.querySelectorAll('[data-dir-section]'));
    const jumpPills = Array.from(document.querySelectorAll('[data-jump-target]'));
    const hasMoveBefore = typeof Element !== 'undefined' && Object.prototype.hasOwnProperty.call(Element.prototype, 'moveBefore');

    let activeFilter = 'all', activeRole = 'all', activeTab = 'all';
    const urlParams = new URLSearchParams(window.location.search);
    const initFilter = urlParams.get('filter'), initRole = urlParams.get('role'), initTab = urlParams.get('tab');
    const initSort = urlParams.get('sort'), initQ = urlParams.get('q');

    if (initFilter && chipBtns.some((b) => b.dataset.dirFilter === initFilter)) activeFilter = initFilter;
    if (initRole && roleBtns.some((b) => b.dataset.dirRole === initRole)) activeRole = initRole;
    if (initTab && tabBtns.some((b) => b.dataset.dirTab === initTab)) activeTab = initTab;
    if (initSort && sortSelect && Array.from(sortSelect.options).some((o) => o.value === initSort)) sortSelect.value = initSort;
    if (initQ && searchInput) searchInput.value = initQ;

    const num = (el, k) => Number(el.dataset[k] || 0);
    const reorderNodes = (grid, ordered) => {
      for (let i = 0; i < ordered.length; i++) {
        if (hasMoveBefore) grid.moveBefore(ordered[i], null);
        else grid.appendChild(ordered[i]);
      }
    };

    function syncPressedStates() {
      chipBtns.forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.dirFilter === activeFilter)));
      roleBtns.forEach((b) => {
        const on = b.dataset.dirRole === activeRole;
        b.setAttribute('aria-pressed', String(on));
        b.classList.toggle('is-active', on);
      });
      tabBtns.forEach((b) => {
        const on = b.dataset.dirTab === activeTab;
        b.setAttribute('aria-pressed', String(on));
        b.classList.toggle('is-active', on);
      });
    }

    function applyFilterAndSort(announceSort) {
      const q = searchInput ? searchInput.value.trim().toLowerCase() : '';
      const sortMode = sortSelect ? sortSelect.value : 'default';
      let totalVisible = 0;

      sections.forEach((sec) => {
        const secKind = sec.dataset.sectionKind || '';
        const sectionTabMatch = activeTab === 'all' || secKind === activeTab;
        const grid = sec.querySelector('.entity-grid');
        const cards = Array.from(sec.querySelectorAll('[data-dir-item]'));
        let secVisible = 0;

        cards.forEach((card) => {
          let ok = sectionTabMatch;
          if (ok && activeRole !== 'all') ok = (card.dataset.role || 'core') === activeRole;
          if (ok && q && !(card.dataset.search || '').toLowerCase().includes(q)) ok = false;
          if (ok && activeFilter !== 'all') {
            if (activeFilter === 'free') ok = card.dataset.free === '1';
            else if (activeFilter === 'opensource') ok = card.dataset.opensource === '1';
            else if (activeFilter === 'hot') ok = card.dataset.hot === '1' || card.dataset.activity === 'hot';
            else if (activeFilter === 'domestic') ok = card.dataset.region === 'domestic';
            else if (activeFilter === 'global') ok = card.dataset.region === 'global';
            else if (activeFilter === 'api') ok = card.dataset.api === '1';
            else ok = (card.dataset.source || '') === activeFilter || (card.dataset.type || '') === activeFilter;
          }
          card.classList.toggle('hidden', !ok);
          if (ok) secVisible++;
        });

        if (grid && cards.length > 1) {
          const sorted = cards.slice().sort((a, b) => {
            if (sortMode === 'heat' || sortMode === 'score') {
              return ((num(b, 'heat') || num(b, 'score')) - (num(a, 'heat') || num(a, 'score')))
                || (num(b, 'spd') - num(a, 'spd')) || (num(a, 'idx') - num(b, 'idx'));
            }
            if (sortMode === 'rank') {
              return (num(b, 'rank') - num(a, 'rank')) || (num(b, 'spd') - num(a, 'spd')) || (num(a, 'idx') - num(b, 'idx'));
            }
            if (sortMode === 'spd') {
              return (num(b, 'spd') - num(a, 'spd'))
                || ((num(b, 'heat') || num(b, 'rank')) - (num(a, 'heat') || num(a, 'rank')))
                || (num(b, 'stars') - num(a, 'stars')) || (num(a, 'idx') - num(b, 'idx'));
            }
            if (sortMode === 'stars') {
              return (num(b, 'stars') - num(a, 'stars')) || (num(b, 'spd') - num(a, 'spd')) || (num(a, 'idx') - num(b, 'idx'));
            }
            if (sortMode === 'hot') {
              return (num(b, 'hot') - num(a, 'hot')) || (num(b, 'spd') - num(a, 'spd')) || (num(b, 'stars') - num(a, 'stars'));
            }
            if (sortMode === 'name') return String(a.dataset.name || '').localeCompare(String(b.dataset.name || ''), 'zh-CN');
            return num(a, 'idx') - num(b, 'idx');
          });
          if (sorted.some((c, i) => c !== cards[i])) reorderNodes(grid, sorted);
        }

        const badge = sec.querySelector('[data-section-count]');
        if (badge) badge.textContent = secVisible + ' 个';
        sec.classList.toggle('hidden', secVisible === 0);
        totalVisible += secVisible;
      });

      jumpPills.forEach((pill) => {
        const targetSec = document.getElementById(pill.dataset.jumpTarget);
        if (targetSec) pill.classList.toggle('hidden', targetSec.classList.contains('hidden'));
      });
      if (statusEl) statusEl.textContent = '当前显示 ' + totalVisible + ' 项';
      if (announceSort && sortStatusEl && sortSelect) {
        const opt = sortSelect.options[sortSelect.selectedIndex];
        sortStatusEl.textContent = '已按' + (opt ? opt.textContent.trim() : sortMode) + '排序，共 ' + totalVisible + ' 项';
      }
      if (emptyEl) emptyEl.classList.toggle('hidden', totalVisible > 0);
    }

    chipBtns.forEach((btn) => btn.addEventListener('click', () => {
      activeFilter = btn.dataset.dirFilter || 'all';
      syncPressedStates(); applyFilterAndSort(false);
    }));
    roleBtns.forEach((btn) => btn.addEventListener('click', () => {
      activeRole = btn.dataset.dirRole || 'all';
      syncPressedStates(); applyFilterAndSort(false);
    }));
    tabBtns.forEach((btn) => btn.addEventListener('click', () => {
      activeTab = btn.dataset.dirTab || 'all';
      syncPressedStates(); applyFilterAndSort(false);
    }));
    if (searchInput) {
      let timer = null;
      searchInput.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(() => applyFilterAndSort(false), 100); });
    }
    if (sortSelect) sortSelect.addEventListener('change', () => applyFilterAndSort(true));
    if (resetBtn) {
      resetBtn.addEventListener('click', () => {
        activeFilter = 'all'; activeRole = 'all'; activeTab = 'all';
        if (searchInput) searchInput.value = '';
        if (sortSelect) sortSelect.selectedIndex = 0;
        syncPressedStates(); applyFilterAndSort(false);
      });
    }

    syncPressedStates();
    applyFilterAndSort(false);
  }

  /* ---------- Global Toast, Currency Manager & Model ID Copy ---------- */
  const CURRENCY_KEY = 'aihot_currency';
  const MODELS_VIEW_KEY = 'aihot_models_view';
  const COMPARE_KEY = 'aihot_compare_models';
  const DEFAULT_RATE = 7.25;
  const $id = (id) => document.getElementById(id);

  let toastTimer = null;
  function showToast(msg) {
    let el = $id('aihotToast');
    if (!el) {
      el = document.createElement('div');
      el.id = 'aihotToast';
      el.className = 'aihot-toast';
      el.setAttribute('role', 'status');
      el.setAttribute('aria-live', 'polite');
      document.body.appendChild(el);
    }
    el.textContent = msg;
    el.classList.add('is-show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove('is-show'), 2200);
  }

  const getCurrency = () => {
    try { return localStorage.getItem(CURRENCY_KEY) === 'usd' ? 'usd' : 'cny'; } catch (_) { return 'cny'; }
  };

  function fmtUnit(usd, curr, rate) {
    if (usd == null || !Number.isFinite(Number(usd))) return '—';
    const n = Number(usd);
    if (n <= 0) return '免费';
    const cny = (curr || getCurrency()) === 'cny';
    const v = cny ? n * (rate || DEFAULT_RATE) : n;
    const s = cny ? '¥' : '$';
    return s + (v >= 100 ? v.toFixed(0) : v >= 10 ? v.toFixed(1).replace(/\.0$/, '') : v >= 0.1 ? v.toFixed(2) : v.toFixed(3));
  }

  function fmtMonth(usd, curr, rate) {
    if (usd == null || !Number.isFinite(Number(usd))) return '—';
    const n = Number(usd);
    const cny = (curr || getCurrency()) === 'cny';
    const s = cny ? '¥' : '$';
    if (n <= 0) return s + '0/月';
    const v = cny ? n * (rate || DEFAULT_RATE) : n;
    return s + (v >= 1000 ? Math.round(v).toLocaleString('en-US') : v >= 10 ? v.toFixed(1).replace(/\.0$/, '') : v.toFixed(2)) + '/月';
  }

  function parseRawPrice(raw) {
    if (!raw) return null;
    const m = String(raw).match(/\$\s*([0-9.]+)\s*\/\s*\$\s*([0-9.]+)/);
    if (m) return { inUsd: parseFloat(m[1]), outUsd: parseFloat(m[2]) };
    return /free|免费/i.test(raw) ? { inUsd: 0, outUsd: 0 } : null;
  }

  function fmtCtx(ctx) {
    const n = Number(ctx);
    if (!Number.isFinite(n) || n <= 0) return '—';
    if (n >= 1e6) { const m = n / 1e6; return (Math.abs(m - Math.round(m)) < 0.02 ? Math.round(m) : Number(m.toFixed(2))) + 'M'; }
    return n >= 1000 ? Math.round(n / 1000) + 'K' : String(n);
  }

  function syncCurrencyUI(curr, rateOverride) {
    const c = curr || getCurrency();
    const wb = $id('modelsWorkbench');
    const rate = rateOverride || Number(wb && wb.dataset.usdCny) || DEFAULT_RATE;
    document.querySelectorAll('[data-currency-btn]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.currencyBtn === c)));
    document.querySelectorAll('.js-price').forEach((el) => {
      let i = el.dataset.inUsd ? Number(el.dataset.inUsd) : null;
      let o = el.dataset.outUsd ? Number(el.dataset.outUsd) : null;
      if (i == null || o == null) {
        const p = parseRawPrice(el.dataset.pricingRaw);
        if (p) { i = p.inUsd; o = p.outUsd; }
      }
      if (i != null && o != null && Number.isFinite(i) && Number.isFinite(o)) {
        el.textContent = (i <= 0 && o <= 0) ? '免费' : (fmtUnit(i, c, rate) + ' / ' + fmtUnit(o, c, rate));
      }
    });
    document.querySelectorAll('.js-unit-price').forEach((el) => {
      if (el.dataset.usd !== '' && el.dataset.usd != null) el.textContent = fmtUnit(Number(el.dataset.usd), c, rate);
    });
  }

  function setCurrency(curr) {
    const next = curr === 'usd' ? 'usd' : 'cny';
    try { localStorage.setItem(CURRENCY_KEY, next); } catch (_) {}
    syncCurrencyUI(next);
    window.dispatchEvent(new CustomEvent('aihot:currency', { detail: { currency: next } }));
  }

  function initGlobalCurrencyAndCopy() {
    document.addEventListener('click', (e) => {
      const cb = e.target.closest('[data-currency-btn]');
      if (cb) { setCurrency(cb.dataset.currencyBtn); return; }
      const cp = e.target.closest('[data-copy-model-id]');
      if (cp && cp.dataset.copyModelId) {
        copyText(cp.dataset.copyModelId, cp);
        showToast('已复制 Model ID：' + cp.dataset.copyModelId);
      }
    });
    window.addEventListener('storage', (e) => {
      if (e.key === CURRENCY_KEY) {
        syncCurrencyUI(getCurrency());
        window.dispatchEvent(new CustomEvent('aihot:currency', { detail: { currency: getCurrency() } }));
      }
    });
    syncCurrencyUI(getCurrency());
  }

  /* ---------- /models/ Soul Interactive Workbench ---------- */
  const ICON_DOMAINS = {
    openai: 'openai.com', anthropic: 'anthropic.com', google: 'google.com', deepseek: 'deepseek.com',
    qwen: 'qwenlm.github.io', moonshotai: 'moonshot.cn', 'z-ai': 'zhipuai.cn', zhipu: 'zhipuai.cn',
    minimax: 'minimaxi.com', 'x-ai': 'x.ai', meta: 'meta.com', 'meta-llama': 'meta.com',
    mistralai: 'mistral.ai', xiaomi: 'xiaomimimo.com', stepfun: 'stepfun.com', nvidia: 'nvidia.com',
    cohere: 'cohere.com', perplexity: 'perplexity.ai', baidu: 'yiyan.baidu.com',
    'bytedance-seed': 'seed.bytedance.com', bytedance: 'seed.bytedance.com', tencent: 'hunyuan.tencent.com',
    inclusionai: 'inclusionai.com', microsoft: 'microsoft.com', amazon: 'aws.amazon.com',
    allenai: 'allenai.org', ai21: 'ai21.com', openrouter: 'openrouter.ai'
  };

  function initModelsWorkbench() {
    const root = $id('modelsWorkbench');
    if (!root) return;

    const liveUrl = root.dataset.modelsLiveUrl || (ROOT_BASE + 'models-live.json');
    let rate = Number(root.dataset.usdCny) || DEFAULT_RATE;
    let updDate = ($id('mwUpdatedAt') && $id('mwUpdatedAt').textContent.trim()) || '';

    const tabBtns = Array.from(root.querySelectorAll('[data-mw-tab]'));
    const viewBtns = Array.from(root.querySelectorAll('[data-mw-view]'));
    const capBtns = Array.from(root.querySelectorAll('[data-mw-cap]'));
    const thBtns = Array.from(root.querySelectorAll('[data-mw-colsort]'));
    const calcPresets = Array.from(root.querySelectorAll('[data-calc-preset]'));
    const subbar = $id('mwScenarioSubbar'), panel = $id('mwMainPanel'), tblView = $id('mwTableView');
    const crdView = $id('mwCardsView'), tbody = $id('mwTableBody'), statusEl = $id('mwStatus');
    const sortLive = $id('mwSortStatus'), moreWrap = $id('mwMoreWrap'), moreBtn = $id('mwShowMoreBtn');
    const emptyEl = $id('mwEmptyState'), searchIn = $id('mwSearch'), provSel = $id('mwProvider');
    const ctxSel = $id('mwContext'), sortSel = $id('mwSort'), resetBtn = $id('mwResetBtn');
    const emptyReset = $id('mwEmptyResetBtn'), newRail = $id('mwNewRail'), cmpTray = $id('mwCompareTray');
    const cmpChips = $id('mwCompareChips'), cmpCnt = $id('mwCompareCount'), cmpOpen = $id('mwCompareOpenBtn');
    const cmpClear = $id('mwCompareClear'), cmpDlg = $id('mwCompareDialog'), cmpClose = $id('mwCompareClose');
    const cmpBody = $id('mwCompareBody'), cmpSub = $id('mwCompareSub');
    const cIn = $id('mwCalcIn'), cOut = $id('mwCalcOut'), cOn = $id('mwCalcCacheOn'), cPct = $id('mwCalcCachePct');
    const cInV = $id('mwCalcInVal'), cOutV = $id('mwCalcOutVal'), cPctV = $id('mwCalcCacheVal');
    const cPill = $id('mwCalcActivePill'), cStats = $id('mwCalcStats');

    const TABS = ['all', 'coding', 'reasoning', 'budget', 'cn', 'open', 'multimodal', 'new'];
    const PRESETS = {
      coding: { label: '日常写代码', inM: 30, outM: 6, cacheOn: false, cachePct: 0 },
      summary: { label: '长文总结', inM: 5, outM: 0.5, cacheOn: false, cachePct: 0 },
      agent: { label: '高频 Agent', inM: 20, outM: 4, cacheOn: true, cachePct: 60 }
    };

    const st = {
      tab: 'all', codingMode: 'ca', freeOnly: false, allScope: 'live', view: 'table',
      q: '', prov: 'all', minCtx: 0, caps: new Set(), sortBy: 'smart', sortDir: 'desc',
      showAll: false, calc: { preset: 'coding', inM: 30, outM: 6, cacheOn: false, cachePct: 0 }, cmpIds: []
    };
    try { const v = localStorage.getItem(MODELS_VIEW_KEY); if (v === 'table' || v === 'cards') st.view = v; } catch (_) {}
    try { const a = JSON.parse(sessionStorage.getItem(COMPARE_KEY) || '[]'); if (Array.isArray(a)) st.cmpIds = a.slice(0, 4); } catch (_) {}

    const ssrIconByP = {}, ssrById = {}, ssrByName = {}, ssrModels = [];
    root.querySelectorAll('.mw-ssr-row').forEach((tr) => {
      const d = tr.dataset;
      const raw = parseRawPrice(d.pricingRaw);
      const inU = d.in ? Number(d.in) : (raw ? raw.inUsd : null);
      const outU = d.out ? Number(d.out) : (raw ? raw.outUsd : null);
      const p = String(d.id || '').includes('/') ? d.id.split('/')[0].toLowerCase() : String(d.provider || '').toLowerCase();
      if (d.icon && p) ssrIconByP[p] = d.icon;
      const tags = (d.tags || '').split(',').filter(Boolean);
      const im = ['text'];
      if (tags.some((t) => /图像|视觉|多模态/.test(t))) im.push('image');
      if (tags.some((t) => /视频/.test(t))) im.push('video');
      if (tags.some((t) => /音频|语音/.test(t))) im.push('audio');
      const m = {
        id: d.id || '', n: d.name || '', p, pl: d.provider || '', d: d.date || '',
        ctx: Number(d.ctx) || 0, mo: Number(d.mo) || 0,
        in: Number.isFinite(inU) ? inU : null, out: Number.isFinite(outU) ? outU : null,
        cr: d.cr ? Number(d.cr) : null, im, om: ['text'],
        caps: (d.caps || '').split(',').filter(Boolean),
        ow: d.ow === '1' || d.cat === 'open', cn: d.cn === '1',
        fr: d.fr === '1' || (inU === 0 && outU === 0),
        iq: d.iq ? Number(d.iq) : null, ca: d.ca ? Number(d.ca) : null, hf: '',
        curated: true, cat: d.cat || '', badge: d.badge || '', why: d.why || '',
        meta: d.meta || '', url: d.url || '', icon: d.icon || '', pricingRaw: d.pricingRaw || ''
      };
      ssrModels.push(m);
      if (m.id) ssrById[m.id] = m;
      if (m.n) ssrByName[m.n.toLowerCase()] = m;
    });

    let allModels = ssrModels.slice();
    let hasLive = false;
    let pendingProv = '';

    const resolveProvKey = (raw) => {
      const low = String(raw || '').trim().toLowerCase();
      if (!low || low === 'all') return 'all';
      const hit = allModels.find((m) => (m.p || '').toLowerCase() === low || (m.pl || '').toLowerCase() === low);
      return hit ? (hit.p || hit.pl) : '';
    };
    const syncUrlParams = () => {
      const p = new URLSearchParams(location.search);
      if (st.tab === 'all') p.delete('tab'); else p.set('tab', st.tab);
      if (st.prov === 'all') p.delete('provider'); else p.set('provider', st.prov);
      history.replaceState(null, '', location.pathname + (p.toString() ? '?' + p.toString() : ''));
    };
    const provBtn = (m) => `<button type="button" class="mw-prov-link" data-mw-filter-provider="${esc(m.p || m.pl)}" title="查看 ${esc(m.pl)} 全系模型">${esc(m.pl)}</button>`;

    const getIcon = (m) => m.icon || ssrIconByP[m.p] || (ICON_DOMAINS[m.p] ? 'https://www.google.com/s2/favicons?domain=' + ICON_DOMAINS[m.p] + '&sz=64' : '');
    const getUrl = (m) => m.url || (m.id && m.id.includes('/') && !m.id.startsWith('curated/') ? 'https://openrouter.ai/' + m.id : ROOT_BASE + 'models/');
    const copyableId = (m) => (m.id && !m.id.startsWith('curated/')) ? m.id : '';
    const isNew30d = (dStr) => {
      if (!dStr) return false;
      const r = Date.parse((updDate || new Date().toISOString().slice(0, 10)) + 'T00:00:00Z');
      const t = Date.parse(String(dStr).slice(0, 10) + 'T00:00:00Z');
      return Number.isFinite(r) && Number.isFinite(t) && (r - t) <= 31 * 86400000;
    };
    const monthUsd = (m) => {
      if (m.in == null || m.out == null) return null;
      const c = st.calc;
      let inC = m.in * c.inM;
      if (c.cacheOn && c.cachePct > 0 && m.cr != null) {
        const hit = c.inM * (c.cachePct / 100);
        inC = hit * m.cr + (c.inM - hit) * m.in;
      }
      return inC + m.out * c.outM;
    };
    const codeVal = (m) => {
      const perf = m.ca || (m.iq ? m.iq * 0.85 : 0);
      if (!perf) return -1;
      return (m.in == null || m.out == null) ? perf * 0.5 : perf / (0.75 * m.in + 0.25 * m.out + 0.15);
    };
    const syncRange = (el) => {
      if (!el) return;
      el.style.setProperty('--attr-min', el.min || '0');
      el.style.setProperty('--attr-max', el.max || '100');
      el.style.setProperty('--control-value', el.value);
    };

    function syncCalcUI() {
      const c = st.calc;
      if (cIn) { cIn.value = String(c.inM); cIn.setAttribute('aria-valuetext', c.inM + 'M 输入'); syncRange(cIn); }
      if (cOut) { cOut.value = String(c.outM); cOut.setAttribute('aria-valuetext', c.outM + 'M 输出'); syncRange(cOut); }
      if (cOn) cOn.checked = c.cacheOn;
      if (cPct) { cPct.disabled = !c.cacheOn; cPct.value = String(c.cacheOn ? c.cachePct : 0); cPct.setAttribute('aria-valuetext', (c.cacheOn ? c.cachePct : 0) + '%'); syncRange(cPct); }
      if (cInV) cInV.textContent = c.inM + ' M';
      if (cOutV) cOutV.textContent = c.outM + ' M';
      if (cPctV) cPctV.textContent = (c.cacheOn ? c.cachePct : 0) + '%';
      const p = PRESETS[c.preset];
      if (cPill) cPill.textContent = `${p ? p.label : '自定义'} · ${c.inM}M 入 + ${c.outM}M 出/月${c.cacheOn && c.cachePct ? ` · ${c.cachePct}%缓存` : ''}`;
      calcPresets.forEach((b) => { const on = b.dataset.calcPreset === c.preset; b.classList.toggle('is-active', on); b.setAttribute('aria-pressed', String(on)); });
      if (cStats) {
        const curr = getCurrency();
        const paid = allModels.filter((m) => m.in != null && m.out != null && (m.in > 0 || m.out > 0) && (m.iq || m.ca));
        if (paid.length) {
          const low = paid.slice().sort((a, b) => monthUsd(a) - monthUsd(b))[0];
          const top = paid.slice().sort((a, b) => (b.iq || 0) - (a.iq || 0))[0];
          cStats.textContent = `当前用量预估：高性价比 ${low.n} 约 ${fmtMonth(monthUsd(low), curr, rate)} · 旗舰 ${top.n} 约 ${fmtMonth(monthUsd(top), curr, rate)}（无缓存折扣模型按原输入价计）`;
        }
      }
    }

    function fillProviders() {
      if (!provSel) return;
      const cnt = {}, lbl = {};
      allModels.forEach((m) => { const k = m.p || m.pl; if (k) { cnt[k] = (cnt[k] || 0) + 1; lbl[k] = m.pl || k; } });
      if (pendingProv) {
        const hit = resolveProvKey(pendingProv);
        if (hit && cnt[hit]) { st.prov = hit; pendingProv = ''; }
      }
      const ks = Object.keys(cnt).sort((a, b) => cnt[b] - cnt[a]);
      provSel.innerHTML = `<option value="all">全部厂商 (${ks.length})</option>` + ks.map((k) => `<option value="${esc(k)}">${esc(lbl[k])} (${cnt[k]})</option>`).join('');
      provSel.value = (st.prov !== 'all' && cnt[st.prov]) ? st.prov : (st.prov = 'all');
    }

    function filterByProvider(raw) {
      const k = resolveProvKey(raw);
      if (!k || k === 'all') return;
      st.prov = k; pendingProv = ''; st.allScope = 'live'; st.showAll = false;
      if (st.tab !== 'all') selectTab('all', { skipUrl: true, noScroll: true });
      if (provSel) provSel.value = k;
      syncUrlParams(); renderSubbar(); renderMain();
      if (panel) panel.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      const lbl = (allModels.find((m) => m.p === k || m.pl === k) || {}).pl || k;
      showToast(`已筛选 ${lbl} 全系模型`);
    }

    function renderNewStrip() {
      if (!newRail) return;
      const curr = getCurrency();
      const recent = allModels.filter((m) => m.d).sort((a, b) => String(b.d).localeCompare(String(a.d)) || ((b.iq || 0) - (a.iq || 0))).slice(0, 12);
      if (!recent.length) return;
      newRail.innerHTML = recent.map((m) => {
        const cid = copyableId(m), on = st.cmpIds.includes(m.id);
        const pr = (m.in != null && m.out != null) ? ((m.in <= 0 && m.out <= 0) ? '免费' : `${fmtUnit(m.in, curr, rate)}/${fmtUnit(m.out, curr, rate)}`) : (m.pricingRaw || '实时报价');
        return `<article class="mw-new-card"><div class="mw-new-card-top"><span class="pill pill-success">${m.iq ? 'IQ ' + m.iq : 'NEW'}</span><time class="mw-new-date tabular">${esc(m.d)}</time></div>`
          + `<div class="mw-new-name"><a href="${esc(getUrl(m))}" target="_blank" rel="noopener noreferrer">${esc(m.n)}</a></div>`
          + `<div class="mw-new-meta tabular">${provBtn(m)}${m.ctx ? ' · ' + fmtCtx(m.ctx) : ''}</div>`
          + `<div class="mw-new-foot"><span class="mw-new-price tabular">${esc(pr)}</span><div class="mw-action-row">`
          + (cid ? `<button type="button" class="mw-mini-btn" data-copy-model-id="${esc(cid)}" title="复制 Model ID: ${esc(cid)}">📋</button>` : '')
          + `<button type="button" class="mw-mini-btn" data-mw-compare-id="${esc(m.id)}" aria-pressed="${on}">+对比</button></div></div></article>`;
      }).join('');
    }

    function renderSubbar() {
      if (!subbar) return;
      const t = st.tab;
      const map = {
        coding: `<div class="mw-seg-group mw-seg-compact" role="group" aria-label="编程排序"><button type="button" class="mw-seg-btn" data-coding-mode="ca" aria-pressed="${st.codingMode === 'ca'}">🏆 最强编码 (Code↓)</button><button type="button" class="mw-seg-btn" data-coding-mode="value" aria-pressed="${st.codingMode === 'value'}">⚡ 极致性价比</button></div><span>筛选支持 Tools 的编程主力，适配 Claude Code / Cursor / Codex CLI。</span>`,
        budget: `<div class="chip-group"><button type="button" class="chip${st.freeOnly ? ' is-active' : ''}" data-budget-free="1" aria-pressed="${st.freeOnly}">🎁 仅看 :free 零元主力</button></div><span>聚焦免费模型与输入 ≤ $0.35 / 输出 ≤ $1.5 的高性价比主力。</span>`,
        cn: `<span>国产主流模型（DeepSeek / Kimi / Qwen / GLM / MiniMax / Step / MiMo）按智能指数排序。</span><a href="#china-api-access" class="card-more">查看国内直连渠道 ↓</a>`,
        open: `<span>开放权重模型，支持 vLLM / SGLang / Ollama 私有化部署与微调。</span>`,
        multimodal: `<span>原生多模态（图文/音视频理解与生成）模型。</span><a href="#mwMediaSection" class="card-more">查看生图与视频生成专榜 ↓</a>`,
        reasoning: `<span>支持深度思考（Reasoning）的复杂逻辑、数学与科研旗舰，按智能指数排序。</span>`,
        new: `<span>追踪近 30 天全球最新上线的大模型，按发布日期倒序排列。</span>`,
        all: hasLive ? `<div class="mw-seg-group mw-seg-compact" role="group" aria-label="展示范围"><button type="button" class="mw-seg-btn" data-all-scope="live" aria-pressed="${st.allScope === 'live'}">🌐 实时全库 (${allModels.length})</button><button type="button" class="mw-seg-btn" data-all-scope="curated" aria-pressed="${st.allScope === 'curated'}">🏆 精选主力</button></div><span>综合基准指数与上新推荐，点击表头可任意列排序。</span>` : ''
      };
      let html = map[t] || '';
      if (st.prov !== 'all') {
        const lbl = (allModels.find((m) => m.p === st.prov || m.pl === st.prov) || {}).pl || st.prov;
        html = `<span class="pill pill-brand">🏢 当前厂商：${esc(lbl)} 全系 <button type="button" class="mw-prov-clear" data-mw-clear-prov aria-label="清除厂商筛选">×</button></span>` + html;
      }
      subbar.innerHTML = html;
    }

    function filteredModels() {
      const q = st.q.trim().toLowerCase();
      let list = allModels.filter((m) => {
        if (st.tab === 'all' && st.allScope === 'curated' && !m.curated) return false;
        if (st.tab === 'coding' && !m.caps.includes('tools') && m.cat !== 'coding' && !m.ca) return false;
        if (st.tab === 'reasoning' && !m.caps.includes('reasoning') && !(m.iq >= 45)) return false;
        if (st.tab === 'budget') {
          if (st.freeOnly ? !m.fr : (!m.fr && !(m.in != null && m.out != null && m.in <= 0.35 && m.out <= 1.5))) return false;
        }
        if (st.tab === 'cn' && !m.cn) return false;
        if (st.tab === 'open' && !m.ow) return false;
        if (st.tab === 'multimodal' && !m.om.some((x) => x !== 'text') && !m.im.some((x) => x === 'video' || x === 'audio') && m.cat !== 'multimodal') return false;
        if (st.tab === 'new' && !isNew30d(m.d)) return false;
        if (st.prov !== 'all' && m.p !== st.prov && m.pl.toLowerCase() !== st.prov.toLowerCase()) return false;
        if (st.minCtx > 0 && (m.ctx || 0) < st.minCtx) return false;
        if (st.caps.has('reasoning') && !m.caps.includes('reasoning')) return false;
        if (st.caps.has('tools') && !m.caps.includes('tools')) return false;
        if (st.caps.has('vision') && !m.im.includes('image') && !m.im.includes('video')) return false;
        if (st.caps.has('ow') && !m.ow) return false;
        if (st.caps.has('fr') && !m.fr) return false;
        if (st.caps.has('cn') && !m.cn) return false;
        if (q && !`${m.n} ${m.id} ${m.pl} ${m.p} ${m.badge} ${m.why} ${m.caps.join(' ')}`.toLowerCase().includes(q)) return false;
        return true;
      });
      if (st.tab === 'new' && !list.length && !q && st.prov === 'all' && !st.caps.size) {
        list = allModels.slice().sort((a, b) => String(b.d).localeCompare(String(a.d))).slice(0, 24);
      }
      const dir = st.sortDir === 'asc' ? 1 : -1;
      list.sort((a, b) => {
        if (st.tab === 'coding' && st.codingMode === 'value' && st.sortBy === 'smart') return (codeVal(b) - codeVal(a)) || ((b.ca || 0) - (a.ca || 0));
        if (st.sortBy === 'iq') return dir * ((a.iq ?? -1) - (b.iq ?? -1)) || String(b.d).localeCompare(String(a.d));
        if (st.sortBy === 'ca') return dir * ((a.ca ?? -1) - (b.ca ?? -1)) || ((b.iq || 0) - (a.iq || 0));
        if (st.sortBy === 'newest') return dir * String(a.d || '').localeCompare(String(b.d || '')) || ((b.iq || 0) - (a.iq || 0));
        if (st.sortBy === 'in_asc') return (st.sortDir === 'desc' ? ((b.in ?? 9e4) - (a.in ?? 9e4)) : ((a.in ?? 9e4) - (b.in ?? 9e4))) || ((b.iq || 0) - (a.iq || 0));
        if (st.sortBy === 'out_asc') return (st.sortDir === 'desc' ? ((b.out ?? 9e4) - (a.out ?? 9e4)) : ((a.out ?? 9e4) - (b.out ?? 9e4))) || ((b.iq || 0) - (a.iq || 0));
        if (st.sortBy === 'cost_asc') {
          const av = monthUsd(a) ?? 9e5, bv = monthUsd(b) ?? 9e5;
          return (st.sortDir === 'desc' ? (bv - av) : (av - bv)) || ((b.iq || 0) - (a.iq || 0));
        }
        if (st.sortBy === 'ctx_desc') return dir * ((a.ctx || 0) - (b.ctx || 0)) || ((b.iq || 0) - (a.iq || 0));
        if (st.tab === 'coding') return ((b.ca ?? -1) - (a.ca ?? -1)) || ((b.iq ?? -1) - (a.iq ?? -1)) || String(b.d).localeCompare(String(a.d));
        if (st.tab === 'new') return String(b.d || '').localeCompare(String(a.d || '')) || ((b.iq ?? -1) - (a.iq ?? -1));
        if (st.tab === 'budget') return ((b.iq ?? -1) - (a.iq ?? -1)) || ((a.in ?? 999) - (b.in ?? 999));
        const sc = (m) => (m.iq != null ? m.iq + 100 : 0) + (m.ca || 0) * 0.5 + (m.curated ? 25 : 0);
        return (sc(b) - sc(a)) || String(b.d || '').localeCompare(String(a.d || ''));
      });
      return list;
    }

    const capPills = (m) => {
      const p = [];
      if (m.caps.includes('reasoning')) p.push('<span class="pill pill-purple">推理</span>');
      if (m.caps.includes('tools')) p.push('<span class="pill">Tools</span>');
      if (m.im.includes('image')) p.push('<span class="pill">视觉</span>');
      if (m.im.includes('video') || m.om.includes('video')) p.push('<span class="pill pill-info">视频</span>');
      if (m.im.includes('audio') || m.om.includes('audio')) p.push('<span class="pill">音频</span>');
      if (m.om.includes('image')) p.push('<span class="pill pill-brand">生图</span>');
      if (p.length < 3 && m.caps.includes('structured_outputs')) p.push('<span class="pill">JSON</span>');
      return p.slice(0, 4).join('') || '<span class="pill">文本</span>';
    };

    const avatarHtml = (icon, sz) => icon
      ? `<img src="${esc(icon)}" alt="" width="${sz}" height="${sz}" loading="lazy" decoding="async" onerror="this.hidden=true;this.nextElementSibling.hidden=false"><span class="entity-avatar-fallback" hidden aria-hidden="true">🧠</span>`
      : '<span class="entity-avatar-fallback" aria-hidden="true">🧠</span>';

    function renderMain() {
      const list = filteredModels(), curr = getCurrency();
      const vis = st.showAll ? list : list.slice(0, 36);
      if (statusEl) statusEl.textContent = `匹配 ${list.length} 款${hasLive ? ` / 共 ${allModels.length} 款` : '主力'}`;
      if (resetBtn) resetBtn.classList.toggle('hidden', !(st.q || st.prov !== 'all' || st.minCtx > 0 || st.caps.size || st.freeOnly));
      if (!list.length) {
        if (tbody) tbody.innerHTML = '';
        if (crdView) crdView.innerHTML = '';
        if (moreWrap) moreWrap.classList.add('hidden');
        if (emptyEl) emptyEl.classList.remove('hidden');
        return;
      }
      if (emptyEl) emptyEl.classList.add('hidden');

      if (st.view === 'table') {
        tblView.classList.remove('hidden'); crdView.classList.add('hidden');
        tbody.innerHTML = vis.map((m) => {
          const cid = copyableId(m), on = st.cmpIds.includes(m.id), mo = monthUsd(m);
          const inH = m.in == null ? `<span class="mw-cell-sub">${esc(m.pricingRaw || '—')}</span>` : (m.in <= 0 ? '<span class="pill pill-success">免费</span>' : esc(fmtUnit(m.in, curr, rate)));
          const outH = m.out == null ? '<span class="mw-cell-sub">—</span>' : ((m.out <= 0 ? '<span class="pill pill-success">免费</span>' : esc(fmtUnit(m.out, curr, rate))) + (m.cr != null ? `<div class="mw-cell-sub">缓存 ${esc(fmtUnit(m.cr, curr, rate))}</div>` : ''));
          const costH = mo == null ? '<span class="mw-cell-sub">—</span>' : `<strong class="${mo <= 0 ? 'mw-cost-free' : 'mw-cost-num'}">${esc(fmtMonth(mo, curr, rate))}</strong>`;
          const scH = (m.iq || m.ca) ? `${m.iq ? `<span class="pill pill-brand">IQ ${m.iq}</span>` : ''}${m.ca ? `<span class="pill pill-info">Code ${m.ca}</span>` : ''}` : (m.badge ? `<span class="pill">${esc(m.badge)}</span>` : '<span class="mw-cell-sub">—</span>');
          return `<tr><th scope="row" class="mw-cell-model"><div class="mw-model-cell"><div class="entity-avatar mw-avatar">${avatarHtml(getIcon(m), 30)}</div><div class="mw-model-info"><div class="mw-model-title"><a href="${esc(getUrl(m))}" target="_blank" rel="noopener noreferrer">${esc(m.n)}</a>${isNew30d(m.d) ? '<span class="mw-tag-mini is-new">NEW</span>' : ''}${m.cn ? '<span class="mw-tag-mini is-cn">国产</span>' : ''}${m.ow ? '<span class="mw-tag-mini is-ow">开源</span>' : ''}${m.fr ? '<span class="mw-tag-mini is-free">免费</span>' : ''}</div><div class="mw-model-sub tabular">${provBtn(m)}${m.d ? ' · ' + esc(m.d) : ''}</div></div></div></th>`
            + `<td class="mw-cell-score tabular"><div class="mw-score-pair">${scH}</div></td>`
            + `<td class="mw-cell-ctx tabular"><div class="mw-ctx-main">${esc(m.ctx ? fmtCtx(m.ctx) : (m.meta || '—'))}</div>${m.mo ? `<div class="mw-cell-sub">输出 ${esc(fmtCtx(m.mo))}</div>` : ''}</td>`
            + `<td class="mw-cell-price tabular">${inH}</td><td class="mw-cell-price tabular">${outH}</td><td class="mw-cell-cost tabular">${costH}</td>`
            + `<td class="mw-cell-caps"><div class="mw-cap-pills">${capPills(m)}</div></td>`
            + `<td class="mw-cell-ops"><div class="mw-action-row">${cid ? `<button type="button" class="entity-action-link mw-copy-btn" data-copy-model-id="${esc(cid)}" title="复制 ${esc(cid)}">📋 ID</button>` : ''}<button type="button" class="entity-action-link mw-cmp-btn" data-mw-compare-id="${esc(m.id)}" aria-pressed="${on}">${on ? '✓ 已选' : '⚔️ 对比'}</button>${m.hf ? `<a href="https://huggingface.co/${esc(m.hf)}" target="_blank" rel="noopener noreferrer" class="entity-action-link">HF</a>` : ''}</div></td></tr>`;
        }).join('');
      } else {
        tblView.classList.add('hidden'); crdView.classList.remove('hidden');
        crdView.innerHTML = vis.map((m) => {
          const cid = copyableId(m), on = st.cmpIds.includes(m.id), mo = monthUsd(m);
          const pr = (m.in != null && m.out != null) ? ((m.in <= 0 && m.out <= 0) ? '免费' : `入 ${fmtUnit(m.in, curr, rate)} / 出 ${fmtUnit(m.out, curr, rate)}`) : (m.pricingRaw || '查看报价');
          return `<article class="entity-card"><div class="entity-head"><div class="entity-avatar">${avatarHtml(getIcon(m), 38)}</div><div class="entity-title-wrap"><h3 class="entity-name"><a href="${esc(getUrl(m))}" target="_blank" rel="noopener noreferrer">${esc(m.n)}</a></h3><div class="entity-sub tabular">${provBtn(m)}${m.d ? ' · ' + esc(m.d) : ''}${m.ctx ? ' · ' + fmtCtx(m.ctx) : ''}</div></div>${m.iq ? `<span class="pill pill-brand tabular">IQ ${m.iq}</span>` : (m.badge ? `<span class="pill pill-brand">${esc(m.badge)}</span>` : '')}</div>`
            + `<p class="entity-desc">${esc(m.why || (cid ? 'Model ID: ' + cid : m.pl + ' 主力大模型'))}</p>`
            + `<div class="entity-tags">${m.ca ? `<span class="pill pill-info tabular">Code ${m.ca}</span>` : ''}${m.cn ? '<span class="pill pill-danger">国产</span>' : ''}${m.ow ? '<span class="pill pill-info">开源</span>' : ''}${m.fr ? '<span class="pill pill-success">免费</span>' : ''}${capPills(m)}</div>`
            + `<div class="entity-foot"><span class="entity-price tabular">${esc(pr)}${mo != null ? ' · 约 ' + esc(fmtMonth(mo, curr, rate)) : ''}</span><div class="entity-actions">${cid ? `<button type="button" class="entity-action-link mw-copy-btn" data-copy-model-id="${esc(cid)}">📋 ID</button>` : ''}<button type="button" class="entity-action-link mw-cmp-btn" data-mw-compare-id="${esc(m.id)}" aria-pressed="${on}">${on ? '✓ 已选' : '⚔️ 对比'}</button></div></div></article>`;
        }).join('');
      }

      const rem = list.length - vis.length;
      if (moreWrap && moreBtn) {
        moreWrap.classList.toggle('hidden', rem <= 0);
        if (rem > 0) moreBtn.textContent = `展开剩余 ${rem} 款模型（共 ${list.length} 款）`;
      }
      thBtns.forEach((b) => {
        const th = b.closest('th'); if (!th) return;
        const c = b.dataset.mwColsort;
        if (c === st.sortBy || (c === 'iq' && st.sortBy === 'ca')) th.setAttribute('aria-sort', st.sortDir === 'asc' ? 'ascending' : 'descending');
        else th.removeAttribute('aria-sort');
      });
      syncCalcUI();
    }

    function syncCmpUI() {
      try { sessionStorage.setItem(COMPARE_KEY, JSON.stringify(st.cmpIds)); } catch (_) {}
      const sel = st.cmpIds.map((id) => allModels.find((m) => m.id === id)).filter(Boolean);
      if (cmpCnt) cmpCnt.textContent = String(sel.length);
      if (cmpTray) cmpTray.classList.toggle('hidden', !sel.length);
      if (cmpChips) cmpChips.innerHTML = sel.map((m) => `<span class="mw-compare-chip">${esc(m.n)}<button type="button" data-mw-rm-cmp="${esc(m.id)}" aria-label="移除 ${esc(m.n)}">×</button></span>`).join('');
      root.querySelectorAll('[data-mw-compare-id]').forEach((b) => {
        const on = st.cmpIds.includes(b.dataset.mwCompareId);
        b.setAttribute('aria-pressed', String(on));
        if (b.classList.contains('mw-cmp-btn')) b.textContent = on ? '✓ 已选' : '⚔️ 对比';
      });
      if (cmpDlg && cmpDlg.open) renderCmpDlg();
    }

    function toggleCmp(id) {
      if (!id) return;
      const i = st.cmpIds.indexOf(id);
      if (i >= 0) st.cmpIds.splice(i, 1);
      else if (st.cmpIds.length >= 4) { showToast('最多同时对比 4 个模型，请先移除一个'); return; }
      else st.cmpIds.push(id);
      syncCmpUI();
    }

    function renderCmpDlg() {
      if (!cmpBody) return;
      const curr = getCurrency(), items = st.cmpIds.map((id) => allModels.find((m) => m.id === id)).filter(Boolean);
      if (!items.length) { cmpBody.innerHTML = '<div class="empty-state">请先勾选 2–4 款模型加入对比。</div>'; return; }
      const c = st.calc;
      if (cmpSub) cmpSub.textContent = `货币：${curr === 'cny' ? '¥ 人民币 (×' + rate + ')' : '$ 美元'} · 用量：${c.inM}M 入 + ${c.outM}M 出/月${c.cacheOn ? `（${c.cachePct}%缓存）` : ''}`;
      const maxIq = Math.max(...items.map((m) => m.iq || -1)), maxCa = Math.max(...items.map((m) => m.ca || -1)), maxCtx = Math.max(...items.map((m) => m.ctx || 0));
      const costs = items.map(monthUsd), vc = costs.filter((v) => v != null), minC = vc.length ? Math.min(...vc) : null;
      const row = (l, fn) => `<tr><th scope="row">${l}</th>${items.map(fn).join('')}</tr>`;
      cmpBody.innerHTML = `<div class="mw-table-wrap"><table class="mw-matrix"><thead><tr><th>对比维度</th>${items.map((m) => `<th><div>${esc(m.n)}</div><div class="mw-model-sub">${esc(m.pl)}${m.d ? ' · ' + esc(m.d) : ''}</div></th>`).join('')}</tr></thead><tbody>`
        + row('Model ID', (m) => { const cid = copyableId(m); return cid ? `<td><code>${esc(cid)}</code> <button type="button" class="mw-mini-btn" data-copy-model-id="${esc(cid)}">📋</button></td>` : '<td>—</td>'; })
        + row('智能指数 (IQ)', (m) => { const b = items.length > 1 && m.iq != null && m.iq === maxIq && maxIq > 0; return `<td class="tabular${b ? ' is-best' : ''}">${m.iq != null ? 'IQ ' + m.iq + (b ? ' 🏆' : '') : '—'}</td>`; })
        + row('编码指数 (Code)', (m) => { const b = items.length > 1 && m.ca != null && m.ca === maxCa && maxCa > 0; return `<td class="tabular${b ? ' is-best' : ''}">${m.ca != null ? 'Code ' + m.ca + (b ? ' 🏆' : '') : '—'}</td>`; })
        + row('上下文 / 输出', (m) => { const b = items.length > 1 && m.ctx > 0 && m.ctx === maxCtx; return `<td class="tabular${b ? ' is-best' : ''}">${esc(fmtCtx(m.ctx))}${m.mo ? ' / 输出 ' + esc(fmtCtx(m.mo)) : ''}</td>`; })
        + row('输入单价 / 1M', (m) => `<td class="tabular">${esc(fmtUnit(m.in, curr, rate))}</td>`)
        + row('输出单价 / 1M', (m) => `<td class="tabular">${esc(fmtUnit(m.out, curr, rate))}</td>`)
        + row('缓存读取 / 1M', (m) => `<td class="tabular">${m.cr != null ? esc(fmtUnit(m.cr, curr, rate)) : '无缓存价'}</td>`)
        + row('预估月费', (m, i) => { const v = costs[i], b = items.length > 1 && v != null && v === minC; return `<td class="tabular${b ? ' is-best' : ''}">${esc(fmtMonth(v, curr, rate))}${b ? ' 💰' : ''}</td>`; })
        + row('模态能力', (m) => `<td>入: ${esc(m.im.join(', '))}<br>出: ${esc(m.om.join(', '))}</td>`)
        + row('属性与特性', (m) => {
          const ts = [m.cn && '国产直连', m.ow && '开源权重', m.fr && '支持免费', m.caps.includes('reasoning') && '推理', m.caps.includes('tools') && 'Tools', m.caps.includes('structured_outputs') && 'JSON'].filter(Boolean);
          return `<td>${ts.map((t) => `<span class="pill" style="margin:2px">${t}</span>`).join('') || '—'}</td>`;
        })
        + row('直达入口', (m) => `<td><div class="mw-action-row"><a href="${esc(getUrl(m))}" target="_blank" rel="noopener noreferrer" class="entity-action-link entity-action-primary">OpenRouter ↗</a>${m.hf ? `<a href="https://huggingface.co/${esc(m.hf)}" target="_blank" rel="noopener noreferrer" class="entity-action-link">HF ↗</a>` : ''}</div></td>`)
        + '</tbody></table></div>';
    }

    function selectTab(next, opts) {
      const tab = TABS.includes(next) ? next : 'all';
      st.tab = tab; st.showAll = false; st.sortBy = 'smart'; st.sortDir = 'desc';
      if (sortSel) sortSel.value = 'smart';
      tabBtns.forEach((b) => {
        const on = b.dataset.mwTab === tab;
        b.setAttribute('aria-selected', String(on));
        b.setAttribute('tabindex', on ? '0' : '-1');
        if (on && !(opts && opts.noScroll)) { try { b.scrollIntoView({ block: 'nearest', inline: 'nearest' }); } catch (_) {} }
      });
      if (panel) panel.setAttribute('aria-labelledby', 'tab-' + tab);
      if (!(opts && opts.skipUrl)) syncUrlParams();
      renderSubbar(); renderMain();
    }

    function setView(v) {
      st.view = v === 'cards' ? 'cards' : 'table';
      try { localStorage.setItem(MODELS_VIEW_KEY, st.view); } catch (_) {}
      viewBtns.forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.mwView === st.view)));
      renderMain();
    }

    function resetAll() {
      st.q = ''; st.prov = 'all'; pendingProv = ''; st.minCtx = 0; st.caps.clear(); st.freeOnly = false;
      st.sortBy = 'smart'; st.sortDir = 'desc'; st.showAll = false;
      if (searchIn) searchIn.value = '';
      if (provSel) provSel.value = 'all';
      if (ctxSel) ctxSel.value = '0';
      if (sortSel) sortSel.value = 'smart';
      capBtns.forEach((b) => b.setAttribute('aria-pressed', 'false'));
      syncUrlParams(); renderSubbar(); renderMain();
    }

    tabBtns.forEach((b, idx) => {
      b.addEventListener('click', () => selectTab(b.dataset.mwTab));
      b.addEventListener('keydown', (e) => {
        const n = e.key === 'ArrowRight' ? (idx + 1) % tabBtns.length : e.key === 'ArrowLeft' ? (idx - 1 + tabBtns.length) % tabBtns.length : e.key === 'Home' ? 0 : e.key === 'End' ? tabBtns.length - 1 : -1;
        if (n >= 0) { e.preventDefault(); tabBtns[n].focus(); selectTab(tabBtns[n].dataset.mwTab); }
      });
    });
    root.querySelectorAll('[data-mw-jump-tab]').forEach((b) => b.addEventListener('click', () => {
      selectTab(b.dataset.mwJumpTab);
      const t = $id('mwScenarioTabs'); if (t) t.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }));
    viewBtns.forEach((b) => b.addEventListener('click', () => setView(b.dataset.mwView)));
    capBtns.forEach((b) => b.addEventListener('click', () => {
      const k = b.dataset.mwCap;
      st.caps.has(k) ? st.caps.delete(k) : st.caps.add(k);
      b.setAttribute('aria-pressed', String(st.caps.has(k)));
      st.showAll = false; renderMain();
    }));
    if (subbar) subbar.addEventListener('click', (e) => {
      if (e.target.closest('[data-mw-clear-prov]')) { st.prov = 'all'; pendingProv = ''; if (provSel) provSel.value = 'all'; syncUrlParams(); renderSubbar(); renderMain(); return; }
      const cb = e.target.closest('[data-coding-mode]'); if (cb) { st.codingMode = cb.dataset.codingMode; st.sortBy = 'smart'; if (sortSel) sortSel.value = 'smart'; renderSubbar(); renderMain(); return; }
      const fb = e.target.closest('[data-budget-free]'); if (fb) { st.freeOnly = !st.freeOnly; renderSubbar(); renderMain(); return; }
      const sb = e.target.closest('[data-all-scope]'); if (sb) { st.allScope = sb.dataset.allScope; st.showAll = false; renderSubbar(); renderMain(); }
    });
    if (searchIn) { let tm = null; searchIn.addEventListener('input', () => { clearTimeout(tm); tm = setTimeout(() => { st.q = searchIn.value; st.showAll = false; renderMain(); }, 120); }); }
    if (provSel) provSel.addEventListener('change', () => { st.prov = provSel.value; pendingProv = ''; st.allScope = 'live'; st.showAll = false; syncUrlParams(); renderSubbar(); renderMain(); });
    if (ctxSel) ctxSel.addEventListener('change', () => { st.minCtx = Number(ctxSel.value) || 0; st.showAll = false; renderMain(); });
    if (sortSel) sortSel.addEventListener('change', () => { st.sortBy = sortSel.value; st.sortDir = ['in_asc', 'out_asc', 'cost_asc'].includes(st.sortBy) ? 'asc' : 'desc'; renderMain(); });
    thBtns.forEach((b) => b.addEventListener('click', () => {
      const col = b.dataset.mwColsort;
      if (st.sortBy === col) st.sortDir = st.sortDir === 'asc' ? 'desc' : 'asc';
      else { st.sortBy = col; st.sortDir = ['in_asc', 'out_asc', 'cost_asc'].includes(col) ? 'asc' : 'desc'; }
      if (sortSel) sortSel.value = col;
      renderMain();
      if (sortLive) sortLive.textContent = `已按 ${b.textContent.trim()} ${st.sortDir === 'asc' ? '升序' : '降序'}排列`;
    }));
    if (moreBtn) moreBtn.addEventListener('click', () => { st.showAll = true; renderMain(); });
    if (resetBtn) resetBtn.addEventListener('click', resetAll);
    if (emptyReset) emptyReset.addEventListener('click', resetAll);

    calcPresets.forEach((b) => b.addEventListener('click', () => {
      const p = PRESETS[b.dataset.calcPreset]; if (!p) return;
      st.calc = { preset: b.dataset.calcPreset, inM: p.inM, outM: p.outM, cacheOn: p.cacheOn, cachePct: p.cachePct };
      renderMain(); if (cmpDlg && cmpDlg.open) renderCmpDlg();
    }));
    if (cIn) cIn.addEventListener('input', () => { st.calc.preset = 'custom'; st.calc.inM = Number(cIn.value) || 1; renderMain(); });
    if (cOut) cOut.addEventListener('input', () => { st.calc.preset = 'custom'; st.calc.outM = Number(cOut.value) || 0.5; renderMain(); });
    if (cOn) cOn.addEventListener('change', () => { st.calc.preset = 'custom'; st.calc.cacheOn = cOn.checked; if (st.calc.cacheOn && !st.calc.cachePct) st.calc.cachePct = 50; renderMain(); });
    if (cPct) cPct.addEventListener('input', () => { st.calc.preset = 'custom'; st.calc.cachePct = Number(cPct.value) || 0; renderMain(); });

    root.addEventListener('click', (e) => {
      const pb = e.target.closest('[data-mw-filter-provider]'); if (pb) { filterByProvider(pb.dataset.mwFilterProvider); return; }
      const cb = e.target.closest('[data-mw-compare-id]'); if (cb) { toggleCmp(cb.dataset.mwCompareId); return; }
      const rb = e.target.closest('[data-mw-rm-cmp]'); if (rb) toggleCmp(rb.dataset.mwRmCmp);
    });
    if (cmpClear) cmpClear.addEventListener('click', () => { st.cmpIds = []; syncCmpUI(); });
    if (cmpOpen && cmpDlg) cmpOpen.addEventListener('click', () => { renderCmpDlg(); typeof cmpDlg.showModal === 'function' ? cmpDlg.showModal() : cmpDlg.setAttribute('open', ''); });
    if (cmpClose && cmpDlg) cmpClose.addEventListener('click', () => cmpDlg.close());
    if (cmpDlg && !('closedBy' in HTMLDialogElement.prototype)) {
      cmpDlg.addEventListener('click', (e) => {
        if (e.target !== cmpDlg) return;
        const r = cmpDlg.getBoundingClientRect();
        if (e.clientY < r.top || e.clientY > r.bottom || e.clientX < r.left || e.clientX > r.right) cmpDlg.close();
      });
    }
    window.addEventListener('aihot:currency', () => { renderNewStrip(); renderMain(); if (cmpDlg && cmpDlg.open) renderCmpDlg(); });

    const params = new URLSearchParams(location.search);
    const initTab = (params.get('tab') || location.hash.replace(/^#/, '') || 'all').toLowerCase();
    if (params.get('q') && searchIn) { st.q = params.get('q'); searchIn.value = st.q; }
    if (params.get('provider')) { pendingProv = params.get('provider').trim(); st.allScope = 'live'; }
    fillProviders(); setView(st.view); selectTab(initTab, { skipUrl: true, noScroll: true }); syncCmpUI();

    fetch(liveUrl).then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); }).then((data) => {
      if (!data || !Array.isArray(data.models) || !data.models.length) return;
      hasLive = true;
      if (data.usd_cny) { rate = Number(data.usd_cny) || DEFAULT_RATE; root.dataset.usdCny = String(rate); }
      if (data.updated_at) { updDate = String(data.updated_at).slice(0, 10); const u = $id('mwUpdatedAt'); if (u) u.textContent = updDate; }
      if (data.total_clean && $id('mwTotalCount')) $id('mwTotalCount').textContent = String(data.total_clean);
      if (data.new_30d_count != null) {
        if ($id('mwNewCount')) $id('mwNewCount').textContent = String(data.new_30d_count);
        if ($id('mwNewStripBadge')) $id('mwNewStripBadge').textContent = '最新 ' + data.new_30d_count + ' 款';
      }
      if ($id('mwLiveBadge')) $id('mwLiveBadge').innerHTML = `<span class="live-dot" aria-hidden="true"></span> 实时全库 ${data.models.length} 款已同步`;

      const seen = new Set();
      const hydrated = data.models.map((m) => {
        seen.add(m.id);
        const cur = ssrById[m.id] || ssrByName[String(m.n || '').toLowerCase()] || null;
        return {
          id: m.id, n: m.n || m.id, p: String(m.p || '').toLowerCase(), pl: m.pl || m.p || '',
          d: m.d || '', ctx: Number(m.ctx) || 0, mo: Number(m.mo) || 0,
          in: m.in != null ? Number(m.in) : null, out: m.out != null ? Number(m.out) : null,
          cr: m.cr != null ? Number(m.cr) : null,
          im: Array.isArray(m.im) && m.im.length ? m.im : ['text'],
          om: Array.isArray(m.om) && m.om.length ? m.om : ['text'],
          caps: Array.isArray(m.caps) ? m.caps : [],
          ow: Boolean(m.ow), cn: Boolean(m.cn), fr: Boolean(m.fr),
          iq: m.iq != null ? Number(m.iq) : null, ca: m.ca != null ? Number(m.ca) : null, hf: m.hf || '',
          curated: Boolean(cur), cat: cur ? cur.cat : '', badge: cur ? cur.badge : '',
          why: cur ? cur.why : '', meta: '', url: 'https://openrouter.ai/' + m.id,
          icon: cur ? cur.icon : '', pricingRaw: ''
        };
      });
      ssrModels.forEach((sm) => {
        if (!seen.has(sm.id) && !hydrated.some((h) => h.n.toLowerCase() === sm.n.toLowerCase())) hydrated.push(sm);
      });
      allModels = hydrated;
      fillProviders(); renderNewStrip(); renderSubbar(); renderMain(); syncCmpUI();
    }).catch(() => {});
  }

  /* ---------- Global Copy-Link Buttons ---------- */
  function initCopyButtons() {
    document.querySelectorAll('[data-copy-link]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        const target = btn.dataset.copyLink === 'current' ? window.location.href : btn.dataset.copyLink;
        const statusEl = document.getElementById(btn.dataset.copyStatus || '');
        copyText(target, btn, statusEl);
      });
    });
  }

  /* ---------- Export Shared API ---------- */
  window.AIHot = {
    esc: esc,
    highlight: highlight,
    formatStars: formatStars,
    isImeEnter: isImeEnter,
    getHistory: getHistory,
    saveHistory: saveHistory,
    clearHistory: clearHistory,
    copyText: copyText,
    showToast: showToast,
    getCurrency: getCurrency,
    setCurrency: setCurrency,
    ensureSearchIndex: ensureSearchIndex,
    searchAllTypes: searchAllTypes
  };

  /* ---------- Bootstrap ---------- */
  function boot() {
    initThemeToggle();
    initNavbar();
    initCommandPalette();
    initDirectoryFilters();
    initCopyButtons();
    initGlobalCurrencyAndCopy();
    initModelsWorkbench();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
