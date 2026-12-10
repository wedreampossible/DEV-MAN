import { expect, test } from '@playwright/test';
import { readFile } from 'node:fs/promises';

const catalog = JSON.parse(await readFile(new URL('../../apps/desktop/src/providerCatalog.json', import.meta.url)));

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    window.requests = [];
    Object.defineProperty(navigator, 'clipboard', { value: { writeText: async text => { window.copied = text; } } });
    window.__TAURI__ = { core: { invoke: async (command, args) => {
      if (command === 'list_projects') {
        if (window.catalogError) throw new Error('Catalog temporarily unavailable');
        return window.catalogProjects ?? [];
      }
      if (command === 'create_project') {
        const project = {id:'p-1',name:args.request.name,status:'planned',created_utc_us:1710000000000000};
        (window.catalogProjects ??= []).push(project);
        return project;
      }
      if (command === 'get_project') return window.catalogProjects.find(project => project.id === args.request.id);
      if (command === 'builder_list_plans') return window.homeBuilds ?? [];
      if (command === 'builder_get_plan') {
        const summary = window.homeBuilds.find(build => build.project_id === args.request.project_id);
        return {summary,prerequisites:[],requirements:[],tasks:[]};
      }
      if (command === 'ai_list_models') return { models: ['test-model'] };
      if (command === 'provider_brief_inbox') return args.request.action === 'poll' ? window.nextProposal : null;
      if (command === 'open_provider_session') {
        if (args.request.action === 'workspace') return {message:'', workspace:'/work/project', connector_argument:'/opt/devman/tools/ai-workspace/server.mjs', coding_connector:'/opt/devman/tools/ai-workspace/coding-server.mjs'};
        if (args.request.action === 'choose_workspace') return {message:'Future coding sessions will use this folder.',workspace:'/work/second-project'};
        if (args.request.action === 'inspect') return {message:'Lumo Desktop is installed.',installed:true,supported:true};
        window.requests.push(args.request);
        if (window.failProvider) throw new Error('Set a default web browser and try again.');
        return { message: 'Opened provider.', connector_argument: args.request.provider === 'lumo' ? '/opt/devman/tools/ai-workspace/server.mjs' : null };
      }
      throw new Error('Unavailable in browser fixture');
    } } };
  });
  await page.goto('/');
});

test('all providers have chat and reviewed coding handoff, with separate native sign-in options', async ({ page }) => {
  await page.keyboard.press('Control+k');
  const search = page.getByRole('searchbox', { name: 'Find a workspace' });
  await expect(search).toBeFocused();
  await search.fill('ai collab');
  await search.press('Enter');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  expect(await page.locator('main').evaluate(el => el.getAnimations().length)).toBe(0);
  const providers = page.getByRole('article', { name: 'AI provider sessions' });
  const brief = providers.getByLabel('Project brief');
  await expect(providers.getByRole('button', { name: 'Code in chat' })).toBeDisabled();
  await brief.fill('Review this sample project.');
  const expected = [];
  for (const p of catalog) {
    await providers.getByRole('combobox').selectOption(p.id);
    for (const [name, action] of [['Open chat','chat'],['Code in chat','chat'], ...(p.client ? [[`Open ${p.client}`,'client'],['Client setup','setup']] : [])]) {
      await providers.getByRole('button',{name,exact:true}).click();
      expected.push({provider:p.id,action});
    }
  }
  expect(await page.evaluate(() => window.copied)).toBe('Review this sample project.');
  await providers.getByText('OpenAI API key',{exact:true}).click();
  await providers.getByRole('button',{name:'Open API-key chat'}).click();
  expect(await page.evaluate(() => window.requests)).toEqual([...expected,{provider:'openai_api',action:'client'}]);
  await page.evaluate(() => { window.failProvider = true; });
  await providers.getByRole('button',{name:'Open chat',exact:true}).click();
  await expect(providers.getByText('Set a default web browser and try again.')).toBeVisible();
  await page.getByRole('button', { name: /Switch workspace/ }).click();
  await search.fill('no matching tab');
  await expect(page.getByText('No matching workspace.')).toBeVisible();
  await search.press('Escape');
  await expect(page.getByRole('dialog')).toHaveCount(0);
});

test('creative starter and Lumo proposal stay local until an explicit handoff', async ({ page }) => {
  await page.getByRole('button',{name:'New project',exact:true}).click();
  await page.getByLabel('Project name').fill('Photo contact sheet');
  await page.getByRole('button',{name:'Create Project',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Photo contact sheet'})).toBeVisible();
  await page.getByRole('button',{name:'Home',exact:true}).click();
  await page.getByRole('button',{name:'Draft a project brief'}).click();
  await page.getByText('Use an example',{exact:true}).click();
  await page.getByRole('button',{name:/Plan a photo series/}).click();
  await page.getByRole('button',{name:'Prepare my brief'}).click();
  await page.getByRole('button',{name:'Choose an assistant'}).click();
  const brief = page.getByLabel('Project brief');
  await expect(brief).toHaveValue(/camera, lenses and lighting/);
  await page.getByRole('button',{name:'Open Lumo Desktop'}).click();
  await expect(page.getByText('/opt/devman/tools/ai-workspace/server.mjs')).toBeVisible();
  await expect(page.getByText('/opt/devman/tools/ai-workspace/coding-server.mjs')).toBeVisible();
  await page.getByRole('button',{name:'Change folder'}).click();
  await expect(page.getByText('/work/second-project',{exact:true})).toHaveCount(2);
  await page.getByText('Receive a brief from a connected assistant').click();
  await page.evaluate(() => { window.nextProposal = 'Implement a photo contact sheet.'; });
  await page.getByLabel('Open draft inbox for this session').check();
  await expect(page.getByLabel('Incoming coding brief')).toHaveValue('Implement a photo contact sheet.');
  await page.getByRole('button',{name:/Use this proposal/}).click();
  await expect(brief).toHaveValue('Implement a photo contact sheet.');
  expect(await page.evaluate(() => window.requests)).toHaveLength(1);
  await page.getByRole('button',{name:'Take brief to Google Antigravity'}).click();
  expect(await page.evaluate(() => window.requests.at(-1))).toEqual({provider:'gemini',action:'client'});
  expect(await page.evaluate(() => window.copied)).toBe('Implement a photo contact sheet.');
});

test('Home opens exact catalog records and build instances and can create a project', async ({page}) => {
  await expect(page.getByRole('heading',{name:'Development workspace'})).toBeVisible();
  await expect(page.locator('main').getByRole('button')).toHaveCount(1);
  await expect(page.locator('main').getByRole('heading')).toHaveCount(1);
  await expect(page.locator('main').getByRole('button',{name:'New project'})).toBeVisible();
  await page.getByRole('button',{name:'New project',exact:true}).click();
  await expect(page.getByLabel('Project name')).toBeFocused();
  await page.getByLabel('Project name').fill('Serial monitor');
  await page.getByRole('button',{name:'Create Project',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Serial monitor'})).toBeVisible();
  const home = page.getByRole('button',{name:'Home',exact:true});
  await home.click();
  await expect(page.getByRole('heading',{name:'Your projects'})).toBeVisible();
  await expect(page.getByRole('heading',{name:'Build checklists'})).toHaveCount(0);
  await page.getByRole('button',{name:'Projects',exact:true}).click();
  await page.evaluate(() => {
    window.homeBuilds = [{project_id:'b-2',template_id:'test',template_name:'Sensor logger',template_version:1,tasks_done:0,tasks_total:0,updated_utc_us:1710000000000000}];
  });
  await home.click();
  await page.getByRole('button',{name:/Serial monitor.*Created/}).click();
  await expect(page.getByRole('heading',{name:'Serial monitor'})).toBeVisible();
  await home.click();
  await page.getByRole('button',{name:/Sensor logger.*steps complete/}).click();
  await expect(page.getByRole('heading',{name:'Sensor logger'})).toBeVisible();
  await home.click();
  await page.getByRole('button',{name:'Check installed tools'}).click();
  await expect(page.locator('main h1')).toHaveText('Development Tools');
});

test('Home keeps working when the catalog read fails and retries without losing build access', async ({page}) => {
  await page.getByRole('button',{name:'Projects',exact:true}).click();
  await page.evaluate(() => {
    window.catalogError = true;
    window.homeBuilds = [{project_id:'b-2',template_name:'Sensor logger',tasks_done:1,tasks_total:3,updated_utc_us:1710000000000000}];
  });
  await page.getByRole('button',{name:'Home',exact:true}).click();
  await expect(page.getByText('Catalog temporarily unavailable')).toBeVisible();
  await expect(page.getByRole('button',{name:/Sensor logger.*steps complete/})).toBeVisible();
  await page.evaluate(() => { window.catalogError = false; });
  await page.getByRole('button',{name:'Retry projects'}).click();
  await expect(page.getByRole('heading',{name:'Your projects'})).toHaveCount(0);
  await expect(page.getByRole('heading',{name:'Build checklists'})).toBeVisible();
});
