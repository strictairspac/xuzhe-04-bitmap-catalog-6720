import os

from sqlalchemy import URL, make_url


PROJECT = os.environ["COMPOSE_PROJECT_NAME"]
JWT_SECRET = os.environ["JWT_SECRET"]
REDIS_URL = os.environ["REDIS_URL"]
SEED_DEMO = os.getenv("SEED_DEMO", "true").lower() == "true"
DEMO_PASSWORD = os.environ["DEMO_PASSWORD"]
if len(JWT_SECRET) < 32:
    raise RuntimeError("JWT_SECRET must contain at least 32 characters")

# 显式 DATABASE_URL 优先（本地直连便于测试）；缺省按容器内 db:3306 组装。
if os.environ.get("DATABASE_URL"):
    DATABASE = make_url(os.environ["DATABASE_URL"])
else:
    DATABASE = URL.create(
        os.environ["DB_DRIVER"],
        username=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        host="db",
        database=os.environ["DB_NAME"],
    )
