import { defineConfig } from '@playwright/test';

export default defineConfig({
  testMatch: ['workspace.spec.mjs', 'inventory.spec.mjs', 'lumo-install.spec.mjs', 'paired-session.spec.mjs', 'drive-backup.spec.mjs', 'shared-browser.spec.mjs', 'share-latency.spec.mjs'],
  use: { baseURL: 'http://127.0.0.1:4178', channel: 'chrome', reducedMotion: 'reduce' },
  webServer: {
    command: 'pnpm --dir ../../apps/desktop exec vite preview --host 127.0.0.1 --port 4178 --strictPort',
    url: 'http://127.0.0.1:4178',
    reuseExistingServer: false
  }
});
