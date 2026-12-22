/**
 * CRM Module: reactivator_chat.js
 * Chat workspace, manual messaging, AI draft handling and feedback
 */

        async function selectReactivationClient(phone, name, businessType = null) {
            selectedClientPhone = phone;
            selectedClientName = name;
            if (businessType) {
                currentChatData.businessType = businessType;
            } else {
                const targetClient = (allReactivationClients || []).find(c => c.phone === phone);
                if (targetClient && targetClient.business_type) {
                    currentChatData.businessType = targetClient.business_type;
                }
            }

            applyReactivationFilters();

            document.getElementById('chat-placeholder').style.display = 'none';
            const activeCont = document.getElementById('chat-active-container');
            activeCont.style.display = 'flex';

            document.getElementById('chat-client-name').textContent = name;
            document.getElementById('chat-client-phone').textContent = `+${phone}`;
            document.getElementById('manual-message-input').value = '';

            await loadChat(phone);

            if (chatPollIntervalId) clearInterval(chatPollIntervalId);
            chatPollIntervalId = setInterval(() => {
                const navElem = document.getElementById('nav-reactivator');
                if (navElem && navElem.classList.contains('active') && selectedClientPhone === phone) {
                    loadChat(phone, true);
                } else if (!navElem || !navElem.classList.contains('active')) {
                    clearInterval(chatPollIntervalId);
                    chatPollIntervalId = null;
                }
            }, 3000);
        }

        let currentChatData = {
            phone: null,
            sessionId: '',
            businessType: 'gladkaya',
            messages: [],
            dialogContexts: {}
        };

        async function loadChat(phone, silent = false) {
            try {
                let chatUrl = `/api/reactivation/chat/${phone}`;
                if (currentChatData && currentChatData.businessType) {
                    chatUrl += `?business_type=${encodeURIComponent(currentChatData.businessType)}`;
                }
                const res = await fetch(chatUrl);
                if (!res.ok) return;
                const data = await res.json();

                isAiPaused = data.ai_paused;
                selectedClientDraft = data.reactivation_message || '';

                const targetClient = allReactivationClients.find(c => c.phone === phone);
                if (targetClient && targetClient.status !== data.status) {
                    targetClient.status = data.status;
                    applyReactivationFilters();
                    fetchReactivationStats();
                }

                const badge = document.getElementById('chat-ai-status-badge');
                const btn = document.getElementById('btn-toggle-ai');

                if (badge) {
                    if (data.status === 'reactivated') {
                        badge.innerHTML = 'Записан <i class="fas fa-caret-down" style="font-size: 0.7rem; margin-left: 3px;"></i>';
                        badge.className = 'ai-status-indicator ai-status-reactivated';
                        if (btn) {
                            btn.style.display = 'inline-flex';
                            btn.innerHTML = isAiPaused ? '<i class="fas fa-play"></i> Включить ИИ' : '<i class="fas fa-pause"></i> Пауза ИИ';
                        }
                    } else if (data.is_sleeping || data.status === 'sleeping') {
                        badge.innerHTML = 'Спящий <i class="fas fa-caret-down" style="font-size: 0.7rem; margin-left: 3px;"></i>';
                        badge.className = 'ai-status-indicator ai-status-sleeping';
                        if (btn) btn.style.display = 'none';
                    } else if (isAiPaused || data.status === 'paused') {
                        badge.innerHTML = 'Пауза ИИ <i class="fas fa-caret-down" style="font-size: 0.7rem; margin-left: 3px;"></i>';
                        badge.className = 'ai-status-indicator ai-status-off';
                        if (btn) {
                            btn.style.display = 'inline-flex';
                            btn.innerHTML = '<i class="fas fa-play"></i> Включить ИИ';
                        }
                    } else {
                        badge.innerHTML = 'ИИ Активен <i class="fas fa-caret-down" style="font-size: 0.7rem; margin-left: 3px;"></i>';
                        badge.className = 'ai-status-indicator ai-status-on';
                        if (btn) {
                            btn.style.display = 'inline-flex';
                            btn.innerHTML = '<i class="fas fa-pause"></i> Пауза ИИ';
                        }
                    }
                }


                updateDraftTipVisibility();

                const container = document.getElementById('chat-history');
                const isAtBottom = container.scrollHeight - container.clientHeight <= container.scrollTop + 50;

                const messagesJson = JSON.stringify(data.messages || []);
                const hasChanged = (container.dataset.renderedPhone !== String(phone)) || (container.dataset.renderedMessages !== messagesJson);

                // If silent polling and data has not changed, don't wipe/re-render DOM
                if (silent && !hasChanged) {
                    return;
                }

                // Preserve any open correction editors & active user inputs
                const openCorrections = {};
                let activeCorrectionId = null;
                container.querySelectorAll('.chat-correction-box').forEach(box => {
                    if (box.style.display !== 'none' && box.style.display !== '') {
                        const ta = box.querySelector('textarea');
                        if (ta) {
                            openCorrections[box.id] = ta.value;
                            if (document.activeElement === ta) {
                                activeCorrectionId = ta.id;
                            }
                        }
                    }
                });

                container.innerHTML = '';
                if (!data.messages || data.messages.length === 0) {
                    container.innerHTML = '<div style="text-align: center; color: var(--text-muted); padding: 2rem;">Переписка отсутствует</div>';
                    container.dataset.renderedPhone = String(phone);
                    container.dataset.renderedMessages = messagesJson;
                    return;
                }

                const resolvedBiz = data.business_type || (window.currentUser && window.currentUser.business_type) || 'gladkaya';
                const ch = (window.currentUser?.ui_config?.primary_channel || '').toLowerCase();
                const defaultSid = (ch === 'max_personal' || resolvedBiz.toLowerCase() === 'test')
                    ? `max_personal_${phone}`
                    : (ch === 'maxbot' ? `maxbot_${phone}` : `whatsapp_${phone}@c.us`);
                currentChatData = {
                    phone: phone,
                    sessionId: data.session_id || defaultSid,
                    businessType: resolvedBiz,
                    messages: data.messages || [],
                    dialogContexts: {}
                };

                let lastUserQuery = '';

                data.messages.forEach((m, idx) => {
                    const bubble = document.createElement('div');
                    const role = m.role === 'user' ? 'client' : 'assistant';
                    bubble.className = `chat-bubble ${role}`;
                    
                    if (m.role === 'user') {
                        lastUserQuery = m.text || '';
                        const isMaster = Boolean(m.is_operator || m.sender === 'operator' || m.sender === 'master' || (m.text && m.text.startsWith('[Мастер]:')));
                        const senderHtml = isMaster
                            ? '<span class="chat-bubble-sender" style="color: #fbbf24; font-weight: 600;"><i class="fas fa-user-md"></i> Косметолог (смартфон)</span>'
                            : '<span class="chat-bubble-sender"><i class="fas fa-user"></i> Пациент</span>';
                        bubble.innerHTML = `
                            ${senderHtml}
                            <div class="chat-bubble-content">${formatChatMessage(m.text)}</div>
                        `;
                    } else {
                        const messageText = m.text || '';
                        
                        // Определяем цифрового сотрудника (Ресепшионист / Менеджер / Telegram)
                        const sidLower = (data.session_id || '').toLowerCase();
                        let employeeBadge = '<span class="chat-bubble-sender" style="color: #c084fc;"><i class="fas fa-robot"></i> Цифровой сотрудник</span>';
                        if (sidLower.startsWith('maxbot_') || m.channel === 'maxbot') {
                            employeeBadge = '<span class="chat-bubble-sender" style="color: #34d399; font-weight: 600;"><i class="fas fa-concierge-bell"></i> Ресепшионист MaxBot</span>';
                        } else if (sidLower.startsWith('max_personal_') || m.channel === 'max_personal') {
                            employeeBadge = '<span class="chat-bubble-sender" style="color: #60a5fa; font-weight: 600;"><i class="fas fa-user-tie"></i> Менеджер Заботы (MAX)</span>';
                        } else if (sidLower.startsWith('whatsapp_') || m.channel === 'whatsapp') {
                            employeeBadge = '<span class="chat-bubble-sender" style="color: #4ade80; font-weight: 600;"><i class="fab fa-whatsapp"></i> Менеджер Заботы (WA)</span>';
                        }
                        
                        // Мульти-тёрн сбор контекста: собираем предшествующие реплики (вопрос ассистента или клиента)
                        let contextLines = [];
                        const startK = Math.max(0, idx - 4);
                        for (let k = startK; k < idx; k++) {
                            const prevM = data.messages[k];
                            const pSender = prevM.role === 'user' ? 'Клиент' : 'Кира';
                            const pTxt = (prevM.text || '').trim();
                            if (pTxt) contextLines.push(`${pSender}: ${pTxt}`);
                        }
                        let dialogCtx = '';
                        if (contextLines.length > 1) {
                            dialogCtx = contextLines.slice(0, -1).join(' | ');
                        }
                        currentChatData.dialogContexts[idx] = dialogCtx;

                        bubble.innerHTML = `
                            ${employeeBadge}
                            <div class="chat-bubble-content">${formatChatMessage(messageText)}</div>
                            <div class="chat-bubble-actions" id="fb-actions-${idx}">
                                <span style="font-size:0.65rem; color:rgba(255,255,255,0.4); margin-right:auto;">Quality Flywheel:</span>
                                <button class="chat-fb-btn" title="Отличный ответ (добавить в Few-Shot)" onclick="submitMessageFeedback(this, ${idx}, 'positive')">
                                    <i class="fas fa-thumbs-up"></i>
                                </button>
                                <button class="chat-fb-btn" title="Неудачный ответ" onclick="submitMessageFeedback(this, ${idx}, 'negative')">
                                    <i class="fas fa-thumbs-down"></i>
                                </button>
                                <button class="chat-fb-btn" title="Исправить ответ и обучить бота" onclick="toggleCorrectionEditor(${idx})">
                                    <i class="fas fa-pen"></i> Эталон
                                </button>
                            </div>
                            <div class="chat-correction-box" id="correction-box-${idx}" style="display: none;">
                                <div style="font-size:0.7rem; color: #c4b5fd;">Эталонный ответ оператора для Few-Shot:</div>
                                <textarea id="correction-text-${idx}" rows="2">${escapeHtml(messageText)}</textarea>
                                <div class="chat-correction-actions">
                                    <button class="btn btn-secondary btn-sm" style="padding: 0.2rem 0.5rem; font-size: 0.72rem;" onclick="toggleCorrectionEditor(${idx})">Отмена</button>
                                    <button class="btn btn-primary btn-sm" style="padding: 0.2rem 0.5rem; font-size: 0.72rem; background: #8b5cf6;" onclick="submitCorrectionFeedback(${idx})">
                                        <i class="fas fa-check"></i> Сохранить в Few-Shot
                                    </button>
                                </div>
                            </div>
                        `;
                    }
                    container.appendChild(bubble);
                });

                // Restore open correction editors and their draft contents
                Object.keys(openCorrections).forEach(boxId => {
                    const box = document.getElementById(boxId);
                    if (box) {
                        box.style.display = 'flex';
                        const ta = box.querySelector('textarea');
                        if (ta && openCorrections[boxId] !== undefined) {
                            ta.value = openCorrections[boxId];
                        }
                    }
                });
                if (activeCorrectionId) {
                    const activeTa = document.getElementById(activeCorrectionId);
                    if (activeTa) {
                        activeTa.focus();
                    }
                }

                container.dataset.renderedPhone = String(phone);
                container.dataset.renderedMessages = messagesJson;

                if (!silent || isAtBottom) container.scrollTop = container.scrollHeight;
            } catch (e) { console.error(e); }
        }

        async function submitMessageFeedback(btn, arg1, arg2, botResponse, type, businessType, dialogContext = '') {
            try {
                let sessionId, userQuery, feedbackType, bizType, ctx, resp;
                if (typeof arg1 === 'number') {
                    const idx = arg1;
                    feedbackType = arg2;
                    const msg = (currentChatData && currentChatData.messages) ? currentChatData.messages[idx] : null;
                    resp = msg ? (msg.text || '') : '';
                    userQuery = '';
                    if (currentChatData && currentChatData.messages) {
                        for (let i = idx - 1; i >= 0; i--) {
                            if (currentChatData.messages[i]?.role === 'user') {
                                userQuery = currentChatData.messages[i].text || '';
                                break;
                            }
                        }
                    }
                    userQuery = userQuery || 'Диалог с клиентом';
                    sessionId = (currentChatData && currentChatData.sessionId) ? currentChatData.sessionId : '';
                    bizType = (currentChatData && currentChatData.businessType) ? currentChatData.businessType : 'gladkaya';
                    ctx = (currentChatData && currentChatData.dialogContexts) ? (currentChatData.dialogContexts[idx] || null) : null;
                } else {
                    sessionId = arg1;
                    userQuery = arg2;
                    resp = botResponse;
                    feedbackType = type;
                    bizType = businessType || 'gladkaya';
                    ctx = dialogContext || null;
                }

                const parent = btn.closest('.chat-bubble-actions');
                if (parent) {
                    const prevActive = parent.querySelectorAll('.active-positive, .active-negative');
                    prevActive.forEach(el => el.classList.remove('active-positive', 'active-negative'));
                }

                btn.classList.add(feedbackType === 'positive' ? 'active-positive' : 'active-negative');

                const payload = {
                    session_id: sessionId,
                    user_query: userQuery || 'Диалог с клиентом',
                    dialog_context: ctx,
                    bot_response: resp,
                    feedback_type: feedbackType,
                    score: feedbackType === 'positive' ? 1.0 : 0.0,
                    business_type: bizType,
                    channel: (sessionId || '').startsWith('max_personal_') ? 'max_personal' : ((sessionId || '').startsWith('maxbot_') ? 'maxbot' : (window.currentUser?.ui_config?.primary_channel || ((bizType || '').toLowerCase() === 'test' ? 'max_personal' : 'whatsapp'))),
                    promote_to_few_shot: (feedbackType === 'positive')
                };

                const res = await fetch('/api/feedback', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify(payload)
                });

                if (res.ok) {
                    if (parent) {
                        let badge = parent.querySelector('.chat-fb-status');
                        if (!badge) {
                            badge = document.createElement('span');
                            badge.className = 'chat-fb-status';
                            parent.appendChild(badge);
                        }
                        if (feedbackType === 'positive') {
                            badge.innerHTML = '<i class="fas fa-check-circle"></i> Few-Shot 👍';
                            badge.style.color = '#34d399';
                        } else {
                            badge.innerHTML = '<i class="fas fa-times-circle"></i> Фидбек 👎';
                            badge.style.color = '#f87171';
                        }
                    }
                    if (typeof showToast === 'function') {
                        showToast(feedbackType === 'positive' ? '✨ Ответ оценен и добавлен в Quality Flywheel Few-Shot!' : 'Оценка зафиксирована для маховика качества');
                    }
                    if (typeof loadQualityFlywheelData === 'function') {
                        loadQualityFlywheelData();
                    }
                }
            } catch (e) {
                console.error('Feedback error:', e);
            }
        }

        function toggleCorrectionEditor(idx) {
            const box = document.getElementById(`correction-box-${idx}`);
            if (box) {
                const isHidden = (box.style.display === 'none' || !box.style.display);
                box.style.display = isHidden ? 'flex' : 'none';
                if (isHidden) {
                    const ta = document.getElementById(`correction-text-${idx}`);
                    if (ta) {
                        setTimeout(() => {
                            ta.focus();
                            ta.setSelectionRange(ta.value.length, ta.value.length);
                        }, 50);
                    }
                }
            }
        }

        async function submitCorrectionFeedback(idx, sessionId, userQuery, businessType, dialogContext = '') {
            const textarea = document.getElementById(`correction-text-${idx}`);
            const correctedText = (textarea?.value || '').trim();
            if (!correctedText) return;

            if (!sessionId && currentChatData) {
                sessionId = currentChatData.sessionId;
                businessType = currentChatData.businessType || 'gladkaya';
                dialogContext = (currentChatData.dialogContexts && currentChatData.dialogContexts[idx]) ? currentChatData.dialogContexts[idx] : null;
                let q = '';
                if (currentChatData.messages) {
                    for (let i = idx - 1; i >= 0; i--) {
                        if (currentChatData.messages[i]?.role === 'user') {
                            q = currentChatData.messages[i].text || '';
                            break;
                        }
                    }
                }
                userQuery = q || 'Диалог с клиентом';
            }

            const actionsBox = document.getElementById(`fb-actions-${idx}`);
            try {
                const payload = {
                    session_id: sessionId,
                    user_query: userQuery || 'Диалог с клиентом',
                    dialog_context: dialogContext || null,
                    bot_response: correctedText,
                    correction_text: correctedText,
                    feedback_type: 'correction',
                    score: 1.0,
                    business_type: businessType || 'gladkaya',
                    channel: (sessionId || '').startsWith('max_personal_') ? 'max_personal' : ((sessionId || '').startsWith('maxbot_') ? 'maxbot' : (window.currentUser?.ui_config?.primary_channel || ((businessType || '').toLowerCase() === 'test' ? 'max_personal' : 'whatsapp'))),
                    promote_to_few_shot: true
                };

                const res = await fetch('/api/feedback', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify(payload)
                });

                if (res.ok) {
                    toggleCorrectionEditor(idx);
                    if (actionsBox) {
                        let badge = actionsBox.querySelector('.chat-fb-status');
                        if (!badge) {
                            badge = document.createElement('span');
                            badge.className = 'chat-fb-status';
                            actionsBox.appendChild(badge);
                        }
                        badge.innerHTML = '<i class="fas fa-star"></i> Эталон Few-Shot ✨';
                        badge.style.color = '#a78bfa';
                    }
                    if (typeof showToast === 'function') {
                        showToast('🌟 Эталонный ответ сохранен в Few-Shot базу Quality Flywheel!');
                    }
                    if (typeof loadQualityFlywheelData === 'function') {
                        loadQualityFlywheelData();
                    }
                }
            } catch (e) {
                console.error('Correction submit error:', e);
            }
        }

        async function toggleAI() {
            if (!selectedClientPhone) return;
            const newState = !isAiPaused;
            try {
                const res = await fetch(`/api/reactivation/chat/${selectedClientPhone}/toggle_ai?ai_paused=${newState}`, {method: 'POST'});
                if (res.ok) {
                    fetchReactivationStats();
                    fetchReactivationClients();
                    loadChat(selectedClientPhone);
                }
            } catch (e) { console.error(e); }
        }

        function autoResizeTextarea(el) {
            if (!el) return;
            el.style.height = 'auto';
            const newHeight = Math.min(Math.max(el.scrollHeight, 130), 400);
            el.style.height = newHeight + 'px';
        }

        function buildPersonalizedMessageForClient(clientObj, promptTemplate) {
            const promptVal = (promptTemplate !== undefined ? promptTemplate : (document.getElementById('campaign-prompt')?.value || '')).trim();
            const client = clientObj || (allReactivationClients || []).find(c => c.phone === selectedClientPhone) || { name: selectedClientName || 'Клиент', phone: selectedClientPhone };
            
            if (!promptVal) {
                return selectedClientDraft || client.generated_message || '';
            }

            const rawMode = document.getElementById('broadcast-opt-raw')?.checked || false;
            const inclFooter = document.getElementById('broadcast-opt-footer')?.checked !== false;
            const inclName = document.getElementById('broadcast-opt-name')?.checked !== false;
            
            // Интеллектуальное извлечение имени вместо примитивного split(' ')[0]
            const rawName = client.name || selectedClientName || client.first_name || '';
            const firstName = typeof window.extractFirstName === 'function'
                ? window.extractFirstName(rawName)
                : (client.first_name || (rawName.trim().split(' ')[0] || 'Клиент'));
            
            const balance = client.balance || '0 ₽';
            const lastProcedure = client.last_procedure || client.previous_service || 'процедура';
            const cream = client.last_cream || 'крем для лица';

            let msg = promptVal;
            if (inclName && firstName && firstName !== 'Клиент') {
                msg = msg.replace(/\{имя\}|\{name\}|\{Имя\}/g, firstName);
            } else if (inclName && firstName) {
                msg = msg.replace(/\{имя\}|\{name\}|\{Имя\}/g, firstName);
            } else {
                // Если галочка "По имени" выключена
                msg = msg.replace(/,?\s*(\{имя\}|\{name\}|\{Имя\})/g, '');
            }

            msg = msg
                .replace(/\{баланс\}|\{deposit\}|\{депозит\}/gi, balance)
                .replace(/\{процедура\}|\{service\}/gi, lastProcedure)
                .replace(/\{крем\}|\{cream\}/gi, cream);

            if (!rawMode) {
                const lower = msg.toLowerCase();
                const hasGreeting = lower.includes('здравствуй') || lower.includes('привет') || lower.includes('добр');
                if (!hasGreeting) {
                    if (inclName && firstName && firstName !== 'Клиент') {
                        msg = `Здравствуйте, ${firstName}! 🌸\n\n` + msg;
                    } else {
                        msg = `Здравствуйте! 🌸\n\n` + msg;
                    }
                }
                if (inclFooter) {
                    const currentBiz = ((window.currentUser && window.currentUser.business_type) || 'gladkaya').toLowerCase();
                    let contactLine = '📍 ИП Гладкая | Косметология & Уход за кожей';
                    if (['forma', 'salon', 'potapova', 'forma_potapova'].includes(currentBiz)) {
                        contactLine = '📍 Центр красоты и подологии «Форма» | г. Волгодонск, ул. Молодёжная, 7 и Ленина, 111';
                    } else if (['it_school', 'school', 'new_generation', 'cyberschool'].includes(currentBiz)) {
                        contactLine = '📍 Международная КиберШкола KIBERone';
                    } else if (['test', 'test_max', 'alexandra_rehearsal'].includes(currentBiz)) {
                        contactLine = '📍 Кабинет эстетической косметологии (тестовый контур)';
                    }
                    const stopLine = '___\nЕсли вы отказываетесь получать сообщения, напишите СТОП';

                    const hasOptOutRegex = /(?:отказываетесь\s+получать|(?:напишите|отправьте|ответьте|пришлите|введите|слово|команд[ауы])\s*[«"'—–:-]?\s*стоп(?:\s|$|[»"'.,!])|отпис(?:аться|ки|ка).*стоп|стоп.*отпис(?:аться|ки|ка))/i;
                    const hasContact = msg.includes('📍');
                    const hasStop = hasOptOutRegex.test(msg);

                    const bottomLines = [];
                    if (!hasContact) bottomLines.push(contactLine);
                    if (!hasStop) bottomLines.push(stopLine);
                    if (bottomLines.length > 0) {
                        msg = msg.trimEnd() + '\n\n' + bottomLines.join('\n');
                    }
                }
            }
            return msg;
        }

        function updateDraftTipVisibility() {
            const draftTip = document.getElementById('draft-tip');
            const tipText = document.getElementById('draft-tip-text');
            if (!draftTip) return;

            const promptVal = (document.getElementById('campaign-prompt')?.value || '').trim();
            const client = (allReactivationClients || []).find(c => c.phone === selectedClientPhone) || { name: selectedClientName };
            const rawName = selectedClientName || client.name || client.first_name || '';
            const firstName = typeof window.extractFirstName === 'function'
                ? window.extractFirstName(rawName)
                : (client.first_name || (rawName.trim().split(' ')[0] || 'Клиента'));

            if (promptVal) {
                draftTip.style.display = 'flex';
                if (tipText) {
                    tipText.innerHTML = `💡 Вставить ваш текст рассылки из Пульта (для <b>${escapeHtml(firstName)}</b>)`;
                }
            } else if (selectedClientDraft) {
                draftTip.style.display = 'flex';
                if (tipText) {
                    tipText.textContent = '💡 Есть сохраненный черновик для рассылки';
                }
            } else {
                draftTip.style.display = 'none';
            }
        }

        function useDraftMessage() {
            const promptVal = (document.getElementById('campaign-prompt')?.value || '').trim();
            const client = (allReactivationClients || []).find(c => c.phone === selectedClientPhone) || { name: selectedClientName, phone: selectedClientPhone };
            
            let messageToInsert = '';
            if (promptVal) {
                messageToInsert = buildPersonalizedMessageForClient(client, promptVal);
            } else if (selectedClientDraft) {
                messageToInsert = selectedClientDraft;
            }

            if (messageToInsert) {
                const input = document.getElementById('manual-message-input');
                input.value = messageToInsert;
                document.getElementById('draft-tip').style.display = 'none';
                autoResizeTextarea(input);

                // Опционально обновляем черновик в БД для этого контакта, чтобы при перезагрузке он был актуальным
                if (selectedClientPhone) {
                    selectedClientDraft = messageToInsert;
                    fetch('/api/reactivation/start', {
                        method: 'POST',
                        headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({
                            segment: 'custom',
                            prompt: promptVal || messageToInsert,
                            target_phones: [selectedClientPhone],
                            raw_mode: document.getElementById('broadcast-opt-raw')?.checked || false,
                            include_footer: document.getElementById('broadcast-opt-footer')?.checked !== false,
                            include_name: document.getElementById('broadcast-opt-name')?.checked !== false
                        })
                    }).catch(e => console.error('Silent draft sync error:', e));
                }
            }
        }

        async function clearClientDraft() {
            if (!selectedClientPhone) return;
            try {
                const res = await fetch(`/api/reactivation/chat/${selectedClientPhone}/clear_draft`, { method: 'POST' });
                if (res.ok) {
                    selectedClientDraft = '';
                    const promptVal = (document.getElementById('campaign-prompt')?.value || '').trim();
                    if (!promptVal) {
                        document.getElementById('draft-tip').style.display = 'none';
                    } else {
                        updateDraftTipVisibility();
                    }
                    if (typeof showToast === 'function') {
                        showToast('Черновик удален');
                    }
                }
            } catch (e) {
                console.error('Error clearing draft:', e);
            }
        }

        async function sendManualMessage() {
            if (!selectedClientPhone) return;
            const input = document.getElementById('manual-message-input');
            const text = input.value.trim();
            if (!text) return;

            try {
                const res = await fetch(`/api/reactivation/chat/${selectedClientPhone}/send`, {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({text: text})
                });
                if (res.ok) {
                    input.value = '';
                    autoResizeTextarea(input);
                    fetchReactivationStats();
                    fetchReactivationClients();
                    loadChat(selectedClientPhone);
                }
            } catch (e) { console.error(e); }
        }

        function recordClientBooking() {
            if (!selectedClientPhone) return;
            switchMainTab('bookings');
            openBookingModal({
                name: selectedClientName,
                phone: selectedClientPhone
            });
        }

        function toggleStatusMenu(e) {
            if (e) {
                e.preventDefault();
                e.stopPropagation();
            }
            const menu = document.getElementById('chat-status-menu');
            if (menu) {
                menu.style.display = (menu.style.display === 'none' || !menu.style.display) ? 'block' : 'none';
            }
        }

        // Закрытие меню смены статуса при клике вне его области
        document.addEventListener('click', (e) => {
            const wrapper = document.querySelector('.status-dropdown-wrapper');
            const menu = document.getElementById('chat-status-menu');
            if (menu && menu.style.display === 'block' && wrapper && !wrapper.contains(e.target)) {
                menu.style.display = 'none';
            }
        });

        async function resetClientStatusOnly() {
            if (!selectedClientPhone) return;
            const menu = document.getElementById('chat-status-menu');
            if (menu) menu.style.display = 'none';

            if (!confirm(`Сбросить статус для клиента ${selectedClientName}?\n(Отметка 'Записан' и пауза ИИ будут сняты, история сообщений сохранится)`)) return;

            try {
                const res = await fetch(`/api/reactivation/chat/${encodeURIComponent(selectedClientPhone)}/reset_status`, {
                    method: 'POST'
                });
                if (res.ok) {
                    if (typeof showToast === 'function') {
                        showToast(`✅ Статус для ${selectedClientName} успешно сброшен`);
                    }
                    await fetchReactivationStats();
                    await fetchReactivationClients();
                    await loadChat(selectedClientPhone);
                } else {
                    const err = await res.json().catch(() => ({}));
                    if (typeof showToast === 'function') {
                        showToast(`Ошибка: ${err.detail || 'Не удалось сбросить статус'}`, 'error');
                    }
                }
            } catch (e) {
                console.error(e);
                if (typeof showToast === 'function') {
                    showToast('Сетевая ошибка при сбросе статуса', 'error');
                }
            }
        }

        async function resetClientFullHistory() {
            if (!selectedClientPhone) return;
            const menu = document.getElementById('chat-status-menu');
            if (menu) menu.style.display = 'none';

            if (!confirm(`⚠️ ВНИМАНИЕ: полностью очистить переписку и сбросить статус для ${selectedClientName}?`)) return;

            try {
                const res = await fetch(`/api/reactivation/chat/${encodeURIComponent(selectedClientPhone)}/reset`, {
                    method: 'POST'
                });
                if (res.ok) {
                    if (typeof showToast === 'function') {
                        showToast(`🗑️ История переписки и статус для ${selectedClientName} полностью очищены`);
                    }
                    await fetchReactivationStats();
                    await fetchReactivationClients();
                    await loadChat(selectedClientPhone);
                } else {
                    const err = await res.json().catch(() => ({}));
                    if (typeof showToast === 'function') {
                        showToast(`Ошибка: ${err.detail || 'Не удалось очистить историю'}`, 'error');
                    }
                }
            } catch (e) {
                console.error(e);
                if (typeof showToast === 'function') {
                    showToast('Сетевая ошибка при очистке истории', 'error');
                }
            }
        }

        // Совместимость со старыми вызовами
        async function resetClientStatus() {
            return resetClientStatusOnly();
        }

        async function setManualStatus(targetStatus) {
            if (!selectedClientPhone) return;
            const menu = document.getElementById('chat-status-menu');
            if (menu) menu.style.display = 'none';

            try {
                const res = await fetch(`/api/reactivation/chat/${encodeURIComponent(selectedClientPhone)}/set_status`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ status: targetStatus })
                });
                if (res.ok) {
                    const statusTitles = {
                        'active': 'ИИ Активен',
                        'paused': 'Пауза ИИ (Ручной)',
                        'reactivated': 'Записан',
                        'sleeping': 'Спящий'
                    };
                    if (typeof showToast === 'function') {
                        showToast(`Статус клиента изменен на: ${statusTitles[targetStatus] || targetStatus}`);
                    }
                    await fetchReactivationStats();
                    await fetchReactivationClients();
                    await loadChat(selectedClientPhone);
                } else {
                    const err = await res.json().catch(() => ({}));
                    if (typeof showToast === 'function') {
                        showToast(`Ошибка: ${err.detail || 'Не удалось изменить статус'}`, 'error');
                    }
                }
            } catch (e) {
                console.error(e);
                if (typeof showToast === 'function') {
                    showToast('Сетевая ошибка при смене статуса', 'error');
                }
            }
        }


