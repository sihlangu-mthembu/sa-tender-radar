# SA Tender Radar 🇿🇦
**An automated workflow that scans every new South African government tender each morning, classifies it, scores it against a client's profile, and emails an AI-written GO / MAYBE / NO-GO digest.**

Built on **Activepieces Cloud** (runs 24/7, no server) · TypeScript code step · built-in AI step · Gmail

## ▶ Demo video (2 min, captioned, with original maskandi-style music)
[![SA Tender Radar demo video](docs/demo-poster.jpg)](docs/demo.mp4)

Click the image to play the video on GitHub, or [download it](https://github.com/sihlangu-mthembu/sa-tender-radar/raw/main/docs/demo.mp4). Every figure in it comes from a live run on 19 November 2026: 462 open tenders scanned, 15 shortlisted, and 2 GO / 6 MAYBE / 7 NO-GO emailed in about 1.5 minutes.

---

## The problem
SMEs and consultancies that bid for public-sector work have to check eTenders, municipal portals and SOE sites by hand. Hundreds of tenders are published every week, titles are often just reference numbers ("RFQ 19-11-2026"), and the useful details (province, industry, CIDB grade, compulsory briefings) are buried in free text. Good opportunities get missed and staff waste hours a week reading irrelevant ones.

## What it does
```
Every weekday 07:00 (SAST)
   │
   ▼
1. Fetch, classify & score (TypeScript)
   • Pulls all new tenders from the National Treasury eTenders OCDS API (day by day, paginated)
   • Retries flaky API pages with back-off and reports skipped pages instead of crashing
   • Normalises each tender and tags it with a taxonomy:
       province (incl. 70+ town, metro and abbreviation → province mappings), buyer type
       (municipality, SOE, national dept, TVET…), 14 industries, procurement category,
       CIDB grade, value band, closing-date urgency, requirement flags
       (B-BBEE, CSD, tax compliance, CIDB, PSIRA, compulsory briefing, site visit…)
   • Scores each open tender 0–100 against a client profile (industries, provinces, CIDB grade)
     with human-readable reasons, and keeps a shortlist
   │
   ▼
2. AI bid manager (Activepieces AI step)
   • Decides GO / MAYBE / NO-GO per shortlisted tender, with a one-line reason
   • Returns compact JSON only (plus up to 3 "watch out" risks)
   │
   ▼
3. Build digest email (TypeScript)
   • Merges AI decisions with the tender data and renders a styled HTML email
   • Falls back to the rule-based scores if the AI returns nothing, so a digest always goes out
   │
   ▼
4. Gmail → digest lands in the inbox
```

## Real results (live run, 19 Nov 2026)
| Metric | Value |
|---|---|
| Tenders fetched (≈4 days) | **464** |
| Still open | **461** |
| Shortlisted for sample client (ICT + Consulting, Gauteng + Western Cape) | **15** |
| API pages that failed after retries (skipped, reported) | 2 |

End-to-end test run (19 Nov 2026, 22:41): **462 open tenders → 15 shortlisted → AI: 2 GO, 6 MAYBE, 7 NO-GO → digest emailed** (≈1.5 minutes total).

Top matches included a Microsoft Dynamics licence renewal (National Youth Development Agency), 100 laptops (NRCS) and VAT/payroll consulting (Cape Winelands District Municipality).

## Design decisions (why it's built this way)
- **Rules first, AI second.** Deterministic code scores all ~460 tenders for free and explains *why*. The AI only reviews the top 15, so one AI call per day keeps it inside a free plan and makes decisions auditable.
- **Defensive data handling.** The government API returns random HTTP 500s, so the workflow fetches day by day in small pages, retries with back-off, and never fails the whole run because of one bad page.
- **Real-world data quirks handled.** eTenders titles are usually reference numbers, so the description is used as the title. Province is rarely supplied, so it's inferred from buyer names and towns. Short keywords use whole-word matching ("ict" no longer matches "district").
- **AI decides, code renders.** Asking the model to write a long HTML email was unreliable (it stopped after a few characters). The AI now returns small JSON decisions and a code step builds the email, which is cheaper, consistent and testable.
- **Payload limits respected.** Activepieces drops step outputs that are too large, so the fetch step passes on counts, summary stats and the shortlist rather than all ~460 tenders (≈15 KB instead of ≈700 KB).
- **Configurable per client.** Industries, provinces, CIDB grade and shortlist size are step inputs, so a new client takes about a minute.

## Run it in the cloud: Azure Functions and AWS Lambda

The same classifier also runs as a small serverless API on **Microsoft Azure** and **Amazon Web Services**, so a firm can pull its shortlist into any system (a spreadsheet, Power Automate, a CRM) without email.

```
GET <api>/shortlist?industries=Construction%20%26%20Civil%20Works&provinces=Gauteng&cidb=6&days=2&size=15
→ { fetched, open_count, shortlist_count, stats, shortlist: [ { title, buyer, province, cidb_grade, closing_date,
    briefing_compulsory, fit_score, fit_reasons, link, ... } ] }
```

| Folder | Platform | How it's deployed |
|---|---|---|
| [`cloud/core/`](cloud/core) | Shared | `tender-radar-core.mjs` is built from the Activepieces code step ([`cloud/build-core.sh`](cloud/build-core.sh)), so every platform scores tenders the same way. `api.mjs` validates and caps the query (max 3 days, 30 results). |
| [`cloud/azure-functions/`](cloud/azure-functions) | Azure Functions, Flex Consumption plan, Node.js 22 | `bash cloud/azure-functions/deploy.sh` in Azure Cloud Shell: creates the resource group, storage and function app, zip-deploys, and tests the endpoint |
| [`cloud/aws-lambda/`](cloud/aws-lambda) | AWS Lambda (arm64, Node.js 22) with a function URL, defined in AWS SAM | `bash cloud/aws-lambda/deploy.sh` in AWS CloudShell: `sam deploy`, then tests the endpoint |

**Live (4 Dec 2026):** both returned the same shortlist from 259 live tenders.
- Azure Functions (Austria East): `https://tender-radar-5ff149cc.azurewebsites.net/api/shortlist`
- AWS Lambda (Stockholm): `https://62eonyozormnyxtmngbj7zom5q0vhmdk.lambda-url.eu-north-1.on.aws/`

**v2 on AWS (Dec 2026):** a daily collector (Lambda on an EventBridge schedule) saves every tender eTenders publishes to **DynamoDB**, a **history API** answers "what has this buyer or province tendered lately?", and a **React dashboard on AWS Amplify** shows the shortlist with GO / MAYBE / NO-GO and the history charts ([`dashboard/`](dashboard), deployed with [`dashboard/deploy-amplify.sh`](dashboard/deploy-amplify.sh)).

**MCP server:** the Azure app also serves the Model Context Protocol at `/api/mcp` (Streamable HTTP, stateless, JSON responses; [`cloud/core/mcp.mjs`](cloud/core/mcp.mjs)) with one tool, `get_tender_shortlist`. Any MCP client can use it (Claude, VS Code, Copilot Studio). A **Microsoft Copilot Studio** agent, *Tender Radar Assistant*, was configured on it with the instructions in [`cloud/copilot-studio/`](cloud/copilot-studio): Copilot Studio created the MCP connector and connection successfully; saving and publishing the agent needs a Copilot Studio licence, which the university tenants used here don't grant.

Both deploy scripts run in the cloud provider's own browser shell, so no access keys are created or stored anywhere, and both are safe to re-run.

## HubSpot CRM: the shortlist becomes a bid pipeline

Every weekday at 07:30 [`crm-sync.yml`](.github/workflows/crm-sync.yml) runs [`crm/hubspot_sync.py`](crm/hubspot_sync.py)
for a client profile ([`crm/profile.json`](crm/profile.json), demo: a CIDB 6 civil contractor in Gauteng):

- **Setup (idempotent):** a *Tender Radar* property group with 11 deal fields (OCDS id, closing date, CIDB grade,
  fit score, verdict, why it fits, documents, briefing) and a **Tender bids** pipeline:
  Qualify → Briefing → Preparing bid → Submitted → Won / Lost.
- **Deals:** one per GO / MAYBE tender, keyed on the tender's unique OCDS id, linked to the buyer as a company.
  Re-runs refresh the facts but never duplicate a deal or move it out of the stage the team chose.
- **Tasks:** "Submit bid" due 3 days before closing; "Attend compulsory briefing" with the date and venue asked from
  the Tender Q&A agent (cited page) when the listing doesn't give them.
- **Report:** deals per stage in [`results/crm_sync.json`](results/crm_sync.json) and the run summary.

First run (7 Dec 2026): 208 tenders scanned → 16 GO/MAYBE → 16 deals and 16 tasks; second run: 0 new, 16 refreshed.
Auth is a HubSpot service key stored as a GitHub secret. Standard library only; 5 unit tests.

## Tender Q&A: ask the tender documents (LangGraph + RAG)

The dashboard's **Ask the tender documents** panel answers questions such as "Is there a compulsory briefing?"
or "Which documents must be submitted?" from the PDFs attached to each tender, with a link to the page each fact came from.

- **Reading:** every two hours a Lambda reads the newest open tenders the collector saved in DynamoDB, downloads their
  PDFs (including PDFs inside zips), skips scanned images, and splits the first 15 pages into passages labelled with
  tender, reference, document and page ([`qa/tenderqa/ingest.py`](qa/tenderqa/ingest.py)).
- **Index:** passages are embedded with Gemini (`gemini-embedding-001`, 768 dimensions) and stored in **PostgreSQL + pgvector
  on Amazon RDS** through LangChain's `PGVector`.
- **Agent:** a **LangGraph** state graph: retrieve → (nothing relevant? say so) → answer only from numbered excerpts →
  check every citation maps to a real page ([`qa/tenderqa/graph.py`](qa/tenderqa/graph.py)). Ask about one tender
  (the **?** button on a shortlist row) or across all of them.
- **Evaluation:** [`qa-eval.yml`](.github/workflows/qa-eval.yml) indexes a fixed week of tenders into a throwaway
  pgvector container and scores the agent on a saved test set: retrieval hit rate, refusals on questions about tenders
  that don't exist, and **RAGAS** faithfulness, context recall and factual correctness (Gemini as judge). Results:
  [`results/qa_eval.json`](results/qa_eval.json).

  | 45 tenders (30 Nov–4 Dec 2026), 465 pages, 352 passages | Result |
  |---|---|
  | Right tender among the top 6 passages (34 questions) | **100%** |
  | Exact source passage among the top 6 | **91%** |
  | Answered with a page citation | 88% (1 wrongly refused) |
  | Questions about made-up tenders refused | **8 / 8** |
  | RAGAS faithfulness / context recall / factual correctness | 1.00 / 0.94 / 0.68 |

  Caveats: questions were written by Gemini from one passage each and judged by the same model family; 34 answerable
  questions is a small set. 11 of the 45 tenders had no readable text (scanned PDFs or Word files).
- **Limits, honestly:** Google's free tier embeds 1,000 passages a day, so passages are large (~2,800 characters, at most
  12 per tender) and about 75 tenders are read a day. Scanned PDFs and Word files are not read yet.
- **Deploy:** `bash cloud/tender-qa/deploy.sh` in AWS CloudShell (SAM stack `tender-qa`; asks for the Gemini key hidden and
  stores it as an encrypted SSM parameter).

## Files
| File | What it is |
|---|---|
| `activepieces/fetch-and-classify.ts` | The code step (fetch, taxonomy, scoring) |
| `activepieces/ai-prompt.txt` | The AI bid-manager prompt (returns JSON) |
| `activepieces/build-digest.ts` | Code step that renders the HTML/text digest, with rules-based fallback |
| `taxonomy.json` | The classification taxonomy (provinces, buyer types, industries, CIDB, flags) |
| `code/normalize-and-classify.js` | Platform-neutral version of the classifier (e.g. for an n8n Code node) |
| `cloud/` | Serverless API versions for Azure Functions and AWS Lambda (see above) |
| `LOOM-SCRIPT.md` | Script for the demo video |
| `docs/demo.mp4` | 2-minute captioned demo video |

## Ideas for v2
- Store every tender in a table/sheet to build a searchable history and spot buyer trends
- Use AI to classify tenders the keyword rules label "Other" (~40%)
- Read the tender PDF to extract CIDB/B-BBEE requirements and compulsory-briefing dates
- Telegram/WhatsApp alerts for GO tenders closing within 7 days

*Data source: National Treasury eTenders OCDS API (Open Data Commons PDDL). Note: the eTenders feed is not a complete record of all SA procurement; some entities publish elsewhere.*
