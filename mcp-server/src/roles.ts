/** Who may do what. This table is the whole access policy of the MCP server. */
export const SCOPES = {
    read: 'invoices:read',
    draft: 'bills:draft',
    post: 'bills:post'
} as const;

export type Role = 'reader' | 'clerk' | 'poster';

export const ROLE_SCOPES: Record<Role, readonly string[]> = {
    reader: [SCOPES.read],
    clerk: [SCOPES.read, SCOPES.draft],
    poster: [SCOPES.read, SCOPES.draft, SCOPES.post]
};

export const ROLES = Object.keys(ROLE_SCOPES) as Role[];

export function isRole(x: unknown): x is Role {
    return typeof x === 'string' && Object.hasOwn(ROLE_SCOPES, x);
}
