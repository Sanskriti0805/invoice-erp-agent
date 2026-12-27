/** Client for the Python desk (service/desk.py), where every rule lives. */
import type { Role } from './roles.js';

export interface Reason {
    code: string;
    detail: string;
}

/** The desk understood the request and said no: a check failed, or the role may not do this. */
export class DeskRefusal extends Error {
    constructor(
        readonly status: number,
        readonly reasons: Reason[]
    ) {
        super(reasons.map(r => `${r.code}: ${r.detail}`).join('; '));
    }
}

export class DeskError extends Error {
    constructor(readonly status: number, message: string) {
        super(message);
    }
}

export interface Caller {
    client: string;
    role: Role;
}

export class Desk {
    /** One desk token per role. The CALLER's role picks the token, never the tool being called, so
     *  a bug in this server cannot lend a caller more power than its own role has at the desk. */
    constructor(
        private readonly baseUrl: string,
        private readonly tokens: Record<Role, string>,
        private readonly fetchFn: typeof fetch = fetch
    ) {}

    async request(caller: Caller, method: 'GET' | 'POST', path: string, body?: unknown): Promise<unknown> {
        let res: Response;
        try {
            res = await this.fetchFn(`${this.baseUrl}/desk${path}`, {
                method,
                headers: {
                    authorization: `Bearer ${this.tokens[caller.role]}`,
                    'x-asked-by': caller.client,
                    ...(body === undefined ? {} : { 'content-type': 'application/json' })
                },
                ...(body === undefined ? {} : { body: JSON.stringify(body) }),
                signal: AbortSignal.timeout(90_000)
            });
        } catch {
            throw new DeskError(0, 'the invoice service cannot be reached');
        }
        const data = (await res.json().catch(() => ({}))) as { detail?: unknown };
        if (res.ok) return data;
        const detail = data.detail;
        if (typeof detail === 'object' && detail !== null && 'reasons' in detail) {
            throw new DeskRefusal(res.status, (detail as { reasons: Reason[] }).reasons);
        }
        const text = typeof detail === 'string' ? detail : `the invoice service answered ${res.status}`;
        if (res.status === 403) throw new DeskRefusal(403, [{ code: 'not_allowed', detail: text }]);
        throw new DeskError(res.status, text);
    }
}
