export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs)) {
    if (value === undefined || value === null) continue;
    if (name === 'class') node.className = value;
    else if (name === 'text') node.textContent = value;
    else if (name === 'on')
      for (const [event, handler] of Object.entries(value)) node.addEventListener(event, handler);
    else if (name in node && !name.startsWith('aria')) node[name] = value;
    else node.setAttribute(name, value);
  }
  for (const child of children.flat())
    if (child !== null && child !== undefined)
      node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  return node;
}
export const $ = (id) => document.getElementById(id);
export const clone = (value) => structuredClone(value);
export const uid = () => crypto.randomUUID().replaceAll('-', '').slice(0, 12);
export function toast(message, error = false) {
  const item = el('div', { class: `toast${error ? ' error' : ''}`, text: message });
  $('toasts').append(item);
  setTimeout(() => item.remove(), error ? 8000 : 4000);
}
export const statuses = {
  idle: '待运行',
  pending: '等待',
  preparing: '准备中',
  queued: '排队中',
  running: '运行中',
  succeeded: '已完成',
  completed: '已完成',
  complete: '已完成',
  cached: '复用结果',
  stale: '需重跑',
  failed: '失败',
  canceled: '已停止',
  canceling: '正在停止',
  cancelled: '已停止',
  interrupted: '已中断',
  skipped: '已跳过'
};
export function statusText(value) {
  return statuses[value] || value || '待运行';
}
export function formatTime(seconds) {
  return `${Number(seconds).toFixed(2)} s`;
}
export function formatBytes(bytes) {
  return bytes < 1024 ** 2 ? `${(bytes / 1024).toFixed(0)} KB` : `${(bytes / 1024 ** 2).toFixed(1)} MB`;
}
export function portColor(type) {
  let n = 0;
  for (const c of type || '') n = (n * 31 + c.charCodeAt(0)) | 0;
  const colors = ['#a8cf83', '#9cbddd', '#c5ade7', '#dfb684', '#8ec9b7', '#dba6b2'];
  return colors[Math.abs(n) % colors.length];
}
export function isEditingTarget(target) {
  return Boolean(target.closest('input,textarea,select,[contenteditable=true]'));
}
export function mediaKind(artifact) {
  const value = artifact.kind || '';
  if (['video', 'audio', 'image', 'json', 'text'].includes(value)) return value;
  const name = (artifact.name || artifact.url || '').toLowerCase();
  if (/\.(mp4|mov|webm|mkv)(\?|$)/.test(name)) return 'video';
  if (/\.(wav|mp3|flac|ogg)(\?|$)/.test(name)) return 'audio';
  if (/\.(png|jpg|jpeg|webp)(\?|$)/.test(name)) return 'image';
  if (/\.json(\?|$)/.test(name)) return 'json';
  if (/\.(txt|log|srt|vtt)(\?|$)/.test(name)) return 'text';
  return 'file';
}
export function artifactList(values) {
  const result = [];
  for (const [key, value] of Object.entries(values || {})) {
    if (value && typeof value === 'object' && value.url) result.push({ ...value, port: key });
  }
  return result;
}
