"""
This module handles:
- Initializing the database connection (PostgreSQL via SQLAlchemy)
- Providing helper functions to interact with the database (e.g., get_db)
- Managing Redis connections for JTI blacklisting, rate limiting, and semantic caching
"""
