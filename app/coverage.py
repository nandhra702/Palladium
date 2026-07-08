"""
Coverage Analysis
-----------------
Deterministic, offline analysis of how different publishers covered the same
event cluster. No LLM, no external API calls.

For each cluster it computes:

  common_entities    — entities mentioned by >= COMMON_THRESHOLD of publishers
  exclusive_entities — entities mentioned by exactly one publisher
  entity_consensus   — every named entity ranked by how many publishers cited it
  publisher_emphasis — top-N TF-IDF keywords per publisher
  coverage_overlap   — mean pairwise cosine similarity of article embeddings
                       (reuses embeddings already stored in the DB)

Entity types kept: PERSON, ORG, GPE, LOC, EVENT, NORP
  PERSON  — people
  ORG     — organisations / companies
  GPE     — countries, cities, states
  LOC     — geographic locations
  EVENT   — named events
  NORP    — nationalities, religious or political groups

Can be run standalone:
    python -m app.coverage
"""
import json
import logging
import re
import string
from collections import defaultdict
from pathlib import Path

import numpy as np
import spacy
from sklearn.feature_extraction.text import TfidfVectorizer

logger = logging.getLogger(__name__)

# ── spaCy model (loaded once at module import) ─────────────────────────────────
try:
    _nlp = spacy.load('en_core_web_sm', disable=['parser', 'lemmatizer'])
except OSError:
    raise RuntimeError(
        "spaCy model 'en_core_web_sm' not found. "
        "Run: python -m spacy download en_core_web_sm"
    )

# Entity types we care about
ENTITY_TYPES = {'PERSON', 'ORG', 'GPE', 'LOC', 'EVENT', 'NORP'}

# TF-IDF stop-words extension — domain noise to suppress in keyword lists
_EXTRA_STOP = {
    'said', 'say', 'says', 'told', 'also', 'would', 'could', 'new',
    'year', 'years', 'day', 'days', 'week', 'time', 'people', 'Mr',
    'Ms', 'according', 'including', 'many', 'government', 'country',
    'countries', 'per', 'cent', 'percent', 'one', 'two', 'three',
    'first', 'last', 'report', 'reports', 'reported', 'add', 'added',
    'january', 'february', 'march', 'april', 'may', 'june', 'july',
    'august', 'september', 'october', 'november', 'december',
    'monday', 'tuesday', 'wednesday', 'thursday', 'friday',
    'saturday', 'sunday',
}


# ── Helpers ────────────────────────────────────────────────────────────────────

def _normalise_entity(text):
    """Title-case and strip leading/trailing punctuation + whitespace."""
    text = text.strip().strip(string.punctuation).strip()
    # Collapse internal whitespace
    text = re.sub(r'\s+', ' ', text)
    return text.title() if text else ''


def _extract_entities(text, max_chars=8000):
    """
    Run spaCy NER on text (capped to avoid slow processing on huge articles).
    Returns a set of (normalised_text, entity_type) tuples.
    """
    if not text:
        return set()
    doc = _nlp(text[:max_chars])
    entities = set()
    for ent in doc.ents:
        if ent.label_ not in ENTITY_TYPES:
            continue
        norm = _normalise_entity(ent.text)
        if len(norm) < 2 or norm.lower() in _EXTRA_STOP:
            continue
        # Skip pure numbers and very short single-word tokens
        if re.fullmatch(r'[\d\s,.\-]+', norm):
            continue
        entities.add((norm, ent.label_))
    return entities


def _build_tfidf_keywords(publisher_texts, top_n=5):
    """
    Given a dict of {publisher: combined_text}, return
    {publisher: [keyword1, keyword2, ...]} using TF-IDF.

    Each publisher's articles are merged into one document so that
    TF-IDF captures what that publisher uniquely emphasised vs. the
    rest of the cluster corpus.
    """
    if len(publisher_texts) < 2:
        # TF-IDF is not meaningful with a single document
        return {pub: [] for pub in publisher_texts}

    publishers = list(publisher_texts.keys())
    corpus     = [publisher_texts[p] for p in publishers]

    # Build custom stop-word list
    from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS
    stop_words = set(ENGLISH_STOP_WORDS) | _EXTRA_STOP

    try:
        vec = TfidfVectorizer(
            stop_words=list(stop_words),
            ngram_range=(1, 2),          # unigrams + bigrams
            min_df=1,
            max_features=5000,
            token_pattern=r'(?u)\b[a-zA-Z][a-zA-Z\-]{2,}\b',  # letters only, >=3 chars
        )
        tfidf_matrix = vec.fit_transform(corpus)
        feature_names = vec.get_feature_names_out()
    except ValueError:
        # Corpus too sparse
        return {pub: [] for pub in publishers}

    result = {}
    for i, publisher in enumerate(publishers):
        row    = tfidf_matrix[i].toarray().flatten()
        top_ix = row.argsort()[::-1][:top_n * 3]  # get extra, then filter

        keywords = []
        for ix in top_ix:
            if row[ix] == 0:
                break
            kw = feature_names[ix]
            # Skip if it's a substring of the publisher name
            if kw.lower() in publisher.lower():
                continue
            keywords.append(kw)
            if len(keywords) == top_n:
                break

        result[publisher] = keywords

    return result


def _coverage_overlap(articles):
    """
    Mean pairwise cosine similarity of all article embeddings in the cluster.
    Embeddings are already L2-normalised so dot product = cosine similarity.
    Returns a float in [0, 1], or None if embeddings are unavailable.
    """
    vectors = []
    for a in articles:
        # sqlite3.Row supports key access but not .get() — use try/except
        try:
            emb = a['embedding']
        except (KeyError, IndexError):
            emb = None
        if not emb:
            continue
        try:
            v = json.loads(emb) if isinstance(emb, str) else emb
            vectors.append(np.array(v, dtype=np.float32))
        except (json.JSONDecodeError, ValueError):
            continue

    if len(vectors) < 2:
        return None

    mat  = np.stack(vectors)                  # (n, 384)
    sim  = mat @ mat.T                        # (n, n) — already normalised
    n    = len(vectors)
    # Mean of upper triangle (excluding diagonal)
    mask = np.triu(np.ones((n, n), dtype=bool), k=1)
    mean_sim = float(sim[mask].mean())
    return round(max(0.0, min(1.0, mean_sim)), 4)


# ── Core analysis function ─────────────────────────────────────────────────────

def analyze_cluster(articles):
    """
    Analyse how different publishers covered the same event.

    Parameters
    ----------
    articles : list[sqlite3.Row | dict]
        Each item must have keys: headline, content, publisher, published_at.
        Optionally 'embedding' for coverage_overlap.

    Returns
    -------
    dict with keys:
        common_entities    : list[{text, type, publisher_count}]
        exclusive_entities : list[{text, type, publisher}]
        entity_consensus   : list[{text, type, publisher_count, publishers}]
        publisher_emphasis : dict[publisher -> list[str]]
        coverage_overlap   : float | None
        publisher_count    : int
        article_count      : int
    """
    result = {
        'common_entities':    [],
        'exclusive_entities': [],
        'entity_consensus':   [],
        'publisher_emphasis': {},
        'coverage_overlap':   None,
        'publisher_count':    0,
        'article_count':      0,
    }

    if len(articles) < 2:
        return result

    # ── Group articles by publisher ────────────────────────────────────────────
    # One publisher may have multiple articles in the cluster — merge them.
    pub_texts    = defaultdict(list)   # publisher -> [full texts]
    pub_entities = defaultdict(set)    # publisher -> set of (norm_text, type)

    for a in articles:
        pub     = a['publisher'] or 'Unknown'
        content = a['content'] or ''
        headline = a['headline'] or ''
        full_text = f"{headline}. {content}"

        pub_texts[pub].append(full_text)

        # NER on headline + content
        entities = _extract_entities(full_text)
        pub_entities[pub].update(entities)

    publishers     = list(pub_texts.keys())
    n_publishers   = len(publishers)

    result['publisher_count'] = n_publishers
    result['article_count']   = len(articles)

    # ── Entity consensus ───────────────────────────────────────────────────────
    # Count how many distinct publishers mentioned each entity
    entity_publisher_map = defaultdict(set)   # (text, type) -> {publishers}
    for pub, entities in pub_entities.items():
        for ent in entities:
            entity_publisher_map[ent].add(pub)

    consensus = []
    for (text, etype), pubs in entity_publisher_map.items():
        consensus.append({
            'text':           text,
            'type':           etype,
            'publisher_count': len(pubs),
            'publishers':     sorted(pubs),
        })

    # Sort: most-mentioned first, then alphabetically
    consensus.sort(key=lambda x: (-x['publisher_count'], x['text']))
    result['entity_consensus'] = consensus

    # ── Common entities ────────────────────────────────────────────────────────
    from config import Config
    threshold = Config.COMMON_ENTITY_THRESHOLD   # default 0.80

    common = [
        {
            'text':           e['text'],
            'type':           e['type'],
            'publisher_count': e['publisher_count'],
        }
        for e in consensus
        if e['publisher_count'] / n_publishers >= threshold
    ]
    result['common_entities'] = common

    # ── Exclusive entities ─────────────────────────────────────────────────────
    exclusive = [
        {
            'text':      e['text'],
            'type':      e['type'],
            'publisher': e['publishers'][0],
        }
        for e in consensus
        if e['publisher_count'] == 1
    ]
    # Sort by publisher so they group nicely in the template
    exclusive.sort(key=lambda x: x['publisher'])
    result['exclusive_entities'] = exclusive

    # ── Publisher emphasis (TF-IDF) ────────────────────────────────────────────
    # Merge each publisher's article texts into one document
    merged_texts = {pub: ' '.join(texts) for pub, texts in pub_texts.items()}
    result['publisher_emphasis'] = _build_tfidf_keywords(
        merged_texts,
        top_n=Config.TOP_KEYWORDS_PER_PUBLISHER,
    )

    # ── Coverage overlap ───────────────────────────────────────────────────────
    result['coverage_overlap'] = _coverage_overlap(articles)

    return result


# ── Pipeline runner ────────────────────────────────────────────────────────────

def run_coverage_analysis(conn=None):
    """
    Run analyze_cluster() for every cluster that has no coverage_data yet.
    Writes results back to clusters.coverage_data.
    Returns number of clusters analysed.
    """
    if conn is None:
        from app.models import get_db
        conn = get_db()

    from app.models import (
        get_clusters_needing_analysis,
        get_articles_for_cluster,
        save_coverage_data,
    )

    pending = get_clusters_needing_analysis(conn)
    if not pending:
        logger.info("No clusters need coverage analysis.")
        return 0

    logger.info("Running coverage analysis for %d clusters...", len(pending))
    analysed = 0

    for row in pending:
        cluster_id = row['id']
        articles   = get_articles_for_cluster(conn, cluster_id)

        # Also fetch embeddings for coverage_overlap
        articles_with_emb = conn.execute(
            '''SELECT id, headline, content, publisher, published_at, embedding
               FROM articles WHERE cluster_id = ?
               ORDER BY published_at ASC''',
            (cluster_id,)
        ).fetchall()

        try:
            data = analyze_cluster(articles_with_emb)
            save_coverage_data(conn, cluster_id, data)
            analysed += 1
            logger.debug(
                "  Cluster %d: %d common, %d exclusive, overlap=%.2f",
                cluster_id,
                len(data['common_entities']),
                len(data['exclusive_entities']),
                data['coverage_overlap'] or 0,
            )
        except Exception as e:
            logger.warning("Coverage analysis failed for cluster %d: %s", cluster_id, e)

    logger.info("Coverage analysis complete. Analysed %d clusters.", analysed)
    return analysed


# ── Standalone runner ──────────────────────────────────────────────────────────

if __name__ == '__main__':
    import sys
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s  %(levelname)-7s  %(message)s',
        datefmt='%H:%M:%S',
    )

    sys.path.insert(0, str(Path(__file__).parent.parent))
    from app import create_app
    app = create_app()

    with app.app_context():
        from app.models import get_db, get_all_clusters
        conn = get_db()

        n = run_coverage_analysis(conn)
        print(f"\n  Clusters analysed: {n}\n")

        # Print detailed sample for the largest cluster
        clusters = get_all_clusters(conn)
        if not clusters:
            print("  No clusters found.")
            sys.exit(0)

        # Pick the cluster with the most articles
        biggest = max(clusters, key=lambda c: c['article_count'])
        print(f"  Sample — Cluster {biggest['id']}  "
              f"({biggest['publisher_count']} publishers / "
              f"{biggest['article_count']} articles)")
        print(f"  Summary: {biggest['summary']}\n")

        if biggest['coverage_data']:
            data = json.loads(biggest['coverage_data'])

            print("  COMMON ENTITIES:")
            for e in data['common_entities'][:8]:
                print(f"    [{e['type']:6}] {e['text']}  "
                      f"({e['publisher_count']} publishers)")

            print("\n  PUBLISHER EMPHASIS:")
            for pub, kws in data['publisher_emphasis'].items():
                print(f"    {pub[:30]:<30}  {', '.join(kws)}")

            print("\n  EXCLUSIVE ENTITIES (first 10):")
            for e in data['exclusive_entities'][:10]:
                print(f"    {e['publisher'][:25]:<25}  "
                      f"[{e['type']:6}] {e['text']}")

            overlap = data.get('coverage_overlap')
            if overlap is not None:
                print(f"\n  COVERAGE OVERLAP: {overlap:.1%}")

        print()
