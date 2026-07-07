"""
app.py
------
Streamlit text-to-SQL app — 8-step flow + utilities:
  1. Select Database
  2. Select Table(s)
     ↳ Copy / Move a Table (expandable)
  3. Ask Question in English
  4. AI Generates SQL
  5. AI Explains SQL
  6. User Can Edit SQL
  7. Execute Query
  8. Show Results (with CSV / PDF export)
"""

import io
import os
import re
import csv

import streamlit as st
import psycopg2
from huggingface_hub import InferenceClient

try:
    from fpdf import FPDF
    _FPDF_AVAILABLE = True
except ImportError:
    _FPDF_AVAILABLE = False

LLM_MODEL = "Qwen/Qwen2.5-7B-Instruct"


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

def cfg(key, default=None):
    """Read from Streamlit secrets (deployed) or environment (local)."""
    try:
        if key in st.secrets:
            return st.secrets[key]
    except Exception:
        pass
    return os.environ.get(key, default)


def get_databases():
    """
    Return {label: url} dict.
    Supports a [databases] section in secrets.toml for multiple DBs,
    or falls back to a single DATABASE_URL key.
    """
    try:
        if "databases" in st.secrets:
            return dict(st.secrets["databases"])
    except Exception:
        pass
    url = cfg("DATABASE_URL")
    if url:
        return {"default": url}
    return {}


def get_llm():
    token = cfg("HF_TOKEN")
    if not token:
        st.error("Set HF_TOKEN (env var locally, or a secret when deployed).")
        st.stop()
    return InferenceClient(api_key=token)


def make_connection(url):
    if "sslmode=" not in url:
        url += ("&" if "?" in url else "?") + "sslmode=require"
    return psycopg2.connect(url, connect_timeout=10)


# ---------------------------------------------------------------------------
# Database introspection (cached so we don't hit the DB on every rerender)
# ---------------------------------------------------------------------------

@st.cache_data(ttl=300)
def fetch_tables(url):
    conn = make_connection(url)
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
            ORDER BY table_name
        """)
        return [row[0] for row in cur.fetchall()]
    finally:
        conn.close()


@st.cache_data(ttl=300)
def fetch_schema(url, tables):
    """Build a human-readable schema string for the selected tables."""
    conn = make_connection(url)
    sections = []
    try:
        cur = conn.cursor()
        for table in tables:
            cur.execute("""
                SELECT column_name, data_type
                FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = %s
                ORDER BY ordinal_position
            """, (table,))
            cols = cur.fetchall()
            col_lines = "\n".join(f"    - {c} ({t})" for c, t in cols)
            sections.append(f"Table: {table}\n{col_lines}")
    finally:
        conn.close()
    return "\n\n".join(sections)


# ---------------------------------------------------------------------------
# SQL helpers
# ---------------------------------------------------------------------------

def build_system_prompt(schema):
    return f"""You convert English questions into a single valid PostgreSQL query.

{schema}

Rules:
  - Write valid PostgreSQL. Use LIMIT for top-N queries (not TOP).
  - All identifiers are lowercase; do not wrap them in quotes.
  - Return ONLY the SQL query — no explanation, no markdown, no backticks.
  - Do not end the query with a semicolon.
  - Only ever produce SELECT queries. Never INSERT, UPDATE, DELETE, DROP,
    ALTER, TRUNCATE, or anything that modifies data."""


def clean_sql(text):
    text = (text or "").strip()
    text = re.sub(r"^```(?:sql)?", "", text, flags=re.IGNORECASE).strip()
    text = re.sub(r"```$", "", text).strip()
    return text.rstrip(";").strip()


def is_safe(sql):
    lowered = sql.lower().strip()
    if not lowered.startswith("select"):
        return False
    forbidden = ["insert", "update", "delete", "drop", "alter",
                 "create", "replace", "truncate", "grant", "revoke"]
    return not any(re.search(rf"\b{w}\b", lowered) for w in forbidden)


def ai_generate_sql(client, question, schema):
    completion = client.chat.completions.create(
        model=LLM_MODEL,
        messages=[
            {"role": "system", "content": build_system_prompt(schema)},
            {"role": "user",   "content": question},
        ],
        max_tokens=200,
        temperature=0.0,
    )
    return clean_sql(completion.choices[0].message.content)


def ai_explain_sql(client, sql):
    completion = client.chat.completions.create(
        model=LLM_MODEL,
        messages=[
            {"role": "system", "content": (
                "Explain the following SQL query in plain English in 2-3 concise sentences. "
                "Focus on what data it retrieves and any filters or ordering applied."
            )},
            {"role": "user", "content": sql},
        ],
        max_tokens=150,
        temperature=0.0,
    )
    return completion.choices[0].message.content.strip()


def run_query(url, sql):
    conn = make_connection(url)
    try:
        cur = conn.cursor()
        cur.execute(sql)
        rows = cur.fetchall()
        cols = [d[0] for d in cur.description] if cur.description else []
        return cols, rows
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Export helpers
# ---------------------------------------------------------------------------

def results_to_csv(cols, rows, db_name, tables, sql):
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["QUERY REPORT"])
    writer.writerow(["Database: " + db_name])
    writer.writerow(["Tables: " + ", ".join(tables)])
    sql_lines = sql.strip().split("\n")
    writer.writerow(["SQL Query: " + sql_lines[0]])
    for line in sql_lines[1:]:
        writer.writerow([line])
    writer.writerow([])
    writer.writerow(["RESULTS ({} row(s))".format(len(rows))])
    writer.writerow(cols)
    writer.writerows(rows)
    return output.getvalue().encode("utf-8")


def results_to_pdf(cols, rows, db_name, tables, sql):
    orientation = "L" if len(cols) > 5 else "P"
    pdf = FPDF(orientation=orientation)
    pdf.set_auto_page_break(True, 15)
    pdf.add_page()

    usable_w = pdf.w - pdf.l_margin - pdf.r_margin
    col_w = usable_w / max(len(cols), 1)
    row_h = 7

    # Title
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 12, "Query Report", 0, 1, "C")
    pdf.ln(2)

    # ── Query Details section ──
    pdf.set_fill_color(220, 220, 220)
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(0, 8, "  Query Details", 0, 1, "L", True)
    pdf.ln(1)

    pdf.set_font("Helvetica", "B", 9)
    pdf.set_text_color(60, 60, 60)
    pdf.cell(35, 7, "Database:", 0, 0, "L")
    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(0, 0, 0)
    pdf.cell(0, 7, db_name, 0, 1, "L")

    pdf.set_font("Helvetica", "B", 9)
    pdf.set_text_color(60, 60, 60)
    pdf.cell(35, 7, "Tables:", 0, 0, "L")
    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(0, 0, 0)
    pdf.cell(0, 7, ", ".join(tables), 0, 1, "L")

    pdf.ln(3)

    # ── SQL Query section ──
    pdf.set_fill_color(220, 220, 220)
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(0, 8, "  SQL Query", 0, 1, "L", True)
    pdf.ln(1)

    pdf.set_fill_color(248, 248, 248)
    pdf.set_font("Courier", "", 8)
    pdf.set_text_color(0, 0, 0)
    pdf.multi_cell(usable_w, 6, sql.strip(), 1, "L", True)
    pdf.ln(4)

    # ── Results section ──
    pdf.set_fill_color(220, 220, 220)
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(0, 8, "  Results ({} row(s))".format(len(rows)), 0, 1, "L", True)
    pdf.ln(1)

    # Column headers
    pdf.set_fill_color(52, 152, 219)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 9)
    for col in cols:
        pdf.cell(col_w, row_h + 1, str(col)[:25], 1, 0, "C", True)
    pdf.ln()

    # Data rows
    pdf.set_text_color(0, 0, 0)
    pdf.set_font("Helvetica", "", 8)
    for i, row in enumerate(rows):
        if i % 2 == 0:
            pdf.set_fill_color(245, 245, 245)
        else:
            pdf.set_fill_color(255, 255, 255)
        for cell in row:
            val = "" if cell is None else str(cell)[:30]
            pdf.cell(col_w, row_h, val, 1, 0, "L", True)
        pdf.ln()

    raw = pdf.output("", "S")
    return raw if isinstance(raw, bytes) else raw.encode("latin-1")


# ---------------------------------------------------------------------------
# Copy / Move table helper
# ---------------------------------------------------------------------------

def _pg_col_type(data_type, max_len):
    dt = data_type.lower()
    if dt in ("character varying", "varchar"):
        return f"VARCHAR({max_len})" if max_len else "TEXT"
    if dt == "character":
        return f"CHAR({max_len})" if max_len else "CHAR(1)"
    if dt in ("integer", "int", "int4"):
        return "INTEGER"
    if dt in ("bigint", "int8"):
        return "BIGINT"
    if dt in ("smallint", "int2"):
        return "SMALLINT"
    if dt in ("text",):
        return "TEXT"
    if dt in ("boolean",):
        return "BOOLEAN"
    if dt in ("date",):
        return "DATE"
    if dt.startswith("timestamp"):
        return data_type.upper()
    return data_type.upper()


def copy_table(src_url, src_table, dst_url, dst_table, move=False):
    """Copy (or move) src_table to dst_table, optionally across databases."""
    if src_url == dst_url and src_table == dst_table:
        raise ValueError(
            "Source and destination are the same table. Choose a different target name."
        )

    # Read source schema + data
    src_conn = make_connection(src_url)
    try:
        cur = src_conn.cursor()
        cur.execute("""
            SELECT column_name, data_type, character_maximum_length, is_nullable
            FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = %s
            ORDER BY ordinal_position
        """, (src_table,))
        col_meta = cur.fetchall()
        if not col_meta:
            raise ValueError(f"Table '{src_table}' not found in source database.")
        cur.execute(f'SELECT * FROM "{src_table}"')
        rows = cur.fetchall()
        col_names = [d[0] for d in cur.description]
    finally:
        src_conn.close()

    # Build CREATE TABLE DDL
    col_defs = [
        f'"{name}" {_pg_col_type(dtype, maxlen)}'
        + ("" if nullable == "YES" else " NOT NULL")
        for name, dtype, maxlen, nullable in col_meta
    ]
    create_sql = f'CREATE TABLE "{dst_table}" ({", ".join(col_defs)})'

    # Write to destination
    dst_conn = make_connection(dst_url)
    try:
        cur = dst_conn.cursor()
        cur.execute(create_sql)
        if rows:
            cols_q = ", ".join(f'"{c}"' for c in col_names)
            placeholders = ", ".join(["%s"] * len(col_names))
            cur.executemany(
                f'INSERT INTO "{dst_table}" ({cols_q}) VALUES ({placeholders})',
                rows,
            )
        dst_conn.commit()
    finally:
        dst_conn.close()

    # Drop source if moving
    if move:
        src_conn2 = make_connection(src_url)
        try:
            cur = src_conn2.cursor()
            cur.execute(f'DROP TABLE "{src_table}"')
            src_conn2.commit()
        finally:
            src_conn2.close()

    return len(rows)


# ---------------------------------------------------------------------------
# Session state initialisation
# ---------------------------------------------------------------------------

for key, default in [
    ("generated_sql", ""),
    ("explanation", ""),
    ("last_question", ""),
    ("last_tables", []),
    ("result_cols", None),
    ("result_rows", []),
]:
    if key not in st.session_state:
        st.session_state[key] = default


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------

st.set_page_config(
    page_title="Talk to your Postgres DB",
    page_icon="🐘",
    layout="wide",
)
st.title("🐘 Talk to your PostgreSQL database")
st.caption(f"Powered by {LLM_MODEL} (Hugging Face Inference) + Supabase")

# ── Step 1: Select Database ─────────────────────────────────────────────────
st.divider()
st.subheader("Step 1 · Select Database")

databases = get_databases()
if not databases:
    st.error("No database configured. Add DATABASE_URL to `.streamlit/secrets.toml`.")
    st.stop()

db_label = st.selectbox("Database", list(databases.keys()), label_visibility="collapsed")
db_url = databases[db_label]
st.caption(f"Connected: **{db_label}**")

# ── Step 2: Select Table(s) ─────────────────────────────────────────────────
st.divider()
st.subheader("Step 2 · Select Table(s)")

try:
    all_tables = fetch_tables(db_url)
except Exception as e:
    st.error(f"Cannot connect to database: {e}")
    st.stop()

if not all_tables:
    st.warning("No tables found in the public schema.")
    st.stop()

selected_tables = st.multiselect(
    "Choose tables to include in the query context",
    all_tables,
    default=all_tables[:1],
)

if not selected_tables:
    st.info("Select at least one table to continue.")
    st.stop()

# Reset generated SQL + results when the table selection changes
if selected_tables != st.session_state.last_tables:
    st.session_state.generated_sql = ""
    st.session_state.explanation = ""
    st.session_state.last_tables = selected_tables
    st.session_state.result_cols = None
    st.session_state.result_rows = []

schema = fetch_schema(db_url, tuple(selected_tables))
with st.expander("View detected schema"):
    st.code(schema, language="text")

# ── Copy / Move a Table ──────────────────────────────────────────────────────
with st.expander("🔁 Copy / Move a Table"):
    cm_col1, cm_col2 = st.columns(2)
    with cm_col1:
        cm_src = st.selectbox("Source table", all_tables, key="cm_src")
    with cm_col2:
        cm_dst_label = st.selectbox("Target database", list(databases.keys()), key="cm_dst_db")

    cm_dst_table = st.text_input(
        "Target table name",
        value=cm_src or "",
        key="cm_dst_table",
        help="Name for the table in the target database.",
    )
    cm_op = st.radio("Operation", ["Copy", "Move"], horizontal=True, key="cm_op")

    if cm_op == "Move":
        st.warning("Move will **DROP** the source table after copying. This cannot be undone.")

    if st.button("Execute", key="cm_btn", type="primary"):
        if not cm_src or not cm_dst_table.strip():
            st.error("Please specify both source and target table names.")
        else:
            cm_dst_url = databases[cm_dst_label]
            is_move = cm_op == "Move"
            with st.spinner(f"{'Moving' if is_move else 'Copying'} `{cm_src}` → `{cm_dst_table}` …"):
                try:
                    n = copy_table(db_url, cm_src, cm_dst_url, cm_dst_table.strip(), move=is_move)
                    verb = "Moved" if is_move else "Copied"
                    st.success(f"{verb} {n} row(s) into `{cm_dst_table}` on **{cm_dst_label}**.")
                    fetch_tables.clear()
                except Exception as exc:
                    st.error(f"Operation failed: {exc}")

# ── Step 3: Ask Question ────────────────────────────────────────────────────
st.divider()
st.subheader("Step 3 · Ask a Question in English")

question = st.text_input(
    "Your question",
    placeholder="e.g. How many students scored above 80?",
    label_visibility="collapsed",
)

# Reset when the question changes
if question != st.session_state.last_question:
    st.session_state.generated_sql = ""
    st.session_state.explanation = ""
    st.session_state.last_question = question
    st.session_state.result_cols = None
    st.session_state.result_rows = []

if not question:
    st.stop()

# ── Steps 4 + 5: Generate SQL & Explain ────────────────────────────────────
st.divider()
generate_btn = st.button("✨ Generate SQL", type="primary")

if generate_btn:
    st.session_state.result_cols = None
    st.session_state.result_rows = []
    client = get_llm()

    with st.spinner("Step 4 · Generating SQL..."):
        try:
            st.session_state.generated_sql = ai_generate_sql(client, question, schema)
        except Exception as e:
            st.error(f"Could not generate SQL: {e}")
            st.stop()

    with st.spinner("Step 5 · Explaining SQL..."):
        try:
            st.session_state.explanation = ai_explain_sql(client, st.session_state.generated_sql)
        except Exception:
            st.session_state.explanation = ""

if not st.session_state.generated_sql:
    st.stop()

st.subheader("Step 4 · Generated SQL")
st.code(st.session_state.generated_sql, language="sql")

if st.session_state.explanation:
    st.subheader("Step 5 · SQL Explanation")
    st.info(st.session_state.explanation)

# ── Step 6: Edit SQL ────────────────────────────────────────────────────────
st.divider()
st.subheader("Step 6 · Edit SQL (optional)")

edited_sql = st.text_area(
    "SQL editor",
    value=st.session_state.generated_sql,
    height=120,
    label_visibility="collapsed",
)

# ── Step 7: Execute Query ───────────────────────────────────────────────────
st.divider()
st.subheader("Step 7 · Execute Query")

run_btn = st.button("▶ Run Query", type="primary")

if run_btn:
    if not is_safe(edited_sql):
        st.warning("Only read-only SELECT queries are allowed.")
    else:
        with st.spinner("Running query..."):
            try:
                cols, rows = run_query(db_url, edited_sql)
                st.session_state.result_cols = cols
                st.session_state.result_rows = rows
            except Exception as e:
                st.error(f"Query failed: {e}")

# ── Step 8: Show Results ────────────────────────────────────────────────────
if st.session_state.result_cols is not None:
    st.divider()
    st.subheader("Step 8 · Results")

    _cols = st.session_state.result_cols
    _rows = st.session_state.result_rows

    if _rows:
        st.success(f"{len(_rows)} row(s) returned.")
        st.dataframe(
            [dict(zip(_cols, row)) for row in _rows],
            use_container_width=True,
        )

        st.markdown("**Export results:**")
        exp_col1, exp_col2 = st.columns(2)
        with exp_col1:
            st.download_button(
                "⬇ Download CSV",
                data=results_to_csv(_cols, _rows, db_label, selected_tables, edited_sql),
                file_name="results.csv",
                mime="text/csv",
                use_container_width=True,
            )
        with exp_col2:
            if _FPDF_AVAILABLE:
                try:
                    st.download_button(
                        "⬇ Download PDF",
                        data=results_to_pdf(_cols, _rows, db_label, selected_tables, edited_sql),
                        file_name="results.pdf",
                        mime="application/pdf",
                        use_container_width=True,
                    )
                except Exception as pdf_err:
                    st.warning(f"PDF generation failed: {pdf_err}")
            else:
                st.info("Install `fpdf2` to enable PDF export (`pip install fpdf2`).")
    else:
        st.info("The query returned no rows.")
