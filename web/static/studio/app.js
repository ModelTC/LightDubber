import { api } from './api.js';
import { GraphCanvas } from './canvas.js';
import { Inspector } from './inspector.js';
import { GraphHistory, staleNodes, insertContinuation } from './graph-state.js';
import { correctionTargets } from './review-navigation.js';
import { applyPatch } from './editors.js';
import {
  el,
  $,
  uid,
  clone,
  toast,
  portColor,
  statusText,
  isEditingTarget
} from './dom.js';
import { icon, nodeIcon, fillIcons } from './icons.js';

class Studio {
  constructor() {
    this.catalog = new Map();
    this.graph = { nodes: [], edges: [] };
    this.workflow = null;
    this.template = null;
    this.runState = null;
    this.runGraph = null;
    this.stale = new Set();
    this.history = new GraphHistory();
    this.nodeDetails = new Map();
    this.running = false;
    this.dirty = false;
    this.editVersion = 0;
    this.saving = false;
    this.transitioning = false;
    this.pendingInput = false;
    this.uploads = new Map();
    this.languageLabels = new Map();
    this.limits = {};
    this.pollTimer = null;
    this.runGeneration = 0;
  }
  get locked() {
    return this.running || this.saving || this.transitioning || Boolean(this.inspector?.upload);
  }
  commitEdits() {
    if (isEditingTarget(document.activeElement)) document.activeElement.blur();
    const draft = document.querySelector('.speaker-review[data-pending="true"]');
    if (draft) {
      draft.querySelector('[data-review-apply]')?.focus();
      throw new Error('这句有尚未应用的修改。请先应用或取消，再继续。');
    }
    const invalid = document.querySelector('#inspector-content :invalid');
    if (invalid) {
      invalid.reportValidity();
      throw new Error('请先修正标记的输入，再保存或运行。');
    }
    this.pendingInput = false;
  }
  async start() {
    fillIcons();
    this.bind();
    try {
      const bootstrap = await api.bootstrap();
      this.limits = bootstrap.limits || {};
      this.languageLabels = new Map((bootstrap.source_languages || bootstrap.languages || []).map((l) => [l.code, l.label]));
      const catalog = await api.catalog();
      this.catalog = new Map(catalog.nodes.map((n) => [n.type, n]));
      this.template = catalog.template;
      this.renderLibrary();
      this.canvas = new GraphCanvas($('canvas'), this.catalog, {
        change: () => this.changed(),
        inspect: (id) => this.inspector.open(id),
        select: (id) => {
          if (id && this.inspector.nodeId) this.inspector.open(id);
        },
        add: (type, position) => this.addNode(type, position),
        error: (message) => toast(message, true),
        removed: (id) => {
          if (this.inspector.nodeId === id) this.inspector.close();
        },
        zoom: (zoom) => {
          $('zoom-value').textContent = `${Math.round(zoom * 100)}%`;
        }
      });
      this.inspector = new Inspector(this);
      const list = await api.list();
      const rows = list.workflows;
      this.renderWorkflowOptions(rows);
      const review = new URLSearchParams(location.search).get('review');
      const saved = review || localStorage.getItem('lightdubber-studio-workflow');
      if (review && !rows.some(w => w.id === review)) throw new Error('找不到此校对工程');
      const selected = rows.find((w) => w.id === saved) || rows[0];
      if (selected) await this.load(selected.id);
      else await this.create('视频翻译', clone(this.template));
      if (review) {
        const dialogue = new URLSearchParams(location.search).get('edit') === 'dialogue';
        const node = dialogue ? 'dialogue_edit' : 'translation_edit';
        if (this.graph.nodes.some(n => n.id === node)) this.inspector.open(node, 'parameters');
      }
    } catch (error) {
      $('save-status').textContent = '连接失败';
      $('node-library').append(el('div', { class: 'error-box', text: error.message }));
      toast(error.message, true);
    }
  }
  bind() {
    const setLibraryOpen = (open) => {
      document.body.classList.toggle('library-open', open);
      $('toggle-library').setAttribute('aria-expanded', String(open));
    };
    $('toggle-library').addEventListener('click', () => {
      const open = !document.body.classList.contains('library-open');
      setLibraryOpen(open);
      if (open) $('node-search').focus();
    });
    $('library-backdrop').addEventListener('click', () => {
      setLibraryOpen(false);
      $('toggle-library').focus();
    });
    $('node-library').addEventListener('click', (event) => {
      if (event.target.closest('.library-node')) setLibraryOpen(false);
    });
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && document.body.classList.contains('library-open')) {
        event.preventDefault();
        setLibraryOpen(false);
        $('toggle-library').focus();
      }
    });
    $('undo-graph').addEventListener('click', () => this.restoreEdit(-1));
    $('redo-graph').addEventListener('click', () => this.restoreEdit(1));
    $('node-search').addEventListener('input', () => this.renderLibrary());
    $('save-workflow').addEventListener('click', () => this.save().catch((e) => toast(e.message, true)));
    $('new-workflow').addEventListener('click', () =>
      this.create('新工作流', { nodes: [], edges: [] }).catch((e) => toast(e.message, true))
    );
    $('workflow-select').addEventListener('change', () =>
      this.switchWorkflow($('workflow-select').value)
    );
    $('workflow-name').addEventListener('change', () => {
      if (this.workflow) {
        this.workflow.name = $('workflow-name').value.trim() || '未命名工作流';
        this.changed();
      }
    });
    $('run-workflow').addEventListener('click', () => this.run());
    $('cancel-run').addEventListener('click', () => this.cancel());
    $('fit-canvas').addEventListener('click', () => this.canvas?.fit());
    $('fit-bottom').addEventListener('click', () => this.canvas?.fit());
    $('zoom-in').addEventListener('click', () => this.canvas?.zoom(1.15));
    $('zoom-out').addEventListener('click', () => this.canvas?.zoom(1 / 1.15));
    $('zoom-value').addEventListener('click', () => this.canvas?.zoom(1 / this.canvas.view.zoom));
    $('export-workflow').addEventListener('click', () => this.export());
    $('import-workflow').addEventListener('click', () => $('import-file').click());
    $('import-file').addEventListener('change', (event) => this.import(event.target.files[0]));
    $('load-template').addEventListener('click', () => {
      if (this.locked) return;
      this.graph = clone(this.template);
      this.canvas.setGraph(this.graph);
      this.changed();
      requestAnimationFrame(() => this.canvas.fit());
    });
    $('show-help').addEventListener('click', () => $('help-dialog').showModal());
    $('close-help').addEventListener('click', () => $('help-dialog').close());
    document.addEventListener('keydown', (event) => {
      if (event.defaultPrevented || document.querySelector('dialog[open]')) return;
      const mod = event.ctrlKey || event.metaKey;
      if (mod && event.key === 'Enter') {
        event.preventDefault();
        if (event.repeat) return;
        if (event.altKey && this.running) this.cancel();
        else if (!event.altKey) this.run();
        return;
      }
      if (mod && event.key.toLowerCase() === 'o') {
        event.preventDefault();
        if (!this.locked) $('import-file').click();
        return;
      }
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
        event.preventDefault();
        this.save().catch((e) => toast(e.message, true));
        return;
      }
      if (isEditingTarget(event.target)) return;
      if (mod && ['z', 'y'].includes(event.key.toLowerCase())) {
        event.preventDefault();
        this.restoreEdit(event.shiftKey || event.key.toLowerCase() === 'y' ? 1 : -1);
        return;
      }
      if (event.key === 'Delete' || event.key === 'Backspace') {
        event.preventDefault();
        this.removeSelection();
      }
      if (event.key === '/') {
        event.preventDefault();
        $('node-search').focus();
      }
      if (event.key === 'Escape') {
        this.inspector?.close();
        this.canvas?.select(null);
      }
    });
    document.addEventListener('input', (event) => {
      if (event.target.closest('.speaker-review, .node-output-view')) return;
      if (
        event.target.matches(
          '#workflow-name, #inspector-content textarea, #inspector-content input:not([type="file"]):not([type="range"])'
        )
      ) {
        this.pendingInput = true;
        this.update();
      }
    });
    window.addEventListener('beforeunload', (event) => {
      if (this.dirty || this.pendingInput || this.inspector?.upload || document.querySelector('.speaker-review[data-pending="true"]')) {
        event.preventDefault();
        event.returnValue = '';
      }
    });
  }
  renderLibrary() {
    const query = $('node-search').value.trim().toLowerCase();
    const groups = new Map();
    for (const schema of this.catalog.values()) {
      if (query && !`${schema.title} ${schema.type} ${schema.description}`.toLowerCase().includes(query))
        continue;
      if (!groups.has(schema.category)) groups.set(schema.category, []);
      groups.get(schema.category).push(schema);
    }
    const root = $('node-library');
    root.replaceChildren();
    for (const [category, schemas] of groups) {
      const group = el('section', { class: 'library-group' }, el('h2', { text: category }));
      for (const schema of schemas) {
        const button = el(
          'button',
          {
            class: 'library-node',
            type: 'button',
            title: schema.description,
            draggable: true,
            disabled: this.locked
          },
          el('span', { class: 'node-symbol' }, icon(nodeIcon(schema))),
          el('span', { class: 'library-label' }, schema.title, el('small', { text: schema.type })),
          icon('plus')
        );
        button.style.setProperty('--node-color', portColor(schema.outputs[0]?.type || schema.type));
        button.addEventListener('click', () => this.addNode(schema.type));
        button.addEventListener('dragstart', (event) => {
          event.dataTransfer.setData('application/lightdubber-node', schema.type);
          event.dataTransfer.effectAllowed = 'copy';
        });
        group.append(button);
      }
      root.append(group);
    }
    if (!groups.size) root.append(el('p', { class: 'empty-detail', text: '没有匹配的节点' }));
    $('node-count').textContent = String(this.catalog.size);
  }
  renderWorkflowOptions(rows) {
    $('workflow-select').replaceChildren(
      ...rows.map((w) => el('option', { value: w.id, text: w.name }))
    );
    if (this.workflow) $('workflow-select').value = this.workflow.id;
  }
  async refreshList() {
    this.renderWorkflowOptions((await api.list()).workflows);
  }
  async switchWorkflow(id) {
    if (!id || this.locked) return;
    try {
      this.commitEdits();
      this.transitioning = true;
      this.update();
      await this.save();
      await this.load(id);
    } catch (error) {
      toast(error.message, true);
      if (this.workflow) $('workflow-select').value = this.workflow.id;
    } finally {
      this.transitioning = false;
      this.update();
    }
  }
  async load(id) {
    const workflow = await api.get(id);
    clearTimeout(this.pollTimer);
    this.runGeneration++;
    this.workflow = workflow;
    this.graph = clone(workflow.graph);
    this.dirty = false;
    this.pendingInput = false;
    this.running = false;
    this.runState = null;
    this.runGraph = null;
    this.stale.clear();
    this.history.reset(workflow.name, this.graph);
    this.savedEdit = this.history.entries[0];
    this.nodeDetails.clear();
    this.inspector?.close();
    this.canvas.setGraph(this.graph);
    this.canvas.setResults({});
    $('workflow-name').value = workflow.name;
    $('workflow-select').value = id;
    localStorage.setItem('lightdubber-studio-workflow', id);
    const review = new URLSearchParams(location.search).get('review');
    if (review && review !== id) history.replaceState(null, '', location.pathname);
    if (review) {
      const brand = document.querySelector('.brand');
      brand.href = review === id ? '/#review/' + encodeURIComponent(id) : '/studio';
      brand.setAttribute('aria-label', review === id ? '返回校对' : 'LightDubber Studio');
      brand.querySelector('span').innerHTML = review === id ? '返回校对' : 'LightDubber <b>Studio</b>';
    }
    this.update();
    requestAnimationFrame(() => this.canvas.fit());
    if (workflow.latest_run) {
      const run = typeof workflow.latest_run === 'object' ? workflow.latest_run.id : workflow.latest_run;
      try {
        const [state, snapshot] = await Promise.all([api.runState(id, run), api.runGraph(id, run)]);
        if (this.workflow.id !== id) return;
        this.runGraph = snapshot.graph;
        this.acceptRun(state);
        if (this.running) this.poll();
      } catch (error) {
        toast(error.message, true);
      }
    }
  }
  async create(name, graph) {
    if (this.locked) throw new Error('请等待当前操作完成。');
    this.commitEdits();
    this.transitioning = true;
    this.update();
    try {
      await this.save();
      const workflow = await api.create(name, graph);
      await this.refreshList();
      await this.load(workflow.id);
    } finally {
      this.transitioning = false;
      this.update();
    }
  }
  changed(record = true) {
    if (!this.workflow) return;
    this.editVersion++;
    this.workflow.graph = this.graph;
    if (record) this.history.record(this.workflow.name, this.graph);
    this.dirty = this.history.entries[this.history.index] !== this.savedEdit;
    this.refreshResults();
    this.update();
  }
  restoreEdit(step) {
    if (this.locked || !this.workflow) return;
    try { this.commitEdits(); } catch (error) { return toast(error.message, true); }
    const snapshot = this.history.move(step);
    if (!snapshot) return;
    const selected = this.inspector.nodeId || this.canvas.selected;
    this.workflow.name = snapshot.name;
    $('workflow-name').value = snapshot.name;
    this.graph = snapshot.graph;
    this.canvas.setGraph(this.graph);
    this.changed(false);
    if (this.graph.nodes.some(n => n.id === selected)) this.canvas.select(selected);
    else this.inspector.close();
  }
  refreshResults() {
    this.stale = staleNodes(this.graph, this.runGraph);
    const visible = { ...this.runState?.nodes };
    for (const id of this.stale) {
      if (visible[id]) visible[id] = { status: 'stale' };
    }
    this.canvas.setResults(visible);
  }
  nodeSummary(id) {
    return this.canvas.results[id] || {};
  }
  async save() {
    this.commitEdits();
    if (!this.workflow || !this.dirty) return;
    if (this.running) throw new Error('运行中的工作流暂时不可修改。');
    if (this.inspector?.upload) throw new Error('请等待视频上传完成后再保存。');
    if (this.saving) throw new Error('工作流正在保存，请稍后重试。');
    this.saving = true;
    const version = this.editVersion;
    this.update();
    try {
      this.workflow = await api.save(
        this.workflow.id,
        this.workflow.name,
        this.graph,
        this.workflow.revision
      );
      this.dirty = this.editVersion !== version;
      this.savedEdit = JSON.stringify({ name: this.workflow.name, graph: this.workflow.graph });
      this.workflow.name = $('workflow-name').value;
      await this.refreshList();
    } catch (error) {
      if (error.status === 409) error.message = '工作流已被其他页面修改或正在运行，请刷新后重试。';
      throw error;
    } finally {
      this.saving = false;
      this.update();
    }
  }
  update() {
    if (!this.canvas) return;
    const unsaved = this.dirty || this.pendingInput;
    $('undo-graph').disabled = this.locked || !this.history.canMove(-1);
    $('redo-graph').disabled = this.locked || !this.history.canMove(1);
    $('save-status').textContent = this.saving ? '保存中…' : unsaved ? '有未保存修改' : '已保存';
    $('save-status').classList.toggle('dirty', unsaved);
    $('save-workflow').disabled = this.locked || !unsaved;
    $('run-workflow').hidden = this.running;
    $('cancel-run').hidden = !this.running;
    $('cancel-run').disabled = this.runState?.status === 'canceling';
    $('run-workflow').disabled = this.locked || !this.graph.nodes.length;
    $('workflow-meta').textContent =
      `${this.graph.nodes.length} 个节点 · ${this.graph.edges.length} 条连接`;
    $('workflow-select').disabled = this.locked;
    $('workflow-name').disabled = this.locked;
    $('new-workflow').disabled = this.locked;
    $('import-workflow').disabled = this.locked;
    $('load-template').disabled = this.locked;
    this.canvas.locked = this.locked;
    this.inspector?.updateLock();
    const needsRun = !this.running && this.graph.nodes.some(n => this.stale.has(n.id) && this.runState?.nodes?.[n.id]);
    const status = needsRun ? 'stale' : this.runState?.status || 'idle';
    const target = this.runGraph?.nodes.find(n => n.id === this.runState?.target);
    const label = status === 'succeeded' && target ? `已运行至${this.catalog.get(target.type).title}` : statusText(status);
    const activity = this.running && this.runState?.activity;
    $('run-state').title = activity?.detail || '';
    $('run-state').className = `run-state ${status}`;
    $('run-state').replaceChildren(
      el('i'),
      document.createTextNode(status === 'idle' ? '就绪' : activity?.label || label)
    );
    $('run-progress').hidden = !this.running;
    $('run-detail').textContent = activity?.detail || '';
    const states = Object.values(this.runState?.nodes || {});
    const finished = states.filter((n) =>
      ['succeeded', 'cached', 'completed', 'complete', 'skipped'].includes(n.status)
    ).length;
    const total = this.runState?.order?.length || this.nodeAncestors(this.runState?.target).size;
    $('run-progress-bar').style.width = `${(100 * finished) / Math.max(total, 1)}%`;
    for (const b of document.querySelectorAll('.library-node')) b.disabled = this.locked;
  }
  addNode(type, position) {
    if (this.locked || !this.canvas) return;
    const schema = this.catalog.get(type);
    if (!schema) return;
    const center = position || this.canvas.center();
    const node = {
      id: uid(),
      type,
      position: { x: Math.round(center.x - 116), y: Math.round(center.y - 90) },
      params: Object.fromEntries((schema.parameters || []).map((p) => [p.name, clone(p.default)]))
    };
    this.graph.nodes.push(node);
    this.canvas.render();
    this.canvas.select(node.id);
    this.changed();
    this.inspector.open(node.id);
  }
  insertAfter(sourceId, sourcePort, type) {
    if (this.locked) return;
    try {
      this.commitEdits();
      const result = insertContinuation(this.graph, sourceId, sourcePort, this.catalog.get(type), uid(), uid());
      this.graph = result.graph;
      this.canvas.setGraph(this.graph);
      this.changed();
      this.inspector.tab = 'parameters';
      this.canvas.select(result.node.id);
      this.inspector.open(result.node.id);
      toast(`已接入${this.catalog.get(type).title}，更新 ${result.downstream} 个下游连接。运行后生效，可撤销。`);
    } catch (error) {
      toast(error.message, true);
    }
  }
  reviewTargets(node, kind) {
    return correctionTargets(this.graph, this.catalog, node, kind);
  }
  async editResult(source, kind, selection = {}, patch, baseline) {
    if (this.locked) return false;
    const options = this.reviewTargets(source, kind);
    if (!options.length) return false;
    const option = options.length === 1 ? options[0] : await this.inspector.chooseBranch(options);
    if (!option || this.locked) return false;
    this.commitEdits();
    let target = option.node;
    const inserting = Boolean(option.after);
    if (inserting) {
      const result = insertContinuation(this.graph, option.after.id, option.port, option.editor, uid(), uid());
      this.graph = result.graph;
      target = result.node;
    }
    if (patch) {
      const edits = target.params.edits;
      const existing = edits.find(edit => edit.id === patch.id);
      if (patch.delete && existing && !baseline?.utterances?.some(row => row.id === patch.id)) {
        target.params.edits = edits.filter(edit => edit.id !== patch.id);
      } else {
        applyPatch(target, patch);
      }
    }
    if (inserting) this.canvas.setGraph(this.graph);
    if (inserting || patch) this.changed();
    this.canvas.select(target.id);
    this.inspector.open(target.id, 'parameters', selection);
    if (patch) toast('已应用到工作流。保存后，运行下游即可使用修改。');
    return true;
  }
  duplicate(id) {
    if (this.locked) return;
    const original = this.graph.nodes.find((n) => n.id === id);
    if (!original) return;
    const node = {
      ...clone(original),
      id: uid(),
      position: { x: original.position.x + 55, y: original.position.y + 55 }
    };
    this.graph.nodes.push(node);
    this.canvas.render();
    this.canvas.select(node.id);
    this.changed();
    this.inspector.open(node.id);
  }
  removeSelection() {
    this.canvas?.removeSelection();
  }
  async run(target) {
    if (this.locked) return;
    try {
      this.commitEdits();
      this.transitioning = true;
      this.update();
      await this.save();
      const run = await api.run(this.workflow.id, target, this.workflow.revision);
      this.runGraph = clone(this.graph);
      this.acceptRun(run);
      this.runGeneration++;
      this.poll();
      this.inspector.render();
    } catch (error) {
      toast(error.message, true);
    } finally {
      this.transitioning = false;
      this.update();
    }
  }
  acceptRun(run) {
    if (run.id !== this.runState?.id) this.nodeDetails.clear();
    this.runState = run;
    this.running = ['preparing', 'queued', 'pending', 'running', 'canceling'].includes(run.status);
    this.refreshResults();
    this.update();
  }
  poll() {
    const generation = this.runGeneration;
    clearTimeout(this.pollTimer);
    this.pollTimer = setTimeout(async () => {
      if (generation !== this.runGeneration) return;
      try {
        const run = await api.runState(this.workflow.id, this.runState.id);
        if (generation !== this.runGeneration) return;
        const previous = this.runState;
        this.acceptRun(run);
        const id = this.inspector.nodeId;
        if (
          id &&
          (this.nodeSignature(previous.nodes?.[id]) !== this.nodeSignature(run.nodes?.[id]) ||
            this.inspector.tab === 'logs')
        )
          this.inspector.render();
        if (this.running) this.poll();
        else {
          this.inspector.render();
          toast(
            run.status === 'failed'
              ? run.error || '工作流已停止，请打开失败节点查看原因。'
              : run.status === 'canceled'
                ? '工作流已停止。'
                : '工作流运行完成。',
            run.status === 'failed'
          );
          this.workflow.latest_run = { id: run.id, status: run.status };
        }
      } catch (error) {
        if (generation !== this.runGeneration) return;
        toast(error.message, true);
        this.poll();
      }
    }, 1200);
  }
  async cancel() {
    if (!this.runState) return;
    try {
      $('cancel-run').disabled = true;
      const state = await api.cancel(this.workflow.id, this.runState.id);
      this.runGeneration++;
      clearTimeout(this.pollTimer);
      this.acceptRun(state);
      this.inspector.render();
      if (this.running) this.poll();
      toast('已请求停止，正在结束当前节点。');
    } catch (error) {
      toast(error.message, true);
    } finally {
      this.update();
    }
  }
  nodeSignature(state) {
    return `${state?.status || ''}/${state?.cache_key || ''}`;
  }
  async nodeState(id) {
    if (this.stale.has(id)) return { status: 'stale' };
    const summary = this.runState?.nodes?.[id];
    if (!summary) return {};
    const key = `${this.runState.id}/${id}/${this.nodeSignature(summary)}`;
    if (!this.nodeDetails.has(key)) {
      const detail = api.nodeState(this.workflow.id, this.runState.id, id).catch((error) => {
        this.nodeDetails.delete(key);
        throw error;
      });
      this.nodeDetails.set(key, detail);
    }
    return this.nodeDetails.get(key);
  }
  async nodeInputs(id) {
    const values = {};
    for (const edge of this.graph.edges.filter((e) => e.target === id)) {
      const value = this.nodeSummary(edge.source).outputs?.[edge.source_port];
      if (value !== undefined) values[edge.target_port] = value;
    }
    return values;
  }
  nodeAncestors(id) {
    if (!id) return new Set(this.graph.nodes.map((node) => node.id));
    const ancestors = new Set([id]);
    const pending = [id];
    while (pending.length) {
      const target = pending.pop();
      for (const edge of this.graph.edges.filter((e) => e.target === target)) {
        if (!ancestors.has(edge.source)) {
          ancestors.add(edge.source);
          pending.push(edge.source);
        }
      }
    }
    return ancestors;
  }
  async sourceVideo(id) {
    const edge = this.graph.edges.find(edge => edge.target === id);
    if (!edge) return null;
    return (await this.nodeState(edge.source)).preview_video || null;
  }
  frameURL(artifact, time) {
    return `/api/studio/workflows/${this.workflow.id}/runs/${this.runState.id}/frame?artifact=${encodeURIComponent(artifact.id)}&time=${encodeURIComponent(time)}`;
  }
  export() {
    if (!this.workflow) return;
    try {
      this.commitEdits();
    } catch (error) {
      toast(error.message, true);
      return;
    }
    const blob = new Blob([JSON.stringify({ name: this.workflow.name, graph: this.graph }, null, 2)], {
      type: 'application/json'
    });
    const url = URL.createObjectURL(blob);
    const a = el('a', {
      href: url,
      download: `${this.workflow.name.replace(/[\\/:*?"<>|]/g, '_')}.json`
    });
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  async import(file) {
    if (!file) return;
    try {
      const document = JSON.parse(await file.text());
      const graph = document.graph || document;
      if (!Array.isArray(graph.nodes) || !Array.isArray(graph.edges))
        throw new Error('工作流文件需要 nodes 和 edges。');
      await this.create(document.name || file.name.replace(/\.json$/i, ''), graph);
      toast('工作流已导入。');
    } catch (error) {
      toast(error.message, true);
    } finally {
      $('import-file').value = '';
    }
  }
}
const studio = new Studio();
studio.start();
