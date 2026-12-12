(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const titles = { off: '已暂停', preview: '只读预览', auto: '自动隔离' };
  const kinds = { preview: '预览', moved: '已隔离', kept: '保留', restored: '已恢复', attention: '待核对' };
  const scope = {
    off: '先预览新下载的匹配项，确认后可开启自动隔离。',
    preview: '仅预览新下载的匹配项，不移动文件。',
    auto: '匹配项移入云下载/【广告隔离】，不确定的保留。'
  };
  let state = null;
  let pendingAction = null;
  let sending = false;
  let filterUndo = false;
  let rowLimit = 20;
  let poll;
  let previousLog;

  const clean = value => String(value ?? '').replace(/[\u202a-\u202e\u2066-\u2069]/g, '');
  const count = n => Number.isSafeInteger(n) && n >= 0 ? n.toLocaleString('zh-CN') : '—';
  const canUndo = row => row.kind === 'moved' && row.canUndo === true &&
    typeof row.id === 'string' && row.id.length > 0;

  function clock(ms) {
    if (!Number.isFinite(ms) || ms <= 0) return '—';
    const date = new Date(ms);
    if (!Number.isFinite(date.valueOf())) return '—';
    const two = n => String(n).padStart(2, '0');
    const day = date.toDateString() === new Date().toDateString()
      ? '' : two(date.getMonth() + 1) + '/' + two(date.getDate()) + ' ';
    return day + two(date.getHours()) + ':' + two(date.getMinutes());
  }

  function show(id, text) {
    $(id).textContent = clean(text);
    $(id).hidden = !text;
  }

  function element(tag, text, className) {
    const node = document.createElement(tag);
    node.textContent = clean(text);
    if (className) node.className = className;
    return node;
  }

  function prompt(action, row) {
    if (sending || state?.busy || pendingAction) return;
    pendingAction = action;
    $('subject').textContent = row ? '恢复到原目录？' : '开启自动隔离？';
    show('target', row ? row.name || '未命名项目' : '');
    $('explanation').textContent = row
      ? '只恢复这个项目。请确认这是你要移回的文件或文件夹。'
      : '仅处理开启后新建的云下载任务。匹配广告指纹的项目将自动移入云下载/【广告隔离】，不删除、不改名。无法确认的项目留在原处。';
    $('accept').textContent = row ? '确认恢复' : '确认开启';
    $('confirm').showModal();
  }

  function entry(row) {
    const item = element('details', '');
    const summary = element('summary', '');
    const kind = Object.hasOwn(kinds, row.kind) ? row.kind : 'attention';
    const name = clean(row.name) || '未命名项目';
    summary.append(element('span', kinds[kind], 'tag ' + kind), element('bdi', name), element('time', clock(row.at)));
    const detail = element('div', '', 'detail');
    const full = element('p', name, 'name');
    full.dir = 'auto';
    detail.append(full);
    if (row.note) detail.append(element('p', row.note));
    if (canUndo(row)) {
      const undo = element('button', '恢复到原目录', 'undo');
      undo.addEventListener('click', () => prompt({ type: 'undo', id: row.id }, row));
      detail.append(undo);
    }
    item.append(summary, detail);
    return item;
  }

  function renderLog() {
    const all = (state?.events || []).filter(r => r && typeof r === 'object');
    const recoverable = all.filter(canUndo);
    $('recoverable').textContent = '可恢复' + (recoverable.length ? ' ' + recoverable.length : '');
    $('recent').setAttribute('aria-pressed', String(!filterUndo));
    $('recoverable').setAttribute('aria-pressed', String(filterUndo));
    const rows = filterUndo ? recoverable : all;
    const visible = rows.slice(0, rowLimit);
    const signature = JSON.stringify([filterUndo, visible, rows.length]);
    if (signature === previousLog) return;
    previousLog = signature;
    const list = $('log');
    list.replaceChildren(...visible.map(entry));
    if (rows.length === 0) {
      list.append(element('p', filterUndo ? '暂无可恢复的项目' : '暂无记录', 'empty'));
    } else if (visible.length < rows.length) {
      const more = element('button', '查看更多');
      more.id = 'more';
      more.addEventListener('click', () => { rowLimit += 20; renderLog(); updateButtons(); });
      list.append(more);
    }
  }

  function updateButtons() {
    const off = !state || state.mode === 'off';
    const busy = sending || state?.busy === true;
    $('stop').hidden = off;
    $('stop').disabled = sending;
    $('toggle').disabled = busy || !state?.ready;
    $('check').disabled = Boolean(busy);
    $('checkLabel').textContent = busy ? '检查中…'
      : !state?.ready ? '重新连接' : off ? '只读自检' : '立即检查';
    for (const button of document.querySelectorAll('.undo')) button.disabled = Boolean(busy);
  }

  function render() {
    const mode = state.mode;
    $('mode').className = 'mode ' + mode;
    $('mode').textContent = titles[mode];
    $('toggle').textContent = mode === 'off' ? '启用只读预览'
      : mode === 'preview' ? '开启自动隔离' : '改为只读预览';
    $('count').textContent = count(state.ruleCount);
    $('pending').textContent = count(state.pending);
    $('checked').textContent = clock(state.lastCheck);
    const start = mode !== 'off' && state.since ? '从 ' + clock(state.since) + ' 起，' : '';
    show('scope', state.ready ? start + scope[mode] : '');
    show('notice', state.notice);
    show('error', state.error || (!state.ready && !state.notice ? '本机规则尚未就绪。' : ''));
    renderLog();
    updateButtons();
  }

  async function request(message, polls = 0) {
    if (sending || pendingAction) return;
    clearTimeout(poll);
    sending = true;
    updateButtons();
    try {
      const next = await chrome.runtime.sendMessage(message);
      if (next?.failure) {
        show('error', next.failure);
        return;
      }
      if (!next || !Object.hasOwn(titles, next.mode) || !Array.isArray(next.events)) {
        throw new Error('status');
      }
      state = next;
      render();
      if (polls > 0 || state.busy) {
        poll = setTimeout(() => request({ type: 'status' }, Math.max(0, polls - 1)), 1200);
      }
    } catch {
      state = null;
      $('mode').textContent = '未连接';
      $('mode').className = 'mode';
      for (const id of ['count', 'pending', 'checked']) $(id).textContent = '—';
      $('toggle').textContent = '启用只读预览';
      show('error', '暂时无法读取插件状态，请重新连接。');
      show('notice', '');
      show('scope', '');
      renderLog();
    } finally {
      sending = false;
      updateButtons();
    }
  }

  $('check').addEventListener('click', () => request({ type: state?.ready ? 'check' : 'status' }, 2));
  $('stop').addEventListener('click', () => request({ type: 'mode', mode: 'off' }));
  $('toggle').addEventListener('click', () => {
    if (!state?.ready || state.busy || sending) return;
    if (state.mode === 'preview') prompt({ type: 'mode', mode: 'auto' });
    else request({ type: 'mode', mode: 'preview' }, 1);
  });
  $('cancel').addEventListener('click', () => $('confirm').close());
  $('confirm').addEventListener('close', () => { pendingAction = null; });
  $('accept').addEventListener('click', () => {
    const action = pendingAction;
    pendingAction = null;
    $('confirm').close();
    if (action) request(action, 2);
  });
  for (const id of ['recent', 'recoverable']) {
    $(id).addEventListener('click', () => {
      filterUndo = id === 'recoverable';
      rowLimit = 20;
      renderLog();
      $('log').scrollTop = 0;
      updateButtons();
    });
  }
  request({ type: 'status' });
})();
