// AWS Lambda (Node.js 22) behind a Lambda function URL:
// GET <function-url>?industries=...&provinces=...&cidb=...&days=...&size=...
import { shortlist } from './core/api.mjs';

export const handler = async (event) => {
  const r = await shortlist(event.queryStringParameters || {});
  console.log(JSON.stringify({ status: r.status, picks: r.body.shortlist_count ?? 0, fetched: r.body.fetched ?? 0 }));
  return { statusCode: r.status, headers: { 'content-type': 'application/json' }, body: JSON.stringify(r.body) };
};
