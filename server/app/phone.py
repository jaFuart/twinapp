from fastapi import APIRouter, Depends

from .auth import current_user
from .models import User

router = APIRouter(tags=["Телефония"])


@router.get("/phone/offers")
def offers(user: User = Depends(current_user)):
    return {"available": False, "offers": [], "reason": "OPERATOR_NOT_CONNECTED",
            "message": "Телефонные номера появятся после подключения оператора в выбранной стране."}
