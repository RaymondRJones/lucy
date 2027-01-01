# Lucy API

FastAPI backend for Lucy, the local marriage-based I-485 packet workflow.

## Run

Follow [Local development](../../README.md#local-development) in the root README, then run `npm run dev:api` from
the repository root.

## Main capabilities

- case creation and collaboration invites
- intake step persistence and normalization
- personalized checklist generation
- local upload metadata and binary storage
- packet QA and readiness scoring
- country guidance and explanation content

## Evidence ingestion command

```bash
cd /path/to/lucy
npm run ingest:evidence
```

Optional flags:

- `--case-id <uuid>` to update an existing case
- `--case-name "Sample marriage packet"` to set the name for a newly created case
- `--web-base-url http://localhost:3000` to customize the printed UI link
