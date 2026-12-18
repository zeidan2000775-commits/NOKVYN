/* NOKVYN — Complete Frontend Application Controller (13 Screens + Smart Player + CORE AI + Analytics) */
(function () {
  'use strict';

  const ICONS = window.NOKVYN_ICONS;
  const I18N = window.NOKVYN_I18N;

  const state = {
    lang: 'ar',
    route: 'home',
    auth: { initialized: false, authenticated: false, dashboard_unlocked: false, vault_unlocked: false, display_name: '' },
    settings: null,
    videos: [],
    folders: [],
    playlists: [],
    subscriptions: [],
    activeVideoId: null,
    activeDetail: null,
    ytPlayer: null,
    ytApiReady: false,
    progressInterval: null,
    abLoop: { a: null, b: null, active: false },
    sleepTimerId: null,
    pomodoro: { active: false, secondsLeft: 1500, intervalId: null },
    visualFilter: { brightness: 100, contrast: 100, sepia: 0 },
    audioDim: false,
    ambientGlow: true,
    activeFolderId: null,
    activeTopic: '',
    searchQuery: '',
    ytSearchResults: []
  };

  const t = (k) => (I18N[state.lang] && I18N[state.lang][k]) || k;

  function esc(str) {
    return String(str ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function fmtTime(sec) {
    const s = Math.max(0, Math.floor(Number(sec) || 0));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const r = s % 60;
    return h > 0 ? `${h}:${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}` : `${m}:${String(r).padStart(2, '0')}`;
  }

  function toast(msg) {
    const stack = document.getElementById('toast-stack');
    const el = document.createElement('div');
    el.className = 'toast';
    el.textContent = msg;
    stack.appendChild(el);
    setTimeout(() => el.remove(), 3400);
  }

  async function api(path, options = {}) {
    const opts = {
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
      ...options
    };
    if (opts.body && typeof opts.body !== 'string') opts.body = JSON.stringify(opts.body);
    const resp = await fetch(path, opts);
    const ct = resp.headers.get('content-type') || '';
    const data = ct.includes('application/json') ? await resp.json() : await resp.text();
    if (!resp.ok) {
      throw new Error((data && data.detail) || `HTTP ${resp.status}`);
    }
    return data;
  }

  // ---------- Language & Direction ----------
  function applyLang(lang) {
    state.lang = lang === 'en' ? 'en' : 'ar';
    document.documentElement.lang = state.lang;
    document.documentElement.dir = state.lang === 'ar' ? 'rtl' : 'ltr';
    document.getElementById('lang-toggle-btn').textContent = state.lang === 'ar' ? 'EN' : 'عربي';
    document.getElementById('global-search-input').placeholder = t('search_placeholder');
    document.getElementById('personal-badge').textContent = t('personal_badge');
    document.getElementById('offline-banner').textContent = t('offline_msg');
    document.getElementById('quick-import-btn').innerHTML = `${ICONS.plus}<span>${t('import_btn')}</span>`;
    renderNav();
  }

  // ---------- Navigation Shell ----------
  const NAV_ITEMS = [
    { group: 'nav_main', id: 'home', icon: 'home' },
    { group: 'nav_main', id: 'recommended', icon: 'compass' },
    { group: 'nav_main', id: 'search', icon: 'search' },
    { group: 'nav_main', id: 'watch', icon: 'play' },
    { group: 'nav_library', id: 'history', icon: 'history' },
    { group: 'nav_library', id: 'watch_later', icon: 'clock' },
    { group: 'nav_library', id: 'favorites', icon: 'star' },
    { group: 'nav_library', id: 'subscriptions', icon: 'rss' },
    { group: 'nav_library', id: 'channels', icon: 'tv' },
    { group: 'nav_library', id: 'playlists', icon: 'list' },
    { group: 'nav_intel', id: 'ai_hub', icon: 'cpu', cls: 'ai-accent' },
    { group: 'nav_intel', id: 'dashboard', icon: 'shield' },
    { group: 'nav_intel', id: 'settings', icon: 'settings' }
  ];

  function renderNav() {
    const nav = document.getElementById('sidebar-nav');
    const groups = ['nav_main', 'nav_library', 'nav_intel'];
    nav.innerHTML = groups.map((g) => {
      const items = NAV_ITEMS.filter((i) => i.group === g);
      return `<div class="nav-section-label">${t(g)}</div>` + items.map((i) => `
        <button class="nav-item ${i.cls || ''} ${state.route === i.id ? 'active' : ''}" data-route="${i.id}">
          ${ICONS[i.icon]}<span>${t(i.id)}</span>
        </button>
      `).join('');
    }).join('');

    nav.querySelectorAll('.nav-item').forEach((btn) => {
      btn.addEventListener('click', () => {
        document.getElementById('sidebar').classList.remove('open');
        navigate(btn.dataset.route);
      });
    });

    const mobileTabs = ['home', 'search', 'ai_hub', 'playlists', 'dashboard'];
    const mNav = document.getElementById('mobile-bottom-nav');
    mNav.innerHTML = mobileTabs.map((id) => {
      const item = NAV_ITEMS.find((x) => x.id === id);
      return `<button class="mobile-nav-btn ${state.route === id ? 'active' : ''}" data-route="${id}">
        ${ICONS[item.icon]}<span>${t(id)}</span>
      </button>`;
    }).join('');
    mNav.querySelectorAll('.mobile-nav-btn').forEach((b) => b.addEventListener('click', () => navigate(b.dataset.route)));
  }

  async function navigate(route, params = {}) {
    if (state.progressInterval) {
      clearInterval(state.progressInterval);
      state.progressInterval = null;
    }
    state.route = route;
    if (params.videoId) state.activeVideoId = params.videoId;
    renderNav();
    const container = document.getElementById('main-content');
    container.innerHTML = `<div class="glass-panel" style="text-align:center;padding:40px;color:var(--text-secondary)">جاري التحميل...</div>`;

    try {
      switch (route) {
        case 'home': await renderHome(container); break;
        case 'recommended': await renderRecommended(container); break;
        case 'search': await renderSearch(container); break;
        case 'watch': await renderWatch(container); break;
        case 'history': await renderVideoCollection(container, 'history', t('history'), 'سجل مشاهداتك الزمني مع حفظ دقيق لموضع التوقف.'); break;
        case 'watch_later': await renderVideoCollection(container, 'watch_later', t('watch_later'), 'قائمة الفيديوهات المؤجلة للمشاهدة المركزة.'); break;
        case 'favorites': await renderVideoCollection(container, 'favorites', t('favorites'), 'المحتوى عالي القيمة الذي قمت بتمييزه.'); break;
        case 'subscriptions': await renderSubscriptions(container); break;
        case 'channels': await renderChannels(container); break;
        case 'playlists': await renderPlaylists(container); break;
        case 'ai_hub': await renderAIHub(container); break;
        case 'dashboard': await renderDashboard(container); break;
        case 'settings': await renderSettings(container); break;
        default: await renderHome(container);
      }
    } catch (err) {
      container.innerHTML = `<div class="empty-state">${ICONS.shield}<h3>تعذر تحميل الصفحة</h3><p>${esc(err.message)}</p></div>`;
    }
  }

  // ---------- Auth & Setup Screen ----------
  function renderAuthOverlay() {
    const ov = document.getElementById('auth-overlay');
    const shell = document.getElementById('app-shell');
    ov.classList.remove('hidden');
    shell.classList.add('hidden');

    if (!state.auth.initialized) {
      ov.innerHTML = `
        <div class="auth-card">
          <div class="auth-logo">
            <img src="/brand/logo-icon.svg" alt="NOKVYN" />
            <h1>NOKVYN</h1>
            <p>الإعداد الأولي لحسابك الشخصي الخاص — بياناتك مشفرة ومحفوظة محلياً لك وحدك.</p>
          </div>
          <form id="setup-form">
            <div class="field-group"><label>الاسم المعروض</label><input class="input" name="display_name" required value="المالك" /></div>
            <div class="field-group"><label>كلمة المرور الرئيسية (6 أحرف على الأقل)</label><input class="input" type="password" name="password" required minlength="6" /></div>
            <div class="field-group"><label>رمز PIN للوحة التحكم الشخصية (4-8 أرقام)</label><input class="input ltr-num" type="password" name="dashboard_pin" required minlength="4" maxlength="8" /></div>
            <div class="field-group"><label>رمز PIN للخزنة الخاصة (4-8 أرقام)</label><input class="input ltr-num" type="password" name="vault_pin" required minlength="4" maxlength="8" /></div>
            <button type="submit" class="btn btn-primary" style="width:100%;margin-top:8px">إنشاء المساحة الخاصة والبدء</button>
          </form>
        </div>`;
      document.getElementById('setup-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        try {
          await api('/api/auth/setup', { method: 'POST', body: Object.fromEntries(fd.entries()) });
          toast('تم إعداد مساحتك الخاصة بنجاح.');
          await bootApp();
        } catch (err) { toast(err.message); }
      });
    } else {
      ov.innerHTML = `
        <div class="auth-card">
          <div class="auth-logo">
            <img src="/brand/logo-icon.svg" alt="NOKVYN" />
            <h1>NOKVYN</h1>
            <p>مساحة فيديو شخصية محمية — أدخل كلمة المرور للمتابعة.</p>
          </div>
          <form id="login-form">
            <div class="field-group"><label>كلمة المرور الرئيسية</label><input class="input" type="password" name="password" required autofocus /></div>
            <button type="submit" class="btn btn-primary" style="width:100%;margin-top:8px">فتح التطبيق</button>
          </form>
        </div>`;
      document.getElementById('login-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        try {
          await api('/api/auth/login', { method: 'POST', body: { password: fd.get('password') } });
          await bootApp();
        } catch (err) { toast(err.message); }
      });
    }
  }

  // ---------- Video Card Component ----------
  function videoCardHTML(v, showScore = null) {
    const pct = v.duration_seconds > 0 ? Math.min(100, Math.round((v.resume_seconds / v.duration_seconds) * 100)) : 0;
    return `
      <article class="video-card">
        <div class="thumb-wrap" data-open-video="${esc(v.video_id)}">
          <img src="${esc(v.thumbnail_url || `https://i.ytimg.com/vi/${v.video_id}/hqdefault.jpg`)}" alt="${esc(v.title)}" loading="lazy" />
          <span class="topic-badge">${esc(v.topic || 'عام')}</span>
          ${v.duration_seconds ? `<span class="duration-badge ltr-num">${fmtTime(v.duration_seconds)}</span>` : ''}
          ${pct > 0 ? `<div class="progress-track"><div class="progress-fill" style="width:${pct}%"></div></div>` : ''}
        </div>
        <div class="video-body">
          <div class="video-title" data-open-video="${esc(v.video_id)}">${esc(v.title)}</div>
          <div class="video-meta">
            <span>${esc(v.channel_title || 'YouTube')}</span>
            ${showScore !== null ? `<span class="ltr-num" style="color:var(--accent-cyan)">ملاءمة ${showScore}</span>` : (v.resume_seconds > 0 ? `<span class="ltr-num" style="color:var(--accent-gold)">توقف عند ${fmtTime(v.resume_seconds)}</span>` : '')}
          </div>
          <div class="video-actions">
            <button class="btn btn-primary btn-sm" data-open-video="${esc(v.video_id)}">${ICONS.play}<span>مشاهدة</span></button>
            <button class="btn btn-sm" data-toggle-fav="${esc(v.video_id)}" data-val="${v.is_favorite ? 0 : 1}" title="المفضلة" style="${v.is_favorite ? 'color:var(--accent-gold);border-color:var(--border-strong)' : ''}">${ICONS.star}</button>
            <button class="btn btn-sm" data-toggle-wl="${esc(v.video_id)}" data-val="${v.is_watch_later ? 0 : 1}" title="المشاهدة لاحقاً" style="${v.is_watch_later ? 'color:var(--accent-cyan)' : ''}">${ICONS.clock}</button>
            <button class="btn btn-sm" data-archive-vid="${esc(v.video_id)}" title="أرشفة">${ICONS.archive}</button>
          </div>
        </div>
      </article>`;
  }

  function bindVideoCardActions(root) {
    root.querySelectorAll('[data-open-video]').forEach((el) => {
      el.addEventListener('click', () => navigate('watch', { videoId: el.dataset.openVideo }));
    });
    root.querySelectorAll('[data-toggle-fav]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        await api(`/api/videos/${btn.dataset.toggleFav}`, { method: 'PATCH', body: { is_favorite: btn.dataset.val === '1' } });
        toast('تم تحديث المفضلة.');
        navigate(state.route);
      });
    });
    root.querySelectorAll('[data-toggle-wl]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        await api(`/api/videos/${btn.dataset.toggleWl}`, { method: 'PATCH', body: { is_watch_later: btn.dataset.val === '1' } });
        toast('تم تحديث قائمة المشاهدة لاحقاً.');
        navigate(state.route);
      });
    });
    root.querySelectorAll('[data-archive-vid]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        await api(`/api/videos/${btn.dataset.archiveVid}`, { method: 'PATCH', body: { is_archived: true } });
        toast('تم نقل الفيديو إلى الأرشيف.');
        navigate(state.route);
      });
    });
  }

  // ---------- Screen 1: Home ----------
  async function renderHome(container) {
    const [vidResp, folResp] = await Promise.all([
      api(`/api/videos?view=all${state.activeFolderId ? `&folder_id=${state.activeFolderId}` : ''}${state.activeTopic ? `&topic=${encodeURIComponent(state.activeTopic)}` : ''}`),
      api('/api/folders')
    ]);
    state.videos = vidResp.items;
    state.folders = folResp.items;
    const resumeList = state.videos.filter((v) => v.resume_seconds > 0 && !v.is_watched).slice(0, 4);

    container.innerHTML = `
      <div class="page-header">
        <div>
          <h1 class="page-title">${ICONS.home}<span>مرحباً، ${esc(state.auth.display_name || 'المالك')}</span></h1>
          <p class="page-subtitle">مساحتك الشخصية المنظمة للمشاهدة المركزة — بدون خوارزميات تشتيت.</p>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <button id="toggle-zerofeed" class="btn btn-sm">${state.settings?.zero_feed_mode ? 'إيقاف وضع التركيز الخالي' : 'تفعيل وضع التركيز الخالي'}</button>
          <button id="new-folder-btn" class="btn btn-sm">${ICONS.folder}<span>مجلد جديد</span></button>
          <button id="home-import-btn" class="btn btn-primary btn-sm">${ICONS.plus}<span>إضافة رابط YouTube</span></button>
        </div>
      </div>

      ${state.settings?.zero_feed_mode ? `
        <div class="glass-panel" style="margin-bottom:20px;border-color:rgba(56,189,248,0.35)">
          <strong>وضع التركيز الخالي (Zero-Feed Mode) مفعّل</strong>
          <p style="color:var(--text-secondary);font-size:0.88rem;margin-top:4px">تم إخفاء الخلاصات والمقترحات. استخدم شريط البحث أو قائمة المشاهدة لاحقاً فقط.</p>
        </div>` : ''}

      <div class="chips-row">
        <button class="chip ${!state.activeFolderId ? 'active' : ''}" data-folder="">الكل (${state.videos.length})</button>
        ${state.folders.filter((f) => !f.is_vault).map((f) => `
          <button class="chip ${state.activeFolderId === f.id ? 'active' : ''}" data-folder="${f.id}">${esc(f.name)} (${f.video_count})</button>
        `).join('')}
      </div>

      ${resumeList.length && !state.settings?.zero_feed_mode ? `
        <h2 style="font-size:1.05rem;margin-bottom:12px;color:var(--accent-gold-bright)">استكمل من حيث توقفت</h2>
        <div class="video-grid" style="margin-bottom:26px">${resumeList.map((v) => videoCardHTML(v)).join('')}</div>
      ` : ''}

      <h2 style="font-size:1.05rem;margin-bottom:12px">مكتبتك الشخصية</h2>
      ${state.videos.length ? `<div class="video-grid">${state.videos.map((v) => videoCardHTML(v)).join('')}</div>` : `
        <div class="empty-state">
          ${ICONS.play}
          <h3>مكتبتك جاهزة لاستقبال أول فيديو حقيقي</h3>
          <p>الصق أي رابط فيديو من YouTube لإضافته وتشغيله عبر المشغل الرسمي مع أدوات CORE AI والملاحظات الزمنية، أو اربط حساب Google من الإعدادات.</p>
          <button id="empty-import-btn" class="btn btn-primary" style="margin-top:14px">${ICONS.plus}<span>إضافة فيديو YouTube الآن</span></button>
        </div>`}
    `;

    container.querySelectorAll('[data-folder]').forEach((c) => {
      c.addEventListener('click', () => {
        state.activeFolderId = c.dataset.folder ? Number(c.dataset.folder) : null;
        renderHome(container);
      });
    });
    document.getElementById('home-import-btn').addEventListener('click', openImportModal);
    const emptyBtn = document.getElementById('empty-import-btn');
    if (emptyBtn) emptyBtn.addEventListener('click', openImportModal);
    document.getElementById('new-folder-btn').addEventListener('click', openNewFolderModal);
    document.getElementById('toggle-zerofeed').addEventListener('click', async () => {
      state.settings = await api('/api/settings', { method: 'PUT', body: { zero_feed_mode: !state.settings.zero_feed_mode } });
      renderHome(container);
    });
    bindVideoCardActions(container);
  }

  // ---------- Screen 2: Recommended ----------
  async function renderRecommended(container) {
    const rec = await api('/api/ai/recommendations');
    container.innerHTML = `
      <div class="page-header">
        <div>
          <h1 class="page-title">${ICONS.compass}<span>${t('recommended')}</span></h1>
          <p class="page-subtitle">ترتيب ذكي مبني على جلسات مشاهدتك الفعلية، تقييماتك الشخصية، والمواضيع التي تهتم بها.</p>
        </div>
      </div>
      ${rec.top_topics.length ? `<div class="chips-row">${rec.top_topics.map((tp) => `<span class="chip active">${esc(tp)}</span>`).join('')}</div>` : ''}
      ${rec.items.length ? `<div class="video-grid">${rec.items.map((x) => videoCardHTML(x.video, x.score)).join('')}</div>` : `
        <div class="empty-state">${ICONS.compass}<h3>لا توجد توصيات بعد</h3><p>أضف بعض الفيديوهات وشاهدها ليبدأ المحرك التحليلي في ترتيب أولوياتك المعرفية.</p></div>`}
    `;
    bindVideoCardActions(container);
  }

  // ---------- Screen 3: Advanced Search ----------
  async function renderSearch(container) {
    const q = state.searchQuery || '';
    const libResp = await api(`/api/videos?view=all&q=${encodeURIComponent(q)}`);
    container.innerHTML = `
      <div class="page-header">
        <div>
          <h1 class="page-title">${ICONS.search}<span>${t('search')}</span></h1>
          <p class="page-subtitle">ابحث داخل عناوين مكتبتك، النصوص والتفريغات المنطوقة، الملاحظات الزمنية، أو عبر YouTube Data API v3 الرسمي.</p>
        </div>
      </div>
      <div class="glass-panel" style="margin-bottom:20px">
        <form id="adv-search-form" style="display:grid;grid-template-columns:1fr auto auto auto;gap:10px;align-items:center">
          <input class="input" id="adv-q" value="${esc(q)}" placeholder="اكتب كلمة مفتاحية، موضوع، أو عبارة منطوقة داخل النص..." />
          <select class="select" id="adv-duration" style="width:auto">
            <option value="any">أي مدة</option>
            <option value="short">قصير (&lt; 4 د)</option>
            <option value="medium">متوسط (4-20 د)</option>
            <option value="long">طويل (&gt; 20 د)</option>
          </select>
          <select class="select" id="adv-order" style="width:auto">
            <option value="relevance">الأكثر صلة</option>
            <option value="date">الأحدث</option>
            <option value="viewCount">الأعلى مشاهدة</option>
          </select>
          <button type="submit" class="btn btn-primary">${ICONS.search}<span>بحث</span></button>
        </form>
        <div style="margin-top:12px;display:flex;gap:8px;flex-wrap:wrap">
          <button id="btn-yt-live-search" class="btn btn-ai btn-sm">بحث مباشر في YouTube API الرسمي</button>
        </div>
      </div>

      <h2 style="font-size:1.02rem;margin-bottom:12px">نتائج مكتبتك المحلية والنصوص (${libResp.count})</h2>
      ${libResp.items.length ? `<div class="video-grid" style="margin-bottom:26px">${libResp.items.map((v) => videoCardHTML(v)).join('')}</div>` : `<div class="empty-state" style="margin-bottom:24px"><h3>لا توجد نتائج محلية مطابقة</h3><p>جرب كلمات أخرى أو استخدم البحث المباشر في YouTube.</p></div>`}

      <div id="yt-live-results"></div>
    `;

    bindVideoCardActions(container);
    document.getElementById('adv-search-form').addEventListener('submit', (e) => {
      e.preventDefault();
      state.searchQuery = document.getElementById('adv-q').value.trim();
      renderSearch(container);
    });
    document.getElementById('btn-yt-live-search').addEventListener('click', async () => {
      const term = document.getElementById('adv-q').value.trim();
      if (!term) return toast('اكتب عبارة البحث أولاً.');
      const resBox = document.getElementById('yt-live-results');
      resBox.innerHTML = `<div class="glass-panel">جاري البحث عبر YouTube Data API v3 الرسمي...</div>`;
      try {
        const dur = document.getElementById('adv-duration').value;
        const ord = document.getElementById('adv-order').value;
        const data = await api(`/api/youtube/search?q=${encodeURIComponent(term)}&duration=${dur}&order=${ord}`);
        resBox.innerHTML = `
          <h2 style="font-size:1.02rem;margin-bottom:12px;color:var(--accent-cyan)">نتائج YouTube الرسمية (${data.items.length})${data.filtered_out ? ` — تم حجب ${data.filtered_out} عبر درع الكلمات` : ''}</h2>
          <div class="video-grid">
            ${data.items.map((it) => `
              <article class="video-card">
                <div class="thumb-wrap"><img src="${esc(it.thumbnail_url)}" alt="${esc(it.title)}" />${it.duration_seconds ? `<span class="duration-badge ltr-num">${fmtTime(it.duration_seconds)}</span>` : ''}</div>
                <div class="video-body">
                  <div class="video-title">${esc(it.title)}</div>
                  <div class="video-meta"><span>${esc(it.channel_title)}</span></div>
                  <div class="video-actions">
                    <button class="btn btn-primary btn-sm" data-import-yt="${esc(it.video_id)}" data-title="${esc(it.title)}" data-ch="${esc(it.channel_title)}" data-dur="${it.duration_seconds}">${ICONS.plus}<span>حفظ ومشاهدة</span></button>
                  </div>
                </div>
              </article>
            `).join('')}
          </div>`;
        resBox.querySelectorAll('[data-import-yt]').forEach((b) => {
          b.addEventListener('click', async () => {
            await api('/api/videos/import', {
              method: 'POST',
              body: { url_or_id: b.dataset.importYt, title: b.dataset.title, channel_title: b.dataset.ch, duration_seconds: Number(b.dataset.dur) || 0 }
            });
            toast('تمت إضافة الفيديو إلى مكتبتك.');
            navigate('watch', { videoId: b.dataset.importYt });
          });
        });
      } catch (err) {
        resBox.innerHTML = `<div class="glass-panel" style="border-color:rgba(245,158,11,0.4)"><strong>يتطلب البحث المباشر إعداد YouTube API</strong><p style="color:var(--text-secondary);font-size:0.88rem;margin-top:6px">${esc(err.message)}</p></div>`;
      }
    });
  }

  // ---------- Screen 4: Smart Watch Page ----------
  function ensureYouTubeIframeAPI(callback) {
    if (window.YT && window.YT.Player) return callback();
    window.onYouTubeIframeAPIReady = () => { state.ytApiReady = true; callback(); };
    if (!document.getElementById('yt-iframe-api-script')) {
      const s = document.createElement('script');
      s.id = 'yt-iframe-api-script';
      s.src = 'https://www.youtube.com/iframe_api';
      document.head.appendChild(s);
    }
  }

  async function renderWatch(container) {
    if (!state.activeVideoId) {
      const list = await api('/api/videos?view=all');
      if (list.items.length) state.activeVideoId = list.items[0].video_id;
    }
    if (!state.activeVideoId) {
      container.innerHTML = `<div class="empty-state">${ICONS.play}<h3>لا يوجد فيديو محدد للتشغيل</h3><p>أضف رابط فيديو YouTube من الزر العلوي لتشغيله في المشغل الذكي الرسمي.</p></div>`;
      return;
    }

    const detail = await api(`/api/videos/${state.activeVideoId}`);
    state.activeDetail = detail;
    const v = detail.video;
    state.abLoop = { a: null, b: null, active: false };

    container.innerHTML = `
      <div class="watch-layout">
        <div>
          <div id="player-shell" class="player-shell ${state.ambientGlow ? 'ambient-active' : ''}">
            <div class="player-aspect" id="player-filter-wrap">
              <div id="yt-player-mount"></div>
              <div id="audio-dim-cover" class="audio-dim-cover hidden">
                ${ICONS.play}
                <strong>وضع الاستماع الصوتي المعتم</strong>
                <button id="exit-dim-btn" class="btn btn-sm">إظهار الصورة</button>
              </div>
            </div>
            <div class="control-strip">
              <select id="speed-select" class="select" style="width:auto;padding:6px 10px">
                ${[0.5, 0.75, 1, 1.25, 1.5, 1.75, 2, 2.5, 3].map((sp) => `<option value="${sp}" ${(state.settings?.default_speed || 1) === sp ? 'selected' : ''}>${sp}x</option>`).join('')}
              </select>
              <span id="speed-remaining" class="chip ltr-num" style="cursor:default">المتبقي: --:--</span>
              <button id="btn-ab-a" class="btn btn-sm">نقطة A</button>
              <button id="btn-ab-b" class="btn btn-sm">نقطة B</button>
              <button id="btn-ab-toggle" class="btn btn-sm">تكرار A-B</button>
              <button id="btn-ambient" class="btn btn-sm">إضاءة محيطية</button>
              <button id="btn-audio-dim" class="btn btn-sm">وضع صوتي</button>
              <button id="btn-pomodoro" class="btn btn-sm">تركيز 25د</button>
              <button id="btn-sleep" class="btn btn-sm">مؤقت نوم</button>
              <button id="btn-save-pos" class="btn btn-primary btn-sm">حفظ الموضع</button>
            </div>
          </div>

          <div class="glass-panel" style="margin-top:16px">
            <div style="display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;align-items:flex-start">
              <div>
                <h1 style="font-size:1.25rem;font-weight:700">${esc(v.title)}</h1>
                <p style="color:var(--text-secondary);font-size:0.88rem;margin-top:4px">${esc(v.channel_title || 'YouTube')} • تصنيف: <strong style="color:var(--accent-gold)">${esc(v.topic)}</strong></p>
              </div>
              <div style="display:flex;gap:6px;flex-wrap:wrap">
                <button id="w-fav" class="btn btn-sm">${ICONS.star}<span>${v.is_favorite ? 'مفضل' : 'تفضيل'}</span></button>
                <button id="w-wl" class="btn btn-sm">${ICONS.clock}<span>${v.is_watch_later ? 'في لاحقاً' : 'لاحقاً'}</span></button>
                <button id="w-vault" class="btn btn-sm">${ICONS.lock}<span>${v.is_vault ? 'بالخزنة' : 'نقل للخزنة'}</span></button>
                <a class="btn btn-sm" href="/api/videos/${esc(v.video_id)}/export-markdown" download="${esc(v.video_id)}.md" style="text-decoration:none">${ICONS.download}<span>تصدير Markdown</span></a>
              </div>
            </div>

            <!-- Visual Calibrator -->
            <div style="margin-top:14px;padding-top:14px;border-top:1px solid var(--border-subtle);display:flex;flex-wrap:wrap;gap:16px;align-items:center;font-size:0.82rem;color:var(--text-secondary)">
              <label>السطوع <input type="range" id="cal-bright" min="50" max="140" value="100" /></label>
              <label>التباين <input type="range" id="cal-contrast" min="70" max="150" value="100" /></label>
              <label>فلتر راحة العين <input type="range" id="cal-sepia" min="0" max="60" value="0" /></label>
            </div>

            <!-- 3-Axis Personal Value Rating Matrix -->
            <div style="margin-top:14px;padding-top:14px;border-top:1px solid var(--border-subtle);display:flex;flex-wrap:wrap;gap:14px;align-items:center">
              <span style="font-size:0.84rem;color:var(--text-secondary)">تقييمك الشخصي (0-5):</span>
              <label style="font-size:0.82rem">الفائدة <input type="number" id="rate-u" class="input" style="width:62px;display:inline;padding:4px 8px" min="0" max="5" value="${v.rating_utility}" /></label>
              <label style="font-size:0.82rem">العمق <input type="number" id="rate-d" class="input" style="width:62px;display:inline;padding:4px 8px" min="0" max="5" value="${v.rating_depth}" /></label>
              <label style="font-size:0.82rem">إعادة المشاهدة <input type="number" id="rate-r" class="input" style="width:62px;display:inline;padding:4px 8px" min="0" max="5" value="${v.rating_rewatch}" /></label>
              <button id="save-ratings-btn" class="btn btn-sm">حفظ التقييم</button>
            </div>

            ${v.chapters.length ? `
              <div style="margin-top:16px;padding-top:14px;border-top:1px solid var(--border-subtle)">
                <strong style="font-size:0.9rem">الفصول المستخرجة تلقائياً</strong>
                <div class="chips-row" style="margin-top:8px;margin-bottom:0">
                  ${v.chapters.map((ch) => `<button class="chip" data-seek="${ch.time}"><span class="ltr-num">${fmtTime(ch.time)}</span> — ${esc(ch.title)}</button>`).join('')}
                </div>
              </div>` : ''}
          </div>
        </div>

        <!-- Right Sidebar: CORE AI + Notes + Transcript -->
        <div class="glass-panel">
          <div class="tabs" id="watch-side-tabs">
            <button class="tab-btn active" data-tab="ai">CORE AI</button>
            <button class="tab-btn" data-tab="notes">الملاحظات (${detail.notes.length})</button>
            <button class="tab-btn" data-tab="transcript">النص والتفريغ</button>
          </div>

          <div id="tab-ai">
            <div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:12px">
              <button class="btn btn-ai btn-sm" data-ai-task="summary">تلخيص ذكي</button>
              <button class="btn btn-ai btn-sm" data-ai-task="timeline">ملخص زمني</button>
              <button class="btn btn-ai btn-sm" data-ai-task="terms">شرح المصطلحات</button>
              <button class="btn btn-ai btn-sm" data-ai-task="flashcards">توليد بطاقات حفظ</button>
            </div>
            <form id="ai-qa-form" style="display:flex;gap:6px;margin-bottom:12px">
              <input class="input" id="ai-qa-input" placeholder="اسأل CORE AI عن محتوى الفيديو..." />
              <button type="submit" class="btn btn-primary btn-sm">اسأل</button>
            </form>
            <div id="ai-output-box" style="font-size:0.88rem;line-height:1.7;color:var(--text-secondary);white-space:pre-wrap">
              ${detail.insights.length ? formatInsight(detail.insights[0].response) : 'اختر أحد أزرار CORE AI بالأعلى أو اطرح سؤالاً حول الفيديو.'}
            </div>
          </div>

          <div id="tab-notes" class="hidden">
            <form id="add-note-form" style="margin-bottom:14px">
              <div style="display:flex;gap:6px;margin-bottom:8px">
                <select id="note-type" class="select" style="width:auto">
                  <option value="note">ملاحظة</option>
                  <option value="quote">اقتباس</option>
                  <option value="idea">فكرة سريعة</option>
                </select>
                <input id="note-ts" class="input ltr-num" type="number" min="0" value="${v.resume_seconds}" placeholder="الثانية" style="width:95px" />
                <button type="button" id="grab-ts-btn" class="btn btn-sm">الوقت الحالي</button>
              </div>
              <textarea id="note-content" class="textarea" placeholder="اكتب ملاحظتك أو اقتباسك المرتبط بهذه اللحظة..."></textarea>
              <button type="submit" class="btn btn-primary btn-sm" style="margin-top:8px;width:100%">حفظ الملاحظة</button>
            </form>
            <div style="display:flex;flex-direction:column;gap:8px">
              ${detail.notes.map((n) => `
                <div style="padding:10px;background:var(--bg-elevated);border-radius:10px;border:1px solid var(--border-subtle)">
                  <div style="display:flex;justify-content:space-between;font-size:0.78rem;color:var(--accent-gold);margin-bottom:4px">
                    <button class="chip ltr-num" style="padding:2px 8px" data-seek="${n.timestamp_seconds}">${fmtTime(n.timestamp_seconds)}</button>
                    <span>${esc(n.note_type)}</span>
                  </div>
                  <div style="font-size:0.86rem">${esc(n.content)}</div>
                </div>
              `).join('') || '<p style="color:var(--text-muted);font-size:0.85rem">لا توجد ملاحظات محفوظة لهذا الفيديو بعد.</p>'}
            </div>
          </div>

          <div id="tab-transcript" class="hidden">
            <p style="font-size:0.82rem;color:var(--text-secondary);margin-bottom:8px">الصق التفريغ النصي أو الترجمة المسموح بها لتفعيل البحث بالكلمات المنطوقة وتحليل CORE AI العميق واستخراج الفصول:</p>
            <textarea id="transcript-box" class="textarea" style="min-height:220px">${esc(v.transcript_text || '')}</textarea>
            <button id="save-transcript-btn" class="btn btn-primary btn-sm" style="margin-top:8px;width:100%">حفظ النص وتحديث الفصول</button>
          </div>
        </div>
      </div>
    `;

    // Initialize Official YouTube IFrame Player
    ensureYouTubeIframeAPI(() => {
      if (state.ytPlayer && typeof state.ytPlayer.destroy === 'function') {
        try { state.ytPlayer.destroy(); } catch (_) {}
      }
      state.ytPlayer = new window.YT.Player('yt-player-mount', {
        videoId: v.video_id,
        playerVars: {
          start: v.resume_seconds || 0,
          rel: 0,
          modestbranding: 1,
          playsinline: 1
        },
        events: {
          onReady: (ev) => {
            const sp = Number(document.getElementById('speed-select')?.value || 1);
            ev.target.setPlaybackRate(sp);
            updateRemainingTime();
          }
        }
      });
    });

    function getCurSec() {
      return state.ytPlayer && typeof state.ytPlayer.getCurrentTime === 'function' ? Math.floor(state.ytPlayer.getCurrentTime()) : (v.resume_seconds || 0);
    }

    function updateRemainingTime() {
      const el = document.getElementById('speed-remaining');
      if (!el) return;
      const dur = (state.ytPlayer && typeof state.ytPlayer.getDuration === 'function' ? state.ytPlayer.getDuration() : v.duration_seconds) || 0;
      const cur = getCurSec();
      const sp = Number(document.getElementById('speed-select')?.value || 1);
      if (dur > 0) {
        const realRem = Math.max(0, (dur - cur) / sp);
        el.textContent = `المتبقي فعلياً: ${fmtTime(realRem)}`;
      }
    }

    // Periodic A-B Loop & Auto-Save Progress
    state.progressInterval = setInterval(async () => {
      updateRemainingTime();
      if (state.ytPlayer && typeof state.ytPlayer.getPlayerState === 'function' && state.ytPlayer.getPlayerState() === 1) {
        const cur = getCurSec();
        if (state.abLoop.active && state.abLoop.a !== null && state.abLoop.b !== null && cur >= state.abLoop.b) {
          state.ytPlayer.seekTo(state.abLoop.a, true);
        }
      }
    }, 1000);

    // Controls bindings
    document.getElementById('speed-select').addEventListener('change', (e) => {
      const sp = Number(e.target.value);
      if (state.ytPlayer && state.ytPlayer.setPlaybackRate) state.ytPlayer.setPlaybackRate(sp);
      updateRemainingTime();
    });
    document.getElementById('btn-ab-a').addEventListener('click', () => { state.abLoop.a = getCurSec(); toast(`تم تعيين النقطة A عند ${fmtTime(state.abLoop.a)}`); });
    document.getElementById('btn-ab-b').addEventListener('click', () => { state.abLoop.b = getCurSec(); toast(`تم تعيين النقطة B عند ${fmtTime(state.abLoop.b)}`); });
    document.getElementById('btn-ab-toggle').addEventListener('click', (e) => {
      if (state.abLoop.a === null || state.abLoop.b === null || state.abLoop.b <= state.abLoop.a) {
        return toast('عيّن النقطة A ثم B بشكل صحيح أولاً.');
      }
      state.abLoop.active = !state.abLoop.active;
      e.target.classList.toggle('btn-primary', state.abLoop.active);
      toast(state.abLoop.active ? 'تم تفعيل تكرار المقطع A-B.' : 'تم إيقاف التكرار.');
    });
    document.getElementById('btn-ambient').addEventListener('click', () => {
      state.ambientGlow = !state.ambientGlow;
      document.getElementById('player-shell').classList.toggle('ambient-active', state.ambientGlow);
    });
    document.getElementById('btn-audio-dim').addEventListener('click', () => {
      document.getElementById('audio-dim-cover').classList.toggle('hidden');
    });
    document.getElementById('exit-dim-btn').addEventListener('click', () => {
      document.getElementById('audio-dim-cover').classList.add('hidden');
    });
    document.getElementById('btn-pomodoro').addEventListener('click', (e) => {
      if (state.pomodoro.active) {
        clearInterval(state.pomodoro.intervalId);
        state.pomodoro.active = false;
        e.target.textContent = 'تركيز 25د';
        return;
      }
      state.pomodoro.active = true;
      state.pomodoro.secondsLeft = 25 * 60;
      state.pomodoro.intervalId = setInterval(() => {
        state.pomodoro.secondsLeft -= 1;
        e.target.textContent = `تركيز ${fmtTime(state.pomodoro.secondsLeft)}`;
        if (state.pomodoro.secondsLeft <= 0) {
          clearInterval(state.pomodoro.intervalId);
          state.pomodoro.active = false;
          if (state.ytPlayer && state.ytPlayer.pauseVideo) state.ytPlayer.pauseVideo();
          toast('انتهت جلسة التركيز (25 دقيقة) — خذ استراحة قصيرة.');
        }
      }, 1000);
    });
    document.getElementById('btn-sleep').addEventListener('click', () => {
      const mins = prompt('إيقاف التشغيل تلقائياً بعد كم دقيقة؟', '20');
      if (!mins || isNaN(Number(mins))) return;
      clearTimeout(state.sleepTimerId);
      state.sleepTimerId = setTimeout(() => {
        if (state.ytPlayer && state.ytPlayer.pauseVideo) state.ytPlayer.pauseVideo();
        toast('مؤقت النوم: تم إيقاف الفيديو تلقائياً.');
      }, Number(mins) * 60000);
      toast(`تم ضبط مؤقت النوم على ${mins} دقيقة.`);
    });
    document.getElementById('btn-save-pos').addEventListener('click', async () => {
      const cur = getCurSec();
      const sp = Number(document.getElementById('speed-select').value || 1);
      const res = await api(`/api/videos/${v.video_id}/progress`, {
        method: 'POST',
        body: { resume_seconds: cur, watched_delta_seconds: Math.max(15, cur - (v.resume_seconds || 0)), speed_used: sp }
      });
      toast(`تم حفظ موضع التوقف (${fmtTime(cur)}) — مشاهدتك اليوم: ${res.today_watched_minutes} دقيقة.`);
      if (res.budget_exceeded) toast('تنبيه: تجاوزت ميزانية المشاهدة اليومية المحددة.');
    });

    // Visual Calibrator
    const applyFilter = () => {
      const b = document.getElementById('cal-bright').value;
      const c = document.getElementById('cal-contrast').value;
      const s = document.getElementById('cal-sepia').value;
      document.getElementById('player-filter-wrap').style.filter = `brightness(${b}%) contrast(${c}%) sepia(${s}%)`;
    };
    ['cal-bright', 'cal-contrast', 'cal-sepia'].forEach((id) => document.getElementById(id).addEventListener('input', applyFilter));

    // Flags & Ratings
    document.getElementById('w-fav').addEventListener('click', async () => {
      await api(`/api/videos/${v.video_id}`, { method: 'PATCH', body: { is_favorite: !v.is_favorite } });
      renderWatch(container);
    });
    document.getElementById('w-wl').addEventListener('click', async () => {
      await api(`/api/videos/${v.video_id}`, { method: 'PATCH', body: { is_watch_later: !v.is_watch_later } });
      renderWatch(container);
    });
    document.getElementById('w-vault').addEventListener('click', async () => {
      await api(`/api/videos/${v.video_id}`, { method: 'PATCH', body: { is_vault: !v.is_vault } });
      toast(v.is_vault ? 'تم إخراج الفيديو من الخزنة.' : 'تم نقل الفيديو إلى الخزنة الخاصة المقفلة.');
      navigate('home');
    });
    document.getElementById('save-ratings-btn').addEventListener('click', async () => {
      await api(`/api/videos/${v.video_id}`, {
        method: 'PATCH',
        body: {
          rating_utility: Number(document.getElementById('rate-u').value),
          rating_depth: Number(document.getElementById('rate-d').value),
          rating_rewatch: Number(document.getElementById('rate-r').value)
        }
      });
      toast('تم حفظ تقييمك الشخصي.');
    });

    // Seek buttons
    container.querySelectorAll('[data-seek]').forEach((btn) => {
      btn.addEventListener('click', () => {
        if (state.ytPlayer && state.ytPlayer.seekTo) state.ytPlayer.seekTo(Number(btn.dataset.seek), true);
      });
    });

    // Side Tabs
    container.querySelectorAll('#watch-side-tabs .tab-btn').forEach((tb) => {
      tb.addEventListener('click', () => {
        container.querySelectorAll('#watch-side-tabs .tab-btn').forEach((x) => x.classList.remove('active'));
        tb.classList.add('active');
        ['ai', 'notes', 'transcript'].forEach((k) => document.getElementById(`tab-${k}`).classList.toggle('hidden', tb.dataset.tab !== k));
      });
    });

    // CORE AI Actions
    container.querySelectorAll('[data-ai-task]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const out = document.getElementById('ai-output-box');
        out.textContent = 'جاري التحليل عبر CORE AI...';
        try {
          const res = await api('/api/ai/analyze', {
            method: 'POST',
            body: { video_id: v.video_id, task: btn.dataset.aiTask, save_flashcards: btn.dataset.aiTask === 'flashcards' }
          });
          out.innerHTML = formatInsight(res);
          if (btn.dataset.aiTask === 'flashcards') toast('تم حفظ بطاقات الاستذكار في مركز CORE AI.');
        } catch (err) { out.textContent = err.message; }
      });
    });
    document.getElementById('ai-qa-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const q = document.getElementById('ai-qa-input').value.trim();
      if (!q) return;
      const out = document.getElementById('ai-output-box');
      out.textContent = 'جاري البحث والإجابة...';
      const res = await api('/api/ai/analyze', { method: 'POST', body: { video_id: v.video_id, task: 'qa', question: q } });
      out.innerHTML = formatInsight(res);
    });

    // Notes & Transcript
    document.getElementById('grab-ts-btn').addEventListener('click', () => {
      document.getElementById('note-ts').value = getCurSec();
    });
    document.getElementById('add-note-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const content = document.getElementById('note-content').value.trim();
      if (!content) return;
      await api('/api/notes', {
        method: 'POST',
        body: {
          video_id: v.video_id,
          timestamp_seconds: Number(document.getElementById('note-ts').value) || 0,
          content,
          note_type: document.getElementById('note-type').value
        }
      });
      toast('تم حفظ الملاحظة الزمنية.');
      renderWatch(container);
    });
    document.getElementById('save-transcript-btn').addEventListener('click', async () => {
      await api(`/api/videos/${v.video_id}`, {
        method: 'PATCH',
        body: { transcript_text: document.getElementById('transcript-box').value }
      });
      toast('تم حفظ النص واستخراج الفصول تلقائياً.');
      renderWatch(container);
    });
  }

  function formatInsight(res) {
    if (!res) return '';
    const badge = res.engine_mode === 'gemini_cloud'
      ? `<span class="chip active" style="margin-bottom:8px;display:inline-block">محرك Gemini Cloud</span>`
      : `<span class="chip" style="margin-bottom:8px;display:inline-block">محرك التحليل المحلي (Local NLP)</span>`;
    let body = '';
    if (res.summary) body += `<p style="color:var(--text-primary);margin-bottom:8px">${esc(res.summary)}</p>`;
    if (res.answer && res.answer !== res.summary) body += `<p style="color:var(--text-primary);margin-bottom:8px">${esc(res.answer)}</p>`;
    if (res.key_points) body += `<ul style="padding-inline-start:18px;margin-bottom:8px">${res.key_points.map((p) => `<li>${esc(p)}</li>`).join('')}</ul>`;
    if (res.timeline && res.timeline.length) body += `<div style="margin-top:8px"><strong>الملخص الزمني:</strong>${res.timeline.map((c) => `<div><span class="ltr-num" style="color:var(--accent-gold)">${fmtTime(c.time)}</span> — ${esc(c.title)}</div>`).join('')}</div>`;
    if (res.terms) body += res.terms.map((tm) => `<div style="margin-bottom:6px"><strong style="color:var(--accent-cyan)">${esc(tm.term)}</strong>: ${esc(tm.context)}</div>`).join('');
    if (res.flashcards) body += res.flashcards.map((fc) => `<div style="padding:8px;background:var(--bg-elevated);border-radius:8px;margin-bottom:6px"><strong>س:</strong> ${esc(fc.front)}<br/><strong>ج:</strong> ${esc(fc.back)}</div>`).join('');
    return `${badge}<div>${body}</div>`;
  }

  // ---------- Screens 5, 6, 7: History / Watch Later / Favorites ----------
  async function renderVideoCollection(container, view, title, subtitle) {
    const resp = await api(`/api/videos?view=${view}`);
    const totalSec = resp.items.reduce((acc, v) => acc + (v.duration_seconds || 0), 0);
    container.innerHTML = `
      <div class="page-header">
        <div>
          <h1 class="page-title"><span>${esc(title)}</span></h1>
          <p class="page-subtitle">${esc(subtitle)} ${totalSec ? `• المدة الإجمالية: ${fmtTime(totalSec)}` : ''}</p>
        </div>
      </div>
      ${resp.items.length ? `<div class="video-grid">${resp.items.map((v) => videoCardHTML(v)).join('')}</div>` : `
        <div class="empty-state">${ICONS.list}<h3>القائمة فارغة حالياً</h3><p>أي فيديو تضيفه أو تشاهده سيظهر هنا تلقائياً.</p></div>`}
    `;
    bindVideoCardActions(container);
  }

  // ---------- Screen 8: Subscriptions ----------
  async function renderSubscriptions(container) {
    const resp = await api('/api/subscriptions');
    container.innerHTML = `
      <div class="page-header">
        <div>
          <h1 class="page-title">${ICONS.rss}<span>${t('subscriptions')}</span></h1>
          <p class="page-subtitle">قنواتك المزامنة رسمياً عبر Google OAuth أو المضافة يدوياً بتصنيفات مخصصة.</p>
        </div>
        <div style="display:flex;gap:8px">
          <button id="sync-yt-subs-btn" class="btn btn-ai btn-sm">مزامنة اشتراكات YouTube</button>
          <button id="add-sub-btn" class="btn btn-primary btn-sm">${ICONS.plus}<span>إضافة قناة</span></button>
        </div>
      </div>
      <div class="video-grid">
        ${resp.items.map((s) => `
          <div class="glass-panel" style="display:flex;flex-direction:column;gap:8px">
            <strong>${esc(s.title)}</strong>
            <span class="chip active" style="align-self:flex-start">${esc(s.custom_category)}</span>
            <p style="font-size:0.82rem;color:var(--text-secondary)">${esc((s.description || '').slice(0, 120))}</p>
            <button class="btn btn-danger btn-sm" style="margin-top:auto" data-del-sub="${esc(s.channel_id)}">${ICONS.trash}<span>إزالة</span></button>
          </div>
        `).join('') || `<div class="empty-state" style="grid-column:1/-1">${ICONS.rss}<h3>لا توجد اشتراكات بعد</h3><p>اربط حسابك بـ Google OAuth للمزامنة الرسمية أو أضف قنواتك المفضلة يدوياً.</p></div>`}
      </div>
    `;
    document.getElementById('sync-yt-subs-btn').addEventListener('click', async () => {
      try {
        const r = await api('/api/youtube/sync', { method: 'POST' });
        toast(`تمت مزامنة ${r.subscriptions_synced} قناة و${r.playlists_synced} قائمة تشغيل.`);
        renderSubscriptions(container);
      } catch (err) { toast(err.message); }
    });
    document.getElementById('add-sub-btn').addEventListener('click', async () => {
      const title = prompt('اسم القناة:');
      if (!title) return;
      const cat = prompt('التصنيف المخصص (مثال: تقنية، وثائقيات):', 'تقنية') || 'عام';
      await api('/api/subscriptions', { method: 'POST', body: { channel_id: 'ch_' + Date.now(), title, custom_category: cat } });
      renderSubscriptions(container);
    });
    container.querySelectorAll('[data-del-sub]').forEach((b) => {
      b.addEventListener('click', async () => {
        await api(`/api/subscriptions/${encodeURIComponent(b.dataset.delSub)}`, { method: 'DELETE' });
        renderSubscriptions(container);
      });
    });
  }

  // ---------- Screen 9: Channels ----------
  async function renderChannels(container) {
    const resp = await api('/api/videos?view=all');
    const grouped = {};
    resp.items.forEach((v) => {
      const ch = v.channel_title || 'قنوات أخرى';
      if (!grouped[ch]) grouped[ch] = [];
      grouped[ch].push(v);
    });
    const keys = Object.keys(grouped);
    container.innerHTML = `
      <div class="page-header">
        <div>
          <h1 class="page-title">${ICONS.tv}<span>${t('channels')}</span></h1>
          <p class="page-subtitle">القنوات الموجودة في مكتبتك مع عدد الفيديوهات المحفوظة لكل قناة.</p>
        </div>
      </div>
      ${keys.length ? `<div class="video-grid">${keys.map((ch) => `
        <div class="glass-panel">
          <h3 style="margin-bottom:6px">${esc(ch)}</h3>
          <p style="color:var(--accent-gold);font-size:0.86rem;margin-bottom:12px">${grouped[ch].length} فيديو محفوظ</p>
          <button class="btn btn-sm" data-filter-ch="${esc(ch)}">استعراض فيديوهات القناة</button>
        </div>`).join('')}</div>` : `<div class="empty-state">${ICONS.tv}<h3>لا توجد قنوات في المكتبة بعد</h3></div>`}
    `;
    container.querySelectorAll('[data-filter-ch]').forEach((b) => {
      b.addEventListener('click', () => { state.searchQuery = b.dataset.filterCh; navigate('search'); });
    });
  }

  // ---------- Screen 10: Playlists + Smart Rule Playlists + Pacing Planner ----------
  async function renderPlaylists(container) {
    const resp = await api('/api/playlists');
    container.innerHTML = `
      <div class="page-header">
        <div>
          <h1 class="page-title">${ICONS.list}<span>${t('playlists')}</span></h1>
          <p class="page-subtitle">قوائم تشغيل عادية وقوائم ذكية تتحدث تلقائياً، مع مخطط إنهاء القائمة اليومي.</p>
        </div>
        <div style="display:flex;gap:8px">
          <button id="new-manual-pl" class="btn btn-sm">${ICONS.plus}<span>قائمة عادية</span></button>
          <button id="new-smart-pl" class="btn btn-ai btn-sm">${ICONS.cpu}<span>قائمة ذكية تلقائية</span></button>
        </div>
      </div>
      <div class="video-grid">
        ${resp.items.map((p) => `
          <div class="glass-panel" style="display:flex;flex-direction:column;gap:8px">
            <div style="display:flex;justify-content:space-between;align-items:center">
              <strong>${esc(p.name)}</strong>
              <span class="chip ${p.is_smart ? 'active' : ''}">${p.is_smart ? 'ذكية' : 'يدوية'}</span>
            </div>
            <p style="font-size:0.84rem;color:var(--text-secondary)">${esc(p.description || 'بدون وصف')}</p>
            <div style="font-size:0.82rem;color:var(--accent-gold)">${p.video_count} فيديو • المدة: <span class="ltr-num">${fmtTime(p.total_duration_seconds)}</span></div>
            <div style="display:flex;gap:6px;margin-top:6px;align-items:center">
              <input type="number" class="input ltr-num" min="1" max="90" value="7" style="width:74px;padding:5px 8px" data-pace-days="${p.id}" />
              <button class="btn btn-sm" data-calc-pace="${p.id}" data-dur="${p.total_duration_seconds}">خطة الإنهاء (أيام)</button>
              <button class="btn btn-danger btn-sm" data-del-pl="${p.id}">${ICONS.trash}</button>
            </div>
            <div id="pace-out-${p.id}" style="font-size:0.8rem;color:var(--accent-cyan)"></div>
          </div>
        `).join('') || `<div class="empty-state" style="grid-column:1/-1">${ICONS.list}<h3>لا توجد قوائم تشغيل بعد</h3><p>أنشئ قائمة ذكية لتجميع الفيديوهات تلقائياً حسب الموضوع أو المدة.</p></div>`}
      </div>
    `;
    document.getElementById('new-manual-pl').addEventListener('click', async () => {
      const name = prompt('اسم قائمة التشغيل:');
      if (!name) return;
      await api('/api/playlists', { method: 'POST', body: { name, is_smart: false } });
      renderPlaylists(container);
    });
    document.getElementById('new-smart-pl').addEventListener('click', async () => {
      const name = prompt('اسم القائمة الذكية (مثال: جلسات ذكاء اصطناعي سريعة):');
      if (!name) return;
      const topic = prompt('الموضوع المستهدف (اتركه فارغاً لكل المواضيع):', 'ذكاء اصطناعي') || '';
      const maxMin = Number(prompt('الحد الأقصى لمدة الفيديو بالدقائق (0 بدون حد):', '30')) || 0;
      await api('/api/playlists', {
        method: 'POST',
        body: { name, is_smart: true, smart_rules: { topic: topic || undefined, max_minutes: maxMin || undefined, unwatched_only: true } }
      });
      toast('تم إنشاء القائمة الذكية بنجاح.');
      renderPlaylists(container);
    });
    container.querySelectorAll('[data-calc-pace]').forEach((b) => {
      b.addEventListener('click', () => {
        const id = b.dataset.calcPace;
        const dur = Number(b.dataset.dur) || 0;
        const days = Math.max(1, Number(container.querySelector(`[data-pace-days="${id}"]`).value) || 7);
        const minsPerDay = Math.ceil((dur / 60) / days);
        document.getElementById(`pace-out-${id}`).textContent = dur
          ? `لإنهاء القائمة خلال ${days} أيام تحتاج ${minsPerDay} دقيقة يومياً (أو ${Math.ceil(minsPerDay / 1.5)} دقيقة بسرعة 1.5x).`
          : 'أضف فيديوهات بمدة زمنية لحساب خطة الإنهاء.';
      });
    });
    container.querySelectorAll('[data-del-pl]').forEach((b) => {
      b.addEventListener('click', async () => {
        await api(`/api/playlists/${b.dataset.delPl}`, { method: 'DELETE' });
        renderPlaylists(container);
      });
    });
  }

  // ---------- Screen 12: CORE AI Hub ----------
  async function renderAIHub(container) {
    const [aiStat, vids, cards, notes] = await Promise.all([
      api('/api/ai/status'),
      api('/api/videos?view=all'),
      api('/api/flashcards'),
      api('/api/notes')
    ]);
    container.innerHTML = `
      <div class="page-header">
        <div>
          <h1 class="page-title">${ICONS.cpu}<span>مركز الذكاء الاصطناعي — CORE AI</span></h1>
          <p class="page-subtitle">المحرك النشط: <strong style="color:var(--accent-cyan)">${aiStat.gemini_configured ? `Gemini Cloud (${esc(aiStat.model)})` : 'التحليل المحلي الآمن (Local NLP) — أضف GEMINI_API_KEY في .env للوضع السحابي'}</strong></p>
        </div>
      </div>

      <div class="glass-panel" style="margin-bottom:20px">
        <h3 style="margin-bottom:12px">تحليل فوري لأي فيديو من مكتبتك</h3>
        <div style="display:grid;grid-template-columns:1fr auto auto;gap:10px;align-items:center">
          <select id="hub-vid-select" class="select">
            ${vids.items.map((v) => `<option value="${esc(v.video_id)}">${esc(v.title)}</option>`).join('') || '<option value="">أضف فيديو أولاً</option>'}
          </select>
          <select id="hub-task-select" class="select" style="width:auto">
            <option value="summary">تلخيص ونقاط رئيسية</option>
            <option value="timeline">ملخص زمني</option>
            <option value="terms">شرح المصطلحات الصعبة</option>
            <option value="flashcards">توليد وحفظ بطاقات استذكار</option>
          </select>
          <button id="hub-run-ai" class="btn btn-ai">تشغيل CORE AI</button>
        </div>
        <div id="hub-ai-result" style="margin-top:14px;font-size:0.9rem;color:var(--text-secondary)"></div>
      </div>

      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:18px">
        <div class="glass-panel">
          <h3 style="margin-bottom:12px">بطاقات الاستذكار الذكية (${cards.items.length})</h3>
          <div style="display:flex;flex-direction:column;gap:10px">
            ${cards.items.map((c) => `
              <div style="padding:12px;background:var(--bg-elevated);border-radius:10px;border:1px solid var(--border-subtle)">
                <div style="font-weight:600;margin-bottom:4px">${esc(c.front)}</div>
                <div style="font-size:0.85rem;color:var(--text-secondary);margin-bottom:8px">${esc(c.back)}</div>
                <div style="display:flex;justify-content:space-between;align-items:center;font-size:0.78rem">
                  <span style="color:var(--accent-gold)">الإتقان: ${c.mastery_level}/5</span>
                  <button class="btn btn-sm" data-master-card="${c.id}" data-lvl="${Math.min(5, c.mastery_level + 1)}">أتقنتها (+1)</button>
                </div>
              </div>
            `).join('') || '<p style="color:var(--text-muted)">لا توجد بطاقات استذكار بعد. ولّدها من أي فيديو عبر CORE AI.</p>'}
          </div>
        </div>

        <div class="glass-panel">
          <h3 style="margin-bottom:12px">صندوق الأفكار والاقتباسات (${notes.items.length})</h3>
          <div style="display:flex;flex-direction:column;gap:10px">
            ${notes.items.slice(0, 12).map((n) => `
              <div style="padding:10px;background:var(--bg-elevated);border-radius:10px;border:1px solid var(--border-subtle)">
                <div style="font-size:0.78rem;color:var(--accent-cyan);margin-bottom:4px">${esc(n.video_title)} • <span class="ltr-num">${fmtTime(n.timestamp_seconds)}</span> (${esc(n.note_type)})</div>
                <div style="font-size:0.86rem">${esc(n.content)}</div>
              </div>
            `).join('') || '<p style="color:var(--text-muted)">احفظ ملاحظاتك واقتباساتك أثناء المشاهدة لتظهر هنا.</p>'}
          </div>
        </div>
      </div>
    `;

    document.getElementById('hub-run-ai').addEventListener('click', async () => {
      const vid = document.getElementById('hub-vid-select').value;
      const task = document.getElementById('hub-task-select').value;
      if (!vid) return toast('أضف فيديو للمكتبة أولاً.');
      const out = document.getElementById('hub-ai-result');
      out.textContent = 'جاري التحليل...';
      const res = await api('/api/ai/analyze', { method: 'POST', body: { video_id: vid, task, save_flashcards: task === 'flashcards' } });
      out.innerHTML = formatInsight(res);
      if (task === 'flashcards') setTimeout(() => renderAIHub(container), 800);
    });
    container.querySelectorAll('[data-master-card]').forEach((b) => {
      b.addEventListener('click', async () => {
        await api(`/api/flashcards/${b.dataset.masterCard}`, { method: 'PATCH', body: { mastery_level: Number(b.dataset.lvl) } });
        renderAIHub(container);
      });
    });
  }

  // ---------- Screen 13: PIN-Protected Personal Control Panel & Analytics ----------
  async function renderDashboard(container) {
    if (!state.auth.dashboard_unlocked) {
      container.innerHTML = `
        <div class="glass-panel" style="max-width:420px;margin:40px auto;text-align:center">
          <div style="color:var(--accent-gold);margin-bottom:12px">${ICONS.lock}</div>
          <h2 style="margin-bottom:6px">لوحة التحكم الشخصية محمية</h2>
          <p style="color:var(--text-secondary);font-size:0.88rem;margin-bottom:18px">أدخل رمز PIN للوصول إلى تحليلاتك الشخصية وسجل الأمان.</p>
          <form id="unlock-dash-form">
            <input class="input ltr-num" type="password" id="dash-pin-input" placeholder="رمز PIN" required style="text-align:center;margin-bottom:12px" />
            <button type="submit" class="btn btn-primary" style="width:100%">فتح لوحة التحكم</button>
          </form>
        </div>`;
      document.getElementById('unlock-dash-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        try {
          await api('/api/auth/unlock-dashboard', { method: 'POST', body: { pin: document.getElementById('dash-pin-input').value } });
          state.auth.dashboard_unlocked = true;
          renderDashboard(container);
        } catch (err) { toast(err.message); }
      });
      return;
    }

    const data = await api('/api/dashboard/analytics');
    const tot = data.totals;
    const maxTopic = Math.max(1, ...data.top_topics.map((x) => x.minutes));
    const maxCh = Math.max(1, ...data.top_channels.map((x) => x.minutes));

    container.innerHTML = `
      <div class="page-header">
        <div>
          <h1 class="page-title">${ICONS.shield}<span>لوحة التحكم والتحليلات الشخصية</span></h1>
          <p class="page-subtitle">إحصائيات حقيقية من جلسات مشاهدتك المحلية فقط — لا تُشارك مع أي طرف.</p>
        </div>
        <button id="open-vault-btn" class="btn btn-sm">${ICONS.lock}<span>فتح الخزنة الخاصة</span></button>
      </div>

      <div class="kpi-grid">
        <div class="kpi-card"><div class="kpi-label">مشاهدة اليوم / الميزانية</div><div class="kpi-value ltr-num">${tot.today_minutes} / ${tot.daily_budget_minutes}m</div><div class="kpi-sub">${tot.budget_usage_pct}% من الحد اليومي</div></div>
        <div class="kpi-card"><div class="kpi-label">إجمالي الأسبوع / الشهر</div><div class="kpi-value ltr-num">${tot.week_minutes}m / ${tot.month_minutes}m</div><div class="kpi-sub">متوسط السرعة ${tot.avg_speed}x</div></div>
        <div class="kpi-card"><div class="kpi-label">سلسلة التعلم المتواصل</div><div class="kpi-value ltr-num">${tot.watch_streak_days} يوم</div><div class="kpi-sub">إجمالي المشاهدة ${tot.total_minutes} دقيقة</div></div>
        <div class="kpi-card"><div class="kpi-label">رصيدك المعرفي</div><div class="kpi-value ltr-num">${tot.videos_count}</div><div class="kpi-sub">${tot.notes_count} ملاحظة • ${tot.flashcards_count} بطاقة</div></div>
      </div>

      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:18px;margin-bottom:20px">
        <div class="glass-panel">
          <h3 style="margin-bottom:12px">أكثر المواضيع متابعة</h3>
          ${data.top_topics.map((tp) => `
            <div class="bar-row"><span class="bar-label">${esc(tp.topic)}</span><div class="bar-track"><div class="bar-fill" style="width:${Math.round((tp.minutes / maxTopic) * 100)}%"></div></div><span class="ltr-num">${tp.minutes}m</span></div>
          `).join('') || '<p style="color:var(--text-muted)">ابدأ المشاهدة وحفظ التقدم لتظهر إحصائيات المواضيع.</p>'}
        </div>
        <div class="glass-panel">
          <h3 style="margin-bottom:12px">القنوات الأكثر مشاهدة</h3>
          ${data.top_channels.map((ch) => `
            <div class="bar-row"><span class="bar-label">${esc(ch.channel)}</span><div class="bar-track"><div class="bar-fill" style="width:${Math.round((ch.minutes / maxCh) * 100)}%"></div></div><span class="ltr-num">${ch.minutes}m</span></div>
          `).join('') || '<p style="color:var(--text-muted)">لا توجد بيانات قنوات بعد.</p>'}
        </div>
      </div>

      <div id="vault-section" class="hidden" style="margin-bottom:20px"></div>

      <div class="glass-panel">
        <h3 style="margin-bottom:10px">سجل الأمان والتدقيق المحلي</h3>
        <div style="display:flex;flex-direction:column;gap:6px;font-size:0.82rem;color:var(--text-secondary)">
          ${data.audit_logs.map((a) => `<div><span class="ltr-num" style="color:var(--accent-gold)">${esc(a.created_at.slice(0, 19).replace('T', ' '))}</span> — <strong>${esc(a.event_type)}</strong>: ${esc(a.detail)}</div>`).join('')}
        </div>
      </div>
    `;

    document.getElementById('open-vault-btn').addEventListener('click', async () => {
      if (!state.auth.vault_unlocked) {
        const pin = prompt('أدخل رمز PIN الخاص بالخزنة السرية:');
        if (!pin) return;
        try {
          await api('/api/auth/unlock-vault', { method: 'POST', body: { pin } });
          state.auth.vault_unlocked = true;
        } catch (err) { return toast(err.message); }
      }
      const vData = await api('/api/videos?view=vault');
      const sec = document.getElementById('vault-section');
      sec.classList.remove('hidden');
      sec.innerHTML = `<div class="glass-panel"><h3 style="margin-bottom:12px;color:var(--danger)">الخزنة الخاصة (${vData.count})</h3>${vData.items.length ? `<div class="video-grid">${vData.items.map((v) => videoCardHTML(v)).join('')}</div>` : '<p style="color:var(--text-muted)">الخزنة فارغة حالياً.</p>'}</div>`;
      bindVideoCardActions(sec);
    });
  }

  // ---------- Screen 11: Settings, Google OAuth, Backup & Privacy ----------
  async function renderSettings(container) {
    const s = await api('/api/settings');
    state.settings = s;
    const g = s.google_oauth;
    container.innerHTML = `
      <div class="page-header">
        <div>
          <h1 class="page-title">${ICONS.settings}<span>إعدادات الحساب والخصوصية والتكامل الرسمي</span></h1>
          <p class="page-subtitle">تحكم كامل في بياناتك، ربط Google OAuth الرسمي، التشفير، والنسخ الاحتياطي.</p>
        </div>
        <button id="logout-btn" class="btn btn-danger btn-sm">${ICONS.lock}<span>قفل وتسجيل الخروج</span></button>
      </div>

      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:18px">
        <div class="glass-panel">
          <h3 style="margin-bottom:14px">التفضيلات ودرع المحتوى</h3>
          <form id="settings-form">
            <div class="field-group"><label>الاسم المعروض</label><input class="input" name="display_name" value="${esc(s.display_name)}" /></div>
            <div class="field-group"><label>اللغة الافتراضية</label>
              <select class="select" name="language">
                <option value="ar" ${s.language === 'ar' ? 'selected' : ''}>العربية (RTL)</option>
                <option value="en" ${s.language === 'en' ? 'selected' : ''}>English (LTR)</option>
              </select>
            </div>
            <div class="field-group"><label>ميزانية المشاهدة اليومية (دقيقة)</label><input class="input ltr-num" type="number" name="daily_budget_minutes" min="10" max="720" value="${s.daily_budget_minutes}" /></div>
            <div class="field-group"><label>سرعة التشغيل الافتراضية</label><input class="input ltr-num" type="number" step="0.25" min="0.5" max="3" name="default_speed" value="${s.default_speed}" /></div>
            <div class="field-group"><label>درع حجب الكلمات (افصل بينها بفاصلة)</label><input class="input" name="blocked_keywords" value="${esc((s.blocked_keywords || []).join(', '))}" placeholder="مثال: شائعات, مقالب" /></div>
            <button type="submit" class="btn btn-primary">حفظ الإعدادات</button>
          </form>
        </div>

        <div class="glass-panel">
          <h3 style="margin-bottom:12px">التكامل الرسمي مع Google وYouTube</h3>
          <p style="font-size:0.86rem;color:var(--text-secondary);margin-bottom:12px">
            حالة بيانات اعتماد OAuth في الخادم (.env): <strong>${g.oauth_configured ? 'مُعدّة وجاهزة' : 'غير مُعدّة بعد (أضف GOOGLE_CLIENT_ID وGOOGLE_CLIENT_SECRET في .env)'}</strong><br/>
            حالة الربط بحسابك: <strong style="color:${g.connected ? 'var(--success)' : 'var(--accent-gold)'}">${g.connected ? `متصل (${esc(g.google_email)})` : 'غير متصل'}</strong><br/>
            Redirect URI الرسمي: <code class="ltr-num" style="color:var(--accent-cyan)">${esc(g.redirect_uri)}</code>
          </p>
          <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:18px">
            ${g.connected ? `
              <button id="btn-sync-now" class="btn btn-ai btn-sm">مزامنة الاشتراكات والقوائم</button>
              <button id="btn-disconnect-google" class="btn btn-danger btn-sm">فصل حساب Google</button>
            ` : `
              <a href="/api/auth/google/start" class="btn btn-primary btn-sm" style="text-decoration:none">تسجيل الدخول الرسمي بـ Google OAuth</a>
            `}
          </div>

          <h3 style="margin-top:18px;margin-bottom:10px;padding-top:14px;border-top:1px solid var(--border-subtle)">النسخ الاحتياطي وتصدير وحذف البيانات</h3>
          <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px">
            <button id="btn-export-plain" class="btn btn-sm">${ICONS.download}<span>تصدير JSON</span></button>
            <button id="btn-export-enc" class="btn btn-ai btn-sm">${ICONS.lock}<span>نسخة مشفرة AES-256</span></button>
            <button id="btn-restore-backup" class="btn btn-sm">استعادة نسخة</button>
          </div>
          <button id="btn-wipe-data" class="btn btn-danger btn-sm">${ICONS.trash}<span>حذف جميع بياناتي نهائياً</span></button>
        </div>
      </div>
    `;

    document.getElementById('logout-btn').addEventListener('click', async () => {
      await api('/api/auth/logout', { method: 'POST' });
      location.reload();
    });
    document.getElementById('settings-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const updated = await api('/api/settings', {
        method: 'PUT',
        body: {
          display_name: fd.get('display_name'),
          language: fd.get('language'),
          daily_budget_minutes: Number(fd.get('daily_budget_minutes')),
          default_speed: Number(fd.get('default_speed')),
          blocked_keywords: String(fd.get('blocked_keywords') || '').split(',').map((x) => x.trim()).filter(Boolean)
        }
      });
      state.settings = updated;
      state.auth.display_name = updated.display_name;
      applyLang(updated.language);
      toast('تم حفظ إعداداتك بنجاح.');
    });

    const syncBtn = document.getElementById('btn-sync-now');
    if (syncBtn) syncBtn.addEventListener('click', async () => {
      try {
        const r = await api('/api/youtube/sync', { method: 'POST' });
        toast(`تمت المزامنة: ${r.subscriptions_synced} قناة و${r.playlists_synced} قائمة.`);
      } catch (err) { toast(err.message); }
    });
    const discBtn = document.getElementById('btn-disconnect-google');
    if (discBtn) discBtn.addEventListener('click', async () => {
      await api('/api/auth/google/disconnect', { method: 'POST' });
      toast('تم فصل حساب Google وحذف رموز OAuth.');
      renderSettings(container);
    });

    const downloadText = (filename, text) => {
      const blob = new Blob([text], { type: 'application/json' });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = filename;
      a.click();
    };
    document.getElementById('btn-export-plain').addEventListener('click', async () => {
      const r = await api('/api/data/export', { method: 'POST', body: { encrypted: false } });
      downloadText(`nokvyn-backup-${Date.now()}.json`, r.backup);
      toast('تم تنزيل نسخة JSON الكاملة.');
    });
    document.getElementById('btn-export-enc').addEventListener('click', async () => {
      const pass = prompt('أدخل عبارة مرور للتشفير (6 أحرف على الأقل):');
      if (!pass || pass.length < 6) return toast('عبارة المرور قصيرة جداً.');
      const r = await api('/api/data/export', { method: 'POST', body: { encrypted: true, passphrase: pass } });
      downloadText(`nokvyn-encrypted-backup-${Date.now()}.json`, r.backup);
      toast('تم تصدير النسخة المشفرة بـ AES-256-GCM.');
    });
    document.getElementById('btn-restore-backup').addEventListener('click', async () => {
      const raw = prompt('الصق محتوى ملف النسخ الاحتياطي JSON هنا:');
      if (!raw) return;
      const pass = raw.includes('NOKVYN_ENCRYPTED_BACKUP_V1') ? (prompt('أدخل عبارة مرور فك التشفير:') || '') : '';
      try {
        await api('/api/data/restore', { method: 'POST', body: { data: raw, passphrase: pass } });
        toast('تمت استعادة البيانات بنجاح.');
      } catch (err) { toast(err.message); }
    });
    document.getElementById('btn-wipe-data').addEventListener('click', async () => {
      const pwd = prompt('تحذير: سيؤدي هذا لمسح كل مكتبتك وسجلاتك. أدخل كلمة المرور الرئيسية للتأكيد:');
      if (!pwd) return;
      try {
        await api('/api/data/wipe', { method: 'POST', body: { password: pwd } });
        toast('تم مسح جميع بيانات المكتبة.');
        navigate('home');
      } catch (err) { toast(err.message); }
    });
  }

  // ---------- Modals (Import Video, New Folder, Command Palette) ----------
  function closeModal() { document.getElementById('modal-root').classList.add('hidden'); }
  function openModal(html) {
    const root = document.getElementById('modal-root');
    root.innerHTML = `<div class="modal-box">${html}</div>`;
    root.classList.remove('hidden');
    root.onclick = (e) => { if (e.target === root) closeModal(); };
  }

  function openImportModal() {
    openModal(`
      <h2 style="margin-bottom:14px">إضافة فيديو YouTube حقيقي إلى مكتبتك</h2>
      <form id="import-video-form">
        <div class="field-group"><label>رابط YouTube أو معرّف الفيديو (11 حرفاً)</label><input class="input ltr-num" name="url_or_id" required placeholder="https://www.youtube.com/watch?v=..." /></div>
        <div class="field-group"><label>الموضوع (اختياري — يُكتشف تلقائياً)</label><input class="input" name="topic" placeholder="ذكاء اصطناعي، برمجة، وثائقيات..." /></div>
        <div class="field-group"><label>المجلد</label>
          <select class="select" name="folder_id">
            <option value="">بدون مجلد</option>
            ${state.folders.map((f) => `<option value="${f.id}">${esc(f.name)}</option>`).join('')}
          </select>
        </div>
        <div class="field-group"><label>وسوم مخصصة (افصل بفاصلة)</label><input class="input" name="tags" placeholder="مراجعة, مهم" /></div>
        <div style="display:flex;gap:10px;justify-content:flex-end;margin-top:14px">
          <button type="button" class="btn" id="cancel-modal">إلغاء</button>
          <button type="submit" class="btn btn-primary">جلب وحفظ الفيديو</button>
        </div>
      </form>
    `);
    document.getElementById('cancel-modal').addEventListener('click', closeModal);
    document.getElementById('import-video-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      try {
        const vid = await api('/api/videos/import', {
          method: 'POST',
          body: {
            url_or_id: fd.get('url_or_id'),
            topic: fd.get('topic') || null,
            folder_id: fd.get('folder_id') ? Number(fd.get('folder_id')) : null,
            tags: String(fd.get('tags') || '').split(',').map((x) => x.trim()).filter(Boolean)
          }
        });
        closeModal();
        toast(`تمت إضافة «${vid.title}» إلى مكتبتك.`);
        navigate('watch', { videoId: vid.video_id });
      } catch (err) { toast(err.message); }
    });
  }

  function openNewFolderModal() {
    openModal(`
      <h2 style="margin-bottom:14px">إنشاء مجلد تنظيم شخصي</h2>
      <form id="new-folder-form">
        <div class="field-group"><label>اسم المجلد</label><input class="input" name="name" required /></div>
        <div style="display:flex;gap:10px;justify-content:flex-end;margin-top:14px">
          <button type="button" class="btn" id="cancel-modal">إلغاء</button>
          <button type="submit" class="btn btn-primary">إنشاء</button>
        </div>
      </form>
    `);
    document.getElementById('cancel-modal').addEventListener('click', closeModal);
    document.getElementById('new-folder-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      try {
        await api('/api/folders', { method: 'POST', body: { name: fd.get('name') } });
        closeModal();
        toast('تم إنشاء المجلد.');
        navigate('home');
      } catch (err) { toast(err.message); }
    });
  }

  function openCommandPalette() {
    openModal(`
      <h3 style="margin-bottom:10px">لوحة الأوامر السريعة (Command Palette)</h3>
      <div style="display:flex;flex-direction:column;gap:6px">
        ${NAV_ITEMS.map((i) => `<button class="nav-item" data-cmd-route="${i.id}">${ICONS[i.icon]}<span>الانتقال إلى: ${t(i.id)}</span></button>`).join('')}
        <button class="nav-item" id="cmd-import">${ICONS.plus}<span>إضافة رابط فيديو YouTube جديد</span></button>
      </div>
    `);
    document.querySelectorAll('[data-cmd-route]').forEach((b) => {
      b.addEventListener('click', () => { closeModal(); navigate(b.dataset.cmdRoute); });
    });
    document.getElementById('cmd-import').addEventListener('click', () => { closeModal(); openImportModal(); });
  }

  // ---------- Boot ----------
  async function bootApp() {
    document.getElementById('menu-toggle-btn').innerHTML = ICONS.menu;
    document.getElementById('search-icon-slot').innerHTML = ICONS.search;
    document.getElementById('cmd-palette-btn').innerHTML = ICONS.command;

    state.auth = await api('/api/auth/status');
    applyLang(state.auth.language || 'ar');

    if (!state.auth.initialized || !state.auth.authenticated) {
      renderAuthOverlay();
      return;
    }

    document.getElementById('auth-overlay').classList.add('hidden');
    document.getElementById('app-shell').classList.remove('hidden');
    state.settings = await api('/api/settings');
    applyLang(state.settings.language || 'ar');

    const params = new URLSearchParams(location.search);
    if (params.get('oauth_connected')) toast('تم ربط حساب Google وYouTube بنجاح.');
    if (params.get('oauth_error')) toast(`خطأ OAuth: ${params.get('oauth_error')}`);

    await navigate('home');
  }

  // Global Listeners
  window.addEventListener('DOMContentLoaded', () => {
    document.getElementById('menu-toggle-btn').addEventListener('click', () => {
      document.getElementById('sidebar').classList.toggle('open');
    });
    document.getElementById('quick-import-btn').addEventListener('click', openImportModal);
    document.getElementById('cmd-palette-btn').addEventListener('click', openCommandPalette);
    document.getElementById('lang-toggle-btn').addEventListener('click', async () => {
      const next = state.lang === 'ar' ? 'en' : 'ar';
      applyLang(next);
      if (state.auth.authenticated) {
        state.settings = await api('/api/settings', { method: 'PUT', body: { language: next } });
      }
      navigate(state.route);
    });
    document.getElementById('global-search-input').addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        state.searchQuery = e.target.value.trim();
        navigate('search');
      }
    });
    window.addEventListener('keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        if (state.auth.authenticated) openCommandPalette();
      }
    });
    const updateOnline = () => document.getElementById('offline-banner').classList.toggle('hidden', navigator.onLine);
    window.addEventListener('online', updateOnline);
    window.addEventListener('offline', updateOnline);
    updateOnline();

    if ('serviceWorker' in navigator) {
      navigator.serviceWorker.register('/sw.js').catch(() => {});
    }
    bootApp();
  });
})();
