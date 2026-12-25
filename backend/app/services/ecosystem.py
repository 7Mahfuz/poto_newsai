"""Ecosystem Map: the region's companies, founders, investors, universities, agencies and programs, and how they connect.

What it reads:
- Potomac24's published stories (its WordPress site) and approved NewsAI drafts: the AI lists the entities in each
  and the relationships the story STATES (graph_extract prompt). One AI call per story, each story read once.
- Scoop Radar records (SEC Form D, SBIR/STTR awards), Live funding / pitch / event cards and editorial workspaces:
  structured already, so they are added without AI.

Names are matched on a key (lower case, no punctuation, no "Inc."/"LLC"; people by first and last name), plus any
other names the AI or an editor gave (aliases), so "Maryland Technology Development Corporation" and "TEDCO" stay one.

"Ask the ecosystem" answers a question only from records it finds (stories on potomac24.com, filings, awards,
listings, the map itself) and cites each fact with its record id.
"""

from __future__ import annotations

import logging
import re
import threading
from collections import Counter
from datetime import date, datetime, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models import (
    AppSetting,
    Entity,
    EntityAlias,
    EntityLink,
    EntityMention,
    GeneratedArticle,
    GraphSource,
    Opportunity,
    Signal,
    Workspace,
)
from app.services.llm.router import LLMError, get_router
from app.services.prompts_store import get_active

log = logging.getLogger(__name__)

KINDS = ("company", "person", "investor", "university", "government", "program", "organization", "event")
RELATIONS = ("funded", "founded", "leads", "works_at", "partners", "runs", "spoke_at", "awarded", "acquired", "related")
BUILD_KEY = "ecosystem_build"
MAX_STORY_CHARS = 7000
DEFAULT_BATCH = 30
MAX_BATCH = 120
session_factory = SessionLocal  # tests point this at their own database

_build_lock = threading.Lock()

_SUFFIX = re.compile(r"\b(inc|incorporated|llc|l l c|lp|l p|llp|ltd|limited|corp|corporation|co|company|plc|pbc|the)\b")
_TITLES = re.compile(r"\b(dr|mr|mrs|ms|prof|jr|sr|ii|iii|phd|md)\b")


class MapError(ValueError):
    """A message for the editor."""


# ---- names -------------------------------------------------------------------------------------------------


def entity_key(name: str, kind: str = "company") -> str:
    s = re.sub(r"[^a-z0-9 ]+", " ", name.lower().replace("&", " and "))
    if kind == "person":
        words = _TITLES.sub(" ", s).split()
        return f"p:{words[0]} {words[-1]}" if len(words) >= 2 else ("p:" + " ".join(words) if words else "")
    s = _SUFFIX.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def _clean_name(name: str) -> str:
    return re.sub(r"\s+", " ", str(name or "")).strip(" ,;:")[:300]  # keeps the period of "Inc."


def find(db: Session, name: str, kind: str) -> Entity | None:
    key = entity_key(name, kind)
    if not key:
        return None
    ent = db.scalar(select(Entity).where(Entity.key == key))
    if ent is None:
        alias = db.get(EntityAlias, key)
        ent = db.get(Entity, alias.entity_id) if alias else None
    return ent


def resolve(
    db: Session, name: str, kind: str, *, description: str | None = None, location: str | None = None, aka: list[str] | None = None
) -> Entity | None:
    """The entity with this name (or one of its other names), created when it's new."""
    name = _clean_name(name)
    kind = kind if kind in KINDS else "organization"
    if len(name) < 2:
        return None
    ent = find(db, name, kind)
    for other in aka or []:
        if ent is None and _clean_name(other):
            ent = find(db, other, kind)
    if ent is None:
        key = entity_key(name, kind)
        if not key:
            return None
        ent = Entity(name=name, key=key, kind=kind, description=(description or None), location=(location or None), mentions=0, hidden=False, meta={})
        db.add(ent)
        db.flush()
    else:
        if not ent.description and description:
            ent.description = description[:500]
        if not ent.location and location:
            ent.location = location[:200]
        # A more specific kind wins over the catch-all "organization".
        if ent.kind == "organization" and kind not in ("organization", "person"):
            ent.kind = kind
    for other in aka or []:
        other = _clean_name(other)
        k = entity_key(other, kind) if other else ""
        if k and k != ent.key and db.get(EntityAlias, k) is None and db.scalar(select(Entity.id).where(Entity.key == k)) is None:
            db.add(EntityAlias(key=k, entity_id=ent.id))
            db.flush()
    return ent


def mention(db: Session, ent: Entity, source_type: str, source_id: int, title: str, *, url: str | None = None, when: date | None = None, role: str | None = None) -> None:
    existing = db.scalar(
        select(EntityMention).where(EntityMention.entity_id == ent.id, EntityMention.source_type == source_type, EntityMention.source_id == source_id)
    )
    if existing:
        if role and not existing.role:
            existing.role = role[:600]
        return
    db.add(EntityMention(entity_id=ent.id, source_type=source_type, source_id=source_id, title=title[:500], url=url, role=(role or None) and role[:600], happened_on=when))
    ent.mentions = (ent.mentions or 0) + 1
    db.flush()


def link(db: Session, a: Entity, b: Entity, relation: str, source_type: str, source_id: int, *, evidence: str | None = None, when: date | None = None) -> None:
    if a.id == b.id:
        return
    relation = relation if relation in RELATIONS else "related"
    exists = db.scalar(
        select(EntityLink.id).where(
            EntityLink.a_id == a.id, EntityLink.b_id == b.id, EntityLink.relation == relation,
            EntityLink.source_type == source_type, EntityLink.source_id == source_id,
        )
    )
    if not exists:
        db.add(EntityLink(a_id=a.id, b_id=b.id, relation=relation, evidence=(evidence or None) and evidence[:600], source_type=source_type, source_id=source_id, happened_on=when))
        db.flush()


def _done(db: Session, source_type: str, source_id: int, error: str | None = None) -> None:
    row = db.get(GraphSource, (source_type, source_id))
    if row is None:
        db.add(GraphSource(source_type=source_type, source_id=source_id, status="failed" if error else "done", error=error))
    else:
        row.status, row.error, row.processed_at = ("failed" if error else "done"), error, datetime.now(timezone.utc)
    db.flush()


def _is_done(db: Session, source_type: str, source_id: int) -> bool:
    row = db.get(GraphSource, (source_type, source_id))
    return row is not None and row.status == "done"


# ---- structured records (no AI) ----------------------------------------------------------------------------


def ingest_signal(db: Session, s: Signal) -> None:
    if _is_done(db, "signal", s.id):
        return
    where = ", ".join(x for x in (s.city, s.state) if x) or None
    d = s.details or {}
    company = resolve(db, s.company, "investor" if s.is_fund else "company", description=d.get("industry") and f"{d['industry']} {'fund' if s.is_fund else 'company'}", location=where)
    if company is None:
        return
    mention(db, company, "signal", s.id, s.title, url=s.url, when=s.filed_on, role=s.title)
    if s.kind == "award":
        agency = resolve(db, d.get("sub_agency") or d.get("agency") or "Federal government", "government")
        if agency:
            mention(db, agency, "signal", s.id, s.title, url=s.url, when=s.filed_on, role=f"Gave a {d.get('program', 'SBIR')} award to {s.company}")
            link(db, agency, company, "funded", "signal", s.id, evidence=f"{d.get('program', 'SBIR')}{' Phase ' + d['phase'] if d.get('phase') else ''} award, {s.amount_text or 'amount not given'}", when=s.filed_on)
    else:
        for p in (d.get("people") or [])[:8]:
            roles = [r.lower() for r in p.get("roles") or []]
            person = resolve(db, p["name"], "person", description=f"{' and '.join(p.get('roles') or [])} at {s.company}".strip(), location=where)
            if person is None:
                continue
            mention(db, person, "signal", s.id, s.title, url=s.url, when=s.filed_on, role=f"Listed as {', '.join(roles) or 'related person'} in an SEC filing")
            relation = "leads" if "executive officer" in roles or "director" in roles else "related"
            link(db, person, company, relation, "signal", s.id, evidence=f"Listed as {', '.join(roles) or 'related person'} in Form D", when=s.filed_on)
    _done(db, "signal", s.id)


def ingest_opportunity(db: Session, o: Opportunity) -> None:
    if _is_done(db, "opportunity", o.id) or o.status != "approved":
        return
    when = o.event_date or o.deadline
    kind = "event" if o.kind == "event" else "program"
    prog = resolve(db, o.title, kind, description=(o.summary or "")[:200] or None, location=o.location)
    if prog is None:
        return
    mention(db, prog, "opportunity", o.id, o.title, url=o.apply_url or o.source_url, when=when, role=o.amount and f"{o.amount}")
    if o.organizer:
        org = resolve(db, o.organizer, "organization", location=o.location)
        if org:
            mention(db, org, "opportunity", o.id, o.title, url=o.apply_url or o.source_url, when=when, role=f"Runs {o.title}")
            link(db, org, prog, "runs", "opportunity", o.id, evidence=f"{o.organizer} runs {o.title}", when=when)
    _done(db, "opportunity", o.id)


def ingest_workspace(db: Session, ws: Workspace) -> None:
    title = ws.event_title or ws.title
    if not title or _is_done(db, "workspace", ws.id):
        return
    event = resolve(db, title, "event", location=ws.location)
    if event is None:
        return
    mention(db, event, "workspace", ws.id, title, when=ws.event_date, role="Covered by the Potomac24 newsroom")
    if ws.organization:
        org = resolve(db, ws.organization, "organization", location=ws.location)
        if org:
            mention(db, org, "workspace", ws.id, title, when=ws.event_date, role=f"Organized {title}")
            link(db, org, event, "runs", "workspace", ws.id, evidence=f"{ws.organization} organized {title}", when=ws.event_date)
    for sp in ws.speakers or []:
        if not (sp.get("name") or "").strip():
            continue
        person = resolve(db, sp["name"], "person", description=sp.get("role") or None)
        if person:
            mention(db, person, "workspace", ws.id, title, when=ws.event_date, role=f"Spoke at {title}" + (f" ({sp['role']})" if sp.get("role") else ""))
            link(db, person, event, "spoke_at", "workspace", ws.id, evidence=sp.get("role") or None, when=ws.event_date)
    _done(db, "workspace", ws.id)


def ingest_structured(db: Session) -> int:
    """Every structured record not yet on the map. Returns how many were added."""
    n = 0
    done = {(t, i) for t, i in db.execute(select(GraphSource.source_type, GraphSource.source_id).where(GraphSource.status == "done"))}
    for s in db.scalars(select(Signal).where(Signal.status != "dismissed")):
        if ("signal", s.id) not in done:
            ingest_signal(db, s)
            n += 1
    for o in db.scalars(select(Opportunity).where(Opportunity.status == "approved")):
        if ("opportunity", o.id) not in done:
            ingest_opportunity(db, o)
            n += 1
    for ws in db.scalars(select(Workspace).where(Workspace.archived.is_(False))):
        if ("workspace", ws.id) not in done:
            ingest_workspace(db, ws)
            n += 1
    db.commit()
    return n


# ---- stories (AI) ------------------------------------------------------------------------------------------


def apply_extraction(db: Session, data: dict, source_type: str, source_id: int, title: str, url: str | None, when: date | None) -> int:
    """Add what the AI found in one story. Returns the number of entities."""
    by_name: dict[str, Entity] = {}
    for e in (data.get("entities") or [])[:40]:
        if not isinstance(e, dict):
            continue
        name = _clean_name(e.get("name"))
        kind = str(e.get("kind") or "").lower()
        if len(name) < 2 or kind not in KINDS:
            continue
        aka = [a for a in (e.get("aka") or []) if isinstance(a, str)][:4]
        ent = resolve(db, name, kind, description=str(e.get("description") or "")[:300] or None, location=str(e.get("location") or "")[:200] or None, aka=aka)
        if ent is None:
            continue
        mention(db, ent, source_type, source_id, title, url=url, when=when, role=str(e.get("role") or "")[:300] or None)
        by_name[name.lower()] = ent
        for a in aka:
            by_name[_clean_name(a).lower()] = ent
    for ln in (data.get("links") or [])[:60]:
        if not isinstance(ln, dict):
            continue
        a = by_name.get(_clean_name(ln.get("from")).lower())
        b = by_name.get(_clean_name(ln.get("to")).lower())
        if a and b:
            link(db, a, b, str(ln.get("relation") or "related").lower(), source_type, source_id, evidence=str(ln.get("evidence") or "")[:400] or None, when=when)
    return len(set(e.id for e in by_name.values()))


def extract(db: Session, title: str, body: str) -> dict:
    prompt = get_active(db, "graph_extract")
    data, _ = get_router().complete_json("graph_extract", prompt.system, f"TITLE: {title}\n\nRECORD:\n{body[:MAX_STORY_CHARS]}")
    return data


def _post_date(iso: str | None) -> date | None:
    try:
        return datetime.fromisoformat(iso).date() if iso else None
    except ValueError:
        return None


def _pending_posts(db: Session, want: int, skip_events: bool) -> list[dict]:
    """Newest published Potomac24 stories not read yet (cards: id, title, link, date, section)."""
    from app.services import magazine

    out: list[dict] = []
    for page in range(1, 41):
        res = magazine.search_posts(page=page, per_page=50)
        items = res.get("items") or []
        if not items:
            break
        done = set(db.scalars(select(GraphSource.source_id).where(
            GraphSource.source_type == "post", GraphSource.status == "done", GraphSource.source_id.in_([i["id"] for i in items])
        )))  # a story the AI failed on is tried again
        for it in items:
            if it["id"] in done:
                continue
            if skip_events and "event" in (it.get("section") or "").lower():
                continue
            out.append(it)
            if len(out) >= want:
                return out
        if page >= int(res.get("total_pages") or 1):
            break
    return out


def status(db: Session) -> dict:
    row = db.get(AppSetting, BUILD_KEY)
    state = dict(row.value) if row and isinstance(row.value, dict) else {"running": False}
    state["entities"] = db.scalar(select(func.count()).select_from(Entity).where(Entity.hidden.is_(False))) or 0
    state["links"] = db.scalar(select(func.count()).select_from(EntityLink)) or 0
    state["stories_read"] = db.scalar(select(func.count()).select_from(GraphSource).where(GraphSource.source_type.in_(["post", "article"]), GraphSource.status == "done")) or 0
    state["records_read"] = db.scalar(select(func.count()).select_from(GraphSource).where(GraphSource.status == "done")) or 0
    if state.get("running") and not _build_lock.locked():
        state["running"] = False  # the server restarted mid-build
        state["error"] = state.get("error") or "Stopped when the server restarted. Press Read more stories to carry on."
    return state


def _set_state(db: Session, **patch) -> None:
    row = db.get(AppSetting, BUILD_KEY)
    value = dict(row.value) if row and isinstance(row.value, dict) else {}
    value.update(patch)
    if row is None:
        db.add(AppSetting(key=BUILD_KEY, value=value))
    else:
        row.value = value
    db.commit()


def start_build(db: Session, count: int = DEFAULT_BATCH, skip_events: bool = True) -> dict:
    count = max(1, min(MAX_BATCH, count))
    if not _build_lock.acquire(blocking=False):
        raise MapError("The map is already reading stories. Watch the progress here; it carries on if you leave the page.")
    try:
        _set_state(db, running=True, step="Adding filings, awards, listings and workspaces", done=0, total=count, added_entities=0, errors=[], error=None,
                   started_at=datetime.now(timezone.utc).isoformat(), finished_at=None)
        threading.Thread(target=_build, args=(count, skip_events), name="ecosystem-build", daemon=True).start()
    except Exception:
        db.rollback()
        _build_lock.release()  # never leave the map stuck on "already reading"
        raise
    return status(db)


def _build(count: int, skip_events: bool) -> None:
    try:
        with session_factory() as db:
            before = db.scalar(select(func.count()).select_from(Entity)) or 0
            ingest_structured(db)
            errors: list[str] = []
            try:
                _set_state(db, step="Finding Potomac24 stories to read")
                posts = _pending_posts(db, count, skip_events)
            except Exception as e:  # noqa: BLE001 - the site may block us; NewsAI's own drafts still work
                posts = []
                errors.append(f"Potomac24 site: {e}")
            articles = []
            if len(posts) < count:
                done = set(db.scalars(select(GraphSource.source_id).where(GraphSource.source_type == "article", GraphSource.status == "done")))
                articles = [a for a in db.scalars(
                    select(GeneratedArticle).where(GeneratedArticle.status.in_(["approved", "published"])).order_by(GeneratedArticle.created_at.desc()).limit(300)
                ) if a.id not in done][: count - len(posts)]
            total = len(posts) + len(articles)
            _set_state(db, total=total, step=f"Reading {total} stories" if total else "No new stories to read")
            full = {}
            if posts:
                from app.services import magazine

                try:
                    full = magazine.fetch_full_posts([p["id"] for p in posts])
                except Exception as e:  # noqa: BLE001
                    errors.append(f"Potomac24 site: {e}")
            n = 0
            for p in posts:
                n += 1
                _set_state(db, done=n - 1, step=f"Reading: {p['title'][:90]}")
                raw = full.get(p["id"])
                if not raw:
                    continue
                from app.services import magazine

                body = magazine.text((raw.get("content") or {}).get("rendered"))
                _read_one(db, "post", p["id"], p["title"], body, p.get("link"), _post_date(p.get("date")), errors)
            for a in articles:
                n += 1
                _set_state(db, done=n - 1, step=f"Reading: {a.headline[:90]}")
                _read_one(db, "article", a.id, a.headline, f"{a.dek or ''}\n\n{a.body_text}", None, a.created_at.date() if a.created_at else None, errors)
            after = db.scalar(select(func.count()).select_from(Entity)) or 0
            _set_state(db, running=False, done=n, step="Done", added_entities=after - before, errors=errors[:10],
                       finished_at=datetime.now(timezone.utc).isoformat(),
                       error=None if n or not errors else errors[0])
    except Exception as e:  # noqa: BLE001 - the progress panel must always end
        log.exception("Ecosystem build failed")
        with session_factory() as db:
            _set_state(db, running=False, step="Stopped", error=f"Something went wrong ({type(e).__name__}). Press Read more stories to try again.",
                       finished_at=datetime.now(timezone.utc).isoformat())
    finally:
        _build_lock.release()


def _read_one(db: Session, source_type: str, source_id: int, title: str, body: str, url: str | None, when: date | None, errors: list[str]) -> None:
    if not body.strip():
        _done(db, source_type, source_id)  # nothing to read: counts as read
        db.commit()
        return
    try:
        data = extract(db, title, body)
        apply_extraction(db, data, source_type, source_id, title, url, when)
        _done(db, source_type, source_id)
        db.commit()
    except LLMError as e:
        db.rollback()
        errors.append(f"{title[:60]}: AI busy ({str(e)[:120]})")
        _done(db, source_type, source_id, str(e)[:500])  # failed: tried again next time
        db.commit()
    except IntegrityError as e:
        db.rollback()
        errors.append(f"{title[:60]}: {type(e).__name__}")


# ---- reading the map ---------------------------------------------------------------------------------------


def graph(db: Session, *, kinds: list[str] | None = None, q: str | None = None, limit: int = 220, min_mentions: int = 1) -> dict:
    ents = list(db.scalars(select(Entity).where(Entity.hidden.is_(False), Entity.mentions >= min_mentions)))
    if kinds:
        ents = [e for e in ents if e.kind in kinds]
    ids = {e.id for e in ents}
    rows = db.execute(select(EntityLink.a_id, EntityLink.b_id, EntityLink.relation)).all()
    pair: Counter = Counter()
    rel: dict[tuple[int, int], Counter] = {}
    degree: Counter = Counter()
    for a, b, r in rows:
        if a in ids and b in ids:
            k = (min(a, b), max(a, b))
            pair[k] += 1
            rel.setdefault(k, Counter())[r] += 1
    for (a, b) in pair:
        degree[a] += 1
        degree[b] += 1
    focus: set[int] = set()
    if q and q.strip():
        key = entity_key(q, "company")
        hits = [e.id for e in ents if key and (key in e.key or q.strip().lower() in e.name.lower())]
        focus = set(hits)
        for (a, b) in pair:
            if a in focus or b in focus:
                focus.update((a, b))
        ents = [e for e in ents if e.id in focus]
    ents.sort(key=lambda e: (degree[e.id] * 2 + e.mentions), reverse=True)
    ents = ents[: max(10, min(limit, 600))]
    keep = {e.id for e in ents}
    return {
        "nodes": [
            {"id": e.id, "name": e.name, "kind": e.kind, "mentions": e.mentions, "degree": degree[e.id], "description": e.description, "location": e.location}
            for e in ents
        ],
        "links": [
            {"source": a, "target": b, "weight": n, "relation": rel[(a, b)].most_common(1)[0][0]}
            for (a, b), n in pair.items() if a in keep and b in keep
        ],
        "kinds": dict(Counter(e.kind for e in db.scalars(select(Entity).where(Entity.hidden.is_(False))))),
        "total_entities": len(ids),
    }


def _source_link(source_type: str, source_id: int, url: str | None) -> dict:
    app = {"article": f"/review/{source_id}", "signal": "/radar", "opportunity": None, "workspace": f"/workspace/{source_id}"}.get(source_type)
    return {"url": url, "app": app}


def detail(db: Session, entity_id: int) -> dict:
    e = db.get(Entity, entity_id)
    if e is None:
        raise MapError("This entry is gone from the map. Refresh the page.")
    mentions = list(db.scalars(select(EntityMention).where(EntityMention.entity_id == e.id).order_by(EntityMention.happened_on.desc().nullslast()).limit(80)))
    links = db.scalars(select(EntityLink).where(or_(EntityLink.a_id == e.id, EntityLink.b_id == e.id)).limit(300)).all()
    other_ids = {ln.b_id if ln.a_id == e.id else ln.a_id for ln in links}
    others = {x.id: x for x in db.scalars(select(Entity).where(Entity.id.in_(other_ids)))} if other_ids else {}
    grouped: dict[tuple[int, str, bool], dict] = {}
    for ln in links:
        oid = ln.b_id if ln.a_id == e.id else ln.a_id
        o = others.get(oid)
        if o is None or o.hidden:
            continue
        k = (oid, ln.relation, ln.a_id == e.id)
        g = grouped.setdefault(k, {"id": oid, "name": o.name, "kind": o.kind, "relation": ln.relation, "outgoing": ln.a_id == e.id, "evidence": [], "count": 0})
        g["count"] += 1
        if ln.evidence and len(g["evidence"]) < 3:
            g["evidence"].append(ln.evidence)
    aliases = list(db.scalars(select(EntityAlias.key).where(EntityAlias.entity_id == e.id)))
    return {
        "id": e.id, "name": e.name, "kind": e.kind, "description": e.description, "location": e.location, "mentions": e.mentions,
        "aliases": aliases,
        "connections": sorted(grouped.values(), key=lambda g: -g["count"]),
        "timeline": [
            {"title": m.title, "role": m.role, "date": m.happened_on.isoformat() if m.happened_on else None, "source_type": m.source_type, "source_id": m.source_id, **_source_link(m.source_type, m.source_id, m.url)}
            for m in mentions
        ],
    }


def update(db: Session, entity_id: int, *, name: str | None = None, kind: str | None = None, description: str | None = None, hidden: bool | None = None) -> Entity:
    e = db.get(Entity, entity_id)
    if e is None:
        raise MapError("This entry is gone from the map. Refresh the page.")
    if name is not None and _clean_name(name) and _clean_name(name) != e.name:
        new_key = entity_key(name, kind or e.kind)
        clash = db.scalar(select(Entity).where(Entity.key == new_key, Entity.id != e.id))
        if clash:
            raise MapError(f'"{clash.name}" is already on the map. Use Merge to combine the two.')
        if db.get(EntityAlias, e.key) is None:
            db.add(EntityAlias(key=e.key, entity_id=e.id))  # the old name keeps pointing here
        e.name, e.key = _clean_name(name), new_key
        stale = db.get(EntityAlias, new_key)
        if stale is not None:
            db.delete(stale)
    if kind is not None:
        if kind not in KINDS:
            raise MapError("Pick a kind from the list.")
        e.kind = kind
    if description is not None:
        e.description = description.strip()[:500] or None
    if hidden is not None:
        e.hidden = hidden
    db.commit()
    return e


def merge(db: Session, from_id: int, into_id: int) -> Entity:
    """Combine two entries that are the same (for example a name and its acronym)."""
    if from_id == into_id:
        raise MapError("Pick a different entry to merge into.")
    src, dst = db.get(Entity, from_id), db.get(Entity, into_id)
    if src is None or dst is None:
        raise MapError("One of these entries is gone. Refresh the page.")
    for m in db.scalars(select(EntityMention).where(EntityMention.entity_id == src.id)).all():
        dup = db.scalar(select(EntityMention.id).where(EntityMention.entity_id == dst.id, EntityMention.source_type == m.source_type, EntityMention.source_id == m.source_id))
        if dup:
            db.delete(m)
        else:
            m.entity_id = dst.id
            dst.mentions = (dst.mentions or 0) + 1
    db.flush()
    for ln in db.scalars(select(EntityLink).where(or_(EntityLink.a_id == src.id, EntityLink.b_id == src.id))).all():
        a = dst.id if ln.a_id == src.id else ln.a_id
        b = dst.id if ln.b_id == src.id else ln.b_id
        dup = db.scalar(select(EntityLink.id).where(EntityLink.a_id == a, EntityLink.b_id == b, EntityLink.relation == ln.relation, EntityLink.source_type == ln.source_type, EntityLink.source_id == ln.source_id))
        if a == b or dup:
            db.delete(ln)
        else:
            ln.a_id, ln.b_id = a, b
    db.flush()
    for al in db.scalars(select(EntityAlias).where(EntityAlias.entity_id == src.id)).all():
        al.entity_id = dst.id
    if not dst.description and src.description:
        dst.description = src.description
    if not dst.location and src.location:
        dst.location = src.location
    old_key = src.key
    db.delete(src)
    db.flush()
    if db.get(EntityAlias, old_key) is None:
        db.add(EntityAlias(key=old_key, entity_id=dst.id))
    db.commit()
    return dst


def search(db: Session, q: str, limit: int = 12) -> list[dict]:
    like = f"%{q.strip().lower()}%"
    rows = db.scalars(select(Entity).where(Entity.hidden.is_(False), func.lower(Entity.name).like(like)).order_by(Entity.mentions.desc()).limit(limit))
    return [{"id": e.id, "name": e.name, "kind": e.kind, "mentions": e.mentions} for e in rows]


# ---- ask the ecosystem -------------------------------------------------------------------------------------

STOP = set(
    "a an and are as at be by did do does for from has have how in is it its many much of on or the to was were what when where which who whom why will with "
    "about any companies company startups startup year years this that these those there their they them me us our we you your tell show list give most "
    "recent recently last month months week weeks".split()
)
FUNDING_WORDS = {"raise", "raised", "raising", "funding", "funded", "round", "filing", "filings", "invest", "invested", "investment", "sbir", "sttr", "award", "awards", "grant", "grants", "money", "capital"}
STATE_WORDS = {"maryland": "MD", "virginia": "VA", "dc": "DC", "washington": "DC", "pennsylvania": "PA", "baltimore": "MD"}


def _terms(question: str) -> list[str]:
    words = re.findall(r"[a-z0-9$]+", question.lower())
    return [w for w in dict.fromkeys(words) if w not in STOP and len(w) >= 3]


def _entity_record(db: Session, e: Entity) -> str:
    d = detail(db, e.id)
    lines = [f"{e.name} ({e.kind})" + (f": {e.description}" if e.description else "") + (f". Location: {e.location}" if e.location else "")]
    for c in d["connections"][:14]:
        arrow = f"{e.name} {c['relation']} {c['name']}" if c["outgoing"] else f"{c['name']} {c['relation']} {e.name}"
        lines.append(f"- {arrow}" + (f" ({'; '.join(c['evidence'][:2])})" if c["evidence"] else ""))
    for t in d["timeline"][:8]:
        lines.append(f"- appears in: {t['title']}" + (f" ({t['date']})" if t["date"] else "") + (f": {t['role']}" if t["role"] else ""))
    return "\n".join(lines)


def gather(db: Session, question: str, budget: int = 45_000) -> list[dict]:
    """Records that may answer the question, most relevant first: [{ref, type, title, text, url, app, date}]."""
    from app.services import magazine, radar
    from app.services.opportunity_story import fact_lines as card_lines

    terms = _terms(question)
    qnorm = " " + entity_key(question, "company") + " "
    records: list[dict] = []
    used = 0

    def add(rec: dict) -> None:
        nonlocal used
        if used >= budget or any(r["type"] == rec["type"] and r["key"] == rec["key"] for r in records):
            return
        rec["text"] = rec["text"][: max(400, min(len(rec["text"]), budget - used))]
        used += len(rec["text"])
        records.append(rec)

    # 1. Entities the question names (whole-name match), then entities matching its words.
    ents = list(db.scalars(select(Entity).where(Entity.hidden.is_(False)).order_by(Entity.mentions.desc()).limit(4000)))
    named = [e for e in ents if len(e.key) >= 3 and f" {e.key.removeprefix('p:')} " in qnorm]
    if not named and terms:
        named = [e for e in ents if any(t in e.key.split() for t in terms if len(t) >= 4)][:4]
    for e in named[:6]:
        add({"type": "entity", "key": e.id, "title": f"Map: {e.name}", "text": _entity_record(db, e), "url": None, "app": f"/ecosystem?focus={e.id}", "date": None})

    # 2. Potomac24 stories on the site (WordPress search: names first, then the question's words).
    queries = [e.name for e in named[:3]] + ([" ".join(terms[:3])] if terms else []) + ([max(terms, key=len)] if terms else [])
    posts: list[dict] = []
    for q in dict.fromkeys(q for q in queries if q):
        try:
            res = magazine.search_posts(q=q, per_page=6)
        except Exception:  # noqa: BLE001 - the site may be unreachable; the other records still answer
            break
        for it in res.get("items") or []:
            if all(p["id"] != it["id"] for p in posts):
                posts.append(it)
        if len(posts) >= 8:
            break
    full = {}
    if posts:
        try:
            full = magazine.fetch_full_posts([p["id"] for p in posts[:8]])
        except Exception:  # noqa: BLE001
            full = {}
    for p in posts[:8]:
        raw = full.get(p["id"])
        body = magazine.text((raw.get("content") or {}).get("rendered")) if raw else p.get("excerpt") or ""
        add({"type": "post", "key": p["id"], "title": p["title"], "text": f"{p['title']}\n{body[:2500]}", "url": p.get("link"), "app": None, "date": (p.get("date") or "")[:10] or None})

    # 3. Scoop Radar records: by company name, and recent ones for funding questions.
    sig_q = select(Signal).where(Signal.status != "dismissed", Signal.is_fund.is_(False))
    words = set(terms)
    state = next((STATE_WORDS[w] for w in words if w in STATE_WORDS), None)
    hits: list[Signal] = []
    if named:
        hits += list(db.scalars(sig_q.where(or_(*[func.lower(Signal.company).like(f"%{e.name.lower()[:40]}%") for e in named[:6]])).limit(6)))
    if words & FUNDING_WORDS:
        q2 = sig_q.where(Signal.state == state) if state else sig_q
        hits += list(db.scalars(q2.order_by(Signal.filed_on.desc().nullslast()).limit(40)))
        hits.sort(key=lambda s: -(s.amount or 0))
    for s in hits[:12]:
        add({"type": "signal", "key": s.id, "title": s.title, "text": "\n".join(radar.fact_lines(s)), "url": s.url, "app": "/radar", "date": s.filed_on.isoformat() if s.filed_on else None})

    # 4. Live funding / pitch / event listings matching the words.
    if terms:
        conds = [func.lower(Opportunity.title).like(f"%{t}%") for t in terms[:6]] + [func.lower(Opportunity.organizer).like(f"%{t}%") for t in terms[:6]]
        for o in db.scalars(select(Opportunity).where(Opportunity.status == "approved", or_(*conds)).limit(6)):
            add({"type": "listing", "key": o.id, "title": o.title, "text": "\n".join(card_lines(o)), "url": o.apply_url or o.source_url, "app": {"funding": "/funding", "pitch": "/pitch-competitions", "event": "/events"}.get(o.kind), "date": (o.deadline or o.event_date).isoformat() if (o.deadline or o.event_date) else None})

    # 5. NewsAI's own approved drafts.
    if terms:
        conds = [func.lower(GeneratedArticle.headline).like(f"%{t}%") for t in terms[:6]]
        for a in db.scalars(select(GeneratedArticle).where(GeneratedArticle.status.in_(["approved", "published"]), or_(*conds)).order_by(GeneratedArticle.created_at.desc()).limit(4)):
            add({"type": "draft", "key": a.id, "title": a.headline, "text": f"{a.headline}\n{a.body_text[:2500]}", "url": None, "app": f"/review/{a.id}", "date": a.created_at.date().isoformat() if a.created_at else None})

    for i, r in enumerate(records, 1):
        r["ref"] = f"R{i}"
    return records


_CITE_GROUP = re.compile(r"\[\s*(R\d+(?:\s*[,;]\s*R\d+)+)\s*\]")


def cite_each(answer: str) -> str:
    """Models often write "[R1, R2]": split it into "[R1] [R2]" so every record shows as cited."""
    return _CITE_GROUP.sub(lambda m: " ".join(f"[{r}]" for r in re.findall(r"R\d+", m.group(1))), answer)


def ask(db: Session, question: str) -> dict:
    question = question.strip()
    if len(question) < 4:
        raise MapError("Ask a full question, for example: Which Maryland startups raised money this month?")
    records = gather(db, question)
    if not records:
        return {
            "answer": "I couldn't find anything about that in Potomac24's stories, the filings and awards, the listings or the map. "
            "Try other words (a company, a person, a program), or read more stories into the map first.",
            "follow_ups": [], "records": [], "model": None,
        }
    prompt = get_active(db, "ecosystem_ask")
    blocks ="\n\n".join(f"[{r['ref']}] ({r['type']}{', ' + r['date'] if r['date'] else ''}) {r['title']}\n{r['text']}" for r in records)
    data, model = get_router().complete_json("ecosystem_ask", prompt.system, f"TODAY: {date.today().isoformat()}\n\nRECORDS:\n\n{blocks}\n\nQUESTION: {question}")
    answer = cite_each(str(data.get("answer") or "").strip())
    if not answer:
        raise LLMError("The AI returned no answer")
    cited = set(re.findall(r"\[(R\d+)\]", answer))
    return {
        "answer": answer,
        "follow_ups": [str(f) for f in (data.get("follow_ups") or []) if str(f).strip()][:3],
        "records": [{k: r[k] for k in ("ref", "type", "title", "url", "app", "date")} | {"cited": r["ref"] in cited} for r in records],
        "model": model,
    }
