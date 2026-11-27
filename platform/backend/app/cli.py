"""Command line: initialise the database and load data, run the pipeline, create a user.

    python -m app.cli init
    python -m app.cli run
    python -m app.cli create-user <username> <admin|analyst>
"""
import argparse
import getpass
import sys

from sqlalchemy import select

from .config import get_settings
from .db import Base, SessionLocal, add_missing_columns, init_engine
from .main import seed_admin
from .models import User
from .pipeline import run_pipeline
from .schemas import UserCreate
from .security import hash_password


def main() -> int:
    ap = argparse.ArgumentParser(prog="python -m app.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="create tables, seed the admin account, load the data")
    sub.add_parser("run", help="run the pipeline (AI engine) and replace the stored data")
    cu = sub.add_parser("create-user", help="create an account (password asked interactively)")
    cu.add_argument("username")
    cu.add_argument("role", choices=["admin", "analyst"])
    a = ap.parse_args()

    s = get_settings()
    engine = init_engine(s.database_url)
    Base.metadata.create_all(engine)
    add_missing_columns(engine)
    if a.cmd == "init":
        seed_admin(s)
    if a.cmd in ("init", "run"):
        rid = run_pipeline("cli")
        from .models import PipelineRun
        with SessionLocal() as db:
            run = db.get(PipelineRun, rid)
            print(f"run {rid}: {run.status} | transactions {run.n_transactions} | merchant-days {run.n_merchant_days} | "
                  f"anomalous days {run.n_anomaly_days} | episodes {run.n_episodes} | {run.message}")
            return 0 if run.status == "success" else 1
    if a.cmd == "create-user":
        body = UserCreate(username=a.username, password=getpass.getpass("Password (10+ characters): "), role=a.role)
        with SessionLocal() as db:
            if db.scalar(select(User).where(User.username == body.username)):
                print("username already exists")
                return 1
            db.add(User(username=body.username, hashed_password=hash_password(body.password), role=body.role))
            db.commit()
        print(f"user {body.username} ({body.role}) created")
    return 0


if __name__ == "__main__":
    sys.exit(main())
