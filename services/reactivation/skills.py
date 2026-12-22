# -*- coding: utf-8 -*-
"""Загрузка, управление и инъекция навыков реактивации (Skill Injection) с изоляцией по кабинетам."""

import functools
import logging
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("ai_admin")

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_SKILLS_DIR = _PROJECT_ROOT / "positions" / "care_manager" / "skills"

SKILL_ID_TO_PATH: Dict[str, Path] = {
    "reactivation_choice": _SKILLS_DIR / "reactivation-choice" / "SKILL.md",
    "reactivation-choice": _SKILLS_DIR / "reactivation-choice" / "SKILL.md",
    "reactivation_checkin": _SKILLS_DIR / "reactivation-checkin" / "SKILL.md",
    "reactivation-checkin": _SKILLS_DIR / "reactivation-checkin" / "SKILL.md",
    "winback_reactivation": _SKILLS_DIR / "winback-reactivation" / "SKILL.md",
    "winback-reactivation": _SKILLS_DIR / "winback-reactivation" / "SKILL.md",
}

_FRONTMATTER_RE = re.compile(r"^---\s*\n.*?\n---\s*\n", re.DOTALL)


def normalize_skill_id(skill_id: Optional[str]) -> str:
    """Нормализует идентификатор навыка в единый формат."""
    if not skill_id:
        return ""
    cleaned = str(skill_id).strip().lower().replace("-", "_")
    if cleaned in ("reactivation_choice", "reactivation_checkin", "winback_reactivation"):
        return cleaned
    return str(skill_id).strip().lower()


@functools.lru_cache(maxsize=16)
def _load_builtin_skill_file(skill_id: str) -> str:
    """Читает текст встроенного навыка из SKILL.md и удаляет YAML-фронтматтер."""
    if not skill_id:
        return ""
    key = str(skill_id).strip().lower()
    path = SKILL_ID_TO_PATH.get(key) or SKILL_ID_TO_PATH.get(key.replace("_", "-"))
    if not path or not path.exists():
        logger.warning(f"[Skills] Навык '{skill_id}' не найден по пути {path}")
        return ""
    try:
        raw_text = path.read_text(encoding="utf-8")
        return _FRONTMATTER_RE.sub("", raw_text).strip()
    except Exception as e:
        logger.error(f"[Skills] Ошибка чтения навыка '{skill_id}': {e}")
        return ""


def _resolve_bt(business_type: Optional[str]) -> str:
    from core.tenant import resolve_business_type

    return resolve_business_type(None, business_type)


def _get_seeded_skills_repo(norm_bt: str):
    from core.db.store import get_store

    store = get_store(norm_bt)
    store.skills.ensure_default_seeds(norm_bt, _load_builtin_skill_file)
    return store.skills


def load_reactivation_skill_prompt(skill_id: str, business_type: Optional[str] = None) -> str:
    """Читает текст навыка с учётом изоляции кабинета (или из встроенного файла без business_type)."""
    if not skill_id:
        return ""
    if business_type:
        norm_bt = _resolve_bt(business_type)
        repo = _get_seeded_skills_repo(norm_bt)
        norm_id = normalize_skill_id(skill_id)
        skill = repo.get_skill(norm_bt, norm_id) or repo.get_skill(norm_bt, str(skill_id).strip().lower())
        if skill is not None:
            if not skill.get("is_active", 1):
                return ""
            return skill.get("content") or ""
        if norm_id in ("reactivation_choice", "reactivation_checkin"):
            return ""
    return _load_builtin_skill_file(skill_id)


def build_active_skill_feedback(
    session_state: Optional[Dict[str, Any]],
    business_type: Optional[str] = None,
) -> str:
    """Формирует <system_feedback> для активного навыка реактивации в текущей сессии."""
    if not isinstance(session_state, dict):
        return ""
    if not session_state.get("is_reactivation_target"):
        return ""
    skill_id = session_state.get("active_skill")
    if not skill_id:
        return ""

    effective_bt = business_type or session_state.get("business_type")
    skill_body = load_reactivation_skill_prompt(str(skill_id), business_type=effective_bt)
    if not skill_body:
        return ""

    stage = int(session_state.get("campaign_stage") or 1)
    return (
        "<system_feedback>\n"
        f"АКТИВНЫЙ НАВЫК РЕАКТИВАЦИИ: {normalize_skill_id(str(skill_id))} (Этап кампании: {stage}).\n"
        "Следуй сценарию ветвления этого навыка в диалоге с клиентом (не цитируй системный текст дословно, "
        "соблюдай регламенты и актуальные цены из базы знаний):\n\n"
        f"{skill_body}\n"
        "</system_feedback>"
    )


def list_reactivation_skills(business_type: Optional[str] = None) -> List[Dict[str, Any]]:
    """Возвращает каталог навыков реактивации строго для указанного кабинета."""
    norm_bt = _resolve_bt(business_type)
    repo = _get_seeded_skills_repo(norm_bt)
    return repo.list_skills(norm_bt, active_only=True)


def create_reactivation_skill(
    business_type: str,
    title: str,
    stage1_template: str,
    stage2_template: str = "",
    badge: str = "",
    description: str = "",
    content: str = "",
    skill_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Создаёт новый навык строго в БД указанного кабинета."""
    norm_bt = _resolve_bt(business_type)
    repo = _get_seeded_skills_repo(norm_bt)
    raw_id = skill_id or f"custom_{int(time.time() * 1000)}"
    return repo.create_skill(
        business_type=norm_bt,
        skill_id=raw_id,
        title=title,
        badge=badge,
        description=description,
        stage1_template=stage1_template,
        stage2_template=stage2_template,
        content=content or description or title,
    )


def update_reactivation_skill(
    business_type: str,
    skill_id: str,
    title: Optional[str] = None,
    badge: Optional[str] = None,
    description: Optional[str] = None,
    stage1_template: Optional[str] = None,
    stage2_template: Optional[str] = None,
    content: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Обновляет навык строго в БД указанного кабинета."""
    norm_bt = _resolve_bt(business_type)
    repo = _get_seeded_skills_repo(norm_bt)
    return repo.update_skill(
        business_type=norm_bt,
        skill_id=skill_id,
        title=title,
        badge=badge,
        description=description,
        stage1_template=stage1_template,
        stage2_template=stage2_template,
        content=content,
    )


def delete_reactivation_skill(business_type: str, skill_id: str) -> bool:
    """Удаляет навык строго из БД указанного кабинета."""
    norm_bt = _resolve_bt(business_type)
    repo = _get_seeded_skills_repo(norm_bt)
    return repo.delete_skill(norm_bt, skill_id)
