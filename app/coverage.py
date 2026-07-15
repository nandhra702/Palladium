"""
Coverage Analysis — Phase 2: Media Intelligence Layer
------------------------------------------------------
All analysis is deterministic. No LLM, no external APIs.

Functions in this module (all called from analyze_cluster):
  1. _extract_entities       — spaCy NER
  2. _extract_info_units     — NER + noun phrases, normalised
  3. build_information_flow  — chronological "new facts" timeline
  4. build_coverage_dimensions — keyword-scored dimension profiles per publisher
  5. build_coverage_matrix   — fact × publisher presence matrix
  6. build_completeness      — per-publisher coverage completeness %
  7. build_read_two          — greedy set-cover article recommendation
  8. _build_tfidf_keywords   — TF-IDF top-N per publisher
  9. _coverage_overlap       — mean pairwise cosine similarity
 10. analyze_cluster         — orchestrates everything, returns one dict
 11. run_coverage_analysis   — pipeline runner (updates DB)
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

# ── spaCy (loaded once) ────────────────────────────────────────────────────────
try:
    _nlp = spacy.load('en_core_web_sm')
except OSError:
    raise RuntimeError(
        "spaCy model 'en_core_web_sm' not found. "
        "Run: python -m spacy download en_core_web_sm"
    )

ENTITY_TYPES = {'PERSON', 'ORG', 'GPE', 'LOC', 'EVENT', 'NORP'}

_EXTRA_STOP = {
    'said', 'say', 'says', 'told', 'also', 'would', 'could', 'new',
    'year', 'years', 'day', 'days', 'week', 'time', 'people', 'mr',
    'ms', 'according', 'including', 'many', 'government', 'country',
    'countries', 'per', 'cent', 'percent', 'one', 'two', 'three',
    'first', 'last', 'report', 'reports', 'reported', 'add', 'added',
    'monday', 'tuesday', 'wednesday', 'thursday', 'friday',
    'saturday', 'sunday', 'january', 'february', 'march', 'april',
    'june', 'july', 'august', 'september', 'october', 'november', 'december',
}

# ── Dimensions config (loaded once) ───────────────────────────────────────────
_DIMENSIONS_PATH = Path(__file__).parent / 'dimensions.json'

def _load_dimensions():
    with open(_DIMENSIONS_PATH, 'r', encoding='utf-8') as f:
        raw = json.load(f)
    return {k: [w.lower() for w in v] for k, v in raw.items() if not k.startswith('_')}

_DIMENSIONS = _load_dimensions()


# ── Helpers ────────────────────────────────────────────────────────────────────

def _normalise(text):
    """Strip punctuation/whitespace, title-case."""
    text = text.strip().strip(string.punctuation).strip()
    text = re.sub(r'\s+', ' ', text)
    return text.title() if text else ''


def _extract_entities(text, max_chars=8000):
    """spaCy NER → set of (normalised_text, label)."""
    if not text:
        return set()
    doc = _nlp(text[:max_chars])
    out = set()
    for ent in doc.ents:
        if ent.label_ not in ENTITY_TYPES:
            continue
        norm = _normalise(ent.text)
        if len(norm) < 2 or norm.lower() in _EXTRA_STOP:
            continue
        if re.fullmatch(r'[\d\s,.\-]+', norm):
            continue
        out.add((norm, ent.label_))
    return out


def _extract_info_units(text, max_chars=8000):
    """
    Extract information units = NER entities + significant noun phrases.
    Returns a set of normalised strings (no type label).
    """
    if not text:
        return set()
    doc = _nlp(text[:max_chars])
    units = set()

    # Named entities
    for ent in doc.ents:
        if ent.label_ not in ENTITY_TYPES:
            continue
        norm = _normalise(ent.text)
        if len(norm) >= 2 and norm.lower() not in _EXTRA_STOP:
            units.add(norm)

    # Noun phrases (2–4 words, no pure stopword phrases)
    for chunk in doc.noun_chunks:
        words = [t for t in chunk if not t.is_stop and not t.is_punct and len(t.text) > 2]
        if len(words) >= 2:
            norm = _normalise(chunk.text)
            if len(norm) >= 5 and norm.lower() not in _EXTRA_STOP:
                units.add(norm)

    return units

# ── Event Title ───────────────────────────────────────────────────────────────

def build_event_title(articles):
    """
    Pick the single most representative headline from the cluster as the event title.

    Strategy: find the headline whose TF-IDF vector is closest to the centroid
    of all headline vectors — i.e. the one that best represents what all
    articles are collectively about. Falls back to the most central-length
    headline if vectorisation fails.

    Returns a string, max 120 chars.
    """
    if not articles:
        return ''

    headlines = [a['headline'] or '' for a in articles if a['headline']]
    if not headlines:
        return ''

    # Single headline — just return it
    if len(headlines) == 1:
        return headlines[0][:120]

    try:
        from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS
        stop = list(set(ENGLISH_STOP_WORDS) | _EXTRA_STOP)
        vec = TfidfVectorizer(stop_words=stop, max_features=1000)
        matrix = vec.fit_transform(headlines).toarray()

        centroid = matrix.mean(axis=0)
        # Cosine similarity to centroid (embeddings not normalised here so compute manually)
        norms = np.linalg.norm(matrix, axis=1)
        cent_norm = np.linalg.norm(centroid)
        if cent_norm == 0:
            raise ValueError("zero centroid")

        sims = matrix @ centroid / (norms * cent_norm + 1e-9)
        best_idx = int(np.argmax(sims))
        title = headlines[best_idx]
    except Exception:
        # Fallback: median-length headline (avoids the shortest clickbait
        # and the longest run-on headlines)
        sorted_hl = sorted(headlines, key=len)
        title = sorted_hl[len(sorted_hl) // 2]

    return title[:120]


def _weak_verbs_set():
    """Kept for backwards compatibility — no longer used by build_event_title."""
    return set()


# ── Event Summary (extractive) ─────────────────────────────────────────────────

def build_event_summary(articles, read_two):
    """
    Build a 3-sentence extractive summary using sumy's LexRank algorithm.

    LexRank models inter-sentence similarity as a graph and ranks sentences
    by centrality — it picks sentences that are most similar to many other
    sentences, which naturally selects the core facts of the story.

    Input: the two highest-coverage articles (from read_two recommendation).
    Falls back to the two longest articles if read_two is unavailable.

    Returns a plain string of 3 sentences joined with spaces.
    """
    # ── Select source articles ─────────────────────────────────────────────
    if read_two and articles:
        target_urls = {read_two['first']['url'], read_two['second']['url']}
        target_articles = [a for a in articles if (a['url'] or '') in target_urls]
    else:
        target_articles = []

    if not target_articles:
        target_articles = sorted(
            articles or [], key=lambda a: len(a['content'] or ''), reverse=True
        )[:2]

    if not target_articles:
        return ''

    # ── Build combined text, strip boilerplate ─────────────────────────────
    _BOILERPLATE = {
        'subscribe', 'newsletter', 'cookie', 'click here', 'read more',
        'follow us', 'advertisement', 'copyright', 'all rights reserved',
        'terms of service', 'privacy policy', 'sign up', 'log in',
    }

    combined_parts = []
    for art in target_articles:
        headline = (art['headline'] or '').strip()
        content  = (art['content']  or '').strip()
        # Join headline + content; headline first so LexRank can use it
        combined_parts.append(f"{headline}. {content}" if headline else content)

    raw_text = ' '.join(combined_parts)

    # Filter boilerplate sentences early
    # Also exclude sentences that are essentially the headline (avoid summary = title)
    all_headlines_lower = {(a['headline'] or '').lower().strip() for a in target_articles}

    sentences = re.split(r'(?<=[.!?])\s+', raw_text)
    clean_sents = []
    for s in sentences:
        s = s.strip()
        if len(s) < 40:
            continue
        if any(bp in s.lower() for bp in _BOILERPLATE):
            continue
        # Skip if this sentence IS the headline
        if s.lower().rstrip('.') in all_headlines_lower or s.lower() in all_headlines_lower:
            continue
        clean_sents.append(s)

    if len(clean_sents) < 3:
        # Too little content — return the first usable sentence(s)
        return ' '.join(clean_sents) or (target_articles[0]['headline'] or '')

    clean_text = ' '.join(clean_sents)

    # ── sumy LexRank ───────────────────────────────────────────────────────
    try:
        from sumy.parsers.plaintext import PlaintextParser
        from sumy.nlp.tokenizers import Tokenizer
        from sumy.summarizers.lex_rank import LexRankSummarizer
        from sumy.nlp.stemmers import Stemmer
        from sumy.utils import get_stop_words

        LANGUAGE   = 'english'
        SENTENCES  = 3

        parser     = PlaintextParser.from_string(clean_text, Tokenizer(LANGUAGE))
        stemmer    = Stemmer(LANGUAGE)
        summarizer = LexRankSummarizer(stemmer)
        summarizer.stop_words = get_stop_words(LANGUAGE)

        result_sentences = summarizer(parser.document, SENTENCES)
        summary_sents = [str(s).strip() for s in result_sentences]

        # Deduplicate: remove sentences that are >80% identical to a prior one
        seen = []
        for s in summary_sents:
            s_lower = s.lower()
            is_dup = any(
                len(set(s_lower.split()) & set(p.lower().split())) /
                max(len(set(s_lower.split())), 1) > 0.8
                for p in seen
            )
            if not is_dup:
                seen.append(s)

        summary = ' '.join(seen).strip()

        if summary:
            return summary

    except Exception as e:
        logger.debug("sumy LexRank failed: %s", e)

    # ── Fallback: first 3 clean sentences ─────────────────────────────────
    return ' '.join(clean_sents[:3])


# ── Feature 1: Information Flow Timeline ──────────────────────────────────────

def build_information_flow(articles):
    """
    Sort articles chronologically and for each article record which
    information units (entities + noun phrases) it introduced that had
    not appeared in any earlier article.

    Returns list of dicts:
      { publisher, country, headline, url, published_at, new_units: [str] }
    """
    # Sort by published_at; articles with no date go last
    sorted_arts = sorted(
        articles,
        key=lambda a: (a['published_at'] or 'zzzz', a['publisher'] or '')
    )

    seen_units = set()
    timeline = []

    for art in sorted_arts:
        full_text = f"{art['headline'] or ''}. {art['content'] or ''}"
        units = _extract_info_units(full_text)

        new = sorted(units - seen_units)
        seen_units.update(units)

        timeline.append({
            'publisher':    art['publisher'] or 'Unknown',
            'country':      art['country'] or '',
            'headline':     art['headline'] or '',
            'url':          art['url'] or '',
            'published_at': art['published_at'] or '',
            'new_units':    new[:15],  # cap display to 15 per article
        })

    return timeline


# ── Feature 2: Coverage Dimensions ────────────────────────────────────────────

def build_coverage_dimensions(articles):
    """
    Score each publisher against each coverage dimension using keyword counts.
    Title mentions are weighted 2×, body mentions 1×.

    Returns dict: { publisher: { dimension: normalised_score (0.0–1.0) } }
    Only dimensions with score > 0 are included per publisher.
    """
    # Group by publisher
    pub_texts = defaultdict(lambda: {'title': [], 'body': []})
    for a in articles:
        pub = a['publisher'] or 'Unknown'
        pub_texts[pub]['title'].append((a['headline'] or '').lower())
        pub_texts[pub]['body'].append((a['content'] or '').lower())

    result = {}
    for pub, texts in pub_texts.items():
        title_text = ' '.join(texts['title'])
        body_text  = ' '.join(texts['body'])
        scores = {}

        for dim, keywords in _DIMENSIONS.items():
            score = 0
            for kw in keywords:
                score += title_text.count(kw) * 2   # title weight
                score += body_text.count(kw)
            if score > 0:
                scores[dim] = score

        if scores:
            # Normalise to 0–1 within this publisher's max score
            max_score = max(scores.values())
            result[pub] = {
                dim: round(s / max_score, 3)
                for dim, s in sorted(scores.items(), key=lambda x: -x[1])
            }
        else:
            result[pub] = {}

    return result

# ── Feature 3 + 4: Coverage Matrix + Completeness ─────────────────────────────

def build_coverage_matrix(articles, min_publisher_coverage=2):
    """
    Build a fact × publisher presence matrix.

    Only includes information units that appear in >= min_publisher_coverage
    publishers (to filter out noise and very minor details).

    Returns dict:
      {
        'units':      [str],               # row labels (facts)
        'publishers': [str],               # column labels
        'matrix':     [[bool]],            # matrix[unit_idx][pub_idx]
      }
    """
    # Extract info units per publisher (merge all their articles)
    pub_units = defaultdict(set)
    for a in articles:
        pub = a['publisher'] or 'Unknown'
        full_text = f"{a['headline'] or ''}. {a['content'] or ''}"
        pub_units[pub].update(_extract_info_units(full_text))

    publishers = sorted(pub_units.keys())

    # Count how many publishers mention each unit
    unit_counts = defaultdict(int)
    for units in pub_units.values():
        for u in units:
            unit_counts[u] += 1

    # Keep only units mentioned by >= min_publisher_coverage publishers
    # and cap at 30 units to keep the UI readable
    relevant = sorted(
        [u for u, c in unit_counts.items() if c >= min_publisher_coverage],
        key=lambda u: -unit_counts[u]
    )[:30]

    if not relevant:
        return {'units': [], 'publishers': publishers, 'matrix': []}

    # Build presence matrix
    matrix = []
    for unit in relevant:
        row = [unit in pub_units[pub] for pub in publishers]
        matrix.append(row)

    return {
        'units':      relevant,
        'publishers': publishers,
        'matrix':     matrix,
    }


def build_completeness(coverage_matrix):
    """
    Given the coverage matrix dict, compute per-publisher completeness.

    completeness = units_covered_by_publisher / total_units_in_matrix

    Returns list of dicts sorted by completeness descending:
      [{ publisher, covered, total, completeness_pct }]
    """
    units      = coverage_matrix.get('units', [])
    publishers = coverage_matrix.get('publishers', [])
    matrix     = coverage_matrix.get('matrix', [])

    total = len(units)
    if total == 0 or not publishers:
        return []

    result = []
    for pub_idx, pub in enumerate(publishers):
        covered = sum(1 for row in matrix if row[pub_idx])
        pct = round(covered / total * 100, 1)
        result.append({
            'publisher':       pub,
            'covered':         covered,
            'total':           total,
            'completeness_pct': pct,
        })

    result.sort(key=lambda x: -x['completeness_pct'])
    return result

# ── Feature 5: Read-Two Recommendation ────────────────────────────────────────

def build_read_two(articles, coverage_matrix):
    """
    Greedy set-cover: find the two articles that together cover the most
    information units from the cluster.

    Returns dict:
      {
        'first':  { publisher, headline, url, covered, total, pct },
        'second': { publisher, headline, url, added, total, combined_pct },
        'combined_pct': float,
      }
    Or None if there are fewer than 2 articles.
    """
    units      = coverage_matrix.get('units', [])
    publishers = coverage_matrix.get('publishers', [])

    if len(articles) < 2 or not units:
        return None

    # Build per-article unit sets (only from the matrix units for consistency)
    # Re-extract per article (not per publisher) for article-level selection
    article_units = []
    for a in articles:
        full_text = f"{a['headline'] or ''}. {a['content'] or ''}"
        extracted = _extract_info_units(full_text)
        # Intersect with the matrix units to keep things consistent
        relevant  = extracted & set(units)
        article_units.append({
            'publisher': a['publisher'] or 'Unknown',
            'headline':  a['headline'] or '',
            'url':       a['url'] or '',
            'units':     relevant,
        })

    total = len(units)
    if total == 0:
        return None

    # ── Pass 1: best single article ───────────────────────────────────────────
    best_first = max(article_units, key=lambda a: len(a['units']))
    covered_after_first = set(best_first['units'])
    first_pct = round(len(covered_after_first) / total * 100, 1)

    # ── Pass 2: best second article (maximise new coverage) ───────────────────
    remaining = [a for a in article_units if a is not best_first]
    if not remaining:
        return None

    best_second = max(
        remaining,
        key=lambda a: len(a['units'] - covered_after_first)
    )
    added_units   = best_second['units'] - covered_after_first
    combined      = covered_after_first | best_second['units']
    combined_pct  = round(len(combined) / total * 100, 1)
    added_pct     = round(len(added_units) / total * 100, 1)

    return {
        'first': {
            'publisher': best_first['publisher'],
            'headline':  best_first['headline'],
            'url':       best_first['url'],
            'covered':   len(covered_after_first),
            'total':     total,
            'pct':       first_pct,
        },
        'second': {
            'publisher': best_second['publisher'],
            'headline':  best_second['headline'],
            'url':       best_second['url'],
            'added':     len(added_units),
            'total':     total,
            'added_pct': added_pct,
        },
        'combined_pct': combined_pct,
    }

# ── Existing helpers (Phase 1) ─────────────────────────────────────────────────

def _build_tfidf_keywords(publisher_texts, top_n=5):
    if len(publisher_texts) < 2:
        return {pub: [] for pub in publisher_texts}

    publishers = list(publisher_texts.keys())
    corpus     = [publisher_texts[p] for p in publishers]

    from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS
    stop_words = set(ENGLISH_STOP_WORDS) | _EXTRA_STOP

    try:
        vec = TfidfVectorizer(
            stop_words=list(stop_words),
            ngram_range=(1, 2),
            min_df=1,
            max_features=5000,
            token_pattern=r'(?u)\b[a-zA-Z][a-zA-Z\-]{2,}\b',
        )
        tfidf_matrix  = vec.fit_transform(corpus)
        feature_names = vec.get_feature_names_out()
    except ValueError:
        return {pub: [] for pub in publishers}

    result = {}
    for i, publisher in enumerate(publishers):
        row    = tfidf_matrix[i].toarray().flatten()
        top_ix = row.argsort()[::-1][:top_n * 3]
        keywords = []
        for ix in top_ix:
            if row[ix] == 0:
                break
            kw = feature_names[ix]
            if kw.lower() in publisher.lower():
                continue
            keywords.append(kw)
            if len(keywords) == top_n:
                break
        result[publisher] = keywords

    return result


def _coverage_overlap(articles):
    vectors = []
    for a in articles:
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

    mat  = np.stack(vectors)
    sim  = mat @ mat.T
    n    = len(vectors)
    mask = np.triu(np.ones((n, n), dtype=bool), k=1)
    return round(float(sim[mask].mean()), 4)

# ── Main orchestrator ──────────────────────────────────────────────────────────

def analyze_cluster(articles):
    """
    Run all analysis for a cluster. Returns a single dict stored as
    coverage_data JSON in the clusters table.
    """
    result = {
        # Phase 1 (existing)
        'common_entities':    [],
        'exclusive_entities': [],
        'entity_consensus':   [],
        'publisher_emphasis': {},
        'coverage_overlap':   None,
        'publisher_count':    0,
        'article_count':      0,
        # Phase 2 (new)
        'event_title':        '',
        'event_summary':      '',
        'information_flow':   [],
        'coverage_dimensions': {},
        'coverage_matrix':    {},
        'completeness':       [],
        'read_two':           None,
    }

    if len(articles) < 2:
        return result

    # ── Group by publisher ─────────────────────────────────────────────────────
    pub_texts    = defaultdict(list)
    pub_entities = defaultdict(set)

    for a in articles:
        pub      = a['publisher'] or 'Unknown'
        content  = a['content'] or ''
        headline = a['headline'] or ''
        full     = f"{headline}. {content}"
        pub_texts[pub].append(full)
        pub_entities[pub].update(_extract_entities(full))

    publishers   = list(pub_texts.keys())
    n_publishers = len(publishers)

    result['publisher_count'] = n_publishers
    result['article_count']   = len(articles)

    # ── Entity consensus (Phase 1) ─────────────────────────────────────────────
    entity_pub_map = defaultdict(set)
    for pub, ents in pub_entities.items():
        for ent in ents:
            entity_pub_map[ent].add(pub)

    consensus = sorted(
        [
            {
                'text':            text,
                'type':            etype,
                'publisher_count': len(pubs),
                'publishers':      sorted(pubs),
            }
            for (text, etype), pubs in entity_pub_map.items()
        ],
        key=lambda x: (-x['publisher_count'], x['text'])
    )
    result['entity_consensus'] = consensus

    from config import Config
    threshold = Config.COMMON_ENTITY_THRESHOLD

    result['common_entities'] = [
        {'text': e['text'], 'type': e['type'], 'publisher_count': e['publisher_count']}
        for e in consensus
        if e['publisher_count'] / n_publishers >= threshold
    ]

    result['exclusive_entities'] = sorted(
        [
            {'text': e['text'], 'type': e['type'], 'publisher': e['publishers'][0]}
            for e in consensus
            if e['publisher_count'] == 1
        ],
        key=lambda x: x['publisher']
    )

    merged_texts = {pub: ' '.join(texts) for pub, texts in pub_texts.items()}
    result['publisher_emphasis'] = _build_tfidf_keywords(
        merged_texts, top_n=Config.TOP_KEYWORDS_PER_PUBLISHER
    )
    result['coverage_overlap'] = _coverage_overlap(articles)

    # ── Phase 2 features ──────────────────────────────────────────────────────
    result['information_flow']    = build_information_flow(articles)
    result['coverage_dimensions'] = build_coverage_dimensions(articles)

    cov_matrix = build_coverage_matrix(articles)
    result['coverage_matrix'] = cov_matrix
    result['completeness']    = build_completeness(cov_matrix)
    result['read_two']        = build_read_two(articles, cov_matrix)

    # Event title + summary (depend on read_two being set first)
    result['event_title']   = build_event_title(articles)
    result['event_summary'] = build_event_summary(articles, result['read_two'])

    return result


# ── Pipeline runner ────────────────────────────────────────────────────────────

def run_coverage_analysis(conn=None):
    """Re-analyse all clusters (clears existing coverage_data first)."""
    if conn is None:
        from app.models import get_db
        conn = get_db()

    from app.models import get_clusters_needing_analysis, save_coverage_data

    pending = get_clusters_needing_analysis(conn)
    if not pending:
        logger.info("No clusters need coverage analysis.")
        return 0

    logger.info("Running coverage analysis for %d clusters...", len(pending))
    analysed = 0

    for row in pending:
        cluster_id = row['id']
        cur = conn.cursor()
        cur.execute(
            '''SELECT id, headline, content, publisher, country,
                      published_at, url, embedding
               FROM articles WHERE cluster_id = %s
               ORDER BY published_at ASC''',
            (cluster_id,)
        )
        articles = cur.fetchall()
        cur.close()

        try:
            data = analyze_cluster(articles)
            save_coverage_data(conn, cluster_id, data)

            # Update cluster summary with the generated event title
            if data.get('event_title'):
                cur2 = conn.cursor()
                cur2.execute(
                    'UPDATE clusters SET summary = %s WHERE id = %s',
                    (data['event_title'], cluster_id)
                )
                conn.commit()
                cur2.close()

            analysed += 1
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

        # Force re-analysis by clearing existing data
        conn = get_db()
        conn.execute('UPDATE clusters SET coverage_data = NULL')
        conn.commit()

        n = run_coverage_analysis(conn)
        print(f"\n  Clusters analysed: {n}\n")

        clusters = get_all_clusters(conn)
        biggest  = max(clusters, key=lambda c: c['article_count'])
        data     = json.loads(biggest['coverage_data'])

        print(f"  Sample — Cluster {biggest['id']} "
              f"({biggest['publisher_count']} publishers / {biggest['article_count']} articles)")

        print("\n  READ-TWO RECOMMENDATION:")
        rt = data.get('read_two')
        if rt:
            print(f"    1. [{rt['first']['publisher']}]  {rt['first']['pct']}% coverage")
            print(f"    2. [{rt['second']['publisher']}]  +{rt['second']['added_pct']}% additional")
            print(f"    Combined: {rt['combined_pct']}%")

        print("\n  COMPLETENESS RANKING:")
        for c in data.get('completeness', [])[:5]:
            bar = '█' * int(c['completeness_pct'] / 10)
            print(f"    {c['publisher'][:25]:<25}  {bar:<10}  {c['completeness_pct']}%")

        print("\n  INFORMATION FLOW (first 4 entries):")
        for entry in data.get('information_flow', [])[:4]:
            ts  = (entry['published_at'] or '')[:16].replace('T', ' ')
            new = ', '.join(entry['new_units'][:4]) or '—'
            print(f"    {ts}  [{entry['publisher'][:15]:<15}]  new: {new}")

        print("\n  COVERAGE DIMENSIONS (biggest cluster, first publisher):")
        dims = data.get('coverage_dimensions', {})
        if dims:
            first_pub = next(iter(dims))
            print(f"    {first_pub}:")
            for dim, score in list(dims[first_pub].items())[:5]:
                bar = '█' * int(score * 10)
                print(f"      {dim:<20}  {bar}")
        print()
