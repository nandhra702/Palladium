"""
Database schema and query helpers for SQLite.
All SQL is plain sqlite3 — no ORM.
"""
import sqlite3
import json
from flask import current_app, g


# ── Connection management ──────────────────────────────────────────────────────

def get_db():
    """Return the per-request database connection, creating it if needed."""
    if 'db' not in g:
        g.db = sqlite3.connect(
            current_app.config['DATABASE_PATH'],
            detect_types=sqlite3.PARSE_DECLTYPES
        )
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA journal_mode=WAL")   # safe for concurrent reads
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db


def close_db(e=None):
    db = g.pop('db', None)
    if db is not None:
        db.close()


def get_db_direct(db_path):
    """
    Open a direct (non-request-scoped) connection.
    Used by pipeline scripts that run outside a request context.
    """
    conn = sqlite3.connect(db_path, detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(app):
    """Create tables if they don't exist and register teardown."""
    app.teardown_appcontext(close_db)

    with app.app_context():
        db = get_db()
        db.executescript('''
            CREATE TABLE IF NOT EXISTS clusters (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                summary         TEXT,
                created_at      TEXT DEFAULT (datetime('now')),
                updated_at      TEXT DEFAULT (datetime('now')),
                article_count   INTEGER DEFAULT 0,
                publisher_count INTEGER DEFAULT 0,
                coverage_data   TEXT
            );

            CREATE TABLE IF NOT EXISTS articles (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                url          TEXT UNIQUE NOT NULL,
                headline     TEXT NOT NULL,
                content      TEXT,
                publisher    TEXT,
                country      TEXT,
                published_at TEXT,
                fetched_at   TEXT DEFAULT (datetime('now')),
                cluster_id   INTEGER REFERENCES clusters(id),
                embedding    TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_articles_cluster
                ON articles(cluster_id);
            CREATE INDEX IF NOT EXISTS idx_articles_no_embedding
                ON articles(id) WHERE embedding IS NULL;
            CREATE INDEX IF NOT EXISTS idx_clusters_updated
                ON clusters(updated_at DESC);
        ''')
        db.commit()


# ── Article helpers ────────────────────────────────────────────────────────────

def save_article(conn, url, headline, content, publisher, country, published_at):
    """
    Insert a new article. Returns True if inserted, False if URL already exists.
    Accepts an explicit connection so callers control the transaction.
    """
    try:
        conn.execute(
            '''INSERT INTO articles
               (url, headline, content, publisher, country, published_at)
               VALUES (?, ?, ?, ?, ?, ?)''',
            (url, headline, content, publisher, country, published_at)
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False  # duplicate URL


def get_unembedded_articles(conn):
    """All articles that have no embedding yet."""
    return conn.execute(
        'SELECT id, headline, content FROM articles WHERE embedding IS NULL'
    ).fetchall()


def update_article_embedding(conn, article_id, embedding_list):
    """Persist a normalized embedding (list[float]) as JSON."""
    conn.execute(
        'UPDATE articles SET embedding = ? WHERE id = ?',
        (json.dumps(embedding_list), article_id)
    )
    conn.commit()


def get_all_embedded_articles(conn):
    """All articles that have embeddings — used for clustering."""
    return conn.execute(
        '''SELECT id, url, headline, content, publisher, country,
                  published_at, embedding
           FROM articles
           WHERE embedding IS NOT NULL
           ORDER BY fetched_at DESC'''
    ).fetchall()


def assign_cluster(conn, article_id, cluster_id):
    conn.execute(
        'UPDATE articles SET cluster_id = ? WHERE id = ?',
        (cluster_id, article_id)
    )


# ── Cluster helpers ────────────────────────────────────────────────────────────

def create_cluster(conn):
    """Insert a bare cluster row and return its new id."""
    cur = conn.execute(
        "INSERT INTO clusters (created_at, updated_at) VALUES (datetime('now'), datetime('now'))"
    )
    conn.commit()
    return cur.lastrowid


def update_cluster_meta(conn, cluster_id, summary, article_count, publisher_count):
    conn.execute(
        '''UPDATE clusters
           SET summary = ?, article_count = ?, publisher_count = ?,
               updated_at = datetime('now')
           WHERE id = ?''',
        (summary, article_count, publisher_count, cluster_id)
    )
    conn.commit()


def get_all_clusters(conn):
    """Clusters with at least 2 articles, newest first."""
    return conn.execute(
        '''SELECT id, summary, article_count, publisher_count,
                  updated_at, coverage_data
           FROM clusters
           WHERE article_count >= 2
           ORDER BY updated_at DESC'''
    ).fetchall()


def get_cluster_row(conn, cluster_id):
    return conn.execute(
        'SELECT * FROM clusters WHERE id = ?', (cluster_id,)
    ).fetchone()


def get_articles_for_cluster(conn, cluster_id):
    return conn.execute(
        '''SELECT id, url, headline, content, publisher, country, published_at
           FROM articles
           WHERE cluster_id = ?
           ORDER BY published_at ASC''',
        (cluster_id,)
    ).fetchall()


def get_clusters_needing_analysis(conn):
    """Clusters that have articles but no coverage_data yet."""
    return conn.execute(
        '''SELECT id FROM clusters
           WHERE coverage_data IS NULL AND article_count >= 2'''
    ).fetchall()


def save_coverage_data(conn, cluster_id, data_dict):
    conn.execute(
        '''UPDATE clusters
           SET coverage_data = ?, updated_at = datetime('now')
           WHERE id = ?''',
        (json.dumps(data_dict, ensure_ascii=False), cluster_id)
    )
    conn.commit()


def get_article_count(conn):
    return conn.execute('SELECT COUNT(*) FROM articles').fetchone()[0]


def get_cluster_count(conn):
    return conn.execute(
        'SELECT COUNT(*) FROM clusters WHERE article_count >= 2'
    ).fetchone()[0]
