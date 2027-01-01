import {
  api,
  request,
  samples,
  modes,
  projects,
  running,
  submit,
  params,
  workSource,
  openReview,
  readScript,
  exportScript,
  needsLanguage,
  changeTarget
} from './projects.js';
import { $, $$, esc, ic, time, notice, failure, player, pop, closePop } from './ui.js';
import { initService, service, confirmCloud, language, targetLanguages, routeName } from './service.js';
import { editor } from './editor.js';
import { staleNodes } from '/static/studio/graph-state.js';
import { watchCovers } from './covers.js';
import { manage } from './manage.js';
import { showReport } from './report.js';

const main = $('#main'),
  bread = $('#bread'),
  actions = $('#actions'),
  picker = $('#upload');
const mobile = () => matchMedia('(max-width: 890px)').matches;
let boot,
  list = [],
  route = '',
  generation = 0,
  timer,
  media,
  cleanup,
  canLeave,
  uploads,
  local = '',
  file,
  sample;
const settings = { from: 'auto', to: '', mode: 'sync', wav: false };
const targetKey = 'lightdubber.lastTarget';
function lastTarget() {
  try {
    return localStorage.getItem(targetKey) || '';
  } catch {
    return '';
  }
}
function rememberTarget(code) {
  try {
    localStorage.setItem(targetKey, code);
  } catch {
    // Storage may be disabled in private browsing.
  }
}
const label = (c) =>
  c === 'auto'
    ? '自动检测'
    : boot.source_languages.find((l) => l.code === c)?.label ||
      boot.languages.find((l) => l.code === c)?.label ||
      language(c);
const title = (s) => s?.replace(/\.[a-z0-9]{2,5}$/i, '');
const originalVideo = (p) => p.job?.files.source || (p.w && workSource(p.w));
function info(p) {
  if (p.job?.output_mode === 'archive') return '导入成片';
  if (needsLanguage(p)) return '待选择语言';
  if (p.job?.updated_credits != null) return '待确认报价';
  if (p.job?.resume === 'download') return '下载中断';
  const stopped = { failed: '处理失败', interrupted: '已中断', canceled: '已取消' }[p.status];
  if (stopped) return stopped;
  if (running(p.status)) return p.job?.downloading ? '下载中' : '处理中';
  if (p.job?.review || p.w?.latest_run?.target) return '待校对';
  const result = p.to ? label(p.to) + '版' : '对口型';
  if (!p.cloud) return result;
  const mode = p.job.dub === 'local' ? '云端口型' : p.job.lipsync === 'local' ? '云端翻配' : '全云端';
  return result + ' · ' + mode;
}
function details(p) {
  if (p.job?.output_mode === 'archive') return '已导入 · 仅播放和下载';
  const languages = label(p.from) + ' → ' + label(p.to);
  return esc(p.cloud ? languages + ' · ' + routeName(p.job) : languages);
}
const renderLink = (path, name, sub, thumb, active) => `<button class="project ${active ? 'active' : ''}" data-route="${path}">
  ${thumb}
  <span><b>${esc(name)}</b><small>${esc(sub)}</small></span></button>`;
function sidebar() {
  $('#examples div').innerHTML = samples
    .map((s) => renderLink('sample/' + s.id, s.type, label(s.from) + '原片', `<img alt="" src="/samples/${s.poster}">`, route === 'sample/' + s.id))
    .join('');
  $('#history').hidden = !list.length;
  $('#history div').innerHTML = list
    .map((p) => {
      const src = originalVideo(p) || p.job?.files[p.job.result_video_file];
      const thumb = `<span class="blank-thumb"${src ? ` data-cover="${esc(src)}"` : ''}>${ic('film')}</span>`;
      return renderLink('project/' + p.id, title(p.name), info(p), thumb, route.endsWith(p.id));
    })
    .join('');
  watchCovers($('#history'));
}
function step(path) {
  if (uploads) return notice('请先完成或取消上传。');
  if (canLeave && !canLeave()) return;
  if (local && path !== 'file') {
    URL.revokeObjectURL(local);
    local = '';
    file = null;
  }
  history.pushState(null, '', '#' + path);
  render(path).catch(failure);
}
function reset(path) {
  generation++;
  route = path;
  clearTimeout(timer);
  closePop();
  media?.dispose();
  cleanup?.();
  canLeave = null;
  cleanup = null;
  media = null;
  document.body.classList.toggle('review', route.startsWith('review/'));
  if (generation > 1) document.body.classList.remove('nav-open');
  main.className = '';
  main.innerHTML = '<div class="loading" aria-label="正在加载"></div>';
  actions.replaceChildren();
  document.title = path.startsWith('review/') ? '校对译文 · LightDubber' : '视频翻译 · LightDubber';
  bread.textContent = '视频翻译';
  sidebar();
  window.scrollTo(0, 0);
}
function back(name, path = 'new', label = '视频翻译') {
  bread.innerHTML = `<button data-route="${path}" class="quiet">${ic('left')}${label}</button><span class="divider"></span><strong>${esc(name)}</strong>`;
}
function languageField(id, items, value, exclude) {
  const name = id === 'from' ? '原视频语言' : '翻译为';
  const placeholder = id === 'to' ? `<option value="" disabled ${value ? '' : 'selected'}>请选择语言</option>` : '';
  const options = items
    .map(
      ({ code, label }) =>
        `<option value="${esc(code)}" ${code === value ? 'selected' : ''} ${code === exclude ? 'disabled' : ''}>${esc(label)}</option>`
    )
    .join('');
  return `<label>${name}<span class="select"><select aria-label="${name}" id="${id}" required>${placeholder}${options}</select>${ic('down')}</span></label>`;
}
function options() {
  const targets = targetLanguages(settings.dub, boot.languages);
  if (settings.to === settings.from || !targets.some((l) => l.code === settings.to)) settings.to = '';
  const sources = [{ code: 'auto', label: '自动检测' }, ...boot.source_languages];
  return `<div class="choices">${languageField('from', sources, settings.from)}<div class="arrow">${ic('arrow')}</div>${languageField('to', targets, settings.to, settings.from)}
    <div class="field">输出方式<div class="anchor"><button id="mode" class="select" aria-haspopup="true" aria-expanded="false">${modes[settings.mode][0]}${ic('down')}</button></div></div>
  </div>`;
}
function newPage() {
  const wasSample = sample;
  sample = samples.find((s) => route === 'sample/' + s.id);
  if (sample || wasSample || route !== 'file') {
    settings.from = 'auto';
    settings.to = sample?.to || lastTarget();
  }
  const src = sample ? '/samples/' + sample.file : local;
  const name = sample?.name || file?.name || '';
  main.className = 'compose';
  main.innerHTML =
    '<div id="options"></div>' +
    `<div class="card" id="drop">
    ${
      src
        ? `<div class="file-head">${ic('film')}
      <div class="file-meta"><strong>${esc(name)}</strong><small id="file-info">${sample ? '示例视频' : '本地视频'}</small></div>
      <button class="quiet replace" data-act="file">${ic('swap')}更换视频</button><button class="ico" aria-label="移除视频" title="移除视频" data-route="new">${ic('close')}</button>
    </div><div id="video"></div>`
        : `<div class="empty">
      <div class="upload-symbol">${ic('film')}<i>${ic('plus')}</i></div>
      <h1>上传要翻译的视频</h1><p>将视频拖到这里，或从电脑中选择文件</p>
      <button class="primary" data-act="file">${ic('upload')}选择视频</button>
      <small>MP4、MOV、MKV、WebM、AVI、M4V · 最大 ${+(boot.limits.max_upload_bytes / 1024 ** 3).toFixed(2)} GB</small></div>`
    }
    <div class="bottom"></div><div class="sending" hidden><div><b>正在上传</b><progress max="100" value="0"></progress><small>0%</small></div><button class="secondary" id="abort">取消</button></div>
    </div><div id="hint"></div>`;
  if (src)
    media = player($('#video'), {
      src,
      poster: sample ? '/samples/' + sample.poster : '',
      thumbnail: $('.file-head > .i-film'),
      onMeta: (t) =>
        ($('#file-info').textContent =
          time(t) + (sample ? '  ·  示例视频' : file ? '  ·  ' + (file.size / 1024 ** 2).toFixed(1) + ' MB' : ''))
    });
  refreshForm();
  const drop = $('#drop');
  drop.ondragover = (e) => {
    e.preventDefault();
    drop.classList.add('over');
  };
  drop.ondragleave = (e) => {
    if (!drop.contains(e.relatedTarget)) drop.classList.remove('over');
  };
  drop.ondrop = (e) => {
    e.preventDefault();
    drop.classList.remove('over');
    setFile(e.dataTransfer.files[0]);
  };
}
function refreshForm() {
  if ($('#language-change')) return render(route).catch(failure);
  if (!$('#options')) return;
  $('#options').innerHTML = options();
  $('#from').onchange = (e) => {
    settings.from = e.target.value;
    refreshForm();
    $('#from').focus();
  };
  $('#to').onchange = (e) => {
    settings.to = e.target.value;
    rememberTarget(settings.to);
    bottom();
  };
  $('#mode').onclick = (e) => {
    const menu = pop(
      e.currentTarget,
      Object.entries(modes)
        .map(
          ([key, [name, desc]]) =>
            `<button data-type="${key}" class="option ${key === settings.mode ? 'chosen' : ''}"><span><b>${name}</b><small>${desc}</small></span>${key === settings.mode ? ic('check') : ''}</button>`
        )
        .join('') +
        (settings.mode === 'audio'
          ? ''
          : `<label class="toggle"><input type="checkbox" id="wav" ${settings.wav ? 'checked' : ''}>同时导出 WAV 音轨</label>`),
      'modes'
    );
    if (menu && $('#wav'))
      $('#wav').onchange = (e) => {
        settings.wav = e.target.checked;
        closePop();
        bottom();
      };
    if (menu)
      menu.onclick = (e) => {
        const k = e.target.closest('button')?.dataset.type;
        if (!k) return;
        closePop();
        settings.mode = k;
        if (k === 'sync' && settings.lipsync === 'off') settings.lipsync = service.local ? 'local' : 'api';
        $('#mode').innerHTML = modes[k][0] + ic('down');
        bottom();
      };
  };
  bottom();
}
function bottom() {
  const sync = settings.mode === 'sync';
  const disabled = (sample || file) && settings.to && settings.from !== settings.to ? '' : 'disabled';
  const link = `<button class="quiet route" id="route" aria-haspopup="dialog">${ic('settings')}${routeName(settings)}</button>`;
  $('.bottom').innerHTML = `${link}<div class="buttons">
    ${sync && settings.dub !== 'lightdubber-api' ? `<button class="secondary" id="first" ${disabled} title="先生成译文和配音，校对后再同步口型">${ic('edit')}先校对译文</button>` : ''}
    <button class="primary" id="start" ${disabled}>${ic('translate')}${sync ? '直接翻译' : '开始翻译'}</button></div>`;
  $('#hint').textContent =
    !service.local && !service.connected
      ? '请先连接 LightX2V API Key。'
      : settings.dub === 'lightdubber-api'
        ? 'LightDubber Pro 可导出字幕，暂不支持改稿重配。'
        : settings.wav || (settings.dub !== 'local' && sync)
          ? '将同时导出 WAV 音轨。'
          : '';
  $('#route').onclick = () => service.open();
  if ($('#first')) $('#first').onclick = () => send(true);
  $('#start').onclick = () => send(false);
}
function setFile(f) {
  if (!f || uploads) return;
  if (!/\.(mp4|mov|mkv|webm|avi|m4v)$/i.test(f.name) || !f.size) return notice('请选择可用的视频文件。', true);
  if (f.size > boot.limits.max_upload_bytes) return notice('视频超出上传大小限制。', true);
  if (local) URL.revokeObjectURL(local);
  file = f;
  local = URL.createObjectURL(file);
  step('file');
}
async function send(first) {
  if (uploads || !settings.to || settings.from === settings.to) return;
  if (!service.connected && (settings.dub !== 'local' || (settings.mode === 'sync' && settings.lipsync === 'api')))
    return service.open();
  const ctrl = new AbortController();
  uploads = ctrl;
  media.pause();
  $('#abort').disabled = false;
  $('#status').disabled = true;
  const sender = $('.sending');
  sender.hidden = false;
  $('.bottom').hidden = true;
  $$('.choices button,.choices select,.file-head button').forEach((b) => (b.disabled = true));
  $('#abort').onclick = () => ctrl.abort();
  try {
    let selected = file;
    if (sample) {
      $('b', sender).textContent = '正在读取示例';
      const res = await fetch('/samples/' + sample.file, { signal: ctrl.signal });
      if (!res.ok) throw Error('示例视频读取失败。');
      selected = new File([await res.blob()], sample.name, { type: 'video/mp4' });
    }
    $('b', sender).textContent = '正在上传';
    const id = await submit(
      selected,
      { ...settings, first },
      (n, total) => {
        const ratio = Math.round((n * 100) / total);
        $('progress', sender).value = ratio;
        $('small', sender).textContent = ratio + '%';
        if (n === total) {
          $('b', sender).textContent = '正在创建项目';
          $('#abort').disabled = true;
        }
      },
      ctrl.signal
    );
    uploads = null;
    $('#status').disabled = false;
    list = await projects();
    step('project/' + id);
  } catch (error) {
    uploads = null;
    $('#status').disabled = false;
    failure(error);
    sender.hidden = true;
    $('.bottom').hidden = false;
    $$('.choices button,.choices select,.file-head button').forEach((b) => (b.disabled = false));
  }
}

function chooseLanguage(p) {
  const gen = generation,
    job = p.job;
  const mode =
    job?.output_type === 'audio' || (job?.result_audio_file && !job.result_video_file && !p.cloud)
      ? 'audio'
      : job?.lipsync === 'off' || job?.sync_lips === false
        ? 'dub'
        : 'sync';
  const source = label(p.to);
  const connect = p.cloud && !service.connected;
  const targets = connect ? [] : targetLanguages(job?.dub || 'local', boot.languages);
  document.body.classList.remove('review');
  document.title = '选择目标语言 · LightDubber';
  back(title(p.name));
  main.className = 'compose';
  main.innerHTML = `<div class="choices" id="language-change">
    <div class="detected">原视频语言<span class="select">${esc(source)}<small>已检测</small></span></div>
    <div class="arrow">${ic('arrow')}</div>${languageField('to', targets, '', p.to)}
    <div class="field">输出方式<span class="select">${modes[mode][0]}</span></div>
  </div>
  <p class="language-note" role="status">原视频已是${esc(source)}，请选择其他目标语言。</p>
  <div class="card">
    <div class="file-head">${ic('film')}<span class="file-meta"><strong>${esc(p.name)}</strong><small id="file-info"></small></span></div>
    <div id="video"></div>
    <div class="bottom"><span class="route">${esc(p.cloud ? routeName(job) : mode === 'sync' ? '本地翻配 · 本地口型' : '本地翻配')}</span>
      <button id="continue" class="primary" ${connect ? '' : 'disabled'}>${connect ? '连接云端' : '继续翻译'}</button>
    </div>
  </div>`;
  media = player($('#video'), {
    src: originalVideo(p),
    thumbnail: $('.file-head > .i-film'),
    onMeta: (t) => ($('#file-info').textContent = time(t))
  });
  const to = $('#to'),
    btn = $('#continue');
  to.disabled = connect;
  to.onchange = () => {
    rememberTarget(to.value);
    btn.disabled = !to.value || to.value === p.to;
    $('.language-note').textContent = '';
  };
  btn.onclick = async () => {
    if (connect) return service.open(true);
    if (!to.value || to.value === p.to) return;
    btn.disabled = to.disabled = true;
    media.pause();
    try {
      const id = await changeTarget(p, to.value);
      await refresh('project/' + id, gen);
    } catch (e) {
      if (gen !== generation) return;
      btn.disabled = to.disabled = false;
      failure(e);
    }
  };
}

function showStatus(p, run) {
  const path = p.cloud ? '/api/cloud/projects/' + p.id : '/api/jobs/' + p.id;
  const busy = running(p.status),
    states = Object.entries(run?.nodes || {});
  const activity = run?.activity || p.job?.activity;
  const count = run ? states.filter(([, v]) => ['succeeded', 'cached'].includes(v.status)).length : p.job?.stages_done;
  const total = run?.order?.length || p.job?.stages_total;
  const bar = total
    ? `value="${count}" max="${total}" aria-label="已完成 ${count} / ${total} 个步骤"`
    : 'aria-label="正在处理"';
  if (!$('#working')) {
    main.className = 'compose result';
    back(title(p.name));
    main.innerHTML = `<div class="card"><div class="file-head"><span class="file-meta"><strong>${esc(p.name)}</strong><small>${details(p)}</small></span></div>
      <div id="video"></div><div id="working" role="status"></div></div>`;
    const src = originalVideo(p);
    if (src) media = player($('#video'), { src });
  }
  const status = p.status === 'queued' ? '排队中' : activity?.label || p.job?.stage_label || '正在处理';
  const resume = p.job?.resume;
  const newQuote = p.job?.updated_credits;
  const action = newQuote != null ? '查看新报价' : {
    retry: '重试原任务', submit: '确认并继续',
    poll: '继续查询', download: '继续下载', local: '继续本地口型同步', mix: '继续本地处理'
  }[resume];
  const stopped = { canceled: '任务已取消', interrupted: '任务已中断', draft: '草稿', revised: '请更新配音后继续校对' }[p.status];
  const box = $('#working');
  if (busy) {
    box.innerHTML = `<div><b>${esc(status)}</b><small>${esc(activity?.detail || '')}</small><progress ${bar}></progress></div>
      <button class="secondary" id="cancel" ${p.job?.downloading ? 'hidden' : ''} ${p.status === 'canceling' ? 'disabled' : ''}>${p.status === 'canceling' ? '正在取消' : '取消任务'}</button>`;
    $('#cancel').onclick = async (e) => {
      if (!confirm('确定取消当前任务？')) return;
      e.currentTarget.disabled = true;
      try {
        if (run) await api.cancel(p.id, run.id);
        else await request(path + '/cancel', { method: 'POST' });
      } catch (err) {
        failure(err);
      }
    };
    const now = generation;
    const check = async () => {
      if (now !== generation) return;
      try {
        const current = p.w ? await api.runState(p.id, run.id) : await request(path);
        if (now !== generation) return;
        if (running(current.status)) {
          p.status = current.status;
          if (!p.w) p.job = current;
          showStatus(p, p.w ? current : null);
        } else {
          await refresh('project/' + p.id, now);
        }
      } catch (err) {
        if (now === generation) {
          failure(err);
          timer = setTimeout(check, 4200);
        }
      }
    };
    timer = setTimeout(check, 2450);
    return;
  }
  const translationFailed = run?.failed_node === 'translation';
  const reason = newQuote != null ? '报价已更新'
    : translationFailed ? '翻译失败'
    : resume === 'download' ? '下载中断'
    : stopped || '处理失败';
  const next = action
    ? `<button class="secondary" id="resume">${action}</button>`
    : p.w || p.job?.can_resume
      ? `<button class="secondary" id="retry">${p.status === 'revised' ? '更新配音' : translationFailed ? '重新翻译' : '继续处理'}</button>`
      : '<button class="secondary" data-route="new">新建翻译</button>';
  box.innerHTML = `<div><b>${reason}</b><small>${esc((run?.error || p.job?.error || '').slice(0, 140))}</small></div>${next}`;
  const retryCloud = resume === 'retry';
  if ($('#resume'))
    $('#resume').onclick = async (e) => {
      if (!service.connected && !['local', 'mix'].includes(resume)) return service.open(true);
      e.currentTarget.disabled = true;
      try {
        let query = '';
        if (retryCloud || resume === 'submit') {
          const copy = retryCloud ? '使用原任务编号重试，无需重新上传素材。' : '上次未提交到云端。确认后将发送素材。';
          await confirmCloud(copy, newQuote ?? p.job.credits, retryCloud);
          query = retryCloud ? '?retry_failed=true' : '?confirm_submit=true';
          if (newQuote != null) query += '&approved_credits=' + encodeURIComponent(newQuote);
        }
        await request(path + '/resume' + query, { method: 'POST' });
        await refresh('project/' + p.id, generation);
      } catch (err) {
        failure(err);
        if ($('#resume')) $('#resume').disabled = false;
      }
    };
  if ($('#retry'))
    $('#retry').onclick = async (e) => {
      e.currentTarget.disabled = true;
      try {
        const target = run && p.status !== 'revised' ? run.target : 'mix';
        if (p.w) await api.run(p.id, target, p.w.revision, target === 'mix');
        else await request(path + '/continue', { method: 'POST' });
        await refresh(route, generation);
      } catch (err) {
        failure(err);
        if ($('#retry')) $('#retry').disabled = false;
      }
    };
}
function result(p, run) {
  const files = p.job?.files || {},
    original = originalVideo(p),
    changed = run?.nodes.compose?.outputs?.video?.url;
  const dubbed = changed || files[p.job?.result_video_file];
  const audio = !dubbed && files[p.job?.result_audio_file];
  const report = changed ? run.nodes.compose.lipsync_report : p.job?.lipsync_report;
  const archive = p.job?.output_mode === 'archive';
  const summary = archive ? '已导入成片' : audio
    ? '配音完成'
    : report?.rendered?.length === 0 || (!changed && p.job?.video_mode === 'audio_only')
      ? '已配音，画面未改动'
      : report?.audio_only?.length || (!changed && p.job?.video_mode === 'partially_lip_edited')
        ? '部分片段已同步口型'
        : '翻译完成';
  const choices = [
    ['译制版', dubbed],
    ['原片', original],
    ['对比', !changed && files['comparison.mp4']]
  ].filter((c) => c[1]);
  main.className = 'compose result';
  back(title(p.name));
  main.innerHTML = `<div class="card">
    <div class="file-head"><div class="file-meta"><strong>${esc(p.name)}</strong><small>${details(p)}</small></div>
      ${audio || choices.length < 2 ? '' : `<div class="segments">${choices.map(([name], i) => `<button data-view="${i}" class="${i ? '' : 'on'}">${name}</button>`).join('')}</div>`}
    </div><div id="video"></div>
    <div class="bottom"><span class="done">${ic('checkcircle')}${summary}</span>
      <div class="buttons">${p.job?.can_review || p.w ? `<button data-route="review/${p.id}" class="secondary">${ic('edit')}校对译文</button>` : ''}
        <div class="anchor"><button class="primary" id="download" aria-expanded="false">${ic('download')}下载${ic('down')}</button></div></div></div><div id="report"></div></div>`;
  if (audio)
    $('#video').innerHTML = `<div class="audio">${ic('waveform')}<audio controls src="${esc(audio)}"></audio></div>`;
  else {
    media = player($('#video'), { src: dubbed || original });
    $$('[data-view]').forEach(
      (btn, i) =>
        (btn.onclick = () => {
          media.source(choices[i][1], '', media.v.currentTime, !media.v.paused);
          $$('[data-view]').forEach((b) => b.classList.toggle('on', b === btn));
        })
    );
  }
  showReport($('#report'), report, changed ? null : p.job, (start, end) => {
    $$('[data-view]').forEach((button, i) => button.classList.toggle('on', i === 0));
    media.source(dubbed, '', start, true, end);
    $('#video').scrollIntoView({ block: 'nearest' });
  });
  let script;
  $('#download').onclick = async (e) => {
    const button = e.currentTarget;
    if (changed && !script) {
      button.disabled = true;
      try {
        script = await readScript(p.w, run);
      } catch {
        notice('暂时无法读取新版音轨和字幕，仍可下载视频。', true);
      } finally {
        button.disabled = false;
      }
      if (!button.isConnected) return;
    }
    const names = [
      [archive ? '成片' : '译制视频', dubbed, archive ? p.name.split('.').pop() : 'mp4'],
      ['配音音轨', changed ? script?.mix : files['mixed.wav'], 'wav'],
      ['译文字幕', !changed && files['translated.srt'], 'srt'],
      ['原文', !changed && files['source.txt'], 'txt']
    ];
    const el = pop(
      button,
      names
        .filter(([, url]) => url)
        .map(
          ([type, url, ext]) =>
            `<a href="${esc(url)}" download="${esc(title(p.name))}.${ext}">${type}<small>${ext.toUpperCase()}</small></a>`
        )
        .join('') + (script ? '<button data-track="target">译文字幕<small>SRT</small></button><button data-track="source">原文字幕<small>SRT</small></button>' : ''),
      'downloads'
    );
    if (el) el.onclick = (event) => {
      const track = event.target.closest('button')?.dataset.track;
      if (track) exportScript(script.lines, p.name, track === 'source');
      closePop();
    };
  };
}
async function refresh(path, gen) {
  const all = await projects();
  if (gen !== generation) return;
  list = all;
  history.replaceState(null, '', '#' + path);
  await render(path);
}
async function render(path) {
  if (path === 'file' && !file) path = 'new';
  if (path === 'new') service.reset();
  reset(path);
  const gen = generation;
  const id = path.split('/')[1],
    p = list.find((x) => x.id === id);
  if (!path.match(/^(project|review)\//)) return newPage();
  if (!p) {
    main.innerHTML = `<div class="missing">当前浏览器里没有这个项目。<button class="secondary" data-route="new">新建翻译</button></div>`;
    return;
  }
  let run;
  try {
    if (p) {
      if (p.cloud) {
        p.job = await request('/api/cloud/projects/' + p.id);
        p.status = p.job.status;
      } else if (path.startsWith('review/') && !p.w && !needsLanguage(p)) await openReview(p);
      else if (p.w) p.w = await api.get(p.id);
      if (gen !== generation) return;
      if (p.w) {
        p.to = params(p.w, 'translation').target_language;
        const rid = p.w.latest_run?.id;
        if (rid) run = await api.runState(p.id, rid);
        if (gen !== generation) return;
        p.status = run?.status || 'draft';
        const currentVideo = run?.nodes.compose?.outputs?.video?.url;
        if (path.startsWith('project/') && (currentVideo || (run && !running(p.status) && p.status !== 'succeeded'))) {
          const versions = await api.versions(p.id);
          if (gen !== generation) return;
          if (versions.length > (currentVideo ? 1 : 0)) {
            actions.innerHTML = '<div class="anchor"><button id="versions" class="quiet" aria-expanded="false">历史成片' + ic('down') + '</button></div>';
            $('#versions').onclick = (e) => pop(e.currentTarget, versions.map((v, i) =>
              `<a href="${esc(v.url)}" target="_blank" rel="noopener">第 ${versions.length - i} 版${!i && currentVideo ? '（当前）' : ''}<small>${new Date(v.updated_at * 1000).toLocaleString('zh-CN')}</small></a>`
            ).join(''), 'downloads versions');
          }
        }
        if (
          currentVideo &&
          p.from === 'auto' &&
          !running(p.status) &&
          path.startsWith('project/')
        ) {
          const node = await api.nodeState(p.id, run.id, 'tts');
          p.from = node.outputs?.dialogue?.data?.source_language || p.from;
          if (gen !== generation) return;
        }
      }
      if (p.status !== 'succeeded') return showStatus(p, run);
      if (needsLanguage(p)) return chooseLanguage(p);
      if (run?.translation_skipped && !run.is_current_revision) return showStatus({ ...p, status: 'draft' }, run);
      if (run) {
        const prior = !run.is_current_revision && (await api.runGraph(p.id, run.id)).graph;
        if (gen !== generation) return;
        if (!run.nodes.tts?.outputs?.dialogue || (prior && staleNodes(p.w.graph, prior).has('translation'))) {
          return showStatus({ ...p, status: 'revised' }, run);
        }
      }
      if (
        path.startsWith('project/') &&
        !p.job?.review &&
        (!p.w || (run?.nodes.compose?.outputs?.video?.url && run.is_current_revision))
      )
        return result(p, run);
    }
    const pre = p.job?.review || (!p.job && !run?.nodes.compose?.outputs?.video?.url);
    document.title = '校对译文 · LightDubber';
    document.body.classList.add('review');
    back(title(p.name), pre ? 'new' : 'project/' + id, pre ? '视频翻译' : '返回成片');
    const live = await editor({
      main,
      actions,
      p,
      run,
      label,
      active: () => gen === generation,
      reload: (next = id) => refresh('project/' + next, gen)
    });
    if (gen !== generation) return live?.dispose();
    cleanup = live.dispose;
    canLeave = live.canLeave;
  } catch (error) {
    if (gen !== generation) return;
    if (error.failedNode === 'translation' && p.w) {
      actions.replaceChildren();
      document.body.classList.remove('review');
      return showStatus({ ...p, status: 'failed' }, { ...run, failed_node: error.failedNode, error: error.message });
    }
    failure(error);
    main.innerHTML = `<div class="missing">暂时无法打开项目。<button class="secondary" data-act="retry">重新加载</button></div>`;
  }
}
document.addEventListener('click', (e) => {
  const btn = e.target.closest('[data-act],[data-route]');
  if (!btn) return;
  if (btn.dataset.route) return step(btn.dataset.route);
  switch (btn.dataset.act) {
    case 'new':
      step('new');
      break;
    case 'file':
      picker.click();
      break;
    case 'collapse':
      document.body.classList.toggle(mobile() || document.body.classList.contains('review') ? 'nav-open' : 'collapse');
      break;
    case 'help':
      $('#help').showModal();
      break;
    case 'retry':
      location.reload();
      break;
  }
});
picker.onchange = () => {
  setFile(picker.files[0]);
  picker.value = '';
};
window.onbeforeunload = (e) => {
  if (uploads || canLeave?.dirty?.()) {
    e.preventDefault();
    e.returnValue = '';
  }
};
window.onpopstate = () => {
  if (uploads || (canLeave && !canLeave())) {
    history.pushState(null, '', '#' + route);
    return;
  }
  render(location.hash.slice(1) || 'new').catch(failure);
};
$$('[data-i]').forEach((e) => (e.innerHTML = ic(e.dataset.i)));
$$('button[data-act=collapse]').forEach((b) => (b.innerHTML = ic('panel')));
$('#manage-open').onclick = () => {
  if (uploads || canLeave?.dirty?.()) return notice('请先完成上传或保存修改。');
  manage(service.local, async (id, removed) => {
    if (!removed) return refresh('project/' + id, generation);
    if (route.endsWith('/' + id)) return refresh('new', generation);
    list = await projects();
    sidebar();
  });
};
async function init() {
  try {
    boot = await api.bootstrap();
    await initService(settings, refreshForm, boot);
    for (const item of [...samples]) if (!service.samples.includes(item.file)) samples.splice(samples.indexOf(item), 1);
    $('#examples').hidden = !samples.length;
    list = await projects();
    $('#manage-open').disabled = false;
    await render(location.hash.slice(1) || 'new');
  } catch (err) {
    failure(err);
    main.innerHTML =
      '<div class="missing">本地服务连接失败。<button class="secondary" data-act="retry">重新连接</button></div>';
  }
}
init();
