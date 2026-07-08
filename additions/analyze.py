"""
News Article Analysis Pipeline — Steps 5, 6, 7
================================================
Input  : articles.json  (produced by your fetcher script)
Output : analysis_results.json  — full per-article data
         country_comparison.json — step-7 cross-country summary
         (printed report to stdout)

Requirements:
    pip install spacy scikit-learn bertopic vaderSentiment
    python -m spacy download en_core_web_sm
"""

import json
import re
import sys
from collections import Counter, defaultdict

# ── NLP libs ──────────────────────────────────────────────────────────────────
import spacy
from sklearn.feature_extraction.text import TfidfVectorizer
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer
from bertopic import BERTopic


# ══════════════════════════════════════════════════════════════════════════════
# LOAD DATA
# ══════════════════════════════════════════════════════════════════════════════

INPUT_FILE = "articles.json"

with open(INPUT_FILE, encoding="utf-8") as f:
    articles = json.load(f)

print(f"✅ Loaded {len(articles)} articles from {INPUT_FILE}\n")


# ══════════════════════════════════════════════════════════════════════════════
# STEP 5 — TOKENIZATION & BASIC NLP
# (sentence split · POS tag · lemmatize · stop-word removal)
# ══════════════════════════════════════════════════════════════════════════════

print("=" * 60)
print("STEP 5 — Tokenization & basic NLP")
print("=" * 60)

nlp = spacy.load("en_core_web_sm")


def preprocess(text):
    """Return (doc, clean_tokens, lemmas) for a piece of text."""
    doc = nlp(text[:100_000])           # spaCy hard cap
    clean_tokens = [
        t.text.lower()
        for t in doc
        if not t.is_stop and not t.is_punct and not t.is_space and t.is_alpha
    ]
    lemmas = [
        t.lemma_.lower()
        for t in doc
        if not t.is_stop and not t.is_punct and not t.is_space and t.is_alpha
    ]
    return doc, clean_tokens, lemmas


for art in articles:
    doc, tokens, lemmas = preprocess(art["content"])
    art["_doc"]    = doc          # kept in memory only
    art["tokens"]  = tokens
    art["lemmas"]  = lemmas
    art["n_sents"] = len(list(doc.sents))
    art["n_tokens"]= len(tokens)
    print(f"  [{art['country']}] {art['title'][:60]}…")
    print(f"    → {art['n_sents']} sentences · {art['n_tokens']} clean tokens")

print()


# ══════════════════════════════════════════════════════════════════════════════
# STEP 6 — CORE ANALYSIS TASKS
# ══════════════════════════════════════════════════════════════════════════════

print("=" * 60)
print("STEP 6 — NER · Sentiment · Topic Modeling")
print("=" * 60)

# ── 6a · Named Entity Recognition ─────────────────────────────────────────────
print("\n--- 6a: NER ---")

for art in articles:
    doc = art["_doc"]
    entities = defaultdict(list)
    for ent in doc.ents:
        if ent.label_ in {"PERSON", "ORG", "GPE", "LOC", "EVENT", "NORP"}:
            entities[ent.label_].append(ent.text.strip())
    # deduplicate while preserving order
    art["entities"] = {
        label: list(dict.fromkeys(vals))
        for label, vals in entities.items()
    }
    total = sum(len(v) for v in art["entities"].values())
    print(f"  [{art['country']}] {total} entities found — "
          f"PERSON:{len(art['entities'].get('PERSON',[]))}, "
          f"ORG:{len(art['entities'].get('ORG',[]))}, "
          f"GPE/LOC:{len(art['entities'].get('GPE',[])) + len(art['entities'].get('LOC',[]))}")


# ── 6b · Sentiment (VADER — sentence-level, then averaged) ────────────────────
print("\n--- 6b: Sentiment ---")

vader = SentimentIntensityAnalyzer()


def article_sentiment(text):
    """
    Split into sentences, score each, return mean compound
    and a label: positive / negative / neutral.
    """
    sentences = re.split(r"(?<=[.!?])\s+", text)
    scores = [vader.polarity_scores(s)["compound"] for s in sentences if len(s) > 10]
    if not scores:
        return 0.0, "neutral"
    mean = sum(scores) / len(scores)
    label = "positive" if mean >= 0.05 else ("negative" if mean <= -0.05 else "neutral")
    return round(mean, 4), label


for art in articles:
    score, label = article_sentiment(art["content"])
    art["sentiment_score"] = score
    art["sentiment_label"] = label
    print(f"  [{art['country']}] {label:8s} ({score:+.4f})  {art['title'][:55]}…")


# ── 6c · Topic Modeling (BERTopic) ────────────────────────────────────────────
print("\n--- 6c: Topic Modeling (BERTopic) ---")

corpus = [art["content"] for art in articles]

# min_topic_size=2 so it works even with a small corpus (≤30 articles)
topic_model = BERTopic(
    language="english",
    min_topic_size=2,
    verbose=False,
)

topics, probs = topic_model.fit_transform(corpus)

topic_info = topic_model.get_topic_info()

for art, topic_id, prob in zip(articles, topics, probs):
    art["topic_id"] = int(topic_id)
    art["topic_prob"] = round(float(prob), 4)
    if topic_id != -1:
        top_words = [w for w, _ in topic_model.get_topic(topic_id)[:5]]
        art["topic_keywords"] = top_words
    else:
        art["topic_keywords"] = ["(outlier)"]

print("\nDiscovered topics:")
for _, row in topic_info.iterrows():
    if row["Topic"] != -1:
        print(f"  Topic {row['Topic']:2d} | Count: {row['Count']:2d} | {row['Name']}")

print()


# ══════════════════════════════════════════════════════════════════════════════
# STEP 7 — CROSS-COUNTRY COMPARISON
# ══════════════════════════════════════════════════════════════════════════════

print("=" * 60)
print("STEP 7 — Cross-Country Comparison")
print("=" * 60)

countries_seen = list(dict.fromkeys(a["country"] for a in articles))

# Group articles by country
by_country = defaultdict(list)
for art in articles:
    by_country[art["country"]].append(art)


# ── 7a · Sentiment per country ────────────────────────────────────────────────
print("\n--- 7a: Average sentiment by country ---")
country_sentiment = {}
for country, arts in by_country.items():
    scores = [a["sentiment_score"] for a in arts]
    avg = round(sum(scores) / len(scores), 4)
    label_counts = Counter(a["sentiment_label"] for a in arts)
    country_sentiment[country] = {
        "avg_score": avg,
        "label_counts": dict(label_counts),
        "dominant": label_counts.most_common(1)[0][0],
    }
    print(f"  {country:20s}  avg={avg:+.4f}  dominant={label_counts.most_common(1)[0][0]:8s}  "
          f"pos={label_counts.get('positive',0)} neg={label_counts.get('negative',0)} neu={label_counts.get('neutral',0)}")


# ── 7b · Topic distribution per country ───────────────────────────────────────
print("\n--- 7b: Topic distribution by country ---")
country_topics = {}
for country, arts in by_country.items():
    topic_counts = Counter(
        " + ".join(a["topic_keywords"][:3]) if a["topic_id"] != -1 else "(outlier)"
        for a in arts
    )
    country_topics[country] = dict(topic_counts.most_common(3))
    print(f"\n  {country}:")
    for topic, cnt in country_topics[country].items():
        print(f"    {cnt}x  {topic}")


# ── 7c · Top entities per country (frequency) ─────────────────────────────────
print("\n--- 7c: Most-mentioned entities by country ---")
country_entities = {}
for country, arts in by_country.items():
    person_counter = Counter()
    org_counter    = Counter()
    place_counter  = Counter()
    for art in arts:
        ents = art["entities"]
        person_counter.update(ents.get("PERSON", []))
        org_counter.update(ents.get("ORG",    []))
        place_counter.update(
            ents.get("GPE", []) + ents.get("LOC", [])
        )
    country_entities[country] = {
        "top_persons": dict(person_counter.most_common(5)),
        "top_orgs":    dict(org_counter.most_common(5)),
        "top_places":  dict(place_counter.most_common(5)),
    }
    print(f"\n  {country}:")
    print(f"    Persons : {', '.join(f'{n}({c})' for n,c in person_counter.most_common(3)) or '—'}")
    print(f"    Orgs    : {', '.join(f'{n}({c})' for n,c in org_counter.most_common(3)) or '—'}")
    print(f"    Places  : {', '.join(f'{n}({c})' for n,c in place_counter.most_common(3)) or '—'}")


# ── 7d · TF-IDF distinctive keywords per country ──────────────────────────────
print("\n--- 7d: TF-IDF — distinctive keywords per country ---")

country_docs = {c: " ".join(a["content"] for a in arts) for c, arts in by_country.items()}
country_labels = list(country_docs.keys())
corpus_for_tfidf = [country_docs[c] for c in country_labels]

tfidf = TfidfVectorizer(
    max_features=5000,
    stop_words="english",
    ngram_range=(1, 2),
    min_df=1,
)
tfidf_matrix = tfidf.fit_transform(corpus_for_tfidf)
feature_names = tfidf.get_feature_names_out()

country_keywords = {}
for idx, country in enumerate(country_labels):
    row = tfidf_matrix[idx].toarray()[0]
    top_indices = row.argsort()[::-1][:10]
    keywords = [feature_names[i] for i in top_indices if row[i] > 0]
    country_keywords[country] = keywords
    print(f"\n  {country}: {', '.join(keywords[:8])}")


# ── 7e · Framing differences — coverage overlap ───────────────────────────────
print("\n--- 7e: Shared vs unique topics across countries ---")

all_topic_sets = {
    c: set(
        " + ".join(a["topic_keywords"][:3]) if a["topic_id"] != -1 else "(outlier)"
        for a in arts
    )
    for c, arts in by_country.items()
}
all_topics_union = set().union(*all_topic_sets.values())
shared = set.intersection(*all_topic_sets.values()) if len(all_topic_sets) > 1 else set()
print(f"  Total distinct topic clusters  : {len(all_topics_union)}")
print(f"  Shared by ALL countries        : {len(shared)}")
if shared:
    for t in shared:
        print(f"    • {t}")
print(f"  Country-unique coverage:")
for country, topics in all_topic_sets.items():
    unique = topics - set().union(*(v for c, v in all_topic_sets.items() if c != country))
    if unique:
        for t in unique:
            print(f"    [{country}] {t}")


# ══════════════════════════════════════════════════════════════════════════════
# SAVE OUTPUTS
# ══════════════════════════════════════════════════════════════════════════════

# Per-article results (strip the spaCy doc object — not serialisable)
articles_out = []
for art in articles:
    row = {k: v for k, v in art.items() if k != "_doc"}
    articles_out.append(row)

with open("analysis_results.json", "w", encoding="utf-8") as f:
    json.dump(articles_out, f, indent=2, ensure_ascii=False)

# Country comparison summary
comparison = {
    "sentiment_by_country": country_sentiment,
    "topics_by_country":    country_topics,
    "entities_by_country":  country_entities,
    "keywords_by_country":  country_keywords,
}

with open("country_comparison.json", "w", encoding="utf-8") as f:
    json.dump(comparison, f, indent=2, ensure_ascii=False)

print("\n")
print("=" * 60)
print("✅ Done.")
print("   analysis_results.json   — per-article details (NER, sentiment, topic)")
print("   country_comparison.json — step-7 cross-country summary")
print("=" * 60)