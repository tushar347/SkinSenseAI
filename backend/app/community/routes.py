from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from backend.app.api.deps import CurrentUser, DbSession
from backend.app.auth import roles_for
from backend.app.db.models import CommunityComment, CommunityPost, CommunityReport


router = APIRouter(prefix="/api/v1/community", tags=["community"])


class PostRequest(BaseModel):
    title: str = Field(min_length=3, max_length=180)
    body: str = Field(min_length=1, max_length=5000)
    category: str = "QUESTIONS"


class CommentRequest(BaseModel):
    body: str = Field(min_length=1, max_length=3000)


class ReportRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=40)


@router.get("/posts")
def posts(db: DbSession):
    return [{"id": post.id, "title": post.title, "body": post.body, "category": post.category, "content_type": post.content_type, "created_at": post.created_at} for post in db.scalars(select(CommunityPost).where(CommunityPost.status == "PUBLISHED").order_by(CommunityPost.created_at.desc())).all()]


@router.post("/posts", status_code=201)
def create_post(payload: PostRequest, user: CurrentUser, db: DbSession):
    post = CommunityPost(author_id=user.id, title=payload.title, body=payload.body, category=payload.category)
    db.add(post)
    db.commit()
    db.refresh(post)
    return {"id": post.id, "title": post.title, "body": post.body, "category": post.category, "content_type": post.content_type}


@router.post("/posts/{post_id}/comments", status_code=201)
def comment(post_id: str, payload: CommentRequest, user: CurrentUser, db: DbSession):
    if db.get(CommunityPost, post_id) is None:
        raise HTTPException(status_code=404, detail="Post not found")
    item = CommunityComment(post_id=post_id, author_id=user.id, body=payload.body)
    db.add(item)
    db.commit()
    return {"id": item.id, "body": item.body}


@router.post("/posts/{post_id}/reports", status_code=201)
def report(post_id: str, payload: ReportRequest, user: CurrentUser, db: DbSession):
    if db.get(CommunityPost, post_id) is None:
        raise HTTPException(status_code=404, detail="Post not found")
    item = CommunityReport(post_id=post_id, reporter_id=user.id, reason=payload.reason)
    db.add(item)
    db.commit()
    return {"id": item.id, "status": item.status}


@router.get("/reports")
def reports(user: CurrentUser, db: DbSession):
    if not roles_for(user).intersection({"MODERATOR", "ADMIN", "OWNER"}):
        raise HTTPException(status_code=403, detail="Moderator permission required")
    return db.scalars(select(CommunityReport).order_by(CommunityReport.created_at.desc())).all()