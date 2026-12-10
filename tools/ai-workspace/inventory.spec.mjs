import { expect, test } from '@playwright/test';

test('plan, use, finish and replenish project parts from Device Inventory', async ({ page }) => {
  await page.addInitScript(() => {
    const project = '00000000000000000000000000000001';
    const item = { id: '00000000000000000000000000000002', name: 'Fan', quantity: 5, kind: 'hardware',
      retired: false, identified: true, revision: 1, manufacturer: '', model: '', verification: 'verified',
      capabilities: '', notes: '' };
    const summary = { project_id: project, template_name: 'Field box', template_id: 'field-box', tasks_done: 0,
      tasks_total: 0, created_utc_us: 10, updated_utc_us: 10 };
    const line = { item_id: item.id, name: item.name, planned: 0, used: 0, received: 0 };
    let stage = 'planning';
    let stale = true;
    window.writes = [];
    window.__TAURI__ = { core: { invoke: async (command, { request } = {}) => {
      switch (command) {
        case 'list_projects':
        case 'builder_list_templates': return [];
        case 'builder_list_plans': return [summary];
        case 'builder_get_plan': return { summary, tasks: [], requirements: [], prerequisites: [] };
        case 'builder_list_inventory': return [{ ...item }];
        case 'builder_get_parts': return { stage, parts: line.planned ? [{ ...line }] : [] };
        case 'builder_set_part':
          if (request.project_id !== project || request.item_id !== item.id ||
            request.expected_planned !== line.planned || request.expected_used !== line.used) throw Error('Bad part request');
          item.quantity -= request.used - line.used;
          line.used = request.used;
          line.planned = request.planned;
          break;
        case 'builder_finish_build':
          if (request.project_id !== project) throw Error('Bad finish request');
          item.quantity -= line.planned - line.used;
          line.used = line.planned;
          stage = request.stage;
          break;
        case 'builder_list_restock':
          return stage !== 'planning' && line.used > line.received ?
            [{ ...line, project_id: project, template_name: summary.template_name }] : [];
        case 'builder_receive_part':
          if (stale) { stale = false; throw Error('Stock changed. Refresh and try again.'); }
          if (request.expected_received !== line.received || request.project_id !== project || request.item_id !== item.id)
            throw Error('Bad receipt request');
          item.quantity += request.received - line.received;
          line.received = request.received;
          break;
        default: throw Error('Unexpected command ' + command);
      }
      window.writes.push([command, { ...request }]);
    } } };
  });

  await page.goto('/');
  await page.getByRole('button', { name: 'Device Inventory', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Device Inventory' })).toBeVisible();
  await expect(page.getByText('Component & Software Inventory')).toBeVisible();
  await page.getByRole('button', { name: 'My builds', exact: true }).click();
  await page.getByRole('button', { name: /Field box/ }).click();
  await page.getByLabel('Inventory part').selectOption({ label: 'Fan · 5 on hand' });
  await page.getByLabel('Planned units').fill('3');
  await page.getByRole('button', { name: 'Save quantity' }).click();
  await expect(page.getByText('3 planned · 0 used · 5 on hand')).toBeVisible();

  await page.getByRole('spinbutton', { name: 'Units to use for Fan' }).fill('1');
  await page.getByRole('button', { name: 'Record use' }).click();
  await expect(page.getByText('3 planned · 1 used · 4 on hand')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Record use' })).toBeDisabled();
  await page.getByRole('button', { name: 'Mark built' }).click();
  await expect(page.getByText('3 planned · 3 used · 2 on hand')).toBeVisible();
  await page.getByRole('button', { name: 'Mark sold' }).click();
  await expect(page.getByText('Sold', { exact: true })).toBeVisible();
  await expect(page.getByText('3 planned · 3 used · 2 on hand')).toBeVisible();

  await page.getByRole('button', { name: 'View repurchase list' }).click();
  await expect(page.getByText('3 to buy · 0 received')).toBeVisible();
  const delivered = page.getByRole('spinbutton', { name: 'Delivered units for Fan' });
  const receive = page.getByRole('button', { name: 'Receive into stock' });
  await delivered.fill('2');
  await receive.click();
  await expect(page.getByRole('alert')).toHaveText('Stock changed. Refresh and try again.');
  await expect(receive).toBeDisabled();
  await delivered.fill('2');
  await receive.click();
  await expect(page.getByText('1 to buy · 2 received')).toBeVisible();
  await delivered.fill('1');
  await receive.click();
  await expect(page.getByText('All caught up. No outstanding replacement parts.')).toBeVisible();
  await page.getByRole('button', { name: 'View stock on hand' }).click();
  await expect(page.getByText('5 on hand', { exact: true })).toBeVisible();
  expect(await page.evaluate(() => window.writes.filter(([op]) => op === 'builder_receive_part')
    .map(([,r]) => [r.expected_received, r.received]))).toEqual([[0, 2], [2, 3]]);
});

test('a new builder goes from an empty library to a template, checklist and inventory item', async ({ page }) => {
  await page.addInitScript(() => {
    const project = '00000000000000000000000000000001';
    const requirement = { key: 'fan', kind: 'hardware', name: 'Cooling fan', description: 'Cool the enclosure.', quantity: 1,
      optional: false, keywords: ['cooling'] };
    const task = { key: 'layout', phase: 'Design', title: 'Sketch the enclosure', detail: 'Mark where the fan will sit.' };
    const template = { id: 'field-box', name: 'Field box', version: 1, category: 'Hardware', summary: 'Build a portable enclosure.',
      prerequisites: ['Choose an enclosure.'], requirements: [requirement], tasks: [task] };
    let built = false;
    const summary = { project_id: project, template_id: template.id, template_name: template.name, tasks_done: 0, tasks_total: 1,
      created_utc_us: 10, updated_utc_us: 10 };
    const storedTask = { ...task, id: 1, completed_utc_us: null };
    const req = { ...requirement, id: 2, status: 'missing', confirmed: [], incompatible: [], links: [] };
    const plan = { summary, tasks: [storedTask], requirements: [req], prerequisites: [...template.prerequisites] };
    const items = [];
    window.matchWrites = 0;
    window.__TAURI__ = { core: { invoke: async (command, { request } = {}) => {
      switch (command) {
        case 'list_projects': return [];
        case 'builder_list_plans': return built ? [summary] : [];
        case 'builder_list_templates': return [template];
        case 'builder_create_plan':
          if (built || request.template_id !== template.id) throw Error('Invalid template');
          built = true;
          return plan;
        case 'builder_get_plan': return plan;
        case 'builder_list_inventory': return [...items];
        case 'builder_get_parts': return { stage: 'planning', parts: [] };
        case 'builder_create_item':
          if (!request.item.identified || request.item.verification !== 'unverified') throw Error('Changed input defaults');
          items.push({ ...request.item, id: '00000000000000000000000000000002', retired: false, revision: 1 });
          return items[0];
        case 'builder_set_task':
          storedTask.completed_utc_us = request.completed ? 100 : null;
          summary.tasks_done = request.completed ? 1 : 0;
          return storedTask;
        case 'builder_set_decision':
          req.links = [{ item_id: request.item_id, decision: request.decision }];
          req.status = request.decision;
          window.matchWrites++;
          return;
        default: throw Error('Unexpected command ' + command);
      }
    } } };
  });
  await page.goto('/');
  await page.getByRole('button', { name: 'Project Builder', exact: true }).click();
  await page.getByRole('button', { name: 'Browse templates' }).click();
  await page.getByLabel('Find a template').fill('unknown');
  await expect(page.getByText('No templates match your search.')).toBeVisible();
  await page.getByRole('button', { name: 'Clear filters' }).click();
  await page.getByRole('button', { name: /Field box/ }).click();
  await expect(page.getByRole('heading', { name: 'Field box' })).toBeFocused();
  await page.getByText('What you’ll need', { exact: true }).click();
  await expect(page.getByText('Cool the enclosure.')).toBeVisible();
  await page.getByRole('button', { name: 'Start this build' }).click();
  await expect(page.getByRole('heading', { name: 'Sketch the enclosure' })).toBeVisible();
  await page.getByRole('button', { name: 'Mark task complete' }).click();
  await expect(page.getByText('1 of 1 tasks complete')).toBeVisible();
  await page.getByRole('button', { name: 'Review parts & completion' }).click();
  await page.getByRole('button', { name: 'Add a part to inventory' }).click();
  await expect(page.getByRole('textbox', { name: 'Item name' })).toBeFocused();
  await page.getByLabel('Item name', { exact: true }).fill('Quiet fan');
  await page.getByLabel('Quantity on hand').fill('4');
  await page.getByRole('button', { name: 'Save item' }).click();
  await page.getByRole('button', { name: 'Return to Field box' }).click();
  await expect(page.getByLabel('Inventory part')).toContainText('Quiet fan · 4 on hand');
  await page.getByRole('button', { name: 'Match equipment' }).click();
  await page.locator('summary').filter({ hasText: 'Cooling fan' }).click();
  await page.getByRole('button', { name: 'Confirm match' }).click();
  await expect(page.getByRole('button', { name: 'Clear match' })).toBeVisible();
  await expect(page.getByText(/4 on hand/)).toBeVisible();
  expect(await page.evaluate(() => window.matchWrites)).toBe(1);
});
