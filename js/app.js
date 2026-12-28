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
        return ((b.stars || b.likes || 0) - (a.stars || a.likes || 0))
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

  /* ---------- Directory Filter & Sort Engine (/tools/, /models/, /agents/, /providers/) ---------- */
  function initDirectoryFilters() {
    const root = document.querySelector('[data-dir-scope]');
    if (!root) return;

    const searchInput = root.querySelector('[data-dir-search]');
    const sortSelect = root.querySelector('[data-dir-sort]');
    const chipBtns = Array.prototype.slice.call(root.querySelectorAll('[data-dir-filter]'));
    const tabBtns = Array.prototype.slice.call(root.querySelectorAll('[data-dir-tab]'));
    const statusEl = root.querySelector('[data-dir-status]');
    const emptyEl = root.querySelector('[data-dir-empty]');
    const resetBtn = root.querySelector('[data-dir-reset]');
    const sections = Array.prototype.slice.call(document.querySelectorAll('[data-dir-section]'));
    const jumpPills = Array.prototype.slice.call(document.querySelectorAll('[data-jump-target]'));

    let activeFilter = 'all';
    let activeTab = 'all';

    // Read initial query params (?filter=free, ?tab=platform, ?q=...)
    const urlParams = new URLSearchParams(window.location.search);
    const initFilter = urlParams.get('filter');
    const initTab = urlParams.get('tab');
    const initQ = urlParams.get('q');

    if (initFilter && chipBtns.some(function (b) { return b.dataset.dirFilter === initFilter; })) {
      activeFilter = initFilter;
    }
    if (initTab && tabBtns.some(function (b) { return b.dataset.dirTab === initTab; })) {
      activeTab = initTab;
    }
    if (initQ && searchInput) {
      searchInput.value = initQ;
    }

    function syncPressedStates() {
      chipBtns.forEach(function (b) {
        b.setAttribute('aria-pressed', b.dataset.dirFilter === activeFilter ? 'true' : 'false');
      });
      tabBtns.forEach(function (b) {
        const isOn = b.dataset.dirTab === activeTab;
        b.setAttribute('aria-pressed', isOn ? 'true' : 'false');
        b.classList.toggle('is-active', isOn);
      });
    }

    function applyFilterAndSort() {
      const q = searchInput ? searchInput.value.trim().toLowerCase() : '';
      const sortMode = sortSelect ? sortSelect.value : 'default';
      let totalVisible = 0;

      sections.forEach(function (sec) {
        const secKind = sec.dataset.sectionKind || '';
        const sectionTabMatch = activeTab === 'all' || secKind === activeTab;
        const grid = sec.querySelector('.entity-grid');
        const cards = Array.prototype.slice.call(sec.querySelectorAll('[data-dir-item]'));
        let secVisible = 0;

        cards.forEach(function (card) {
          let ok = sectionTabMatch;

          if (ok && q) {
            const hay = (card.dataset.search || '').toLowerCase();
            if (!hay.includes(q)) ok = false;
          }

          if (ok && activeFilter !== 'all') {
            if (activeFilter === 'free') {
              ok = card.dataset.free === '1';
            } else if (activeFilter === 'opensource') {
              ok = card.dataset.opensource === '1';
            } else if (activeFilter === 'hot') {
              ok = card.dataset.hot === '1';
            } else if (activeFilter === 'domestic') {
              ok = card.dataset.region === 'domestic';
            } else if (activeFilter === 'global') {
              ok = card.dataset.region === 'global';
            } else if (activeFilter === 'api') {
              ok = card.dataset.api === '1';
            } else {
              // Exact source or type match (e.g. OpenRouter / HuggingFace / agent type)
              ok = (card.dataset.source || '') === activeFilter || (card.dataset.type || '') === activeFilter;
            }
          }

          card.classList.toggle('hidden', !ok);
          if (ok) secVisible++;
        });

        if (grid && sortMode && sortMode !== 'default') {
          const sorted = cards.slice().sort(function (a, b) {
            if (sortMode === 'stars') {
              return (Number(b.dataset.stars || 0) - Number(a.dataset.stars || 0))
                || (Number(a.dataset.idx || 0) - Number(b.dataset.idx || 0));
            }
            if (sortMode === 'score') {
              return (Number(b.dataset.score || 0) - Number(a.dataset.score || 0))
                || (Number(b.dataset.stars || 0) - Number(a.dataset.stars || 0));
            }
            if (sortMode === 'hot') {
              return (Number(b.dataset.hot || 0) - Number(a.dataset.hot || 0))
                || (Number(b.dataset.stars || 0) - Number(a.dataset.stars || 0));
            }
            if (sortMode === 'name') {
              return String(a.dataset.name || '').localeCompare(String(b.dataset.name || ''), 'zh-CN');
            }
            return Number(a.dataset.idx || 0) - Number(b.dataset.idx || 0);
          });
          sorted.forEach(function (c) { grid.appendChild(c); });
        } else if (grid && sortMode === 'default') {
          const origOrder = cards.slice().sort(function (a, b) {
            return Number(a.dataset.idx || 0) - Number(b.dataset.idx || 0);
          });
          origOrder.forEach(function (c) { grid.appendChild(c); });
        }

        const badge = sec.querySelector('[data-section-count]');
        if (badge) badge.textContent = secVisible + ' 个';
        sec.classList.toggle('hidden', secVisible === 0);
        totalVisible += secVisible;
      });

      jumpPills.forEach(function (pill) {
        const targetSec = document.getElementById(pill.dataset.jumpTarget);
        if (targetSec) {
          pill.classList.toggle('hidden', targetSec.classList.contains('hidden'));
        }
      });

      if (statusEl) {
        statusEl.textContent = '当前显示 ' + totalVisible + ' 项';
      }
      if (emptyEl) {
        emptyEl.classList.toggle('hidden', totalVisible > 0);
      }
    }

    chipBtns.forEach(function (btn) {
      btn.addEventListener('click', function () {
        activeFilter = btn.dataset.dirFilter || 'all';
        syncPressedStates();
        applyFilterAndSort();
      });
    });

    tabBtns.forEach(function (btn) {
      btn.addEventListener('click', function () {
        activeTab = btn.dataset.dirTab || 'all';
        syncPressedStates();
        applyFilterAndSort();
      });
    });

    if (searchInput) {
      let timer = null;
      searchInput.addEventListener('input', function () {
        window.clearTimeout(timer);
        timer = window.setTimeout(applyFilterAndSort, 100);
      });
    }

    if (sortSelect) {
      sortSelect.addEventListener('change', applyFilterAndSort);
    }

    if (resetBtn) {
      resetBtn.addEventListener('click', function () {
        activeFilter = 'all';
        activeTab = 'all';
        if (searchInput) searchInput.value = '';
        if (sortSelect) sortSelect.value = 'default';
        syncPressedStates();
        applyFilterAndSort();
      });
    }

    syncPressedStates();
    applyFilterAndSort();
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
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
