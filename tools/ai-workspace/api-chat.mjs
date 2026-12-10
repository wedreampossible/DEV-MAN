import { execFileSync } from 'node:child_process';
import { createInterface } from 'node:readline/promises';
import { stdin, stdout } from 'node:process';
import { stripVTControlCharacters } from 'node:util';
import OpenAI from 'openai';

async function chat() {
  const terminal = createInterface({ input: stdin, output: stdout });
  try {
    console.log('DEV-MAN · OpenAI API chat\nMessages go to your API account. Type /quit to close.');
    const model = process.env.OPENAI_MODEL?.trim() || (await terminal.question('Model ID for your API account: ')).trim();
    if (!model || model === '/quit') return;
    const apiKey = process.env.OPENAI_API_KEY?.trim() || execFileSync(
      '/usr/bin/systemd-ask-password', ['--timeout=120', 'OpenAI API key for this session'],
      { stdio: ['inherit', 'pipe', 'inherit'], encoding: 'utf8' }
    ).trim();
    if (!apiKey) return;
    const client = new OpenAI({ apiKey, baseURL: 'https://api.openai.com/v1', maxRetries: 0 });
    const history = [];
    for (;;) {
      const message = (await terminal.question('You: ')).trim();
      if (message === '/quit') break;
      if (!message) continue;
      if (message.length > 8192) { console.log('Use up to 8,192 characters per message.'); continue; }
      const user = { role: 'user', content: message };
      try {
        const response = await client.responses.create({
          model, store: false, input: [...history.slice(-10), user], max_output_tokens: 1200
        });
        const reply = response.output_text?.trim();
        if (!reply) { console.log('The model returned no text.'); continue; }
        // Provider text is untrusted in a terminal. Strip terminal control sequences.
        const printable = stripVTControlCharacters(reply).replaceAll(/[\x00-\x08\x0b-\x1f\x7f-\x9f]/g, '');
        console.log('Assistant:', printable);
        history.push(user, { role: 'assistant', content: reply });
        if (history.length > 10) history.splice(0, history.length - 10);
      } catch (error) {
        console.error('API request failed:', error.status || 'connection error', error.code || '');
      }
    }
  } finally { terminal.close(); }
}

chat().catch(() => { console.error('API session closed.'); process.exitCode = 1; });
