async function request(path, {method = 'GET', data, format = 'json', timeout = 15000} = {}) {
  const controller = new AbortController();
  const deadline = setTimeout(() => controller.abort(), timeout);
  try {
    const response = await fetch(path, {
      method, signal: controller.signal, cache: 'no-store',
      ...(data && {headers: {'Content-Type':'application/json'}, body: JSON.stringify(data)})
    });
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      const message = typeof error.detail === 'string' ? error.detail : 'Request failed (' + response.status + ').';
      throw Object.assign(new Error(message), {status:response.status});
    }
    return await response[format]();
  } catch (error) {
    if (error.name === 'AbortError') throw new Error('The request timed out. Check session history before trying again.');
    if (error instanceof TypeError) throw new Error('Could not connect to the research server.');
    throw error;
  } finally {
    clearTimeout(deadline);
  }
}

const root = '/api/sessions';
export const api = {
  list: () => request(root),
  get: id => request(root + '/' + id),
  create: data => request(root, {method:'POST', data, timeout:25000}),
  sources: id => request(root + '/' + id + '/sources'),
  reload: id => request(root + '/' + id + '/reload', {method:'POST'}),
  approve: (id, data) => request(root + '/' + id + '/approve', {method:'POST', data}),
  pdf: id => request(root + '/' + id + '/export/pdf', {format:'blob',timeout:45000}),
  artifact: (id, ext) => request('/exports/session_' + id + '.' + ext, {format:'blob'})
};
