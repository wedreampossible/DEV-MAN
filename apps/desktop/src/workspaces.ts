export const destinations = [
  { name: 'Overview', label: 'Home', icon: 'home', group: 'Workspace', search: 'developer workspace home projects builds briefs' },
  { name: 'Projects', label: 'Projects', icon: 'folder', group: 'Workspace', search: 'my saved ideas catalog name' },
  { name: 'Project Builder', label: 'Project Builder', icon: 'layers', group: 'Workspace', search: 'templates checklist make build plan' },
  { name: 'AI Collaboration', label: 'AI Collaboration', icon: 'spark', group: 'Workspace', search: 'assistants coding chat Lumo Gemini Meta Muse Grok Duck Codex local Ollama' },
  { name: 'Device Inventory', label: 'Device Inventory', icon: 'box', group: 'Tools', search: 'stock equipment parts materials buy restock repurchase' },
  { name: 'Project Command Center', label: 'Project checkup', icon: 'check', group: 'Tools', search: 'readiness progress validation requirements' },
  { name: 'System Intelligence', label: 'This computer', icon: 'monitor', group: 'Tools', search: 'RAM CPU GPU hardware storage discover' },
  { name: 'Development Tools', label: 'Development Tools', icon: 'tools', group: 'Tools', search: 'installed software IDE SDK developer check' },
  { name: 'DEV-OPS', label: 'DEV-OPS', icon: 'radio', group: 'Tools', search: 'DEV-OPS DEV-NODE RF lab SDR LoRa Meshtastic GQRX waterfall OpenWrt router briefings wireless guardian' },
  { name: 'DEV-NAS', label: 'DEV-NAS', icon: 'box', group: 'Tools', search: 'DEV-NAS NAS storage Jellyfin stream MiniDLNA Aria2 AriaNg qBittorrent download Nextcloud FileBrowser WebDAV SMB NFS OpenWrt DEV-ROUTER' },
  { name: 'Fleet & Tools', label: 'Fleet & Tools', icon: 'layers', group: 'Tools', search: 'Fleet registry DEV-BRAIN DEV-NAS DEV-NODE DEV-HEART OnePlus NetHunter Ventoy Etcher WoeUSB ESP32 Backup Recovery DEV-RESTORE CLI prompts templates Muse Antigravity' },
  { name: 'Evidence & Backups', label: 'DEV-MAN SYNC', icon: 'folder', group: 'Tools', search: 'DEV-MAN SYNC QR share Nextcloud off-grid USB Google Drive backup sync restore verify copies schedule' },
  { name: 'Workspace guide', label: 'Workspace guide', icon: 'book', group: 'Learn', search: 'beginner learn tutorial help sign in safety upcoming features' },
  { name: 'Firmware & Source', label: 'Firmware & Source', icon: 'layers', group: 'Preview', search: 'upstream releases' },
  { name: 'Jobs & Approvals', label: 'Jobs & Approvals', icon: 'check', group: 'Preview', search: 'automation planned' },
];
export const routeFor = (name: string) => destinations.find(d => d.name === name || d.label === name);
