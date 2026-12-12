export const destinations = [
  { name: 'Overview', label: 'Home', icon: 'home', group: 'Workspace', search: 'developer workspace home projects builds briefs' },
  { name: 'Projects', label: 'Projects', icon: 'folder', group: 'Workspace', search: 'my saved ideas catalog name' },
  { name: 'Project Builder', label: 'Project Builder', icon: 'layers', group: 'Workspace', search: 'templates checklist make build plan' },
  { name: 'AI Collaboration', label: 'AI Collaboration', icon: 'spark', group: 'Workspace', search: 'assistants coding chat Lumo Gemini Meta Muse Grok Duck Codex local Ollama' },
  { name: 'Device Inventory', label: 'Device Inventory', icon: 'box', group: 'Tools', search: 'stock equipment parts materials buy restock repurchase' },
  { name: 'Project Command Center', label: 'Project checkup', icon: 'check', group: 'Tools', search: 'readiness progress validation requirements' },
  { name: 'System Intelligence', label: 'This computer', icon: 'monitor', group: 'Tools', search: 'RAM CPU GPU hardware storage discover' },
  { name: 'Development Tools', label: 'Development Tools', icon: 'tools', group: 'Tools', search: 'installed software IDE SDK developer check' },
  { name: 'DEV-NODE & RF Lab', label: 'DEV-NODE & RF Lab', icon: 'radio', group: 'Tools', search: 'DEV-NODE RF lab SDR LoRa Meshtastic GQRX waterfall OpenWrt router briefings wireless guardian' },
  { name: 'Evidence & Backups', label: 'DEV-MAN SYNC', icon: 'folder', group: 'Tools', search: 'DEV-MAN SYNC QR share Nextcloud off-grid USB Google Drive backup sync restore verify copies schedule' },
  { name: 'Workspace guide', label: 'Workspace guide', icon: 'book', group: 'Learn', search: 'beginner learn tutorial help sign in safety upcoming features' },
  { name: 'Firmware & Source', label: 'Firmware & Source', icon: 'layers', group: 'Preview', search: 'upstream releases' },
  { name: 'Jobs & Approvals', label: 'Jobs & Approvals', icon: 'check', group: 'Preview', search: 'automation planned' },
];
export const routeFor = (name: string) => destinations.find(d => d.name === name || d.label === name);
