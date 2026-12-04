// Minimal Model Context Protocol (MCP) server over Streamable HTTP, stateless, JSON responses.
// Lets any MCP client (Microsoft Copilot Studio, Claude, VS Code agents) call Tender Radar as a tool.
import { shortlist } from './api.mjs';

const TOOL = {
  name: 'get_tender_shortlist',
  title: 'SA government tender shortlist',
  description: 'Shortlist of open South African government tenders (National Treasury eTenders) that fit a company profile, ' +
    'scored 0-100 with reasons. Returns title, buyer, province, industry, CIDB grade, closing date, days left, ' +
    'compulsory briefing, requirement flags and a link for each tender.',
  inputSchema: {
    type: 'object',
    properties: {
      industries: { type: 'string', description: 'Comma-separated industries, e.g. "Construction & Civil Works, Engineering & Electrical". Options: Construction & Civil Works, ICT & Software, Security Services, Cleaning & Facilities Management, Medical & Pharmaceutical, Consulting & Advisory, Engineering & Electrical, Transport & Fleet, Catering & Events, Training & Education, Printing, Stationery & Office, Legal Services, Financial Services, Energy & Water.' },
      provinces: { type: 'string', description: 'Comma-separated SA provinces, e.g. "Gauteng, Western Cape".' },
      cidb: { type: 'integer', minimum: 0, maximum: 9, description: 'Company CIDB grade, 0 if not graded.' },
      days: { type: 'integer', minimum: 0, maximum: 3, description: 'Days of newly published tenders to search (default 1).' },
      size: { type: 'integer', minimum: 1, maximum: 15, description: 'Maximum tenders to return (default 8).' },
    },
  },
};

const ok = (id, result) => ({ jsonrpc: '2.0', id, result });
const fail = (id, code, message) => ({ jsonrpc: '2.0', id, error: { code, message } });

async function one(msg) {
  if (!msg || msg.jsonrpc !== '2.0' || typeof msg.method !== 'string') return fail(msg?.id ?? null, -32600, 'Invalid request');
  const { id, method, params = {} } = msg;
  if (id === undefined) return null; // a notification (e.g. notifications/initialized): no response
  switch (method) {
    case 'initialize':
      return ok(id, { protocolVersion: params.protocolVersion || '2025-06-18', capabilities: { tools: { listChanged: false } },
        serverInfo: { name: 'sa-tender-radar', version: '1.0.0' },
        instructions: 'Call get_tender_shortlist before answering questions about South African government tenders. Use only the tenders it returns.' });
    case 'ping':
      return ok(id, {});
    case 'tools/list':
      return ok(id, { tools: [TOOL] });
    case 'tools/call': {
      if (params.name !== TOOL.name) return fail(id, -32602, `Unknown tool: ${params.name}`);
      const a = params.arguments || {};
      const r = await shortlist({ ...a, days: a.days ?? 1, size: Math.min(Number(a.size ?? 8), 15) });
      if (r.status !== 200) return ok(id, { content: [{ type: 'text', text: `Tender Radar error: ${r.body.error}` }], isError: true });
      const b = r.body;
      const summary = { run_date: b.run_date, tenders_scanned: b.fetched, open: b.open_count, shortlisted: b.shortlist_count,
        profile: b.client_profile, shortlist: b.shortlist.map(({ description, ...t }) => t) };
      return ok(id, { content: [{ type: 'text', text: JSON.stringify(summary) }], structuredContent: summary, isError: false });
    }
    default:
      return fail(id, -32601, `Method not found: ${method}`);
  }
}

// Returns { status, body } where body is a JSON-RPC response, an array of them, or null (202 Accepted).
export async function handleMcp(payload) {
  if (Array.isArray(payload)) {
    const out = (await Promise.all(payload.map(one))).filter(Boolean);
    return out.length ? { status: 200, body: out } : { status: 202, body: null };
  }
  const res = await one(payload);
  return res ? { status: 200, body: res } : { status: 202, body: null };
}
