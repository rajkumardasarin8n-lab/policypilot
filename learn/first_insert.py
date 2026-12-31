import os
import psycopg
from dotenv import load_dotenv

load_dotenv()
db_url = os.getenv("DATABASE_URL")

with psycopg.connect(db_url) as conn:
    conn.execute("INSERT INTO insurers (name, short_code) values (%s,%s)",
                 ("Vidya","Love"),)
    row = conn.execute("select id, name from insurers where short_code = %s", ("Love",)).fetchone()
    print(row)
    