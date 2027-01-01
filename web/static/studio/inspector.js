import { el, $, toast, formatBytes, artifactList, mediaKind, statusText } from './dom.js';
import { icon, nodeIcon } from './icons.js';
import { request, api } from './api.js';
import { faceEditor } from './editors.js';
import { speakerReview } from './speaker-review.js';
import { renderNodeOutput } from './output-views.js';
import { translationEditor } from './translation-editor.js';
import { selectedUtterance, portLabel } from './review-navigation.js';
import { separationPlayer } from './separation-player.js';
import { continuationOptions } from './graph-state.js';

export class Inspector {
  constructor(app) {
    this.app = app;
    this.nodeId = null;
    this.tab = 'parameters';
    this.cache = new Map();
    this.generation = 0;
    this.upload = null;
    document.querySelectorAll('.inspector-tabs button').forEach((button) =>
      button.addEventListener('click', () => {
        if (!this.commitEdits()) return;
        this.tab = button.dataset.tab;
        this.render();
      })
    );
    $('close-inspector').addEventListener('click', () => this.close());
    $('expand-inspector').addEventListener('click', () => {
      $('inspector').classList.toggle('expanded');
      $('expand-inspector').title = $('inspector').classList.contains('expanded')
        ? '收起详情'
        : '展开详情';
    });
    $('run-node').addEventListener('click', () => app.run(this.nodeId));
    $('delete-node').addEventListener('click', () => {
      app.canvas.select(this.nodeId);
      app.removeSelection();
    });
    $('duplicate-node').addEventListener('click', () => app.duplicate(this.nodeId));
  }
  open(id, tab, selection) {
    const switching = this.nodeId !== id;
    if ((switching || (tab && tab !== this.tab)) && !this.commitEdits()) return;
    if (tab || switching) this.tab = tab || (Object.keys(this.app.nodeSummary(id).outputs || {}).length ? 'outputs' : 'parameters');
    if (selection || switching) {
      const sample = this.app.nodeSummary(id).binding_sample;
      this.selection = selection || (sample ? {id:sample.id, time:sample.start} : {});
    }
    this.nodeId = id;
    $('inspector').hidden = false;
    this.render();
  }
  close() {
    if (!this.commitEdits()) return;
    this.pauseMedia();
    this.nodeId = null;
    this.selection = {};
    $('inspector').hidden = true;
    $('inspector').classList.remove('expanded');
    this.generation++;
  }
  pauseMedia() {
    for (const player of $('inspector-content').querySelectorAll('audio, video')) player.pause();
  }
  commitEdits() {
    try {
      this.app.commitEdits();
      return true;
    } catch (error) {
      toast(error.message, true);
      return false;
    }
  }
  updateLock() {
    $('run-node').disabled = this.app.locked;
    $('delete-node').disabled = this.app.locked;
    $('duplicate-node').disabled = this.app.locked;
    $('inspector-content').inert = this.tab === 'parameters' && this.app.locked;
    for (const button of document.querySelectorAll('[data-insert-continuation], [data-edit-result]')) button.disabled = this.app.locked;
    for (const group of document.querySelectorAll('#inspector-content [data-review-edit]')) group.inert = this.app.locked;
  }
  get node() {
    return this.app.graph.nodes.find((n) => n.id === this.nodeId);
  }
  changed(redraw = false) {
    this.app.changed();
    if (redraw) this.render();
  }
  async data(artifact) {
    if (!artifact) return null;
    if (artifact.data !== undefined) return artifact.data;
    if (!artifact.url || mediaKind(artifact) !== 'json') return null;
    if (!this.cache.has(artifact.url)) this.cache.set(artifact.url, request(artifact.url).catch(error => {
      this.cache.delete(artifact.url);
      throw error;
    }));
    return this.cache.get(artifact.url);
  }
  async document(inputs) {
    for (const artifact of artifactList(inputs)) {
      const value = await this.data(artifact);
      if (
        Array.isArray(value) ||
        value?.utterances ||
        value?.tracks ||
        value?.segments ||
        value?.records
      )
        return value;
    }
    return null;
  }
  async render() {
    const node = this.node;
    if (!node) return this.close();
    const generation = ++this.generation;
    const schema = this.app.catalog.get(node.type);
    let state = this.app.nodeSummary(node.id);
    $('inspector-title').textContent = schema.title;
    $('inspector-subtitle').textContent = `${schema.category} · ${statusText(state.status)}`;
    const planOutput = schema.outputs.some(port => port.type === 'PLAN');
    $('inspector').classList.toggle('reviewing', planOutput && (this.tab === 'outputs' || schema.editor === 'dialogue'));
    document.querySelector('[data-tab="parameters"]').textContent = schema.editor ? '校正' : '设置';
    $('inspector-icon').replaceChildren(icon(nodeIcon(schema)));
    document
      .querySelectorAll('.inspector-tabs button')
      .forEach((b) => b.classList.toggle('active', b.dataset.tab === this.tab));
    this.updateLock();
    const content = $('inspector-content');
    this.pauseMedia();
    content.replaceChildren();
    try {
      if (this.tab === 'outputs') state = await this.app.nodeState(node.id);
      if (generation !== this.generation) return;
      if (state.error) content.append(el('div', { class: 'error-box', text: state.error }));
      if (this.tab === 'parameters') {
        content.append(el('p', { class: 'description', text: schema.description }));
        for (const field of schema.parameters || []) {
          if (field.name === 'edits' && schema.editor) continue;
          if (node.type === 'SourceVideo' && field.name === 'upload_id')
            content.append(this.uploadField(node));
          else content.append(this.parameterField(node, field));
        }
        if (schema.editor) {
          const upstream = this.app.graph.edges.find(edge => edge.target === node.id && this.app.stale.has(edge.source));
          if (upstream) {
            const source = this.app.graph.nodes.find(item => item.id === upstream.source);
            const title = this.app.catalog.get(source.type).title;
            content.append(this.empty(`上游「${title}」已修改，重新运行后可继续校正。`),
              el('button', { class: 'button', text: `运行至「${title}」`, on: { click: () => this.app.run(source.id) } }));
            return;
          }
          content.append(el('p', { class: 'subtle', text: '正在载入上游结果…', id: 'editor-loading' }));
          const inputs = await this.app.nodeInputs(node.id);
          const document = await this.document(inputs);
          const media = document ? await this.app.sourceVideo(node.id) : null;
          if (generation !== this.generation) return;
          content.querySelector('#editor-loading')?.remove();
          if (!document) {
            const edge = this.app.graph.edges.find(edge => edge.target === node.id);
            if (edge) {
              const source = this.app.graph.nodes.find(source => source.id === edge.source);
              content.append(this.empty('先生成上游结果，再在这里校正。'),
                el('button', {class:'button', text:`运行至「${this.app.catalog.get(source.type).title}」`, on:{click:() => this.app.run(source.id)}}));
            } else content.append(this.empty('连接这个节点的输入，就能载入要校正的结果。'));
            return;
          }
          if (schema.editor === 'faces') {
            content.append(faceEditor(node, document, media, (a,t) => this.app.frameURL(a,t),
              redraw => this.changed(redraw), this.selection));
          } else if (schema.editor === 'dialogue') {
            content.append(this.speakers(node, document, media, true));
          } else if (schema.editor === 'translation') {
            const targets = this.app.graph.edges.filter(e => e.source === node.id &&
              this.app.graph.nodes.some(n => n.id === e.target && n.type === 'TTS'));
            const tts = targets.length === 1 ? targets[0].target : null;
            const state = tts ? await this.app.nodeState(tts) : {};
            const dialogue = await this.data(state.outputs?.dialogue);
            if (generation !== this.generation) return;
            content.append(translationEditor(node, document, selectedUtterance(document, this.selection), () => this.changed(), {
              dialogue, state, run: tts && (id => {
                this.selection = {id};
                this.app.run(tts);
              })
            }));
          }
          const edits = schema.parameters.find(field => field.name === 'edits');
          if (edits) content.append(el('details', {class:'review-files'},
            el('summary', {text:'高级 · 查看或修改完整记录'}), this.parameterField(node, edits)));
        }
      } else if (this.tab === 'inputs') {
        const edges = this.app.graph.edges.filter(edge => edge.target === node.id);
        if (!edges.length) content.append(this.empty(schema.inputs.length ? '连接上游节点后，可在这里打开输入结果。' : '原视频由你在设置中上传。'));
        for (const edge of edges) {
          const source = this.app.graph.nodes.find(n => n.id === edge.source);
          const port = schema.inputs.find(p => p.name === edge.target_port);
          const srcState = this.app.nodeSummary(source.id);
          content.append(el('section', {class:'input-result-card'},
            el('strong', {text:`${portLabel(port)} · ${this.app.catalog.get(source.type).title}`}),
            el('span', {class:'subtle', text:srcState.result_summary || statusText(srcState.status || 'idle')}),
            el('button', {class:'button quiet', text:'打开上游节点', on:{click:() => {
              this.app.canvas.select(source.id);
              this.open(source.id, Object.keys(srcState.outputs || {}).length ? 'outputs' : 'parameters');
            }}})));
        }
      } else if (this.tab === 'outputs') {
        if (state.status === 'stale') {
          content.append(this.empty('参数或上游输入已修改。点击「运行至此」生成当前版本的输出。'));
          if (schema.editor) content.append(this.editButton('继续校正', () => this.open(node.id, 'parameters')));
          return;
        }
        if (!Object.keys(state.outputs || {}).length) {
          content.append(this.empty(this.app.running ? '节点完成后，这里会显示结果。' : '点击「运行至此」查看当前节点的结果。'));
          return;
        }
        if (Object.values(state.outputs).every(value => value == null)) {
          content.append(this.empty('这次运行的结果文件已不可用。点击「运行至此」重新生成。'));
          return;
        }
        if (state.preview_notice) content.append(el('p', {class:'editor-note', text:state.preview_notice}));
        const onEdit = (kind, selection) => this.edit(node, kind, selection);
        if (planOutput) {
          const plan = await this.data(state.outputs.plan);
          if (generation !== this.generation) return;
          content.append(this.speakers(node, plan, state.preview_video, false, state.binding_warnings));
          if (this.app.reviewTargets(node,'faces').length) content.append(this.editButton('校正人脸框与轨迹', () => onEdit('faces')));
        } else {
          const view = await renderNodeOutput({node,state,load:a => this.data(a),frameURL:(a,t) => this.app.frameURL(a,t),
            onEdit,canEdit:kind => this.app.reviewTargets(node,kind).length > 0,
            languageLabel:code => this.app.languageLabels.get(code)});
          if (generation !== this.generation) return;
          if (view) content.append(view);
        }
        if (state.separation_preview) content.append(separationPlayer(state.separation_preview), this.continuationActions(node,schema));
        const files = el('details', {class:'review-files'}, el('summary', {text:'下载文件与原始数据'}));
        files.addEventListener('toggle', () => {
          if (files.open && files.childElementCount === 1) this.renderArtifacts(files, state.outputs, state.artifacts || [], generation);
        });
        content.append(files);
      } else {
        if (state.log_url) {
          const log = await request(state.log_url);
          if (generation !== this.generation) return;
          content.append(
            el('pre', {
              class: 'log-view',
              text: typeof log === 'string' ? log : JSON.stringify(log, null, 2)
            })
          );
        } else content.append(this.empty('节点开始运行后会生成日志。'));
      }
      this.updateLock();
    } catch (error) {
      if (generation === this.generation)
        content.append(el('div', { class: 'error-box', text: error.message }));
    }
  }
  editButton(label, click) {
    return el('button', {type:'button', class:'button quiet', text:label, 'data-edit-result':'', on:{click}});
  }
  edit(node, kind, selection, patch, baseline) {
    return this.app.editResult(node,kind,selection,patch,baseline).catch(error => {
      toast(error.message,true);
      return false;
    });
  }
  speakers(node, plan, video, editable = false, warnings) {
    const onEdit = this.app.reviewTargets(node, 'dialogue').length
      ? patch => this.edit(node, 'dialogue', {id:patch.id}, patch, plan) : undefined;
    const editingNewLine = editable && node.params.edits.some(edit => edit.id === this.selection?.id && !edit.delete);
    return speakerReview(plan, {video,frameURL:(a,t) => this.app.frameURL(a,t),onEdit,warnings,
      selectedId:editingNewLine ? this.selection.id : selectedUtterance(plan,this.selection),
      edits:editable ? node.params.edits : [],allowAddRemove:editable,isLocked:() => this.app.locked});
  }
  chooseBranch(options) {
    return new Promise(resolve => {
      const dialog = el('dialog', {class:'review-branch'}, el('h3', {text:'选择要修改的分支'}));
      let selected;
      for (const option of options) {
        const node = option.node || option.after;
        const consumers = this.app.graph.edges.filter(edge => edge.source === node.id)
          .map(edge => this.app.graph.nodes.find(n => n.id === edge.target))
          .map(n => this.app.catalog.get(n.type).title);
        const name = this.app.catalog.get(node.type).title;
        dialog.append(el('button', {type:'button',class:'button',text:`${name} · ${node.id} → ${consumers.join('、') || '末端'}`,
          on:{click:() => {selected = option; dialog.close();}}}));
      }
      dialog.append(el('button', {type:'button', class:'button quiet', text:'取消', on:{click:() => dialog.close()}}));
      dialog.addEventListener('close', () => {dialog.remove(); resolve(selected);}, {once:true});
      document.body.append(dialog);
      dialog.showModal();
    });
  }
  continuationActions(node, schema) {
    const actions = el('div', { class: 'field' });
    for (const option of continuationOptions(this.app.catalog, schema)) {
      const count = this.app.graph.edges.filter(edge => edge.source === node.id && edge.source_port === option.output.name).length;
      actions.append(el('button', {
        class: 'button', type: 'button', 'data-insert-continuation': option.schema.type,
        text: `接入${option.schema.title}（${count} 个下游）`, disabled: this.app.locked,
        title: `插入一个默认节点，并将「${option.output.name}」的全部下游接到它；可一次撤销。`,
        on: { click: () => this.app.insertAfter(node.id, option.output.name, option.schema.type) }
      }, icon('plus')));
    }
    if (actions.childElementCount) actions.append(el('small', { text: '试听不改变接线。接入从本节点最后一轮背景继续，运行后下游生效。' }));
    return actions;
  }
  parameterField(node, field) {
    const wrap = el('label', { class: `field${field.type === 'boolean' ? ' inline' : ''}` });
    wrap.append(el('span', { text: field.label || field.name }));
    const value = node.params[field.name] ?? field.default;
    let input;
    if (field.type === 'boolean') input = el('input', { type: 'checkbox', checked: Boolean(value) });
    else if (field.type === 'select' || field.options) {
      input = el('select');
      for (const option of field.options || []) {
        const v = typeof option === 'object' ? option.value : option;
        const label = typeof option === 'object' ? option.label : this.app.languageLabels.get(v) || v;
        input.append(el('option', { value: v, text: label, selected: v === value }));
      }
    } else if (field.type === 'json')
      input = el('textarea', {
        class: 'json-field',
        value: JSON.stringify(value ?? [], null, 2),
        spellcheck: false
      });
    else if (field.multiline) input = el('textarea', { value: value ?? '' });
    else
      input = el('input', {
        type: ['number', 'integer'].includes(field.type) ? 'number' : 'text',
        value: value ?? '',
        min: field.min,
        max: field.max,
        step: field.type === 'integer' ? 1 : (field.step ?? 'any')
      });
    input.addEventListener('change', () => {
      input.setCustomValidity('');
      let next;
      if (field.type === 'json') {
        try {
          next = JSON.parse(input.value);
          if (field.name === 'edits' && (!Array.isArray(next) || next.some(edit => !edit || typeof edit.id !== 'string'))) {
            input.setCustomValidity('每条修改记录都需要对应的编号。');
            input.reportValidity();
            return;
          }
        } catch (error) {
          input.setCustomValidity('请输入有效的 JSON');
          input.reportValidity();
          return;
        }
      } else if (field.type === 'boolean') next = input.checked;
      else if (['integer', 'number'].includes(field.type)) {
        next = input.valueAsNumber;
        if (!Number.isFinite(next) || (field.type === 'integer' && !Number.isInteger(next))) {
          input.setCustomValidity('请输入有效数字');
          input.reportValidity();
          return;
        }
        if (!input.checkValidity()) {
          input.reportValidity();
          return;
        }
      } else next = input.value;
      input.setCustomValidity('');
      node.params[field.name] = next;
      this.changed(field.name === 'edits');
    });
    wrap.append(input);
    if (field.help || field.description)
      wrap.append(el('small', { text: field.help || field.description }));
    return wrap;
  }
  uploadField(node) {
    const root = el('div');
    const input = el('input', { type: 'file', accept: 'video/*,.mkv', hidden: true });
    const label = el(
      'button',
      {
        class: 'upload-button',
        type: 'button',
        disabled: Boolean(this.upload),
        on: { click: () => input.click() }
      },
      icon('upload'),
      el('span', { text: node.params.upload_id ? '更换原始视频' : '选择或拖入原始视频' }),
      el('small', {
        class: 'subtle',
        text: `最大 ${formatBytes(this.app.limits.max_upload_bytes || 1024 ** 3)}`
      })
    );
    root.append(label, input);
    if (node.params.upload_id) {
      const source = this.app.uploads.get(node.params.upload_id);
      root.append(
        el('div', {
          class: 'file-detail',
          text: source?.name || `视频 ${node.params.upload_id.slice(0, 8)}`
        })
      );
      root.append(
        el('video', {
          class: 'media-preview',
          src: source?.url || `/api/studio/uploads/${node.params.upload_id}/source`,
          controls: true,
          preload: 'metadata',
          playsInline: true
        })
      );
    }
    const meter = el('div', { class: 'upload-meter', hidden: true }, el('div'));
    const status = el('p', { class: 'subtle' });
    root.append(meter, status);
    const upload = async (file) => {
      if (!file || this.app.locked) return;
      if (file.size > (this.app.limits.max_upload_bytes || 1024 ** 3))
        return toast('文件超过上传大小限制。', true);
      this.upload = new AbortController();
      this.app.update();
      label.disabled = true;
      meter.hidden = false;
      status.textContent = '准备上传…';
      try {
        const source = await api.upload(
          file,
          (offset, total) => {
            meter.firstElementChild.style.width = `${(100 * offset) / total}%`;
            status.textContent = `服务器已确认 ${formatBytes(offset)} / ${formatBytes(total)}`;
          },
          this.upload.signal
        );
        this.app.uploads.set(source.id, source);
        node.params.upload_id = source.id;
        this.changed();
        toast('视频已上传，可以运行工作流。');
      } catch (error) {
        status.textContent = error.message;
        toast(error.message, true);
      } finally {
        this.upload = null;
        this.app.update();
        label.disabled = false;
        if (this.nodeId === node.id) this.render();
      }
    };
    input.addEventListener('change', () => upload(input.files[0]));
    label.addEventListener('dragover', (event) => {
      event.preventDefault();
    });
    label.addEventListener('drop', (event) => {
      event.preventDefault();
      upload(event.dataTransfer.files[0]);
    });
    return root;
  }
  empty(text) {
    return el('div', { class: 'empty-detail' }, icon('folder'), el('p', { text }));
  }
  async renderArtifacts(content, outputs, extra, generation) {
    if (generation !== this.generation) return;
    const descriptors = artifactList(outputs);
    const seen = new Set(descriptors.map((a) => a.id || a.url));
    const related = extra.filter(a => a.url && !seen.has(a.id || a.url));
    this.renderFiles(content, descriptors, generation);
    if (related.length) {
      const details = el('details', { class: 'related-files' },
        el('summary', { text: `相关文件（${related.length}）` }));
      details.addEventListener('toggle', () => {
        if (details.open && details.childElementCount === 1) this.renderFiles(details, related, generation);
      });
      content.append(details);
    }
    for (const [key, value] of Object.entries(outputs)) {
      if (!(value && typeof value === 'object' && value.url)) {
        content.append(el('article', { class: 'artifact' },
          el('header', { class: 'artifact-header' }, el('strong', { text: key })),
          el('pre', { text: JSON.stringify(value, null, 2) })));
      }
    }
  }
  renderFiles(content, descriptors, generation) {
    descriptors.sort((a, b) => Number(mediaKind(a) === 'json') - Number(mediaKind(b) === 'json'));
    for (const artifact of descriptors) {
      if (generation !== this.generation) return;
      const card = el('article', { class: 'artifact' }),
        kind = mediaKind(artifact);
      card.append(
        el(
          'header',
          { class: 'artifact-header' },
          el('strong', {
            text: artifact.port
              ? `${artifact.port} · ${artifact.label || artifact.name}`
              : artifact.label || artifact.name || kind
          }),
          el(
            'a',
            { href: artifact.url, target: '_blank', rel: 'noopener', title: '下载或打开' },
            icon('download')
          )
        )
      );
      const body = el('div', { class: 'artifact-content' });
      card.append(body);
      content.append(card);
      if (kind === 'video')
        body.append(
          el('video', { src: artifact.url, controls: true, preload: 'metadata', playsInline: true })
        );
      else if (kind === 'audio')
        body.append(el('audio', { src: artifact.url, controls: true, preload: 'none' }));
      else if (kind === 'image')
        body.append(el('img', { src: artifact.url, loading: 'lazy', alt: artifact.name || '输出图像' }));
      else if (kind === 'json' || kind === 'text') {
        const details = el('details', {}, el('summary', { text: kind === 'json' ? '查看 JSON' : '查看文本' }));
        details.addEventListener('toggle', async () => {
          if (!details.open || details.childElementCount > 1) return;
          const pre = el('pre', { text: '正在载入…' });
          details.append(pre);
          try {
            const data = artifact.data ?? await request(artifact.url);
            pre.textContent = typeof data === 'string' ? data : JSON.stringify(data, null, 2);
          } catch (error) {
            pre.textContent = error.message;
          }
        });
        body.append(details);
      }
    }
  }
}
