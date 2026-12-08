export class ApiError extends Error {
  constructor(status, message, code, retryAfter) {
    super(message); this.status = status; this.code = code; this.retryAfter = retryAfter;
  }
}
function url(path, params) {
  const u = new URL('/api' + path, location.origin);
  for (const [k, v] of Object.entries(params || {})) {
    if (v === null || v === undefined || v === '') continue;
    u.searchParams.set(k, v);
  }
  return u;
}
async function req(method, path, { params, body } = {}) {
  let res;
  try {
    res = await fetch(url(path, params), {
      method,
      headers: body ? { 'Content-Type': 'application/json', Accept: 'application/json' } : { Accept: 'application/json' },
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(0, 'Cannot reach the server. Check that it is running on 127.0.0.1:8104.');
  }
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { /* non-JSON body */ }
  if (!res.ok) {
    let msg = data && data.error && data.error.message;
    if (!msg && data && Array.isArray(data.detail)) msg = data.detail.map((d) => d.msg).join('; ');
    throw new ApiError(res.status, msg || `Request failed (${res.status})`, data && data.error && data.error.code, res.headers.get('Retry-After'));
  }
  return data;
}
export const api = {
  get: (p, params) => req('GET', p, { params }),
  post: (p, body) => req('POST', p, { body }),
  put: (p, body) => req('PUT', p, { body }),
  href: (p, params) => { const u = url(p, params); return u.pathname + u.search; },
};
