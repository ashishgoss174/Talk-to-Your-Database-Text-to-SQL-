# 🐘 Talk to your PostgreSQL database

A Streamlit app that turns plain-English questions into SQL. You type a question, **Qwen2.5-7B-Instruct** (on Hugging Face) writes the PostgreSQL query, a safety check ensures it's read-only, the query runs on your **Supabase** database, and the results come back as a table — exportable as CSV or PDF.

Everything here runs on free tiers — no credit card required.

---

## Features

- **Multi-database support** — switch between multiple Supabase connections from a dropdown
- **AI-generated SQL** — Qwen2.5-7B-Instruct writes the query from your English question
- **AI explanation** — the app explains what the generated SQL does in plain English
- **Editable SQL** — review and modify the generated query before running it
- **Read-only safety** — only `SELECT` queries are allowed; any write operation is blocked
- **Copy / Move table** — duplicate or move a table across databases without leaving the app
- **Export results** — download as CSV or PDF, both include database name, tables, SQL query, and result data

---

## App flow (8 steps)

```mermaid
flowchart TD
    A["1. Select Database"] --> B["2. Select Table(s)"]
    B --> C["3. Ask a Question in English"]
    C --> D["4. AI Generates SQL\n(Qwen2.5-7B-Instruct)"]
    D --> E["5. AI Explains SQL"]
    E --> F["6. User Edits SQL (optional)"]
    F --> G{"7. Safety check\nSELECT only?"}
    G -- blocked --> F
    G -- ok --> H["Execute on Supabase PostgreSQL"]
    H --> I["8. Show Results\n+ CSV / PDF export"]
```

---

## Folder structure

```
sql_project/
├── app.py                      # Streamlit app — all logic in one file
├── requirements.txt            # Python dependencies
├── .venv/                      # Local virtual environment (not committed)
├── .streamlit/
│   └── secrets.toml            # DB URLs + HF token (not committed)
└── db/
    ├── setup_db.py             # Creates and seeds the students table
    └── schema.sql              # Schema SQL to paste into Supabase editor
```

---

## Tech stack

| Piece    | Choice                               | Why |
|----------|--------------------------------------|-----|
| UI       | Streamlit                            | Fast Python web app; free hosting on Streamlit Community Cloud |
| LLM      | Qwen2.5-7B-Instruct via Hugging Face | Strong at SQL/structured output; free Inference tier |
| Database | PostgreSQL on Supabase               | Free managed Postgres |
| Driver   | psycopg2-binary                      | Standard Postgres driver for Python |
| PDF      | fpdf                                 | Lightweight PDF generation |

---

## Setup

### 1. Create the Supabase database

1. Sign up at [supabase.com](https://supabase.com) and create a new project.
2. In the dashboard click **Connect** and copy the **Session pooler** connection string:
   ```
   postgresql://postgres.[PROJECT_REF]:[PASSWORD]@aws-0-[REGION].pooler.supabase.com:5432/postgres
   ```
   > Use the **session pooler** string, not the direct one. The direct endpoint is IPv6-only unless you buy the IPv4 add-on. The pooler username must include your project ref (`postgres.[PROJECT_REF]`).

### 2. Get a Hugging Face token

1. Sign up at [huggingface.co](https://huggingface.co).
2. Go to **Settings → Access Tokens → Create new token** (Read access).
3. Copy the token (starts with `hf_`).

### 3. Configure secrets

Create `.streamlit/secrets.toml`:

```toml
HF_TOKEN = "hf_your_token"

[databases]
MyDB      = "postgresql://postgres.[PROJECT_REF]:[PASSWORD]@aws-0-[REGION].pooler.supabase.com:5432/postgres"
AnotherDB = "postgresql://postgres.[PROJECT_REF2]:[PASSWORD2]@aws-0-[REGION2].pooler.supabase.com:5432/postgres"
```

Each key under `[databases]` becomes a selectable option in the app. Add as many as you need.

### 4. Run locally

```powershell
# Activate the virtual environment
.venv\Scripts\Activate.ps1

# Install dependencies (first time only)
pip install -r requirements.txt

# Seed the database (run once)
python db/setup_db.py

# Start the app
streamlit run app.py
```

Open [http://localhost:8501](http://localhost:8501) in your browser.

---

## Export format

Both CSV and PDF exports include a metadata header followed by the results.

**CSV layout:**
```
QUERY REPORT
Database: MyDB
Tables: students
SQL Query: SELECT count(*) FROM students

RESULTS (1 row(s))
count
10
```

**PDF layout:**
- **Query Details** section — database name and selected tables
- **SQL Query** section — full query in a monospace code block
- **Results** section — column-header row + alternating-striped data rows

---

## Deploy for free (Streamlit Community Cloud)

1. Push this folder to a **public GitHub repo** (`.gitignore` already keeps `.env` and `secrets.toml` out).
2. Go to [share.streamlit.io](https://share.streamlit.io), sign in with GitHub, click **New app**, choose your repo, set the main file to `app.py`.
3. Under **Advanced settings → Secrets**, paste your `secrets.toml` content.
4. Click **Deploy** — you get a public URL.

---

## Notes & gotchas

- **Free Supabase projects pause after inactivity.** If a query fails, open the dashboard to wake the project.
- **First Hugging Face call can be slow** — the model warms up on the first request.
- **PostgreSQL lowercases unquoted identifiers** — keep column and table names lowercase to avoid quoting issues.
- **Only SELECT queries run** — `is_safe()` blocks any INSERT, UPDATE, DELETE, DROP, etc.
- **Privacy** — Hugging Face free-tier inputs may be used to improve models. Don't send sensitive data.

---

## Swapping the model

Change `LLM_MODEL` in `app.py`. Any chat model on the Hugging Face Inference API works:

```python
LLM_MODEL = "Qwen/Qwen2.5-7B-Instruct"          # default
LLM_MODEL = "Qwen/Qwen2.5-Coder-7B-Instruct"    # stronger at SQL
LLM_MODEL = "mistralai/Mistral-7B-Instruct-v0.3" # lighter alternative
```
