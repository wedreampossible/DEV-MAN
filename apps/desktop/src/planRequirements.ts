type AdminPlanItem = {
  state: 'candidate' | 'already_installed';
  install_method: string;
  requires_admin: boolean;
};

export function planAdminRequirement(requiresAdmin: boolean, items: readonly AdminPlanItem[]): string {
  if (requiresAdmin) return 'Would be required';
  if (items.some(item => item.state === 'candidate' && item.install_method === 'npm')) {
    return 'May be required; npm global prefix not checked';
  }
  return 'Not required by this selection';
}

export function itemAdminRequirement(item: Pick<AdminPlanItem, 'install_method' | 'requires_admin'>): string {
  if (item.requires_admin) return 'admin required';
  if (item.install_method === 'npm') return 'admin may be required (prefix not checked)';
  return 'admin not required';
}
