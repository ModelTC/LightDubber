import { request } from '/static/studio/api.js';
import { $, esc, notice } from './ui.js';

const session = '/api/cloud/session';
const voices = { local: '本地翻配', seed: 'Seed Audio 1.5', 'lightdubber-api': 'LightDubber Pro' };
const lips = { local: '本地口型', api: '云端口型', off: '关闭口型' };
const names = new Intl.DisplayNames(['zh-CN'], { type: 'language' });
export const service = {};

export function language(code) {
  return code && code !== 'auto' ? names.of(code) : '自动检测';
}

export function targetLanguages(dub, local) {
  return dub === 'local' ? local : (service.targets[dub] || ['en']).map((code) => ({ code, label: language(code) }));
}

export function routeName(settings) {
  return [voices[settings.dub], lips[settings.mode && settings.mode !== 'sync' ? 'off' : settings.lipsync]].join(' · ');
}

export async function initService(settings, refresh, boot) {
  Object.assign(service, await request(session));
  const pair = boot.profiles[0].dubbing_models?.join(' + ');
  const models = {
    local: ['LightDubber', [pair, '逐句校对、重配'].filter(Boolean).join(' · ')],
    seed: [voices.seed, '多人对白更自然，改稿后整段重配'],
    'lightdubber-api': [voices['lightdubber-api'], '保留角色音色，可试听、导出字幕']
  };
  const dialog = $('#settings'),
    key = $('#api-key'),
    dub = $('#dub'),
    sync = $('#lipsync');
  const status = $('#status'),
    error = $('#settings-error'),
    remember = $('#remember input');
  const account = $('#account'),
    showKey = $('#show-key'),
    btn = $('#apply');
  function modelLabel(id, title, description) {
    const local = id === 'local';
    const count = local ? boot.languages.length : service.target_counts[id];
    return `<span class="model">
      <span class="model-title">${title} <em>${local ? '本地' : '云端'}</em>${id === 'seed' ? '<em class="recommended">推荐</em>' : ''}</span>
      <small class="count">${count} 种语言</small>
      <small>${esc(description)}</small>
    </span>`;
  }
  function options(group, choices, value) {
    group.innerHTML = Object.entries(choices)
      .filter(([id]) => (id === 'local' ? service.local : group !== dub || !service.connected || service.targets[id]))
      .map(
        ([id, [title, description]]) => `<label>
        <input type="radio" name="${group.id}" value="${id}" ${id === value ? 'checked' : ''}>
        ${description ? modelLabel(id, title, description) : title}
      </label>`
      )
      .join('');
    if (!$(':checked', group)) $('input', group).checked = true;
  }
  const route = () => ({ dub: $(':checked', dub).value, lipsync: $(':checked', sync).value });
  function apply(route) {
    Object.assign(settings, route);
    if (settings.mode !== 'audio') settings.mode = route.lipsync === 'off' ? 'dub' : 'sync';
    $('#local-help').hidden = !service.local;
    $('span', status).textContent = service.connected ? '已连接 LightX2V' : service.local ? '本地运行' : '连接云端';
    $('i', status).classList.toggle('online', service.connected || service.local);
  }
  function action() {
    btn.textContent = !account.hidden ? '验证并连接' : configure ? '保存设置' : '应用';
  }
  function hints(connect = false) {
    const current = route(),
      cloud = current.dub !== 'local' || current.lipsync === 'api';
    account.hidden = service.connected || (!cloud && !connect);
    showKey.hidden = !configure || service.connected || cloud;
    showKey.textContent = account.hidden ? '连接云端' : '取消';
    if (account.hidden) key.value = '';
    error.hidden = true;
    $('#route-help').textContent = !cloud
      ? '全程本地处理，不消耗积分。'
      : current.dub === 'local'
        ? '原片、本地配音和字幕将上传到云端同步口型。'
        : current.lipsync === 'local'
          ? '原片上传到云端翻配，口型在本地同步。'
          : '原片将上传到云端，提交前可查看预估积分。';
    action();
  }
  let configure;
  service.open = (defaults = false) => {
    configure = defaults;
    const selected = configure ? service.defaults : settings;
    options(dub, models, selected.dub);
    options(
      sync,
      { local: ['本地'], api: ['云端'], off: ['关闭'] },
      configure || settings.mode === 'sync' ? selected.lipsync : 'off'
    );
    sync.parentElement.hidden = !configure && settings.mode === 'audio';
    $('#settings-title').textContent = configure ? '工作台设置' : '翻配与口型';
    $('#remember').hidden = configure;
    remember.checked = false;
    key.value = '';
    $('#connected').hidden = !service.connected;
    hints();
    dialog.showModal();
  };
  status.onclick = () => service.open(true);
  status.disabled = false;
  $('#settings .ico').onclick = () => dialog.close();
  dialog.onclose = () => (key.value = '');
  dub.onchange = sync.onchange = () => hints();
  showKey.onclick = () => {
    hints(account.hidden);
    if (!account.hidden) key.focus();
  };
  key.oninput = () => (error.hidden = true);
  $('#forget').onclick = async () => {
    try {
      Object.assign(service, await request(session, { method: 'DELETE' }));
      apply(service.defaults);
      dialog.close();
      refresh();
      notice('已断开连接。已确认的任务会继续处理。');
    } catch (e) {
      error.hidden = false;
      error.textContent = e.message;
    }
  };
  $('#settings-form').onsubmit = async (e) => {
    e.preventDefault();
    const value = key.value.trim();
    const current = route();
    const persist = configure || remember.checked;
    error.hidden = true;
    if (!account.hidden && !value) {
      error.textContent = '请填写 LightX2V API Key。';
      error.hidden = false;
      key.focus();
      return;
    }
    btn.disabled = true;
    btn.textContent = value ? '正在验证…' : '正在保存…';
    try {
      if (value && !/^[!-~]+$/.test(value)) throw Error('请检查 API Key 格式。');
      if (persist || value) {
        const headers = value ? { 'X-LightX2V-Key': value } : {};
        const saved = await request(session, { method: 'POST', headers, body: persist ? current : service.defaults });
        Object.assign(service, saved);
      }
      if (current.dub !== 'local' && !service.targets[current.dub]) throw Error('当前服务不支持此翻配模型。');
      apply(current);
      dialog.close();
      refresh();
      if (value) notice('已连接 LightX2V');
    } catch (e) {
      error.textContent = e.message;
      error.hidden = false;
    } finally {
      key.value = '';
      btn.disabled = false;
      action();
    }
  };
  service.reset = () => {
    settings.mode = 'sync';
    apply(service.defaults);
  };
  service.reset();
}

export async function confirmCloud(copy, credits, retry = false) {
  const dialog = $('#quote');
  $('#quote-copy').textContent = copy;
  $('#quote strong').textContent = credits.toLocaleString() + ' 积分';
  $('#quote .primary').textContent = retry ? '确认重试' : '确认提交';
  dialog.returnValue = '';
  const confirmation = new Promise((resolve) =>
    dialog.addEventListener('close', () => resolve(dialog.returnValue === 'confirm'), { once: true })
  );
  dialog.showModal();
  if (!(await confirmation)) throw new DOMException('已取消', 'AbortError');
}

export async function submitCloud(body, retarget = false) {
  const quote = await request('/api/cloud/quote', { method: 'POST', body }).catch(async (err) => {
    if (err.status === 403) {
      Object.assign(service, await request(session));
      service.open(true);
    }
    throw err;
  });
  if (quote.step !== 'local') {
    const model = voices[body.dub];
    const edited = body.parent && !retarget;
    const copy =
      quote.step === 'lipsync'
        ? '将原片、配音音轨和字幕发送到云端，由 TBDub 同步口型。'
        : '将原片' +
          (edited ? '和校对后的完整译文' : '') +
          '发送到云端，由 ' +
          model +
          (edited ? ' 重新翻配整段视频' : ' 翻配') +
          (quote.step === 'both' ? '并同步口型。' : '。');
    await confirmCloud(copy + (body.review ? '本次只生成配音和字幕。' : ''), quote.credits);
  }
  const task = await request('/api/cloud/confirm/' + quote.ticket, { method: 'POST' });
  return task.id;
}
