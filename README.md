# Avelo

Avelo is a University of Waterloo Software Engineering capstone project that
helps Bike Share Toronto riders choose a station based on the likelihood that a
bike or dock will still be available when they arrive.

The project focuses on short prediction horizons of 5, 10, and 15 minutes. It
combines live station status, historical patterns, and walking time so the rider
can choose a nearby station with an appropriate reliability trade-off.

## Current status

- A cloud collection pipeline has been deployed and tested with Bike Share
  Toronto's public GBFS feeds, Cloud Run, Cloud Scheduler, and PostgreSQL.
- A FastAPI service returns nearby station recommendations using live data and
  the current forecast table.
- A React Native/Expo mobile prototype displays those recommendations.
- Forecasting experiments compare persistence, a lookup table, random forests,
  and gradient boosting on held-out later days.
- Rider research is in progress and must not be described as representative of
  all Bike Share Toronto users.

See [results/RESULTS.md](results/RESULTS.md) for the latest model evaluation and
[docs/research/user-survey](docs/research/user-survey) for the survey evidence.

## Repository map

| Path | Purpose |
| --- | --- |
| `backend/` | FastAPI recommendation service and forecast-table builder |
| `mobile/` | React Native/Expo rider-facing prototype |
| `prototype/` | Early collection and data-exploration work |
| `scripts/` | Data checks, archive retrieval, export, and model training |
| `results/` | Reproducible model summaries, tables, and figures |
| `docs/` | Meetings, architecture, presentation material, and research evidence |
| `docs/` | Meeting records, architecture, mock-ups, and presentation support |
| `collector/` | PostgreSQL collector, schema, dependencies, and Cloud Run image |
| `docs/presentation/avelo-mp3.html` | Self-contained MP3 presentation |

## Run the demo

### Backend

```sh
python -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
uvicorn backend.app:app --reload
```

Open `http://127.0.0.1:8000/docs` or call
`http://127.0.0.1:8000/recommend`.

### Mobile app

```sh
cd mobile
npm install
npm start
```

The backend uses the public Bike Share Toronto GBFS service, so a live demo
requires network access. Keep screenshots or a recording available as a demo
fallback.

## Reproduce model results

The commands, data split, metrics, limitations, and generated files are
documented in [results/RESULTS.md](results/RESULTS.md).

## Course evidence

- Meetings: [docs/meetings](docs/meetings)
- Peer critiques: [docs/research/peer-critiques](docs/research/peer-critiques)
- Mock-ups and screenshots: [docs/mockups](docs/mockups)
- Presentation support: [docs/presentation](docs/presentation)

## Team

Jennifer, Ellie, Yasmin, and Anika.

