import { icon } from '/static/studio/icons.js';
import { setThumbnail, videoCover } from './covers.js';
export const $ = (selector, root = document) => root.querySelector(selector);
export const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
export const esc = (s) =>
  String(s ?? '').replace(
    /[&<>"']/g,
    (k) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[k]
  );
const paths = {
  panel: 'M3 5q0-2 2-2h14q2 0 2 2v14q0 2-2 2H5q-2 0-2-2ZM9 3v18',
  arrow: 'M4 12h16m-6-6 6 6-6 6',
  down: 'm6 9 6 6 6-6',
  left: 'M20 12H4m6-6-6 6 6 6',
  swap: 'M3 8h17l-4-4M21 16H4l4 4',
  pause: 'M8 5v14m8-14v14',
  volume: 'M2 9h4l5-4v14l-5-4H2Zm13 0q3 3 0 6m3-9q6 6 0 12',
  mute: 'M2 9h4l5-4v14l-5-4H2Zm14 1 5 5m-5 0 5-5',
  settings:
    'M3 7h3m5 0h10M3 17h10m5 0h3M11 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0Zm7 10a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0Z',
  film: 'M3 6q0-2 2-2h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2Zm7 3 5 3-5 3Z',
  checkcircle: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M7 12l3 3 7-7'
};
export const ic = (name) => {
  const el = icon(name, 'icon i-' + name);
  if (paths[name]) el.firstChild.setAttribute('d', paths[name]);
  return el.outerHTML;
};
export const time = (n) => {
  n = Math.max(0, Math.floor(n || 0));
  return [Math.floor(n / 60), n % 60].map((v) => String(v).padStart(2, '0')).join(':');
};
export const labelTime = (n) => time(Math.round(n * 10) / 10) + '.' + (Math.round(n * 10) % 10);
let noticeTimer;
export function notice(message, bad = false) {
  clearTimeout(noticeTimer);
  const box = $('#notice');
  box.textContent = message;
  box.classList.toggle('bad', bad);
  box.hidden = false;
  noticeTimer = setTimeout(() => (box.hidden = true), bad ? 6000 : 2950);
}
export function failure(err) {
  if (err.name === 'AbortError') return;
  const msg = err.message === 'Failed to fetch' ? '连接中断，请检查本地服务。' : err.message;
  notice(msg || '操作失败，请重试。', true);
}
export function closePop() {
  $$('[aria-expanded=true]').forEach((btn) => btn.setAttribute('aria-expanded', 'false'));
  $$('.popover').forEach((e) => e.remove());
}
export function pop(btn, content, cls = '') {
  const open = btn.getAttribute('aria-expanded') === 'true';
  closePop();
  if (open) return;
  btn.setAttribute('aria-expanded', 'true');
  const el = document.createElement('div');
  el.className = 'popover ' + cls;
  el.innerHTML = content;
  btn.parentElement.append(el);
  const r = el.getBoundingClientRect();
  if (r.right > innerWidth - 12) {
    el.style.left = 'auto';
    el.style.right = '0';
  }
  if (el.getBoundingClientRect().left < 9)
    el.style.transform = 'translateX(' + (10 - el.getBoundingClientRect().left) + 'px)';
  if (r.bottom > innerHeight - 10 && r.top > r.height + 50) el.classList.add('up');
  return el;
}
document.addEventListener('pointerdown', (e) => {
  if (!e.target.closest('.popover,[aria-expanded=true]')) closePop();
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    const current = $('[aria-expanded=true]');
    closePop();
    current?.focus();
  }
});
document.addEventListener('focusin', (e) => {
  if (!e.target.closest('.popover,[aria-expanded=true]')) closePop();
});

export function player(
  root,
  { src, poster = '', thumbnail, length = 0, preload = 'metadata', onTime = () => {}, onMeta = () => {} }
) {
  root.innerHTML = `<div class="screen">
    <video playsinline preload="${preload}" aria-label="视频预览"></video>
    <button class="bigplay" title="播放" aria-label="播放视频">${ic('play')}</button>
    <div class="transport">
      <button class="ico pp" aria-label="播放或暂停">${ic('play')}</button><span class="played">00:00</span>
      <input aria-label="播放进度" type="range" min="0" max="${length || 1}" step=".01" value="0">
      <span class="total">${time(length)}</span>
      <button class="ico sound" aria-label="静音">${ic('volume')}</button>
      <button class="ico fullscreen" aria-label="全屏">${ic('expand')}</button>
    </div></div>`;
  const box = $('.screen', root),
    v = $('video', root),
    range = $('input', root),
    audio = new Audio();
  let muted = false,
    waitingForAudio = false,
    currentSrc = '',
    extra = '',
    until = Infinity,
    hold = 0,
    tick = 0;
  const duration = () => (Number.isFinite(v.duration) ? v.duration : length || 1);
  function update() {
    const t = v.currentTime;
    if (t >= until) {
      until = Infinity;
      pause();
    }
    range.value = t;
    range.style.setProperty('--pos', (100 * t) / duration() + '%');
    $('.played', root).textContent = time(t);
    onTime(t);
  }
  function sound() {
    v.muted = muted || !!extra;
    audio.muted = muted;
    $('.sound', root).innerHTML = ic(muted ? 'mute' : 'volume');
    $('.sound', root).setAttribute('aria-label', muted ? '取消静音' : '静音');
  }
  function sync() {
    if (!extra) return;
    if (v.seeking || v.readyState < 3) {
      audio.pause();
      return;
    }
    if (Math.abs(audio.currentTime - v.currentTime) > 0.19) audio.currentTime = v.currentTime;
    if (!v.paused && audio.paused) audio.play().catch(failure);
  }
  function pause() {
    waitingForAudio = false;
    box.classList.remove('waiting', 'playing');
    cancelAnimationFrame(tick);
    v.pause();
    audio.pause();
  }
  function clip() {
    if (v.paused || !Number.isFinite(until)) return;
    if (v.currentTime >= until) pause();
    else tick = requestAnimationFrame(clip);
  }
  let position = 0;
  function seek(t, end = Infinity) {
    if (t > 0) box.classList.add('started');
    position = t;
    until = end;
    v.currentTime = Math.max(0, Math.min(t, duration()));
    if (extra && Math.abs(audio.currentTime - t) > 0.05) audio.currentTime = t;
    sync();
    update();
  }
  async function play(end = Infinity) {
    until = end;
    waitingForAudio = extra && (audio.seeking || audio.readyState < 3);
    if (waitingForAudio) {
      box.classList.add('waiting', 'playing');
      return;
    }
    try {
      await v.play();
      sync();
      clip();
    } catch (err) {
      failure(err);
    }
  }
  function source(url, track = '', t = 0, autoplay = false, end = Infinity) {
    pause();
    until = end;
    extra = track;
    if (track && audio.getAttribute('src') !== track) audio.src = track;
    if (track && currentSrc !== url) audio.currentTime = t;
    sound();
    if (currentSrc !== url) {
      position = t;
      currentSrc = url;
      v.removeAttribute('poster');
      if (!t && !autoplay) {
        Promise.resolve(poster || videoCover(url)).then((image) => {
          if (currentSrc !== url || !v.isConnected) return;
          setThumbnail(thumbnail, image);
          if (position || !v.paused) return;
          if (image) v.poster = image;
          else if (v.readyState === 1) v.currentTime = 0.001;
        });
      }
      v.onloadedmetadata = () => {
        length = v.duration;
        range.max = duration();
        $('.total', root).textContent = time(duration());
        onMeta(duration());
        if (position > 0) seek(position, until);
        if (autoplay && v.paused) play(until);
      };
      v.src = url;
    } else {
      seek(t, end);
      if (autoplay) play(end);
    }
  }
  v.onplay = () => {
    box.classList.add('playing', 'started');
    $('.pp', root).innerHTML = ic('pause');
  };
  v.onpause = () => {
    if (!v.paused || waitingForAudio) return;
    audio.pause();
    box.classList.remove('playing');
    $('.pp', root).innerHTML = ic('play');
  };
  v.onwaiting = () => {
    audio.pause();
    box.classList.add('waiting');
  };
  v.onplaying = () => {
    box.classList.remove('waiting');
    sync();
  };
  v.oncanplay = () => !waitingForAudio && box.classList.remove('waiting');
  v.ontimeupdate = () => {
    update();
    sync();
  };
  v.onseeking = () => audio.pause();
  v.onseeked = () => {
    sync();
    update();
  };
  v.addEventListener('keydown', (e) => {
    if (e.code === 'Space') {
      e.preventDefault();
      toggle();
    }
  });
  v.onerror = () => {
    if (v.getAttribute('src')) {
      box.classList.remove('waiting');
      notice('浏览器无法预览这个视频，请检查格式或连接。', true);
    }
  };
  audio.oncanplay = audio.onseeked = () => {
    if (waitingForAudio) play(until);
  };
  audio.onwaiting = () => {
    if (!extra || v.paused) return;
    waitingForAudio = true;
    audio.pause();
    v.pause();
    box.classList.add('waiting');
  };
  audio.onerror = () => {
    if (!extra) return;
    pause();
    notice('配音预览加载失败，请重新打开项目。', true);
  };
  const toggle = () => (v.paused && !waitingForAudio ? play() : pause());
  v.onclick = $('.pp', root).onclick = $('.bigplay', root).onclick = toggle;
  range.oninput = () => {
    box.classList.add('started');
    seek(+range.value);
  };
  $('.sound', root).onclick = () => {
    muted = !muted;
    sound();
  };
  $('.fullscreen', root).onclick = () =>
    document.fullscreenElement
      ? document.exitFullscreen()
      : box.requestFullscreen
        ? box.requestFullscreen()
        : v.webkitEnterFullscreen?.();
  box.onpointermove = () => {
    clearTimeout(hold);
    box.classList.remove('idle');
    hold = setTimeout(() => box.classList.add('idle'), 2150);
  };
  source(src);
  return {
    v,
    get paused() {
      return v.paused && !waitingForAudio;
    },
    seek,
    pause,
    play,
    source,
    dispose: () => {
      // load() can emit a final timeupdate after the editor has unmounted.
      v.ontimeupdate = v.onseeked = v.onloadedmetadata = null;
      pause();
      extra = '';
      audio.removeAttribute('src');
      v.removeAttribute('src');
      v.load();
      clearTimeout(hold);
    }
  };
}
