import { api, readScript, request, workSource, saveText, exportScript, running } from './projects.js';
import { submitCloud, service } from './service.js';
import { $, $$, esc, ic, player, notice, failure, pop, closePop, time, labelTime } from './ui.js';

export async function editor({ main, actions, p, run, label, active, reload }) {
  const cloud = p.cloud && p.job.dub !== 'local';
  const seed = cloud && p.job.dub === 'seed';
  const canRender = !cloud || seed || p.job.review;
  const endpoint = '/api/cloud/projects/' + p.id + '/script';
  let w = p.w;
  if (p.cloud && !cloud) {
    w = await api.get(p.job.workflow_id);
    run = await api.runState(w.id, w.latest_run.id);
  }
  const script = cloud ? await request(endpoint) : await readScript(w, run);
  if (cloud) {
    script.mix = p.job.files['mixed.wav'];
    script.duration = p.job.duration;
  }
  if (!active()) return;
  const { lines } = script;
  const hasSourceText = lines.some((l) => l.text);
  lines.forEach((l, i) => Object.assign(l, { value: l.target, index: i }));
  const source = p.job?.files.source || workSource(w);
  const final = p.cloud ? p.job.files[p.job.result_video_file] : run.nodes.compose?.outputs?.video?.url;
  let initial = p?.job?.files[p.job.result_video_file];
  if (!final && !p.cloud) {
    const previous = await api.versions(w.id);
    if (!active()) return;
    initial = previous[0]?.url || initial;
  }
  const from = p.from === 'auto' ? label(script.language || 'auto') : label(p.from),
    to = label(p.to);
  const dirty = () => lines.some((l) => l.value.trim() !== l.target);
  const queue = [];
  const needsVoice = (l) => l.value.trim() && l.value.trim() !== l.voiced;
  const pending = () => lines.filter((l) => needsVoice(l) && !l.phase && !l.queued);
  let selected = 0,
    duration = script.duration || lines.at(-1).end,
    busy = '',
    timer,
    sound,
    mode = 'original';
  const tabs = [
    ['original', '原片', source],
    ['mix', '配音预览', script.mix],
    ['final', final ? '成片' : '上次成片', final || initial]
  ].filter((t) => t[2]);
  const stopClip = () => {
    sound?.pause();
    sound = null;
    $$('.listening').forEach((el) => el.classList.remove('listening'));
  };
  const row = (i) => $('#line' + i);
  main.className = 'desk';
  actions.innerHTML = `<span id="saveNote"></span>
    ${cloud && !seed ? '' : `<button class="quiet" id="save">${ic('save')}保存</button>`}
    <div class="anchor"><button class="secondary" aria-expanded="false" id="subtitles">${ic('download')}下载${ic('down')}</button></div>
    <button class="primary" id="generate" ${canRender ? '' : 'hidden'}>${p.job?.output_type === 'audio' ? '重新配音' : initial || final ? '生成新版' : '生成成片'}${ic('arrow')}</button>`;
  main.innerHTML = `<section class="script-pane" aria-label="校对台词">
    <div class="script-title"><h1>校对译文</h1><span>${lines.length} 句</span>
      ${cloud ? '' : '<button id="dubAll" class="text" hidden></button>'}
      <div class="searchbox">${ic('search')}<input type="search" id="filter" placeholder="搜索台词" aria-label="搜索台词"></div>
    </div>
    <div class="columns"><b>${esc(from)} <span>${hasSourceText ? '原文' : '原声'}</span></b>${ic('arrow')}<b>${esc(to)} <span>译文</span>${ic('edit')}</b></div>
    <div class="lines">${lines
      .map(
        (l, i) => `<section class="line" id="line${i}" data-index="${i}">
      <div class="line-info">
        <button class="stamp" aria-label="定位第 ${i + 1} 句"><span>${String(i + 1).padStart(2, '0')}</span>${labelTime(l.start)} – ${labelTime(l.end)}</button>
        <em role="status"></em>
        <button class="reset-link" hidden>撤销修改</button>
      </div>
      <div class="line-text">
        <div><button class="listen src" title="试听原声" aria-label="试听第 ${i + 1} 句原声">${ic('play')}</button>
          <span class="source-text">${esc(l.text || '试听原声')}</span></div>
        <div><button class="listen dub" title="试听配音" aria-label="试听第 ${i + 1} 句配音">${ic('play')}</button>
          <textarea rows="1" aria-label="第 ${i + 1} 句译文" spellcheck="false" dir="auto" maxlength="4096">${esc(l.value)}</textarea></div>
      </div>
      ${cloud ? '' : `<div class="line-tools"><button class="again" aria-label="第 ${i + 1} 句重新配音">${ic('reset')}<span>重新配音</span></button></div>`}
    </section>`
      )
      .join('')}<p id="emptyFilter" hidden>没有找到相关台词</p></div>
  </section>
  <section class="preview-pane" aria-label="视频和时间轴">
    <div class="tabs"></div>
    <div id="video"></div>
    <div class="timeline">
      <div class="timeline-top"><b>对白</b><span id="counter"></span>
        <button class="ico prev" aria-label="上一句" title="上一句">${ic('chevron')}</button>
        <button class="ico next" aria-label="下一句" title="下一句">${ic('chevron')}</button></div>
      <div class="trackwrap"><div class="ruler"></div><div class="track"></div><i class="cursor"></i></div>
    </div>
    <div class="note" role="status"></div>
  </section>`;
  const field = (i) => $('textarea', row(i));
  function message() {
    if (cloud && !seed) return '此模型只返回译文。可修改并导出字幕，当前配音不会改变。';
    if (seed)
      return lines.some((l) => l.value.trim() !== l.voiced)
        ? '生成新版会用 Seed Audio 重新翻配整段视频，提交前会重新询价。'
        : p.job.review
          ? '确认后将复用这次配音，只同步口型。'
          : '修改译文后，可用 Seed Audio 重新翻配整段视频。';
    if (lines.some(needsVoice)) {
      if (mode !== 'original') return '当前播放的是上一次的版本。';
      if (!busy && matchMedia('(max-width:890px)').matches) return '生成时会自动更新改过的配音。';
    }
    return mode === 'mix'
      ? '先听配音，画面沿用原片。'
      : mode === 'final' && initial && !final
        ? '当前播放的是上次生成的成片。'
        : '';
  }
  function hint() {
    const changed = dirty();
    if ($('#save')) $('#save').disabled = !changed || !!busy;
    $('#generate').disabled = !!busy || (seed && !p.job.review && !lines.some(needsVoice));
    let note = changed ? (cloud && !seed ? '仅本页修改' : '有修改未保存') : '';
    if (!cloud) {
      const count = pending().length;
      const button = $('#dubAll');
      const working = lines.filter((l) => l.phase || l.queued).length;
      button.hidden = !count && !working;
      button.disabled = !count || (!!busy && busy !== 'mix');
      button.setAttribute('aria-busy', !count && working > 0);
      button.textContent = count ? `更新配音 (${count})` : `配音中 (${working})`;
      if (count) note = [note, `生成时自动更新 ${count} 句配音`].filter(Boolean).join(' · ');
    }
    $('#saveNote').textContent = busy === 'save' ? '正在保存译文…' : note;
    $('.note').textContent = message();
  }
  function update(i, resize = false) {
    const l = lines[i],
      input = field(i),
      el = row(i),
      changed = l.value.trim() !== l.target;
    const fresh = l.value.trim() === l.voiced;
    if (resize && !el.hidden) {
      input.style.height = 'auto';
      input.style.height = input.scrollHeight + 2 + 'px';
    }
    const locked = (!!busy && busy !== 'mix') || !!l.phase;
    input.readOnly = locked;
    $('.reset-link', el).hidden = !changed || locked;
    const kept = l.preserved && fresh;
    $('.dub', el).disabled = !(kept || l.audio || (cloud && script.mix)) || !fresh || !!l.phase;
    $('.dub', el).title = kept ? '试听原声' : '试听配音';
    const state = $('em', el);
    state.classList.toggle('kept', kept);
    state.classList.toggle('working', !!(l.phase || l.queued));
    state.classList.toggle('failed', !!l.failed);
    if (l.phase) state.textContent = l.phase;
    else if (l.queued) state.textContent = '排队中';
    else if (l.failed) state.textContent = '配音失败';
    else if (kept) state.textContent = '保留原声';
    else if (!l.value.trim()) state.textContent = '待填写';
    else if (cloud && changed) state.textContent = seed ? '未保存' : '已修改';
    else state.textContent = fresh ? '' : '待配音';
    if (!cloud) {
      const button = $('.again', el);
      $('.line-tools', el).hidden = kept;
      button.disabled = !l.value.trim() || locked || !!l.queued;
      button.setAttribute('aria-busy', !!l.phase);
      const label = l.phase || (l.queued ? '排队中' : l.failed ? '重试' : fresh ? '重新配音' : '为这句配音');
      $('span', button).textContent = label;
      button.setAttribute('aria-label', label === '为这句配音' ? `为第 ${i + 1} 句配音` : `第 ${i + 1} 句${label}`);
    }
  }
  function select(i, seek = false, scroll = false) {
    if (i < 0 || i >= lines.length) return;
    row(selected)?.classList.remove('selected');
    $('.block.on')?.classList.remove('on');
    const el = row(i);
    selected = i;
    el.classList.add('selected');
    $('#block' + i)?.classList.add('on');
    $('#counter').textContent = i + 1 + ' / ' + lines.length;
    $('.prev').disabled = i === 0;
    $('.next').disabled = i === lines.length - 1;
    if (seek) {
      stopClip();
      view.pause();
      view.seek(mode === 'original' ? lines[i].start : (lines[i].dubStart ?? lines[i].start));
    }
    if (scroll && !el.hidden) {
      const scroller = $('.lines');
      const bounds = scroller.getBoundingClientRect(),
        rect = el.getBoundingClientRect();
      if (matchMedia('(max-width:890px)').matches) {
        const top = $('.preview-pane').getBoundingClientRect().bottom;
        if (rect.top < top || rect.bottom > innerHeight) window.scrollBy(0, rect.top - top - 16);
      } else if (rect.top < bounds.top || rect.bottom > bounds.bottom) scroller.scrollTop += rect.top - bounds.top - 20;
    }
  }
  function timeline(d) {
    if (!active()) return;
    duration = d || duration;
    const pct = (t) => Math.max(0, Math.min(100, (100 * t) / duration));
    const spacing = Math.max(1, Math.ceil(duration / 30) * 5);
    let ticks = '';
    for (let t = 0; t < duration - 0.08 * duration; t += spacing)
      ticks += `<span style="left:${pct(t)}%">${time(t)}</span>`;
    $('.ruler').innerHTML = ticks + `<span style="right:0">${time(duration)}</span>`;
    $('.track').innerHTML = lines
      .map(
        (l, i) => `<button id="block${i}" data-at="${i}" class="block ${i === selected ? 'on' : ''}"
      style="left:${pct(l.start)}%;width:${pct(l.end - l.start)}%" title="${esc(l.text)}" aria-label="第 ${i + 1} 句，${esc(l.text)}">${i + 1}</button>`
      )
      .join('');
  }
  function onTime(t) {
    if (!active()) return;
    $('.cursor').style.left = Math.min(100, (t / duration) * 100) + '%';
    if (!view.v.paused) {
      const i = lines.findIndex((l) =>
        mode === 'original' ? l.start <= t && l.end > t : (l.dubStart ?? l.start) <= t && (l.dubEnd ?? l.end) > t
      );
      if (i !== -1 && i !== selected && !document.activeElement.matches('textarea')) select(i, false, true);
    }
  }
  const view = player($('#video'), { src: source, length: duration, onTime, onMeta: timeline });
  function choose(key, t = view.v.currentTime, play = false) {
    const tab = tabs.find((x) => x[0] === key);
    if (!tab) return;
    stopClip();
    mode = key;
    $$('.tabs button').forEach((b) => b.classList.toggle('on', b.dataset.tab === mode));
    view.source(key === 'final' ? tab[2] : source, key === 'mix' ? tab[2] : '', t, play);
    hint();
  }
  function showTabs() {
    $('.tabs').innerHTML = tabs
      .map(([k, n]) => `<button data-tab="${k}" class="${k === mode ? 'on' : ''}">${n}</button>`)
      .join('');
    $$('.tabs button').forEach((b) => (b.onclick = () => choose(b.dataset.tab, view.v.currentTime, !view.paused)));
  }
  showTabs();
  $('.track').onclick = (e) => {
    const b = e.target.closest('.block');
    if (b) select(+b.dataset.at, true, true);
    else view.seek((duration * e.offsetX) / e.currentTarget.clientWidth);
  };
  $('.prev').onclick = () => select(selected - 1, true, true);
  $('.next').onclick = () => select(selected + 1, true, true);
  view.v.addEventListener('play', () => {
    if (sound) stopClip();
  });
  view.v.addEventListener('pause', () => {
    if (view.paused && !sound) stopClip();
  });
  async function listen(i, sourceVoice) {
    const l = lines[i],
      btn = $(sourceVoice ? '.src' : '.dub', row(i));
    if (btn.classList.contains('listening')) {
      stopClip();
      view.pause();
      return;
    }
    select(i, true, true);
    if (sourceVoice || l.preserved) {
      choose('original', l.start);
      btn.classList.add('listening');
      await view.play(l.end);
    } else if (cloud) {
      choose('mix', l.dubStart);
      btn.classList.add('listening');
      await view.play(l.dubEnd);
    } else if (l.audio) {
      sound = new Audio(l.audio);
      sound.onended = stopClip;
      sound.onerror = () => {
        stopClip();
        notice('这句配音暂时无法播放。', true);
      };
      btn.classList.add('listening');
      await sound.play().catch(failure);
    }
  }
  lines.forEach((line, i) => {
    const box = row(i),
      input = field(i);
    box.onclick = (e) => {
      if (!e.target.closest('textarea,button')) select(i, true);
    };
    $('.stamp', box).onclick = () => select(i, true);
    $('.src', box).onclick = () => listen(i, true);
    $('.dub', box).onclick = () => listen(i, false);
    $('.reset-link', box).onclick = () => {
      input.value = line.target;
      input.oninput();
    };
    input.onfocus = () => select(i, true);
    input.oninput = () => {
      line.queued = null;
      line.failed = false;
      line.value = input.value;
      update(i, true);
      hint();
    };
    if (!cloud)
      $('.again', box).onclick = () => {
        select(i, true, true);
        enqueue([line], line.value.trim() === line.voiced ? line.id : undefined);
      };
    update(i, true);
  });
  timeline(duration);
  select(0);
  hint();
  $('#filter').oninput = (e) => {
    const q = e.target.value.toLowerCase().trim();
    lines.forEach((l, i) => {
      row(i).hidden = !(l.text + ' ' + l.value).toLowerCase().includes(q);
      if (!row(i).hidden) update(i, true);
    });
    $('#emptyFilter').hidden = !!$('.line:not([hidden])');
  };
  $('#subtitles').onclick = (e) => {
    const opened = pop(
      e.currentTarget,
      `<button data-export="dub">译文字幕<small>SRT</small></button>
      ${hasSourceText ? '<button data-export="src">原文字幕<small>SRT</small></button>' : ''}
      ${script.mix ? `<a href="${esc(script.mix)}" download="配音.wav">配音音轨<small>WAV</small></a>` : ''}
      ${final || initial ? `<a href="${esc(final || initial)}" download="译制版.mp4">${final ? '译制视频' : '初版视频'}<small>MP4</small></a>` : ''}`,
      'downloads'
    );
    if (opened)
      opened.onclick = (e) => {
        const btn = e.target.closest('button');
        if (btn) {
          if (btn.dataset.export === 'dub' && lines.some((l) => !l.value.trim())) notice('请先补全空白译文。', true);
          else exportScript(lines, p.name, btn.dataset.export === 'src');
        }
        closePop();
      };
  };

  async function enqueue(changes, reroll) {
    const job = { changes, reroll };
    queue.push(job);
    for (const l of changes) {
      l.queued = job;
      l.failed = false;
      if (busy) update(l.index);
    }
    if (busy) return hint();
    stopClip();
    view.pause();
    // A new edit withdraws that line from the queue. Each mix uses the last saved revision.
    while (queue.length && active()) {
      const next = queue.shift();
      const todo = next.changes.filter((l) => l.queued === next && (l.id === next.reroll || needsVoice(l)));
      for (const l of next.changes) {
        if (l.queued !== next) continue;
        l.queued = null;
        update(l.index);
      }
      if (todo.length) await execute('mix', todo, next.reroll);
      else hint();
    }
  }
  if (!cloud) $('#dubAll').onclick = () => enqueue(pending());

  async function refreshMix(task, changes) {
    while (running(task.status)) {
      const phase =
        task.status === 'queued'
          ? '排队中'
          : task.activity?.kind === 'loading'
            ? '正在加载模型'
            : task.nodes?.mix?.status === 'running'
              ? '合成音轨中'
              : '配音中';
      if (changes[0].phase !== phase) {
        for (const l of changes) {
          l.phase = phase;
          update(l.index);
        }
      }
      await new Promise((resolve) => (timer = setTimeout(resolve, 1200)));
      if (!active()) return;
      task = await api.runState(w.id, task.id);
      if (!active()) return;
    }
    if (task.status !== 'succeeded') throw Error('配音失败，请重试。');
    const now = await readScript(w, task);
    if (!active()) return;
    const voices = new Map(now.lines.map((l) => [l.id, l]));
    if (!now.mix || changes.some((l) => !voices.get(l.id)?.audio)) throw Error('未找到新配音，请重试。');
    lines.forEach((l, n) => {
      const fresh = voices.get(l.id);
      if (!fresh) return;
      const value = l.value === l.target ? fresh.target : l.value;
      Object.assign(l, fresh, { value });
      if (fresh.audio && fresh.voiced === value) l.failed = false;
      if (field(n).value !== value) {
        field(n).value = value;
        update(n, true);
      }
    });
    w.latest_run = task;
    p.status = 'succeeded';
    script.mix = now.mix;
    const mix = tabs.find((tab) => tab[0] === 'mix');
    if (mix) mix[2] = now.mix;
    else {
      tabs.splice(1, 0, ['mix', '配音预览', now.mix]);
      showTabs();
    }
    timeline(now.duration);
    if (mode === 'mix') view.source(source, now.mix, view.v.currentTime, !view.paused);
    else if (changes.includes(lines[selected]) && view.paused && !sound && !queue.length)
      choose('mix', lines[selected].dubStart ?? lines[selected].start);
    notice(changes.length === 1 ? `第 ${changes[0].index + 1} 句配音已更新` : `已更新 ${changes.length} 句配音`);
  }

  async function execute(target, changes = lines, reroll) {
    if (busy || !active()) return;
    if (changes.some((l) => !l.value.trim())) return notice('请先填好空白译文。', true);
    busy = target || 'render';
    const mixing = target === 'mix';
    if (mixing) {
      for (const l of changes) {
        l.phase = '配音中';
        l.failed = false;
      }
    }
    changes.forEach((l) => update(l.index));
    hint();
    if (!mixing) {
      stopClip();
      view.pause();
    }
    try {
      if (cloud) {
        if (seed && dirty()) {
          const saved = await request(endpoint, {
            method: 'PUT',
            body: { revision: script.revision, lines: lines.map((l) => l.value.trim()) }
          });
          script.revision = saved.revision;
        }
      } else {
        w = await saveText(w, changes, reroll);
        if (!p.cloud) p.w = w;
      }
      changes.forEach((l) => (l.target = l.value.trim()));
      if (!active()) return;
      hint();
      if (target === 'save') {
        notice('译文已保存');
        return;
      }
      if (p.cloud && !target) {
        if (!service.connected) {
          service.open(true);
          return;
        }
        const { source, target: to, dub, lipsync, output_type } = p.job;
        const id = await submitCloud({
          parent: p.id,
          source,
          target: to,
          dub,
          lipsync,
          output_type,
          revision: cloud ? script.revision : w.revision
        });
        await reload(id);
        return;
      }
      const task = await api.run(w.id, target, w.revision);
      if (!active()) return;
      w.latest_run = task;
      if (mixing) await refreshMix(task, changes);
      else await reload();
    } catch (error) {
      if (mixing) changes.forEach((l) => (l.failed = true));
      if (active()) failure(error);
    } finally {
      if (active()) {
        busy = '';
        if (mixing) changes.forEach((l) => (l.phase = ''));
        lines.forEach((_, i) => update(i));
        hint();
      }
    }
  }
  if ($('#save')) $('#save').onclick = () => execute('save');
  $('#generate').onclick = () => execute(null);
  const canLeave = () =>
    busy
      ? (notice(busy === 'mix' ? '正在配音，请稍候。' : '正在保存译文，请稍候。'), false)
      : !dirty() || confirm('还有未保存的译文，确定离开？');
  canLeave.dirty = () => dirty() || !!busy;
  const observer = new ResizeObserver(() => {
    lines.forEach((_, n) => {
      if (!row(n).hidden) update(n, true);
    });
  });
  observer.observe($('.lines'));
  return {
    canLeave,
    dispose: () => {
      clearTimeout(timer);
      observer.disconnect();
      view.dispose();
      stopClip();
    }
  };
}
