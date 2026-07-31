# Project Handover: Global News Sentiment Intelligence System
**Owner:** Haren Pylla
**Purpose:** Resume/portfolio project demonstrating production-grade GenAI (RAG) + NLP sentiment analysis skills for data science/AI internship applications
**Target timeline:** 3–4 weeks, part-time build

---

## 1. Project Summary

Build a system that tracks and explains how global sentiment/tone on major world events, countries, and topics shifts over time — grounded in real news coverage, not vibes. A user can ask things like *"How has global sentiment toward [country/topic] shifted over the past 6 months, and why?"* and get back a data-backed trend plus a grounded, cited narrative answer pulled from real articles.

This combines two skill categories recruiters want to see together:
1. **Classic NLP/ML** — sentiment/tone scoring at scale (ties to your scikit-learn/TensorFlow background)
2. **GenAI/RAG** — grounded, cited natural-language answers over that data (the net-new skill from our last conversation)

**Why this beats a toy sentiment project:** almost every intro DS portfolio has a "Twitter sentiment analyzer." What makes this resume-worthy is (a) the scale of source data, (b) combining time-series sentiment trends with retrieval-grounded explanation, and (c) it's genuinely useful — geopolitical/market sentiment tracking is a real analyst function at hedge funds, consultancies, and news orgs.

---

## 2. Key Design Decision: Use GDELT as Your Primary Data Source

**GDELT (Global Database of Events, Language, and Tone)** is a free, public, continuously-updated dataset that already scores tone/sentiment on hundreds of thousands of news articles daily, across every country, in near real time. This is the single biggest unlock for this project:

- It removes almost all of your data-acquisition risk (no fragile scraping, no ToS issues)
- It's already at genuine "large scale" — hundreds of millions of events, updated every 15 minutes
- It gives you structured fields for free: country, date, tone score, actors involved, source URL
- You still do real work: pulling it into a queryable form, building your own aggregation/trend layer, and building the RAG layer on top of the source articles it references

This turns your resume scale claim from "I scraped some articles" into "I built a system on top of a live, global-scale news intelligence feed" — a much stronger claim, verified against a real public dataset (mention GDELT by name; it's respected in DS/journalism/policy circles and interviewers may recognize it).

---

## 3. Resume Outcome

Target bullet points once complete:

> **Global News Sentiment Intelligence System** | Python, GDELT, OpenAI API, Pinecone, FastAPI
> - Built a pipeline ingesting 100,000+ globally-tagged news events from the GDELT dataset, computing country/topic-level sentiment trends over time
> - Built a retrieval-augmented generation layer over the underlying source articles, letting users query sentiment shifts in natural language and get grounded, cited explanations rather than raw scores
> - Designed a chunking/retrieval/re-ranking strategy evaluated against a labeled test set, improving answer relevance by X% over naive retrieval
> - Deployed as a FastAPI service with an interactive dashboard showing sentiment trend lines alongside grounded narrative answers

Fill in X% once you've actually measured it in Phase 4 — don't estimate a number you haven't run.

---

## 4. Architecture

```
   GDELT GKG feed  ──►  Ingestion Pipeline  ──►  Sentiment/Tone
   (events, tone,        (pull, filter,          Aggregation Layer
    source URLs)          normalize)             (by country/topic/date)
                               │                         │
                               ▼                         ▼
                    Source Article Fetch          Trend DB (Postgres/
                    (fetch full text from              SQLite)
                     source URLs where available)        │
                               │                          │
                               ▼                          │
                    Chunk + Embed (OpenAI                 │
                    text-embedding-3-small)                │
                               │                          │
                               ▼                          │
                    Vector DB (Pinecone/pgvector)          │
                               │                          │
        User Query ──► Embed query ──► Retrieve ──► Re-rank
                               │                          │
                               ▼                          │
                    LLM Generation (grounded            Trend chart
                    narrative + citations)               data merge
                               │                          │
                               └──────────┬───────────────┘
                                           ▼
                              FastAPI backend + dashboard UI
                              (trend chart + cited narrative
                               answer side by side)
```

---

## 5. Tech Stack

| Layer | Choice | Why |
|---|---|---|
| Primary data source | GDELT GKG (BigQuery public dataset or raw file downloads) | Free, massive scale, already tone-scored |
| Article text fetch | `requests`/`newspaper3k` on source URLs GDELT provides | Needed for RAG grounding beyond raw tone scores |
| Storage | Postgres (trend data) + Azure Blob (raw article text) | You already know Azure; Postgres pairs well with pgvector |
| Embeddings | OpenAI `text-embedding-3-small` | Cheap, good quality, you already use OpenAI API |
| Vector DB | Pinecone (fastest to start) or pgvector (if reusing Postgres) | Either is fine; pgvector shows more DB depth |
| Sentiment/tone modeling | Use GDELT's tone score as ground truth; optionally train your own classifier (scikit-learn/TensorFlow) and compare against it | This is where your existing ML skills get to shine, not just API calls |
| LLM | GPT-4o-mini for generation | Cost-effective at scale |
| Backend | FastAPI | Lightweight, resume-relevant |
| Frontend | Streamlit (fast) or React + charting lib (Recharts/Plotly) | Streamlit if moving fast; React if you want frontend skills counted too |
| Deployment | Azure App Service or Render | Ties to your existing Azure path |
| Eval | Labeled Q&A test set + retrieval/faithfulness metrics | Makes the project defensible in interviews |

---

## 6. Data Plan

**Primary source:** GDELT GKG files (available via Google BigQuery public dataset `gdelt-bq.gdeltv2.gkg`, or raw CSV downloads from gdeltproject.org).

**Scope to start (keep it bounded, not literally "all of GDELT"):**
- Pick 3–5 countries or 3–5 topics (e.g., "AI regulation," "climate policy," "a specific conflict") to keep scope sane
- Pull 3–6 months of daily data for those topics/countries
- **Target scale:** 100,000+ tagged events, with full article text fetched and chunked for a meaningful subset (e.g., top 10,000 most-referenced articles) for the RAG layer

**Chunking strategy:**
- Articles → chunk by paragraph (~300–500 tokens, ~50 token overlap)
- Tag every chunk with metadata: `country`, `topic`, `date`, `tone_score`, `source_url` — this is what lets you answer "why did sentiment shift" with actual grounded evidence instead of a vague summary

---

## 7. Build Plan (Phased)

### Phase 1 — Data pipeline (Week 1)
- [ ] Set up GDELT access (BigQuery free tier or raw file downloads)
- [ ] Pick your bounded scope (3–5 countries or topics, 3–6 month window)
- [ ] Pull and filter GDELT GKG records into a clean schema: `{date, country, topic_tags, tone_score, source_url}`
- [ ] Fetch full article text for a representative subset via source URLs
- [ ] **Milestone:** 100K+ tagged events + 10K+ full-text articles cleaned and stored

### Phase 2 — Sentiment aggregation layer (Week 1–2)
- [ ] Build daily/weekly aggregated tone trend tables per country/topic
- [ ] Optionally: train your own sentiment classifier (scikit-learn/TensorFlow) on a labeled subset and compare against GDELT's built-in tone score — this is a great "I validated the ground truth, not just trusted it" talking point
- [ ] **Milestone:** working trend charts (tone over time, per country/topic)

### Phase 3 — RAG layer (Week 2–3)
- [ ] Embed article chunks, upload to vector DB with metadata
- [ ] Build retrieval + re-ranking (top-20 → top-5)
- [ ] Build grounded generation prompt: given a trend shift + retrieved chunks, explain *why* sentiment moved, with citations, and an explicit "insufficient evidence" fallback
- [ ] **Milestone:** end-to-end query → trend chart + grounded narrative answer

### Phase 4 — Evaluation (Week 3)
- [ ] Write 100 labeled test questions ("why did sentiment on X shift in [month]?") with known correct sources
- [ ] Measure retrieval precision@5, answer faithfulness (citations actually support the claim), latency
- [ ] Compare naive top-k vs. re-ranked retrieval — this is your resume "X%" number
- [ ] **Milestone:** real, defensible eval numbers

### Phase 5 — Deployment + polish (Week 4)
- [ ] Deploy FastAPI backend (Azure App Service / Render)
- [ ] Build dashboard: trend chart + query box + cited narrative answer side by side
- [ ] Write README with architecture diagram, eval results, and setup instructions
- [ ] Record a 2-minute demo video/GIF for your portfolio
- [ ] **Milestone:** shareable public link + polished GitHub repo

---

## 8. Evaluation Metrics

- **Retrieval precision@5 / recall@5** — of top 5 retrieved chunks, how many are actually relevant
- **Faithfulness** — do the generated answer's claims actually appear in cited chunks (manual spot-check on your 100-question set)
- **Sentiment model validation** (if you train your own) — accuracy/F1 against GDELT's tone score or a hand-labeled sample
- **Latency** at your data scale
- **Naive vs. re-ranked comparison** — your best "I improved X" resume line

---

## 9. Repo Structure

```
world-sentiment-rag/
├── README.md
├── ingestion/
│   ├── gdelt_pull.py
│   ├── article_fetch.py
│   └── schema.py
├── sentiment/
│   ├── aggregate_trends.py
│   └── train_classifier.py      # optional, your own model vs. GDELT tone
├── embeddings/
│   └── embed_and_upload.py
├── retrieval/
│   ├── retrieve.py
│   └── rerank.py
├── generation/
│   ├── prompts.py
│   └── generate.py
├── api/
│   └── main.py                  # FastAPI app
├── eval/
│   ├── test_questions.json
│   └── run_eval.py
└── dashboard/
    └── app.py                   # Streamlit or React
```

---

## 10. Stretch Goals (only if time allows)
- Add a "compare two countries/topics side by side" view
- Add anomaly detection to auto-flag sudden sentiment swings worth investigating
- Multi-hop queries ("compare sentiment shift on Topic A vs Topic B over the same period")

---

## 11. Interview Talking Points to Prepare
Be ready to explain, in plain language:
1. Why GDELT specifically, and how it gives you scale without scraping risk
2. How you validated GDELT's tone score (did you train your own classifier to check it, or trust it as-is — and why)
3. Why you chunked/tagged the way you did, and what metadata filtering buys you
4. What re-ranking improved, by how much (your Phase 4 numbers)
5. How "grounded" prevents the system from just making up a plausible-sounding explanation for a sentiment shift
6. What you'd change to scale from 3–5 topics to full global coverage
