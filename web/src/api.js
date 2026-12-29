/** Asks the server. Throws an Error with a text that can be shown to the person. */
export const api = async (path, { method = 'GET', body } = {}) => {
  const isForm = body instanceof FormData;
  let response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: body && !isForm ? { 'Content-Type': 'application/json' } : {},
      body: isForm ? body : body && JSON.stringify(body),
    });
  } catch {
    throw new Error('No connection to the server. Your text is still here, so try again.');
  }
  const data = await response.json().catch(() => null);
  if (response.ok && data) return data;

  const detail = data?.detail;
  const text = Array.isArray(detail) ? detail.map((d) => d.msg.replace('Value error, ', '')).join('. ') : detail;
  throw Object.assign(new Error(text || 'Something went wrong. Try again.'), { status: response.status });
};
