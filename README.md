# MauroBet — Sports Analytics & Value-Betting Engine

A modular **Python** sports analytics desktop/web application built with **Flet**, featuring a statistical **Poisson** match modeling engine, value-bet evaluation, bankroll management, pluggable data providers (ESPN & Mock), SQLite persistence, and unit tests.

## Architecture
- **`maurobet/engine/`** — Statistical modeling & decision engines:
  - `poisson.py` — Poisson goal-distribution & outcome probability modeling
  - `value_bet.py` — Expected value (EV) and implied-odds edge calculation
  - `bankroll.py` — Bankroll sizing and risk management
  - `advisor.py` — Aggregated match recommendations
- **`maurobet/data/`** — Data provider abstraction (`provider.py`, `espn_provider.py`, `mock_provider.py`)
- **`maurobet/storage/`** — Local SQLite persistence (`db.py`)
- **`maurobet/ui/`** — Cross-platform **Flet** interface (`app.py`, `match_detail.py`, `coupon_slip.py`, `theme.py`)
- **`tests/`** — Unit tests for the analytics engine and storage layer (`pytest`)

## Quick Start
```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

### Run Tests
```bash
pytest
```
