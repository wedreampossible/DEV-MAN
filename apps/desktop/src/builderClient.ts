type Command =
  | 'builder_list_templates'
  | 'builder_list_plans'
  | 'builder_create_plan'
  | 'builder_get_plan'
  | 'builder_list_inventory'
  | 'builder_create_item'
  | 'builder_update_item'
  | 'builder_set_task'
  | 'builder_set_decision'
  | 'builder_get_parts'
  | 'builder_set_part'
  | 'builder_finish_build'
  | 'builder_list_restock'
  | 'builder_receive_part';

export function invoke<T>(command: Command, args: object = {}): Promise<T> {
  const api = (
    window as Window & {
      __TAURI__?: {
        core: { invoke: <R>(cmd: string, args: object) => Promise<R> };
      };
    }
  ).__TAURI__;
  if (!api) {
    return Promise.reject({
      code: 'unavailable',
      message: 'Open DEV-MAN in the desktop application to use Project Builder.',
    });
  }
  return api.core.invoke<T>(command, args);
}

export function message(error: unknown): string {
  if (typeof error === 'object' && error !== null && 'message' in error) {
    const e = error as { code?: string; message: unknown };
    return `${e.code ? `${e.code}: ` : ''}${String(e.message)}`;
  }
  return String(error);
}

