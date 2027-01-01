# Lucy

Lucy is a free, open-source, locally run workspace for preparing a happy-path marriage-based Form I-485
packet. It is built for the narrow MVP scenario: a U.S. citizen spouse, a foreign spouse residing in the
United States, and a straightforward spouse adjustment packet that can be assembled, reviewed, printed,
and mailed from your own computer.

Phase 1 is focused on:

- intake and case setup
- personalized checklist generation
- document upload tracking
- packet QA and readiness scoring
- country-specific guidance

The project follows the product direction in [REQUIREMENTS.md](REQUIREMENTS.md) and is organized as a lightweight monorepo:

```text
apps/
  api/    FastAPI rules and case-management service
  web/    Next.js frontend for intake, uploads, and packet review
docs/
  API_SPEC.md
  DATA_MODEL.md
  RULES_ENGINE.md
storage/
  uploads/   local development file storage
```

## Important product note

Lucy is an organizational tool, not legal advice. It helps collect factual answers, organize local files,
generate draft forms, assemble a printable packet, and flag unusual answers for review. The fee table and
form edition content are source-backed where implemented, but users must still review all forms, signatures,
dates, fees, and USCIS instructions before mailing.

## Local development

### API

```bash
cd /path/to/lucy
python3.13 -m venv .venv313
.venv313/bin/python -m pip install -e "apps/api[dev]"
npm run dev:api
```

On Windows, in PowerShell:

```powershell
cd C:\path\to\lucy
py -3.13 -m venv .venv313
.venv313\Scripts\python -m pip install -e "apps/api[dev]"
npm run dev:api
```

The `npm run` commands find the virtual environment on either system.

In a git worktree, skip the install. The `npm run` commands use the main checkout's environment with the worktree's own
code. If the worktree changes `apps/api/pyproject.toml` or `requirements-dev.lock`, they ask you to create one there.

### Web

```bash
cd /path/to/lucy
npm install
npm run dev:web
```

Set `NEXT_PUBLIC_API_BASE_URL=http://localhost:8000` in `apps/web/.env.local` when running the UI locally.

### Local Wi-Fi / LAN sharing

For short-lived local testing with other people on the same Wi-Fi network, run the explicit LAN mode:

```bash
npm run dev:lan
```

The command detects your LAN IPv4 address, starts the API on `0.0.0.0:8000`, starts the web app on
`0.0.0.0:3000`, points the frontend at the API on the same host name used in the browser, and lets
the API accept only the two addresses it prints plus localhost. Opening Lucy by any other name for this
computer is refused; pass that name with `--name`. It prints a friendly `.local` URL when your machine
advertises one, plus a numeric fallback:

```text
http://your-computer.local:3000
http://192.168.1.23:3000
```

Stop any existing `npm run dev:api` / `npm run dev:web` processes before using LAN mode, or provide
alternate ports:

```bash
npm run dev:lan -- --web-port 3001 --api-port 8001
```

If automatic IP detection chooses the wrong network interface, pass it directly:

```bash
npm run dev:lan -- --host 192.168.1.23
```

If the friendly `.local` name is awkward, override the printed/share name:

```bash
npm run dev:lan -- --name your-computer.local
```

The `.local` name depends on Bonjour/mDNS support on the other device. Apple devices usually handle
it automatically; the numeric fallback works when name lookup does not.

Only use LAN mode on a trusted network. Anyone who can reach the shared URL while it is running may
be able to view or edit local case data in `storage/app.db` and uploaded/generated files.

### Who can reach the API

Lucy has no login. The API answers only to `localhost` and `127.0.0.1`, and accepts changes only from pages on ports 3000
to 3002 of this computer, so other websites open in your browser cannot read or change your case. To use another address
or port without LAN mode, set these JSON lists before starting the API:

```bash
export GREEN_CARD_PACKET_ALLOWED_HOSTS='["localhost", "127.0.0.1"]'
export GREEN_CARD_PACKET_CORS_ORIGINS='["http://localhost:3005"]'
```

Command-line tools such as curl still work, so these checks do not stop another program on your computer or, in LAN mode,
another device on your network. Details are in [docs/API_SPEC.md](docs/API_SPEC.md).

### Removing personal data

Card and bank details are written only into the packet PDF. After printing, use **Delete payment files** on the packet
page. To remove a whole case, including its uploads and generated PDFs, open the case menu and choose **Delete this case**.

Deleting a case also erases its records from the database file. Earlier versions of Lucy left deleted records readable
inside `storage/app.db`. To erase those leftovers, stop Lucy and run this once. It keeps your saved cases:

```bash
node scripts/python.mjs -m app.cli.clean_database
```

It does not change backups or other copies of `storage/`.


### Browser tests

Install the test browser once, then run the suite:

```bash
npm exec --workspace web -- playwright install --only-shell chromium
npm run test:web
```

The suite clicks through the main flows in Chromium: a new case, evidence uploads, packet assembly and payment deletion,
case deletion, review, and a phone-width pass. It builds the web app and starts its own API and web servers on free ports
with a temporary database and temporary folders, so it never touches `storage/` and can run beside `npm run dev:api` and
`npm run dev:web`. It uses only made-up people and a published test card number.

Pass Playwright options after `--`, such as `npm run test:web -- -g "case menu"`. When a test fails, the output gives the
command that opens its trace.

## Import existing evidence

If you already have a local packet folder, ingest it into the case workspace:

```bash
cd /path/to/lucy
npm run ingest:evidence
```

The command will:

- scan the `MARRIAGE_EVIDENCE` directory
- create or update a case
- import documents into the upload registry
- extract key facts from supported USCIS forms
- seed the I-485 ingestion questionnaire from a detected uploaded Form I-485
- keep answers already saved in the case, and list those that differ from the documents under `kept_saved_answers`
- list files without readable text, such as scans and password-protected PDFs, under `documents_without_text`
- generate the checklist
- run QA and readiness scoring

At the end it prints a case URL such as `http://localhost:3000/?caseId=...` so the imported case opens directly in the UI.

## Inspect local case data

For development/debugging, inspect the latest case or a specific case from the local SQLite database:

```bash
npm run inspect:case -- --summary
npm run inspect:case -- --case-id <case-id>
```

The full output includes saved intake steps, merged intake, projected people/marriage facts, checklist
items, uploads with extracted fields, QA issues, and recent audit logs.

Add card or bank payment details on the Print packet page (`/packet-assembly`) to put Form G-1450 or G-1650 in the packet, or
upload your own signed Form G-1450. For debugging, [docs/DEVELOPER_CLI.md](docs/DEVELOPER_CLI.md) documents a command that
fills Form G-1450 from a JSON file.

## Web pages

- `/` start or resume a case
- `/prescreen` guided questions that decide which forms apply
- `/i485-ingestion` Form I-485 questions, PDF import, and draft PDF
- `/form-ingestion?form=<form>` the same for `i130`, `i130a`, `i765`, `i131`, and `i864`
- `/manage-tasks` evidence checklist
- `/review` what is left before printing
- `/packet-assembly` payment details and the printable packet
