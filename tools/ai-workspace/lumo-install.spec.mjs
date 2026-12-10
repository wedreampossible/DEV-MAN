import { expect, test } from '@playwright/test';

test('a clean desktop can check, cancel or install Lumo before opening it', async ({ page }) => {
  await page.addInitScript(() => {
    window.actions = [];
    window.installed = false;
    window.__TAURI__ = { core: { invoke: async (command, args) => {
      if (command === 'list_projects') return [];
      if (command === 'ai_list_models') return { models: [] };
      if (command === 'scan_tools') return { tools: [], profiles: [], system: { pretty_name: 'Ubuntu' } };
      if (command !== 'open_provider_session') throw new Error('Unexpected command');
      const { provider, action } = args.request;
      if (provider !== 'lumo') throw new Error('Unexpected provider');
      if (action === 'workspace') return { message: '', workspace: '/tmp/sample' };
      window.actions.push(action);
      if (action === 'client') return { message: 'Opened Lumo Desktop.' };
      if (action === 'install') {
        if (window.failInstall) throw new Error('The download failed Proton’s SHA-512 check.');
        window.installed = true;
      }
      return { installed: window.installed, supported: true,
        message: window.installed ? 'Lumo Desktop is installed.' : 'Lumo Desktop is available to install on this computer.' };
    } } };
  });
  await page.goto('/');
  // Access the same setup panel from the normal tool inventory.
  await page.getByRole('button', { name: 'Development Tools', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Install Lumo Desktop', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'AI Collaboration', exact: true }).click();
  const open = page.getByRole('button', { name: 'Open Lumo Desktop', exact: true });
  await open.click();
  const dialog = page.getByRole('dialog', { name: 'Install Lumo Desktop' });
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button', { name: 'Cancel' }).click();
  await expect(dialog).toHaveCount(0);
  expect(await page.evaluate(() => window.actions.filter(a => a !== 'inspect'))).toEqual([]);

  await page.evaluate(() => { window.failInstall = true; });
  await open.click();
  await dialog.getByRole('button', { name: 'Download and install' }).click();
  await expect(page.getByText('The download failed Proton’s SHA-512 check.')).toBeVisible();
  expect(await page.evaluate(() => window.actions.filter(a => a !== 'inspect'))).toEqual(['install']);

  await page.evaluate(() => { window.failInstall = false; });
  await open.click();
  await dialog.getByRole('button', { name: 'Download and install' }).click();
  await expect(page.getByText('Lumo Desktop is installed.')).toBeVisible();
  await expect(page.getByText('Opened Lumo Desktop.')).toBeVisible();
  await open.click();
  await expect(dialog).toHaveCount(0);
  expect(await page.evaluate(() => window.actions.filter(a => a !== 'inspect'))).toEqual(['install', 'install', 'client', 'client']);
});
