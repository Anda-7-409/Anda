export function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, ch => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[ch]));
}

function inline(text) {
  return escapeHtml(text)
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/`([^`]+)`/g, '<code>$1</code>');
}

function isSpecial(line) {
  const t = line.trim();
  return !t || t === '---' || /^#{1,4}\s/.test(t) || t.startsWith('>')
    || t.startsWith('|') || /^\s*[-*]\s+/.test(line) || /^\s*\d+\.\s+/.test(line);
}

function splitRow(row) {
  return row.trim().replace(/^\||\|$/g, '').split('|').map(cell => cell.trim());
}

export function renderMarkdown(markdown) {
  const lines = String(markdown || '').replace(/\r\n/g, '\n').split('\n');
  const out = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) { i += 1; continue; }
    if (trimmed === '---') { out.push('<hr>'); i += 1; continue; }

    const heading = trimmed.match(/^(#{1,4})\s+(.*)$/);
    if (heading) {
      const level = heading[1].length;
      out.push(`<h${level}>${inline(heading[2])}</h${level}>`);
      i += 1;
      continue;
    }

    if (trimmed.startsWith('>')) {
      const quote = [];
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        quote.push(lines[i].trim().replace(/^>\s?/, ''));
        i += 1;
      }
      out.push(`<blockquote>${quote.map(inline).join('<br>')}</blockquote>`);
      continue;
    }

    if (trimmed.startsWith('|')) {
      const header = splitRow(lines[i]);
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].trim().startsWith('|')) {
        rows.push(splitRow(lines[i]));
        i += 1;
      }
      const headHtml = header.map(cell => `<th>${inline(cell)}</th>`).join('');
      const bodyHtml = rows.map(row => `<tr>${row.map(cell => `<td>${inline(cell)}</td>`).join('')}</tr>`).join('');
      out.push(`<table><thead><tr>${headHtml}</tr></thead><tbody>${bodyHtml}</tbody></table>`);
      continue;
    }

    if (/^\s*[-*]\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*[-*]\s+/, ''));
        i += 1;
      }
      out.push(`<ul>${items.map(item => `<li>${inline(item)}</li>`).join('')}</ul>`);
      continue;
    }

    if (/^\s*\d+\.\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*\d+\.\s+/, ''));
        i += 1;
      }
      out.push(`<ol>${items.map(item => `<li>${inline(item)}</li>`).join('')}</ol>`);
      continue;
    }

    const paragraph = [line];
    i += 1;
    while (i < lines.length && !isSpecial(lines[i])) {
      paragraph.push(lines[i]);
      i += 1;
    }
    out.push(`<p>${paragraph.map(inline).join('<br>')}</p>`);
  }

  return out.join('');
}

async function requestJson(url, token) {
  try {
    const headers = token ? { Authorization: 'Bearer ' + token } : {};
    const res = await fetch(url, { headers });
    let data = {};
    let parsed = false;
    try { data = await res.json(); parsed = true; } catch {}
    if (!parsed) {
      data = { message: `接口返回了非 JSON 内容（HTTP ${res.status}），请检查后端地址或接口路径` };
    } else if (!res.ok && !data.message && !data.detail) {
      data = { message: `请求失败（HTTP ${res.status}）` };
    }
    return { ok: res.ok, status: res.status, data };
  } catch {
    return { ok: false, status: 0, data: { message: '无法连接到后端服务，请确认后端已启动且网络正常' } };
  }
}

export async function fetchDocs(token) {
  return requestJson('/docs', token);
}

export async function fetchDoc(slug, token) {
  return requestJson('/docs/' + encodeURIComponent(slug), token);
}

function docButton(doc, activeSlug) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'docs-list-item' + (doc.slug === activeSlug ? ' active' : '');
  button.innerHTML = escapeHtml(doc.icon || '📄') + ' ' + escapeHtml(doc.title)
    + '<span class="doc-cat">' + escapeHtml(doc.category || '文档') + '</span>';
  return button;
}

export async function initDocsPage(options) {
  const { listEl, searchEl, contentEl, metaEl, token } = options;
  let docs = [];
  let activeSlug = '';

  function renderList(filter = '') {
    if (!listEl) return;
    const keyword = filter.trim().toLowerCase();
    const shown = docs.filter(doc =>
      !keyword || (doc.title + doc.category + doc.description).toLowerCase().includes(keyword));
    listEl.innerHTML = '';
    if (!shown.length) {
      listEl.innerHTML = '<div class="docs-empty">没有匹配的文档</div>';
      return;
    }
    shown.forEach(doc => {
      const button = docButton(doc, activeSlug);
      button.addEventListener('click', () => selectDoc(doc.slug));
      listEl.appendChild(button);
    });
  }

  async function selectDoc(slug) {
    if (!slug) return;
    activeSlug = slug;
    renderList(searchEl ? searchEl.value : '');
    if (metaEl) metaEl.innerHTML = '<div class="docs-loading">正在读取文档…</div>';
    if (contentEl) contentEl.innerHTML = '';
    const res = await fetchDoc(slug, token);
    if (!res.ok || res.data.code !== 0) {
      const msg = res.data.message || res.data.detail || '文档读取失败';
      if (metaEl) metaEl.innerHTML = `<div class="docs-error">${escapeHtml(msg)}</div>`;
      return;
    }
    const doc = res.data.data || {};
    if (metaEl) {
      metaEl.innerHTML = `<h1>${escapeHtml(doc.title)}</h1><div class="doc-info">${escapeHtml(doc.category)} · 更新于 ${escapeHtml(doc.updated_at || '未知')}</div>`;
    }
    if (contentEl) contentEl.innerHTML = renderMarkdown(doc.content);
    try {
      const url = new URL(location.href);
      url.searchParams.set('doc', slug);
      history.replaceState(null, '', url.toString());
    } catch {}
  }

  if (searchEl) {
    searchEl.addEventListener('input', () => renderList(searchEl.value));
  }

  const res = await fetchDocs(token);
  if (!res.ok || res.data.code !== 0) {
    if (contentEl) contentEl.innerHTML = `<div class="docs-error">${escapeHtml(res.data.message || '文档列表读取失败')}</div>`;
    return;
  }
  docs = (res.data.data && res.data.data.documents) || [];
  renderList();
  const params = new URLSearchParams(location.search);
  const initial = params.get('doc') || (docs[0] && docs[0].slug);
  if (initial) await selectDoc(initial);
  return { reload: () => initDocsPage(options) };
}

export function createDocDrawer(options) {
  const { token } = options || {};
  let mask = document.querySelector('.doc-drawer-mask');
  if (mask && mask.__andaDocDrawer) return mask.__andaDocDrawer;

  mask = document.createElement('div');
  mask.className = 'doc-drawer-mask';
  mask.innerHTML = `
    <div class="doc-drawer" role="dialog" aria-modal="true" aria-label="安答文档">
      <div class="doc-drawer-head">
        <strong>安答文档</strong>
        <button type="button" class="doc-drawer-close" title="关闭">×</button>
      </div>
      <div class="doc-drawer-tabs"></div>
      <div class="doc-drawer-body"><div class="docs-loading">正在读取文档列表…</div></div>
    </div>`;
  document.body.appendChild(mask);

  const tabsEl = mask.querySelector('.doc-drawer-tabs');
  const bodyEl = mask.querySelector('.doc-drawer-body');
  const closeBtn = mask.querySelector('.doc-drawer-close');
  let docs = [];
  let activeSlug = '';

  function renderTabs() {
    tabsEl.innerHTML = '';
    docs.forEach(doc => {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'doc-drawer-tab' + (doc.slug === activeSlug ? ' active' : '');
      button.textContent = (doc.icon || '📄') + ' ' + doc.title;
      button.addEventListener('click', () => selectDoc(doc.slug));
      tabsEl.appendChild(button);
    });
  }

  async function selectDoc(slug) {
    if (!slug) return;
    activeSlug = slug;
    renderTabs();
    bodyEl.innerHTML = '<div class="docs-loading">正在读取文档…</div>';
    const res = await fetchDoc(slug, token);
    if (!res.ok || res.data.code !== 0) {
      bodyEl.innerHTML = `<div class="docs-error">${escapeHtml(res.data.message || '文档读取失败')}</div>`;
      return;
    }
    const doc = res.data.data || {};
    bodyEl.innerHTML = renderMarkdown(doc.content);
  }

  async function loadDocs(preferredSlug) {
    const res = await fetchDocs(token);
    if (!res.ok || res.data.code !== 0) {
      bodyEl.innerHTML = `<div class="docs-error">${escapeHtml(res.data.message || '文档列表读取失败')}</div>`;
      return;
    }
    docs = (res.data.data && res.data.data.documents) || [];
    const target = preferredSlug || (docs[0] && docs[0].slug);
    if (target) await selectDoc(target);
    else bodyEl.innerHTML = '<div class="docs-empty">暂无可查看的文档</div>';
  }

  function open(slug) {
    mask.classList.add('show');
    if (!docs.length) loadDocs(slug);
    else if (slug) selectDoc(slug);
  }

  function close() {
    mask.classList.remove('show');
  }

  closeBtn.addEventListener('click', close);
  mask.addEventListener('click', e => { if (e.target === mask) close(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') close(); });

  const api = { open, close, element: mask };
  mask.__andaDocDrawer = api;
  return api;
}
