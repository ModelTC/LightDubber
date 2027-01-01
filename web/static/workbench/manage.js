import { api, request } from './projects.js';
import { $, esc } from './ui.js';

const size = (bytes) => {
  const unit = bytes >= 1024 ** 3 ? 3 : bytes >= 1024 ** 2 ? 2 : 1;
  return (bytes / 1024 ** unit).toFixed(1) + [' B', ' KB', ' MB', ' GB'][unit];
};

export function manage(local, refresh) {
  const dialog = $('#manage');
  const error = $('#manage-error');
  const field = $('#import-code');
  const picker = $('#archive');
  const contents = $('#stored');
  $('#cli').hidden = !local;
  function fail(e) {
    error.textContent = e.message;
    error.hidden = false;
  }
  async function load() {
    const { free, projects } = await request('/api/projects/storage');
    $('#remaining').textContent = '磁盘可用 ' + size(free);
    contents.innerHTML = projects.length
      ? projects.map((p) => `<div>
          <span title="${esc(p.name)}">${esc(p.name)}</span><small>${size(p.bytes)}</small>
          <button class="quiet" data-remove="${esc(p.id)}" ${p.deletable ? '' : 'disabled title="正在处理、云端状态未知或有其他版本依赖此项目"'}>删除</button>
        </div>`).join('')
      : '<p>这个浏览器里还没有项目。</p>';
  }
  contents.onclick = async (e) => {
    const button = e.target.closest('[data-remove]');
    if (!button) return;
    const id = button.dataset.remove;
    const name = $('span', button.parentElement).textContent;
    if (!confirm(`删除「${name}」的本地素材、所有版本和处理记录？已下载的文件不受影响。此操作无法撤销。`)) return;
    button.disabled = true;
    try {
      await request('/api/projects/' + id, { method: 'DELETE' });
      await refresh(id, true);
      await load();
    } catch (err) {
      button.disabled = false;
      fail(err);
    }
  };
  async function receive(file) {
    const button = $('#receive button');
    const controller = new AbortController();
    const cancel = () => controller.abort();
    dialog.addEventListener('close', cancel, { once: true });
    error.hidden = false;
    error.textContent = '';
    button.disabled = picker.disabled = true;
    let upload;
    try {
      if (file) {
        upload = await api.upload(file, (n, total) => {
          error.textContent = `上传中 ${Math.floor((100 * n) / total)}%`;
        }, controller.signal);
      }
      const { id } = await request(upload ? '/api/imports/video' : '/api/imports', {
        method: 'POST', body: upload ? { upload_id: upload.id } : { code: field.value.trim() }
      });
      dialog.close();
      await refresh(id, false);
    } catch (err) {
      if (upload) await request('/api/uploads/' + upload.id, { method: 'DELETE' }).catch(() => {});
      if (!controller.signal.aborted) fail(err);
    } finally {
      dialog.removeEventListener('close', cancel);
      button.disabled = picker.disabled = false;
      field.value = picker.value = '';
    }
  }
  $('#receive').onsubmit = (event) => {
    event.preventDefault();
    if (!/^[A-Za-z0-9_-]{24}$/.test(field.value.trim())) return fail(Error('请粘贴命令行生成的 24 位导入码。'));
    receive();
  };
  picker.onchange = () => picker.files[0] && receive(picker.files[0]);
  dialog.onclose = () => (field.value = '');
  error.hidden = true;
  contents.textContent = '正在统计…';
  dialog.showModal();
  load().catch(fail);
}
