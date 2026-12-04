// Azure Functions (v4 Node.js model): GET /api/shortlist?industries=...&provinces=...&cidb=...&days=...&size=...
import { app } from '@azure/functions';
import { shortlist } from '../core/api.mjs';
import { handleMcp } from '../core/mcp.mjs';

app.http('shortlist', {
  methods: ['GET'],
  authLevel: 'anonymous',
  handler: async (request, context) => {
    const r = await shortlist(Object.fromEntries(request.query.entries()));
    context.log(`shortlist: status ${r.status}, ${r.body.shortlist_count ?? 0} picks from ${r.body.fetched ?? 0} tenders`);
    return { status: r.status, jsonBody: r.body };
  },
});

// MCP endpoint (Streamable HTTP, stateless): POST JSON-RPC to /api/mcp

app.http('mcp', {
  methods: ['POST', 'GET'],
  authLevel: 'anonymous',
  route: 'mcp',
  handler: async (request, context) => {
    if (request.method === 'GET') return { status: 405, headers: { Allow: 'POST' }, body: 'Use POST (MCP Streamable HTTP, JSON responses).' };
    let payload;
    try { payload = await request.json(); } catch { return { status: 400, jsonBody: { jsonrpc: '2.0', id: null, error: { code: -32700, message: 'Parse error' } } }; }
    const r = await handleMcp(payload);
    context.log(`mcp ${Array.isArray(payload) ? 'batch' : payload.method}: ${r.status}`);
    return r.body === null ? { status: 202 } : { status: r.status, jsonBody: r.body };
  },
});
