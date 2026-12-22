/**
 * CRM Module: telephony.js
 * Extracted during architectural refactoring
 */

        // ====================================================================
        // TELEPHONY CALL-TO-CHAT BRIDGE LOGIC
        // ====================================================================
        let allTelephonyEvents = [];

        async function loadTelephonyData() {
            try {
                // 1. Загрузка настроек и статистики
                const res = await fetch('/api/telephony/settings');
                if (res.ok) {
                    const data = await res.json();
                    const s = data.settings || {};
                    const st = data.stats || {};

                    // Заполнение формы
                    const enabledToggle = document.getElementById('bridgeEnabledToggle');
                    const enabledLabel = document.getElementById('bridgeEnabledLabel');
                    if (enabledToggle) {
                        enabledToggle.checked = Boolean(s.enabled);
                        enabledLabel.textContent = s.enabled ? 'Активен' : 'Отключен';
                        enabledLabel.style.color = s.enabled ? 'var(--accent-green)' : 'var(--text-muted)';
                    }

                    if (document.getElementById('bridgePreferredChannel')) document.getElementById('bridgePreferredChannel').value = s.preferred_channel || 'whatsapp_first';
                    if (document.getElementById('bridgeTgUsername')) document.getElementById('bridgeTgUsername').value = s.telegram_bot_username || '';
                    if (document.getElementById('bridgeWaPhone')) document.getElementById('bridgeWaPhone').value = s.whatsapp_phone || '';
                    if (document.getElementById('bridgeSmsProvider')) document.getElementById('bridgeSmsProvider').value = s.sms_provider || 'mock';
                    if (document.getElementById('bridgeSmsApiKey')) document.getElementById('bridgeSmsApiKey').value = s.sms_api_key || '';
                    if (document.getElementById('bridgeMessageTemplate')) document.getElementById('bridgeMessageTemplate').value = s.message_template || '';
                    
                    // Webhook URL
                    const webhookUrlInput = document.getElementById('telephonyWebhookUrl');
                    if (webhookUrlInput) {
                        webhookUrlInput.value = window.location.origin + (data.webhook_url || '/api/telephony/webhook?business_type=gladkaya');
                    }

                    // Статистика
                    if (document.getElementById('stat-calls-total')) document.getElementById('stat-calls-total').textContent = st.total_calls || 0;
                    if (document.getElementById('stat-calls-wa')) document.getElementById('stat-calls-wa').textContent = st.converted_whatsapp || 0;
                    if (document.getElementById('stat-calls-sms')) document.getElementById('stat-calls-sms').textContent = st.converted_sms || 0;
                    if (document.getElementById('stat-calls-bookings')) document.getElementById('stat-calls-bookings').textContent = st.converted_bookings || 0;
                    if (document.getElementById('stat-calls-cr')) document.getElementById('stat-calls-cr').textContent = (st.conversion_rate_pct || 0) + '%';
                }

                // 2. Загрузка журнала событий
                const eventsRes = await fetch('/api/telephony/events');
                if (eventsRes.ok) {
                    allTelephonyEvents = await eventsRes.json();
                    renderTelephonyEventsTable(allTelephonyEvents);
                }
            } catch (err) {
                console.error('Ошибка загрузки данных моста телефонии:', err);
            }
        }

        function renderTelephonyEventsTable(events) {
            const tbody = document.getElementById('telephonyEventsTbody');
            if (!tbody) return;

            if (!events || events.length === 0) {
                tbody.innerHTML = '<tr><td colspan="8" style="text-align: center; color: var(--text-muted); padding: 2rem;">Пока нет перехваченных звонков. Нажмите "Тестовый звонок" для проверки.</td></tr>';
                return;
            }

            tbody.innerHTML = events.map((ev, idx) => {
                const dateStr = ev.created_at ? new Date(ev.created_at).toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }) : '—';
                const phoneFormatted = ev.caller_phone ? ('+7 (' + ev.caller_phone.slice(1,4) + ') ' + ev.caller_phone.slice(4,7) + '-' + ev.caller_phone.slice(7,9) + '-' + ev.caller_phone.slice(9,11)) : (ev.raw_phone || '—');
                
                let statusBadge = '<span class="badge" style="background: rgba(16, 185, 129, 0.15); color: #10b981; border: 1px solid rgba(16, 185, 129, 0.3);"><i class="fas fa-check"></i> Отправлено</span>';
                if (ev.status === 'rate_limited') {
                    statusBadge = '<span class="badge" style="background: rgba(245, 158, 11, 0.15); color: #f59e0b; border: 1px solid rgba(245, 158, 11, 0.3);"><i class="fas fa-history"></i> Повтор (Rate Limit)</span>';
                } else if (ev.status === 'disabled') {
                    statusBadge = '<span class="badge" style="background: rgba(100, 116, 139, 0.15); color: #94a3b8;"><i class="fas fa-ban"></i> Мост выключен</span>';
                } else if (ev.status === 'invalid_phone') {
                    statusBadge = '<span class="badge" style="background: rgba(239, 68, 68, 0.15); color: #ef4444;"><i class="fas fa-times"></i> Ошибка номера</span>';
                }

                let channelBadge = '<span style="color: var(--text-muted); font-size: 0.8rem;">—</span>';
                if (ev.channel_used && ev.channel_used.includes('whatsapp')) {
                    channelBadge = '<span style="color: var(--accent-green); font-weight: 600; font-size: 0.85rem;"><i class="fab fa-whatsapp"></i> WhatsApp</span>';
                } else if (ev.channel_used && ev.channel_used.includes('sms')) {
                    channelBadge = '<span style="color: var(--accent-yellow); font-weight: 600; font-size: 0.85rem;"><i class="fas fa-sms"></i> SMS</span>';
                }

                return `
                    <tr>
                        <td style="color: var(--text-muted); font-size: 0.82rem;">${idx + 1}</td>
                        <td style="font-size: 0.85rem; font-weight: 500;">${dateStr}</td>
                        <td>
                            <strong style="color: #f8fafc; font-family: monospace; font-size: 0.9rem;">${phoneFormatted}</strong>
                        </td>
                        <td style="font-size: 0.82rem; color: var(--text-muted); text-transform: uppercase;">
                            <i class="fas fa-broadcast-tower" style="margin-right: 4px; color: #3b82f6;"></i>${escapeHtml(ev.provider || 'Webhook')}
                        </td>
                        <td>${channelBadge}</td>
                        <td>${statusBadge}</td>
                        <td style="max-width: 260px; font-size: 0.8rem; color: var(--text-muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;" title="${escapeHtml(ev.message_sent || '')}">
                            ${escapeHtml(ev.message_sent || '—')}
                        </td>
                        <td style="text-align: right;">
                            <a href="tel:+${ev.caller_phone}" class="btn-action" style="display: inline-flex; align-items: center; justify-content: center; width: 32px; height: 32px; border-radius: 8px; background: rgba(59, 130, 246, 0.15); color: #3b82f6;" title="Позвонить клиенту">
                                <i class="fas fa-phone"></i>
                            </a>
                        </td>
                    </tr>
                `;
            }).join('');
        }

        function filterTelephonyEventsTable() {
            const query = (document.getElementById('telephonySearchInput')?.value || '').toLowerCase().trim();
            if (!query) {
                renderTelephonyEventsTable(allTelephonyEvents);
                return;
            }
            const filtered = allTelephonyEvents.filter(ev => 
                (ev.caller_phone && ev.caller_phone.toLowerCase().includes(query)) ||
                (ev.raw_phone && ev.raw_phone.toLowerCase().includes(query)) ||
                (ev.provider && ev.provider.toLowerCase().includes(query)) ||
                (ev.message_sent && ev.message_sent.toLowerCase().includes(query))
            );
            renderTelephonyEventsTable(filtered);
        }

        async function handleSaveTelephonySettings(e) {
            if (e) e.preventDefault();
            const payload = {
                enabled: document.getElementById('bridgeEnabledToggle')?.checked ?? true,
                preferred_channel: document.getElementById('bridgePreferredChannel')?.value || 'whatsapp_first',
                telegram_bot_username: document.getElementById('bridgeTgUsername')?.value || '',
                whatsapp_phone: document.getElementById('bridgeWaPhone')?.value || '',
                sms_provider: document.getElementById('bridgeSmsProvider')?.value || 'mock',
                sms_api_key: document.getElementById('bridgeSmsApiKey')?.value || '',
                message_template: document.getElementById('bridgeMessageTemplate')?.value || ''
            };

            try {
                const res = await fetch('/api/telephony/settings', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payload)
                });
                if (res.ok) {
                    alert('✅ Настройки моста перевода звонков успешно сохранены!');
                    loadTelephonyData();
                } else {
                    const err = await res.json();
                    alert('❌ Ошибка сохранения: ' + (err.detail || 'Не удалось сохранить'));
                }
            } catch (err) {
                console.error(err);
                alert('❌ Ошибка сети при сохранении настроек');
            }
        }

        async function saveTelephonySettingsQuick() {
            const toggle = document.getElementById('bridgeEnabledToggle');
            const label = document.getElementById('bridgeEnabledLabel');
            if (label && toggle) {
                label.textContent = toggle.checked ? 'Активен' : 'Отключен';
                label.style.color = toggle.checked ? 'var(--accent-green)' : 'var(--text-muted)';
            }
            await handleSaveTelephonySettings();
        }

        function copyTelephonyWebhook() {
            const input = document.getElementById('telephonyWebhookUrl');
            if (!input) return;
            navigator.clipboard.writeText(input.value).then(() => {
                alert('✅ Webhook URL скопирован в буфер обмена!\n\nВставьте его в личный кабинет вашей телефонии (МТС, Мегафон, Mango, Zadarma).');
            }).catch(() => {
                prompt('Скопируйте URL вручную:', input.value);
            });
        }

        // --- Test Call Modal ---
        function openTestCallModal() {
            const m = document.getElementById('testCallModal');
            const alertBox = document.getElementById('testCallResultAlert');
            if (alertBox) alertBox.style.display = 'none';
            if (m) m.classList.add('active');
        }

        function closeTestCallModal() {
            const m = document.getElementById('testCallModal');
            if (m) m.classList.remove('active');
        }

        async function handleExecuteTestCall(e) {
            e.preventDefault();
            const phone = document.getElementById('testCallPhoneInput')?.value || '';
            const provider = document.getElementById('testCallProviderSelect')?.value || 'mts_exolve';
            const alertBox = document.getElementById('testCallResultAlert');
            const submitBtn = document.getElementById('testCallSubmitBtn');

            if (!phone) return;

            if (submitBtn) {
                submitBtn.disabled = true;
                submitBtn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Выполняется...';
            }

            try {
                const res = await fetch('/api/telephony/test-call', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        phone: phone,
                        provider: provider,
                        call_type: 'missed',
                        force: true
                    })
                });

                const data = await res.json();
                if (alertBox) {
                    alertBox.style.display = 'block';
                    if (data.success) {
                        alertBox.style.background = 'rgba(16, 185, 129, 0.15)';
                        alertBox.style.border = '1px solid rgba(16, 185, 129, 0.3)';
                        alertBox.style.color = '#10b981';
                        alertBox.innerHTML = `
                            <strong>✅ Пропущенный звонок успешно перехвачен!</strong><br>
                            📞 <b>Клиент:</b> ${data.formatted_phone || data.phone}<br>
                            💬 <b>Канал:</b> ${(data.channels || []).join(', ').toUpperCase() || 'MOCK'}<br>
                            ✉️ <b>Текст автоответа:</b><br>
                            <i>"${escapeHtml(data.message || '')}"</i>
                        `;
                    } else {
                        alertBox.style.background = 'rgba(239, 68, 68, 0.15)';
                        alertBox.style.border = '1px solid rgba(239, 68, 68, 0.3)';
                        alertBox.style.color = '#ef4444';
                        alertBox.innerHTML = `<strong>❌ Ошибка:</strong> ${escapeHtml(data.error || data.message || 'Не удалось обработать вызов')}`;
                    }
                }
                loadTelephonyData();
            } catch (err) {
                console.error(err);
                if (alertBox) {
                    alertBox.style.display = 'block';
                    alertBox.style.background = 'rgba(239, 68, 68, 0.15)';
                    alertBox.style.color = '#ef4444';
                    alertBox.innerHTML = '<strong>❌ Ошибка сети</strong>';
                }
            } finally {
                if (submitBtn) {
                    submitBtn.disabled = false;
                    submitBtn.innerHTML = '<i class="fas fa-paper-plane"></i> Запустить симуляцию';
                }
            }
        }

