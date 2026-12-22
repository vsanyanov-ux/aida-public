/**
 * CRM Module: kb.js
 * Управление базой знаний, регламентами ИИ, RAG-инспектором и песочницей тестирования
 */

let allRegulations = [];
let currentFilter = 'all';
let currentLoadedFile = null;
let currentPersonaFile = null;
let playgroundSessionId = null;

// ====================================================================
// SUB-TAB NAVIGATION & INITIALIZATION
// ====================================================================
function initKbSection() {
    const activeTab = document.querySelector('#kbSubTabs .sub-tab.active');
    const subTabName = activeTab?.dataset?.subtab || 'persona';
    const businessType = getEffectiveBusinessType();
    if (subTabName === 'persona') {
        loadPersonaPrompt(businessType);
    } else if (subTabName === 'regulations') {
        fetchRegulations(businessType);
    } else if (subTabName === 'files') {
        loadKbFiles(businessType);
    } else if (subTabName === 'skills') {
        fetchKbSkills(businessType);
    }
}

function switchKbSubTab(subTabName, btnEl) {
    document.querySelectorAll('#kbSubTabs .sub-tab').forEach(b => b.classList.remove('active'));
    document.querySelectorAll('.kb-subtab-content').forEach(pane => {
        pane.classList.remove('active');
        pane.style.display = 'none';
    });

    if (btnEl) btnEl.classList.add('active');
    const targetPane = document.getElementById(`kb-subtab-${subTabName}`);
    if (targetPane) {
        targetPane.classList.add('active');
        targetPane.style.display = 'block';
    }

    const businessType = getEffectiveBusinessType();

    if (subTabName === 'persona') {
        loadPersonaPrompt(businessType);
    } else if (subTabName === 'regulations') {
        fetchRegulations(businessType);
    } else if (subTabName === 'skills') {
        fetchKbSkills(businessType);
    } else if (subTabName === 'files') {
        loadKbFiles(businessType);
    }
}

// ====================================================================
// 0. PERSONA & STYLE (SYSTEM PROMPT)
// ====================================================================
async function loadPersonaPrompt(businessType) {
    businessType = businessType || getEffectiveBusinessType();
    const editor = document.getElementById('kb-persona-editor');
    const filenameBadge = document.getElementById('kb-persona-filename');
    const sizeBadge = document.getElementById('kb-persona-size');
    if (!editor || !filenameBadge) return;

    filenameBadge.textContent = 'Загрузка системного промпта...';
    editor.value = '';

    try {
        const listRes = await fetch(`/api/kb/files?business_type=${businessType}`);
        if (!listRes.ok) throw new Error('Не удалось загрузить список промптов');
        const files = await listRes.json();
        const promptFile = files.find(f => f.is_prompt);
        if (!promptFile) {
            filenameBadge.textContent = 'Системный промпт не найден';
            if (sizeBadge) sizeBadge.textContent = '';
            return;
        }

        const res = await fetch(`/api/kb/file?filename=${encodeURIComponent(promptFile.filename)}&is_prompt=true&business_type=${businessType}`);
        if (!res.ok) throw new Error('Не удалось прочитать системный промпт');
        const data = await res.json();

        currentPersonaFile = {
            filename: data.filename,
            originalContent: data.content
        };
        filenameBadge.textContent = `${data.filename} (Системный промпт)`;
        if (sizeBadge) sizeBadge.textContent = `${data.content.length} симв.`;
        editor.value = data.content;
    } catch (e) {
        filenameBadge.textContent = 'Ошибка загрузки';
        showToast(e.message, 'error');
    }
}

function reloadPersonaPrompt() {
    if (currentPersonaFile) {
        const editor = document.getElementById('kb-persona-editor');
        if (editor) editor.value = currentPersonaFile.originalContent || '';
        showToast('Изменения сброшены');
    } else {
        loadPersonaPrompt();
    }
}

async function savePersonaPrompt() {
    if (!currentPersonaFile) {
        showToast('Системный промпт не загружен', 'error');
        return;
    }
    const editor = document.getElementById('kb-persona-editor');
    const saveBtn = document.getElementById('kb-save-persona-btn');
    const businessType = getEffectiveBusinessType();
    const newContent = editor.value;

    saveBtn.disabled = true;
    saveBtn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Сохранение...';
    try {
        const res = await fetch('/api/kb/file', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                filename: currentPersonaFile.filename,
                content: newContent,
                is_prompt: true,
                business_type: businessType
            })
        });
        if (!res.ok) throw new Error('Ошибка сохранения системного промпта');
        const result = await res.json();
        currentPersonaFile.originalContent = newContent;
        const sizeBadge = document.getElementById('kb-persona-size');
        if (sizeBadge) sizeBadge.textContent = `${newContent.length} симв.`;
        showToast(result.message || 'Личность и стиль сохранены!');
    } catch (e) {
        showToast(e.message, 'error');
    } finally {
        saveBtn.disabled = false;
        saveBtn.innerHTML = '<i class="fas fa-save"></i> Сохранить личность и стиль';
    }
}

function toggleKbRagPanel() {
    const panel = document.getElementById('kb-rag-panel');
    const btn = document.getElementById('kb-rag-toggle-btn');
    if (!panel) return;
    const isHidden = panel.style.display === 'none' || !panel.style.display;
    panel.style.display = isHidden ? 'block' : 'none';
    if (btn) btn.classList.toggle('active', isHidden);
    if (isHidden) {
        const input = document.getElementById('kb-rag-input');
        if (input) input.focus();
    }
}

function togglePlaygroundDebug() {
    const layout = document.getElementById('kb-playground-layout');
    const btn = document.getElementById('kb-xray-toggle-btn');
    if (!layout) return;
    const isOff = layout.classList.toggle('debug-off');
    if (btn) btn.classList.toggle('active', !isOff);
}

function getEffectiveBusinessType() {
    if (window.currentUser && window.currentUser.business_type) {
        return window.currentUser.business_type;
    }
    if (window.currentUser?.ui_config?.slug) {
        return window.currentUser.ui_config.slug;
    }
    const username = (window.currentUser?.username || '').toLowerCase();
    if (username === 'test' || username.startsWith('test_') || username.includes('alexandra')) return 'test';
    if (username.includes('forma') || username.includes('potapova')) return 'forma';
    if (username.includes('gladkaya') || username.includes('myata')) return 'gladkaya';
    return 'gladkaya';
}

// ====================================================================
// 1. REGULATIONS & GUARDRAILS LOGIC
// ====================================================================
async function fetchRegulations(businessType) {
    businessType = businessType || getEffectiveBusinessType();
    const grid = document.getElementById('kb-regulations-grid');
    if (!grid) return;

    try {
        const res = await fetch(`/api/kb/regulations?business_type=${businessType}`);
        if (!res.ok) throw new Error('Ошибка загрузки регламентов');
        allRegulations = await res.json();
        updateRegulationCounters();
        renderRegulationsGrid();
    } catch (e) {
        grid.innerHTML = `
            <div style="grid-column: 1 / -1; text-align: center; color: #ef4444; padding: 2rem;">
                <i class="fas fa-exclamation-circle" style="font-size: 24px; margin-bottom: 8px;"></i>
                <p>${e.message}</p>
            </div>
        `;
    }
}

function updateRegulationCounters() {
    const all = allRegulations.length;
    const sop = allRegulations.filter(r => r.category === 'sop').length;
    const critical = allRegulations.filter(r => r.category === 'prohibition').length;
    const booking = allRegulations.filter(r => r.category === 'booking').length;
    const promo = allRegulations.filter(r => r.category === 'promo').length;

    const setVal = (id, val) => {
        const el = document.getElementById(id);
        if (el) el.textContent = val;
    };
    setVal('kb-count-all', all);
    setVal('kb-count-sop', sop);
    setVal('kb-count-critical', critical);
    setVal('kb-count-booking', booking);
    setVal('kb-count-promo', promo);

    const sopChip = document.getElementById('kb-chip-sop');
    if (sopChip) {
        sopChip.style.display = sop > 0 ? '' : 'none';
        if (sop === 0 && currentFilter === 'sop') {
            currentFilter = 'all';
            const allChip = document.querySelector('.kb-filter-chips .kb-chip');
            if (allChip) allChip.classList.add('active');
        }
    }
}

function filterRegulations(filter, btnEl) {
    currentFilter = filter;
    document.querySelectorAll('.kb-filter-chips .kb-chip').forEach(c => c.classList.remove('active'));
    if (btnEl) btnEl.classList.add('active');
    renderRegulationsGrid();
}

function renderRegulationsGrid() {
    const grid = document.getElementById('kb-regulations-grid');
    if (!grid) return;

    let list = allRegulations;
    if (currentFilter === 'sop') {
        list = list.filter(r => r.category === 'sop');
    } else if (currentFilter === 'critical') {
        list = list.filter(r => r.category === 'prohibition');
    } else if (currentFilter === 'booking') {
        list = list.filter(r => r.category === 'booking');
    } else if (currentFilter === 'promo') {
        list = list.filter(r => r.category === 'promo');
    }

    if (list.length === 0) {
        grid.innerHTML = `
            <div style="grid-column: 1 / -1; text-align: center; color: var(--text-muted); padding: 3rem;">
                <i class="fas fa-clipboard-check" style="font-size: 32px; opacity: 0.5; margin-bottom: 10px;"></i>
                <p>Нет регламентов в данной категории</p>
            </div>
        `;
        return;
    }

    grid.innerHTML = list.map(r => {
        const isActive = r.is_active === 1;
        const severityClass = r.category === 'sop' ? 'badge-sop' : (r.category === 'promo' ? 'badge-warning' : (r.severity === 'critical' ? 'badge-critical' : (r.severity === 'warning' ? 'badge-warning' : 'badge-info')));
        const severityLabel = r.category === 'sop' ? '🎯 SOP Скрипт' : (r.category === 'promo' ? '🔥 Акция' : (r.severity === 'critical' ? '🛑 Запрет' : (r.severity === 'warning' ? '⚠️ Важно' : 'ℹ️ Стиль')));
        
        let catIcon = 'fa-shield-alt';
        if (r.category === 'sop') catIcon = 'fa-route';
        else if (r.category === 'booking') catIcon = 'fa-calendar-check';
        else if (r.category === 'promo') catIcon = 'fa-fire';
        else if (r.category === 'care') catIcon = 'fa-pump-soap';
        else if (r.category === 'tov') catIcon = 'fa-comment-dots';

        return `
            <div class="kb-rule-card ${isActive ? 'active' : 'inactive'}">
                <div class="kb-rule-card-header">
                    <div class="kb-rule-title-group">
                        <div class="kb-rule-icon"><i class="fas ${catIcon}"></i></div>
                        <div>
                            <div class="kb-rule-title">${escapeHtml(r.title)}</div>
                            <span class="kb-badge ${severityClass}">${severityLabel}</span>
                        </div>
                    </div>
                    <label class="kb-switch" title="${isActive ? 'Отключить правило' : 'Включить правило'}">
                        <input type="checkbox" ${isActive ? 'checked' : ''} onchange="toggleRegulationStatus(${r.id})">
                        <span class="kb-slider"></span>
                    </label>
                </div>
                <div class="kb-rule-body">
                    ${r.category === 'sop' ? renderSopCardBody(r.rule_text) : escapeHtml(r.rule_text)}
                </div>
                <div class="kb-rule-footer">
                    <span class="kb-rule-status">${isActive ? '✅ Влияет на ИИ' : '⏸️ Отключено'}</span>
                    <div class="kb-rule-actions">
                        <button class="btn-icon-rule" onclick="editRegulation(${r.id})" title="Редактировать">
                            <i class="fas fa-edit"></i>
                        </button>
                        <button class="btn-icon-rule delete" onclick="deleteRegulation(${r.id})" title="Удалить">
                            <i class="fas fa-trash-alt"></i>
                        </button>
                    </div>
                </div>
            </div>
        `;
    }).join('');
}

function parseSopSteps(text) {
    if (!text) return [];
    // Пытаемся разбить по шаблону "1. ...", "2. ...", или по переносам строк
    const regex = /(?:^|\n)\s*(\d+)[\.\)]\s*([^\n]+(?:\n(?!\s*\d+[\.\)]).*)*)/g;
    let match;
    const steps = [];
    while ((match = regex.exec(text)) !== null) {
        steps.push(match[2].trim());
    }
    if (steps.length === 0) {
        // Если нумерации не было, бьем по непустым строкам
        return text.split('\n').map(s => s.trim()).filter(Boolean);
    }
    return steps;
}

function renderSopCardBody(ruleText) {
    const steps = parseSopSteps(ruleText);
    if (!steps || steps.length === 0) {
        return escapeHtml(ruleText);
    }
    return `
        <div class="kb-sop-steps-card">
            ${steps.map((step, idx) => `
                <div class="kb-sop-step-item">
                    <span class="kb-sop-step-badge">Шаг ${idx + 1}</span>
                    <span class="kb-sop-step-text">${escapeHtml(step)}</span>
                </div>
            `).join('')}
        </div>
    `;
}

// ====================================================================
// SOP STEP PILLS IN MODAL
// ====================================================================
let currentSopSteps = [];

function renderSopStepsInModal() {
    const listEl = document.getElementById('kbSopStepsList');
    if (!listEl) return;
    if (currentSopSteps.length === 0) {
        currentSopSteps = [
            'КВАЛИФИКАЦИЯ: уточнить жалобу и проверить состояние барьера кожи (стянутость, шелушение).',
            'ПРЕЗЕНТАЦИЯ: предложить процедуру (от 3 500 ₽) и объяснить пользу без реабилитации.',
            'ВЫБОР БЕЗ ВЫБОРА: предложить 2 конкретных слота на выбор (например: чт 11:30 или сб 14:00).',
            'ФИКСАЦИЯ: зафиксировать контакты и дать памятку подготовки к процедуре.'
        ];
    }

    listEl.innerHTML = currentSopSteps.map((stepText, idx) => `
        <div class="sop-step-pill-row" data-step-idx="${idx}">
            <div class="sop-pill-header">Шаг ${idx + 1}</div>
            <textarea class="sop-pill-textarea" rows="2" placeholder="Что делается на этом шаге..." oninput="updateSopStep(${idx}, this.value)">${escapeHtml(stepText)}</textarea>
            <button type="button" class="btn-remove-step" onclick="removeSopStep(${idx})" title="Удалить шаг" ${currentSopSteps.length <= 1 ? 'disabled style="opacity:0.3;cursor:not-allowed;"' : ''}>
                <i class="fas fa-times"></i>
            </button>
        </div>
    `).join('');
}

function addSopStep(text = '') {
    currentSopSteps.push(text);
    renderSopStepsInModal();
    // Scroll to bottom
    const listEl = document.getElementById('kbSopStepsList');
    if (listEl) listEl.scrollTop = listEl.scrollHeight;
}

function removeSopStep(idx) {
    if (currentSopSteps.length <= 1) return;
    currentSopSteps.splice(idx, 1);
    renderSopStepsInModal();
}

function updateSopStep(idx, val) {
    currentSopSteps[idx] = val;
}

function getCompiledSopText() {
    return currentSopSteps
        .map(s => s.trim())
        .filter(Boolean)
        .map((s, idx) => `${idx + 1}. ${s}`)
        .join('\n');
}

async function toggleRegulationStatus(regId) {
    const businessType = getEffectiveBusinessType();
    try {
        const res = await fetch(`/api/kb/regulations/${regId}/toggle?business_type=${businessType}`, {
            method: 'POST'
        });
        if (!res.ok) throw new Error('Не удалось изменить статус правила');
        const data = await res.json();
        showToast(`Правило «${data.regulation.title}» ${data.regulation.is_active ? 'включено' : 'отключено'}`);
        fetchRegulations(businessType);
    } catch (e) {
        showToast(e.message, 'error');
        fetchRegulations(businessType);
    }
}

function handleKbCategoryChange(cat) {
    const nameInput = document.getElementById('kbRegName');
    const standardContainer = document.getElementById('kbStandardRuleContainer');
    const sopContainer = document.getElementById('kbSopStepsContainer');
    const severityInput = document.getElementById('kbRegSeverity');
    
    if (cat === 'sop') {
        if (!nameInput.value) nameInput.placeholder = 'Например: SOP: Запись на пилинг';
        if (sopContainer) sopContainer.style.display = 'block';
        if (standardContainer) standardContainer.style.display = 'none';
        severityInput.value = 'warning';
        renderSopStepsInModal();
    } else {
        if (sopContainer) sopContainer.style.display = 'none';
        if (standardContainer) standardContainer.style.display = 'block';
        const textInput = document.getElementById('kbRegRuleText');
        if (cat === 'prohibition') {
            if (!nameInput.value) nameInput.placeholder = 'Например: Запрет ретинола при беременности';
            if (textInput) textInput.placeholder = 'Опишите строгий запрет: что категорически запрещено предлагать клиенту...';
            severityInput.value = 'critical';
        } else if (cat === 'booking') {
            if (!nameInput.value) nameInput.placeholder = 'Например: Горизонт записи на 6 месяцев';
            if (textInput) textInput.placeholder = 'Опишите правило работы с календарем, датами и слотами...';
            severityInput.value = 'warning';
        } else {
            if (textInput) textInput.placeholder = 'Опишите правило понятным языком: как реагировать и что отвечать клиенту...';
        }
    }
}

function openCreateRegulationModal() {
    document.getElementById('kbRegId').value = '';
    document.getElementById('kbRegModalTitle').textContent = 'Новое правило / акция';
    document.getElementById('kbRegName').value = '';
    document.getElementById('kbRegRuleText').value = '';
    document.getElementById('kbRegCategory').value = 'prohibition';
    document.getElementById('kbRegSeverity').value = 'critical';
    currentSopSteps = [];
    handleKbCategoryChange('prohibition');
    document.getElementById('kbRegulationModal').classList.add('active');
}

function editRegulation(regId) {
    const reg = allRegulations.find(r => r.id === regId);
    if (!reg) return;

    const allowedCategories = ['prohibition', 'booking', 'promo', 'sop'];
    const effectiveCategory = allowedCategories.includes(reg.category) ? reg.category : 'prohibition';

    document.getElementById('kbRegId').value = reg.id;
    document.getElementById('kbRegModalTitle').textContent = effectiveCategory === 'sop' ? 'Редактирование SOP сценария' : (effectiveCategory === 'promo' ? 'Редактирование акции' : 'Редактирование ограничения');
    document.getElementById('kbRegName').value = reg.title;
    document.getElementById('kbRegRuleText').value = reg.rule_text;
    document.getElementById('kbRegCategory').value = effectiveCategory;
    document.getElementById('kbRegSeverity').value = reg.severity;

    if (effectiveCategory === 'sop') {
        currentSopSteps = parseSopSteps(reg.rule_text);
        if (currentSopSteps.length === 0 && reg.rule_text) {
            currentSopSteps = [reg.rule_text];
        }
    } else {
        currentSopSteps = [];
    }

    handleKbCategoryChange(effectiveCategory);
    document.getElementById('kbRegulationModal').classList.add('active');
}

function closeKbRegulationModal() {
    document.getElementById('kbRegulationModal').classList.remove('active');
}

async function handleSaveRegulation(e) {
    e.preventDefault();
    const businessType = getEffectiveBusinessType();
    const regId = document.getElementById('kbRegId').value;
    const title = document.getElementById('kbRegName').value.trim();
    const category = document.getElementById('kbRegCategory').value;
    const severity = document.getElementById('kbRegSeverity').value;

    let rule_text = '';
    if (category === 'sop') {
        rule_text = getCompiledSopText();
    } else {
        rule_text = document.getElementById('kbRegRuleText').value.trim();
    }

    if (!title || !rule_text) {
        showToast('Заполните название и содержание шагов регламента', 'error');
        return;
    }

    try {
        let res;
        if (regId) {
            // Update
            res = await fetch(`/api/kb/regulations/${regId}?business_type=${businessType}`, {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ title, rule_text, category, severity })
            });
        } else {
            // Create
            res = await fetch('/api/kb/regulations', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ business_type: businessType, title, rule_text, category, severity, is_active: 1 })
            });
        }

        if (!res.ok) throw new Error('Ошибка сохранения регламента');
        closeKbRegulationModal();
        showToast('Регламент успешно сохранен');
        fetchRegulations(businessType);
    } catch (err) {
        showToast(err.message, 'error');
    }
}

async function deleteRegulation(regId) {
    const reg = allRegulations.find(r => r.id === regId);
    if (!reg) return;
    if (!confirm(`Удалить регламент «${reg.title}»?`)) return;

    const businessType = getEffectiveBusinessType();
    try {
        const res = await fetch(`/api/kb/regulations/${regId}?business_type=${businessType}`, {
            method: 'DELETE'
        });
        if (!res.ok) throw new Error('Ошибка удаления регламента');
        showToast('Регламент удален');
        fetchRegulations(businessType);
    } catch (e) {
        showToast(e.message, 'error');
    }
}

// ====================================================================
// 2. KNOWLEDGE BASE FILES & EDITOR LOGIC
// ====================================================================
async function loadKbFiles(businessType) {
    businessType = businessType || getEffectiveBusinessType();
    const listEl = document.getElementById('kb-files-list');
    if (!listEl) return;

    listEl.innerHTML = '<div style="padding: 1rem; color: var(--text-muted); font-size: 13px;">Загрузка списка...</div>';

    try {
        const res = await fetch(`/api/kb/files?business_type=${businessType}`);
        if (!res.ok) throw new Error('Не удалось загрузить файлы базы знаний');
        const allFiles = await res.json();
        const files = allFiles.filter(f => !f.is_prompt);

        if (files.length === 0) {
            listEl.innerHTML = '<div style="padding: 1rem; color: var(--text-muted); font-size: 13px;">Файлы базы знаний не найдены</div>';
            return;
        }

        listEl.innerHTML = files.map((f, idx) => {
            const kbSize = (f.size / 1024).toFixed(1) + ' КБ';
            const icon = f.is_prompt ? 'fa-cog' : 'fa-file-alt';
            return `
                <div class="kb-file-item ${idx === 0 ? 'selected' : ''}" onclick="selectKbFile('${escapeHtml(f.filename)}', ${f.is_prompt}, this)">
                    <div class="kb-file-item-icon"><i class="fas ${icon}"></i></div>
                    <div class="kb-file-item-info">
                        <div class="kb-file-item-name">${escapeHtml(f.display_name)}</div>
                        <div class="kb-file-item-size">${kbSize}</div>
                    </div>
                </div>
            `;
        }).join('');

        // Автоматически выбираем первый файл
        if (files.length > 0) {
            selectKbFile(files[0].filename, files[0].is_prompt);
        }
    } catch (e) {
        listEl.innerHTML = `<div style="padding: 1rem; color: #ef4444; font-size: 13px;">${e.message}</div>`;
    }
}

async function selectKbFile(filename, isPrompt, el) {
    if (el) {
        document.querySelectorAll('.kb-file-item').forEach(item => item.classList.remove('selected'));
        el.classList.add('selected');
    }

    const businessType = getEffectiveBusinessType();
    const editor = document.getElementById('kb-file-editor');
    const filenameBadge = document.getElementById('kb-current-filename');
    const sizeBadge = document.getElementById('kb-current-file-size');

    filenameBadge.textContent = 'Загрузка...';
    editor.value = '';

    try {
        const res = await fetch(`/api/kb/file?filename=${encodeURIComponent(filename)}&is_prompt=${isPrompt}&business_type=${businessType}`);
        if (!res.ok) throw new Error('Не удалось прочитать файл');
        const data = await res.json();

        currentLoadedFile = {
            filename: data.filename,
            is_prompt: data.is_prompt,
            originalContent: data.content
        };

        filenameBadge.textContent = data.filename + (data.is_prompt ? ' (Системный промпт)' : ' (База знаний)');
        sizeBadge.textContent = `${data.content.length} симв.`;
        editor.value = data.content;
    } catch (e) {
        filenameBadge.textContent = 'Ошибка загрузки';
        showToast(e.message, 'error');
    }
}

function reloadCurrentKbFile() {
    if (currentLoadedFile) {
        selectKbFile(currentLoadedFile.filename, currentLoadedFile.is_prompt);
        showToast('Изменения сброшены');
    }
}

async function saveCurrentKbFile() {
    if (!currentLoadedFile) {
        showToast('Файл не выбран', 'error');
        return;
    }

    const editor = document.getElementById('kb-file-editor');
    const newContent = editor.value;
    const businessType = getEffectiveBusinessType();
    const saveBtn = document.getElementById('kb-save-file-btn');

    saveBtn.disabled = true;
    saveBtn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Сохранение и индексация...';

    try {
        const res = await fetch('/api/kb/file', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                filename: currentLoadedFile.filename,
                content: newContent,
                is_prompt: currentLoadedFile.is_prompt,
                business_type: businessType
            })
        });

        if (!res.ok) throw new Error('Ошибка записи файла');
        const result = await res.json();
        currentLoadedFile.originalContent = newContent;
        showToast(result.message || 'Файл успешно сохранен и переиндексирован!');
    } catch (e) {
        showToast(e.message, 'error');
    } finally {
        saveBtn.disabled = false;
        saveBtn.innerHTML = '<i class="fas fa-save"></i> Сохранить и переиндексировать RAG';
    }
}

// ====================================================================
// 3. RAG INSPECTOR (BM25 SEARCH)
// ====================================================================
async function runRagSearch() {
    const input = document.getElementById('kb-rag-input');
    const query = (input?.value || '').trim();
    const resultsContainer = document.getElementById('kb-rag-results');
    if (!query) {
        showToast('Введите текст запроса для поиска', 'error');
        return;
    }

    const businessType = getEffectiveBusinessType();
    resultsContainer.innerHTML = '<div style="padding: 2rem; text-align: center; color: var(--text-muted);"><i class="fas fa-spinner fa-spin"></i> Выполняется BM25 поиск...</div>';

    try {
        const res = await fetch(`/api/kb/search?query=${encodeURIComponent(query)}&business_type=${businessType}`);
        if (!res.ok) throw new Error('Ошибка RAG-поиска');
        const data = await res.json();
        const chunks = data.chunks || [];

        if (chunks.length === 0) {
            resultsContainer.innerHTML = `
                <div class="kb-rag-empty">
                    По запросу «${escapeHtml(query)}» совпадений в базе знаний не найдено.
                </div>
            `;
            return;
        }

        resultsContainer.innerHTML = chunks.map((c, idx) => {
            const score = typeof c.score === 'number' ? c.score.toFixed(2) : (c.score || '—');
            const source = c.source || 'База знаний';
            return `
                <div class="kb-rag-chunk-card">
                    <div class="kb-rag-chunk-header">
                        <span class="kb-rag-rank">#${idx + 1} Совпадение</span>
                        <span class="kb-rag-source"><i class="fas fa-file-alt"></i> ${escapeHtml(source)}</span>
                        <span class="kb-rag-score">BM25 Score: <strong>${score}</strong></span>
                    </div>
                    <div class="kb-rag-chunk-text">
                        ${escapeHtml(c.text)}
                    </div>
                </div>
            `;
        }).join('');
    } catch (e) {
        resultsContainer.innerHTML = `<div style="color: #ef4444; padding: 1.5rem; text-align: center;">${e.message}</div>`;
    }
}

// ====================================================================
// 4. INTERACTIVE PLAYGROUND (SIMULATION)
// ====================================================================
async function sendPlaygroundMessage() {
    const input = document.getElementById('kb-chat-input');
    const text = (input?.value || '').trim();
    if (!text) return;

    input.value = '';
    const messagesBody = document.getElementById('kb-chat-messages');

    // Add user bubble
    const userBubble = document.createElement('div');
    userBubble.className = 'kb-chat-bubble user';
    userBubble.textContent = text;
    messagesBody.appendChild(userBubble);
    messagesBody.scrollTop = messagesBody.scrollHeight;

    // Loading bot bubble
    const botBubble = document.createElement('div');
    botBubble.className = 'kb-chat-bubble bot';
    botBubble.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Кира думает...';
    messagesBody.appendChild(botBubble);
    messagesBody.scrollTop = messagesBody.scrollHeight;

    const businessType = getEffectiveBusinessType();
    if (!playgroundSessionId) {
        playgroundSessionId = 'sim_' + Math.random().toString(36).substring(2, 9);
    }

    try {
        const res = await fetch('/api/kb/simulate', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                message: text,
                business_type: businessType,
                session_id: playgroundSessionId
            })
        });

        if (!res.ok) throw new Error('Ошибка генерации ответа');
        const data = await res.json();

        // Render bot answer
        botBubble.textContent = data.reply || 'Нет ответа';
        messagesBody.scrollTop = messagesBody.scrollHeight;

        // Update live metrics pane
        document.getElementById('sim-metric-latency').textContent = `${data.latency_ms} мс`;
        document.getElementById('sim-metric-rules').textContent = data.active_rules_count || '0';
        document.getElementById('sim-metric-order').textContent = data.order_created ? '✅ Да' : '—';

        // Render RAG chunks in inspector
        const chunksContainer = document.getElementById('kb-sim-rag-chunks');
        if (chunksContainer) {
            if (data.rag_chunks && data.rag_chunks.length > 0) {
                chunksContainer.innerHTML = data.rag_chunks.map((c, i) => `
                    <div class="sim-chunk-item">
                        <strong>#${i + 1} (${c.source || 'БЗ'}):</strong> ${escapeHtml(c.text.substring(0, 140))}...
                    </div>
                `).join('');
            } else {
                chunksContainer.innerHTML = '<div class="text-muted" style="font-size: 12px;">Прямой ответ без RAG</div>';
            }
        }
    } catch (e) {
        botBubble.innerHTML = `<span style="color: #ef4444;">Ошибка: ${e.message}</span>`;
    }
}

function resetPlaygroundChat() {
    playgroundSessionId = 'sim_' + Math.random().toString(36).substring(2, 9);
    const messagesBody = document.getElementById('kb-chat-messages');
    if (messagesBody) {
        messagesBody.innerHTML = `
            <div class="kb-chat-bubble bot">
                Сессия очищена. Напишите любой запрос, чтобы проверить соблюдение регламентов!
            </div>
        `;
    }
    const chunksContainer = document.getElementById('kb-sim-rag-chunks');
    if (chunksContainer) {
        chunksContainer.innerHTML = '<div class="text-muted" style="font-size: 12px;">Фрагменты появятся после отправки сообщения</div>';
    }
    document.getElementById('sim-metric-latency').textContent = '—';
    document.getElementById('sim-metric-rules').textContent = '—';
    document.getElementById('sim-metric-order').textContent = '—';
    showToast('История песочницы очищена');
}

// Utility
function escapeHtml(str) {
    if (!str) return '';
    return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
}

// ====================================================================
// 5. REACTIVATION SKILLS CATALOG (PER-CABINET CRUD)
// ====================================================================
let cachedKbSkills = [];

async function fetchKbSkills(businessType) {
    businessType = businessType || getEffectiveBusinessType();
    const grid = document.getElementById('kb-skills-grid');
    if (!grid) return;
    try {
        const res = await fetch(`/api/reactivation/skills?business_type=${encodeURIComponent(businessType)}`);
        if (!res.ok) throw new Error('Ошибка загрузки навыков');
        const data = await res.json();
        cachedKbSkills = Array.isArray(data.skills) ? data.skills : [];
        window.__cachedReactivationSkills = cachedKbSkills;
        renderKbSkillsGrid();
    } catch (e) {
        grid.innerHTML = `<div style="grid-column: 1 / -1; color: #f87171; padding: 1.5rem;">${escapeHtml(e.message)}</div>`;
    }
}

function renderKbSkillsGrid() {
    const grid = document.getElementById('kb-skills-grid');
    if (!grid) return;
    if (!cachedKbSkills.length) {
        grid.innerHTML = '<div style="grid-column: 1 / -1; color: var(--text-muted); padding: 2rem; text-align: center;">Навыки не найдены. Нажмите «Добавить навык», чтобы создать первый сценарий для этого кабинета.</div>';
        return;
    }
    grid.innerHTML = cachedKbSkills.map(skill => `
        <div class="kb-reg-card" style="display: flex; flex-direction: column; justify-content: space-between; gap: 0.75rem;">
            <div>
                <div style="display: flex; align-items: center; justify-content: space-between; gap: 0.5rem; margin-bottom: 0.5rem;">
                    <span class="kb-reg-badge" style="background: rgba(168, 85, 247, 0.18); color: #d8b4fe; border: 1px solid rgba(168, 85, 247, 0.35);">
                        <i class="fas fa-bolt"></i> ${escapeHtml(skill.badge || skill.id)}
                    </span>
                    <div style="display: flex; align-items: center; gap: 0.35rem;">
                        <code style="font-size: 11px; color: var(--text-muted);">${escapeHtml(skill.id)}</code>
                        <button class="btn-icon-rule" onclick="openEditSkillModal('${escapeHtml(skill.id)}')" title="Редактировать навык">
                            <i class="fas fa-edit"></i>
                        </button>
                        <button class="btn-icon-rule delete" onclick="deleteKbSkill('${escapeHtml(skill.id)}')" title="Удалить навык">
                            <i class="fas fa-trash-alt"></i>
                        </button>
                    </div>
                </div>
                <h4 style="margin: 0 0 0.4rem 0; font-size: 15px;">${escapeHtml(skill.title)}</h4>
                <p style="margin: 0 0 0.75rem 0; font-size: 13px; color: var(--text-muted); line-height: 1.45;">${escapeHtml(skill.description || '')}</p>
                <div style="background: rgba(15, 23, 42, 0.55); border: 1px solid var(--border-color); border-radius: 8px; padding: 0.65rem; font-size: 12px; margin-bottom: 0.5rem;">
                    <div style="font-weight: 600; color: #93c5fd; margin-bottom: 0.25rem;">Этап 1 (Старт):</div>
                    <div style="white-space: pre-wrap; color: var(--text-secondary);">${escapeHtml(skill.stage1_template || '')}</div>
                </div>
                ${skill.stage2_template ? `
                <div style="background: rgba(15, 23, 42, 0.55); border: 1px solid var(--border-color); border-radius: 8px; padding: 0.65rem; font-size: 12px;">
                    <div style="font-weight: 600; color: #34d399; margin-bottom: 0.25rem;">Этап 2 (Дожим молчунов):</div>
                    <div style="white-space: pre-wrap; color: var(--text-secondary);">${escapeHtml(skill.stage2_template)}</div>
                </div>` : ''}
            </div>
            <button class="btn-primary" style="width: 100%; justify-content: center;" onclick="applySkillInReactivator('${escapeHtml(skill.id)}')">
                <i class="fas fa-paper-plane"></i> Использовать в пульте рассылки
            </button>
        </div>
    `).join('');
}

function openCreateSkillModal() {
    document.getElementById('kbSkillModalTitle').textContent = 'Новый навык ИИ';
    document.getElementById('kbSkillEditId').value = '';
    document.getElementById('kbSkillTitle').value = '';
    document.getElementById('kbSkillBadge').value = '';
    document.getElementById('kbSkillDescription').value = '';
    document.getElementById('kbSkillStage1').value = '';
    document.getElementById('kbSkillStage2').value = '';
    document.getElementById('kbSkillContent').value = '';
    document.getElementById('kbSkillModal').classList.add('active');
}

function openEditSkillModal(skillId) {
    const skill = cachedKbSkills.find(s => s.id === skillId);
    if (!skill) return;
    document.getElementById('kbSkillModalTitle').textContent = 'Редактировать навык ИИ';
    document.getElementById('kbSkillEditId').value = skill.id;
    document.getElementById('kbSkillTitle').value = skill.title || '';
    document.getElementById('kbSkillBadge').value = skill.badge || '';
    document.getElementById('kbSkillDescription').value = skill.description || '';
    document.getElementById('kbSkillStage1').value = skill.stage1_template || '';
    document.getElementById('kbSkillStage2').value = skill.stage2_template || '';
    document.getElementById('kbSkillContent').value = skill.content || '';
    document.getElementById('kbSkillModal').classList.add('active');
}

function closeKbSkillModal() {
    const modal = document.getElementById('kbSkillModal');
    if (modal) modal.classList.remove('active');
}

async function handleSaveSkill(e) {
    e.preventDefault();
    const businessType = getEffectiveBusinessType();
    const editId = document.getElementById('kbSkillEditId').value.trim();
    const payload = {
        business_type: businessType,
        title: document.getElementById('kbSkillTitle').value.trim(),
        badge: document.getElementById('kbSkillBadge').value.trim(),
        description: document.getElementById('kbSkillDescription').value.trim(),
        stage1_template: document.getElementById('kbSkillStage1').value.trim(),
        stage2_template: document.getElementById('kbSkillStage2').value.trim(),
        content: document.getElementById('kbSkillContent').value.trim()
    };

    if (!payload.title || !payload.stage1_template) {
        showToast('Заполните название и шаблон Этапа 1', 'error');
        return;
    }

    try {
        const url = editId
            ? `/api/reactivation/skills/${encodeURIComponent(editId)}?business_type=${encodeURIComponent(businessType)}`
            : '/api/reactivation/skills';
        const res = await fetch(url, {
            method: editId ? 'PUT' : 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
        if (!res.ok) {
            const errData = await res.json().catch(() => ({}));
            throw new Error(errData.detail || 'Ошибка сохранения навыка');
        }
        closeKbSkillModal();
        showToast(editId ? 'Навык обновлён' : 'Навык добавлен в кабинет');
        await fetchKbSkills(businessType);
        if (typeof fetchReactivatorSkills === 'function') {
            fetchReactivatorSkills();
        }
    } catch (err) {
        showToast(err.message, 'error');
    }
}

async function deleteKbSkill(skillId) {
    const skill = cachedKbSkills.find(s => s.id === skillId);
    const title = skill ? skill.title : skillId;
    if (!confirm(`Удалить навык «${title}» из этого кабинета?`)) return;

    const businessType = getEffectiveBusinessType();
    try {
        const res = await fetch(`/api/reactivation/skills/${encodeURIComponent(skillId)}?business_type=${encodeURIComponent(businessType)}`, {
            method: 'DELETE'
        });
        if (!res.ok) throw new Error('Ошибка удаления навыка');
        showToast('Навык удалён из кабинета');
        await fetchKbSkills(businessType);
        if (typeof fetchReactivatorSkills === 'function') {
            fetchReactivatorSkills();
        }
    } catch (err) {
        showToast(err.message, 'error');
    }
}

function applySkillInReactivator(skillId) {
    const navBtn = document.querySelector('[data-section="reactivator"], [onclick*="reactivator"]');
    if (navBtn) navBtn.click();
    const sel = document.getElementById('campaign-skill-id');
    if (sel) {
        sel.value = skillId;
        if (typeof onCampaignSkillChange === 'function') onCampaignSkillChange();
    }
    showToast('Навык выбран в пульте рассылки');
}
