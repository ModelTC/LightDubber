const covers = new Map();

// Capture on a separate element so previewing a frame never moves the playhead.
function capture(src) {
  return new Promise((resolve) => {
    const video = document.createElement('video');
    const timeout = setTimeout(finish, 12000);
    function finish(image = '') {
      clearTimeout(timeout);
      video.onloadedmetadata = video.onloadeddata = video.onseeked = video.onerror = null;
      video.removeAttribute('src');
      video.load();
      resolve(image);
    }
    video.muted = true;
    video.playsInline = true;
    video.preload = 'metadata';
    video.onerror = () => finish();
    video.onloadedmetadata = () => {
      video.currentTime = Math.min(0.1, video.duration / 2) || 0.001;
    };
    video.onloadeddata = video.onseeked = () => {
      if (video.seeking || video.readyState < 2) return;
      const { videoWidth: w, videoHeight: h } = video;
      if (!w || !h) return finish();
      const canvas = document.createElement('canvas');
      const scale = Math.min(1, 960 / Math.max(w, h));
      canvas.width = Math.round(w * scale);
      canvas.height = Math.round(h * scale);
      try {
        canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height);
        finish(canvas.toDataURL('image/jpeg', 0.84));
      } catch {
        finish();
      }
    };
    video.src = src;
  });
}

export function videoCover(src) {
  if (!covers.has(src)) {
    if (covers.size >= 64) covers.delete(covers.keys().next().value);
    const pending = capture(src);
    covers.set(src, pending);
    pending.then((image) => {
      if (!image && covers.get(src) === pending) covers.delete(src);
    });
  }
  return covers.get(src);
}

export function setThumbnail(el, image) {
  if (!image || !el?.isConnected) return;
  const img = new Image();
  img.alt = '';
  img.src = image;
  el.replaceWith(img);
}

const visible = new Set();
let loading = 0;
function loadVisible() {
  while (loading < 2 && visible.size) {
    const el = visible.values().next().value;
    visible.delete(el);
    observer.unobserve(el);
    if (!el.isConnected) continue;
    loading++;
    videoCover(el.dataset.cover).then((image) => {
      setThumbnail(el, image);
      loading--;
      loadVisible();
    });
  }
}
const observer = new IntersectionObserver((entries) => {
  for (const { target, isIntersecting } of entries) {
    if (isIntersecting) visible.add(target);
    else visible.delete(target);
  }
  loadVisible();
});

export function watchCovers(root) {
  observer.disconnect();
  visible.clear();
  for (const el of root.querySelectorAll('[data-cover]')) {
    const cached = covers.get(el.dataset.cover);
    if (cached) cached.then((image) => setThumbnail(el, image));
    else observer.observe(el);
  }
}
