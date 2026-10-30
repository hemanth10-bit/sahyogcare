# Sahyog Care Companion

**Tier: Core** (W1 Find my doctor, W2 My records). All client, people and figures are fictional; all data is public or synthetic.

Not clinically validated. The red-flag rule list is demo-grade and needs medical review before any real use. Free cloud tiers used for the demo are not shown to be India-resident, so the residency mandate is not claimed.

## Run locally

```
cp .env.example .env
docker compose -f infra/docker-compose.yml up -d
```

Currently starts Postgres + pgvector only; services are added as they are built.

## Where things are

`docs/` requirements, architecture, decisions, plan · `services/` workflows · `data/` transforms and generated data · `evals/` golden sets and runs · `infra/` compose and deploy notes · `memo/` executive memo.

Start with `docs/MEMORY.md`.
