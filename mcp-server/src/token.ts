/** npm run token -- <client-name> <reader|clerk|poster>   prints a new access token once. */
import { isRole } from './roles.js';
import { issueToken } from './tokens.js';

const [client, role] = process.argv.slice(2);
if (!client || !isRole(role)) {
    console.error('usage: npm run token -- <client-name> <reader|clerk|poster>');
    process.exit(1);
}
console.log(issueToken(process.env['MCP_TOKENS_FILE'] ?? 'mcp-tokens.json', client, role));
