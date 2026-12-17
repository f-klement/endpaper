"""Library news: the admin's editor, and the one read both reader doors share (ticket 884).

**Written here, read elsewhere.** The public catalogue answers its readers at
`GET /api/public/news`, behind the publish gate; the Lectern answers at
`GET /api/visit/news`, behind library mode, with only the items marked
`on_lectern` (owner, Q402 amended). Both call `news_for_readers`, so the two
doors cannot disagree on order or length.

**An admin's, in library mode alone**: a household publishes no catalogue and
has no Lectern, and is answered 404, never 403.
"""

from typing import Final

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from accounts import now
from auth import require_admin
from dependencies import DbSession, RowId, library_mode_only
from models import NewsItem
from refusals import refuses
from schemas import NewsItemIn, NewsItemOut, PublicNewsItemOut

#: The most items a reader is shown, newest first. Older ones stay in the
#: admin's list until deleted, and drop off the readers' screens on their own.
NEWS_SHOWN: Final = 10

router = APIRouter(
    prefix="/api/news",
    tags=["news"],
    dependencies=[Depends(require_admin), Depends(library_mode_only)],
)


def news_for_readers(db: Session, *, lectern: bool) -> list[PublicNewsItemOut]:
    """The newest `NEWS_SHOWN` items, newest first; on a Lectern only those marked for it."""
    query = select(NewsItem).order_by(NewsItem.published_at.desc(), NewsItem.id.desc()).limit(NEWS_SHOWN)
    if lectern:
        query = query.where(NewsItem.on_lectern.is_(True))
    return [
        PublicNewsItemOut(id=item.id, title=item.title, body=item.body, published_at=item.published_at)
        for item in db.scalars(query)
    ]


@router.get("", response_model=list[NewsItemOut], summary="Every news item, newest first")
def list_news(db: DbSession) -> list[NewsItem]:
    """All of them, the ones past what readers are shown included, so an admin can delete them."""
    return list(db.scalars(select(NewsItem).order_by(NewsItem.published_at.desc(), NewsItem.id.desc())))


@router.post(
    "", response_model=NewsItemOut, status_code=status.HTTP_201_CREATED, summary="Publish a news item"
)
def create_news(body: NewsItemIn, db: DbSession) -> NewsItem:
    """Shown at once on the public catalogue, and on the Lectern where `on_lectern`."""
    item = NewsItem(title=body.title, body=body.body, on_lectern=body.on_lectern, published_at=now())
    db.add(item)
    db.commit()
    return item


@router.put("/{news_id}", response_model=NewsItemOut, summary="Edit a news item")
@refuses(status.HTTP_404_NOT_FOUND)
def update_news(news_id: RowId, body: NewsItemIn, db: DbSession) -> NewsItem:
    """The item whole; it keeps its place, since `published_at` is not touched."""
    item = _item(db, news_id)
    item.title = body.title
    item.body = body.body
    item.on_lectern = body.on_lectern
    db.commit()
    return item


@router.delete("/{news_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a news item")
@refuses(status.HTTP_404_NOT_FOUND)
def delete_news(news_id: RowId, db: DbSession) -> None:
    db.delete(_item(db, news_id))
    db.commit()


def _item(db: Session, news_id: int) -> NewsItem:
    item = db.get(NewsItem, news_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="News item not found")
    return item
