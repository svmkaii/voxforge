import { invoke, isTauri } from '@tauri-apps/api/core';

const params = new URLSearchParams(typeof location === 'undefined' ? '' : location.hash.slice(1));
const token = params.get('token') ?? (typeof sessionStorage === 'undefined' ? '' : sessionStorage.getItem('voxforge-session')) ?? '';
if (params.has('token')) {
  sessionStorage.setItem('voxforge-session', token);
  history.replaceState(null, '', location.pathname);
}

export async function api<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  if (isTauri()) {
    return invoke<T>('service_request', { path: '/api' + path, method, body: body ?? null });
  }
  const response = await fetch('/api' + path, {
    method, headers: { 'X-Voxforge-Token': token, 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const payload = await response.json();
  if (!response.ok) {
    const detail = payload.detail;
    throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail ?? payload));
  }
  return payload as T;
}

export async function uploadVoice(file: File, metadata: Record<string, string>): Promise<unknown> {
  const form = new FormData();
  form.set('file', file);
  for (const [key, value] of Object.entries(metadata)) form.set(key, value);
  const response = await fetch('/api/models/upload', {
    method: 'POST', headers: { 'X-Voxforge-Token': token }, body: form,
  });
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail));
  return data;
}

export async function exportVoice(id: string) {
  if (isTauri()) {
    const { save } = await import('@tauri-apps/plugin-dialog');
    const destination = await save({ defaultPath: 'voxforge-' + id + '.zip', filters: [{ name: 'Archive', extensions: ['zip'] }] });
    if (destination) await invoke('export_model', { modelId: id, destination });
    return;
  }
  const response = await fetch('/api/models/' + id + '/export', { headers: { 'X-Voxforge-Token': token } });
  if (!response.ok) throw new Error('Export impossible : ' + await response.text());
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement('a');
  link.href = url; link.download = 'voxforge-' + id + '.zip'; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function formatMetric(value: number | null | undefined, unit = 'ms'): string {
  return value == null || !Number.isFinite(value) ? 'Non mesuré' : `${value.toFixed(1)} ${unit}`;
}

export function deviceSelection(id: string, list: { id: number; identity: string }[]) {
  if (id === '') return { id: null, identity: null };
  const item = list.find(device => device.id === Number(id));
  if (!item) throw new Error('Périphérique absent. Actualisez la liste.');
  return { id: item.id, identity: item.identity };
}
