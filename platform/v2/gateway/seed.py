"""
Seed default admin user on first startup if auth.users is empty.
Called from gateway lifespan.
"""
import logging, os
from werkzeug.security import generate_password_hash

log = logging.getLogger("seed")


async def seed_admin_if_needed(pool):
    count = await pool.fetchval("SELECT COUNT(*) FROM auth.users")
    if count > 0:
        return
    username = os.getenv("SUNALYZER_ADMIN_USER",     "admin")
    email    = os.getenv("SUNALYZER_ADMIN_EMAIL",    "admin@lambdacast.local")
    password = os.getenv("SUNALYZER_ADMIN_PASSWORD", "changeme123")
    uid = await pool.fetchval("""
        INSERT INTO auth.users (username, email, password_hash, role)
        VALUES ($1, $2, $3, 'ADMIN') RETURNING id
    """, username, email,
        generate_password_hash(password, method="pbkdf2:sha256:260000"))
    log.info(f"Seeded admin user '{username}' (id={uid})")
