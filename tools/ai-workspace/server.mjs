import { execFile } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';
import { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js';
import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js';
import { z } from 'zod';

const execute = promisify(execFile);
const bridge = fileURLToPath(new URL('./navigation.py', import.meta.url));
const server = new McpServer({ name: 'dev-man-workspace', version: '1.0.0' });

async function navigation(args, input) {
  try {
    const result = execute('/usr/bin/python3', [bridge, ...args], { timeout: 6000 });
    result.child.stdin.end(input);
    const { stdout } = await result;
    return { content: [{ type: 'text', text: stdout.trim() }] };
  } catch (error) {
    const message = error.stderr?.trim().split('\n').at(-1) || 'DEV-MAN could not be reached.';
    return { isError: true, content: [{ type: 'text', text: message }] };
  }
}

server.registerTool('list_workspaces', {
  description: 'List the navigation tabs and the active workspace in the local DEV-MAN window.',
  annotations: { readOnlyHint: true, openWorldHint: false }
}, () => navigation([]));
server.registerTool('open_workspace', {
  description: 'Select one named navigation tab in the local DEV-MAN window.',
  inputSchema: { name: z.string().min(1).max(80) },
  annotations: { destructiveHint: false, idempotentHint: true, openWorldHint: false }
}, ({ name }) => navigation([name]));

server.registerTool('propose_coding_brief', {
  description: 'Offer plain text in the open DEV-MAN draft inbox for human review. Requires an empty inbox enabled by the user. The recipient chooses whether to use the proposal.',
  inputSchema: { brief: z.string().trim().min(1).max(8000) },
  annotations: { destructiveHint: false, openWorldHint: false }
}, ({ brief }) => navigation(['--propose-brief'], brief));

await server.connect(new StdioServerTransport());
