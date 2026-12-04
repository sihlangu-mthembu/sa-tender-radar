// Azure Functions (v4 Node.js model): GET /api/shortlist?industries=...&provinces=...&cidb=...&days=...&size=...
import { app } from '@azure/functions';
import { shortlist } from '../core/api.mjs';

app.http('shortlist', {
  methods: ['GET'],
  authLevel: 'anonymous',
  handler: async (request, context) => {
    const r = await shortlist(Object.fromEntries(request.query.entries()));
    context.log(`shortlist: status ${r.status}, ${r.body.shortlist_count ?? 0} picks from ${r.body.fetched ?? 0} tenders`);
    return { status: r.status, jsonBody: r.body };
  },
});
