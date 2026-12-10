import { execFile } from 'node:child_process';
import { isAbsolute } from 'node:path';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';
import { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js';
import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js';
import { z } from 'zod';

const [flag, root, ...extra] = process.argv.slice(2);
if (flag !== '--workspace' || !root || !isAbsolute(root) || extra.length) {
  console.error('Choose a project with --workspace /absolute/path/to/project.');
  process.exit(2);
}
const helper = fileURLToPath(new URL('./coding-files.py', import.meta.url));
const execute = promisify(execFile);
let identity = '';

async function files(action, args) {
  const run = execute('/usr/bin/python3', ['-I', helper, root, identity, action], {
    encoding: 'utf8', timeout: 10000, maxBuffer: 256 * 1024
  });
  run.child.stdin.on('error', () => {}); // A failed startup also rejects the child promise.
  run.child.stdin.end(JSON.stringify(args));
  const { stdout } = await run;
  const result = JSON.parse(stdout);
  if (result.error) throw new Error(result.error);
  return result;
}

try {
  identity = (await files('check', {})).identity;
} catch (error) {
  console.error(error.code ? 'Could not start the DEV-MAN source helper.' : error.message);
  process.exit(1);
}

const server = new McpServer({ name: 'devman-project-code', version: '1.0.0' });
const path = z.string().min(1).max(1024).describe('Relative path inside the selected project');
const sha = z.string().regex(/^[0-9a-f]{64}$/).describe('Full SHA-256 from read_source_file');

function register(name, description, inputSchema, write = false) {
  server.registerTool(name, {
    description, inputSchema,
    annotations: { readOnlyHint: !write, destructiveHint: write, openWorldHint: false }
  }, async (args) => {
    try {
      const value = await files(name, args);
      return { content: [{ type: 'text', text: JSON.stringify(value) }] };
    } catch (error) {
      const message = error.code ? 'The source helper could not finish. Read the file again before retrying.' : error.message;
      return { isError: true, content: [{ type: 'text', text: message }] };
    }
  });
}

register('list_source_files', 'List source files and folders in one project directory. Pass next_after as after to continue.', {
  directory: z.string().min(1).max(1024).default('.'), after: z.string().max(255).default('')
});
register('read_source_file', 'Read a UTF-8 source excerpt and its current whole-file SHA-256. Offsets count Unicode code points.', {
  path, offset: z.number().int().min(0).max(262144).default(0), length: z.number().int().min(1).max(12000).default(6000)
});
register('replace_source_text', 'Replace one exact, unique passage of a source file. Supply the SHA-256 returned by read_source_file.', {
  path, expected_sha256: sha, old_text: z.string().min(1).max(32000), new_text: z.string().max(32000)
}, true);
register('create_source_directory', 'Create one new project folder for source files. Its parent must already exist. Existing directories and files are preserved.', {
  path
}, true);
register('create_source_file', 'Create a new UTF-8 source file in an existing project folder. Existing paths are preserved.', {
  path, content: z.string().min(1).max(64000)
}, true);

await server.connect(new StdioServerTransport());
