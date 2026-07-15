"""
Database layer — PostgreSQL via psycopg2.

Connection is read from the DATABASE_URL environment variable.
All query helpers accept an explicit connection so callers control
transactions. The schema is created on first run via init_db().
"""
import json
import logging
import os

import psycopg2
import psycopg2.extras
from flask import current_app, g

logger = logging.getLogger(__name__)


# ── Connection ─────────────────────────────────────────────────────────────────

def _get_database_url():
    url = os.environ.get('DATABASE_URL') or current_app.config.get('DATABASE_URL')
    if not url:
        raise RuntimeError("DATABASE_URL environment variable is not set.")
    # Render gives 'postgres://' but psycopg2 needs 'postgresql://'
    if url.startswith('postgres://'):
        url = 'postgresql://' + url[len('postgres://'):]
    return url


def get_db():
    """Return the per-request database connection."""
    if 'db' not in g:
        g.db = psycopg2.connect(
            _get_database_url(),
            cursor_factory=psycopg2.extras.RealDictCursor
        )
        g.db.autocommit = False
    return g.db


def close_db(e=None):
    db = g.pop('db', None)
    if db is not None:
        db.close()


def get_db_direct():
    """
    Open a direct (non-request-scoped) connection.
    Used by pipeline scripts running outside a request context.
    Caller is responsible for closing it.
    """
    url = os.environ.get('DATABASE_URL', '')
    if url.startswith('postgres://'):
        url = 'postgresql://' + url[len('postgres://'):]
    conn = psycopg2.connect(url, cursor_factory=psycopg2.extras.RealDictCursor)
    conn.autocommit = False
    return conn


def init_db(app):
    """Create tables if they don't exist. Called once at app startup."""
    app.teardown_appcontext(close_db)

    with app.app_context():
        conn = get_db()
        cur = conn.cursor()
        cur.execute('''
            CREATE TABLE IF NOT EXISTS clusters (
                id              SERIAL PRIMARY KEY,
                summary         TEXT,
                created_at      TIMESTAMPTZ DEFAULT NOW(),
                updated_at      TIMESTAMPTZ DEFAULT NOW(),
                article_count   INTEGER DEFAULT 0,
                publisher_count INTEGER DEFAULT 0,
                coverage_data   TEXT
            );

            CREATE TABLE IF NOT EXISTS articles (
                id           SERIAL PRIMARY KEY,
                url          TEXT UNIQUE NOT NULL,
                headline     TEXT NOT NULL,
                content      TEXT,
                publisher    TEXT,
                country      TEXT,
                published_at TEXT,
                fetched_at   TIMESTAMPTZ DEFAULT NOW(),
                cluster_id   INTEGER REFERENCES clusters(id),
                embedding    TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_articles_cluster
                ON articles(cluster_id);
            CREATE INDEX IF NOT EXISTS idx_clusters_updated
                ON clusters(updated_at DESC);
        ''')
        conn.commit()
        cur.close()


# ── Article helpers ────────────────────────────────────────────────────────────

def save_article(conn, url, headline, content, publisher, country, published_at):
    """Insert article, return True if inserted, False if duplicate URL."""
    try:
        cur = conn.cursor()
        cur.execute(
            '''INSERT INTO articles
               (url, headline, content, publisher, country, published_at)
               VALUES (%s, %s, %s, %s, %s, %s)''',
            (url, headline, content, publisher, country, published_at)
        )
        conn.commit()
        cur.close()
        return True
    except psycopg2.errors.UniqueViolation:
        conn.rollback()
        return False
    except Exception as e:
        conn.rollback()
        logger.error("save_article error: %s", e)
        return False


def get_unembedded_articles(conn):
    cur = conn.cursor()
    cur.execute(
        'SELECT id, headline, content FROM articles WHERE embedding IS NULL'
    )
    rows = cur.fetchall()
    cur.close()
    return rows


def update_article_embedding(conn, article_id, embedding_list):
    cur = conn.cursor()
    cur.execute(
        'UPDATE articles SET embedding = %s WHERE id = %s',
        (json.dumps(embedding_list), article_id)
    )
    conn.commit()
    cur.close()


def get_all_embedded_articles(conn):
    cur = conn.cursor()
    cur.execute(
        '''SELECT id, url, headline, content, publisher, country,
                  published_at, embedding
           FROM articles
           WHERE embedding IS NOT NULL
           ORDER BY fetched_at DESC'''
    )
    rows = cur.fetchall()
    cur.close()
    return rows


def assign_cluster(conn, article_id, cluster_id):
    cur = conn.cursor()
    cur.execute(
        'UPDATE articles SET cluster_id = %s WHERE id = %s',
        (cluster_id, article_id)
    )
    cur.close()


# ── Cluster helpers ────────────────────────────────────────────────────────────

def create_cluster(conn):
    cur = conn.cursor()
    cur.execute(
        'INSERT INTO clusters (created_at, updated_at) VALUES (NOW(), NOW()) RETURNING id'
    )
    cluster_id = cur.fetchone()['id']
    conn.commit()
    cur.close()
    return cluster_id


def update_cluster_meta(conn, cluster_id, summary, article_count, publisher_count):
    cur = conn.cursor()
    cur.execute(
        '''UPDATE clusters
           SET summary = %s, article_count = %s, publisher_count = %s,
               updated_at = NOW()
           WHERE id = %s''',
        (summary, article_count, publisher_count, cluster_id)
    )
    conn.commit()
    cur.close()


def get_all_clusters(conn):
    cur = conn.cursor()
    cur.execute(
        '''SELECT id, summary, article_count, publisher_count,
                  updated_at, coverage_data
           FROM clusters
           WHERE article_count >= 2
           ORDER BY updated_at DESC'''
    )
    rows = cur.fetchall()
    cur.close()
    return rows


def get_cluster_row(conn, cluster_id):
    cur = conn.cursor()
    cur.execute('SELECT * FROM clusters WHERE id = %s', (cluster_id,))
    row = cur.fetchone()
    cur.close()
    return row


def get_articles_for_cluster(conn, cluster_id):
    cur = conn.cursor()
    cur.execute(
        '''SELECT id, url, headline, content, publisher, country, published_at
           FROM articles
           WHERE cluster_id = %s
           ORDER BY published_at ASC''',
        (cluster_id,)
    )
    rows = cur.fetchall()
    cur.close()
    return rows


def get_clusters_needing_analysis(conn):
    cur = conn.cursor()
    cur.execute(
        'SELECT id FROM clusters WHERE coverage_data IS NULL AND article_count >= 2'
    )
    rows = cur.fetchall()
    cur.close()
    return rows


def save_coverage_data(conn, cluster_id, data_dict):
    cur = conn.cursor()
    cur.execute(
        '''UPDATE clusters
           SET coverage_data = %s, updated_at = NOW()
           WHERE id = %s''',
        (json.dumps(data_dict, ensure_ascii=False), cluster_id)
    )
    conn.commit()
    cur.close()


def get_article_count(conn):
    cur = conn.cursor()
    cur.execute('SELECT COUNT(*) as count FROM articles')
    row = cur.fetchone()
    cur.close()
    return row['count']


def get_cluster_count(conn):
    cur = conn.cursor()
    cur.execute(
        'SELECT COUNT(*) as count FROM clusters WHERE article_count >= 2'
    )
    row = cur.fetchone()
    cur.close()
    return row['count']
