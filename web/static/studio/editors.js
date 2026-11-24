import { el, uid, toast, formatTime } from './dom.js';
import { icon } from './icons.js';
import { faceThumbnail } from './output-layout.js';

const selectedFaceTracks = new Map();

function personLabel(id) {
  const match = /^person_(\d+)$/.exec(id);
  return match ? `人物 ${Number(match[1])}` : id || '未绑定人物';
}

function nextPersonId(tracks, edits) {
  let highest = 0;
  for (const item of [...tracks, ...edits]) {
    const match = /^person_(\d+)$/.exec(item.person_id);
    if (match) highest = Math.max(highest, Number(match[1]));
  }
  return `person_${String(highest + 1).padStart(4, '0')}`;
}

export function applyPatch(node, patch, onChange) {
  const edits = node.params.edits || [];
  const key = (p) => `${p.id}/${p.frame ?? 'all'}`;
  const index = edits.findIndex((p) => key(p) === key(patch));
  if (index < 0) edits.push(patch);
  else edits[index] = { ...edits[index], ...patch };
  node.params.edits = edits;
  onChange?.();
}

function faceTrackState(node, track, frame) {
  const edits = (node.params.edits || []).filter((patch) => patch.id === track.id);
  // Match execution order: frame corrections take precedence over whole-track edits.
  const personEdit = edits.findLast(patch => patch.frame !== undefined && patch.person_id !== undefined)
    || edits.findLast(patch => patch.person_id !== undefined);
  const index = track.frames?.indexOf(frame) ?? -1;
  const boxEdit = edits.findLast(patch => patch.bbox && patch.frame === frame)
    || edits.findLast(patch => patch.bbox && patch.frame === undefined);
  return {
    bbox: index >= 0 ? boxEdit?.bbox || track.bboxes?.[index] : null,
    personId: personEdit ? personEdit.person_id : track.person_id
  };
}

export function faceEditor(node, document, video, frameURL, onChange, selection = {}) {
  const root = el('section', { class: 'structured-editor' }),
    tracks = [...(document?.tracks || [])];
  const fps = Number(document?.fps || 25),
    width = Number(document?.width || 0),
    height = Number(document?.height || 0);
  const shotSelect = el('select', { 'aria-label': '新增轨迹的镜头' });
  const shotNumbers = new Map((document?.shots || []).map((s, i) => [s.id, i + 1]));
  for (const shot of document?.shots || []) {
    shotSelect.append(
      el('option', {
        value: shot.id,
        text: `镜头 ${shotNumbers.get(shot.id)} · ${formatTime(shot.start_frame / fps)}–${formatTime(shot.end_frame / fps)}`
      })
    );
  }
  const addTrack = () => {
    const shot = document.shots.find((item) => String(item.id) === shotSelect.value);
    if (!shot) return toast('当前时间没有可用镜头，请先运行人物绑定。', true);
    const id = `face_manual_${uid().slice(0, 6)}`;
    applyPatch(
      node,
      {
        id,
        start_frame: shot.start_frame,
        end_frame: shot.end_frame,
        shot_id: shot.id,
        person_id: nextPersonId(tracks, node.params.edits || []),
        bbox: [width * 0.3, height * 0.2, width * 0.7, height * 0.65].map(Math.round)
      },
      () => {
        selectedFaceTracks.set(node.id, id);
        onChange(true);
      }
    );
  };
  root.append(
    el(
      'div',
      { class: 'editor-header' },
      el('h3', { text: '人物与区域校正' }),
      document
        ? el(
            'div',
            { class: 'editor-toolbar' },
            el('button', {
              class: 'button quiet',
              text: '清除修改',
              on: {
                click: () => {
                  node.params.edits = [];
                  onChange(true);
                }
              }
            }),
            el(
              'button',
              { class: 'button quiet', text: '添加轨迹', on: { click: addTrack } },
              icon('plus')
            )
          )
        : null
    )
  );
  if (!document) {
    root.append(el('p', { class: 'editor-note', text: '先运行人物绑定节点，载入人脸轨迹和源视频。' }));
    return root;
  }
  root.append(el('label', { class: 'field' }, el('span', { text: '新增轨迹的镜头' }), shotSelect));
  const patches = node.params.edits || [];
  for (const patch of patches) {
    if (patch.start_frame !== undefined && !tracks.some((t) => t.id === patch.id)) {
      const frames = Array.from(
        { length: patch.end_frame - patch.start_frame },
        (_, i) => patch.start_frame + i
      );
      tracks.push({ ...patch, frames, bboxes: frames.map(() => patch.bbox) });
    }
  }
  const visibleTracks = tracks.filter((t) => !patches.some((p) => p.id === t.id && p.delete));
  if (!visibleTracks.length) {
    root.append(
      el('p', {
        class: 'editor-note',
        text: '当前没有人脸轨迹。点击「添加轨迹」在当前镜头中标记人物区域。'
      })
    );
    return root;
  }
  const at = Number.isFinite(selection.time) ? Math.round(selection.time * fps) : undefined;
  let track = visibleTracks.find(t => t.id === selection.trackId)
    || visibleTracks.find(t => selection.personId && t.person_id === selection.personId && t.frames.includes(at))
    || visibleTracks.find(t => t.id === selectedFaceTracks.get(node.id)) || visibleTracks[0];
  let frame = at === undefined ? track.frames[0] : track.frames.reduce((best, f) => Math.abs(f-at) < Math.abs(best-at) ? f : best);
  let box = null;
  let pending = null;
  const select = el('select', { 'aria-label': '人脸轨迹' });
  const trackLabel = (t, i) => {
    const person = personLabel(faceTrackState(node, t, t.frames[0]).personId);
    const shot = shotNumbers.get(t.shot_id);
    const span = `${(t.frames[0] / fps).toFixed(2)}–${formatTime((t.frames.at(-1) + 1) / fps)}`;
    return [person, shot ? `镜头 ${shot}` : '', span, `轨迹 ${i + 1}`].filter(Boolean).join(' · ');
  };
  visibleTracks.forEach((t, i) =>
    select.append(
      el('option', {
        value: t.id,
        text: trackLabel(t, i),
        selected: t.id === track.id
      })
    ));
  const person = el('input', { type: 'text', 'aria-label': '人物编号' });
  const people = el('div', { class: 'sr-people track-people', role: 'group', 'aria-label': '为本条轨迹选择人物' });
  const selectedPerson = el('output', { 'aria-live': 'polite' });
  const viewer = el('div', { class: 'face-viewer' }),
    image = el('img', { alt: '当前视频帧' }),
    canvas = el('canvas');
  viewer.append(image, canvas);
  const slider = el('input', {
      type: 'range',
      step: 1,
      min: track.frames[0],
      max: track.frames.at(-1),
      value: frame,
      'aria-label': '选择视频帧'
    }),
    time = el('output');
  const frameInput = el('input', {
    type: 'number',
    step: 1,
    min: 0,
    value: frame,
    'aria-label': '帧编号'
  });
  const boxes = ['左 x', '上 y', '右 x', '下 y'].map((label) =>
    el('input', { type: 'number', step: 1, min: 0, placeholder: label, 'aria-label': label })
  );
  root.append(
    el('label', { class: 'field' }, el('span', { text: '选择人脸轨迹' }), select),
    viewer,
    el('div', { class: 'face-frame-controls' }, slider, time),
    el('section', { class: 'track-assignment' },
      el('div', { class: 'editor-header' }, el('h3', { text: '这条轨迹属于谁？' }), selectedPerson),
      people,
      el('button', { type: 'button', class: 'button quiet', text: '新建人物并绑定',
        on: {click: () => assignPerson(nextPersonId(tracks, node.params.edits || []))} }),
      el('details', { class: 'sr-advanced' }, el('summary', { text: '手动输入人物编号' }),
        el('label', {class: 'field'}, el('span', {text: '人物编号'}), person))),
    el('label', { class: 'field' }, el('span', { text: '帧编号' }), frameInput),
    el('div', { class: 'face-box-inputs' }, boxes)
  );
  function assignPerson(value) {
    if (!/^[A-Za-z0-9_-]+$/.test(value)) {
      person.setCustomValidity('人物编号需要字母、数字、下划线或连字符。');
      person.reportValidity();
      return;
    }
    person.setCustomValidity('');
    // A whole-track reassignment supersedes person overrides on individual frames.
    node.params.edits = (node.params.edits || []).flatMap(patch => {
      if (patch.id !== track.id || patch.frame === undefined || !('person_id' in patch)) return [patch];
      const { person_id, ...rest } = patch;
      return Object.keys(rest).some(key => !['id', 'frame'].includes(key)) ? [rest] : [];
    });
    applyPatch(node, { id: track.id, person_id: value }, () => onChange());
    select.selectedOptions[0].textContent = trackLabel(track, select.selectedIndex);
    renderPeople();
    updateSelection(value);
    draw();
  }
  person.addEventListener('change', () => assignPerson(person.value.trim()));
  function renderPeople() {
    const representatives = new Map();
    for (const t of visibleTracks) {
      const middle = Math.floor(t.frames.length / 2);
      const at = t.bboxes[middle] ? middle : t.bboxes.findIndex(Boolean);
      if (at < 0) continue;
      const frame = t.frames[at];
      const { personId: id, bbox } = faceTrackState(node, t, frame);
      if (!id || !bbox) continue;
      const area = (bbox[2] - bbox[0]) * (bbox[3] - bbox[1]);
      if (area <= 0) continue;
      const weak = !t.manual && t.identity_quality?.match_eligible === false;
      const prev = representatives.get(id);
      if (!prev || (prev.weak && !weak) || (prev.weak === weak && area > prev.area)) {
        representatives.set(id, { id, frame, bbox, area, weak });
      }
    }
    people.replaceChildren();
    for (const item of representatives.values()) {
      const name = personLabel(item.id);
      const url = video ? frameURL(video, item.frame / fps) : null;
      people.append(el('button', { class: 'sr-person', type: 'button', 'data-person': item.id,
        'aria-label': `绑定到${name}`, on: { click: () => {
          assignPerson(item.id);
          Array.from(people.children).find(button => button.dataset.person === item.id)?.focus();
        } } },
        faceThumbnail(url, item.bbox, width, height), el('span', { text: name }),
        item.weak ? el('small', {text: '低质量检测'}) : null));
    }
  }
  function updateSelection(id) {
    person.value = id || '';
    selectedPerson.textContent = `当前 · ${personLabel(id)}`;
    for (const button of people.children) button.setAttribute('aria-pressed', String(button.dataset.person === id));
  }
  const update = () => {
    const state = faceTrackState(node, track, frame);
    box = state.bbox;
    updateSelection(state.personId);
    slider.min = frameInput.min = String(track.frames[0]);
    slider.max = frameInput.max = String(track.frames.at(-1));
    slider.value = frameInput.value = String(frame);
    time.textContent = formatTime(frame / fps);
    for (let i = 0; i < 4; i++) boxes[i].value = box ? Math.round(box[i]) : '';
    const nextFrame = video && frameURL(video, frame / fps);
    if (nextFrame && image.getAttribute('src') !== nextFrame) {
      viewer.classList.remove('ready');
      canvas.style.pointerEvents = 'none';
      image.src = nextFrame;
    }
    draw();
  };
  const draw = () => {
    const rect = image.getBoundingClientRect();
    canvas.width = Math.max(1, rect.width * devicePixelRatio);
    canvas.height = Math.max(1, rect.height * devicePixelRatio);
    const ctx = canvas.getContext('2d');
    ctx.scale(devicePixelRatio, devicePixelRatio);
    const actualW = width || image.naturalWidth,
      actualH = height || image.naturalHeight;
    if (!actualW || !actualH) return;
    for (const t of visibleTracks) {
      const state = faceTrackState(node, t, frame);
      const b = t.id === track.id ? pending || box : state.bbox;
      if (!b) continue;
      const x = (b[0] / actualW) * rect.width,
        y = (b[1] / actualH) * rect.height,
        w = ((b[2] - b[0]) / actualW) * rect.width,
        h = ((b[3] - b[1]) / actualH) * rect.height;
      ctx.strokeStyle = t.id === track.id ? '#b4e47a' : '#c1d2e688';
      ctx.lineWidth = t.id === track.id ? 2 : 1;
      ctx.strokeRect(x, y, w, h);
      ctx.fillStyle = t.id === track.id ? '#b4e47a' : '#c1d2e6';
      ctx.font = '11px system-ui';
      ctx.fillText(personLabel(state.personId), x + 3, Math.max(13, y - 5));
    }
  };
  image.addEventListener('load', () => {
    viewer.querySelector('.frame-error')?.remove();
    viewer.classList.add('ready');
    canvas.style.pointerEvents = '';
    draw();
  });
  image.addEventListener('error', () => {
    if (!viewer.querySelector('.frame-error'))
      viewer.append(el('span', { class: 'frame-error', text: '当前帧载入失败，请检查上游视频输出。' }));
  });
  new ResizeObserver(draw).observe(viewer);
  const choose = () => {
    const requested = Number(frameInput.value);
    frame = track.frames.reduce((nearest, item) =>
      Math.abs(item - requested) < Math.abs(nearest - requested) ? item : nearest
    );
    viewer.querySelector('.frame-error')?.remove();
    update();
  };
  frameInput.addEventListener('change', choose);
  slider.addEventListener('change', () => {
    frameInput.value = slider.value;
    choose();
  });
  slider.addEventListener('input', () => {
    time.textContent = formatTime(Number(slider.value) / fps);
  });
  select.addEventListener('change', () => {
    track = tracks.find((t) => t.id === select.value);
    selectedFaceTracks.set(node.id, track.id);
    frame = track.frames?.[0] ?? track.start_frame ?? frame;
    update();
  });
  const saveBox = () => {
    if (box) box = box.map(Math.round);
    if (!box || !box.every(Number.isFinite) || box[0] < 0 || box[1] < 0 ||
        box[2] > width || box[3] > height || box[2] <= box[0] || box[3] <= box[1]) {
      boxes[0].setCustomValidity('请把区域框在画面内，右下角须在左上角的右侧和下方。');
      boxes[0].reportValidity();
      return;
    }
    boxes[0].setCustomValidity('');
    applyPatch(node, { id: track.id, frame, bbox: box }, () => onChange());
    renderPeople();
    updateSelection(faceTrackState(node, track, frame).personId);
    for (let i = 0; i < 4; i++) boxes[i].value = Math.round(box[i]);
    draw();
  };
  boxes.forEach((input) =>
    input.addEventListener('change', () => {
      box = boxes.map((b) => b.valueAsNumber);
      saveBox();
    })
  );
  const point = (event) => {
    const r = canvas.getBoundingClientRect();
    return [
      Math.max(
        0,
        Math.min(
          width || image.naturalWidth,
          ((event.clientX - r.left) / r.width) * (width || image.naturalWidth)
        )
      ),
      Math.max(
        0,
        Math.min(
          height || image.naturalHeight,
          ((event.clientY - r.top) / r.height) * (height || image.naturalHeight)
        )
      )
    ];
  };
  canvas.addEventListener('pointerdown', (event) => {
    if (!image.naturalWidth) return;
    event.preventDefault();
    const start = point(event),
      original = box?.slice();
    const move = box && start[0] > box[0] && start[0] < box[2] && start[1] > box[1] && start[1] < box[3];
    canvas.setPointerCapture(event.pointerId);
    const onMove = (e) => {
      const p = point(e);
      pending = move
        ? [
            original[0] + p[0] - start[0],
            original[1] + p[1] - start[1],
            original[2] + p[0] - start[0],
            original[3] + p[1] - start[1]
          ]
        : [
            Math.min(start[0], p[0]),
            Math.min(start[1], p[1]),
            Math.max(start[0], p[0]),
            Math.max(start[1], p[1])
          ];
      draw();
    };
    const end = (event) => {
      if (pending && event.type === 'pointerup') {
        box = pending.map((v, i) => Math.max(0, Math.min(i % 2 ? height : width, v)));
        saveBox();
      }
      pending = null;
      draw();
      canvas.removeEventListener('pointermove', onMove);
      canvas.removeEventListener('pointerup', end);
      canvas.removeEventListener('pointercancel', end);
    };
    canvas.addEventListener('pointermove', onMove);
    canvas.addEventListener('pointerup', end);
    canvas.addEventListener('pointercancel', end);
  });
  const all = el('button', {
    class: 'button quiet',
    type: 'button',
    text: '应用区域到整个轨迹',
    on: {
      click: () => {
        if (!box || !boxes.every(input => input.checkValidity())) return;
        // The chosen region replaces previous frame overrides throughout this track.
        node.params.edits = node.params.edits.flatMap(patch => {
          if (patch.id !== track.id || patch.frame === undefined || !patch.bbox) return [patch];
          const { bbox, ...rest } = patch;
          return Object.keys(rest).some(key => !['id', 'frame'].includes(key)) ? [rest] : [];
        });
        applyPatch(node, { id: track.id, bbox: box.map(Math.round) }, () => onChange());
        renderPeople();
        updateSelection(faceTrackState(node, track, frame).personId);
        draw();
        toast('区域已应用到整个轨迹，请检查不同帧的位置。');
      }
    }
  });
  const del = el('button', {
    class: 'button quiet danger-text',
    type: 'button',
    text: '移除轨迹',
    on: {
      click: () => {
        node.params.edits = node.params.edits.filter(p => p.id !== track.id);
        if ((document.tracks || []).some(t => t.id === track.id)) {
          applyPatch(node, { id: track.id, delete: true }, () => onChange(true));
        } else {
          onChange(true);
        }
      }
    }
  });
  root.append(
    el('p', {
      class: 'editor-note',
      text: '拖动画面绘制区域，拖动已有框可移动。每次区域修改记录到当前帧；人物编号作用于整条轨迹。'
    }),
    el('div', { class: 'editor-actions' }, all, del)
  );
  if (!video)
    root.append(
      el('p', { class: 'editor-note', text: '当前结果没有可预览的视频，仍可手动编辑区域坐标。' })
    );
  renderPeople();
  update();
  return root;
}
