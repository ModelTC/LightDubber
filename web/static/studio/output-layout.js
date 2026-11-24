import { el, toast } from './dom.js';
import { icon } from './icons.js';

export function clock(seconds) {
  if (seconds == null || !Number.isFinite(Number(seconds))) return '时间未知';
  const ticks = Math.round(Number(seconds) * 100);
  return `${Math.floor(ticks / 6000)}:${String(Math.floor(ticks / 100) % 60).padStart(2, '0')}.${String(ticks % 100).padStart(2, '0')}`;
}

export const timeRange = (start, end) => `${clock(start)} – ${clock(end)}`;
export const duration = (n) =>
  n == null || !Number.isFinite(Number(n)) ? null : `${Number(n).toFixed(2)} 秒`;
export const person = (id) => (!id ? '' : String(id).replace(/^person_0*(\d+)$/, '人物 $1'));
export const shot = (id) => (!id ? '' : String(id).replace(/^shot_0*(\d+)$/, '镜头 $1'));
export const voice = (id) =>
  !id
    ? ''
    : String(id).startsWith('visual__')
      ? person(id.slice(8)) + ' 的声音'
      : String(id).replace(/^speaker_(\d+)$/, '声音 $1（speaker_$1）');
export const note = (text) => el('p', { class: 'result-note', text });
export const heading = (text) => el('h4', { class: 'result-subtitle', text });
export function panel(title, ...children) {
  const section = el(
    'section',
    { class: 'result-view node-output-view' },
    el('h3', { class: 'result-title', text: title }),
    ...children
  );
  section.addEventListener(
    'play',
    (event) => {
      for (const other of section.querySelectorAll('video, audio'))
        if (other !== event.target && !other.paused) other.pause();
    },
    true
  );
  return section;
}

export function facts(items) {
  const values = items.filter(([, value]) => value != null && value !== '');
  if (!values.length) return null;
  return el(
    'dl',
    { class: 'result-facts' },
    ...values.map(([name, value]) =>
      el('div', {}, el('dt', { text: name }), el('dd', { text: String(value) }))
    )
  );
}

export function action(ctx, kind, label, selection = {}) {
  if (!ctx.onEdit || (ctx.canEdit && !ctx.canEdit(kind))) return null;
  return el(
    'button',
    {
      type: 'button',
      class: 'button quiet result-edit',
      'data-edit-result': kind,
      on: { click: () => ctx.onEdit(kind, selection) }
    },
    icon('edit'),
    label
  );
}

export function media(artifact, label, tag = artifact?.kind) {
  if (!artifact?.url) return null;
  return el(tag, {
    src: artifact.url,
    class: 'result-media',
    controls: true,
    playsInline: true,
    preload: tag === 'video' ? 'metadata' : 'none',
    'aria-label': label
  });
}

export function segmentPlayer(artifact, label, start, end) {
  const player = media(artifact, label);
  if (!player) return null;
  if (!(Number.isFinite(start) && end > start)) return player;
  let stopAt, timer;
  const stopOnTime = () => {
    clearTimeout(timer);
    if (stopAt == null || player.paused) return;
    const remaining = stopAt - player.currentTime;
    if (remaining > 0.01)
      timer = setTimeout(stopOnTime, Math.max(20, (remaining * 1000) / player.playbackRate));
    else {
      stopAt = null;
      player.pause();
    }
  };
  for (const event of ['playing', 'seeked', 'ratechange', 'timeupdate'])
    player.addEventListener(event, stopOnTime);
  player.addEventListener('pause', () => clearTimeout(timer));
  const button = el(
    'button',
    {
      class: 'button quiet',
      type: 'button',
      on: {
        click: () => {
          stopAt = end;
          player.currentTime = start;
          player.play().catch((error) => toast(error.message, true));
        }
      }
    },
    icon('play'),
    label
  );
  return el('div', { class: 'result-player' }, player, button);
}

export function faceThumbnail(url, bbox, width, height, alt = '') {
  const thumb = el('span', { class: 'speaker-thumb' });
  if (!url || !bbox) return thumb;
  const side = Math.min(width, height, Math.max(bbox[2] - bbox[0], bbox[3] - bbox[1]) * 1.25);
  if (!(side > 0)) return thumb;
  const x = Math.min(width - side, Math.max(0, (bbox[0] + bbox[2] - side) / 2));
  const y = Math.min(height - side, Math.max(0, (bbox[1] + bbox[3] - side) / 2));
  const image = el('img', { src: url, alt, loading: 'lazy', decoding: 'async' });
  Object.assign(image.style, {
    width: `${100 * width / side}%`, height: `${100 * height / side}%`,
    left: `${-100 * x / side}%`, top: `${-100 * y / side}%`
  });
  thumb.append(image);
  return thumb;
}

export function frameWithBox(url, width, height, box, label) {
  if (!url || !width || !height) return null;
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
  svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', label);
  const image = document.createElementNS(ns, 'image');
  const status = el('span', { class: 'result-frame-message', text: '正在载入画面…' });
  const figure = el('figure', { class: 'result-frame' }, svg, status, el('figcaption', { text: label }));
  figure.dataset.frameReady = 'loading';
  image.addEventListener('load', () => {
    figure.dataset.frameReady = 'ready';
    status.remove();
  });
  image.addEventListener('error', () => {
    figure.dataset.frameReady = 'error';
    status.textContent = '这帧画面暂时无法载入。';
  });
  image.setAttribute('width', width);
  image.setAttribute('height', height);
  svg.append(image);
  if (box?.length === 4) {
    const [x1, y1, x2, y2] = box;
    const rect = document.createElementNS(ns, 'rect');
    for (const [key, value] of Object.entries({
      x: x1,
      y: y1,
      width: x2 - x1,
      height: y2 - y1,
      fill: 'none',
      stroke: '#a9fd86',
      'stroke-width': 2,
      'vector-effect': 'non-scaling-stroke'
    })) {
      rect.setAttribute(key, value);
    }
    svg.append(rect);
  }
  image.setAttribute('href', url);
  return figure;
}

// One page of choices and one active detail keep long videos light, especially on phones.
export function reviewList(rows, { label, empty, title, meta, find, detail, thumbnail }) {
  if (!rows.length) return note(empty);
  const pageSize = 8;
  let index = 0,
    selected = rows[0],
    matched = rows;
  const search = el('input', {
    type: 'search',
    class: 'result-search',
    placeholder: `搜索${label}`,
    'aria-label': `搜索${label}`
  });
  const choices = el('div', { class: 'result-choices', 'aria-label': label });
  const detailPanel = el('div', { class: 'result-selected' });
  const page = el('span');
  const prev = el('button', { type: 'button', text: '上一页', on: { click: () => changePage(-1) } });
  const next = el('button', { type: 'button', text: '下一页', on: { click: () => changePage(1) } });
  const pager = el('nav', { class: 'result-pager', 'aria-label': `${label}分页` }, prev, page, next);
  function renderDetail() {
    detailPanel.querySelectorAll('video,audio').forEach((p) => p.pause());
    detailPanel.replaceChildren();
    if (selected) detailPanel.append(detail(selected));
    detailPanel.hidden = !selected;
  }
  function renderChoices() {
    const pages = Math.ceil(matched.length / pageSize);
    choices.replaceChildren();
    for (const row of matched.slice(index * pageSize, (index + 1) * pageSize)) {
      const button = el(
        'button',
        { type: 'button', class: 'result-choice', 'aria-pressed': String(selected === row) },
        thumbnail?.(row),
        el(
          'span',
          { class: 'result-choice-copy' },
          el('strong', { text: title(row) }),
          el('small', { text: meta(row) })
        )
      );
      button.addEventListener('click', () => {
        if (selected === row) return;
        selected = row;
        for (const item of choices.children) item.setAttribute('aria-pressed', String(item === button));
        renderDetail();
      });
      choices.append(button);
    }
    if (!matched.length) choices.append(note('没有找到匹配的条目。'));
    pager.hidden = pages <= 1;
    page.textContent = `${index + 1} / ${pages}`;
    prev.disabled = index <= 0;
    next.disabled = index >= pages - 1;
  }
  function changePage(offset) {
    index += offset;
    selected = matched[index * pageSize];
    renderChoices();
    renderDetail();
  }
  search.addEventListener('input', () => {
    const term = search.value.trim().toLocaleLowerCase();
    index = 0;
    matched = rows.filter((row) => String(find(row)).toLocaleLowerCase().includes(term));
    selected = matched[0];
    renderChoices();
    renderDetail();
  });
  renderChoices();
  renderDetail();
  return el('div', { class: 'result-review-list' }, search, choices, pager, detailPanel);
}
