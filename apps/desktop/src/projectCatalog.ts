export type Project = { id: string; name: string; status: string; created_utc_us: number };
type Command = 'create_project' | 'list_projects' | 'get_project';
// Official Tauri global API, enabled by withGlobalTauri; no new JS dependency.
export function invokeProject<T>(command: Command, request: object): Promise<T> {
  const api = (window as Window & { __TAURI__?: { core: { invoke: <R>(command: string, args: object) => Promise<R> } } }).__TAURI__;
  if (!api) return Promise.reject({ code: 'unavailable', message: 'Open DEV-MAN in the desktop application to use projects.' });
  return api.core.invoke<T>(command, { request });
}
