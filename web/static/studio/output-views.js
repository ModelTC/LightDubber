import { el, formatBytes } from './dom.js';
import {
  action,
  clock,
  duration,
  facts,
  faceThumbnail,
  frameWithBox,
  heading,
  media,
  note,
  panel,
  person,
  reviewList,
  segmentPlayer,
  shot,
  timeRange,
  voice
} from './output-layout.js';

const join = (...parts) => parts.filter(Boolean).join(' · ');
const shotWindow = (job, fps) => timeRange(job.start_frame / fps, job.end_frame / fps);
const selection = (row) => ({
  id: row.id,
  time: row.start,
  start: row.start,
  end: row.end,
  personId: row.person_id
});
const sourceText = (row) => row.text || '没有识别出文字';
const lang = (ctx, code) => (code ? ctx.languageLabel?.(code) || code : null);

export async function renderNodeOutput(options) {
  const { node, state, load } = options;
  const render = outputViews[node.type];
  if (!render || !Object.keys(state.outputs || {}).length) return null;
  const descriptors = [
    ...(state.artifacts || []),
    ...Object.values(state.outputs),
    ...Object.values(state.inputs || {})
  ];
  const byId = new Map(descriptors.filter((item) => item?.id).map((item) => [item.id, item]));
  const file = (path) => byId.get(state.artifact_ids?.[path]);
  return render({
    ...options,
    file,
    read: (port) => load(state.outputs[port]),
    related: (path) => load(file(path))
  });
}

function sourceVideo(ctx) {
  const video = ctx.state.outputs.video;
  return panel(
    '原始视频',
    media(video, '原始视频'),
    note(`视频大小 ${formatBytes(video.size)}`),
    action(ctx, 'parameters', '更换输入视频')
  );
}

async function prepared(ctx) {
  const data = await ctx.read('media');
  const { streams = [] } = data.working || {};
  const video = streams.find((s) => s.codec_type === 'video');
  const original = data.source?.streams?.find((s) => s.codec_type === 'video');
  const rate = video?.avg_frame_rate?.split('/').map(Number);
  const rateValue = rate?.length === 2 && rate[1] ? rate[0] / rate[1] : null;
  const shape = (stream) =>
    stream?.width && stream.height ? `${stream.width} × ${stream.height}` : null;
  const audio = ctx.file(data.analysis_audio);
  return panel(
    '用于分析的视频',
    media(ctx.state.preview_video || ctx.file(data.working_video), '分析视频'),
    facts([
      ['原始分辨率', shape(original)],
      ['分析分辨率', shape(video)],
      ['帧率', rateValue ? `${rateValue.toFixed(2).replace(/\.00$/, '')} fps` : null],
      ['时长', duration(video?.duration ?? data.working?.format?.duration)]
    ]),
    audio ? heading('送入语音识别的音轨') : null,
    media(audio, '识别输入音轨'),
    action(ctx, 'parameters', '调整分析分辨率')
  );
}

function acoustic(row) {
  const ids = [...new Set((row.speaker_ids || []).concat(row.speaker_id || []).filter(Boolean))];
  return ids.length ? (ids.length > 1 ? '多声候选 · ' : '') + ids.map(voice).join(' / ') : '声音待确认';
}

async function recognition(ctx) {
  const data = await ctx.read('recognition');
  const segments = data.segments || [],
    turns = data.diarization || [];
  const source = ctx.state.preview_video || ctx.file(data.source_audio);
  const voices = new Set(turns.map((item) => item.speaker_id).filter(Boolean));
  const result = panel(
    '识别出的原声台词',
    facts([
      ['台词片段', segments.length],
      ['声学分组', voices.size],
      ['检测语种', lang(ctx, data.language)]
    ]),
    note('声音编号来自原声。人物绑定节点会把台词与画面中的人对应起来。'),
    reviewList(segments, {
      label: '原声台词或声音编号',
      empty: '没有识别到台词。',
      title: sourceText,
      meta: (row) => join(timeRange(row.start, row.end), acoustic(row)),
      find: (row) => join(sourceText(row), acoustic(row)),
      detail(row) {
        const words = row.words || [];
        const times = el(
          'details',
          { class: 'result-word-details' },
          el('summary', { text: `词语与时间（${words.length}）` })
        );
        times.addEventListener('toggle', () => {
          if (times.open && times.childElementCount === 1)
            times.append(
              el(
                'ol',
                { class: 'result-word-list' },
                ...words.map((w) =>
                  el(
                    'li',
                    {},
                    el('span', { text: w.text }),
                    el('small', { text: timeRange(w.start, w.end) })
                  )
                )
              )
            );
        });
        return el(
          'div',
          { class: 'result-detail-body' },
          el('p', { class: 'result-original', text: sourceText(row) }),
          segmentPlayer(source, '听这段原声', row.start, row.end),
          words.length ? times : null,
          action(ctx, 'dialogue', '校正这段台词或说话人', {
            time: row.start,
            start: row.start,
            end: row.end
          })
        );
      }
    })
  );
  if (turns.length) {
    const details = el(
      'details',
      { class: 'result-word-details' },
      el('summary', { text: `谁在什么时候出声（${turns.length} 段）` })
    );
    details.addEventListener('toggle', () => {
      if (details.open && details.childElementCount === 1)
        details.append(
          reviewList(turns, {
            label: '声音编号',
            empty: '没有说话人区间。',
            title: (row) => voice(row.speaker_id) || '声音待确认',
            meta: (row) => timeRange(row.start, row.end),
            find: (row) => voice(row.speaker_id),
            detail: (row) => el('div', {}, segmentPlayer(source, '听这段声音', row.start, row.end))
          })
        );
    });
    result.append(details);
  }
  return result;
}

async function detectedFaces(ctx) {
  const manifest = await ctx.read('faces');
  const [vision, identity] = await Promise.all([
    ctx.related(manifest.vision),
    ctx.related(manifest.identity)
  ]);
  if (!vision) return panel('画面中的人物', note('人物检测结果文件不可用。'));
  const identities = new Map((identity?.tracks || []).map((t) => [t.id, t]));
  const footage = ctx.state.preview_video || ctx.file(vision.video_path);
  const tracks = (vision.tracks || []).map((track) => {
    const who = identities.get(track.id);
    const frames = track.frames || [];
    const representative = frames.indexOf(who?.representative_frame);
    const index = representative < 0 ? Math.floor(frames.length / 2) : representative;
    const frame = frames[index],
      time = frame == null ? null : frame / vision.fps;
    return {
      track,
      id: track.id,
      personId: identity?.track_to_person?.[track.id] || who?.person_id,
      time,
      url: footage && Number.isFinite(time) ? ctx.frameURL(footage, time) : null,
      box: track.bboxes?.[index]
    };
  });
  const people = new Set(tracks.map((t) => t.personId).filter(Boolean));
  const title = (item) => person(item.personId) || '身份待确认';
  const range = (t) => timeRange(t.start_frame / vision.fps, t.end_frame / vision.fps);
  return panel(
    '画面中的人物',
    facts([
      ['已分组人物', people.size],
      ['人脸轨迹', tracks.length],
      ['镜头', vision.shots?.length]
    ]),
    reviewList(tracks, {
      label: '人物或镜头',
      empty: '没有检测到可用的人脸轨迹。',
      title,
      meta: (item) => join(shot(item.track.shot_id), range(item.track)),
      find: (item) => join(title(item), item.personId, item.id, shot(item.track.shot_id)),
      thumbnail: (item) =>
        item.url && item.box
          ? faceThumbnail(item.url, item.box, vision.width, vision.height, title(item))
          : null,
      detail(item) {
        const track = item.track;
        const samples = track.asd_scores || [];
        const positive = samples.filter((score) => Number.isFinite(score) && score > 0).length;
        const scored = samples.filter(Number.isFinite).length;
        return el(
          'div',
          { class: 'result-detail-body' },
          frameWithBox(
            item.url,
            vision.width,
            vision.height,
            item.box,
            `${title(item)} · ${clock(item.time)}`
          ),
          facts([
            ['所在镜头', shot(track.shot_id)],
            ['出现时段', range(track)],
            ['嘴部呈现发言迹象', scored ? `${positive} / ${scored} 帧` : '未评分']
          ]),
          action(ctx, 'faces', '校正这个人物或区域', {
            trackId: item.id,
            personId: item.personId,
            time: item.time
          }),
          action(ctx, 'dialogue', '查看此时的台词与绑定', { time: item.time })
        );
      }
    }),
    tracks.length ? null : action(ctx, 'faces', '补充遗漏的人脸')
  );
}

async function separated(ctx) {
  const data = await ctx.read('audio');
  const total = ctx.state.separation_preview?.rounds.length ?? data.metadata?.total_passes;
  return panel(
    '对白与背景音轨',
    facts([
      ['时长', duration(data.duration)],
      ['累计清理', total ? `${total} 轮` : null],
      ['采样率', data.sample_rate ? `${data.sample_rate / 1000} kHz` : null]
    ]),
    action(ctx, 'parameters', '调整这次清理的轮数')
  );
}

function pairedText(ctx, row, sourceLanguage, targetLanguage) {
  const preserved = row.requires_translation === false || row.status === 'preserve_original';
  return el(
    'div',
    { class: 'result-text-pair' },
    el(
      'div',
      {},
      el('small', { text: join('原文', lang(ctx, row.source_language || sourceLanguage)) }),
      el('p', { text: sourceText(row) })
    ),
    el(
      'div',
      { class: 'result-target' },
      el('small', { text: preserved ? '保留原声' : join('译文', lang(ctx, targetLanguage)) }),
      el('p', { text: preserved ? '此段使用原片声音。' : row.target_text || '此段尚无译文。' })
    )
  );
}

async function translated(ctx) {
  const data = await ctx.read('translation'),
    rows = data.utterances || [];
  return panel(
    '原文与译文',
    facts([
      ['目标语种', lang(ctx, data.target_language)],
      ['台词', rows.length]
    ]),
    reviewList(rows, {
      label: '原文、译文或人物',
      empty: '没有待展示的台词。',
      title: (row) => row.target_text || sourceText(row),
      meta: (row) =>
        join(
          timeRange(row.start, row.end),
          person(row.person_id),
          row.manual_translation ? '已人工校正' : ''
        ),
      find: (row) =>
        join(row.id, row.text, row.target_text, person(row.person_id), voice(row.speaker_id)),
      detail: (row) =>
        el(
          'div',
          { class: 'result-detail-body' },
          pairedText(ctx, row, data.source_language, data.target_language),
          segmentPlayer(ctx.state.preview_video, '听原文', row.start, row.end),
          action(ctx, 'translation', '修改这句译文', selection(row))
        )
    })
  );
}

async function synthesized(ctx) {
  const data = await ctx.read('dialogue'),
    rows = data.utterances || [];
  const full = ctx.file(data.target_speech_path);
  return panel(
    '生成的配音',
    facts([
      ['已配音', data.counts?.translated],
      ['保留原声', data.counts?.preserve_original],
      ['目标语种', lang(ctx, data.target_language)]
    ]),
    full ? heading('整段译音') : null,
    media(full, '整段译音'),
    reviewList(rows, {
      label: '配音台词或人物',
      empty: '没有台词记录。',
      title: (row) => row.target_text || sourceText(row),
      meta: (row) =>
        join(
          timeRange(row.start, row.end),
          person(row.person_id) || voice(row.speaker_id),
          row.status === 'preserve_original' ? '保留原声' : ''
        ),
      find: (row) =>
        join(row.id, row.text, row.target_text, person(row.person_id), voice(row.speaker_id)),
      detail(row) {
        const aligned = ctx.file(row.tts_aligned_path);
        const reference = data.voice_references?.[row.reference_speaker_id || row.speaker_id];
        const referenceAudio = ctx.file(reference?.path);
        return el(
          'div',
          { class: 'result-detail-body' },
          pairedText(ctx, row, data.source_language, data.target_language),
          facts([
            ['画面人物', person(row.person_id)],
            ['配音时段', timeRange(row.start, row.end)],
            ['自然时长', duration(row.tts_natural_duration ?? row.tts_duration)],
            [
              '实际语速',
              Number.isFinite(row.tempo_ratio) ? `${Number(row.tempo_ratio.toFixed(2))}×` : null
            ]
          ]),
          aligned
            ? media(aligned, '试听这句最终配音')
            : row.status === 'translated'
              ? segmentPlayer(full, '试听这句译音', row.start, row.end)
              : null,
          referenceAudio
            ? el(
                'details',
                { class: 'result-word-details' },
                el('summary', { text: '试听克隆所用的原声' }),
                media(referenceAudio, '音色克隆参考'),
                reference.text ? note(reference.text) : null
              )
            : null,
          action(ctx, 'translation', '改这句译文', selection(row)),
          action(ctx, 'dialogue', '校正说话人与时间', selection(row))
        );
      }
    })
  );
}

async function mixed(ctx) {
  const data = await ctx.read('mix'),
    metadata = data.metadata || {};
  const main = ctx.file(data.mixed_audio_path),
    background = ctx.file(data.source_background_path),
    speech = ctx.file(data.target_speech_path);
  return panel(
    '混音试听',
    heading('最终混音'),
    media(main, '最终混音'),
    facts([
      ['时长', duration(data.duration)],
      ['替换对白', metadata.accepted_replacement_ids?.length],
      ['保留原语种对白', metadata.preserved_target_language_ids?.length]
    ]),
    background ? heading('背景音') : null,
    media(background, '用于混音的背景'),
    speech ? heading('对白音轨') : null,
    media(speech, '用于混音的对白'),
    action(ctx, 'dialogue', '校正对白时间与说话人'),
    action(ctx, 'translation', '修改译文再配音')
  );
}

const reasons = {
  no_target_match: '未匹配到目标台词',
  unbound_speaker: '说话人未绑定',
  missing_core_face_track: '缺少覆盖台词的人脸轨迹',
  unresolved_speaker_audio_translated: '已配音，画面说话人待确认',
  no_safe_edit_interval: '没有可编辑的画面时段',
  no_safe_continuous_track: '人脸轨迹不连续',
  protected_dialogue_overlap: '与其他对白重叠',
  preserve_original_audio: '保留原声',
  target_language: '原句已是目标语种'
};

async function lipJobs(ctx) {
  const rendered = ctx.node.type === 'TBDub';
  const doc = await ctx.read(rendered ? 'render' : 'plan'),
    jobs = doc.jobs || [];
  const source = ctx.state.preview_video || ctx.file(doc.source_video);
  const nativePlan = rendered ? await ctx.load(ctx.state.inputs.plan) : doc;
  const plan = await ctx.related(nativePlan?.source_plan);
  const title = (j) => join(person(j.person_id) || '画面人物待确认', shot(j.shot_id));
  const mode = (j) =>
    j.action === 'audio_only'
      ? '仅音频'
      : rendered
        ? j.status === 'complete'
          ? '口型已生成'
          : '等待生成'
        : '口型编辑';
  return panel(
    rendered ? '口型生成结果' : '将编辑的口型片段',
    facts([
      ['口型片段', jobs.filter((j) => j.action === 'tbdub').length],
      ['仅音频', jobs.filter((j) => j.action === 'audio_only').length]
    ]),
    reviewList(jobs, {
      label: '人物、台词或镜头',
      empty: '没有口型任务。',
      title: (j) => j.target_text || j.source_text || title(j),
      meta: (j) => join(title(j), shotWindow(j, doc.fps), mode(j)),
      find: (j) => join(j.id, j.person_id, title(j), j.source_text, j.target_text, mode(j)),
      detail(j) {
        const sample = ctx.state.render_previews?.[j.id];
        const records = j.roi_records || [];
        const roi = sample
          ? records.find((r) => r.frame === sample.frame_index)
          : records[Math.floor(records.length / 2)];
        const t = (sample?.frame_index ?? roi?.frame ?? j.start_frame) / doc.fps;
        const frame = sample?.source_frame_url || (source && ctx.frameURL(source, t));
        const paired = sample?.frame?.url && frame && plan?.width && plan?.height;
        const before = frameWithBox(
          frame,
          plan?.width,
          plan?.height,
          roi?.bbox,
          rendered ? '原片 · 绿色框为模型处理区域' : `计划处理区域 · ${clock(t)}`
        );
        const after = sample?.frame?.url
          ? el(
              'figure',
              { class: 'result-frame' },
              el('img', { src: sample.frame.url, alt: '口型生成结果', loading: 'lazy' }),
              el('figcaption', { text: '生成后 · 同一帧' })
            )
          : null;
        return el(
          'div',
          { class: 'result-detail-body' },
          el('div', { class: paired ? 'result-frames-pair' : 'result-frames' }, before, after),
          rendered && j.action === 'tbdub' && j.status === 'complete' && !after
            ? note('这次运行的生成帧预览不可用，可在输出节点查看保存的成片。') : null,
          facts([
            ['处理方式', mode(j)],
            ['人物', person(j.person_id)],
            ['模型窗口', shotWindow(j, doc.fps)],
            ['仅音频原因', j.action === 'audio_only' ? reasons[j.reason] || '本段保留原画面' : null],
            ['生成帧数', j.frames_rendered]
          ]),
          el('p', { class: 'result-original', text: j.target_text || j.source_text || '' }),
          j.drive_audio_path && ctx.file(j.drive_audio_path)
            ? media(ctx.file(j.drive_audio_path), '驱动这段口型的声音')
            : null,
          action(ctx, 'dialogue', '核对这段说话人', {
            id: j.utterance_id,
            time: t,
            personId: j.person_id
          }),
          action(ctx, 'faces', '校正人脸区域', { time: t, personId: j.person_id })
        );
      }
    })
  );
}

async function composed(ctx) {
  const doc = await ctx.read('report') || {},
    video = ctx.state.outputs.video;
  const comparison = ctx.state.comparison_video;
  return panel(
    '最终配音视频',
    media(video, '最终配音视频'),
    facts([
      ['时长', duration(doc.duration)],
      ['帧数', doc.frames],
      ['帧率', doc.fps ? `${doc.fps} fps` : null],
      ['口型', doc.audio_only === true ? '全片保留原画面' : null]
    ]),
    video ? el('a', {
      class: 'button result-download',
      href: video.url,
      download: '配音视频.mp4',
      text: '下载成片'
    }) : note('这次运行的成片文件不可用，可重新运行输出节点。'),
    comparison ? heading('原片与成片对照') : null,
    media(comparison, '原片与成片对照'),
    action(ctx, 'translation', '校正译文'),
    action(ctx, 'dialogue', '核对人物与台词')
  );
}

const outputViews = {
  SourceVideo: sourceVideo,
  Prepare: prepared,
  Recognition: recognition,
  Faces: detectedFaces,
  Separation: separated,
  RefineSeparation: separated,
  Translation: translated,
  TranslationEdit: translated,
  TTS: synthesized,
  AudioMix: mixed,
  LipSyncPlan: lipJobs,
  TBDub: lipJobs,
  Compose: composed
};
