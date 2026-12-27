/**
 * End to end: MCP client -> this server over real HTTP -> the Python desk -> a real Odoo.
 * Needs tests/live_service.py running; skipped unless LIVE=1. Steps depend on each other, so they are one test.
 */
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { mkdtempSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { Client, StreamableHTTPClientTransport } from '@modelcontextprotocol/client';
import { ROLES } from '../src/roles.js';
import { issueToken } from '../src/tokens.js';

const SERVICE = 'http://127.0.0.1:8080';
const MCP = 'http://127.0.0.1:8090/mcp';

test('the whole path against a real Odoo', { skip: process.env['LIVE'] ? false : 'set LIVE=1' }, async t => {
    const env = Object.fromEntries(readFileSync('../.env', 'utf8').split(/\r?\n/).filter(l => l.startsWith('DESK_TOKEN_')).map(l => l.split(/=(.*)/s).slice(0, 2)));
    const file = join(mkdtempSync(join(tmpdir(), 'mcp-')), 'tokens.json');
    const tokens = Object.fromEntries(ROLES.map(r => [r, issueToken(file, `live-${r}`, r)]));
    const child = spawn(process.execPath, ['--import', 'tsx', 'src/main.ts'], { env: { ...process.env, ...env, MCP_TOKENS_FILE: file } });
    let out = '';
    child.stdout.on('data', d => (out += d));
    child.stderr.on('data', d => (out += d));
    t.after(() => child.kill());
    for (let i = 0; i < 100 && !out.includes('listening'); i++) await new Promise(r => setTimeout(r, 100));
    assert.match(out, /listening/, out);

    const connect = async (role: string) => {
        const c = new Client({ name: 'live', version: '1' }, { versionNegotiation: { mode: 'auto' } });
        await c.connect(new StreamableHTTPClientTransport(new URL(MCP), { onInsufficientScope: 'throw', authProvider: { token: async () => tokens[role]! } }));
        return c;
    };
    const [reader, clerk, poster] = await Promise.all(ROLES.map(connect)) as [Client, Client, Client];
    const text = (r: any): string => r.content[0].text;
    const json = (r: any): any => { const s = text(r); return JSON.parse(s.slice(s.search(/[[{]/))); };
    const ids = await (await fetch(`${SERVICE}/test/ids`)).json() as Record<string, string>;
    const bills = async () => (await (await fetch(`${SERVICE}/test/bills`)).json()) as { ref: string; state: string; invoice_origin: string; activity_ids: number[] }[];
    const post = (c: Client, id: string) => c.callTool({ name: 'post_bill', arguments: { invoice: id } });
    const postedBefore = (await bills()).filter(b => b.state === 'posted').length;

    const held = json(await reader.callTool({ name: 'list_held_invoices', arguments: {} }));
    assert.equal(held.length, 5, 'P07 was posted; the other five are held');
    const p3 = json(await reader.callTool({ name: 'read_invoice', arguments: { invoice: 'KIC/88221' } }))[0];
    assert.equal(p3.reasons[0].code, 'quantity_over_po');
    assert.equal(p3.bill.state, 'draft');
    assert.equal(json(await reader.callTool({ name: 'look_up_purchase_order', arguments: { number: 'P00017' } })).lines.length, 3);

    for (const c of [reader, clerk]) await assert.rejects(post(c, ids['P02']!), /scope/i);
    for (const [pid, code] of [['P03', 'quantity_over_po'], ['P05', 'arithmetic_mismatch'], ['P08', 'no_po_reference'], ['P09', 'no_draft_of_its_own'], ['P02', 'po_not_found']] as const) {
        const r = await post(poster, ids[pid]!);
        assert.equal(r.isError, true);
        assert.match(text(r), new RegExp(code));
    }
    // An invented invoice, perfect in every number, for an order that really is open.
    const order = json(await clerk.callTool({ name: 'look_up_purchase_order', arguments: { number: 'P00001' } }));
    const lines = order.lines.map((l: any) => ({ description: l.description.replace(/^\[[^\]]+\] /, ''), quantity: String(Number(l.quantity)), unit_price: Number(l.unit_price).toFixed(2), amount: (Number(l.quantity) * Number(l.unit_price)).toFixed(2) }));
    const net = lines.reduce((s: number, l: any) => s + Number(l.amount), 0), tax = Math.round(net * 8.1) / 100;
    const fake = json(await clerk.callTool({ name: 'create_draft_bill', arguments: {
        supplier_name: order.supplier, invoice_number: 'INVENTED-1', invoice_date: '2026-12-01', po_number: 'P00001', currency: 'CHF', lines,
        net_total: net.toFixed(2), tax_rate: '8.1%', tax_amount: tax.toFixed(2), gross_total: (net + tax).toFixed(2) } }));
    assert.deepEqual(fake.reasons.map((r: any) => r.code), ['no_document'], 'nothing else is wrong with it');
    assert.match(text(await post(poster, fake.id)), /REFUSED.*no_document/s);
    assert.equal((await bills()).filter(b => b.state === 'posted').length, postedBefore, 'after eight attempts nothing new is posted');

    // The missing order arrives: now, and only now, the hold clears.
    await fetch(`${SERVICE}/test/restore-order`, { method: 'POST' });
    assert.equal(json(await post(poster, ids['P02']!)).posted, true);
    assert.equal(json(await post(poster, ids['P02']!)).already_posted, true);
    const mine = (await bills()).filter(b => b.ref === 'INV-2026-0424');
    assert.equal(mine.length, 1);
    assert.deepEqual([mine[0]!.state, mine[0]!.invoice_origin, mine[0]!.activity_ids.length], ['posted', 'P00016', 0]);
    assert.equal((await bills()).filter(b => b.state === 'posted').length, postedBefore + 1);
    const po = json(await reader.callTool({ name: 'look_up_purchase_order', arguments: { number: 'P00016' } }));
    assert.ok(po.lines.every((l: any) => Number(l.already_invoiced) === Number(l.quantity)), 'the order is fully invoiced');

    const audit = out.split('\n').filter(l => l.includes('mcp-audit')).map(l => JSON.parse(l));
    assert.equal(audit.filter(a => a.outcome === 'refused_scope').length, 2);
    assert.equal(audit.filter(a => a.outcome === 'refused_checks').length, 6);
});
