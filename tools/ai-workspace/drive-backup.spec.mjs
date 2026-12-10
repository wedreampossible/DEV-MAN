import { expect, test } from '@playwright/test';

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    window.backup = {
      report: { service: 'missing', configured: false, schedule: 'off', phase: 'idle', last_verified: null },
      calls: []
    };
    window.__TAURI__ = { core: { invoke: async (command, args) => {
      if (command !== 'drive_backup') throw new Error('Unavailable in the backup fixture');
      const action = args.request.action;
      window.backup.calls.push(args.request);
      if (action === 'start') window.backup.report.phase = 'queued';
      return structuredClone(window.backup.report);
    } } };
  });
  await page.goto('/');
  await page.getByRole('button', { name: 'Evidence & Backups', exact: true }).click();
});

test('a clean PC has setup guidance and cannot submit a backup', async ({ page }) => {
  const pane = page.getByRole('region', { name: 'Google Drive backup' });
  await expect(pane.getByText('Service not installed', { exact: true })).toBeVisible();
  await expect(pane.getByText(/Set up the DEV-MAN Drive agent/)).toBeVisible();
  await expect(pane.getByRole('button', { name: 'Back up now' })).toBeDisabled();
  await expect(pane.getByText('No verified backup recorded', { exact: true })).toBeVisible();
  await page.evaluate(() => { window.backup.report.service = 'installed'; });
  await pane.getByRole('button', { name: 'Refresh status' }).click();
  await expect(pane.getByText('Setup required', { exact: true })).toBeVisible();
  await expect(pane.getByText('~/.local/bin/devman-drive-connect', { exact: true })).toBeVisible();
  expect(await page.evaluate(() => window.backup.calls.every(r => r.action === 'status'))).toBe(true);
});

test('queue acceptance and failure preserve the last verified result', async ({ page }) => {
  const pane = page.getByRole('region', { name: 'Google Drive backup' });
  await page.evaluate(() => Object.assign(window.backup.report,
    { service: 'installed', configured: true, schedule: 'scheduled' }));
  await pane.getByRole('button', { name: 'Refresh status' }).click();
  await expect(pane.getByText('Configured', { exact: true })).toBeVisible();
  await expect(pane.getByText('Automatic backups are scheduled.')).toBeVisible();
  await pane.getByRole('button', { name: 'Back up now' }).click();
  await expect(pane.getByRole('status')).toContainText('Backup queued');
  await expect(pane.getByRole('button', { name: 'Back up now' })).toBeDisabled();
  await expect(pane.getByText('No verified backup recorded')).toBeVisible();

  await page.evaluate(() => { window.backup.report.phase = 'running'; });
  await pane.getByRole('button', { name: 'Refresh status' }).click();
  await expect(pane.getByRole('status')).toContainText('Backup in progress');
  await expect(pane.locator('time')).toHaveCount(0);
  await page.evaluate(() => Object.assign(window.backup.report,
    { phase: 'idle', last_verified: { completed_at: '2026-12-09T12:00:00Z', files: 135, bytes: 2048 } }));
  await pane.getByRole('button', { name: 'Refresh status' }).click();
  await expect(pane.locator('time')).toHaveAttribute('datetime', '2026-12-09T12:00:00Z');
  await expect(pane.getByText(/135 files · 2 KiB/)).toBeVisible();
  await page.evaluate(() => { window.backup.report.phase = 'failed'; });
  await pane.getByRole('button', { name: 'Refresh status' }).click();
  await expect(pane.getByRole('status')).toContainText('latest backup attempt failed');
  await expect(pane.locator('time')).toHaveAttribute('datetime', '2026-12-09T12:00:00Z');
  expect(await page.evaluate(() => window.backup.calls.filter(r => r.action === 'start'))).toEqual([{action:'start'}]);
});
