from typing import Optional
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.orm import Session
import redis
import uuid

from backend.app.schemas.api import (
    AnswerFeedbackRequest,
    AnswerFeedbackResponse,
    ChatHistoryEntry,
    ChatRequest,
)
from backend.app.db.session import get_db
from backend.app.db.redis import get_redis_binary
from backend.app.deps import get_current_user, limit_chat_rate
from backend.app.models.user import User
from backend.app.services import chat as chat_service
from src.shared.observability import delete_feedback_score, submit_feedback_score

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("/stream")
async def chat_stream(
    current_user: User = Depends(get_current_user), # Login required to obtain a token
    db: Session = Depends(get_db),
    redis_client: redis.Redis = Depends(get_redis_binary),
    body: ChatRequest = Depends(limit_chat_rate),
):
    """
    AI conversation streaming endpoint (SSE).
    Requires: valid Access Token.
    """
    session_id = body.conversation_id or str(uuid.uuid4())
    
    return StreamingResponse(
        chat_service.generate_chat_stream(
            db=db,
            user_id=current_user.id,
            session_id=session_id,
            user_message=body.user_message,
            redis_client=redis_client,
            turn_id=body.turn_id,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/history", response_model=list[ChatHistoryEntry])
def get_history(
    session_id: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Fetch chat history for the current user."""
    history = chat_service.get_chat_history(db, current_user.id, session_id)
    return chat_service.attach_feedback(db, current_user.id, history)


@router.put("/messages/{message_id}/feedback", response_model=AnswerFeedbackResponse)
def set_message_feedback(
    message_id: uuid.UUID,
    body: AnswerFeedbackRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Save or update feedback for one of the current user's completed answers."""
    result = chat_service.upsert_answer_feedback(
        db,
        current_user.id,
        message_id,
        rating=body.rating,
        reason=body.reason,
    )
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Answer not found."
        )
    feedback, trace_id = result
    if trace_id:
        background_tasks.add_task(
            submit_feedback_score,
            trace_id=trace_id,
            user_id=str(current_user.id),
            message_id=str(message_id),
            rating=feedback.rating,
        )
    return feedback


@router.delete("/messages/{message_id}/feedback", status_code=status.HTTP_204_NO_CONTENT)
def remove_message_feedback(
    message_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Remove feedback for one of the current user's completed answers."""
    answer_exists, feedback_deleted, trace_id = chat_service.delete_answer_feedback(
        db, current_user.id, message_id
    )
    if not answer_exists:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Answer not found."
        )
    if feedback_deleted and trace_id:
        background_tasks.add_task(
            delete_feedback_score,
            user_id=str(current_user.id),
            message_id=str(message_id),
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/sessions")
def get_sessions(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List chat sessions for the current user."""
    sessions = chat_service.get_chat_sessions(db, current_user.id)
    return sessions


@router.delete("/sessions/{session_id:path}", status_code=status.HTTP_204_NO_CONTENT)
def delete_session(
    session_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Delete all messages in a conversation for the current user."""
    if not chat_service.delete_chat_session(db, current_user.id, session_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
