# LexoraAI-Backend

AI-based document analyzer SaaS application backend (FastAPI, MongoDB, Supabase Storage).

## Setup
```bash
python -m venv .venv
.venv\Scripts\activate      # Windows  (source .venv/bin/activate on macOS/Linux)
pip install -r requirements.txt
cp .env.example .env
```

## Run
```bash
uvicorn app.main:app --reload
```
Docs at http://127.0.0.1:8000/docs

## Test
```bash
pytest
```
