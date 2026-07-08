# PALLADIUM
## Cross-Source Media Intelligence Platform

---

### What is it?

PALLADIUM is a web application that answers one question:

> **When the same event happens in the world, how do different news publishers choose to cover it?**

It automatically collects articles from international news outlets, identifies which articles are describing the same real-world event, and presents them side by side so you can see the differences in coverage — without telling you who is right or wrong.

---

### The Problem It Solves

Every day, the same events are reported by dozens of publishers across the world. Each publisher makes different choices: which facts to lead with, which people to name, which aspects to emphasise, and which details to leave out entirely. These differences are often invisible because most people only read one or two sources.

PALLADIUM makes those differences visible.

---

### What It Does

**1. Collects articles automatically**
Every six hours, the platform reads RSS feeds from ~15 international publishers — BBC, Al Jazeera, The Guardian, The Hindu, ABC Australia, France 24, DW, Straits Times, and others. It fetches the full text of each article and stores it.

**2. Groups articles about the same event**
Using semantic similarity, articles that describe the same real-world event are automatically grouped into an "event cluster." This is done by comparing the meaning of articles mathematically — no keyword matching, no manual curation.

**3. Analyses how coverage differs**
For each event cluster, the platform runs a coverage analysis comparing all articles. It produces four things:

- **Common Ground** — the people, places, and organisations that every publisher mentioned. These are the undisputed facts of the story.
- **Publisher Focus** — the specific words and phrases each publisher uniquely emphasised, compared to the others covering the same event.
- **Only Mentioned By** — facts, names, or entities that appeared in only one publisher's coverage and nowhere else.
- **Coverage Overlap** — a single score (0–100%) showing how similar the overall coverage was. A high score means publishers told the story similarly. A low score means their versions diverged significantly.

**4. Presents a reporting timeline**
All articles in a cluster are shown in chronological order, each linked to its original source, so you can see how the story developed over time and who reported what first.

---

### What It Does Not Do

PALLADIUM does not determine bias. It does not decide which publisher is more accurate. It does not use any AI to generate opinions or summaries. Everything it produces is derived directly and deterministically from the text of the articles themselves.

---

### Who Is It For?

Anyone who wants to read the news more critically — journalists, researchers, students, or anyone curious about how the media frames world events differently depending on where the reporting comes from.

---

### Current State

The platform is fully functional end-to-end:

- Articles are being collected from 14 active international RSS feeds
- 461 articles are stored, grouped into 52 event clusters
- All 52 clusters have complete coverage analysis
- The dashboard and cluster detail pages are live and working

The next step is automated scheduling (so the pipeline runs every 6 hours without manual intervention) and deployment to a public URL.
