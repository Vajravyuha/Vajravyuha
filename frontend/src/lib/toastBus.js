// Tiny pub/sub for toast notifications. Any module can publish without
// prop-drilling; <Toasts/> subscribes and renders.
const listeners = new Set();

export function publishToast(toast) {
  const item = {
    id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    title: toast?.title || String(toast || ''),
    body: toast?.body || '',
    tone: toast?.tone || 'info', // info | success | warn | danger
    createdAt: Date.now()
  };
  listeners.forEach((listener) => listener(item));
  return item.id;
}

export function subscribeToasts(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}
