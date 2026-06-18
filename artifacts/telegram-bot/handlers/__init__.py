from .start import router as start_router
from .tasks import router as tasks_router
from .habits import router as habits_router
from .ai_handlers import router as ai_router
from .inbox import router as inbox_router
from .senders import router as senders_router
from .notes import router as notes_router
from .workspace import router as workspace_router
from .menu import router as menu_router
from .fallback import router as fallback_router
from .proofread_helper import router as proofread_router
from .whatsapp import router as whatsapp_router
from .ops import router as ops_router
from .telegram_capture import router as telegram_capture_router
from .dossier import router as dossier_router

__all__ = [
    "start_router", "tasks_router", "habits_router", "ai_router",
    "inbox_router", "senders_router", "notes_router", "workspace_router",
    "menu_router", "fallback_router", "proofread_router", "whatsapp_router",
    "ops_router", "telegram_capture_router", "dossier_router",
]
