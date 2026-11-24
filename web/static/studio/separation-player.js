import { el } from './dom.js';
import { icon } from './icons.js';

const trackLabels = { input: '本轮输入', background: '清理后背景', removal: '移除的声音', speech: '提取的对白' };

export function separationPlayer(preview) {
  const rounds = preview.rounds;
  const picker = el('select', { 'aria-label': '分离轮次' });
  for (const round of rounds) picker.append(el('option', { value: round.number, text: `第 ${round.number} 轮` }));
  picker.value = String(rounds.at(-1).number);
  const roles = el('div', { class: 'track-picker', role: 'group', 'aria-label': '试听音轨' });
  const audio = el('audio', { controls: true, preload: 'metadata' });
  const message = el('p', { class: 'editor-note', role: 'status' });
  let role = 'background';
  let pending = null;
  const selectTrack = () => {
    const round = rounds.find(item => String(item.number) === picker.value);
    const track = round.tracks[role];
    for (const button of roles.children) {
      button.setAttribute('aria-pressed', String(button.dataset.role === role));
      button.disabled = !round.tracks[button.dataset.role];
    }
    const nextUrl = track?.url;
    if (!nextUrl) {
      audio.pause();
      audio.removeAttribute('src');
      audio.load();
      pending = null;
      message.textContent = '这条音轨的文件不可用。';
      return;
    }
    if (audio.getAttribute('src') === nextUrl) return;
    pending = pending || { time: audio.currentTime || 0, play: !audio.paused && !audio.ended };
    message.textContent = '';
    audio.src = nextUrl;
  };
  audio.addEventListener('loadedmetadata', () => {
    if (!pending) return;
    const { time, play } = pending;
    pending = null;
    audio.currentTime = Math.min(time, audio.duration);
    if (play) audio.play().catch(error => {
      if (error.name === 'NotAllowedError') message.textContent = '点击播放继续试听。';
    });
  });
  audio.addEventListener('playing', () => { message.textContent = ''; });
  audio.addEventListener('error', () => { message.textContent = '音轨载入失败。'; });
  for (const [key, label] of Object.entries(trackLabels)) {
    const b = el('button', { type: 'button', text: label, on: { click: () => { role = key; selectTrack(); } } });
    b.dataset.role = key;
    roles.append(b);
  }
  picker.addEventListener('change', selectTrack);
  selectTrack();
  return el('section', { class: 'separation-preview', 'aria-label': '分离试听' },
    el('header', {}, el('h3', {}, icon('waveform'), '分离试听'), picker),
    roles, audio, message);
}
