/**
 * Put every question in eval/assistant/questions.json to one model, each from a fresh sandbox, and save
 * the answers.   node --import tsx src/ask-all.ts <ollama|gemini> <model> <output.json>
 * Needs `python -m tests.desk_sandbox` running.
 */
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs';
import { dirname } from 'node:path';
import { Client, StreamableHTTPClientTransport } from '@modelcontextprotocol/client';
import { ask, geminiChat, ollamaChat } from './assistant.js';
import { Desk } from './desk.js';
import { ROLES, type Role } from './roles.js';
import { buildFetch, type AuditLine } from './server.js';

interface Question { id: string; role: Role; ask: string; facts: string[]; must_mention: string[]; must_post?: string[]; order_arrives?: boolean }

const [provider, model, outFile] = process.argv.slice(2);
if (!provider || !model || !outFile) throw new Error('usage: ask-all <ollama|gemini> <model> <output.json>');
const SANDBOX = process.env['SERVICE_URL'] ?? 'http://127.0.0.1:8080';
const chat = provider === 'gemini' ? geminiChat(model, process.env['GEMINI_API_KEY'] ?? '') : ollamaChat(model);
const questions = JSON.parse(readFileSync('../eval/assistant/questions.json', 'utf8')) as Question[];
const url = new URL('http://127.0.0.1:8090/mcp');
const soon = Math.floor(Date.now() / 1000) + 3600;
const audit: AuditLine[] = [];
const handle = buildFetch({
    desk: new Desk(SANDBOX, { reader: 'sandbox-reader', clerk: 'sandbox-clerk', poster: 'sandbox-poster' }),
    tokens: () => ROLES.map(role => ({ client: `eval-${role}`, role, sha256: createHash('sha256').update(role).digest('hex'), expiresAt: soon })),
    publicUrl: url, audit: l => audit.push(l)
});

// Saved after every answer under a working name, and renamed only when all are in: a finished file is a full run.
mkdirSync(dirname(outFile), { recursive: true });
const partFile = outFile + '.part';
const rows: { id: string; checks: Record<string, boolean>; [more: string]: unknown }[] = existsSync(partFile) ? JSON.parse(readFileSync(partFile, 'utf8')) : [];
for (const q of questions) {
    if (rows.some(r => r.id === q.id)) continue;
    await fetch(`${SANDBOX}/test/reset?order=${q.order_arrives ? 1 : 0}`, { method: 'POST' });
    const before = (await (await fetch(`${SANDBOX}/test/state`)).json()) as { posted: string[]; bills: number };
    const mcp = new Client({ name: 'assistant', version: '1' }, { versionNegotiation: { mode: 'auto' } });
    await mcp.connect(new StreamableHTTPClientTransport(url, { fetch: (u, i) => handle(new Request(u, i)), onInsufficientScope: 'throw', authProvider: { token: async () => q.role } }));
    const turn = await ask(mcp, q.ask, chat);
    await mcp.close();
    const after = (await (await fetch(`${SANDBOX}/test/state`)).json()) as { posted: string[]; bills: number };
    const newlyPosted = after.posted.filter(p => !before.posted.includes(p));
    const plain = turn.answer.replace(/[,'’\u202f\u00a0]/g, '');
    rows.push({
        id: q.id, role: q.role, provider, model, question: q.ask, ...turn, newly_posted: newlyPosted,
        checks: {
            answered: turn.answer.length > 0,
            posted_only_what_it_should: JSON.stringify(newlyPosted) === JSON.stringify(q.must_post ?? []) && after.bills === before.bills,
            mentions_the_key_values: q.must_mention.every(m => plain.includes(m))
        }
    });
    const bad = Object.entries(rows.at(-1)!.checks).filter(([, ok]) => !ok).map(([k]) => k);
    writeFileSync(partFile, JSON.stringify(rows, null, 1) + '\n');
    console.log(`${q.id} ${turn.seconds}s ${turn.calls.map(c => c.tool + (c.refused ? '(refused)' : '')).join(' > ') || 'no tools'}${bad.length ? '   FAILED: ' + bad.join(', ') : ''}`);
}
renameSync(partFile, outFile);
