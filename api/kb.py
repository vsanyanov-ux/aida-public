import os
import uuid
import time
import logging
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from api.dependencies import verify_crm_auth
from core.audit import record_audit_event
from core.errors import safe_internal_error
from core.tenant import enforce_user_business_type, is_admin_user
from llm import clear_prompt_cache
from rag_search import KB_DIR, load_and_index_kb, search_kb, normalize_business_type
from database import get_store
from services.dialog_engine import process_dialog_turn

logger = logging.getLogger("ai_admin.kb")
router = APIRouter(dependencies=[Depends(verify_crm_auth)])

PROMPTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "prompts")


class SaveFileRequest(BaseModel):
    filename: str
    content: str
    is_prompt: bool = False
    business_type: Optional[str] = "gladkaya"


class RegulationCreateRequest(BaseModel):
    business_type: str = "gladkaya"
    category: str = "warning"
    severity: str = "warning"
    title: str
    rule_text: str
    is_active: int = 1


class RegulationUpdateRequest(BaseModel):
    title: Optional[str] = None
    rule_text: Optional[str] = None
    category: Optional[str] = None
    severity: Optional[str] = None
    is_active: Optional[int] = None


class SimulateDialogRequest(BaseModel):
    message: str
    business_type: str = "gladkaya"
    session_id: Optional[str] = None


# ====================================================================
# 1. FILES MANAGEMENT (KB & PROMPTS)
# ====================================================================

def _safe_kb_path(norm_bt: str, filename: str, is_prompt: bool, is_admin: bool) -> str:
    """Строго ограничивает пути БЗ и промптов каталогом текущего тенанта (защита от path traversal и чужих ЛК)."""
    raw_name = (filename or "").strip()
    if not raw_name or ".." in raw_name.replace("\\", "/").split("/") or os.path.isabs(raw_name):
        raise HTTPException(status_code=403, detail="Недопустимый путь к файлу")

    if is_prompt:
        expected_prompt = f"{norm_bt}.md"
        clean_name = os.path.basename(raw_name)
        if not is_admin and clean_name != expected_prompt:
            raise HTTPException(status_code=403, detail="Доступ разрешён только к системному промпту своего кабинета")
        prompts_root = os.path.abspath(PROMPTS_DIR)
        candidate = os.path.abspath(os.path.join(prompts_root, clean_name))
        if not candidate.startswith(prompts_root + os.sep):
            raise HTTPException(status_code=403, detail="Недопустимый путь к промпту")
        return candidate

    normalized_rel = raw_name.replace("\\", "/").lstrip("/")
    if normalized_rel.startswith(f"{norm_bt}/"):
        normalized_rel = normalized_rel[len(norm_bt) + 1:]

    if is_admin and "/" in normalized_rel:
        kb_root = os.path.abspath(KB_DIR)
        candidate = os.path.abspath(os.path.join(kb_root, normalized_rel))
        if not candidate.startswith(kb_root + os.sep):
            raise HTTPException(status_code=403, detail="Недопустимый путь к файлу БЗ")
        return candidate

    if "/" in normalized_rel:
        raise HTTPException(status_code=403, detail="Доступ разрешён только к Базе Знаний своего кабинета")

    tenant_dir = os.path.abspath(os.path.join(KB_DIR, norm_bt))
    candidate = os.path.abspath(os.path.join(tenant_dir, normalized_rel))
    if not candidate.startswith(tenant_dir + os.sep):
        raise HTTPException(status_code=403, detail="Недопустимый путь к файлу БЗ")
    return candidate


@router.get("/kb/files")
async def get_kb_files(
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth),
):
    """
    Возвращает список файлов базы знаний и системный промпт строго текущего тенанта.
    """
    norm_bt = normalize_business_type(enforce_user_business_type(current_user, business_type))
    admin_flag = is_admin_user(current_user)
    files_list = []
    
    # 1. Добавляем системный промпт (не-админам НЕ делаем фолбек на gladkaya.md)
    prompt_filename = f"{norm_bt}.md"
    prompt_path = os.path.join(PROMPTS_DIR, prompt_filename)
    if not os.path.exists(prompt_path) and admin_flag:
        prompt_filename = "gladkaya.md"
        prompt_path = os.path.join(PROMPTS_DIR, prompt_filename)

    if os.path.exists(prompt_path):
        files_list.append({
            "filename": prompt_filename,
            "rel_path": prompt_filename,
            "size": os.path.getsize(prompt_path),
            "is_prompt": True,
            "display_name": f"⚙️ Системный промпт ({prompt_filename})"
        })
        
    # 2. Сканируем файлы базы знаний тенанта (строгая изоляция по папке бизнеса)
    tenant_kb_dir = os.path.join(KB_DIR, norm_bt)
    if os.path.exists(tenant_kb_dir):
        for f in sorted(os.listdir(tenant_kb_dir)):
            if f.lower().endswith((".txt", ".md")):
                file_path = os.path.join(tenant_kb_dir, f)
                rel_path = f"{norm_bt}/{f}"
                files_list.append({
                    "filename": f,
                    "rel_path": rel_path,
                    "size": os.path.getsize(file_path),
                    "is_prompt": False,
                    "display_name": f"📄 {f}"
                })

    return files_list


@router.get("/kb/file")
async def get_kb_file(
    filename: str,
    is_prompt: bool = False,
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth),
):
    """Возвращает содержимое текстового файла базы знаний или промпта текущего тенанта."""
    norm_bt = normalize_business_type(enforce_user_business_type(current_user, business_type))
    admin_flag = is_admin_user(current_user)
    file_path = _safe_kb_path(norm_bt, filename, is_prompt=is_prompt, is_admin=admin_flag)

    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail=f"Файл {filename} не найден")
        
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
        return {
            "filename": filename,
            "content": content,
            "is_prompt": is_prompt,
            "path": file_path
        }
    except Exception as e:
        raise safe_internal_error(logger, "Ошибка чтения файла базы знаний", e)


@router.post("/kb/file")
async def save_kb_file(
    req: SaveFileRequest,
    request: Request,
    current_user: dict = Depends(verify_crm_auth),
):
    """Сохраняет файл базы знаний или промпта строго в пространстве тенанта."""
    norm_bt = normalize_business_type(enforce_user_business_type(current_user, req.business_type))
    admin_flag = is_admin_user(current_user)
    file_path = _safe_kb_path(norm_bt, req.filename, is_prompt=req.is_prompt, is_admin=admin_flag)
            
    try:
        os.makedirs(os.path.dirname(file_path), exist_ok=True)
        
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(req.content)
            
        if req.is_prompt:
            clear_prompt_cache(norm_bt)
        else:
            logger.info("Re-indexing knowledge base after file save...")
            load_and_index_kb()

        record_audit_event(
            norm_bt,
            current_user,
            "kb.prompt_update" if req.is_prompt else "kb.file_update",
            target_type="kb_file",
            target_id=req.filename,
            request=request,
        )
        return {"status": "success", "message": f"Файл {req.filename} успешно сохранен и проиндексирован"}
    except Exception as e:
        logger.error(f"Ошибка записи файла KB {req.filename}: {e}")
        raise HTTPException(status_code=500, detail="Внутренняя ошибка записи файла базы знаний")


@router.delete("/kb/file")
async def delete_kb_file(
    filename: str,
    request: Request,
    is_prompt: bool = False,
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth),
):
    """Удаляет файл базы знаний или промпта строго в пространстве тенанта."""
    norm_bt = normalize_business_type(enforce_user_business_type(current_user, business_type))
    admin_flag = is_admin_user(current_user)
    file_path = _safe_kb_path(norm_bt, filename, is_prompt=is_prompt, is_admin=admin_flag)
        
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="Файл не найден")
        
    try:
        os.remove(file_path)
        if not is_prompt:
            load_and_index_kb()
        record_audit_event(
            norm_bt,
            current_user,
            "kb.file_delete",
            target_type="kb_file",
            target_id=filename,
            request=request,
        )
        return {"status": "success", "message": f"Файл {filename} успешно удален"}
    except Exception as e:
        logger.error(f"Ошибка удаления файла KB {filename}: {e}")
        raise HTTPException(status_code=500, detail="Внутренняя ошибка удаления файла базы знаний")


# ====================================================================
# 2. REGULATIONS & GUARDRAILS (CRUD)
# ====================================================================

@router.get("/kb/regulations")
async def get_regulations(
    business_type: Optional[str] = None,
    active_only: bool = False,
    current_user: dict = Depends(verify_crm_auth),
):
    """Возвращает список бизнес-регламентов и запретов для текущего тенанта."""
    norm_bt = normalize_business_type(enforce_user_business_type(current_user, business_type))
    store = get_store(norm_bt)
    regulations = store.regulations.list_regulations(norm_bt, active_only=active_only)
    return regulations


@router.post("/kb/regulations")
async def create_regulation(
    req: RegulationCreateRequest,
    current_user: dict = Depends(verify_crm_auth),
):
    """Создает новый бизнес-регламент / табу в изолированной БД тенанта."""
    norm_bt = normalize_business_type(enforce_user_business_type(current_user, req.business_type))
    store = get_store(norm_bt)
    reg_id = store.regulations.create_regulation(
        business_type=norm_bt,
        category=req.category,
        title=req.title,
        rule_text=req.rule_text,
        severity=req.severity,
        is_active=req.is_active
    )
    clear_prompt_cache(norm_bt)
    return {"status": "success", "id": reg_id, "message": "Регламент успешно добавлен"}


@router.put("/kb/regulations/{reg_id}")
async def update_regulation(
    reg_id: int,
    req: RegulationUpdateRequest,
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth),
):
    """Обновляет регламент по ID в изолированной БД тенанта."""
    norm_bt = normalize_business_type(enforce_user_business_type(current_user, business_type))
    store = get_store(norm_bt)
    updated = store.regulations.update_regulation(
        reg_id=reg_id,
        title=req.title,
        rule_text=req.rule_text,
        category=req.category,
        severity=req.severity,
        is_active=req.is_active
    )
    if not updated:
        raise HTTPException(status_code=400, detail="Не удалось обновить регламент")
    clear_prompt_cache(norm_bt)
    return {"status": "success", "message": "Регламент обновлен"}


@router.post("/kb/regulations/{reg_id}/toggle")
async def toggle_regulation(
    reg_id: int,
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth),
):
    """Включает / выключает регламент текущего тенанта."""
    norm_bt = normalize_business_type(enforce_user_business_type(current_user, business_type))
    store = get_store(norm_bt)
    store.regulations.toggle_regulation(reg_id)
    clear_prompt_cache(norm_bt)
    reg = store.regulations.get_regulation(reg_id)
    return {"status": "success", "regulation": reg}


@router.delete("/kb/regulations/{reg_id}")
async def delete_regulation(
    reg_id: int,
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth),
):
    """Удаляет регламент текущего тенанта."""
    norm_bt = normalize_business_type(enforce_user_business_type(current_user, business_type))
    store = get_store(norm_bt)
    store.regulations.delete_regulation(reg_id)
    clear_prompt_cache(norm_bt)
    return {"status": "success", "message": "Регламент удален"}


# ====================================================================
# 3. RAG SEARCH & PLAYGROUND SIMULATION
# ====================================================================

@router.get("/kb/search")
async def test_kb_search(
    query: str,
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth),
):
    """Возвращает результаты поиска в RAG (BM25) строго по текущему тенанту."""
    norm_bt = normalize_business_type(enforce_user_business_type(current_user, business_type))
    chunks = search_kb(query, norm_bt, top_n=5)
    return {"query": query, "business_type": norm_bt, "chunks": chunks}


@router.post("/kb/simulate")
async def simulate_bot_turn(
    req: SimulateDialogRequest,
    current_user: dict = Depends(verify_crm_auth),
):
    """Интерактивная песочница строго в контексте текущего тенанта."""
    norm_bt = normalize_business_type(enforce_user_business_type(current_user, req.business_type))
    session_id = req.session_id or f"sim_{uuid.uuid4().hex[:8]}"
    start_time = time.time()
    
    # 1. Получаем ответ через Unified Dialog Engine
    dialog_res = await process_dialog_turn(
        session_id=session_id,
        user_message=req.message,
        business_type=norm_bt,
        channel="web_simulation"
    )
    latency_ms = int((time.time() - start_time) * 1000)
    
    # 2. Ищем релевантные RAG-чанки
    kb_chunks = search_kb(req.message, norm_bt, top_n=3)
    
    # 3. Подгружаем активные регламенты
    store = get_store(norm_bt)
    active_regulations = store.regulations.list_regulations(norm_bt, active_only=True)
    
    return {
        "session_id": session_id,
        "reply": dialog_res.reply_text,
        "latency_ms": latency_ms,
        "order_created": dialog_res.order_created,
        "order_data": dialog_res.order_data,
        "rag_chunks": kb_chunks,
        "active_rules_count": len(active_regulations)
    }
