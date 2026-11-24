function firstOnEachBranch(graph, origin, direction, match) {
  const byId = new Map(graph.nodes.map((node) => [node.id, node]));
  const links = new Map();
  for (const { source, target } of graph.edges) {
    const [from, to] = direction === 'upstream' ? [target, source] : [source, target];
    if (!links.has(from)) links.set(from, []);
    links.get(from).push(to);
  }
  const pending = [origin];
  const seen = new Set([origin.id]);
  const hits = [];
  for (let i = 0; i < pending.length; i++) {
    const node = pending[i];
    if (match(node)) {
      hits.push(node);
      continue;
    }
    for (const id of links.get(node.id) || []) {
      if (!seen.has(id)) {
        seen.add(id);
        pending.push(byId.get(id));
      }
    }
  }
  return hits;
}

export function correctionTargets(graph, catalog, origin, kind) {
  if (kind === 'parameters') return [{ node: origin }];
  const editor = [...catalog.values()].find((schema) => schema.editor === kind);
  if (!editor) return [];
  const inputType = editor.inputs[0].type;
  const output = (node) => catalog.get(node.type).outputs.find((port) => port.type === inputType);
  const isEditor = (node) => node.type === editor.type;
  // Once a plan exists, its corrections follow that output. Media consumers
  // (e.g. mixed audio) lead back to the editors that produced their inputs.
  const directions = output(origin) ? ['downstream', 'upstream'] : ['upstream', 'downstream'];
  for (const direction of directions) {
    const hits = firstOnEachBranch(graph, origin, direction, isEditor);
    if (hits.length) return hits.map((node) => ({ node }));
  }
  for (const direction of directions) {
    const producers = firstOnEachBranch(graph, origin, direction, (node) => Boolean(output(node)));
    if (producers.length) return producers.map((after) => ({ after, port: output(after).name, editor }));
  }
  return [];
}

export function selectedUtterance(document, selection = {}) {
  const rows = document?.utterances || [];
  const exact = selection.id && rows.find((row) => row.id === selection.id);
  if (exact) return exact.id;
  const { id, start, end, time = start } = selection;
  if (id == null && start == null && end == null && time == null) return undefined;
  if (Number.isFinite(start) && Number.isFinite(end)) {
    if (end <= start) return null;
    // Recognition and the final plan can split, merge or retime a sentence.
    const tolerance = Number.EPSILON * Math.max(1, Math.abs(start), Math.abs(end)) * 8;
    let largest = 0;
    let best = null;
    for (const row of rows) {
      const overlap = Math.min(end, row.end) - Math.max(start, row.start);
      if (overlap <= 0) continue;
      if (overlap > largest + tolerance) {
        largest = overlap;
        best = row.id;
      } else if (Math.abs(overlap - largest) <= tolerance) {
        best = null;
      }
    }
    return best;
  }
  const hits = rows.filter((row) => row.start <= time && time < row.end);
  return hits.length === 1 ? hits[0].id : null;
}

const typeLabels = {
  VIDEO: '视频',
  MEDIA: '音视频',
  RECOGNITION: '识别结果',
  FACES: '人脸轨迹',
  PLAN: '人物与对白',
  AUDIO: '分离音轨',
  TRANSLATION: '译文',
  DIALOGUE: '配音',
  MIX: '混音',
  RENDER_PLAN: '口型方案',
  RENDER: '口型片段',
  REPORT: '成片信息'
};

export function portLabel(port) {
  return port.label || typeLabels[port.type] || port.name;
}
