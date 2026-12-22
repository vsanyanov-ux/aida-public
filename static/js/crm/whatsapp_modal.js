/**
 * CRM Module: whatsapp_modal.js
 * Isolated single-tenant WhatsApp Web status & QR modal (strictly scoped to logged-in user)
 */

let isWaitingForQrScan = false;
let isResettingWhatsApp = false;
let qrModalPollInterval = null;
let currentTenantWaAlertsEnabled = true;

function detectUserTenant() {
    const user = window.currentUser || (typeof currentTenantUser !== 'undefined' ? currentTenantUser : null);
    if (user && user.business_type) {
        return String(user.business_type).toLowerCase().trim();
    }
    const u = (user?.username || '').toLowerCase();
    if (u === 'test' || u.startsWith('test_') || u.includes('alexandra')) return 'test';
    if (document.body?.classList.contains('tenant-test')) return 'test';
    if (document.body?.classList.contains('tenant-forma')) return 'forma';
    return 'gladkaya';
}

function detectPrimaryChannel() {
    const user = window.currentUser || (typeof currentTenantUser !== 'undefined' ? currentTenantUser : null);
    const ch = user?.ui_config?.primary_channel;
    if (ch) return String(ch).toLowerCase().trim();
    if (document.body?.classList.contains('channel-max-personal') || detectUserTenant() === 'test') {
        return 'max_personal';
    }
    if (document.body?.classList.contains('channel-maxbot')) {
        return 'maxbot';
    }
    return 'whatsapp';
}

function getOwnCabinetTitle() {
    const user = window.currentUser || (typeof currentTenantUser !== 'undefined' ? currentTenantUser : null);
    return user?.ui_config?.display_name || user?.full_name || 'Личный кабинет';
}

async function checkWhatsAppStatus(isManualOpen = false) {
    try {
        const modal = document.getElementById('qrModal');
        const isModalActive = modal && modal.classList.contains('active');
        const tenant = detectUserTenant();
        const pill = document.getElementById('wa-status-pill');

        const res = await fetch(`/api/whatsapp/status?business_type=${encodeURIComponent(tenant)}`);
        if (!res.ok) return;
        const data = await res.json();

        if (data.status === 'DISABLED' || data.whatsapp_enabled === false) {
            if (pill) pill.style.setProperty('display', 'none', 'important');
            return;
        }

        if (pill) pill.style.display = '';
        updateWhatsAppAlertsUI(data.alerts_enabled !== false);

        const text = document.getElementById('wa-status-text');

        if (data.authenticated || data.status === 'READY') {
            if (pill) pill.className = 'wa-status-pill wa-status-ready';
            if (text) text.textContent = data.phone ? `WA: +${data.phone}` : 'WA: Подключен';
        } else if (data.status === 'QR_READY' && data.qr) {
            if (pill) pill.className = 'wa-status-pill wa-status-qr';
            if (text) text.textContent = 'WA: QR готов';
        } else if (data.status === 'INITIALIZING' || data.status === 'RESTARTING') {
            if (pill) pill.className = 'wa-status-pill wa-status-disconnected';
            if (text) text.textContent = 'WA: Запуск...';
        } else {
            if (pill) pill.className = 'wa-status-pill wa-status-disconnected';
            if (text) text.textContent = 'WA: Отключен';
        }

        if (isModalActive || isManualOpen) {
            renderWhatsAppModal(data);
        }
    } catch (e) {
        console.error('[WhatsApp Status Check Error]', e);
    }
}

function renderWhatsAppModal(data) {
    const cabinetTitle = getOwnCabinetTitle();
    const title = document.getElementById('qrModalTitle');
    const subtitle = document.getElementById('qrModalSubtitle');
    const container = document.getElementById('qr-container');
    const actions = document.getElementById('qrModalActions');
    if (!container) return;

    if (data.authenticated || data.status === 'READY') {
        if (isWaitingForQrScan) {
            isWaitingForQrScan = false;
            isResettingWhatsApp = false;
            if (title) title.innerHTML = '<i class="fas fa-check-circle" style="color: #22c55e; margin-right: 6px;"></i> WhatsApp подключен!';
            if (subtitle) subtitle.textContent = `Устройство успешно привязано (${cabinetTitle})`;
            container.innerHTML = `
                <div style="display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 24px 12px;">
                    <div style="width: 72px; height: 72px; border-radius: 50%; background: rgba(34, 197, 94, 0.15); border: 2px solid rgba(34, 197, 94, 0.4); display: flex; align-items: center; justify-content: center; margin-bottom: 16px;">
                        <i class="fas fa-check" style="color: #22c55e; font-size: 32px;"></i>
                    </div>
                    <h3 style="color: #f0f6fc; font-size: 1.2rem; font-weight: 700; margin-bottom: 6px;">Связь установлена</h3>
                    <p style="color: #94a3b8; font-size: 0.9rem; margin-bottom: 8px;">${data.phone ? '+' + data.phone : 'Сессия активна'}</p>
                    <span style="font-size: 0.8rem; color: #22c55e; background: rgba(34, 197, 94, 0.12); padding: 4px 14px; border-radius: 20px;">
                        ИИ-ассистент готов к работе
                    </span>
                </div>
            `;
            if (actions) actions.style.display = 'none';
            setTimeout(() => closeQrModal(), 2500);
            return;
        }

        if (title) title.innerHTML = '<i class="fab fa-whatsapp" style="color: #25D366; margin-right: 6px;"></i> Управление WhatsApp';
        if (subtitle) subtitle.textContent = `Шлюз WhatsApp Web привязан и работает штатно (${cabinetTitle})`;
        const phoneDisplay = data.phone ? `+${data.phone}` : 'Номер привязан';
        container.innerHTML = `
            <div style="display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 12px 6px; width: 100%;">
                <div style="position: relative; margin-bottom: 14px;">
                    <div style="width: 72px; height: 72px; border-radius: 50%; background: rgba(37, 211, 102, 0.12); border: 2px solid rgba(37, 211, 102, 0.35); display: flex; align-items: center; justify-content: center;">
                        <i class="fab fa-whatsapp" style="color: #25D366; font-size: 38px;"></i>
                    </div>
                    <span style="position: absolute; bottom: 2px; right: 2px; width: 16px; height: 16px; border-radius: 50%; background: #22c55e; border: 2px solid #161b22;" title="Онлайн"></span>
                </div>
                <div style="display: inline-flex; align-items: center; gap: 6px; padding: 4px 14px; border-radius: 20px; background: rgba(34, 197, 94, 0.15); color: #22c55e; font-size: 0.82rem; font-weight: 600; margin-bottom: 10px;">
                    <i class="fas fa-circle" style="font-size: 7px;"></i> Подключен
                </div>
                <div style="font-size: 1.25rem; font-weight: 700; color: #f0f6fc; margin-bottom: 6px; letter-spacing: 0.5px;">${phoneDisplay}</div>
                <p style="color: #94a3b8; font-size: 0.85rem; line-height: 1.4; max-width: 330px; margin-bottom: 20px;">
                    Если нужно привязать другой номер или обновить связь — нажмите «Переподключить».
                </p>
                <div style="display: flex; flex-direction: column; gap: 8px; width: 100%;">
                    <button class="btn-primary" onclick="handleResetWhatsAppSession()" style="width: 100%; justify-content: center; background: linear-gradient(135deg, #f59e0b, #d97706); border: none; font-weight: 600; padding: 0.65rem 1rem;">
                        <i class="fas fa-sync-alt"></i> Переподключить (Сбросить и новый QR)
                    </button>
                    <div style="display: flex; gap: 8px; width: 100%;">
                        <button class="btn-secondary" onclick="handleRestartWhatsAppBridge()" style="flex: 1; justify-content: center; font-size: 0.85rem;">
                            <i class="fas fa-redo"></i> Перезапустить
                        </button>
                        <button class="btn-secondary" onclick="closeQrModal()" style="flex: 1; justify-content: center; font-size: 0.85rem;">
                            Закрыть
                        </button>
                    </div>
                </div>
            </div>
        `;
        if (actions) actions.style.display = 'none';
        return;
    }

    if (data.status === 'QR_READY' && data.qr) {
        isWaitingForQrScan = true;
        isResettingWhatsApp = false;
        if (title) title.innerHTML = '<i class="fab fa-whatsapp" style="color: #25D366; margin-right: 6px;"></i> Сканирование QR-кода';
        if (subtitle) subtitle.innerHTML = `Откройте WhatsApp на телефоне:<br><b>Связанные устройства</b> ➔ <b>Привязать устройство</b>`;
        container.innerHTML = `
            <div style="display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 8px 0; width: 100%;">
                <div style="padding: 12px; background: #ffffff; border-radius: 16px; box-shadow: 0 4px 24px rgba(0,0,0,0.5); margin-bottom: 14px;">
                    <img src="${data.qr}" alt="WhatsApp QR Code" style="width: 220px; height: 220px; display: block;" />
                </div>
                <div style="display: flex; align-items: center; gap: 8px; color: #94a3b8; font-size: 0.82rem; margin-bottom: 10px;">
                    <i class="fas fa-circle-notch fa-spin" style="color: #3b82f6;"></i> Ожидание сканирования камеры...
                </div>
                <div style="background: rgba(251, 191, 36, 0.1); border: 1px solid rgba(251, 191, 36, 0.3); border-radius: 10px; padding: 8px 12px; margin-bottom: 14px; font-size: 0.8rem; color: #fef3c7; text-align: center; line-height: 1.4; width: 100%;">
                    <i class="fas fa-shield-alt" style="color: #fbbf24; margin-right: 4px;"></i>
                    <b>Обязательно:</b> на телефоне должен быть активен <b>VPN</b> для стабильной сессии
                </div>
                <div style="display: flex; gap: 8px; width: 100%;">
                    <button class="btn-secondary" onclick="checkWhatsAppStatus(true)" style="flex: 1; justify-content: center; font-size: 0.85rem;">
                        <i class="fas fa-sync-alt"></i> Обновить статус
                    </button>
                    <button class="btn-secondary" onclick="handleResetWhatsAppSession()" style="flex: 1; justify-content: center; font-size: 0.85rem; color: #f59e0b;">
                        <i class="fas fa-redo"></i> Новый QR
                    </button>
                </div>
            </div>
        `;
        if (actions) actions.style.display = 'none';
        return;
    }

    if (data.status === 'INITIALIZING' || data.status === 'RESTARTING' || isResettingWhatsApp) {
        if (title) title.innerHTML = '<i class="fab fa-whatsapp" style="color: #25D366; margin-right: 6px;"></i> Подготовка WhatsApp...';
        if (subtitle) subtitle.textContent = `Инициализация шлюза (${cabinetTitle}) и генерация QR...`;
        container.innerHTML = `
            <div style="display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 36px 12px; gap: 14px;">
                <i class="fas fa-spinner fa-spin" style="font-size: 40px; color: #3b82f6;"></i>
                <div style="font-size: 1rem; font-weight: 600; color: #f0f6fc;">Запуск сессии WhatsApp Web...</div>
                <p style="font-size: 0.82rem; color: #94a3b8; text-align: center; max-width: 290px; line-height: 1.4;">
                    Обычно это занимает 4-8 секунд. Новый QR-код появится на экране автоматически.
                </p>
            </div>
        `;
        if (actions) actions.style.display = 'none';
        return;
    }

    if (title) title.innerHTML = '<i class="fab fa-whatsapp" style="color: #ef4444; margin-right: 6px;"></i> WhatsApp отключен';
    if (subtitle) subtitle.textContent = 'Шлюз не отвечает';
    container.innerHTML = `
        <div style="display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 24px 12px; gap: 12px; width: 100%;">
            <div style="width: 60px; height: 60px; border-radius: 50%; background: rgba(239, 68, 68, 0.12); border: 2px solid rgba(239, 68, 68, 0.3); display: flex; align-items: center; justify-content: center; margin-bottom: 4px;">
                <i class="fas fa-plug" style="color: #ef4444; font-size: 26px;"></i>
            </div>
            <div style="font-size: 0.95rem; font-weight: 600; color: #f87171; text-align: center;">${data.message || 'Мост WhatsApp не активен'}</div>
            <div style="display: flex; gap: 8px; width: 100%;">
                <button class="btn-primary" onclick="handleRestartWhatsAppBridge()" style="flex: 1; justify-content: center; font-size: 0.85rem;">
                    <i class="fas fa-redo"></i> Перезапустить
                </button>
                <button class="btn-secondary" onclick="checkWhatsAppStatus(true)" style="justify-content: center; font-size: 0.85rem;">
                    <i class="fas fa-sync-alt"></i>
                </button>
            </div>
        </div>
    `;
    if (actions) actions.style.display = 'none';
}

async function handleResetWhatsAppSession() {
    const tenant = detectUserTenant();
    const cabinetTitle = getOwnCabinetTitle();

    if (!confirm(`Переподключить WhatsApp для кабинета «${cabinetTitle}»? Текущая привязка устройства будет сброшена, и потребуется отсканировать новый QR-код.`)) {
        return;
    }

    isResettingWhatsApp = true;
    isWaitingForQrScan = true;

    const container = document.getElementById('qr-container');
    const title = document.getElementById('qrModalTitle');
    const subtitle = document.getElementById('qrModalSubtitle');

    if (title) title.innerHTML = '<i class="fas fa-sync-alt fa-spin" style="color: #f59e0b; margin-right: 6px;"></i> Сброс сессии...';
    if (subtitle) subtitle.textContent = 'Удаление старой привязки и генерация нового QR-кода...';
    if (container) {
        container.innerHTML = `
            <div style="display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 36px 12px; gap: 14px;">
                <i class="fas fa-spinner fa-spin" style="font-size: 40px; color: #f59e0b;"></i>
                <div style="font-size: 1rem; font-weight: 600; color: #f0f6fc;">Сброс авторизации...</div>
            </div>
        `;
    }

    try {
        await fetch('/api/whatsapp/reset-session', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ business_type: tenant })
        });
    } catch (e) {
        console.error('Reset WhatsApp failed:', e);
    }

    if (qrModalPollInterval) clearInterval(qrModalPollInterval);
    let pollCount = 0;
    qrModalPollInterval = setInterval(async () => {
        pollCount++;
        const modal = document.getElementById('qrModal');
        if (!modal || !modal.classList.contains('active') || pollCount > 25) {
            clearInterval(qrModalPollInterval);
            qrModalPollInterval = null;
            return;
        }
        await checkWhatsAppStatus(true);
    }, 2000);
}

async function handleRestartWhatsAppBridge() {
    const tenant = detectUserTenant();
    isResettingWhatsApp = true;
    const container = document.getElementById('qr-container');
    if (container) {
        container.innerHTML = `
            <div style="display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 36px 12px; gap: 14px;">
                <i class="fas fa-spinner fa-spin" style="font-size: 38px; color: #3b82f6;"></i>
                <div style="font-size: 0.95rem; font-weight: 600; color: #f0f6fc;">Перезапуск шлюза WhatsApp...</div>
            </div>
        `;
    }
    try {
        await fetch('/api/whatsapp/restart-bridge', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ business_type: tenant })
        });
    } catch (e) {
        console.error('Restart bridge failed:', e);
    }
    setTimeout(() => {
        isResettingWhatsApp = false;
        checkWhatsAppStatus(true);
    }, 3000);
}

function showQrModal() {
    const channel = detectPrimaryChannel();
    if (channel === 'max_personal') {
        if (typeof showMaxPersonalModal === 'function') showMaxPersonalModal();
        return;
    }
    if (channel === 'maxbot') {
        if (typeof showTenantMaxBotModal === 'function') showTenantMaxBotModal();
        return;
    }
    const modal = document.getElementById('qrModal');
    if (modal) {
        modal.classList.add('active');
        checkWhatsAppStatus(true);

        if (qrModalPollInterval) clearInterval(qrModalPollInterval);
        qrModalPollInterval = setInterval(() => {
            if (modal.classList.contains('active')) {
                checkWhatsAppStatus(true);
            } else {
                clearInterval(qrModalPollInterval);
                qrModalPollInterval = null;
            }
        }, 3000);
    }
}

function closeQrModal() {
    const modal = document.getElementById('qrModal');
    if (modal) {
        modal.classList.remove('active');
    }
    if (qrModalPollInterval) {
        clearInterval(qrModalPollInterval);
        qrModalPollInterval = null;
    }
    isWaitingForQrScan = false;
    isResettingWhatsApp = false;
}

function updateWhatsAppAlertsUI(alertsEnabled) {
    const isEnabled = Boolean(alertsEnabled);
    currentTenantWaAlertsEnabled = isEnabled;

    const pill = document.getElementById('wa-alerts-pill');
    const pillIcon = document.getElementById('wa-alerts-icon');
    const pillText = document.getElementById('wa-alerts-text');

    if (pill) {
        if (isEnabled) {
            pill.style.background = 'rgba(34, 197, 94, 0.14)';
            pill.style.color = '#4ade80';
            pill.style.borderColor = 'rgba(34, 197, 94, 0.35)';
            pill.title = 'Оповещения в Telegram о неподключенном WhatsApp включены. Нажмите, чтобы отключить.';
        } else {
            pill.style.background = 'rgba(148, 163, 184, 0.14)';
            pill.style.color = '#94a3b8';
            pill.style.borderColor = 'rgba(148, 163, 184, 0.35)';
            pill.title = 'Оповещения в Telegram о неподключенном WhatsApp отключены. Нажмите, чтобы включить.';
        }
    }
    if (pillIcon) {
        pillIcon.className = isEnabled ? 'fas fa-bell' : 'fas fa-bell-slash';
    }
    if (pillText) {
        pillText.textContent = isEnabled ? 'Оповещения WA: Вкл' : 'Оповещения WA: Выкл';
    }

    const modalTitle = document.getElementById('waAlertsToggleTitle');
    const modalDesc = document.getElementById('waAlertsToggleDesc');
    const modalBtn = document.getElementById('waAlertsToggleBtn');

    if (modalTitle) {
        modalTitle.innerHTML = isEnabled
            ? '<i class="fas fa-bell" style="color: #4ade80;"></i> Оповещения в Telegram: Вкл'
            : '<i class="fas fa-bell-slash" style="color: #94a3b8;"></i> Оповещения в Telegram: Выкл';
    }
    if (modalDesc) {
        modalDesc.textContent = isEnabled
            ? 'Присылать уведомление, если WhatsApp отключился'
            : 'Оповещения о неподключенном WhatsApp отключены';
    }
    if (modalBtn) {
        if (isEnabled) {
            modalBtn.innerHTML = '<i class="fas fa-bell-slash"></i> Отключить';
            modalBtn.style.background = 'rgba(239, 68, 68, 0.14)';
            modalBtn.style.color = '#f87171';
            modalBtn.style.border = '1px solid rgba(239, 68, 68, 0.35)';
        } else {
            modalBtn.innerHTML = '<i class="fas fa-bell"></i> Включить';
            modalBtn.style.background = 'rgba(34, 197, 94, 0.15)';
            modalBtn.style.color = '#4ade80';
            modalBtn.style.border = '1px solid rgba(34, 197, 94, 0.35)';
        }
    }
}

async function handleToggleWhatsAppAlerts(event = null) {
    if (event && typeof event.stopPropagation === 'function') {
        event.stopPropagation();
    }
    const tenant = detectUserTenant();
    const nextEnabled = !currentTenantWaAlertsEnabled;

    const pill = document.getElementById('wa-alerts-pill');
    const modalBtn = document.getElementById('waAlertsToggleBtn');
    if (pill) pill.disabled = true;
    if (modalBtn) modalBtn.disabled = true;

    try {
        const res = await fetch('/api/whatsapp/alerts-settings', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ business_type: tenant, alerts_enabled: nextEnabled })
        });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        const savedEnabled = data.alerts_enabled !== false;
        updateWhatsAppAlertsUI(savedEnabled);

        if (typeof showToast === 'function') {
            showToast(
                savedEnabled
                    ? '🔔 Оповещения WhatsApp включены'
                    : '🔕 Оповещения о неподключенном WhatsApp отключены'
            );
        }
    } catch (e) {
        console.error('[WhatsApp Alerts Toggle Error]', e);
        if (typeof showToast === 'function') {
            showToast('Не удалось изменить настройку оповещений WhatsApp', 'error');
        }
    } finally {
        if (pill) pill.disabled = false;
        if (modalBtn) modalBtn.disabled = false;
    }
}
