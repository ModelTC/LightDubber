import { portLabel } from './review-navigation.js';
import { faceThumbnail, person } from './output-layout.js';
import { el, uid, portColor, statusText, isEditingTarget } from './dom.js';
import { icon, nodeIcon } from './icons.js';
import { NodePicker } from './canvas-picker.js';

const NS = 'http://www.w3.org/2000/svg';
const DEFAULT_HINT = '滚轮缩放 · 空格拖动平移 · Shift 框选 · 双击节点查看详情';

export class GraphCanvas {
  constructor(container, catalog, callbacks) {
    this.container = container;
    this.scene = container.querySelector('#scene');
    this.nodesEl = container.querySelector('#nodes');
    this.edgesEl = container.querySelector('#edges');
    this.catalog = catalog;
    this.callbacks = callbacks;
    this.graph = { nodes: [], edges: [] };
    this.view = { x: 50, y: 110, zoom: 1 };
    this.selected = null;
    this.selectedIds = new Set();
    this.selectedEdge = null;
    this.elements = new Map();
    this.results = {};
    this.locked = false;
    this.spacePressed = false;
    container.addEventListener('pointerdown', (event) => this.pointerDown(event));
    container.addEventListener('pointermove', (event) => {
      if (this.draft && !this.cancelGesture) {
        this.draft.to = this.point(event.clientX, event.clientY);
        this.drawEdges();
      }
    });
    container.addEventListener('wheel', (event) => this.wheel(event), { passive: false });
    container.addEventListener('keydown', (event) => this.keyDown(event));
    container.addEventListener('focusin', (event) => {
      if (event.target.closest('.node') && event.target.matches(':focus-visible')) {
        this.revealKeyboardTarget(event.target);
      }
    });
    container.addEventListener('keyup', (event) => {
      if (event.code === 'Space') this.releasePanKey();
    });
    window.addEventListener('keyup', (event) => {
      if (event.code === 'Space') this.releasePanKey();
    });
    window.addEventListener('blur', () => {
      this.releasePanKey();
      this.cancelGesture?.();
      this.clearConnection();
    });
    container.addEventListener('dblclick', (event) => {
      if (event.target.closest('button,input,textarea,select')) return;
      const n = event.target.closest('.node');
      if (n) this.callbacks.inspect(n.dataset.id);
      else if (!event.target.closest('.edge')) this.openPicker(event);
    });
    container.addEventListener('dragover', (event) => {
      if (event.dataTransfer.types.includes('application/lightdubber-node')) {
        event.preventDefault();
        event.dataTransfer.dropEffect = 'copy';
      }
    });
    container.addEventListener('drop', (event) => {
      const type = event.dataTransfer.getData('application/lightdubber-node');
      if (!type) return;
      event.preventDefault();
      this.callbacks.add(type, this.point(event.clientX, event.clientY));
    });
    new ResizeObserver(() => {
      this.drawEdges();
      this.picker?.reposition();
    }).observe(container);
    document.getElementById('fit-selection')?.addEventListener('click', () => this.fit(true));
    document.getElementById('delete-selection')?.addEventListener('click', () => this.removeSelection());
    this.transform();
    this.updateSelection();
  }
  get locked() {
    return this._locked;
  }
  set locked(value) {
    this._locked = value;
    const deletion = document.getElementById('delete-selection');
    if (deletion) deletion.disabled = value;
    if (value) {
      this.cancelGesture?.();
      this.clearConnection();
      this.closePicker();
    }
  }
  setGraph(graph) {
    this.cancelGesture?.();
    this.clearConnection();
    this.closePicker();
    this.graph = graph;
    this.selected = null;
    this.selectedIds.clear();
    this.selectedEdge = null;
    this.render();
  }
  setResults(results) {
    this.results = results || {};
    for (const node of this.graph.nodes) this.updateNodeState(node);
  }
  point(x, y) {
    const rect = this.container.getBoundingClientRect();
    return {
      x: (x - rect.left - this.view.x) / this.view.zoom,
      y: (y - rect.top - this.view.y) / this.view.zoom
    };
  }
  center() {
    const r = this.container.getBoundingClientRect();
    return this.point(r.left + r.width / 2, r.top + r.height / 2);
  }
  revealKeyboardTarget(target) {
    const area = this.container.getBoundingClientRect();
    const bounds = target.getBoundingClientRect();
    const dx =
      bounds.left < area.left + 24
        ? area.left + 24 - bounds.left
        : Math.min(0, area.right - 24 - bounds.right);
    const dy =
      bounds.top < area.top + 85
        ? area.top + 85 - bounds.top
        : Math.min(0, area.bottom - 75 - bounds.bottom);
    if (!dx && !dy) return;
    this.view.x += dx;
    this.view.y += dy;
    this.transform();
  }
  transform() {
    const { x, y, zoom } = this.view;
    this.scene.style.transform = `translate(${x}px,${y}px) scale(${zoom})`;
    this.container.style.backgroundSize = `${Math.max(16, 24 * zoom)}px ${Math.max(16, 24 * zoom)}px`;
    this.container.style.backgroundPosition = `${x}px ${y}px`;
    this.callbacks.zoom?.(zoom);
  }
  zoom(factor, cx, cy) {
    const r = this.container.getBoundingClientRect();
    const x = cx ?? r.left + r.width / 2,
      y = cy ?? r.top + r.height / 2;
    const at = this.point(x, y);
    this.view.zoom = Math.max(0.18, Math.min(2.2, this.view.zoom * factor));
    this.view.x = x - r.left - at.x * this.view.zoom;
    this.view.y = y - r.top - at.y * this.view.zoom;
    this.transform();
  }
  fit(selectionOnly = false) {
    const nodes =
      selectionOnly && this.selectedIds.size
        ? this.graph.nodes.filter((node) => this.selectedIds.has(node.id))
        : this.graph.nodes;
    if (!nodes.length) {
      this.view = { x: 40, y: 100, zoom: 1 };
      this.transform();
      return;
    }
    const rect = this.container.getBoundingClientRect();
    const left = Math.min(...nodes.map((n) => n.position.x)),
      top = Math.min(...nodes.map((n) => n.position.y));
    const right = Math.max(
        ...nodes.map((n) => n.position.x + (this.elements.get(n.id)?.offsetWidth || 232))
      ),
      bottom = Math.max(
        ...nodes.map((n) => n.position.y + (this.elements.get(n.id)?.offsetHeight || 210))
      );
    const width = right - left,
      height = bottom - top;
    const zoom = Math.max(
      0.18,
      Math.min(1, (rect.width - 95) / Math.max(width, 1), (rect.height - 160) / Math.max(height, 1))
    );
    this.view = {
      zoom,
      x: (rect.width - width * zoom) / 2 - left * zoom,
      y: 85 + (rect.height - 160 - height * zoom) / 2 - top * zoom
    };
    this.transform();
  }
  select(id, edge = false) {
    this.selected = edge ? null : id;
    this.selectedIds = new Set(!edge && id ? [id] : []);
    this.selectedEdge = edge ? id : null;
    this.updateSelection();
    this.drawEdges();
    this.callbacks.select?.(this.selected);
  }
  updateSelection() {
    for (const [id, node] of this.elements) {
      node.classList.toggle('selected', this.selectedIds.has(id));
    }
    const count = this.selectedIds.size;
    const edge = this.graph.edges.find((item) => item.id === this.selectedEdge);
    const selection = document.getElementById('canvas-selection');
    const label = document.getElementById('selection-label');
    if (selection) selection.hidden = !count && !edge;
    if (label)
      label.textContent = edge ? `${edge.source_port} → ${edge.target_port}` : `已选 ${count} 个节点`;
    const fit = document.getElementById('fit-selection');
    if (fit) fit.hidden = !count;
    this.updateHint();
  }
  updateHint() {
    const hint = document.getElementById('canvas-hint');
    if (!hint) return;
    hint.textContent = this.draft
      ? `连接 ${this.draft.type}：点击高亮端口 · Esc 取消`
      : this.selectedIds.size > 1
        ? '拖动任一标题移动整组 · . 聚焦选中 · Delete 删除'
        : this.selectedEdge
          ? '已选连线 · Delete 删除 · 重新连接输入可替换原连线'
          : DEFAULT_HINT;
  }
  wheel(event) {
    if (isEditingTarget(event.target) || event.target.closest('.node-picker')) return;
    this.closePicker();
    event.preventDefault();
    if (event.shiftKey && !event.ctrlKey && !event.metaKey) {
      this.view.x -= event.deltaX || event.deltaY;
      this.view.y -= event.deltaX ? event.deltaY : 0;
      this.transform();
    } else this.zoom(Math.exp(-event.deltaY * 0.0025), event.clientX, event.clientY);
  }
  releasePanKey() {
    this.spacePressed = false;
    this.container.classList.remove('pan-ready');
  }
  openPicker(event) {
    if (this.locked) return;
    this.closePicker();
    this.clearConnection();
    const rect = this.container.getBoundingClientRect();
    this.picker = new NodePicker({
      container: this.container,
      catalog: this.catalog,
      position: this.point(event.clientX, event.clientY),
      anchor: { x: event.clientX - rect.left, y: event.clientY - rect.top },
      onAdd: (type, position) => {
        this.closePicker();
        this.callbacks.add(type, position);
      },
      onClose: (focusCanvas) => this.closePicker(focusCanvas)
    });
  }
  closePicker(focusCanvas = false) {
    if (!this.picker) return;
    this.picker.dispose();
    this.picker = null;
    if (focusCanvas) this.container.focus({ preventScroll: true });
  }
  keyDown(event) {
    if (isEditingTarget(event.target) || document.querySelector('dialog[open]')) return;
    const mod = event.ctrlKey || event.metaKey;
    const port = event.target.closest('.port');
    if (event.key === 'Escape' && (this.cancelGesture || this.draft)) {
      event.preventDefault();
      this.cancelGesture?.();
      this.clearConnection();
    } else if (port && ['Enter', ' '].includes(event.key)) {
      event.preventDefault();
      if (this.locked || event.repeat) return;
      if (this.draft) this.connect(port);
      else this.startConnection(port);
    } else if (event.code === 'Space' && !event.target.closest('button')) {
      event.preventDefault();
      this.spacePressed = true;
      this.container.classList.add('pan-ready');
    } else if (mod && event.key.toLowerCase() === 'a') {
      event.preventDefault();
      this.selectedIds = new Set(this.graph.nodes.map((node) => node.id));
      this.selected = this.selectedIds.size === 1 ? [...this.selectedIds][0] : null;
      this.selectedEdge = null;
      this.updateSelection();
      this.drawEdges();
      this.callbacks.select?.(this.selected);
    } else if (!mod && event.key === '.') {
      event.preventDefault();
      this.fit(true);
    } else if (!mod && event.key === 'Home') {
      event.preventDefault();
      this.fit();
    } else if (!mod && ['+', '=', '-', '0'].includes(event.key)) {
      event.preventDefault();
      this.zoom(event.key === '0' ? 1 / this.view.zoom : event.key === '-' ? 1 / 1.2 : 1.2);
    }
  }
  render() {
    this.nodesEl.replaceChildren();
    this.elements.clear();
    for (const node of this.graph.nodes) {
      const card = this.renderNode(node);
      this.elements.set(node.id, card);
      this.nodesEl.append(card);
    }
    document.getElementById('empty-canvas').hidden = Boolean(this.graph.nodes.length);
    this.updateSelection();
    requestAnimationFrame(() => this.drawEdges());
  }
  renderNode(node) {
    const schema = this.catalog.get(node.type);
    const card = el('article', { class: 'node', tabIndex: 0, 'aria-label': schema?.title || node.type });
    card.dataset.id = node.id;
    card.style.left = `${node.position.x}px`;
    card.style.top = `${node.position.y}px`;
    const color = portColor(schema?.outputs?.[0]?.type || node.type);
    card.style.setProperty('--node-color', color);
    const header = el(
      'div',
      { class: 'node-header' },
      el('span', { class: 'node-symbol' }, icon(nodeIcon(schema || node))),
      el('strong', { text: schema?.title || node.type }),
      el('span', { class: 'node-status' })
    );
    card.append(header);
    const ports = el('div', { class: 'ports-row' });
    for (const direction of ['input', 'output']) {
      const side = el('div', { class: 'ports-side' });
      for (const p of schema?.[direction === 'input' ? 'inputs' : 'outputs'] || []) {
        const connected = this.graph.edges.some((e) =>
          direction === 'input'
            ? e.target === node.id && e.target_port === p.name
            : e.source === node.id && e.source_port === p.name
        );
        const port = el(
          'button',
          {
            class: `port ${direction}${connected ? ' connected' : ''}`,
            title: `${portLabel(p)} · ${direction === 'input' ? '输入' : '输出'}`,
            type: 'button'
          },
          el('i', { class: 'port-dot' }),
          el('span', { text: portLabel(p) })
        );
        port.dataset.port = p.name;
        port.dataset.direction = direction;
        port.dataset.type = p.type;
        port.style.setProperty('--port-color', portColor(p.type));
        side.append(port);
      }
      ports.append(side);
    }
    const summary = el('div', { class: 'node-summary', text: this.summary(node, schema) });
    const sample = el('div', { class: 'node-binding-sample', hidden: true });
    const details = el('button', {
      type: 'button',
      text: '查看详情',
      on: {
        click: () => {
          this.select(node.id);
          this.callbacks.inspect(node.id);
        }
      }
    });
    card.append(
      ports,
      el(
        'div',
        { class: 'node-body' },
        summary,
        sample,
        el(
          'div',
          { class: 'node-footer' },
          el('span', { class: 'node-state-label', text: '待运行' }),
          details
        )
      )
    );
    card.addEventListener('keydown', (event) => {
      if (event.key === 'Enter' && event.target === card && !event.ctrlKey && !event.metaKey) {
        event.preventDefault();
        this.select(node.id);
        this.callbacks.inspect(node.id);
      }
    });
    this.updateNodeState(node, card);
    return card;
  }
  summary(node, schema) {
    const params = node.params || {};
    if (params.filename) return params.filename;
    if (params.edits?.length) return `${params.edits.length} 处人工修改`;
    const labels = (schema?.parameters || [])
      .filter(
        (p) =>
          !['json', 'boolean'].includes(p.type) &&
          params[p.name] !== undefined &&
          params[p.name] !== '' &&
          !/path|api|key|upload_id/i.test(p.name)
      )
      .slice(0, 2)
      .map((p) => `${p.label || p.name} · ${params[p.name]}`);
    return labels.join(' / ') || schema?.description || '连接输入，运行节点';
  }
  updateNodeState(node, card = this.elements.get(node.id)) {
    if (!card) return;
    const state = this.results[node.id] || {};
    const status = state.status || 'idle';
    card.classList.toggle('running', status === 'running');
    card.classList.toggle('failed', status === 'failed');
    card.classList.toggle('stale', status === 'stale');
    card.querySelector('.node-status').className = `node-status ${status}`;
    card.querySelector('.node-state-label').textContent = statusText(status);
    const summary = card.querySelector('.node-summary');
    summary.textContent = state.error || state.result_summary || this.summary(node, this.catalog.get(node.type));
    const sample = card.querySelector('.node-binding-sample');
    const binding = state.binding_sample;
    const signature = JSON.stringify(binding || null);
    if (sample.dataset.sample !== signature) {
      sample.dataset.sample = signature;
      sample.replaceChildren();
      sample.hidden = !binding;
      if (binding) {
        sample.title = binding.warning || '';
        sample.classList.toggle('needs-review', Boolean(binding.needs_review));
        const who = person(binding.person) || (binding.binding_mode === 'offscreen' ? '画外音' : '人物待确认');
        if (binding.frame_url) {
          sample.append(binding.bbox
            ? faceThumbnail(binding.frame_url, binding.bbox, binding.width, binding.height, who)
            : el('img', {src:binding.frame_url, loading:'lazy', alt:'这句对白所在的画面'}));
        }
        const voices = binding.speaker?.replace(/\bspeaker_(\d+)\b/g, 'Speaker $1') || '声音待确认';
        sample.append(el('div', {}, el('strong', {text:`${voices} → ${who}`}),
          el('span', {text:binding.text})));
      }
    }
    card.querySelector('.node-footer button').textContent = binding ? '核对谁在说话' : state.outputs ? '查看结果' : '查看详情';
    if (state.error) summary.style.color = '#e7ad9b';
    else summary.style.removeProperty('color');
  }
  // Ports live within nested flex rows; viewport coordinates preserve exact placement.
  actualPortPoint(nodeId, name, direction) {
    const card = this.elements.get(nodeId);
    const port =
      card &&
      [...card.querySelectorAll('.port')].find(
        (p) => p.dataset.port === name && p.dataset.direction === direction
      );
    if (!port) return null;
    const dot = port.querySelector('.port-dot').getBoundingClientRect();
    return this.point(dot.left + dot.width / 2, dot.top + dot.height / 2);
  }
  path(a, b) {
    const curve = Math.max(55, Math.abs(b.x - a.x) * 0.48);
    return `M ${a.x} ${a.y} C ${a.x + curve} ${a.y}, ${b.x - curve} ${b.y}, ${b.x} ${b.y}`;
  }
  drawEdges() {
    this.edgesEl.replaceChildren();
    for (const edge of this.graph.edges) {
      const a = this.actualPortPoint(edge.source, edge.source_port, 'output'),
        b = this.actualPortPoint(edge.target, edge.target_port, 'input');
      if (!a || !b) continue;
      const g = document.createElementNS(NS, 'g');
      const relevant = this.selectedIds.has(edge.source) || this.selectedIds.has(edge.target);
      g.setAttribute(
        'class',
        [
          'edge',
          this.selectedEdge === edge.id ? 'selected' : '',
          relevant ? 'related' : '',
          this.selectedIds.size && !relevant ? 'muted' : ''
        ]
          .filter(Boolean)
          .join(' ')
      );
      g.dataset.id = edge.id;
      const schema = this.catalog.get(this.graph.nodes.find((n) => n.id === edge.source)?.type);
      g.style.setProperty(
        '--edge-color',
        portColor(schema?.outputs?.find((p) => p.name === edge.source_port)?.type)
      );
      for (const cls of ['edge-path', 'edge-hit']) {
        const path = document.createElementNS(NS, 'path');
        path.setAttribute('d', this.path(a, b));
        path.setAttribute('class', cls);
        g.append(path);
      }
      this.edgesEl.append(g);
    }
    if (this.draft) {
      const path = document.createElementNS(NS, 'path');
      path.setAttribute('class', 'edge-draft');
      const a = this.actualPortPoint(this.draft.node, this.draft.port, this.draft.direction);
      if (a)
        path.setAttribute(
          'd',
          this.draft.direction === 'output' ? this.path(a, this.draft.to) : this.path(this.draft.to, a)
        );
      this.edgesEl.append(path);
    }
  }
  pointerDown(event) {
    if (event.button > 1) return;
    const port = event.target.closest('.port');
    const card = event.target.closest('.node');
    const edge = event.target.closest('.edge');
    if (isEditingTarget(event.target)) return;
    if (event.button === 1 || this.spacePressed) {
      event.preventDefault();
      this.container.focus({ preventScroll: true });
      this.beginPan(event);
      return;
    }
    if (port) {
      event.preventDefault();
      port.focus({ preventScroll: true });
      if (this.locked) return;
      if (this.draft) this.connect(port);
      else this.beginConnection(event, port);
      return;
    }
    if (this.draft) this.clearConnection();
    if (edge) {
      event.preventDefault();
      this.container.focus({ preventScroll: true });
      this.select(edge.dataset.id, true);
      return;
    }
    if (card) {
      const id = card.dataset.id;
      if (event.shiftKey || event.ctrlKey || event.metaKey) {
        event.preventDefault();
        this.selectedIds.has(id) ? this.selectedIds.delete(id) : this.selectedIds.add(id);
        this.selected = this.selectedIds.size === 1 ? [...this.selectedIds][0] : null;
        this.selectedEdge = null;
        this.updateSelection();
        this.drawEdges();
        this.callbacks.select?.(this.selected);
        this.container.focus({ preventScroll: true });
        return;
      }
      if (!this.selectedIds.has(id)) this.select(id);
      if (!event.target.closest('button')) card.focus({ preventScroll: true });
      if (event.target.closest('.node-header') && !this.locked) this.beginMove(event);
      return;
    }
    if (event.target.closest('button,input,textarea,select')) return;
    event.preventDefault();
    this.container.focus({ preventScroll: true });
    if (event.shiftKey) this.beginSelection(event);
    else {
      this.select(null);
      this.beginPan(event);
    }
  }
  track(event, move, end) {
    this.cancelGesture?.();
    const pointer = event.pointerId;
    this.container.setPointerCapture(pointer);
    let last = event;
    const onMove = (e) => {
      if (e.pointerId !== pointer) return;
      last = e;
      move(e);
    };
    const finish = (e) => {
      if (e.pointerId !== pointer) return;
      this.container.removeEventListener('pointermove', onMove);
      this.container.removeEventListener('pointerup', finish);
      this.container.removeEventListener('pointercancel', finish);
      this.container.removeEventListener('lostpointercapture', finish);
      this.cancelGesture = null;
      if (this.container.hasPointerCapture(pointer)) this.container.releasePointerCapture(pointer);
      end(e, e.type !== 'pointerup');
    };
    this.cancelGesture = () =>
      finish({
        pointerId: pointer,
        clientX: last.clientX,
        clientY: last.clientY,
        type: 'pointercancel'
      });
    this.container.addEventListener('pointermove', onMove);
    this.container.addEventListener('pointerup', finish);
    this.container.addEventListener('pointercancel', finish);
    this.container.addEventListener('lostpointercapture', finish);
  }
  beginPan(event) {
    const x = event.clientX,
      y = event.clientY,
      base = { ...this.view };
    this.container.classList.add('panning');
    this.track(
      event,
      (e) => {
        this.view.x = base.x + e.clientX - x;
        this.view.y = base.y + e.clientY - y;
        this.transform();
      },
      () => this.container.classList.remove('panning')
    );
  }
  beginMove(event) {
    event.preventDefault();
    const moving = this.graph.nodes.filter((node) => this.selectedIds.has(node.id));
    const positions = new Map(moving.map((node) => [node.id, { ...node.position }]));
    const x = event.clientX,
      y = event.clientY;
    let changed = false;
    this.container.classList.add('moving-nodes');
    this.track(
      event,
      (e) => {
        const dx = (e.clientX - x) / this.view.zoom,
          dy = (e.clientY - y) / this.view.zoom;
        if (!changed && Math.hypot(e.clientX - x, e.clientY - y) < 3) return;
        changed = true;
        for (const node of moving) {
          const initial = positions.get(node.id);
          node.position = { x: Math.round(initial.x + dx), y: Math.round(initial.y + dy) };
          this.positionNode(node);
        }
        this.drawEdges();
      },
      (_, canceled) => {
        this.container.classList.remove('moving-nodes');
        if (canceled) {
          for (const node of moving) {
            node.position = positions.get(node.id);
            this.positionNode(node);
          }
          this.drawEdges();
        } else if (changed) this.callbacks.change();
      }
    );
  }
  positionNode(node) {
    const card = this.elements.get(node.id);
    card.style.left = `${node.position.x}px`;
    card.style.top = `${node.position.y}px`;
  }
  beginSelection(event) {
    const start = this.point(event.clientX, event.clientY);
    const previous = new Set(this.selectedIds);
    const marquee = el('div', { class: 'selection-box' });
    this.scene.append(marquee);
    this.container.classList.add('selecting-nodes');
    this.track(
      event,
      (e) => {
        const end = this.point(e.clientX, e.clientY);
        const left = Math.min(start.x, end.x),
          top = Math.min(start.y, end.y);
        const right = Math.max(start.x, end.x),
          bottom = Math.max(start.y, end.y);
        Object.assign(marquee.style, {
          left: `${left}px`,
          top: `${top}px`,
          width: `${right - left}px`,
          height: `${bottom - top}px`
        });
        this.selectedIds = new Set(previous);
        for (const node of this.graph.nodes) {
          const card = this.elements.get(node.id);
          if (
            node.position.x < right &&
            node.position.x + card.offsetWidth > left &&
            node.position.y < bottom &&
            node.position.y + card.offsetHeight > top
          ) {
            this.selectedIds.add(node.id);
          }
        }
        this.selectedEdge = null;
        this.updateSelection();
        this.drawEdges();
      },
      (_, canceled) => {
        marquee.remove();
        this.container.classList.remove('selecting-nodes');
        if (canceled) this.selectedIds = previous;
        this.selected = this.selectedIds.size === 1 ? [...this.selectedIds][0] : null;
        this.updateSelection();
        this.drawEdges();
        this.callbacks.select?.(this.selected);
      }
    );
  }
  startConnection(port) {
    const direction = port.dataset.direction;
    this.draft = {
      node: port.closest('.node').dataset.id,
      port: port.dataset.port,
      type: port.dataset.type,
      direction,
      to: this.actualPortPoint(port.closest('.node').dataset.id, port.dataset.port, direction)
    };
    for (const p of this.nodesEl.querySelectorAll('.port')) {
      const valid = this.compatiblePort(p);
      p.classList.toggle('connecting', p === port);
      p.classList.toggle('connectable', valid);
      p.classList.toggle('incompatible', p.dataset.direction !== direction && !valid);
    }
    this.updateHint();
    this.drawEdges();
  }
  compatiblePort(port) {
    return (
      port &&
      port.dataset.direction !== this.draft.direction &&
      port.dataset.type === this.draft.type &&
      port.closest('.node').dataset.id !== this.draft.node
    );
  }
  clearConnection() {
    this.draft = null;
    for (const port of this.nodesEl.querySelectorAll('.port')) {
      port.classList.remove('connectable', 'incompatible', 'connecting');
    }
    this.updateHint();
    this.drawEdges();
  }
  connect(port) {
    const draft = this.draft;
    if (!this.compatiblePort(port)) {
      const same =
        port && port.closest('.node').dataset.id === draft.node && port.dataset.port === draft.port;
      if (port && !same) this.callbacks.error(`请选择其他节点的同类型 ${draft.type} 端口。`);
      this.clearConnection();
      return;
    }
    const other = { node: port.closest('.node').dataset.id, port: port.dataset.port };
    const source = draft.direction === 'output' ? draft : other;
    const dest = draft.direction === 'input' ? draft : other;
    const edge = {
      id: uid(),
      source: source.node,
      source_port: source.port,
      target: dest.node,
      target_port: dest.port
    };
    this.clearConnection();
    if (this.createsCycle(edge)) {
      this.callbacks.error('这条连接会形成循环，请调整节点顺序。');
      return;
    }
    const existing = this.graph.edges.find(
      (item) => item.target === edge.target && item.target_port === edge.target_port
    );
    if (existing?.source === edge.source && existing.source_port === edge.source_port) return;
    this.graph.edges = this.graph.edges.filter((item) => item !== existing);
    this.graph.edges.push(edge);
    this.callbacks.change();
    this.render();
    this.select(dest.node);
    this.container.focus({ preventScroll: true });
  }
  beginConnection(event, port) {
    this.startConnection(port);
    let moved = false;
    this.track(
      event,
      (e) => {
        moved ||= Math.hypot(e.clientX - event.clientX, e.clientY - event.clientY) >= 3;
        this.draft.to = this.point(e.clientX, e.clientY);
        this.drawEdges();
      },
      (e, canceled) => {
        if (canceled) {
          this.clearConnection();
          return;
        }
        if (!moved) return;
        const target = document.elementFromPoint(e.clientX, e.clientY)?.closest('.port');
        this.connect(target);
      }
    );
  }
  createsCycle(edge) {
    const seen = new Set();
    const visit = (id) => {
      if (id === edge.source) return true;
      if (seen.has(id)) return false;
      seen.add(id);
      return this.graph.edges.filter((e) => e.source === id).some((e) => visit(e.target));
    };
    return visit(edge.target);
  }
  removeSelection() {
    if (this.locked) return;
    this.cancelGesture?.();
    this.clearConnection();
    if (this.selectedIds.size) {
      this.graph.nodes = this.graph.nodes.filter((n) => !this.selectedIds.has(n.id));
      this.graph.edges = this.graph.edges.filter(
        (e) => !this.selectedIds.has(e.source) && !this.selectedIds.has(e.target)
      );
      for (const id of this.selectedIds) this.callbacks.removed?.(id);
    } else if (this.selectedEdge)
      this.graph.edges = this.graph.edges.filter((e) => e.id !== this.selectedEdge);
    else return;
    this.select(null);
    this.render();
    this.callbacks.change();
  }
}
