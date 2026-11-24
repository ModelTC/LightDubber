// Graph positions and wire IDs do not affect the data a node receives.
function ordered(value) {
  if (Array.isArray(value)) return value.map(ordered);
  if (value === null || typeof value !== 'object') return value;
  return Object.fromEntries(Object.keys(value).sort().map(key => [key, ordered(value[key])]));
}

function nodeInputs(graph) {
  const ports = new Map(graph.nodes.map(node => [node.id, {}]));
  for (const edge of graph.edges) ports.get(edge.target)[edge.target_port] = [edge.source, edge.source_port];
  return new Map(graph.nodes.map(node => [node.id, JSON.stringify(ordered([node.type, node.params || {}, ports.get(node.id)]))]));
}

export function staleNodes(graph, executed) {
  const stale = new Set();
  if (!executed) return stale;
  const previous = nodeInputs(executed);
  const outgoing = new Map(graph.nodes.map(node => [node.id, []]));
  for (const edge of graph.edges) outgoing.get(edge.source).push(edge.target);
  for (const [id, signature] of nodeInputs(graph)) {
    if (signature !== previous.get(id)) stale.add(id);
  }
  for (const id of stale) {
    for (const child of outgoing.get(id)) stale.add(child);
  }
  return stale;
}

export function continuationOptions(catalog, schema) {
  const options = [];
  for (const output of schema.outputs) {
    for (const next of catalog.values()) {
      if (next.inputs.length === 1 && next.outputs.length === 1 &&
          next.inputs[0].type === output.type && next.outputs[0].type === output.type) {
        options.push({ output, schema: next });
      }
    }
  }
  return options;
}

// Insert once at an output port, preserving every other branch and edge ID.
export function insertContinuation(graph, sourceId, sourcePort, schema, nodeId, edgeId) {
  const source = graph.nodes.find(node => node.id === sourceId);
  const position = { x: source.position.x + 280, y: source.position.y };
  while (graph.nodes.some(node => Math.abs(node.position.x - position.x) < 260 &&
    Math.abs(node.position.y - position.y) < 200)) position.y += 220;
  const node = {
    id: nodeId, type: schema.type, position,
    params: Object.fromEntries((schema.parameters || []).map(field => [field.name, structuredClone(field.default)]))
  };
  let downstream = 0;
  const edges = graph.edges.map(edge => {
    if (edge.source !== sourceId || edge.source_port !== sourcePort) return edge;
    downstream++;
    return { ...edge, source: node.id, source_port: schema.outputs[0].name };
  });
  edges.push({ id: edgeId, source: sourceId, source_port: sourcePort,
    target: node.id, target_port: schema.inputs[0].name });
  return { graph: { ...graph, nodes: [...graph.nodes, node], edges }, node, downstream };
}

// Store committed edits only. Large imported workflows get a shorter undo history.
export class GraphHistory {
  reset(name, graph) {
    this.entries = [JSON.stringify({ name, graph })];
    this.index = 0;
    this.size = this.entries[0].length;
  }
  record(name, graph) {
    const next = JSON.stringify({ name, graph });
    if (this.entries[this.index] === next) return;
    for (const discarded of this.entries.splice(this.index + 1)) this.size -= discarded.length;
    this.entries.push(next);
    this.size += next.length;
    while (this.entries.length > 1 && (this.entries.length > 51 || this.size > 8 * 1024 ** 2)) {
      this.size -= this.entries.shift().length;
    }
    this.index = this.entries.length - 1;
  }
  canMove(step) {
    return Boolean(this.entries?.[this.index + step]);
  }
  move(step) {
    if (!this.canMove(step)) return null;
    this.index += step;
    return JSON.parse(this.entries[this.index]);
  }
}
