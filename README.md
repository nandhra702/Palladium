# PALLADIUM

A Cross-Source Media Intelligence Platform that groups international news articles about the same event and compares how different publishers covered it.

## What It Does

PALLADIUM collects articles from ~15 international RSS feeds every 6 hours, groups articles about the same real-world event using semantic similarity, and presents those groups as "event clusters". For each cluster it shows:

- **Common Ground** — entities every publisher mentioned
- **Publisher Focus** — what each outlet uniquely emphasized (TF-IDF)
- **Only Mentioned By** — facts that appeared in only one publisher's coverage
- **Coverage Overlap** — how similar the coverage was across publishers
- **Reporting Timeline** — all articles in chronological order, linked to sources

No AI APIs. No external services. Everything runs locally or on a free Render instance.

## Tech Stack

- **Backend**: Flask, SQLite
- **Collection**: feedparser, trafilatura, BeautifulSoup4
- **Clustering**: sentence-transformers (`all-MiniLM-L6-v2`), scikit-learn
- **Analysis**: spaCy (`en_core_web_sm`), TF-IDF
- **Scheduling**: APScheduler
- **Deployment**: Render (free tier)

## Local Setup

```bash
# 1. Clone and enter the repository
git clone <your-repo-url>
cd palladium

# 2. Create a virtual environment
python3 -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Download the spaCy model
python -m spacy download en_core_web_sm

# 5. Copy and configure environment
cp .env.example .env
# Edit .env — set SECRET_KEY to a random string for local dev

# 6. Run the app
python run.py
```

Open http://localhost:5000 in your browser.

The dashboard will be empty until the pipeline runs. To trigger it manually:

```bash
python -c "
from app import create_app
from app.collector import fetch_all_feeds
from app.embedder import embed_new_articles
from app.clusterer import run_clustering
from app.coverage import run_coverage_analysis

app = create_app()
with app.app_context():
    fetch_all_feeds()
    embed_new_articles()
    run_clustering()
    run_coverage_analysis()
"
```

## Adding or Removing RSS Feeds

Edit `feeds.json`. Each entry is:

```json
{
  "name": "Publisher Name",
  "country": "Country",
  "rss_url": "https://example.com/rss"
}
```

No code changes needed. The pipeline picks up changes on the next run.

## Deployment to Render

1. Push the repository to GitHub
2. Create a new **Web Service** on [render.com](https://render.com)
3. Connect your GitHub repository
4. Render will detect `render.yaml` automatically and configure the service
5. Set `SECRET_KEY` to a strong random value in Render's environment settings
6. Deploy

The app will be live at `https://palladium.onrender.com` (or your chosen name).

## Project Structure

```
palladium/
├── app/
│   ├── __init__.py      # Flask app factory
│   ├── routes.py        # Dashboard + cluster detail routes
│   ├── models.py        # SQLite schema and query helpers
│   ├── collector.py     # RSS feed fetching and content extraction
│   ├── embedder.py      # Sentence-transformer embeddings
│   ├── clusterer.py     # Semantic clustering (AgglomerativeClustering)
│   ├── coverage.py      # Deterministic coverage analysis (spaCy + TF-IDF)
│   └── scheduler.py     # APScheduler pipeline automation
├── templates/
│   ├── base.html        # Site layout
│   ├── dashboard.html   # Cluster grid
│   └── cluster.html     # Coverage analysis + timeline
├── static/
│   └── style.css
├── feeds.json           # RSS feed registry (edit to add/remove sources)
├── config.py            # Configuration from environment variables
├── run.py               # Entry point
├── render.yaml          # Render deployment config
└── requirements.txt
```
