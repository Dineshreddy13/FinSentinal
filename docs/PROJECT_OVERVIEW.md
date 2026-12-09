# Project Overview

## Purpose
**FinSentinel** is an academic multi-agent financial research and portfolio risk analysis platform designed initially for **NIFTY 50** equities.

## Core Principles
- **Separation of concerns**: Qualitative research and synthesis are separated from deterministic numerical risk calculations.
- **Data integrity**: Financial figures are never fabricated, and provider failures must surface explicitly rather than falling back to mock data.
- **Academic & open tooling**: Built exclusively on open-source software and free/educational-use data sources without paid API dependencies.
- **Incremental delivery**: Milestone 0 establishes the foundational repository, database, backend, frontend, and documentation before adding data ingestion or analytical capabilities in subsequent milestones.

## Initial Market Scope
- **Universe**: NIFTY 50 constituent equities (NSE).
- **Temporal standard**: All persisted timestamps are stored in UTC alongside preserved source timestamps.
