# PALLADIUM — Project Overview

## What Is This?

PALLADIUM is a cross-country news framing analysis tool. The core idea is to answer a research question: **when the same global event is reported by news outlets from different countries, how do they frame it differently?**

The system collects English-language news articles about the same event from multiple national sources, groups ("clusters") them by topic, then uses a large language model to compare tone, emphasized facts, omitted details, and ideological slant across countries.

The final output surfaces on an interactive 3D globe in the browser, where users can click a country to browse its news or see side-by-side framing analysis of the same story told by different nations.

---

## Tech Stack

| Layer | Technology |
|---|---|
| Backend web server | Django 5.2 (Python) |
| Database / BaaS | Supabase (PostgreSQL on AWS ap-southeast-1) |
| Web scraping | Selenium + ChromeDriver / `webdriver-manager` |
| Article extraction | `trafilatura`, BeautifulSoup4 |
| News API | GNews API |
| Semantic embeddings | `sentence-transformers` (`all-MiniLM-L6-v2`) |
| Clustering | scikit-learn `AgglomerativeClustering` |
| LLM analysis | Groq cloud API (`llama-3.3-70b-versatile`) |
| NLP (intermediate) | spaCy, VADER sentiment, BERTopic |
| 3D frontend | Three.js (WebGL globe) |
| Frontend data | Supabase JS SDK (direct client-side queries) |
| Styling | Custom CSS (dark/space theme) |

---

## Repository Structure

```
PALLADIUM/
├── backend/                        # Django project (the main web application)
│   ├── backend/                    # Django settings, URL config, WSGI
│   ├── news/                       # Django app — core news functionality
│   │   ├── Webscrapers/            # Early scraper prototypes
│   │   ├── Functionality/          # Production scrapers (per country)
│   │   ├── static/news/            # Three.js globe JS, CSS, textures, fonts
│   │   └── Source_code/            # Legacy asset copies
│   └── templates/frontend/         # Django HTML templates (main.html, whodis.html)
│
├── additions/                      # Intermediate NLP analysis experiments
│   ├── clustering_trial.py         # First clustering attempt with GNews + translation
│   ├── api_trial.py                # GNews + trafilatura full-content extraction
│   ├── after_collection.py         # TF-IDF + cosine similarity clustering
│   ├── analyze.py                  # spaCy + VADER + BERTopic pipeline
│   ├── articles.json               # Collected article data (sample output)
│   ├── analysis_results.json       # Full per-article NLP analysis output
│   └── country_comparison.json     # Cross-country summary output
│
├── April_addition/                 # Intermediate pipeline connecting to Supabase world_news table
│   ├── fetcher.py                  # GNews API + SentenceTransformers embeddings → Supabase
│   ├── analyzer.py                 # Groq LLaMA framing analysis → Supabase
│   └── requirements.txt
│
└── cross_country_framing/          # Final, most complete module (standalone)
    ├── README.md                   # Detailed setup and usage documentation
    ├── backend/
    │   ├── fetcher.py              # Multi-country GNews fetcher → Supabase
    │   ├── cluster.py              # Semantic clustering → cluster_id assignment
    │   ├── analyzer.py             # Groq LLM framing analysis → analysis JSON
    │   └── evaluate.py             # Evaluation metrics for research paper
    └── frontend/
        ├── index.html              # Standalone HTML (no Django needed)
        ├── globe_framing.js        # Enhanced Three.js globe with framing panels
        └── style.css
```

---

## What Has Been Implemented

### Phase 1 — Early Scrapers (`backend/news/`)

The project started with Selenium-based web scrapers targeting specific news outlets for each country. Each scraper navigates to a news listing page, extracts the top 10 headlines and links, visits each article page, and stores the content in Supabase.

**Country scrapers implemented:**
- `Webscrapers/India.py` — basic NDTV scraper (prototype, just prints titles/links)
- `Webscrapers/USA.py` — basic USA Today scraper (prototype)
- `Webscrapers/Europe.py` — placeholder file, never implemented
- `Functionality/Final_with_tags_USA.py` — USA Today → `USA_news` Supabase table
- `Functionality/Final_with_tags_INDIA.py` — NDTV → `India_news` table
- `Functionality/Final_with_tags_CHINA.py` — CNN China section → `China_news` table
- `Functionality/Final_with_tags_RUSSIA.py` — TASS → `Russia_news` table
- `Functionality/Final_with_tags_AUSTRALIA.py` — ABC Australia → `Australia_news` table

**Tagging (`Functionality/tagging.py`):** An `ArticleTagger` class that classifies article content into 12 topic categories (Political, Sports, Health, Business/Economy, Crime, etc.) using keyword matching with a configurable threshold. All production scrapers use this to tag each article before inserting into the database.

**Config-driven refactor (`Functionality/Combined_webscraper.py`):** A unified scraper that accepts a `SITES` config list, eliminating the per-country duplication. Only CNN China and NDTV India were wired in as examples.

### Phase 2 — The Interactive Globe Frontend (`backend/news/static/news/globe.js`)

A Three.js 3D globe rendered in WebGL with:
- Textured Earth sphere with Phong shading
- Starfield background (5000 points)
- Clickable red markers on 5 countries (USA, India, China, Russia, Australia)
- Smooth drag-to-rotate with mouse, scroll-to-zoom, and hover highlighting
- On marker click: the globe zooms in, shifts left, and a slide-in side panel opens
- The panel queries the appropriate Supabase table for that country's latest 10 articles
- Each article card shows headline, topic tags, and a link to the original source
- Clicking an article opens a centered modal with the full content

The Django backend (`views.py`, `urls.py`) serves this as a single-page app at the root URL `/`.

### Phase 3 — NLP Analysis Experiments (`additions/`)

A standalone pipeline that explored the core research question before it was productionized. This is where the framing analysis concept was prototyped.

- **`clustering_trial.py`** — Fetches top headlines from GNews for 5 countries (UA, US, GB, CA, AU), detects non-English articles with `langdetect`, translates them to English with `deep_translator` (Google Translate), and saves everything to `articles.json`.
- **`api_trial.py`** — A more refined GNews fetcher that uses `trafilatura` to extract the full article text (not just the description snippet) from each URL.
- **`after_collection.py`** — Takes `articles.json`, builds TF-IDF vectors, computes a cosine similarity matrix, and runs `AgglomerativeClustering` to group articles about the same event. The first attempt at the clustering logic.
- **`analyze.py`** — The most complete intermediate pipeline. For a batch of collected articles, it runs:
  - **Step 5:** spaCy tokenization, POS tagging, lemmatization, stopword removal
  - **Step 6a:** Named Entity Recognition (PERSON, ORG, GPE, LOC, EVENT, NORP)
  - **Step 6b:** VADER sentence-level sentiment analysis (averaged to article level)
  - **Step 6c:** BERTopic topic modeling on the full corpus
  - **Step 7:** Cross-country comparison — groups articles by country and computes per-country entity frequency, sentiment averages, and top TF-IDF keywords

Sample output JSON files (`analysis_results.json`, `country_comparison.json`) are included, showing results from real articles about Ukraine, Russia, Israel, Australia, UK, and USA.

### Phase 4 — Supabase Integration (`April_addition/`)

An intermediate version that connected the analysis pipeline directly to Supabase, using a unified `world_news` table instead of per-country tables.

- **`fetcher.py`** — Fetches articles from GNews using a set of query terms, extracts full content with trafilatura, generates `sentence-transformers` embeddings per article, and stores everything (including embedding vectors) in Supabase.
- **`analyzer.py`** — Loads all embedded articles from `world_news`, clusters them using greedy cosine similarity (threshold 0.60), filters to clusters with 2+ sources, and sends each cluster to Groq (`llama-3.3-70b-versatile`) for framing comparison. Results (tone score, loaded language, emphasized/omitted facts, narrative, cross-outlet comparison) are written back to the same table. The cluster analysis output is also printed as a formatted human-readable report.

### Phase 5 — Final Cross-Country Framing Module (`cross_country_framing/`)

The most complete and well-documented version of the system, designed to run as a standalone research pipeline independently of the Django app.

**Three-step pipeline run sequentially:**

**1. `fetcher.py` — Data Collection**
- Queries GNews API with 10 predefined "evergreen" search terms across three thematic buckets: `conflict_and_war`, `diplomacy_and_geopolitics`, `economy_and_trade`
- Queries 6 country endpoints simultaneously: US, UK, India, Australia, Canada, Singapore
- Extracts full article content using `trafilatura` with BeautifulSoup4 as fallback
- Deduplicates by URL and stores to a dedicated `framing_analysis_news` Supabase table (with columns for `cluster_id`, `embedding`, and `analysis`)

**2. `cluster.py` — Semantic Clustering**
- Fetches all articles without a `cluster_id` from Supabase
- Generates dense vector embeddings using `sentence-transformers` (`all-MiniLM-L6-v2`) on headline + first 500 chars of content
- Computes a pairwise cosine distance matrix
- Runs `AgglomerativeClustering` with `distance_threshold=0.40` (no fixed number of clusters required)
- Assigns a globally unique `cluster_id` (timestamp-based) to clusters that span at least 2 countries and contain at least 3 articles
- Saves embeddings and cluster IDs back to Supabase

**3. `analyzer.py` — LLM Framing Analysis**
- Fetches all clustered articles that have no analysis yet, grouped by `cluster_id`
- For each cluster, constructs a structured prompt with all articles (country, source, URL, headline, content preview) and sends to Groq LLaMA-3.3-70b
- The model extracts per article: `tone_score` (-1.0 to +1.0), `loaded_language`, `emphasized` facts, `omitted` facts, and `perspective`
- Also generates a single `cross_country_summary` paragraph and `event_summary`
- Results are stored as a JSON object in the `analysis` column of each article row

**4. `evaluate.py` — Research Metrics**
- Computes three quantitative metrics for a research paper:
  1. **Silhouette Score** on the cosine embedding space — validates clustering quality
  2. **Pearson Correlation** between LLM tone scores and VADER sentiment scores — validates framing detection against a lexical baseline
  3. **Explainability Score** — percentage of analyzed articles where the LLM provided fully grounded analysis (has loaded language, omitted facts, and perspective)

**Frontend (`cross_country_framing/frontend/`)**
- A standalone HTML/JS bundle that requires no Django server
- Enhanced Three.js globe (similar to the main frontend but reading from `framing_analysis_news`)
- Clicking a country shows its articles; each article card exposes the full framing analysis (tone, loaded language, perspective, cross-country summary)
- Can be served with `python3 -m http.server` locally

---

## Key Design Decisions & Things to Note

- **Two Supabase schemas exist in parallel.** The original Django app uses per-country tables (`USA_news`, `India_news`, etc.). The framing analysis module uses a single `framing_analysis_news` table with richer columns.
- **Django models are unused.** `news/models.py` is present but empty (just commented stubs). All data access goes directly through the Supabase Python/JS SDKs.
- **Europe scraper was never implemented.** `Webscrapers/Europe.py` is an empty file.
- **The `whodis/` route** in the Django app renders a placeholder template and has no actual content.
- **No Django database migrations exist.** The schema lives entirely in Supabase and was created manually via SQL.
- **The main Django app's startup scraping is disabled.** `news/apps.py` has commented-out code that would have triggered scraping on server start.
- The project appears to have been built incrementally as a research prototype, with each `additions/`, `April_addition/`, and `cross_country_framing/` folder representing a new iteration rather than replacing the previous one.
