"""Maryland MedTech: the Who's Who people, their organizations and social pages."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import CurrentUser, current_user, require_user
from app.db import get_db
from app.services import medtech as svc
from app.services import medtech_news

router = APIRouter(prefix="/api/medtech", tags=["medtech"], dependencies=[Depends(require_user)])


class LinkIn(BaseModel):
    url: str = Field(min_length=4, max_length=1000)
    person_id: int | None = None
    org_id: int | None = None
    kind: Literal["website", "news", "feed"] = "website"  # what it is when it isn't a social page


class PersonIn(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    role: str | None = Field(None, max_length=500)
    known_for: str | None = Field(None, max_length=1000)
    section: str | None = Field(None, max_length=40)
    new_section: str | None = Field(None, max_length=120)
    org_id: int | None = None
    new_org: str | None = Field(None, max_length=300)
    new_org_website: str | None = Field(None, max_length=1000)
    photo_id: str | None = Field(None, max_length=32)


class NewPersonIn(PersonIn):
    linkedin: str | None = Field(None, max_length=1000)


class OrgIn(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    website: str | None = Field(None, max_length=1000)
    description: str | None = Field(None, max_length=2000)


class LinkPatch(BaseModel):
    status: Literal["ok", "check", "removed"]


class LinkEdit(BaseModel):
    url: str = Field(min_length=4, max_length=1000)
    kind: Literal["website", "news", "feed"] = "website"


@router.get("")
def overview(db: Session = Depends(get_db)):
    return svc.overview(db)


@router.get("/status")
def get_status(db: Session = Depends(get_db)):
    return svc.status(db)


@router.get("/news")
def news(db: Session = Depends(get_db), me: CurrentUser = Depends(current_user)):
    """The stories written so far from each leader's and organization's pages, for the counts on the list."""
    return medtech_news.news_by_owner(db, me)


@router.post("/collect", status_code=202)
def collect(db: Session = Depends(get_db)):
    """Read the directory again and whatever is still missing, in the background."""
    try:
        return svc.start(db)
    except svc.MedtechError as e:
        raise HTTPException(409, str(e)) from e


@router.get("/people/{person_id}")
def person(person_id: int, db: Session = Depends(get_db)):
    try:
        return svc.person_detail(db, person_id)
    except svc.MedtechError as e:
        raise HTTPException(404, str(e)) from e


@router.post("/links", status_code=201)
def add_link(body: LinkIn, db: Session = Depends(get_db)):
    try:
        return svc.new_link(db, body.url, body.person_id, body.org_id, body.kind)
    except svc.MedtechError as e:
        raise HTTPException(422, str(e)) from e


@router.patch("/links/{link_id}")
def update_link(link_id: int, body: LinkPatch, db: Session = Depends(get_db)):
    try:
        return svc.set_link(db, link_id, body.status)
    except svc.MedtechError as e:
        raise HTTPException(404, str(e)) from e


@router.put("/links/{link_id}")
def edit_link(link_id: int, body: LinkEdit, db: Session = Depends(get_db)):
    return _call(422, svc.edit_link, db, link_id, body.url, body.kind)


def _call(status: int, fn, *args):
    try:
        return fn(*args)
    except svc.MedtechError as e:
        raise HTTPException(status, str(e)) from e


@router.post("/people", status_code=201)
def add_person(body: NewPersonIn, db: Session = Depends(get_db)):
    return svc.person_detail(db, _call(422, svc.add_person, db, body.model_dump()).id)


@router.patch("/people/{person_id}")
def edit_person(person_id: int, body: PersonIn, db: Session = Depends(get_db)):
    return svc.person_detail(db, _call(422, svc.edit_person, db, person_id, body.model_dump(exclude_unset=True)).id)


@router.delete("/people/{person_id}", status_code=204)
def remove_person(person_id: int, db: Session = Depends(get_db)):
    _call(404, svc.remove_person, db, person_id)


@router.post("/people/{person_id}/read", status_code=202)
def read_person(person_id: int, db: Session = Depends(get_db)):
    return _call(409, svc.read_one, db, person_id)


@router.post("/orgs", status_code=201)
def add_org(body: OrgIn, db: Session = Depends(get_db)):
    return {"id": _call(422, svc.add_org, db, body.name, body.website, body.description).id}


@router.patch("/orgs/{org_id}")
def edit_org(org_id: int, body: OrgIn, db: Session = Depends(get_db)):
    return {"id": _call(422, svc.edit_org, db, org_id, body.model_dump(exclude_unset=True)).id}


@router.delete("/orgs/{org_id}", status_code=204)
def remove_org(org_id: int, db: Session = Depends(get_db)):
    _call(409, svc.remove_org, db, org_id)


@router.post("/orgs/{org_id}/read", status_code=202)
def read_org(org_id: int, db: Session = Depends(get_db)):
    return _call(409, svc.read_one, db, None, org_id)
