/**
 * Access tokens. Only SHA-256 hashes are stored, so reading the token file does not give access.
 * The tokens are 256-bit random values, which is why a plain hash is enough.
 *
 * This is not a login system. A larger install would put its identity provider behind
 * `verifyAccessToken` and leave the rest of the server as it is.
 */
import { createHash, randomBytes } from 'node:crypto';
import { readFileSync, writeFileSync, existsSync } from 'node:fs';
import { OAuthError, OAuthErrorCode, type AuthInfo } from '@modelcontextprotocol/server';
import { isRole, ROLE_SCOPES, type Role } from './roles.js';

export interface TokenRecord {
    client: string;
    role: Role;
    sha256: string;
    /** Seconds since 1970. */
    expiresAt: number;
}

const hash = (token: string): string => createHash('sha256').update(token).digest('hex');

export function loadTokens(path: string): TokenRecord[] {
    if (!existsSync(path)) return [];
    const rows = JSON.parse(readFileSync(path, 'utf8')) as TokenRecord[];
    for (const r of rows) {
        if (!isRole(r.role)) throw new Error(`${path}: unknown role "${String(r.role)}" for client "${r.client}"`);
    }
    return rows;
}

export function issueToken(path: string, client: string, role: Role, days = 90): string {
    const token = randomBytes(32).toString('base64url');
    const rows = loadTokens(path).filter(r => r.client !== client); // a new token replaces the client's old one
    rows.push({ client, role, sha256: hash(token), expiresAt: Math.floor(Date.now() / 1000) + days * 86400 });
    writeFileSync(path, JSON.stringify(rows, null, 1) + '\n', { mode: 0o600 });
    return token;
}

export function makeVerifier(records: () => TokenRecord[], resource: URL) {
    return {
        async verifyAccessToken(token: string): Promise<AuthInfo> {
            const row = records().find(r => r.sha256 === hash(token));
            if (!row || row.expiresAt <= Date.now() / 1000) {
                throw new OAuthError(OAuthErrorCode.InvalidToken, 'unknown or expired token');
            }
            return {
                token,
                clientId: row.client,
                scopes: [...ROLE_SCOPES[row.role]],
                expiresAt: row.expiresAt,
                resource,
                extra: { role: row.role }
            };
        }
    };
}
