import { api, request } from '/static/studio/api.js';
import { service, submitCloud } from './service.js';
export { api, request };

export const samples = [
  {
    id: 'cake',
    name: '草莓蛋糕.mp4',
    type: '漫剧配音',
    from: 'zh',
    to: 'en',
    file: 'dialogue.mp4',
    poster: 'cake.en.jpg'
  },
  {
    id: 'counter',
    name: '剧情短片.mp4',
    type: '剧情短片',
    from: 'en',
    to: 'zh',
    file: 'counter.en.mp4',
    poster: 'counter.es.jpg'
  },
  {
    id: 'talk',
    name: '双人访谈.mp4',
    type: '双人访谈',
    from: 'zh',
    to: 'en',
    file: 'interview.zh.mp4',
    poster: 'interview.en.jpg'
  }
];
export const modes = {
  sync: ['配音并同步口型', '同步画面中说话人的口型'],
  dub: ['只换配音', '保留原视频画面，替换对白'],
  audio: ['仅导出音频', '输出带背景声的 WAV 文件']
};
export const running = (s) => ['preparing', 'queued', 'pending', 'running', 'canceling'].includes(s);
export const params = (w, id) => w?.graph.nodes.find((n) => n.id === id)?.params;
export const workSource = (w) => '/api/studio/uploads/' + params(w, 'source').upload_id + '/source';
const post = (url, body = {}) => request(url, { method: 'POST', body });
const data = (obj) => obj?.data ?? (obj?.url ? request(obj.url) : null);
const asset = (node, path) => path && node.artifacts?.find((a) => a.id === node.artifact_ids?.[path])?.url;

export async function submit(file, settings, onProgress, signal) {
  const { from, to, mode, first, wav } = settings;
  const upload = await api.upload(file, onProgress, signal);
  signal.throwIfAborted();
  const lipsync = mode === 'sync' ? settings.lipsync : 'off';
  if (settings.dub !== 'local' || lipsync === 'api') {
    try {
      return await submitCloud({
        upload_id: upload.id,
        source: from,
        target: to,
        dub: settings.dub,
        lipsync,
        review: first,
        output_type: mode === 'audio' ? 'audio' : 'video'
      });
    } catch (err) {
      await request('/api/uploads/' + upload.id, { method: 'DELETE' }).catch(() => {});
      throw err;
    }
  }
  if (first && mode === 'sync') {
    const { template } = await api.catalog();
    const draft = { graph: template };
    params(draft, 'source').upload_id = upload.id;
    params(draft, 'recognition').language = from;
    params(draft, 'translation').target_language = to;
    signal.throwIfAborted();
    const w = await api.create(file.name.slice(0, 120), template);
    await api.run(w.id, 'mix', w.revision, true);
    return w.id;
  }
  const job = await post('/api/jobs', {
    upload_id: upload.id,
    source_language: from,
    target_language: to,
    sync_lips: mode === 'sync',
    output_type: mode === 'audio' ? 'audio' : 'video',
    export_audio: wav && mode !== 'audio'
  });
  return job.id;
}

export function needsLanguage(p) {
  return p.status === 'succeeded' && (p.w?.latest_run?.translation_skipped || p.job?.translation_skipped);
}

export async function changeTarget(p, target) {
  if (p.cloud) {
    const { source, dub, lipsync, output_type, review } = p.job;
    return submitCloud({ parent: p.id, source, target, dub, lipsync, output_type, review }, true);
  }
  if (p.w) {
    const { id, name, revision } = p.w;
    if (params(p.w, 'translation').target_language !== target) {
      const graph = structuredClone(p.w.graph);
      params({ graph }, 'translation').target_language = target;
      p.w = await api.save(id, name, graph, revision);
    }
    await api.run(id, 'mix', p.w.revision, true);
  } else {
    await post('/api/jobs/' + p.id + '/retranslate', { target_language: target });
  }
  return p.id;
}

export async function projects() {
  const [{ jobs }, { workflows }, cloud] = await Promise.all([
    service.local ? request('/api/jobs') : { jobs: [] },
    service.local ? api.list() : { workflows: [] },
    request('/api/cloud/projects')
  ]);
  const map = new Map(
    jobs.map((j) => [
      j.id,
      {
        id: j.id,
        name: j.filename,
        from: j.detected_source_language || j.source_language,
        to: j.target_language,
        status: j.status,
        updated: j.updated_at,
        job: j
      }
    ])
  );
  for (const w of workflows) {
    if (!params(w, 'source')?.upload_id || !params(w, 'translation_edit') || !params(w, 'translation')) continue;
    const prior = map.get(w.id);
    map.set(w.id, {
      id: w.id,
      name: prior?.name || w.name,
      from: prior?.from || params(w, 'recognition')?.language,
      to: params(w, 'translation').target_language,
      status: w.latest_run?.status || 'draft',
      updated: Math.max(w.updated_at, prior?.updated || 0),
      job: prior?.job,
      w
    });
  }
  for (const job of cloud) {
    if (job.job_id) map.delete(job.job_id);
    if (job.workflow_id) map.delete(job.workflow_id);
    map.set(job.id, {
      id: job.id,
      name: job.filename,
      from: job.source,
      to: job.target,
      status: job.status,
      updated: job.updated_at,
      job,
      cloud: true
    });
  }
  for (const child of cloud) {
    if (child.retarget && (running(child.status) || child.status === 'succeeded')) map.delete(child.parent);
  }
  return [...map.values()].sort((a, b) => b.updated - a.updated);
}
export async function openReview(p) {
  if (!p.w) {
    const { workflow_id } = await post('/api/jobs/' + p.id + '/studio');
    p.w = await api.get(workflow_id);
  }
  return p.w;
}

export async function readScript(w, run) {
  const node = (key) => api.nodeState(w.id, run.id, key);
  const [tr, tts, mix] = await Promise.all([
    node('translation'),
    node('tts'),
    run.nodes.mix?.outputs?.mix ? node('mix') : null
  ]);
  const [orig, dub, sound] = await Promise.all([
    data(tr.outputs.translation),
    data(tts.outputs.dialogue),
    data(mix?.outputs.mix)
  ]);
  const rows = (orig?.utterances || dub?.utterances || []).filter((row) => row.human_speech !== false);
  if (!rows.length) throw Error('还没有可校对的台词。');
  const voices = new Map((dub?.utterances || []).map((t) => [t.id, t]));
  const edits = params(w, 'translation_edit').edits;
  const lines = rows.map((row) => {
    const voice = voices.get(row.id);
    const edit = edits.find((item) => item.id === row.id);
    const kept = row.status === 'preserve_original' && row.reason === 'source_already_in_target_language';
    const preserved = kept && !voice?.manual_translation;
    const target =
      edit?.target_text ?? (kept ? row.text : (!voice?.manual_translation && voice?.target_text) || row.target_text);
    if (!target?.trim()) throw Object.assign(Error('部分台词没有译文，请重新翻译。'), { failedNode: 'translation' });
    return {
      id: row.id,
      start: row.start,
      end: row.end,
      text: row.text,
      original: row.target_text,
      speaker: row.speaker_id,
      dubStart: voice?.start,
      dubEnd: voice?.end,
      target,
      preserved,
      voiced: preserved ? row.text : voice?.target_text,
      audio: asset(tts, voice?.tts_aligned_path)
    };
  });
  return {
    lines,
    language: orig?.source_language || dub?.source_language,
    duration: dub?.duration || orig?.duration,
    mix: asset(mix, sound?.mixed_audio_path)
  };
}

export async function saveText(w, lines, reroll) {
  const graph = structuredClone(w.graph);
  const { edits } = params({ graph }, 'translation_edit');
  for (const line of lines) {
    const value = line.value.trim();
    const again = line.id === reroll && value === line.voiced;
    if (value === line.target && !again) continue;
    if (!value) throw Error('请先补全空白译文。');
    let item = edits.find((e) => e.id === line.id);
    if (!item) {
      item = { id: line.id };
      edits.push(item);
    }
    item.target_text = value;
    if (again) item.take = (item.take || 0) + 1;
    else delete item.take;
  }
  if (JSON.stringify(edits) === JSON.stringify(params(w, 'translation_edit').edits)) return w;
  return api.save(w.id, w.name, graph, w.revision);
}

export function exportScript(lines, name, source = false) {
  const stamp = (t) => new Date(Math.round(t * 1000)).toISOString().slice(11, 23).replace('.', ',');
  const srt =
    lines
      .map((l, i) =>
        [
          i + 1,
          stamp(source ? l.start : (l.dubStart ?? l.start)) + ' --> ' + stamp(source ? l.end : (l.dubEnd ?? l.end)),
          source ? l.text : (l.value ?? l.voiced ?? l.target).trim()
        ].join('\n')
      )
      .join('\n\n') + '\n';
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([srt], { type: 'application/x-subrip;charset=utf-8' }));
  a.download = name.replace(/\.[^.]+$/, '') + (source ? '.原文' : '.译文') + '.srt';
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}
