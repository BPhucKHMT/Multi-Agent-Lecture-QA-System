# core — Backend Core Utilities

`backend/app/core/` contains shared configuration and foundational utilities for the backend.

---

## Structure

```txt
core/
├── config.py       # Settings loaded from .env
├── security.py     # Password hashing/JWT helpers
└── cache/          # Redis semantic cache
```

---

## Config

`config.py` loads `.env` and creates the `settings` singleton.

Main config groups:

- app metadata;
- database URL;
- Redis semantic cache;
- OpenAI model/API key;
- JWT;
- CORS.

---

## Security

`security.py` handles auth-related utilities such as:

- hashing/verifying passwords;
- creating/verifying JWTs;
- token expiration.

---

## Cache

See details in [cache/README.md](cache/README.md).
