"""Turn memini's SQLite store into one SQL file that load.sql runs in Postgres.

memini's own export drops recall counts, supersession links, API keys, client defaults,
revisions and the activity log, so this copies the tables row by row instead.
"""

import hashlib
import json
import os
import shutil
import sqlite3
import struct
import sys
from datetime import datetime, timedelta, timezone

SRC, WORK = "/data/memini.db", "/work"
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)

# Column types that differ between the two schemas; every other column is copied unchanged
MILLIS = {
    "memories": {"created_at", "updated_at", "last_accessed_at", "expires_at", "valid_from",
                 "valid_to", "embed_next_run_at", "validated_at"},
    "memory_revisions": {"validated_at", "changed_at"},
    "memory_events": {"created_at"},
    "memory_jobs": {"next_run_at", "created_at", "updated_at"},
    "vector_archive": {"archived_at"},
}
ARRAYS = {"memories": {"tags"}, "memory_revisions": {"tags"}}
BOOLS = {"api_keys": {"disabled", "admin", "read_only"}}
# Parents first, for the foreign keys
TABLES = ["memories", "memory_revisions", "memory_jobs", "memory_events", "vector_archive",
          "namespace_links", "api_keys", "pins", "meta"]
IDENTITY = ["memory_revisions", "memory_jobs", "memory_events"]


def die(msg):
    sys.exit(f"export: {msg}")


def esc(s):
    if "\0" in s:
        die("a value holds a NUL byte, which Postgres text cannot store")
    for a, b in (("\\", "\\\\"), ("\t", "\\t"), ("\n", "\\n"), ("\r", "\\r")):
        s = s.replace(a, b)
    return s


def floats(blob):
    return ",".join("%.9g" % f for f in struct.unpack(f"<{len(blob) // 4}f", blob))


def cell(table, col, v):
    if v is None:
        return "\\N"
    if col in MILLIS.get(table, ()):
        return (EPOCH + timedelta(milliseconds=v)).isoformat()
    if col in ARRAYS.get(table, ()):
        quoted = ('"%s"' % t.replace("\\", "\\\\").replace('"', '\\"') for t in json.loads(v) or [])
        return esc("{%s}" % ",".join(quoted))
    if col in BOOLS.get(table, ()):
        return "t" if v else "f"
    if isinstance(v, bytes):
        return "{%s}" % floats(v)
    return repr(v) if isinstance(v, float) else esc(str(v))


def vectors(db, table):
    """Read a vec0 table through its plain shadow tables, so no SQLite extension is needed."""
    size = 4 * int(os.environ["MEMINI_EMBED_DIMS"])
    blobs = dict(db.execute(f"SELECT rowid, vectors FROM {table}_vector_chunks00"))
    out = {}
    for rowid, chunk, off in db.execute(f"SELECT rowid, chunk_id, chunk_offset FROM {table}_rowids"):
        blob = blobs[chunk][off * size:(off + 1) * size]
        if len(blob) != size:
            die(f"{table} row {rowid} has a short vector")
        out[rowid] = "[%s]" % floats(blob)
    return out


def main():
    # Work on a copy: opening the store would write to it, and it is the way back
    for suffix in ("", "-wal"):
        if os.path.exists(SRC + suffix):
            shutil.copyfile(SRC + suffix, f"{WORK}/memini.db{suffix}")
    db = sqlite3.connect(f"{WORK}/memini.db")
    if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        die("the SQLite store fails its integrity check")
    meta = dict(db.execute("SELECT key, value FROM meta"))
    if meta.get("vector_switch"):
        die("a model switch is unfinished; start memini on SQLite once to complete it")
    if meta.get("embed_model") != os.environ["MEMINI_EMBED_MODEL"]:
        die(f"vectors are from {meta.get('embed_model')}, not {os.environ['MEMINI_EMBED_MODEL']}")

    vecs = vectors(db, "vec_memories")
    data, checks = [], []

    def copy(table, cols, rows):
        rows = ["\t".join(r) for r in rows]
        data.append(f"COPY {table} ({', '.join(cols)}) FROM stdin;\n" + "".join(r + "\n" for r in rows) + "\\.\n")
        checks.append((f"{table} rows", f"SELECT count(*)::text FROM {table}", str(len(rows))))

    for table in TABLES:
        cols = [r[1] for r in db.execute(f"PRAGMA table_info({table})")]
        rows = db.execute(f"SELECT {', '.join(cols)} FROM {table} ORDER BY 1, 2").fetchall()
        if table == "memories":
            i = cols.index("rowid")
            lost = [r for r in rows if r[i] not in vecs and not r[cols.index("embed_state")]]
            if lost:
                die(f"{len(lost)} memories have no vector and no pending repair")
            keep = [c for c in cols if c != "rowid"]
            copy(table, keep + ["embedding"],
                 ([cell(table, c, v) for c, v in zip(cols, r) if c != "rowid"] + [vecs.get(r[i], "\\N")]
                  for r in rows))
        else:
            copy(table, cols, ([cell(table, c, v) for c, v in zip(cols, r)] for r in rows))

    chunk_vecs = vectors(db, "vec_chunks")
    copy("memory_chunks", ["memory_id", "chunk_idx", "namespace", "text", "embedding"],
         ([esc(mid), str(idx), esc(ns), esc(text), chunk_vecs[rowid]] for rowid, mid, idx, ns, text in db.execute(
             "SELECT c.rowid, m.id, c.chunk_idx, m.namespace, c.text FROM memory_chunks c "
             "JOIN memories m ON m.rowid = c.memory_rowid ORDER BY c.rowid")))

    # Digests computed separately on each side, over the text and the values that drive ranking
    def digest(sql):
        return hashlib.md5("".join(r[0] for r in db.execute(sql)).encode()).hexdigest()

    checks += [
        ("memory text", "SELECT md5(coalesce(string_agg(id || content || summary || fingerprint, '' ORDER BY id COLLATE \"C\"), '')) FROM memories",
         digest("SELECT id || content || summary || fingerprint FROM memories ORDER BY id")),
        ("recall counts and times", "SELECT md5(coalesce(string_agg(id || access_count || '/' || (extract(epoch FROM last_accessed_at) * 1000)::bigint, '' ORDER BY id COLLATE \"C\"), '')) FROM memories",
         digest("SELECT id || access_count || '/' || last_accessed_at FROM memories ORDER BY id")),
        ("supersession links", "SELECT md5(coalesce(string_agg(id || coalesce(superseded_by, '-'), '' ORDER BY id COLLATE \"C\"), '')) FROM memories",
         digest("SELECT id || coalesce(superseded_by, '-') FROM memories ORDER BY id")),
        ("vectors", "SELECT count(embedding)::text FROM memories", str(len(vecs))),
    ]
    body = "".join(data)
    source = hashlib.sha256(body.encode()).hexdigest()
    with open(f"{WORK}/data.sql", "w") as f:
        # Opening the schema may already have written meta rows; the copied ones win
        f.write("DELETE FROM meta;\n" + body)
        for t in IDENTITY:
            f.write(f"SELECT setval(pg_get_serial_sequence('{t}', 'id'), coalesce(max(id), 0) + 1, false) FROM {t};\n")
        for name, sql, want in checks:
            f.write(f"SELECT pg_temp.expect('{name}', ({sql}), '{want}');\n")
        f.write(f"INSERT INTO meta (key, value) VALUES ('sqlite_import', '{source}');\n")
    with open(f"{WORK}/source", "w") as f:
        f.write(source)
    print("export: " + ", ".join(f"{n} {w}" for n, _, w in checks if n.endswith("rows")))


main()
