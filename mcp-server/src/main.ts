/** Serve on http://127.0.0.1:8090/mcp. Configuration comes from the environment (see README). */
import { createServer } from 'node:http';
import { localhostHostValidation, localhostOriginValidation, toNodeHandler } from '@modelcontextprotocol/node';
import { Desk } from './desk.js';
import { buildFetch } from './server.js';
import { loadTokens } from './tokens.js';

const need = (name: string): string => {
    const v = process.env[name];
    if (!v) throw new Error(`${name} is not set`);
    return v;
};

const port = Number(process.env['MCP_PORT'] ?? 8090);
const tokensFile = process.env['MCP_TOKENS_FILE'] ?? 'mcp-tokens.json';
const fetchHandler = buildFetch({
    desk: new Desk(process.env['SERVICE_URL'] ?? 'http://127.0.0.1:8080', {
        reader: need('DESK_TOKEN_READER'),
        clerk: need('DESK_TOKEN_CLERK'),
        poster: need('DESK_TOKEN_POSTER')
    }),
    tokens: () => loadTokens(tokensFile), // read each time, so issuing or removing a token needs no restart
    publicUrl: new URL(process.env['MCP_PUBLIC_URL'] ?? `http://127.0.0.1:${port}/mcp`),
    audit: line => console.log(JSON.stringify({ logger: 'mcp-audit', ...line }))
});

const node = toNodeHandler({ fetch: fetchHandler });
const okHost = localhostHostValidation();
const okOrigin = localhostOriginValidation();
createServer((req, res) => {
    if (!okHost(req, res) || !okOrigin(req, res)) return;
    void node(req, res);
}).listen(port, '127.0.0.1', () => console.log(JSON.stringify({ logger: 'mcp', msg: 'listening', port })));
