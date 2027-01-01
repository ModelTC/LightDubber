import { el } from './dom.js';
import { applyPatch } from './editors.js';

export function translationEditor(node, document, selectedId, changed, { dialogue, state, run }) {
  const rows = document?.utterances || [];
  if (!rows.length) return el('p', {class:'editor-note', text:'上游完成翻译后，可在这里逐句校正。'});
  const select = el('select', {'aria-label':'选择要修改的译文'});
  const source = el('p', {class:'translation-source'});
  const text = el('textarea', {'aria-label':'修改译文', rows:3});
  const reset = el('button', {type:'button', class:'button quiet', text:'恢复这句的自动译文'});
  const status = el('small', {class:'subtle', role:'status'});
  const preview = el('div', {class:'translation-form'});
  const voice = () => dialogue?.utterances.find(item => item.id === current);
  const dub = run && el('button', {type:'button', class:'button', text:'重新配音', on:{click:() => {
    if (!text.reportValidity()) return;
    if (voice()?.target_text === text.value) {
      const patch = node.params.edits.find(item => item.id === current);
      applyPatch(node, {id:current, target_text:text.value, take:(patch?.take || 0) + 1}, changed);
    }
    run(current);
  }}});
  const fields = el('div', {class:'translation-form'},
    el('div', {}, el('strong', {text:'原文'}), source),
    el('label', {class:'field'}, el('span', {text:'译文'}), text), status, preview, dub, reset);
  const form = el('section', {class:'translation-form'},
    el('label', {class:'field'}, el('span', {text:'选择对白'}), select), fields);
  if (selectedId === null) select.append(el('option', {value:'', text:'没有唯一对应的台词，请选一句。', disabled:true}));
  for (const [i, row] of rows.entries()) {
    select.append(el('option', {value:row.id, text:`${i+1} · ${(row.text || '').slice(0,45)}`}));
  }
  select.value = selectedId === null ? '' : selectedId ?? rows[0].id;
  let current = select.value;
  const render = () => {
    const row = rows.find(row => row.id === select.value);
    fields.hidden = !row;
    if (!row) return;
    const patch = node.params.edits.find(item => item.id === row.id);
    const take = voice();
    source.textContent = row.text;
    text.value = patch?.target_text ?? (take?.manual_translation ? null : take?.target_text) ?? row.target_text ?? '';
    text.setCustomValidity('');
    reset.disabled = !patch;
    const file = state.artifacts?.find(item => item.id === state.artifact_ids?.[take?.tts_aligned_path]);
    preview.replaceChildren();
    if (file && take.target_text === text.value) {
      preview.append(el('audio', {src:file.url, controls:true, preload:'none', 'aria-label':'试听这句配音'}));
    }
    status.textContent = patch ? '使用人工译文' : '使用自动译文';
  };
  text.addEventListener('input', () => {
    preview.replaceChildren();
    text.setCustomValidity(text.value.trim() ? '' : '译文不能为空。');
  });
  text.addEventListener('change', () => {
    if (!text.value.trim()) { text.reportValidity(); return; }
    applyPatch(node, {id:select.value, target_text:text.value.trim()}, changed);
    render();
  });
  select.addEventListener('change', () => {
    if (current && !text.checkValidity()) {
      select.value = current;
      text.reportValidity();
      return;
    }
    current = select.value;
    render();
  });
  reset.addEventListener('click', () => {
    node.params.edits = node.params.edits.filter(row => row.id !== select.value);
    changed();
    render();
  });
  render();
  return form;
}
