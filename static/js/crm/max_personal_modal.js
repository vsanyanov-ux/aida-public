/**
 * Personal MAX Bridge & Dedicated Tenant Telegram Bot Modal Controls
 */

let maxModalAuthMode = 'qr';
let maxModalPollTimer = null;
let currentMaxStatusState = null;

function _escapeMaxHtml(str) {
    if (typeof escapeHtml === 'function') return escapeHtml(str || '');
    return String(str || '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

function detectMaxPersonalTenant() {
    try {
        const urlParams = new URLSearchParams(window.location.search);
        const urlTenant = urlParams.get('tenant') || urlParams.get('business_type');
        if (urlTenant) return urlTenant.trim().toLowerCase();
    } catch (_) {}

    const user = window.currentUser || (typeof currentTenantUser !== 'undefined' ? currentTenantUser : null);
    if (user?.ui_config?.slug) {
        return String(user.ui_config.slug).toLowerCase().trim();
    }
    if (user && user.business_type) {
        return String(user.business_type).toLowerCase().trim();
    }
    const u = (user?.username || '').toLowerCase();
    if (u === 'test' || u.startsWith('test_') || u.includes('alexandra')) return 'test';
    if (u === 'forma') return 'forma';
    if (u === 'gladkaya') return 'gladkaya';

    if (document.body?.dataset?.tenant) return document.body.dataset.tenant.toLowerCase().trim();
    const tenantClass = Array.from(document.body?.classList || []).find(c => c.startsWith('tenant-'));
    if (tenantClass) {
        const slugFromClass = tenantClass.slice(7).trim().toLowerCase();
        if (slugFromClass === 'alexandra') return 'test';
        if (slugFromClass) return slugFromClass;
    }

    try {
        const stored = localStorage.getItem('crm_business_type') || localStorage.getItem('current_tenant');
        if (stored) return stored.trim().toLowerCase();
    } catch (_) {}

    return 'test';
}

function showMaxPersonalModal() {
    const modal = document.getElementById('maxPersonalModal');
    if (modal) modal.classList.add('active');

    const tenant = detectMaxPersonalTenant();
    const extLink = document.getElementById('max-external-qr-link');
    if (extLink) {
        extLink.href = `/max/qr?tenant=${encodeURIComponent(tenant)}`;
        fetch(`/api/max-personal/qr-link?business_type=${encodeURIComponent(tenant)}`)
            .then(res => res.ok ? res.json() : null)
            .then(data => {
                if (data && data.relative_url) {
                    extLink.href = data.relative_url;
                }
            })
            .catch(() => {});
    }

    if (typeof checkTenantMaxBotConfig === 'function') {
        checkTenantMaxBotConfig();
    }
    checkMaxPersonalStatus(true);
    setTimeout(() => {
        if (!currentMaxStatusState || currentMaxStatusState.status === 'DISCONNECTED' || currentMaxStatusState.status === 'OFFLINE') {
            handleStartMaxQrAuth();
        }
    }, 350);
    if (maxModalPollTimer) clearInterval(maxModalPollTimer);
    maxModalPollTimer = setInterval(() => checkMaxPersonalStatus(false), 2000);
}

function closeMaxPersonalModal() {
    const modal = document.getElementById('maxPersonalModal');
    if (modal) modal.classList.remove('active');
    if (maxModalPollTimer) {
        clearInterval(maxModalPollTimer);
        maxModalPollTimer = null;
    }
}

function switchMaxAuthTab(mode) {
    maxModalAuthMode = mode === 'sms' ? 'sms' : 'qr';
    const tabQr = document.getElementById('max-tab-qr');
    const tabSms = document.getElementById('max-tab-sms');
    const panelQr = document.getElementById('max-auth-panel-qr');
    const panelSms = document.getElementById('max-auth-panel-sms');

    if (panelQr) panelQr.style.display = maxModalAuthMode === 'qr' ? 'block' : 'none';
    if (panelSms) panelSms.style.display = maxModalAuthMode === 'sms' ? 'block' : 'none';

    if (tabQr) {
        tabQr.style.background = maxModalAuthMode === 'qr' ? 'rgba(139,92,246,0.22)' : 'transparent';
        tabQr.style.color = maxModalAuthMode === 'qr' ? '#c4b5fd' : '#94a3b8';
    }
    if (tabSms) {
        tabSms.style.background = maxModalAuthMode === 'sms' ? 'rgba(139,92,246,0.22)' : 'transparent';
        tabSms.style.color = maxModalAuthMode === 'sms' ? '#c4b5fd' : '#94a3b8';
    }
}

function _renderMaxStatusBannerAndQr(data) {
    currentMaxStatusState = data;
    const status = (data?.status || 'OFFLINE').toUpperCase();
    const banner = document.getElementById('max-modal-status-banner');
    const qrContainer = document.getElementById('max-qr-container');
    const pill = document.getElementById('max-status-pill');
    const pillText = document.getElementById('max-status-text');
    const startQrBtn = document.getElementById('max-start-qr-btn');

    if (startQrBtn) {
        if (status === 'WAIT_2FA' || status === 'READY' || status === 'AUTHENTICATED') {
            startQrBtn.style.display = 'none';
        } else {
            startQrBtn.style.display = 'inline-flex';
        }
    }

    if (pill && pillText) {
        if (status === 'READY') {
            pill.className = 'wa-status-pill wa-status-ready';
            const labelName = data?.name || data?.phone || 'Подключен';
            pillText.textContent = `MAX: ${labelName}`;
        } else if (status === 'QR_READY' || status === 'WAIT_CODE' || status === 'WAIT_2FA') {
            pill.className = 'wa-status-pill wa-status-qr';
            pillText.textContent = status === 'QR_READY' ? 'MAX: Ждет QR' : (status === 'WAIT_2FA' ? 'MAX: Пароль 2FA' : 'MAX: Введите код');
        } else if (status === 'CONNECTING' || status === 'STARTING') {
            pill.className = 'wa-status-pill wa-status-qr';
            pillText.textContent = 'MAX: Запуск...';
        } else {
            pill.className = 'wa-status-pill wa-status-disconnected';
            pillText.textContent = 'MAX: Отключен';
        }
    }

    if (banner) {
        const dotColor = status === 'READY' ? '#4ade80' : (status === 'QR_READY' || status === 'WAIT_CODE' || status === 'WAIT_2FA' ? '#fbbf24' : '#f87171');
        const profileInfo = data?.name || data?.phone ? ` (${_escapeMaxHtml(data.name || '')} ${_escapeMaxHtml(data.phone || '')})` : '';
        banner.innerHTML = `<span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${dotColor};margin-right:6px;"></span><strong>Статус:</strong> ${_escapeMaxHtml(status)}${profileInfo}<div style="font-size:0.76rem;color:#94a3b8;margin-top:3px;">${_escapeMaxHtml(data?.message || '')}</div>`;
    }

    const verifyBox = document.getElementById('max-sms-verify-box');
    const twoFaWrap = document.getElementById('max-sms-2fa-wrap');
    const twoFaHint = document.getElementById('max-sms-password-hint');
    if (status === 'WAIT_CODE' || status === 'WAIT_2FA') {
        if (verifyBox) verifyBox.style.display = 'block';
        if (twoFaWrap) twoFaWrap.style.display = status === 'WAIT_2FA' ? 'block' : 'none';
        if (twoFaHint && data?.password_hint) {
            twoFaHint.textContent = `Облачный пароль (подсказка: ${data.password_hint})`;
        }
    } else if (status === 'READY') {
        if (verifyBox) verifyBox.style.display = 'none';
    }

    if (qrContainer) {
        if (status === 'READY') {
            qrContainer.innerHTML = `
                <div style="color: #4ade80; font-size: 2.2rem; margin-bottom: 8px;"><i class="fas fa-check-circle"></i></div>
                <div style="font-weight: 600; color: #f0f6fc;">Личный MAX подключен!</div>
                <div style="font-size: 0.8rem; color: #94a3b8; margin-top: 4px;">${_escapeMaxHtml(data?.name || '')} ${_escapeMaxHtml(data?.phone || '')}</div>
            `;
        } else if (status === 'QR_READY' && data?.qr) {
            qrContainer.innerHTML = `
                <img src="${data.qr}" alt="MAX QR Code" style="width: 210px; height: 210px; border-radius: 10px; background: #fff; padding: 8px;">
                <div style="font-size: 0.78rem; color: #c4b5fd; margin-top: 8px;">Откройте MAX на телефоне → Настройки → Устройства → Сканировать QR</div>
            `;
        } else if (status === 'WAIT_2FA') {
            qrContainer.innerHTML = `
                <div style="color: #fbbf24; font-size: 2.2rem; margin-bottom: 8px;"><i class="fas fa-shield-alt"></i></div>
                <div style="font-weight: 600; color: #f0f6fc; margin-bottom: 4px;">Требуется облачный пароль (2FA)</div>
                <div style="font-size: 0.8rem; color: #94a3b8; margin-bottom: 12px;">${_escapeMaxHtml(data?.message || 'Введите облачный пароль 2FA от MAX:')}</div>
                <div style="display: flex; gap: 8px; width: 100%; max-width: 320px;">
                    <input type="password" id="max-modal-quick-2fa" placeholder="Пароль 2FA" onkeydown="if(event.key==='Enter') handleQuick2FaSubmit();" style="flex: 1; padding: 8px 12px; border-radius: 8px; border: 1px solid var(--border-color); background: rgba(0,0,0,0.3); color: #fff;">
                    <button type="button" class="btn-primary" onclick="handleQuick2FaSubmit()" style="padding: 8px 14px;">Войти</button>
                </div>
            `;
            setTimeout(() => {
                const inp = document.getElementById('max-modal-quick-2fa');
                if (inp) inp.focus();
            }, 100);
        } else {
            qrContainer.innerHTML = `<p style="color: var(--text-muted); font-size: 0.85rem;">${_escapeMaxHtml(data?.message || 'Нажмите «Получить QR-код» для подключения')}</p>`;
        }
    }

    if (currentMaxBotConfigState) {
        _updateMaxAlertsButton(currentMaxBotConfigState.alerts_enabled !== false);
    }
}

function _updateMaxAlertsButton(enabled) {
    const btn = document.getElementById('maxAlertsToggleBtn');
    const icon = document.getElementById('maxAlertsIcon');
    if (btn) {
        if (enabled) {
            btn.style.background = 'rgba(34, 197, 94, 0.14)';
            btn.style.color = '#4ade80';
            btn.style.borderColor = 'rgba(34, 197, 94, 0.35)';
            btn.innerHTML = '<i class="fas fa-bell"></i> Включены';
        } else {
            btn.style.background = 'rgba(239, 68, 68, 0.14)';
            btn.style.color = '#f87171';
            btn.style.borderColor = 'rgba(239, 68, 68, 0.35)';
            btn.innerHTML = '<i class="fas fa-bell-slash"></i> Отключены';
        }
    }
    if (icon) {
        if (enabled) {
            icon.className = 'fas fa-bell';
            icon.style.color = '#4ade80';
        } else {
            icon.className = 'fas fa-bell-slash';
            icon.style.color = '#f87171';
        }
    }
}

async function checkMaxPersonalStatus(manual = false) {
    const tenant = detectMaxPersonalTenant();
    try {
        const res = await fetch(`/api/max-personal/status?business_type=${encodeURIComponent(tenant)}`);
        if (!res.ok) return;
        const data = await res.json();
        _renderMaxStatusBannerAndQr(data);
        if (manual && typeof showToast === 'function') {
            showToast(`MAX статус: ${data.status}`, 'info');
        }
    } catch (e) {
        console.error('MAX personal status check failed', e);
    }
}

async function handleStartMaxQrAuth() {
    const tenant = detectMaxPersonalTenant();
    const btn = document.getElementById('max-start-qr-btn');
    if (btn) btn.disabled = true;
    try {
        switchMaxAuthTab('qr');
        const res = await fetch('/api/max-personal/auth/qr', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ business_type: tenant })
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'Ошибка запуска QR');
        _renderMaxStatusBannerAndQr(data);
    } catch (e) {
        if (typeof showToast === 'function') showToast(e.message || 'Ошибка QR MAX', 'error');
    } finally {
        if (btn) btn.disabled = false;
    }
}

async function handleRequestMaxSmsCode() {
    const phoneInput = document.getElementById('max-sms-phone');
    const phone = (phoneInput?.value || '').trim();
    if (!phone) {
        if (typeof showToast === 'function') showToast('Введите номер телефона', 'warning');
        return;
    }
    const tenant = detectMaxPersonalTenant();
    const btn = document.getElementById('max-request-code-btn');
    if (btn) btn.disabled = true;
    try {
        const res = await fetch('/api/max-personal/auth/request-code', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ phone, business_type: tenant }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'Ошибка отправки SMS');
        const verifyBox = document.getElementById('max-sms-verify-box');
        if (verifyBox) verifyBox.style.display = 'block';
        _renderMaxStatusBannerAndQr(data);
        if (typeof showToast === 'function') showToast('Код запрошен, проверьте SMS/MAX', 'success');
    } catch (e) {
        if (typeof showToast === 'function') showToast(e.message || 'Ошибка SMS авторизации', 'error');
    } finally {
        if (btn) btn.disabled = false;
    }
}

async function handleSubmitMaxSmsCode() {
    const code = (document.getElementById('max-sms-code')?.value || '').trim();
    const password = document.getElementById('max-sms-password')?.value || '';
    if (!code && !password) {
        if (typeof showToast === 'function') showToast('Введите код из SMS', 'warning');
        return;
    }
    const tenant = detectMaxPersonalTenant();
    const btn = document.getElementById('max-submit-code-btn');
    if (btn) btn.disabled = true;
    try {
        const res = await fetch('/api/max-personal/auth/submit-code', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ code, password, business_type: tenant }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'Ошибка подтверждения кода');
        _renderMaxStatusBannerAndQr(data);
        if (data.status === 'READY' && typeof showToast === 'function') {
            showToast('Личный MAX успешно подключен!', 'success');
        } else if (data.status === 'WAIT_2FA' && typeof showToast === 'function') {
            showToast('Введите облачный пароль 2FA', 'info');
        }
    } catch (e) {
        if (typeof showToast === 'function') showToast(e.message || 'Ошибка входа MAX', 'error');
    } finally {
        if (btn) btn.disabled = false;
    }
}

async function handleQuick2FaSubmit() {
    const inp = document.getElementById('max-modal-quick-2fa');
    const password = (inp?.value || '').trim();
    if (!password) {
        if (typeof showToast === 'function') showToast('Введите облачный пароль 2FA', 'warning');
        return;
    }
    const tenant = detectMaxPersonalTenant();
    try {
        const res = await fetch('/api/max-personal/auth/submit-code', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ password, business_type: tenant }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'Неверный пароль 2FA');
        _renderMaxStatusBannerAndQr(data);
        if (data.status === 'READY') {
            if (typeof showToast === 'function') showToast('Личный MAX успешно подключен!', 'success');
        } else {
            if (typeof showToast === 'function') showToast('Пароль отправлен, завершаем вход...', 'info');
        }
    } catch (e) {
        if (typeof showToast === 'function') showToast(e.message || 'Ошибка 2FA', 'error');
    }
}

async function handleResetMaxSession() {
    if (!confirm('Сбросить текущую сессию личного MAX?')) return;
    const tenant = detectMaxPersonalTenant();
    try {
        const res = await fetch('/api/max-personal/reset-session', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ business_type: tenant })
        });
        const data = await res.json();
        _renderMaxStatusBannerAndQr(data);
        if (typeof showToast === 'function') showToast('Сессия MAX сброшена', 'info');
    } catch (e) {
        if (typeof showToast === 'function') showToast('Не удалось сбросить сессию MAX', 'error');
    }
}

async function handleRestartMaxBridge() {
    const tenant = detectMaxPersonalTenant();
    try {
        const res = await fetch('/api/max-personal/restart-bridge', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ business_type: tenant })
        });
        const data = await res.json();
        _renderMaxStatusBannerAndQr(data);
        if (typeof showToast === 'function') showToast('MAX мост перезапущен', 'info');
    } catch (e) {
        if (typeof showToast === 'function') showToast('Ошибка перезапуска моста MAX', 'error');
    }
}

async function handleToggleMaxAlerts(event) {
    if (event) event.stopPropagation();
    return handleToggleMaxBotAlerts(event);
}

/* ---------- Dedicated Tenant Telegram Bot Modal ---------- */

async function checkTenantTelegramConfig() {
    try {
        const res = await fetch('/api/telegram/tenant-config');
        if (!res.ok) return null;
        const data = await res.json();
        const pill = document.getElementById('tg-bot-pill');
        const pillText = document.getElementById('tg-bot-pill-text');
        if (pill && pillText) {
            if (data.configured && data.bot_username) {
                pillText.textContent = `TG: @${data.bot_username}`;
                pill.style.background = 'rgba(34, 197, 94, 0.14)';
                pill.style.color = '#4ade80';
                pill.style.borderColor = 'rgba(34, 197, 94, 0.35)';
            } else if (data.configured) {
                pillText.textContent = 'TG-бот: Настроен';
                pill.style.background = 'rgba(56, 189, 248, 0.14)';
                pill.style.color = '#38bdf8';
                pill.style.borderColor = 'rgba(56, 189, 248, 0.35)';
            } else {
                pillText.textContent = 'TG-бот: Не настроен';
                pill.style.background = 'rgba(251, 191, 36, 0.15)';
                pill.style.color = '#fbbf24';
                pill.style.borderColor = 'rgba(251, 191, 36, 0.35)';
            }
        }
        _renderTenantTelegramInfo(data);
        return data;
    } catch (e) {
        console.error('Telegram tenant config check failed', e);
        return null;
    }
}

function _renderTenantTelegramInfo(data) {
    const infoEl = document.getElementById('tg-modal-current-info');
    const chatInput = document.getElementById('tg-admin-chat-ids-input');
    if (chatInput && data?.admin_chat_ids_str !== undefined && !chatInput.value) {
        chatInput.value = data.admin_chat_ids_str || '';
    }
    if (!infoEl || !data) return;

    const botLine = data.bot_username
        ? `@${_escapeMaxHtml(data.bot_username)} (${_escapeMaxHtml(data.bot_name || '')})`
        : (data.configured ? 'Токен задан (проверка Telegram...)' : 'Не задан');
    const webhookLine = data.current_webhook_url
        ? _escapeMaxHtml(data.current_webhook_url)
        : `Не установлен (ожидается ${_escapeMaxHtml(data.webhook_url || '')})`;

    infoEl.innerHTML = `
        <div><strong>Бот:</strong> ${botLine}</div>
        <div><strong>Токен:</strong> ${_escapeMaxHtml(data.token_masked || 'не настроен')} (${_escapeMaxHtml(data.source || 'none')})</div>
        <div><strong>Chat ID:</strong> ${_escapeMaxHtml(data.admin_chat_ids_str || 'не задан')}</div>
        <div><strong>Webhook:</strong> <span style="word-break: break-all;">${webhookLine}</span></div>
    `;
}

async function showTenantTelegramModal() {
    const modal = document.getElementById('tenantTelegramModal');
    if (modal) modal.classList.add('active');
    const tokenInput = document.getElementById('tg-bot-token-input');
    if (tokenInput) tokenInput.value = '';
    const data = await checkTenantTelegramConfig();
    const chatInput = document.getElementById('tg-admin-chat-ids-input');
    if (chatInput && data?.admin_chat_ids_str !== undefined) {
        chatInput.value = data.admin_chat_ids_str || '';
    }
}

function closeTenantTelegramModal() {
    const modal = document.getElementById('tenantTelegramModal');
    if (modal) modal.classList.remove('active');
}

async function handleSaveTenantTelegramConfig() {
    const botToken = (document.getElementById('tg-bot-token-input')?.value || '').trim();
    const adminChatIds = (document.getElementById('tg-admin-chat-ids-input')?.value || '').trim();
    const btn = document.getElementById('tg-save-btn');
    if (btn) btn.disabled = true;
    try {
        const res = await fetch('/api/telegram/tenant-config', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                bot_token: botToken || null,
                admin_chat_ids: adminChatIds,
            }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'Ошибка сохранения настроек Telegram');
        _renderTenantTelegramInfo(data);
        await checkTenantTelegramConfig();
        if (typeof showToast === 'function') showToast('Настройки отдельного Telegram-бота сохранены', 'success');
    } catch (e) {
        if (typeof showToast === 'function') showToast(e.message || 'Ошибка сохранения Telegram', 'error');
    } finally {
        if (btn) btn.disabled = false;
    }
}

async function handleSendTenantTelegramTest() {
    const btn = document.getElementById('tg-test-btn');
    if (btn) btn.disabled = true;
    try {
        const res = await fetch('/api/telegram/tenant-test', { method: 'POST' });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'Не удалось отправить тест');
        if (typeof showToast === 'function') showToast(`Тест отправлен в ${data.sent_to?.join(', ')}`, 'success');
    } catch (e) {
        if (typeof showToast === 'function') showToast(e.message || 'Ошибка отправки теста в Telegram', 'error');
    } finally {
        if (btn) btn.disabled = false;
    }
}

async function handleRegisterTenantTelegramWebhook() {
    const btn = document.getElementById('tg-webhook-btn');
    if (btn) btn.disabled = true;
    try {
        const res = await fetch('/api/telegram/tenant-set-webhook', { method: 'POST' });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'Ошибка привязки Webhook');
        await checkTenantTelegramConfig();
        if (typeof showToast === 'function') showToast(`Webhook привязан: ${data.webhook_url}`, 'success');
    } catch (e) {
        if (typeof showToast === 'function') showToast(e.message || 'Ошибка привязки Webhook', 'error');
    } finally {
        if (btn) btn.disabled = false;
    }
}

/* ---------- Official MAX Bot API Modal ---------- */

let currentMaxBotConfigState = null;

function _updateMaxBotAlertsUI(enabled) {
    const isEnabled = enabled !== false;
    const pill = document.getElementById('maxbot-alerts-pill');
    const pillIcon = document.getElementById('maxbot-alerts-icon');
    const pillText = document.getElementById('maxbot-alerts-text');
    if (pill && pillIcon && pillText) {
        if (isEnabled) {
            pillIcon.className = 'fas fa-bell';
            pillText.textContent = 'Оповещения MAX: Вкл';
            pill.style.background = 'rgba(168, 85, 247, 0.14)';
            pill.style.color = '#c084fc';
            pill.style.borderColor = 'rgba(168, 85, 247, 0.35)';
            pill.title = 'Оповещения о ненастроенном боте включены (нажмите, чтобы отключить)';
        } else {
            pillIcon.className = 'fas fa-bell-slash';
            pillText.textContent = 'Оповещения MAX: Откл';
            pill.style.background = 'rgba(148, 163, 184, 0.12)';
            pill.style.color = '#94a3b8';
            pill.style.borderColor = 'rgba(148, 163, 184, 0.25)';
            pill.title = 'Оповещения о ненастроенном боте отключены (нажмите, чтобы включить)';
        }
    }

    const modalBtn = document.getElementById('maxbotModalAlertBtn');
    const modalIcon = document.getElementById('maxbotModalAlertIcon');
    if (modalBtn) {
        if (isEnabled) {
            modalBtn.innerHTML = '<i class="fas fa-bell"></i> Включены';
            modalBtn.style.background = 'rgba(34, 197, 94, 0.14)';
            modalBtn.style.color = '#4ade80';
            modalBtn.style.borderColor = 'rgba(34, 197, 94, 0.35)';
        } else {
            modalBtn.innerHTML = '<i class="fas fa-bell-slash"></i> Отключены';
            modalBtn.style.background = 'rgba(239, 68, 68, 0.14)';
            modalBtn.style.color = '#f87171';
            modalBtn.style.borderColor = 'rgba(239, 68, 68, 0.35)';
        }
    }
    if (modalIcon) {
        if (isEnabled) {
            modalIcon.className = 'fas fa-bell';
            modalIcon.style.color = '#4ade80';
        } else {
            modalIcon.className = 'fas fa-bell-slash';
            modalIcon.style.color = '#f87171';
        }
    }

    _updateMaxAlertsButton(isEnabled);
}

async function handleToggleMaxBotAlerts(event = null) {
    if (event) event.stopPropagation();
    try {
        const res = await fetch('/api/maxbot/tenant-toggle-alerts', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'Не удалось переключить статус оповещений MAX');
        currentMaxBotConfigState = data;
        const isEnabled = data.alerts_enabled !== false;
        _updateMaxBotAlertsUI(isEnabled);
        await checkTenantMaxBotConfig();
        if (typeof showToast === 'function') {
            const msg = isEnabled
                ? 'Оповещения через MAX notifier включены'
                : 'Оповещения о ненастроенном MAX-боте через MAX notifier отключены';
            showToast(msg, 'info');
        }
    } catch (e) {
        console.error('Ошибка переключения алертов MAX-бота', e);
        if (typeof showToast === 'function') showToast(e.message || 'Ошибка переключения оповещений', 'error');
    }
}

async function checkTenantMaxBotConfig() {
    try {
        const res = await fetch('/api/maxbot/tenant-config');
        if (!res.ok) return null;
        const data = await res.json();
        currentMaxBotConfigState = data;
        const pill = document.getElementById('maxbot-pill');
        const pillText = document.getElementById('maxbot-pill-text');
        const alertsEnabled = data.alerts_enabled !== false;
        _updateMaxBotAlertsUI(alertsEnabled);

        if (pill && pillText) {
            if (data.configured) {
                pill.className = 'wa-status-pill wa-status-ready';
                pill.style.background = '';
                pill.style.color = '';
                pill.style.borderColor = '';
                pillText.textContent = data.bot_name ? `MAX-бот: ${data.bot_name}` : 'MAX-бот: Активен';
            } else if (!alertsEnabled) {
                // Предупреждение отключено пользователем: показываем нейтральную кнопку настройки без паники
                pill.className = 'wa-status-pill';
                pill.style.background = 'rgba(148, 163, 184, 0.12)';
                pill.style.color = '#94a3b8';
                pill.style.borderColor = 'rgba(148, 163, 184, 0.25)';
                pillText.textContent = 'MAX-бот: Настройка';
            } else {
                pill.className = 'wa-status-pill wa-status-disconnected';
                pill.style.background = '';
                pill.style.color = '';
                pill.style.borderColor = '';
                pillText.textContent = 'MAX-бот: Не настроен';
            }
        }
        _updateMaxBotAlertsUI(alertsEnabled);
        _renderTenantMaxBotInfo(data);
        return data;
    } catch (e) {
        console.error('Tenant MAX Bot config check failed', e);
        return null;
    }
}

function _renderTenantMaxBotInfo(data) {
    const infoEl = document.getElementById('maxbot-modal-current-info');
    const nameInput = document.getElementById('maxbot-name-input');
    const chatInput = document.getElementById('maxbot-admin-chat-ids-input');
    if (nameInput && data?.bot_name && !nameInput.value) {
        nameInput.value = data.bot_name;
    }
    if (chatInput && data?.admin_chat_ids_str !== undefined && !chatInput.value) {
        chatInput.value = data.admin_chat_ids_str || '';
    }
    if (!infoEl || !data) return;

    const alertStatusText = data.alerts_enabled !== false
        ? '<span style="color: #4ade80;">Включено</span>'
        : '<span style="color: #94a3b8;">Отключено</span>';
    const chatsDisplay = data.admin_chat_ids_str || 'не задан (отправьте /start в бот оповещений)';
    const notifyBotLine = data.notify_bot_name ? `@${_escapeMaxHtml(data.notify_bot_name)}` : 'общий бот платформы';

    const bindCmdText = data.bind_command || '/start bind_...';
    const deepLinkUrl = (data.notify_bot_name && data.bind_token)
        ? `https://max.ru/${encodeURIComponent(data.notify_bot_name)}?start=${encodeURIComponent(data.bind_token)}`
        : '';
    const deepLinkHtml = deepLinkUrl
        ? `<div style="margin-top: 6px; display: flex; flex-wrap: wrap; gap: 8px; align-items: center;">
               <a href="${deepLinkUrl}" target="_blank" rel="noopener noreferrer" class="btn-primary" style="font-size: 0.76rem; padding: 5px 10px; text-decoration: none;"><i class="fas fa-external-link-alt"></i> Привязать в MAX в 1 клик</a>
               <button type="button" onclick="copyTextWithFallback('${deepLinkUrl.replace(/'/g, "\\'")}')" class="btn-secondary" style="font-size: 0.76rem; padding: 5px 10px;"><i class="fas fa-copy"></i> Скопировать ссылку</button>
           </div>`
        : '';

    infoEl.innerHTML = `
        <div><strong>Статус бота:</strong> ${data.configured ? 'Настроен' : 'Ожидает токен'} (${_escapeMaxHtml(data.source || 'none')})</div>
        <div><strong>Токен:</strong> ${_escapeMaxHtml(data.token_masked || 'не задан')}</div>
        <div><strong>Имя бота:</strong> ${_escapeMaxHtml(data.bot_name || '—')}</div>
        <div><strong>Получатели алертов (MAX ID):</strong> ${_escapeMaxHtml(chatsDisplay)}</div>
        <div><strong>Оповещение о ненастроенном боте:</strong> ${alertStatusText}</div>
        <div><strong>Бот оповещений платформы:</strong> <code>${notifyBotLine}</code></div>
        <div style="margin-top: 4px; color: #94a3b8; font-size: 0.74rem;">Одноразовая команда: <code style="word-break: break-all; overflow-wrap: anywhere; color: #38bdf8;">${_escapeMaxHtml(bindCmdText)}</code></div>
        ${deepLinkHtml}
        <div style="margin-top: 4px;"><strong>Webhook:</strong> <span style="word-break: break-all; overflow-wrap: anywhere;">${_escapeMaxHtml(data.webhook_url || '')}</span></div>
    `;
}

async function showTenantMaxBotModal() {
    const modal = document.getElementById('tenantMaxBotModal');
    if (modal) modal.classList.add('active');
    const tokenInput = document.getElementById('maxbot-token-input');
    if (tokenInput) tokenInput.value = '';
    const data = await checkTenantMaxBotConfig();
    const chatInput = document.getElementById('maxbot-admin-chat-ids-input');
    if (chatInput && data?.admin_chat_ids_str !== undefined) {
        chatInput.value = data.admin_chat_ids_str || '';
    }
}

function closeTenantMaxBotModal() {
    const modal = document.getElementById('tenantMaxBotModal');
    if (modal) modal.classList.remove('active');
}

async function handleSaveTenantMaxBotConfig() {
    const botToken = (document.getElementById('maxbot-token-input')?.value || '').trim();
    const botName = (document.getElementById('maxbot-name-input')?.value || '').trim();
    const adminChatIds = (document.getElementById('maxbot-admin-chat-ids-input')?.value || '').trim();
    const btn = document.getElementById('maxbot-save-btn');
    if (btn) btn.disabled = true;
    try {
        const res = await fetch('/api/maxbot/tenant-config', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                bot_token: botToken || null,
                bot_name: botName || null,
                admin_chat_ids: adminChatIds,
            }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'Ошибка сохранения настроек MAX-бота');
        currentMaxBotConfigState = data;
        _renderTenantMaxBotInfo(data);
        await checkTenantMaxBotConfig();
        if (typeof showToast === 'function') {
            const extra = data.webhook_registration?.status === 'success' ? ' и вебхук привязан' : '';
            showToast(`Настройки MAX-бота успешно сохранены${extra}`, 'success');
        }
    } catch (e) {
        if (typeof showToast === 'function') showToast(e.message || 'Ошибка сохранения MAX-бота', 'error');
    } finally {
        if (btn) btn.disabled = false;
    }
}

async function handleSendTenantMaxBotTest() {
    const btn = document.getElementById('maxbot-test-btn');
    if (btn) btn.disabled = true;
    try {
        const res = await fetch('/api/maxbot/tenant-test', { method: 'POST' });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'Не удалось отправить тест в MAX');
        if (typeof showToast === 'function') {
            showToast(`Тест отправлен в MAX (получатели: ${data.sent_to?.join(', ')})`, 'success');
        }
    } catch (e) {
        if (typeof showToast === 'function') showToast(e.message || 'Ошибка отправки теста в MAX', 'error');
    } finally {
        if (btn) btn.disabled = false;
    }
}

async function handleSetTenantMaxBotWebhook() {
    const btn = document.getElementById('maxbot-set-webhook-btn');
    if (btn) btn.disabled = true;
    try {
        const res = await fetch('/api/maxbot/tenant-set-webhook', { method: 'POST' });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'Ошибка регистрации вебхука');
        if (typeof showToast === 'function') {
            showToast(`Вебхук MAX успешно привязан: ${data.webhook_url}`, 'success');
        }
        await checkTenantMaxBotConfig();
    } catch (e) {
        if (typeof showToast === 'function') {
            showToast(e.message || 'Ошибка привязки вебхука MAX', 'error');
        }
    } finally {
        if (btn) btn.disabled = false;
    }
}

// ── ЕДИНЫЙ ЦЕНТР УПРАВЛЕНИЯ КАНАЛАМИ И ОПОВЕЩЕНИЯМИ (САЙДБАР) ───────────────────

let currentChannelsSettingsState = {
    maxbotAlerts: true,
    maxpersonalAlerts: true,
    whatsappEnabled: true,
    whatsappAlerts: true,
};

async function openTenantChannelsSettingsModal() {
    const modal = document.getElementById('tenantChannelsSettingsModal');
    if (modal) modal.classList.add('active');

    const startCmdEl = document.getElementById('settings-notify-start-cmd');
    if (startCmdEl) {
        startCmdEl.textContent = 'Загрузка одноразовой команды...';
    }

    await refreshChannelsSettingsModalUI();
}

function closeTenantChannelsSettingsModal() {
    const modal = document.getElementById('tenantChannelsSettingsModal');
    if (modal) modal.classList.remove('active');
}

async function copyTextWithFallback(text) {
    if (!text) return;
    try {
        await navigator.clipboard.writeText(text);
        if (typeof showToast === 'function') showToast('Ссылка для привязки скопирована', 'success');
    } catch (_) {
        window.prompt('Скопируйте ссылку для привязки MAX:', text);
    }
}

async function copyNotifyBindLink() {
    const btn = document.getElementById('settings-notify-copy-link-btn');
    const url = btn?.dataset?.bindUrl || '';
    await copyTextWithFallback(url);
}

async function refreshChannelsSettingsModalUI() {
    const tenant = (typeof detectUserTenant === 'function' ? detectUserTenant() : '') || 'gladkaya';

    // 1. MAX-бот
    try {
        const botData = await checkTenantMaxBotConfig();
        const startCmdEl = document.getElementById('settings-notify-start-cmd');
        if (startCmdEl && botData?.bind_command) {
            startCmdEl.textContent = botData.bind_command;
        }
        const deepLinkBtn = document.getElementById('settings-notify-deeplink-btn');
        const copyLinkBtn = document.getElementById('settings-notify-copy-link-btn');
        if (botData?.notify_bot_name && botData?.bind_token) {
            const deepLinkUrl = `https://max.ru/${encodeURIComponent(botData.notify_bot_name)}?start=${encodeURIComponent(botData.bind_token)}`;
            if (deepLinkBtn) {
                deepLinkBtn.href = deepLinkUrl;
                deepLinkBtn.style.display = 'inline-flex';
            }
            if (copyLinkBtn) {
                copyLinkBtn.dataset.bindUrl = deepLinkUrl;
                copyLinkBtn.style.display = 'inline-flex';
            }
        } else {
            if (deepLinkBtn) deepLinkBtn.style.display = 'none';
            if (copyLinkBtn) copyLinkBtn.style.display = 'none';
        }
        const descEl = document.getElementById('settings-maxbot-status-desc');
        const alertBtn = document.getElementById('settingsMaxBotAlertBtn');
        if (descEl) {
            if (botData?.configured) {
                descEl.innerHTML = `<span style="color: #4ade80;">● Настроен:</span> <b>@${botData.bot_name || 'bot'}</b>`;
            } else {
                descEl.innerHTML = `<span style="color: #f87171;">● Не настроен</span> (токен отсутствует)`;
            }
        }
        if (alertBtn && botData) {
            const isEnabled = botData.alerts_enabled !== false;
            currentChannelsSettingsState.maxbotAlerts = isEnabled;
            alertBtn.innerHTML = isEnabled ? '<i class="fas fa-bell"></i> Вкл' : '<i class="fas fa-bell-slash"></i> Выкл';
            alertBtn.style.color = isEnabled ? '#4ade80' : '#94a3b8';
            alertBtn.style.borderColor = isEnabled ? 'rgba(34, 197, 94, 0.4)' : 'rgba(255,255,255,0.15)';
        }
    } catch (e) {
        console.warn('[Settings Modal] Ошибка загрузки MAX-бота:', e);
    }

    // 2. Личный MAX
    try {
        const resAlerts = await fetch(`/api/max-personal/alerts-settings?business_type=${encodeURIComponent(tenant)}`);
        if (resAlerts.ok) {
            const alertData = await resAlerts.json();
            const isEnabled = alertData.alerts_enabled !== false;
            currentChannelsSettingsState.maxpersonalAlerts = isEnabled;
            const alertBtn = document.getElementById('settingsMaxPersonalAlertBtn');
            if (alertBtn) {
                alertBtn.innerHTML = isEnabled ? '<i class="fas fa-bell"></i> Вкл' : '<i class="fas fa-bell-slash"></i> Выкл';
                alertBtn.style.color = isEnabled ? '#4ade80' : '#94a3b8';
                alertBtn.style.borderColor = isEnabled ? 'rgba(34, 197, 94, 0.4)' : 'rgba(255,255,255,0.15)';
            }
        }
        const descEl = document.getElementById('settings-maxpersonal-status-desc');
        if (descEl && currentBridgeState) {
            if (currentBridgeState.authenticated) {
                descEl.innerHTML = `<span style="color: #4ade80;">● Подключен:</span> ${currentBridgeState.user?.name || currentBridgeState.phone || 'Аккаунт мастера'}`;
            } else {
                descEl.innerHTML = `<span style="color: #f87171;">● Отключен</span> (требуется QR-авторизация)`;
            }
        }
    } catch (e) {
        console.warn('[Settings Modal] Ошибка загрузки личного MAX:', e);
    }

    // 3. WhatsApp
    try {
        const resWa = await fetch(`/api/whatsapp/alerts-settings?business_type=${encodeURIComponent(tenant)}`);
        if (resWa.ok) {
            const waData = await resWa.json();
            const isWaEnabled = waData.whatsapp_enabled !== false && waData.status !== 'disabled';
            currentChannelsSettingsState.whatsappEnabled = isWaEnabled;
            currentChannelsSettingsState.whatsappAlerts = waData.alerts_enabled !== false;

            const enabledBtn = document.getElementById('settingsWaEnabledBtn');
            const alertBtn = document.getElementById('settingsWaAlertBtn');
            const alertRow = document.getElementById('settingsWaAlertsRow');
            const qrBtn = document.getElementById('settingsWaQrBtn');

            if (enabledBtn) {
                enabledBtn.innerHTML = isWaEnabled ? '<i class="fas fa-check-circle" style="color:#4ade80;"></i> Включен' : '<i class="fas fa-times-circle" style="color:#f87171;"></i> Отключен';
                enabledBtn.style.color = isWaEnabled ? '#4ade80' : '#f87171';
                enabledBtn.style.borderColor = isWaEnabled ? 'rgba(34, 197, 94, 0.4)' : 'rgba(239, 68, 68, 0.4)';
            }
            if (alertRow) {
                alertRow.style.display = isWaEnabled ? 'flex' : 'none';
            }
            if (qrBtn) {
                qrBtn.style.display = isWaEnabled ? '' : 'none';
            }
            if (alertBtn) {
                const isAlertOn = waData.alerts_enabled !== false;
                alertBtn.innerHTML = isAlertOn ? '<i class="fas fa-bell"></i> Вкл' : '<i class="fas fa-bell-slash"></i> Выкл';
                alertBtn.style.color = isAlertOn ? '#4ade80' : '#94a3b8';
                alertBtn.style.borderColor = isAlertOn ? 'rgba(34, 197, 94, 0.4)' : 'rgba(255,255,255,0.15)';
            }
        }
    } catch (e) {
        console.warn('[Settings Modal] Ошибка загрузки WhatsApp:', e);
    }
}

async function toggleSettingsMaxBotAlerts(e) {
    if (e) e.stopPropagation();
    await handleToggleMaxBotAlerts(e);
    await refreshChannelsSettingsModalUI();
}

async function toggleSettingsMaxPersonalAlerts(e) {
    if (e) e.stopPropagation();
    const tenant = (typeof detectUserTenant === 'function' ? detectUserTenant() : '') || 'gladkaya';
    const nextVal = !currentChannelsSettingsState.maxpersonalAlerts;
    try {
        const res = await fetch('/api/max-personal/alerts-settings', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ business_type: tenant, alerts_enabled: nextVal }),
        });
        if (!res.ok) throw new Error('Ошибка обновления настроек');
        const data = await res.json();
        currentChannelsSettingsState.maxpersonalAlerts = data.alerts_enabled;
        if (typeof showToast === 'function') {
            showToast(`Оповещения личного MAX ${data.alerts_enabled ? 'включены' : 'отключены'}`, 'info');
        }
        await refreshChannelsSettingsModalUI();
    } catch (err) {
        if (typeof showToast === 'function') showToast(err.message, 'error');
    }
}

async function toggleSettingsWhatsAppUsage(e) {
    if (e) e.stopPropagation();
    const tenant = (typeof detectUserTenant === 'function' ? detectUserTenant() : '') || 'gladkaya';
    const nextVal = !currentChannelsSettingsState.whatsappEnabled;
    try {
        const res = await fetch('/api/whatsapp/toggle-enabled', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ business_type: tenant, enabled: nextVal }),
        });
        if (!res.ok) throw new Error('Ошибка переключения WhatsApp');
        const data = await res.json();
        currentChannelsSettingsState.whatsappEnabled = data.whatsapp_enabled;

        const pill = document.getElementById('wa-status-pill');
        if (pill) {
            if (data.whatsapp_enabled) {
                pill.style.display = '';
                if (typeof checkWhatsAppStatus === 'function') checkWhatsAppStatus(false);
            } else {
                pill.style.setProperty('display', 'none', 'important');
            }
        }

        if (typeof showToast === 'function') {
            showToast(data.whatsapp_enabled ? 'Канал WhatsApp включен' : 'Канал WhatsApp скрыт из кабинета', 'info');
        }
        await refreshChannelsSettingsModalUI();
    } catch (err) {
        if (typeof showToast === 'function') showToast(err.message, 'error');
    }
}

async function toggleSettingsWhatsAppAlerts(e) {
    if (e) e.stopPropagation();
    if (typeof handleToggleWhatsAppAlerts === 'function') {
        await handleToggleWhatsAppAlerts(e);
    }
    await refreshChannelsSettingsModalUI();
}
