import test from 'node:test';
import assert from 'node:assert/strict';
import { chmod, link, lstat, mkdtemp, mkdir, readFile, rename, rm, symlink, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { spawnSync } from 'node:child_process';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js';

const server = process.env.DEVMAN_TEST_CODING_SERVER || fileURLToPath(new URL('./coding-server.mjs', import.meta.url));

test('scoped MCP edits use optimistic revisions and preserve files on conflict', async () => {
  const sandbox = await mkdtemp(join(tmpdir(), 'devman-code-test-'));
  const workspace = join(sandbox, 'game');
  await mkdir(workspace);
  const client = new Client({ name: 'source-fixture', version: '1.0.0' });
  try {
    await client.connect(new StdioClientTransport({ command: process.execPath, args: [server, '--workspace', workspace] }));
    const call = (name, args) => client.callTool({ name, arguments: args });
    const tools = await client.listTools();
    assert.deepEqual(tools.tools.map(t => t.name).sort(), ['create_source_directory','create_source_file','list_source_files','read_source_file','replace_source_text']);
    assert.equal((await call('create_source_directory',{path:'components'})).isError, undefined);
    assert.equal((await call('create_source_directory',{path:'components'})).isError, true);
    assert.equal((await call('create_source_directory',{path:'components/view'})).isError, undefined);
    assert.equal((await call('create_source_file',{path:'components/view/index.ts', content:'export const view = 1;'})).isError, undefined);
    assert.equal((await call('create_source_directory',{path:'components/view/index.ts'})).isError, true);
    for (const path of ['.', '.git', '../escape','missing/subfolder','tools/ai-workspace']) {
      assert.equal((await call('create_source_directory',{path})).isError, true, path);
    }
    await call('create_source_file', { path: 'game.py', content: 'title = "Night"\n' });
    await chmod(join(workspace, 'game.py'), 0o640);
    const first = JSON.parse((await call('read_source_file', { path: 'game.py' })).content[0].text);
    assert.equal(first.text, 'title = "Night"\n');
    const patch = { path: 'game.py', expected_sha256: first.sha256, old_text: '"Night"', new_text: '"Day"' };
    assert.equal((await call('replace_source_text', patch)).isError, undefined);
    assert.equal((await lstat(join(workspace, 'game.py'))).mode & 0o777, 0o640);
    assert.equal(await readFile(join(workspace, 'game.py'), 'utf8'), 'title = "Day"\n');
    assert.equal((await call('replace_source_text', patch)).isError, true);
    assert.equal((await call('create_source_file', { path:'game.py', content:'collision' })).isError, true);
    await writeFile(join(workspace, 'unique.ts'), 'aaaa');
    const unique = JSON.parse((await call('read_source_file',{path:'unique.ts'})).content[0].text);
    assert.equal((await call('replace_source_text', { path:'unique.ts', expected_sha256:unique.sha256, old_text:'aaa', new_text:'b' })).isError, true);
    const contested = JSON.parse((await call('read_source_file', {path:'game.py'})).content[0].text);
    const updates = await Promise.all(['Dawn','Dusk'].map(value=>call('replace_source_text',{
      path:'game.py', expected_sha256:contested.sha256, old_text:'Day', new_text:value
    })));
    assert.equal(updates.filter(v=>!v.isError).length, 1);
    const writes = await Promise.all(['one','two'].map(content => call('create_source_file',{ path:'new.js', content })));
    assert.equal(writes.filter(v=>!v.isError).length, 1);
    assert.match(await readFile(join(workspace, 'new.js'),'utf8'), /^(one|two)$/);

    await writeFile(join(sandbox, 'outside.py'), 'separate work\n');
    await symlink(join(sandbox, 'outside.py'), join(workspace, 'symlink.py'));
    await symlink(sandbox, join(workspace, 'outside'));
    await link(join(sandbox, 'outside.py'), join(workspace, 'hardlink.py'));
    for (const path of ['symlink.py', 'hardlink.py', '../outside.py', 'outside/outside.py', '/etc/passwd', '.git/config', '.env', 'credentials.py', 'tools/ai-workspace/server.mjs', 'AGENTS.md']) {
      assert.equal((await call('read_source_file',{path})).isError, true, path);
      assert.equal((await call('create_source_file',{path,content:'incorrect'})).isError, true, path);
    }
    assert.equal(await readFile(join(sandbox, 'outside.py'), 'utf8'), 'separate work\n');
    assert.equal((await call('list_source_files', {directory:'outside'})).isError, true);
    assert.equal((await call('create_source_directory', {path:'outside/escape'})).isError, true);
    await assert.rejects(lstat(join(sandbox, 'escape')), {code:'ENOENT'});
    const listed = JSON.parse((await call('list_source_files',{})).content[0].text);
    assert.deepEqual(listed.entries.map(e=>e.name), ['components','game.py','new.js','unique.ts']);
    await writeFile(join(workspace, 'personal.py'), 'TOKEN = "github_pat_' + 'T'.repeat(35) + '"');
    assert.equal((await call('read_source_file', {path:'personal.py'})).isError, true);
    await rename(workspace, join(sandbox, 'moved'));
    await mkdir(workspace);
    assert.equal((await call('create_source_file', {path:'game.py',content:'replacement'})).isError, true);
    await assert.rejects(lstat(join(workspace, 'game.py')), {code:'ENOENT'});
  } finally {
    await client.close();
    await rm(sandbox, {force:true,recursive:true});
  }
});

test('registration needs one explicit dedicated project folder', async () => {
  const sandbox = await mkdtemp(join(tmpdir(), 'devman-code-root-'));
  try {
    await mkdir(join(sandbox, 'project'));
    await symlink(join(sandbox, 'project'), join(sandbox, 'alias'));
    for (const args of [[], ['--workspace', '.'], ['--workspace', '/'], ['--workspace', sandbox], ['--workspace', join(sandbox,'alias')]]) {
      const result = spawnSync(process.execPath, [server, ...args], {
        input: '', encoding: 'utf8', env: { PATH: '/usr/bin:/bin', HOME: sandbox }, timeout: 5000
      });
      assert.ok(result.status === 1 || result.status === 2);
      assert.match(result.stderr, /Choose a|refused/);
    }
  } finally { await rm(sandbox, {force:true,recursive:true}); }
});
