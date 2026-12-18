# Architecture

```text
Next.js browser
      |
      v
FastAPI modular monolith ---- SQLite fallback or PostgreSQL
      |
      +-- Auth/RBAC and consent
      +-- Profiles, scans, products, routines
      +-- Dataset/model research registry
      +-- private local storage
      +-- quality gate and model provider boundary
```

The web server does not train models. Training remains a separate process. Ollama is optional and may only explain already structured results.
