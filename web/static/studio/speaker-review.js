import { el, formatTime } from './dom.js';
import { icon } from './icons.js';
import { faceThumbnail } from './output-layout.js';

const modes = { offscreen: '画外音', unresolved: '待确认' };
const pageSize = 8;

function personName(id) {
  const match = /^person_0*(\d+)$/.exec(id || '');
  return match ? `人物 ${Number(match[1])}` : id || '待确认';
}

function voiceName(id) {
  const match = /^speaker_(\d+)$/.exec(id || '');
  if (match) return `Speaker ${match[1]}`;
  if (id?.startsWith('visual__')) return `${personName(id.slice(8))} 的音色`;
  if (id?.startsWith('unknown_')) return '未识别音色';
  return id || '未确定';
}

function soundIds(row) {
  if (Array.isArray(row.acoustic_speaker_ids)) return row.acoustic_speaker_ids;
  if (row.acoustic_speaker_id) return [row.acoustic_speaker_id];
  return (row.speaker_ids || [row.speaker_id]).filter(id => id && !/^(visual__|unknown_)/.test(id));
}

function bindingMode(row) {
  return row.binding_mode || (row.person_id ? 'visible' : 'unresolved');
}

function who(row) {
  return row.person_id ? personName(row.person_id) : modes[bindingMode(row)];
}

function correctedRow(base, patch) {
  const row = { ...base, ...patch };
  if (!patch) return row;
  if ('speaker_id' in patch) row.speaker_identity_source = 'manual_voice';
  else if ('person_id' in patch && base?.speaker_identity_source !== 'manual_voice' &&
      (!base?.speaker_id || base.speaker_id === `visual__${base.person_id}`)) {
    const raw = soundIds(base || {});
    row.speaker_id = row.person_id ? `visual__${row.person_id}` : (raw.length === 1 ? raw[0] : null);
  }
  return row;
}

function firstIndex(frames, target) {
  let lo = 0, hi = frames.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (frames[mid] < target) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

// Only frames inside this utterance are eligible, including on either side of a cut.
function intervalPeople(plan, start, end) {
  const first = Math.max(0, Math.ceil(start * plan.fps - 1e-7));
  const stop = Math.min(plan.frames, Math.ceil(end * plan.fps - 1e-7));
  const center = (first + stop - 1) / 2;
  const people = new Map();
  const tracks = [];
  for (const track of plan.tracks) {
    const frames = track.frames;
    if (!track.person_id || !frames.length || frames[0] >= stop || frames.at(-1) < first) continue;
    const lo = firstIndex(frames, first), hi = firstIndex(frames, stop);
    if (lo === hi) continue;
    tracks.push(track);
    let person = people.get(track.person_id);
    if (!person) {
      person = { id: track.person_id, evidence: new Map(), frame: null, distance: Infinity, weak: true };
      people.set(person.id, person);
    }
    if (track.manual || track.identity_quality?.match_eligible !== false) person.weak = false;
    for (let i = lo; i < hi; i++) {
      const frame = frames[i];
      const score = track.asd_scores?.[i];
      if (Number.isFinite(score)) person.evidence.set(frame, Math.max(person.evidence.get(frame) ?? -Infinity, score));
      const distance = Math.abs(frame - center);
      if (track.bboxes[i] && distance < person.distance) {
        Object.assign(person, { frame, distance, bbox: track.bboxes[i] });
      }
    }
  }
  return { people, tracks };
}


function label(text, control) {
  return el('label', { class: 'sr-field' }, el('span', { text }), control);
}

function button(text, handler, options = {}) {
  return el('button', { type: 'button', text, on: { click: handler }, ...options });
}

function timeRange(row) {
  return `${row.start.toFixed(2)}–${formatTime(row.end)}`;
}

export function speakerReview(plan, { video, frameURL, onEdit, edits = [], selectedId, warnings, allowAddRemove = false, isLocked = () => false } = {}) {
  const root = el('section', { class: 'speaker-review', 'aria-label': '说话人核对' });
  const originals = new Map(plan.utterances.map(row => [row.id, row]));
  const corrections = new Map(edits.map(patch => [patch.id, { ...patch }]));
  const rows = new Map();
  for (const id of new Set([...originals.keys(), ...corrections.keys()])) {
    const row = correctedRow(originals.get(id), corrections.get(id));
    if (!row.delete) rows.set(id, row);
  }

  const voices = [...new Set([...Object.keys(plan.speakers || {}), ...[...rows.values()].flatMap(soundIds)])].sort();
  const voiceFilter = el('select', { 'aria-label': '按原声说话人筛选' }, el('option', { value: '', text: '全部原声' }));
  for (const voice of voices) voiceFilter.append(el('option', { value: voice, text: voiceName(voice) }));
  if ([...rows.values()].some(row => !soundIds(row).length)) voiceFilter.append(el('option', { value: '?', text: '原声未识别' }));
  const attention = el('input', { type: 'checkbox' });
  const list = el('div', { class: 'sr-list', 'aria-label': '对白列表' });
  const pages = el('nav', { class: 'sr-pages', 'aria-label': '对白分页' });
  const detail = el('div', { class: 'sr-detail' });
  const notice = el('p', { class: 'sr-notice', role: 'status' });
  const summary = el('small');
  const actions = el('div', { class: 'sr-editor-actions' }, summary);
  if (allowAddRemove && onEdit) actions.append(button('新增对白', add, { class: 'button quiet', 'data-review-edit': '' }));
  root.append(el('header', { class: 'sr-top' }, el('h3', {}, icon('face'), '谁在说话'), actions),
    el('div', { class: 'sr-filters' }, voiceFilter,
      el('label', {}, attention, '只看需核对')), list, pages, detail, notice);
  let page = 0;
  let activeId = selectedId === null ? null : rows.has(selectedId) ? selectedId : rows.keys().next().value;
  let newId = null;
  let stopMedia = () => {};
  let previousFilter = '', previousAttention = false;
  function add() {
    if (isLocked() || !canLeave()) return;
    const duration = plan.frames / plan.fps;
    const start = Math.min(rows.get(activeId)?.end || 0, Math.max(0, duration - 1));
    newId = `utterance_${crypto.randomUUID().slice(0, 8)}`;
    rows.set(newId, { id: newId, start, end: Math.min(start + 1, duration), text: '', speaker_id: null, person_id: null });
    activeId = newId;
    voiceFilter.value = previousFilter = '';
    attention.checked = previousAttention = false;
    show();
    root.querySelector('textarea')?.focus();
  }
  const peopleByVoice = new Map();
  function warning(row) {
    if (warnings && !corrections.size) return warnings[row.id] || '';
    if (bindingMode(row) === 'offscreen' || row.human_speech === false) return '';
    if (!row.person_id) return '尚未确定是哪位人物在说话。';
    if (row.binding_mode || row.assignment_source?.startsWith('human_')) return '';
    const ids = soundIds(row);
    if (ids.length > 1) return '这句原声检测到了多个声音编号。';
    if (ids.some(id => peopleByVoice.get(id)?.size > 1 || plan.speakers?.[id]?.status === 'ambiguous_visual_identity'))
      return '同一原声编号关联到多个人物，请结合原片核对。';
    return '';
  }
  function filteredRows() {
    return [...rows.values()].filter(row => {
      const ids = soundIds(row);
      return (!attention.checked || warning(row)) && (!voiceFilter.value ||
        (voiceFilter.value === '?' ? !ids.length : ids.includes(voiceFilter.value)));
    }).sort((a, b) => a.start - b.start || a.end - b.end);
  }
  function canLeave() {
    if (root.dataset.pending !== 'true') return true;
    notice.textContent = '请先应用或取消这句的修改。';
    root.querySelector('[data-review-apply]')?.focus();
    return false;
  }
  function showList() {
    peopleByVoice.clear();
    for (const row of rows.values()) {
      if (!row.person_id || row.human_speech === false) continue;
      for (const voice of soundIds(row)) {
        if (!peopleByVoice.has(voice)) peopleByVoice.set(voice, new Set());
        peopleByVoice.get(voice).add(row.person_id);
      }
    }
    const filtered = filteredRows();
    if (activeId !== null && !filtered.some(row => row.id === activeId)) activeId = filtered[0]?.id;
    page = Math.max(0, Math.floor(filtered.findIndex(row => row.id === activeId) / pageSize));
    summary.textContent = `${filtered.length} / ${rows.size} 句`;
    list.replaceChildren();
    for (const row of filtered.slice(page * pageSize, (page + 1) * pageSize)) {
      const ids = soundIds(row);
      const item = button('', () => {
        if (row.id !== activeId && canLeave()) { activeId = row.id; show(); }
      }, { class: 'sr-row', 'aria-pressed': String(row.id === activeId), 'data-utterance': row.id });
      item.append(el('span', { class: 'sr-row-top' },
        el('time', { text: timeRange(row) }), el('span', { class: 'sr-speakers', text: ids.map(voiceName).join(' / ') || '原声未识别' }),
        warning(row) && row.person_id ? el('span', { class: 'sr-review-flag', text: '需核对', title: warning(row) }) : null,
        el('span', { class: 'sr-who', text: who(row) })),
        el('span', { class: 'sr-row-text', text: row.text }));
      list.append(item);
    }
    if (!filtered.length) list.append(el('p', { class: 'editor-note', text: rows.size ? '该筛选下没有对白。' : '没有对白。' }));
    pages.replaceChildren();
    if (filtered.length > pageSize) {
      const changePage = step => {
        if (canLeave()) { activeId = filtered[(page + step) * pageSize].id; show(); }
      };
      pages.append(button('上一页', () => changePage(-1), { disabled: page === 0 }),
        el('span', { text: `${page + 1} / ${Math.ceil(filtered.length / pageSize)}` }),
        button('下一页', () => changePage(1), { disabled: (page + 1) * pageSize >= filtered.length }));
    }
  }
  function applyFilters() {
    if (!canLeave()) {
      voiceFilter.value = previousFilter;
      attention.checked = previousAttention;
      return;
    }
    previousFilter = voiceFilter.value;
    previousAttention = attention.checked;
    if (activeId === null) activeId = undefined;
    show();
  }
  voiceFilter.addEventListener('change', applyFilters);
  attention.addEventListener('change', applyFilters);
  function show() {
    stopMedia();
    root.dataset.pending = 'false';
    notice.textContent = '';
    showList();
    detail.replaceChildren();
    if (!activeId) {
      if (activeId === null && rows.size) detail.append(el('p', { class: 'sr-context', text: '没有唯一对应的台词，请从列表选一句。' }));
      return;
    }
    const row = rows.get(activeId);
    const source = originals.get(activeId);
    const preview = utteranceReview(plan, row, {
      video, frameURL, onEdit, isLocked, source, hasDraft: corrections.has(activeId),
      translationChoice: corrections.get(activeId)?.requires_translation ??
        plan.human_edits?.findLast(p => p.id === activeId && 'requires_translation' in p)?.requires_translation,
      isNew: activeId === newId, allowAddRemove, warning: warning(row),
      pending: value => { root.dataset.pending = String(value); notice.textContent = ''; },
      cancel: () => {
        if (newId === row.id) { rows.delete(newId); newId = null; }
        show();
      },
      apply: async patch => {
        if (isLocked()) throw new Error('工作流正在保存或运行，请稍后应用修改。');
        const result = await onEdit(patch);
        if (result === false) throw new Error('修改未应用，请重新检查当前工作流。');
        if (!root.isConnected) return;
        if (patch.delete) {
          rows.delete(patch.id);
          show();
          notice.textContent = '对白已移除，可撤销。';
          return;
        }
        newId = null;
        corrections.set(patch.id, { ...corrections.get(patch.id), ...patch });
        rows.set(row.id, correctedRow(source, corrections.get(patch.id)));
        show();
        notice.textContent = '修改已应用到工作流。保存并重跑受影响的节点后生成新结果。';
      }
    });
    detail.append(preview.element);
    stopMedia = preview.stop;
    for (const group of root.querySelectorAll('[data-review-edit]')) group.inert = isLocked();
  }
  show();
  return root;
}

function utteranceReview(plan, row, { video, frameURL, onEdit, isLocked, source, hasDraft, isNew, allowAddRemove,
  translationChoice, warning, pending, cancel, apply }) {
  const area = el('div', { class: 'sr-utterance' });
  const initialMode = bindingMode(row);
  let mode = initialMode, person = row.person_id || null;
  let start = row.start, end = row.end, busy = false;
  let visible = intervalPeople(plan, start, end);
  let touchedBinding = false;
  const originalVoice = row.speaker_id || '';
  let voiceTouched = false;
  const voice = el('input', {
    value: originalVoice, type: 'text', maxLength: 80, autocomplete: 'off',
    pattern: '[A-Za-z0-9_\\-]{1,80}', placeholder: isNew ? '随可见人物选择' : '未确定', 'aria-label': '配音声音编号'
  });
  const suggestions = el('datalist', { id: `review-voices-${crypto.randomUUID()}` });
  const known = new Set([...Object.keys(plan.speakers || {}), ...plan.utterances.map(item => item.speaker_id).filter(Boolean)]);
  for (const id of known) suggestions.append(el('option', { value: id, label: voiceName(id) }));
  voice.setAttribute('list', suggestions.id);
  const line = el('textarea', { value: row.text, rows: 2, required: true, 'aria-label': '本句原文' });
  const bound = (name, value) => el('input', { type: 'number', value, step: 'any', min: 0,
    max: plan.frames / plan.fps, required: true, 'aria-label': name });
  const from = bound('本句开始时间', row.start), to = bound('本句结束时间', row.end);
  const dubbing = el('select', { 'aria-label': '本句配音方式' });
  const initialChoice = translationChoice === undefined ? '' : String(translationChoice);
  if (initialChoice === '') dubbing.append(el('option', { value: '', text: `按工作流（当前${row.requires_translation === false ? '保留原声' : '翻译'}）` }));
  dubbing.append(el('option', { value: 'true', text: '翻译并配音' }), el('option', { value: 'false', text: '保留原声' }));
  dubbing.value = initialChoice;
  const timing = el('details', { class: 'sr-advanced' },
    el('summary', { text: '修改原文、时间与配音音色' }),
    label('本句原文', line), el('div', { class: 'sr-times' }, label('开始（秒）', from), label('结束（秒）', to)),
    label('配音声音编号', voice), suggestions, allowAddRemove ? label('本句配音方式', dubbing) : null);
  timing.open = isNew;
  const form = el('fieldset', { class: 'sr-form', 'data-review-edit': '' });
  const buttons = el('div', { class: 'sr-people', role: 'group', 'aria-label': '本句可见人物' });
  const choices = el('div', { class: 'sr-choices' });
  const info = el('p', { class: 'sr-context' });
  const evidence = el('details', { class: 'sr-evidence' }, el('summary', { text: '本句判断依据' }));
  const current = el('div', { class: 'sr-current' });
  const error = el('p', { class: 'sr-notice', role: 'status' });
  const ids = soundIds(source || row);
  current.append(el('strong', { text: row.text || '新增对白' }), el('span', {
    text: `原声 ${ids.map(voiceName).join(' / ') || '未识别'} → ${who(row)}${source && who(source) !== who(row) ? `　上游为${who(source)}` : ''}`
  }));
  if (source && (source.text !== row.text || source.start !== row.start || source.end !== row.end)) {
    current.append(el('details', { class: 'sr-evidence' }, el('summary', { text: '对照上游原文和时间' }),
      el('p', { text: `${timeRange(source)}　${source.text}` })));
  }
  const mediaPane = el('div', { class: 'sr-media-pane' });
  const controlsPane = el('div', { class: 'sr-controls-pane' });
  area.append(current, info, el('div', { class: 'sr-workbench' }, mediaPane, controlsPane));

  const player = video ? el('video', { src: video.url, preload: 'metadata', playsInline: true, 'aria-label': '原片对白' }) : null;
  const layer = el('div', { class: 'sr-boxes', 'data-review-edit': onEdit ? '' : undefined });
  const frameButtons = new Map();
  const seek = el('input', { type: 'range', 'aria-label': '浏览本句画面', step: 1 });
  function updateSeekRange() {
    seek.min = Math.floor(start * plan.fps + 1e-7);
    seek.max = Math.max(Number(seek.min), Math.ceil(end * plan.fps - 1e-7) - 1);
  }
  updateSeekRange();
  const atTime = el('output');
  const play = button('试听本句', togglePlayback, { class: 'button quiet sr-play' });
  let lastPainted = -1, pendingSeek = null, wantedPlay = false, videoCallback;
  function stop() {
    if (!player) return;
    wantedPlay = false;
    player.pause();
    if (videoCallback !== undefined && player.cancelVideoFrameCallback) player.cancelVideoFrameCallback(videoCallback);
    videoCallback = undefined;
  }
  function setTime(time, shouldPlay = false) {
    if (!player) return;
    stop();
    wantedPlay = shouldPlay;
    pendingSeek = time;
    if (player.readyState >= 1) seekReady();
  }
  function seekReady() {
    if (pendingSeek === null) return;
    const time = pendingSeek;
    pendingSeek = null;
    player.currentTime = time;
    if (wantedPlay) player.play().catch(err => {
      if (err.name !== 'AbortError') error.textContent = '无法播放原声，请重新点击试听。';
    });
  }
  function togglePlayback() {
    if (!player.paused) { stop(); return; }
    setTime(start, true);
  }
  function paint(time) {
    const frame = Math.min(plan.frames - 1, Math.max(0, Math.floor(time * plan.fps + 1e-6)));
    seek.value = frame;
    seek.setAttribute('aria-valuetext', formatTime(time));
    atTime.value = formatTime(time);
    if (lastPainted === frame) return;
    lastPainted = frame;
    for (const track of visible.tracks) {
      const index = firstIndex(track.frames, frame);
      const bbox = track.frames[index] === frame ? track.bboxes[index] : null;
      const face = frameButtons.get(track.id);
      if (!bbox) { if (face) face.hidden = true; continue; }
      const b = face || button(personName(track.person_id), () => {
        if (onEdit) { stop(); choosePerson(track.person_id, false); }
      }, { class: 'sr-face-box', 'aria-label': `选择画面中的${personName(track.person_id)}`, disabled: !onEdit,
        'data-review-edit': onEdit ? '' : undefined,
        'data-label': personName(track.person_id), 'data-person': track.person_id, 'data-track': track.id });
      if (!face) { frameButtons.set(track.id, b); layer.append(b); }
      b.hidden = false;
      b.setAttribute('aria-pressed', String(person === track.person_id));
      Object.assign(b.style, {
        left: `${100 * bbox[0] / plan.width}%`, top: `${100 * bbox[1] / plan.height}%`,
        width: `${100 * (bbox[2] - bbox[0]) / plan.width}%`, height: `${100 * (bbox[3] - bbox[1]) / plan.height}%`
      });
    }
  }
  function playbackFrame(_, metadata) {
    videoCallback = undefined;
    if (!player.isConnected) { stop(); return; }
    paint(metadata.mediaTime);
    if (metadata.mediaTime >= end - 1e-6) stop();
    else if (!player.paused) videoCallback = player.requestVideoFrameCallback(playbackFrame);
  }
  function drawAtRest() {
    if (!player.seeking && (player.paused || !player.requestVideoFrameCallback)) paint(player.currentTime);
  }
  if (player) {
    const stage = el('div', { class: 'sr-stage' }, player, layer);
    stage.style.setProperty('--sr-ratio', String(plan.width / plan.height));
    mediaPane.append(el('div', { class: 'sr-screen' }, stage), el('div', { class: 'sr-playbar' }, play, seek, atTime));
    player.addEventListener('loadedmetadata', seekReady);
    player.addEventListener('loadeddata', drawAtRest);
    player.addEventListener('seeked', drawAtRest);
    player.addEventListener('error', () => { error.textContent = '原片预览载入失败。'; });
    player.addEventListener('play', () => {
      play.textContent = '暂停';
      if (player.requestVideoFrameCallback && videoCallback === undefined) videoCallback = player.requestVideoFrameCallback(playbackFrame);
    });
    player.addEventListener('pause', () => { play.textContent = '试听本句'; });
    player.addEventListener('timeupdate', () => {
      if (!player.paused && player.currentTime >= end) stop();
      drawAtRest();
    });
    seek.addEventListener('input', () => setTime(Math.max(start, Number(seek.value) / plan.fps)));
  }
  function evidenceText(p) {
    if (!p.evidence.size) return '该人物没有发言评分';
    const positive = [...p.evidence.values()].filter(n => n > 0).length;
    return `${p.evidence.size} 帧有评分，其中 ${positive} 帧有发言迹象`;
  }
  function showEvidence() {
    const list = el('ul');
    for (const p of visible.people.values()) list.append(el('li', { text: `${personName(p.id)} · ${evidenceText(p)}` }));
    if (!list.childElementCount) list.append(el('li', { text: '这段时间没有检测到可见人物。' }));
    evidence.replaceChildren(el('summary', { text: '本句判断依据' }), list);
    const text = warning ? [warning] : [];
    const shots = (plan.shots || []).filter(s => s.end_frame > start * plan.fps && s.start_frame < end * plan.fps);
    if (shots.length > 1) text.push(`这句跨 ${shots.length} 个镜头。`);
    if (!person && !text.length && mode !== 'offscreen') text.push('尚未确定是哪位人物在说话。');
    info.textContent = text.map(sentence => sentence.endsWith('。') ? sentence : sentence + '。').join('');
  }
  let shownPeople = 6;
  let showWeak = false;
  function showFaces() {
    const ordered = [...visible.people.values()].sort((a, b) =>
      Number(b.id === person) - Number(a.id === person) || String(a.id).localeCompare(String(b.id), undefined, { numeric: true }));
    buttons.replaceChildren();
    const ordinary = ordered.filter(p => !p.weak || p.id === person);
    const weakCount = ordered.length - ordinary.length;
    const candidates = showWeak ? ordered : ordinary;
    for (const p of candidates.slice(0, shownPeople)) {
      const url = video && frameURL && p.frame !== null ? frameURL(video, p.frame / plan.fps) : null;
      const face = button('', () => {
        if (onEdit) choosePerson(p.id, true);
        else if (p.frame !== null) setTime(p.frame / plan.fps);
      }, { class: 'sr-person', 'aria-label': `${onEdit ? '选择' : '查看'}${personName(p.id)}`,
        'aria-pressed': String(person === p.id), 'data-person': p.id });
      face.append(faceThumbnail(url, p.bbox, plan.width, plan.height), el('span', { text: personName(p.id) }));
      if (p.weak) face.append(el('small', { text: '低质量检测' }));
      buttons.append(face);
    }
    if (candidates.length > shownPeople) buttons.append(button(`再看 ${Math.min(6, candidates.length - shownPeople)} 人`, () => { shownPeople += 6; showFaces(); }));
    if (weakCount) buttons.append(button(showWeak ? '收起低质量检测' : `查看低质量检测（${weakCount}）`, () => {
      showWeak = !showWeak; showFaces();
    }, { class: 'sr-weak-toggle', 'aria-expanded': String(showWeak) }));
    if (!ordered.length) buttons.append(el('span', { class: 'editor-note', text: '本句时间内没有人脸轨迹。' }));
    choices.replaceChildren();
    for (const [key, title] of Object.entries(modes)) choices.append(button(title, () => {
      mode = key; person = null; touchedBinding = true; reflectChoice();
    }, { class: 'sr-choice', 'aria-pressed': String(mode === key), 'data-mode': key }));
    showEvidence();
  }
  function choosePerson(id, jump) {
    if (isLocked()) return;
    person = id;
    mode = 'visible';
    touchedBinding = true;
    if (jump && visible.people.get(id)?.frame != null) setTime(visible.people.get(id).frame / plan.fps);
    reflectChoice();
  }
  function reflectChoice() {
    for (const b of [...layer.children, ...buttons.querySelectorAll('[data-person]')]) {
      b.setAttribute('aria-pressed', String(b.dataset.person === person));
    }
    for (const b of choices.children) b.setAttribute('aria-pressed', String(b.dataset.mode === mode));
    updateDraft();
  }
  const applyButton = button('应用到工作流', submit, { class: 'button primary', 'data-review-apply': '', disabled: true });
  const resetButton = button('取消修改', cancel, { class: 'button quiet', hidden: true });
  const status = el('small', { class: 'sr-change-state' });
  function patch() {
    const p = { id: row.id };
    if (dubbing.value !== initialChoice) p.requires_translation = dubbing.value === 'true';
    if (isNew) return { ...p, text: line.value.trim(), start: from.valueAsNumber, end: to.valueAsNumber,
      ...(voiceTouched ? {speaker_id: voice.value.trim() || null} : {}), person_id: person, binding_mode: mode };
    if (touchedBinding && (person !== (row.person_id || null) || mode !== initialMode || !row.binding_mode)) {
      p.person_id = person;
      p.binding_mode = mode;
    }
    if (voice.value.trim() !== originalVoice) p.speaker_id = voice.value.trim() || null;
    if (from.valueAsNumber !== row.start) p.start = from.valueAsNumber;
    if (to.valueAsNumber !== row.end) p.end = to.valueAsNumber;
    if (line.value.trim() !== row.text) p.text = line.value.trim();
    return p;
  }
  function updateDraft() {
    const changed = Object.keys(patch()).length > 1;
    pending(changed);
    applyButton.disabled = !changed || busy;
    resetButton.hidden = !changed;
    status.textContent = changed ? '尚未应用' : hasDraft ? '工作流已有人工修改' : '';
  }
  function updateTimes() {
    if (from.validity.valid && to.validity.valid && to.valueAsNumber > from.valueAsNumber) {
      start = from.valueAsNumber; end = to.valueAsNumber;
      visible = intervalPeople(plan, start, end);
      updateSeekRange();
      layer.replaceChildren(); frameButtons.clear(); lastPainted = -1;
      showFaces();
      setTime(Math.min(Math.max(player?.currentTime || start, start), Math.max(start, end - .5 / plan.fps)));
    }
    updateDraft();
  }
  async function submit() {
    if (busy || !onEdit || isLocked()) return;
    error.textContent = '';
    const first = from.valueAsNumber, last = to.valueAsNumber;
    const valid = [line, from, to, voice].every(input => input.checkValidity()) && line.value.trim() &&
      0 <= first && first < last && last <= plan.frames / plan.fps;
    if (!valid) { error.textContent = '请检查原文、声音编号和起止时间。'; timing.open = true; return; }
    if (person && (touchedBinding || isNew) && !visible.people.has(person)) {
      error.textContent = '当前时间段看不到所选人物。请选择可见人物、画外音或待确认。'; return;
    }
    busy = true; applyButton.disabled = true; pending(false);
    try { await apply(patch()); }
    catch (e) {
      busy = false; updateDraft(); error.textContent = e.message;
    }
  }
  for (const input of [line, from, to]) input.addEventListener('input', updateDraft);
  voice.addEventListener('input', () => { voiceTouched = true; updateDraft(); });
  dubbing.addEventListener('change', updateDraft);
  from.addEventListener('change', updateTimes);
  to.addEventListener('change', updateTimes);
  showFaces();
  if (onEdit) {
    form.append(el('legend', { text: '这句由谁说？' }), buttons, choices, timing,
      el('div', { class: 'sr-actions' }, applyButton, resetButton, status));
    controlsPane.append(form);
    if (allowAddRemove && !isNew) {
      const remove = button('删除本句', async () => {
        if (!form.disabled && !busy && rootClean()) {
          busy = true;
          try { await apply({ id: row.id, delete: true }); }
          catch (e) { busy = false; error.textContent = e.message; }
        }
      }, { class: 'button quiet danger-text', 'data-review-edit': '' });
      form.append(el('div', { class: 'sr-editor-actions' }, remove));
    }
  } else {
    controlsPane.append(el('p', { text: '本句出现的人物', class: 'sr-context' }), buttons);
  }
  area.append(evidence, error);
  const selectedFrame = visible.people.get(person)?.frame ?? [...visible.people.values()][0]?.frame;
  setTime(selectedFrame == null ? start : selectedFrame / plan.fps);
  updateDraft();
  return { element: area, stop };

  function rootClean() {
    if (Object.keys(patch()).length === 1) return true;
    error.textContent = '请先应用或取消本句修改，再删除。';
    return false;
  }
}
