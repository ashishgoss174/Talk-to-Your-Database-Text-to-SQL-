"""
db/setup_db.py
--------------
Creates and seeds the `students` table. Reads connections from the
[databases] section in .streamlit/secrets.toml.

    python db/setup_db.py        # run from the project root or db/ folder
"""

import sys
from pathlib import Path
import tomllib                      # built-in on Python 3.11+
import psycopg2

SECRETS = Path(__file__).parent.parent / ".streamlit" / "secrets.toml"

STUDENTS = [
    ("Aarav",  "Data Science",     "A", 90),
    ("Diya",   "Data Science",     "B", 100),
    ("Kabir",  "Data Science",     "A", 86),
    ("Ananya", "DevOps",           "A", 50),
    ("Rohan",  "DevOps",           "A", 35),
    ("Meera",  "Machine Learning", "B", 78),
    ("Vivaan", "Machine Learning", "A", 88),
    ("Ishaan", "Web Development",  "C", 64),
    ("Saira",  "Web Development",  "B", 72),
    ("Arjun",  "Cyber Security",   "A", 95),
]


def load_databases():
    with open(SECRETS, "rb") as f:
        data = tomllib.load(f)
    dbs = data.get("databases", {})
    if not dbs:
        sys.exit("No [databases] section found in .streamlit/secrets.toml.")
    return dbs


def pick_targets(dbs):
    names = list(dbs.keys())
    print("Available databases:")
    for i, name in enumerate(names, 1):
        print(f"  {i}. {name}")
    print(f"  {len(names) + 1}. ALL")
    raw = input("\nPick a number: ").strip()
    try:
        idx = int(raw)
    except ValueError:
        sys.exit("Invalid choice.")
    if idx == len(names) + 1:
        return list(dbs.items())
    if 1 <= idx <= len(names):
        return [(names[idx - 1], dbs[names[idx - 1]])]
    sys.exit("Invalid choice.")


def seed(name, url):
    if "sslmode=" not in url:
        url += ("&" if "?" in url else "?") + "sslmode=require"
    print(f"\n--- Seeding: {name} ---")
    conn = psycopg2.connect(url, connect_timeout=10)
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute("DROP TABLE IF EXISTS students")
    cur.execute("""
        CREATE TABLE students (
            name    VARCHAR(50),
            class   VARCHAR(50),
            section VARCHAR(5),
            marks   INTEGER
        )
    """)
    cur.executemany(
        "INSERT INTO students (name, class, section, marks) VALUES (%s, %s, %s, %s)",
        STUDENTS,
    )
    cur.execute("SELECT * FROM students ORDER BY marks DESC")
    for row in cur.fetchall():
        print("  ", row)
    cur.close()
    conn.close()
    print(f"Done. students table ready in {name}.")


dbs = load_databases()
for name, url in pick_targets(dbs):
    seed(name, url)
