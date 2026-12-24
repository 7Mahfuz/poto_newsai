"""Copy the collected Maryland MedTech people, organizations, links and photos from a SQLite file into the database of
DATABASE_URL, so profiles already paid for on Apify aren't read again.

    python -m scripts.medtech_copy ../Assets/private/maryland-medtech.db          # says what it would do
    python -m scripts.medtech_copy ../Assets/private/maryland-medtech.db --write  # does it

The API makes the tables when it starts after a deploy. To fill the database before the deploy, add --create-tables: it
makes them (migration 0015's own code) but leaves the database's version number alone, because the version running
online refuses to start on a number it doesn't know. The deploy then finds the tables and carries on.

It only writes to empty Maryland MedTech tables, all in one transaction: nothing already collected is ever replaced.
"""

import argparse
import sys
from pathlib import Path

from sqlalchemy import create_engine, func, inspect, select
from sqlalchemy.orm import Session

from app.models import AppSetting, MedtechLink, MedtechOrg, MedtechPerson, Upload, as_utc
from app.services.medtech import SECTIONS_KEY, STATE_KEY


def _row(obj, drop=("id",)) -> dict:
    out = {c.name: getattr(obj, c.name) for c in obj.__table__.columns if c.name not in drop}
    return {k: as_utc(v) if hasattr(v, "tzinfo") else v for k, v in out.items()}


def copy(src: Session, dst: Session) -> dict:
    if dst.scalar(select(func.count()).select_from(MedtechPerson)) or dst.scalar(select(func.count()).select_from(MedtechOrg)):
        raise SystemExit("The target already has Maryland MedTech data. Nothing was changed.")
    orgs, people = {}, {}
    for o in src.scalars(select(MedtechOrg).order_by(MedtechOrg.id)):
        orgs[o.id] = MedtechOrg(**_row(o))
        dst.add(orgs[o.id])
    dst.flush()
    photos = 0
    for p in src.scalars(select(MedtechPerson).order_by(MedtechPerson.id)):
        up = src.get(Upload, p.photo_id) if p.photo_id else None
        if up is not None:
            dst.add(Upload(**_row(up, drop=())))
            photos += 1
        people[p.id] = MedtechPerson(**{**_row(p), "org_id": orgs[p.org_id].id if p.org_id else None})
        dst.add(people[p.id])
    dst.flush()
    links = 0
    for x in src.scalars(select(MedtechLink).order_by(MedtechLink.id)):
        dst.add(MedtechLink(**{**_row(x), "person_id": people[x.person_id].id if x.person_id else None,
                               "org_id": orgs[x.org_id].id if x.org_id else None}))
        links += 1
    for key in (SECTIONS_KEY, STATE_KEY):
        have = src.get(AppSetting, key)
        if have is not None and dst.get(AppSetting, key) is None:
            dst.add(AppSetting(key=key, value=have.value))
    dst.flush()
    return {"people": len(people), "organizations": len(orgs), "links": links, "photos": photos}


def create_tables(conn) -> None:
    """Migration 0015's tables, on this connection's transaction, without touching alembic_version."""
    from importlib import import_module

    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    with Operations.context(MigrationContext.configure(conn)):
        import_module("app.migrations.versions.0015_maryland_medtech").upgrade()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("file", type=Path)
    ap.add_argument("--write", action="store_true", help="really write (otherwise only a rehearsal, rolled back)")
    ap.add_argument("--create-tables", action="store_true", help="make the tables first when they are missing")
    args = ap.parse_args()
    if not args.file.is_file():
        sys.exit(f"No such file: {args.file}")
    from app.db import engine

    missing = not inspect(engine).has_table("medtech_people")
    if missing and not args.create_tables:
        sys.exit("The target database doesn't have the Maryland MedTech tables yet. Deploy first, or add --create-tables.")
    with Session(create_engine(f"sqlite:///{args.file.resolve().as_posix()}")) as src, Session(engine) as dst:
        print(f"To: {engine.url.host or engine.url.database}")
        if missing:
            create_tables(dst.connection())
            print("Tables created.")
        print(copy(src, dst))
        if args.write:
            dst.commit()
            print("Written.")
        else:
            dst.rollback()
            print("Rehearsal only, nothing written. Add --write to do it.")


if __name__ == "__main__":
    main()
