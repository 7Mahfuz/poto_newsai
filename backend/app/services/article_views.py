"""Who opened which story. A draft somebody opened is "checked": it moves from In review to the Checked tab.

Admins and users never learn that a master admin exists, so a master admin's visits don't count for them at all: a
draft only a master admin opened is still In review for everyone else, and Checked for master admins."""

from sqlalchemy import exists, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import MANAGES, MASTER, CurrentUser
from app.models import ArticleView, GeneratedArticle, User, as_utc, utcnow


def _visible(me: CurrentUser):
    return ArticleView.user_id.not_in(me.hidden_ids)


def is_checked(me: CurrentUser):
    """SQL condition on GeneratedArticle: somebody this person may know of opened it."""
    return exists().where(ArticleView.article_id == GeneratedArticle.id, ArticleView.checked, _visible(me))


def record(db: Session, article_id: int, me: CurrentUser) -> None:
    now = utcnow()
    row = db.get(ArticleView, (article_id, me.id))
    if row:
        row.last_at, row.checked, row.name = now, True, me.name
    else:
        db.add(ArticleView(article_id=article_id, user_id=me.id, name=me.name, first_at=now, last_at=now))
    try:
        db.commit()
    except IntegrityError:  # opened twice at the same moment: already recorded
        db.rollback()


def uncheck(db: Session, article_id: int) -> None:
    """Back to In review for everyone. Who opened it, and when, is kept. The caller commits."""
    db.execute(update(ArticleView).where(ArticleView.article_id == article_id).values(checked=False))


def openers(db: Session, article_ids: list[int], me: CurrentUser) -> dict[int, list[dict]]:
    """article id -> who opened it, latest first."""
    out: dict[int, list[dict]] = {}
    if article_ids:
        rows = db.scalars(select(ArticleView).where(ArticleView.article_id.in_(article_ids), _visible(me)).order_by(ArticleView.last_at.desc()))
        names = _names(db)
        for v in rows:
            out.setdefault(v.article_id, []).append(
                {"name": names.get(v.user_id, v.name), "you": v.user_id == me.id, "first_at": as_utc(v.first_at), "last_at": as_utc(v.last_at),
                 "checked": v.checked})
    return out


def _names(db: Session) -> dict[int, str]:
    return dict(db.execute(select(User.id, User.name)).all())


def report(db: Session, article_id: int, me: CurrentUser) -> dict:
    """Who opened a story and, for admins, who has not yet."""
    opened = openers(db, [article_id], me).get(article_id, [])
    not_opened = None
    if MANAGES[me.role]:
        seen = set(db.scalars(select(ArticleView.user_id).where(ArticleView.article_id == article_id)))
        rows = db.scalars(select(User).where(User.active, User.role.in_(MANAGES[me.role])).order_by(User.name))
        not_opened = [{"name": u.name, "you": u.id == me.id} for u in rows if u.id not in seen]
        if me.role == MASTER and 0 not in seen:
            from app.auth import built_in_user

            not_opened.insert(0, {"name": built_in_user().name, "you": me.built_in})
    return {"opened": opened, "not_opened": not_opened, "checked": any(o["checked"] for o in opened)}
