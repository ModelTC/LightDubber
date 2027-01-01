let csrf = '';
export async function request(path, { method = 'GET', body, headers = {}, signal } = {}) {
  const options = { method, credentials: 'same-origin', headers: { ...headers }, signal };
  if (method !== 'GET') options.headers['X-CSRF-Token'] = csrf;
  if (body !== undefined) {
    if (body instanceof Blob) options.body = body;
    else {
      options.headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(body);
    }
  }
  const response = await fetch(path, options);
  const type = response.headers.get('content-type') || '';
  const data = type.includes('application/json') ? await response.json() : await response.text();
  if (!response.ok) {
    const message =
      typeof data === 'string'
        ? data
        : typeof data.detail === 'string'
          ? data.detail
          : JSON.stringify(data.detail || data);
    const error = new Error(message || `请求失败 (${response.status})`);
    error.status = response.status;
    throw error;
  }
  return data;
}
export const api = {
  async bootstrap() {
    const data = await request('/api/bootstrap');
    csrf = data.csrf_token;
    return data;
  },
  catalog: () => request('/api/studio/catalog'),
  list: () => request('/api/studio/workflows'),
  get: (id) => request(`/api/studio/workflows/${id}`),
  create: (name, graph) => request('/api/studio/workflows', { method: 'PUT', body: { name, graph } }),
  save: (id, name, graph, revision) =>
    request(`/api/studio/workflows/${id}`, { method: 'PUT', body: { name, graph, revision } }),
  run: (id, target, revision, check_language) =>
    request(`/api/studio/workflows/${id}/run`, { method: 'POST', body: { target, revision, check_language } }),
  runGraph: (id, run) => request(`/api/studio/workflows/${id}/runs/${run}/graph`),
  versions: (id) => request(`/api/studio/workflows/${id}/versions`),
  runState: (id, run) => request(`/api/studio/workflows/${id}/runs/${run}`),
  nodeState: (id, run, node) => request(`/api/studio/workflows/${id}/runs/${run}/nodes/${node}`),
  cancel: (id, run) =>
    request(`/api/studio/workflows/${id}/runs/${run}/cancel`, { method: 'POST', body: {} }),
  async upload(file, onProgress, signal) {
    const initial = await request('/api/uploads', {
      method: 'POST',
      body: { filename: file.name, size: file.size },
      signal
    });
    let offset = initial.offset;
    while (offset < file.size) {
      const chunk = file.slice(offset, Math.min(file.size, offset + initial.chunk_bytes));
      const result = await request(`/api/uploads/${initial.upload_id}`, {
        method: 'PUT',
        body: chunk,
        headers: { 'Upload-Offset': String(offset), 'Content-Type': 'application/octet-stream' },
        signal
      });
      offset = result.offset;
      onProgress(offset, file.size);
    }
    return {
      id: initial.upload_id,
      name: file.name,
      size: file.size,
      url: `/api/studio/uploads/${initial.upload_id}/source`
    };
  }
};
