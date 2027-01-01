import { $$, esc, ic } from './ui.js';

const reasons = {
  offscreen: '说话人在画面外',
  shot_change: '这句对白跨了镜头，当前镜头没有可靠的人脸轨迹',
  occluded_face: '人脸被遮挡',
  tracking_failed: '人脸跟踪中断',
  unbound_speaker: '说话人未绑定到画面中的人物',
  unresolved_speaker_audio_translated: '无法确定画面中哪位人物正在说话',
  unmatched_speaker_or_face: '没有匹配到说话人或对应的人脸',
  no_target_match: '未匹配到对应的配音',
  missing_core_face_track: '说话时没有连续、可靠的人脸轨迹',
  no_safe_continuous_track: '人脸跟踪不连续',
  protected_dialogue_overlap: '与另一句对白重叠，保留原画面',
  no_safe_edit_interval: '没有足够的连续画面可同步口型',
  preserve_original_audio: '保留原声和画面'
};

function stamp(seconds) {
  const ticks = Math.round(seconds * 100);
  return Math.floor(ticks / 6000) + ':' + ((ticks % 6000) / 100).toFixed(2).padStart(5, '0');
}

export function showReport(root, report, job, play) {
  const stats = report?.lines || {};
  const counts = [];
  const translated = stats.translated ?? job?.stats?.translated;
  const dubbed = stats.dubbed ?? job?.stats?.dubbed ?? job?.audio_completeness?.replaced_dialogue;
  if (Number.isInteger(translated)) counts.push(`已翻译 ${translated} 句`);
  if (Number.isInteger(dubbed)) counts.push(`已配音 ${dubbed} 句`);
  if (!counts.length && Number.isInteger(job?.subtitle_count)) counts.push(`译文字幕 ${job.subtitle_count} 条`);
  if (!report && !counts.length) return;
  const summary = [];
  if (counts.length) summary.push(counts.join(' · '));
  const full = stats.full ?? job?.stats?.lip_edited;
  const partial = stats.partial ?? job?.stats?.partial_lip_edited;
  if (report && Number.isInteger(full) && Number.isInteger(partial))
    summary.push(`口型完整同步 ${full} 句 · 部分同步 ${partial} 句`);
  const spans = (report?.audio_only || []).filter(
    (s) => Number.isFinite(s.start) && Number.isFinite(s.end) && s.start >= 0 && s.end > s.start
  );
  if (Array.isArray(report?.rendered) && Array.isArray(report.audio_only)) {
    const duration = spans.reduce((sum, s) => sum + s.end - s.start, 0);
    summary.push(`同步口型 ${report.rendered.length} 段 · 保留原画面 ${spans.length} 段（${duration.toFixed(2)} 秒）`);
    if (Number.isInteger(report.rendered_frames) && Number.isInteger(report.total_frames))
      summary.push(`成片共 ${report.total_frames} 帧，其中 ${report.rendered_frames} 帧合成了新口型`);
  }
  root.innerHTML = `<details class="sync-report"><summary>处理详情</summary>
    ${summary.map((text) => `<p>${esc(text)}</p>`).join('')}
    ${spans.length ? '<h4>保留原画面的片段</h4><p>一句对白可能包含多个片段。点击时间回看成片。</p>' : ''}
    ${spans.map((s) => `<button type="button"><span>${ic('play')}${stamp(s.start)} – ${stamp(s.end)}</span>
      ${esc(reasons[s.context] || reasons[s.reason] || '无法确认具体原因，已保留原画面')}</button>`).join('')}
  </details>`;
  $$('button', root).forEach((button, i) => {
    button.onclick = () => play(spans[i].start, spans[i].end);
  });
}
