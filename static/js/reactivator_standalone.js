        // Global variables
        let allClients = [];
        let filteredClients = [];
        let selectedBroadcastPhones = new Set();
        let activeFilter = 'all';
        let selectedClientPhone = null;
        let selectedClientName = null;
        let selectedClientDraft = '';
        let chatPollIntervalId = null;
        let campaignInProgress = false;

        // On document load
        document.addEventListener('DOMContentLoaded', init);

        async function init() {
            await refreshData();
        }

        // Fetch fresh stats and client table
        async function refreshData() {
            addLog('Обновление данных с сервера...', 'system');
            await refreshStats();
            await loadClients();
            if (selectedClientPhone) {
                await loadChat(selectedClientPhone);
            }
        }

        // Load stats cards
        async function refreshStats() {
            try {
                const response = await fetch('/api/reactivation/stats');
                if (!response.ok) throw new Error('Ошибка получения статистики');
                const stats = await response.json();

                document.getElementById('total-clients').textContent = stats.sleeping;
                document.getElementById('with-deposit').textContent = stats.clients_with_deposit;
                document.getElementById('active-count').textContent = stats.active;
                document.getElementById('paused-count').textContent = stats.paused;
                document.getElementById('reactivated-count').textContent = stats.reactivated;
                document.getElementById('campaign-roi').textContent = `${stats.roi.toLocaleString()} ₽`;

                // Обновляем чип "На паузе" и баннер-предупреждение
                const pausedCount = stats.paused || 0;
                const chipPaused = document.getElementById('chip-paused');
                if (chipPaused) {
                    chipPaused.innerHTML = pausedCount > 0 ? `На паузе <span class="badge-chip-count">${pausedCount}</span>` : 'На паузе';
                }

                const banner = document.getElementById('paused-alert-banner');
                const bannerText = document.getElementById('paused-alert-text');
                if (banner && bannerText) {
                    if (pausedCount > 0) {
                        banner.style.display = 'flex';
                        bannerText.textContent = `⚠️ Внимание: ${pausedCount} клиент(ов) на паузе ожидает(ют) ответа человека! Нажмите для фильтрации.`;
                    } else {
                        banner.style.display = 'none';
                    }
                }
            } catch (error) {
                console.error(error);
                addLog('Не удалось обновить статистику: ' + error.message, 'error');
            }
        }

        // Load clients list
        async function loadClients() {
            try {
                const response = await fetch('/api/reactivation/clients');
                if (!response.ok) throw new Error('Ошибка при загрузке клиентов');
                const data = await response.json();
                
                allClients = data;
                applyFilters();
            } catch (error) {
                console.error(error);
                document.getElementById('client-table-body').innerHTML = 
                    `<tr><td colspan="6" style="text-align: center; padding: 40px; color: #ff7675;">Ошибка загрузки клиентов: ${error.message}</td></tr>`;
            }
        }

        // Render client rows
        function renderClients(clientsList) {
            const tbody = document.getElementById('client-table-body');
            tbody.innerHTML = '';

            if (clientsList.length === 0) {
                tbody.innerHTML = '<tr><td colspan="6" style="text-align: center; padding: 40px; color: #a0aec0;">Клиенты не найдены</td></tr>';
                updateFinalSelectionUI();
                return;
            }

            clientsList.forEach(client => {
                const row = document.createElement('tr');
                const isSelected = selectedClientPhone === client.phone;
                const isChecked = selectedBroadcastPhones.has(client.phone);

                if (isSelected) row.classList.add('selected');
                if (isChecked) row.classList.add('broadcast-selected');
                
                row.onclick = () => selectClient(client.phone, client.name);

                let statusBadge = '';
                if (client.status === 'reactivated') {
                    statusBadge = '<span class="status-badge badge-reactivated">Записан</span>';
                } else if (client.status === 'active') {
                    statusBadge = '<span class="status-badge badge-active">Активен ИИ</span>';
                } else if (client.status === 'paused') {
                    statusBadge = '<span class="status-badge badge-paused">Пауза ИИ</span>';
                } else {
                    statusBadge = '<span class="status-badge badge-sleeping">Спит</span>';
                }

                row.innerHTML = `
                    <td style="text-align: center; width: 40px;" onclick="event.stopPropagation()">
                        <input type="checkbox" class="client-cb" ${isChecked ? 'checked' : ''} onchange="toggleFinalClientSelection('${escapeHtml(client.phone)}', this.checked)">
                    </td>
                    <td><strong>${escapeHtml(client.name)}</strong></td>
                    <td><code>${escapeHtml(client.phone)}</code></td>
                    <td>${escapeHtml(client.balance)}</td>
                    <td>${escapeHtml(client.previous_service)}</td>
                    <td>${statusBadge}</td>
                `;
                tbody.appendChild(row);
            });

            updateFinalSelectionUI();
        }

        function toggleFinalClientSelection(phone, checked) {
            if (checked) {
                selectedBroadcastPhones.add(phone);
            } else {
                selectedBroadcastPhones.delete(phone);
            }
            updateFinalSelectionUI();
            updateFinalTableCheckedRows();
        }

        function selectAllFilteredFinalClients() {
            filteredClients.forEach(c => {
                if (c.phone) selectedBroadcastPhones.add(c.phone);
            });
            updateFinalSelectionUI();
            updateFinalTableCheckedRows();
        }

        function selectTopNFinalClients(n) {
            const topList = filteredClients.slice(0, n);
            topList.forEach(c => {
                if (c.phone) selectedBroadcastPhones.add(c.phone);
            });
            updateFinalSelectionUI();
            updateFinalTableCheckedRows();
        }

        function clearFinalSelection() {
            selectedBroadcastPhones.clear();
            updateFinalSelectionUI();
            updateFinalTableCheckedRows();
        }

        function toggleSelectAllFinalClients(checked) {
            if (checked) {
                filteredClients.forEach(c => {
                    if (c.phone) selectedBroadcastPhones.add(c.phone);
                });
            } else {
                filteredClients.forEach(c => {
                    if (c.phone) selectedBroadcastPhones.delete(c.phone);
                });
            }
            updateFinalSelectionUI();
            updateFinalTableCheckedRows();
        }

        function updateFinalTableCheckedRows() {
            const tbody = document.getElementById('client-table-body');
            if (!tbody) return;
            const rows = tbody.querySelectorAll('tr');
            rows.forEach(tr => {
                const cb = tr.querySelector('.client-cb');
                if (cb) {
                    const phone = cb.getAttribute('onchange')?.match(/'([^']+)'/)?.[1];
                    if (phone) {
                        const isChecked = selectedBroadcastPhones.has(phone);
                        cb.checked = isChecked;
                        if (isChecked) tr.classList.add('broadcast-selected');
                        else tr.classList.remove('broadcast-selected');
                    }
                }
            });
        }

        function updateFinalSelectionUI() {
            const count = selectedBroadcastPhones.size;
            const badge = document.getElementById('final-selected-count-badge');
            if (badge) {
                badge.textContent = count;
            }
            const totalSpan = document.getElementById('final-total-count-span');
            if (totalSpan) {
                totalSpan.textContent = filteredClients.length;
            }
            const masterCb = document.getElementById('final-select-all-cb');
            if (masterCb) {
                if (filteredClients.length > 0 && filteredClients.every(c => selectedBroadcastPhones.has(c.phone))) {
                    masterCb.checked = true;
                    masterCb.indeterminate = false;
                } else if (filteredClients.some(c => selectedBroadcastPhones.has(c.phone))) {
                    masterCb.checked = false;
                    masterCb.indeterminate = true;
                } else {
                    masterCb.checked = false;
                    masterCb.indeterminate = false;
                }
            }
        }

        // Filter and Search clients
        function filterClients() {
            applyFilters();
        }

        function filterByStatus(status) {
            activeFilter = status;
            
            // Toggle chip classes
            document.querySelectorAll('.filter-chip').forEach(chip => chip.classList.remove('active'));
            const activeChipMap = {
                'all': 'chip-all',
                'sleeping': 'chip-sleeping',
                'active': 'chip-active',
                'paused': 'chip-paused',
                'reactivated': 'chip-reactivated'
            };
            document.getElementById(activeChipMap[status]).classList.add('active');
            
            applyFilters();
        }

        function applyFilters() {
            const searchVal = document.getElementById('search-box-input').value.toLowerCase().trim();
            
            filteredClients = allClients;

            // 1. Filter by chip status
            if (activeFilter !== 'all') {
                filteredClients = filteredClients.filter(c => c.status === activeFilter);
            }

            // 2. Filter by search input
            if (searchVal) {
                filteredClients = filteredClients.filter(c => 
                    c.name.toLowerCase().includes(searchVal) || 
                    c.phone.includes(searchVal)
                );
            }

            renderClients(filteredClients);
        }

        // Select Client & open Chat Panel
        async function selectClient(phone, name) {
            selectedClientPhone = phone;
            selectedClientName = name;

            // Highlight row
            const rows = document.querySelectorAll('#client-table tr');
            rows.forEach(r => r.classList.remove('selected'));
            
            // Find selected row
            const targetRow = Array.from(rows).find(r => r.cells[1] && r.cells[1].textContent === phone);
            if (targetRow) targetRow.classList.add('selected');

            // Hide placeholder, show panel
            document.getElementById('chat-placeholder').style.display = 'none';
            document.getElementById('chat-panel').style.display = 'flex';

            document.getElementById('chat-client-name').textContent = name;
            document.getElementById('chat-client-phone').textContent = `+${phone}`;

            // Clean input
            document.getElementById('manual-message-input').value = '';

            // Fetch and render chat logs
            await loadChat(phone);

            // Set up polling for dialogue history (every 3 seconds)
            if (chatPollIntervalId) clearInterval(chatPollIntervalId);
            chatPollIntervalId = setInterval(() => {
                if (selectedClientPhone === phone) {
                    loadChat(phone, true); // silent refresh
                }
            }, 3000);
        }

        // Load chat history for selected client
        let isAiPaused = false;
        async function loadChat(phone, silent = false) {
            try {
                const response = await fetch(`/api/reactivation/chat/${phone}`);
                if (!response.ok) throw new Error('Ошибка загрузки истории переписки');
                
                const data = await response.json();
                
                isAiPaused = data.ai_paused;
                selectedClientDraft = data.reactivation_message || '';

                // Render AI status badge & button
                const statusBadge = document.getElementById('chat-ai-status-badge');
                const toggleBtn = document.getElementById('btn-toggle-ai');

                if (data.is_sleeping || data.status === 'sleeping') {
                    statusBadge.textContent = 'Спящий (Ждет рассылки)';
                    statusBadge.className = 'ai-status-indicator ai-status-sleeping';
                    toggleBtn.style.display = 'none';
                } else if (isAiPaused) {
                    statusBadge.textContent = 'ИИ на паузе (Ручной режим)';
                    statusBadge.className = 'ai-status-indicator ai-status-off';
                    toggleBtn.style.display = 'inline-flex';
                    toggleBtn.innerHTML = '<i class="fas fa-play"></i> Включить ИИ';
                } else {
                    statusBadge.textContent = 'ИИ-Ассистент активен';
                    statusBadge.className = 'ai-status-indicator ai-status-on';
                    toggleBtn.style.display = 'inline-flex';
                    toggleBtn.innerHTML = '<i class="fas fa-pause"></i> Пауза ИИ';
                }

                // Show Draft Message tip if draft or campaign prompt exists
                updateDraftTipVisibility();

                // Render conversation history
                const chatHistoryContainer = document.getElementById('chat-history');
                
                // Save scroll position if we are at bottom
                const isAtBottom = chatHistoryContainer.scrollHeight - chatHistoryContainer.clientHeight <= chatHistoryContainer.scrollTop + 50;

                const messagesJson = JSON.stringify(data.messages || []);
                const hasChanged = (chatHistoryContainer.dataset.renderedPhone !== String(phone)) || (chatHistoryContainer.dataset.renderedMessages !== messagesJson);

                // If silent polling and data has not changed, don't wipe/re-render DOM
                if (silent && !hasChanged) {
                    return;
                }

                // Preserve any open correction editors & active user inputs
                const openCorrections = {};
                let activeCorrectionId = null;
                chatHistoryContainer.querySelectorAll('.chat-correction-box').forEach(box => {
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

                chatHistoryContainer.innerHTML = '';
                
                if (!data.messages || data.messages.length === 0) {
                    chatHistoryContainer.innerHTML = '<div style="text-align: center; color: #a0aec0; padding: 40px 0; font-size: 0.85rem;">Диалог пуст. Сообщений еще не было.</div>';
                    chatHistoryContainer.dataset.renderedPhone = String(phone);
                    chatHistoryContainer.dataset.renderedMessages = messagesJson;
                    return;
                }

                let lastUserQuery = '';
                const currentSessionId = data.session_id || (`whatsapp_${phone}@c.us`);
                const currentBiz = data.business_type || 'gladkaya';

                data.messages.forEach((msg, idx) => {
                    const bubble = document.createElement('div');
                    const role = msg.role === 'user' ? 'client' : 'assistant';
                    bubble.className = `chat-bubble ${role}`;
                    
                    if (msg.role === 'user') {
                        lastUserQuery = msg.text || '';
                        bubble.innerHTML = `
                            <span class="chat-bubble-sender">Клиент</span>
                            <div class="chat-bubble-content">${formatChatMessage(msg.text)}</div>
                        `;
                    } else {
                        const messageText = msg.text || '';
                        const msgUserQ = lastUserQuery || 'Запрос клиента';
                        
                        bubble.innerHTML = `
                            <span class="chat-bubble-sender">Ассистент/Бот</span>
                            <div class="chat-bubble-content">${formatChatMessage(messageText)}</div>
                            <div class="chat-bubble-actions" id="fb-actions-${idx}">
                                <span style="font-size:0.65rem; color:rgba(255,255,255,0.4); margin-right:auto;">Quality Flywheel:</span>
                                <button class="chat-fb-btn" title="Отличный ответ (добавить в Few-Shot)" onclick="submitMessageFeedback(this, '${escapeJs(currentSessionId)}', '${escapeJs(msgUserQ)}', '${escapeJs(messageText)}', 'positive', '${escapeJs(currentBiz)}')">
                                    <i class="fas fa-thumbs-up"></i>
                                </button>
                                <button class="chat-fb-btn" title="Неудачный ответ" onclick="submitMessageFeedback(this, '${escapeJs(currentSessionId)}', '${escapeJs(msgUserQ)}', '${escapeJs(messageText)}', 'negative', '${escapeJs(currentBiz)}')">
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
                                    <button class="btn btn-secondary btn-sm" style="padding: 2px 7px; font-size: 0.72rem;" onclick="toggleCorrectionEditor(${idx})">Отмена</button>
                                    <button class="btn btn-primary btn-sm" style="padding: 2px 7px; font-size: 0.72rem; background: #8b5cf6;" onclick="submitCorrectionFeedback(${idx}, '${escapeJs(currentSessionId)}', '${escapeJs(msgUserQ)}', '${escapeJs(currentBiz)}')">
                                        <i class="fas fa-check"></i> Сохранить в Few-Shot
                                    </button>
                                </div>
                            </div>
                        `;
                    }
                    chatHistoryContainer.appendChild(bubble);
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

                chatHistoryContainer.dataset.renderedPhone = String(phone);
                chatHistoryContainer.dataset.renderedMessages = messagesJson;

                // Scroll to bottom if selected client changed or user was already at the bottom
                if (!silent || isAtBottom) {
                    chatHistoryContainer.scrollTop = chatHistoryContainer.scrollHeight;
                }

            } catch (error) {
                console.error(error);
                if (!silent) {
                    addLog('Ошибка загрузки чата для ' + phone + ': ' + error.message, 'error');
                }
            }
        }

        async function submitMessageFeedback(btn, sessionId, userQuery, botResponse, type, businessType) {
            try {
                const parent = btn.closest('.chat-bubble-actions');
                const prevActive = parent.querySelectorAll('.active-positive, .active-negative');
                prevActive.forEach(el => el.classList.remove('active-positive', 'active-negative'));

                btn.classList.add(type === 'positive' ? 'active-positive' : 'active-negative');

                const payload = {
                    session_id: sessionId,
                    user_query: userQuery || 'Диалог с клиентом',
                    bot_response: botResponse,
                    feedback_type: type,
                    score: type === 'positive' ? 1.0 : 0.0,
                    business_type: businessType || 'gladkaya',
                    channel: 'whatsapp',
                    promote_to_few_shot: (type === 'positive')
                };

                const res = await fetch('/api/feedback', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify(payload)
                });

                if (res.ok) {
                    let badge = parent.querySelector('.chat-fb-status');
                    if (!badge) {
                        badge = document.createElement('span');
                        badge.className = 'chat-fb-status';
                        parent.appendChild(badge);
                    }
                    if (type === 'positive') {
                        badge.innerHTML = '<i class="fas fa-check-circle"></i> Few-Shot 👍';
                        badge.style.color = '#34d399';
                    } else {
                        badge.innerHTML = '<i class="fas fa-times-circle"></i> Фидбек 👎';
                        badge.style.color = '#f87171';
                    }
                    addLog(type === 'positive' ? '✨ Ответ оценен и добавлен в Quality Flywheel Few-Shot!' : 'Оценка зафиксирована для маховика качества', 'success');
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

        async function submitCorrectionFeedback(idx, sessionId, userQuery, businessType) {
            const textarea = document.getElementById(`correction-text-${idx}`);
            const correctedText = (textarea?.value || '').trim();
            if (!correctedText) return;

            const actionsBox = document.getElementById(`fb-actions-${idx}`);
            try {
                const payload = {
                    session_id: sessionId,
                    user_query: userQuery || 'Диалог с клиентом',
                    bot_response: correctedText,
                    correction_text: correctedText,
                    feedback_type: 'correction',
                    score: 1.0,
                    business_type: businessType || 'gladkaya',
                    channel: 'whatsapp',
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
                    addLog('🌟 Эталонный ответ сохранен в Few-Shot базу Quality Flywheel!', 'success');
                }
            } catch (e) {
                console.error('Correction submit error:', e);
            }
        }

        function escapeHtml(str) {
            if (!str) return '';
            return String(str)
                .replace(/&/g, '&amp;')
                .replace(/</g, '&lt;')
                .replace(/>/g, '&gt;')
                .replace(/"/g, '&quot;')
                .replace(/'/g, '&#039;');
        }

        function formatChatMessage(str) {
            if (!str) return '';
            let html = escapeHtml(str);
            // Markdown bold: **text** -> <strong>text</strong>
            html = html.replace(/\*\*(.+?)\*\*/gs, '<strong>$1</strong>');
            // WhatsApp / single asterisk bold: *text* -> <strong>text</strong>
            html = html.replace(/(^|[\s(.,!?:;«"'\n])\*([^\s*][^*]*?[^\s*]|[^\s*])\*(?=[\s).,!?:\n;»"']|$)/g, '$1<strong>$2</strong>');
            // Italic: _text_ -> <em>text</em>
            html = html.replace(/(^|[\s(.,!?:;«"'\n])_([^\s_][^_]*?[^\s_]|[^\s_])_(?=[\s).,!?:\n;»"']|$)/g, '$1<em>$2</em>');
            // Strikethrough: ~text~ -> <del>text</del>
            html = html.replace(/(^|[\s(.,!?:;«"'\n])~([^\s~][^~]*?[^\s~]|[^\s~])~(?=[\s).,!?:\n;»"']|$)/g, '$1<del>$2</del>');
            // Inline code: `code` -> <code>code</code>
            html = html.replace(/`([^`]+)`/g, '<code>$1</code>');
            // Newlines -> <br>
            html = html.replace(/\r\n|\n|\r/g, '<br>');
            return html;
        }

        function escapeJs(str) {
            if (!str) return '';
            return String(str)
                .replace(/\\/g, '\\\\')
                .replace(/'/g, "\\'")
                .replace(/"/g, '&quot;')
                .replace(/\n/g, '\\n')
                .replace(/\r/g, '');
        }

        // Toggle AI state
        async function toggleAI() {
            if (!selectedClientPhone) return;

            const newAiPausedState = !isAiPaused;
            addLog(`Переключение ИИ для +${selectedClientPhone} в состояние: ${newAiPausedState ? 'на паузу' : 'активен'}...`, 'system');

            try {
                const response = await fetch(`/api/reactivation/chat/${selectedClientPhone}/toggle_ai?ai_paused=${newAiPausedState}`, {
                    method: 'POST'
                });

                if (!response.ok) throw new Error('Ошибка изменения статуса ИИ');

                const data = await response.json();
                isAiPaused = data.ai_paused;
                
                addLog(`ИИ-ассистент для +${selectedClientPhone} ${isAiPaused ? 'приостановлен' : 'включен'}`, 'success');
                
                // Update stats and local client status
                await refreshStats();
                await loadClients();
                await loadChat(selectedClientPhone);
            } catch (error) {
                console.error(error);
                addLog('Не удалось изменить статус ИИ: ' + error.message, 'error');
            }
        }

        // Reset client status and chat history
        async function resetClientStatus() {
            if (!selectedClientPhone) return;

            if (!confirm(`Вы действительно хотите сбросить статус "записан" и историю переписки для клиента ${selectedClientName}?`)) {
                return;
            }

            addLog(`Сброс статуса и истории для +${selectedClientPhone}...`, 'system');

            try {
                const encodedPhone = encodeURIComponent(selectedClientPhone);
                const response = await fetch(`/api/reactivation/chat/${encodedPhone}/reset`, {
                    method: 'POST'
                });

                if (!response.ok) throw new Error('Ошибка сброса статуса');

                const data = await response.json();
                addLog(data.message, 'success');

                // Если стоял фильтр (например "На паузе"), переключаем вкладку на "Спящие", чтобы сброшенный клиент сразу был виден
                if (activeFilter !== 'all' && activeFilter !== 'sleeping') {
                    filterByStatus('sleeping');
                } else {
                    await refreshStats();
                    await loadClients();
                }
                await loadChat(selectedClientPhone);
            } catch (error) {
                console.error(error);
                addLog('Не удалось сбросить статус клиента: ' + error.message, 'error');
            }
        }

        function autoResizeTextarea(el) {
            if (!el) return;
            el.style.height = 'auto';
            const newHeight = Math.min(Math.max(el.scrollHeight, 130), 400);
            el.style.height = newHeight + 'px';
        }

        function buildPersonalizedMessageForClient(clientObj, promptTemplate) {
            const promptVal = (promptTemplate !== undefined ? promptTemplate : (document.getElementById('campaign-prompt')?.value || '')).trim();
            const client = clientObj || (allClients || []).find(c => c.phone === selectedClientPhone) || { name: selectedClientName || 'Клиент', phone: selectedClientPhone };
            
            if (!promptVal) {
                return selectedClientDraft || client.generated_message || '';
            }

            const rawMode = document.getElementById('broadcast-opt-raw')?.checked || false;
            const rawName = client.name || selectedClientName || client.first_name || '';
            const firstName = typeof window.extractFirstName === 'function'
                ? window.extractFirstName(rawName)
                : (client.first_name || (rawName.trim().split(' ')[0] || 'Клиент'));
            const balance = client.balance || '0 ₽';
            const lastProcedure = client.last_procedure || client.previous_service || 'процедура';
            const cream = client.last_cream || 'крем для лица';

            let msg = promptVal
                .replace(/\{имя\}|\{name\}|\{Имя\}/g, firstName)
                .replace(/\{баланс\}|\{deposit\}|\{депозит\}/gi, balance)
                .replace(/\{процедура\}|\{service\}/gi, lastProcedure)
                .replace(/\{крем\}|\{cream\}/gi, cream);

            if (!rawMode) {
                const lower = msg.toLowerCase();
                const hasGreeting = lower.includes('здравствуй') || lower.includes('привет') || lower.includes('добр');
                if (!hasGreeting) {
                    msg = `Здравствуйте, ${firstName}! 🌸\n\n` + msg;
                }
                const inclFooter = document.getElementById('broadcast-opt-footer')?.checked !== false;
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
            const rawName = selectedClientName || '';
            const firstName = typeof window.extractFirstName === 'function'
                ? window.extractFirstName(rawName)
                : (rawName.trim().split(' ')[0] || 'Клиента');

            if (promptVal) {
                draftTip.style.display = 'flex';
                if (tipText) {
                    tipText.innerHTML = `💡 Вставить ваш текст рассылки из Пульта (для <b>${firstName}</b>)`;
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

        // Use Draft Message
        function useDraftMessage() {
            const promptVal = (document.getElementById('campaign-prompt')?.value || '').trim();
            const client = (allClients || []).find(c => c.phone === selectedClientPhone) || { name: selectedClientName, phone: selectedClientPhone };
            
            let messageToInsert = '';
            if (promptVal) {
                messageToInsert = buildPersonalizedMessageForClient(client, promptVal);
            } else if (selectedClientDraft) {
                messageToInsert = selectedClientDraft;
            }

            if (messageToInsert) {
                const messageInput = document.getElementById('manual-message-input');
                messageInput.value = messageToInsert;
                document.getElementById('draft-tip').style.display = 'none';
                autoResizeTextarea(messageInput);

                if (selectedClientPhone) {
                    selectedClientDraft = messageToInsert;
                    fetch('/api/reactivation/start', {
                        method: 'POST',
                        headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({
                            segment: 'custom',
                            prompt: promptVal || messageToInsert,
                            target_phones: [selectedClientPhone],
                            raw_mode: document.getElementById('broadcast-opt-raw')?.checked || false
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
                    addLog('Черновик удален', 'system');
                }
            } catch (e) {
                console.error('Error clearing draft:', e);
            }
        }

        // Send manual WhatsApp message
        async function sendManualMessage() {
            if (!selectedClientPhone) return;
            
            const messageInput = document.getElementById('manual-message-input');
            const text = messageInput.value.trim();

            if (!text) {
                alert('Введите текст сообщения!');
                return;
            }

            addLog(`Отправка ручного сообщения на номер +${selectedClientPhone}...`, 'system');

            try {
                const response = await fetch(`/api/reactivation/chat/${selectedClientPhone}/send`, {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json'
                    },
                    body: JSON.stringify({ text: text })
                });

                if (!response.ok) throw new Error('Не удалось отправить сообщение через WhatsApp API');

                addLog(`Сообщение на +${selectedClientPhone} успешно отправлено оператором! ИИ переведен на паузу.`, 'success');
                messageInput.value = '';
                
                // Reload chat, list and stats
                await refreshStats();
                await loadClients();
                await loadChat(selectedClientPhone);
            } catch (error) {
                console.error(error);
                addLog('Ошибка при отправке ручного сообщения: ' + error.message, 'error');
                alert('Не удалось отправить сообщение: ' + error.message);
            }
        }

        function insertVariable(varTag) {
            const textarea = document.getElementById('campaign-prompt');
            const start = textarea.selectionStart || textarea.value.length;
            const end = textarea.selectionEnd || textarea.value.length;
            const val = textarea.value;
            textarea.value = val.substring(0, start) + varTag + val.substring(end);
            textarea.focus();
            textarea.selectionStart = textarea.selectionEnd = start + varTag.length;
        }

        // Templates configuration
        function setQuickPrompt(type) {
            const templates = {
                'promo': 'Здравствуйте, {имя}! 🌸\n\nСпециальное предложение от ИП Гладкая! 🔥\n🍀 Скидка 15% на комплексный уход за кожей лица при записи в этом месяце! 🌸\n🍀 Подбор домашнего ухода и консультация косметолога в ПОДАРОК! 🎁\n\nЗаписаться или задать вопрос можно прямо в ответном сообщении! ☝🏼',
                'cream': 'Здравствуйте, {имя}! 🌸\n\nПодскажите, пожалуйста, как ваш крем ({крем})? Не закончился ли еще флакончик? 🥰\nСейчас отлично подойдет наше новое средство, которое идеально дополняет уход! ✨\n\nПодберем для вас крем на этот сезон?',
                'procedure': 'Здравствуйте, {имя}! 🌸\n\nПрошло уже некоторое время с вашей последней процедуры — «{процедура}». 💆‍♀️\nЧтобы сохранить отличный эффект, рекомендуем повторить процедуру! 🥰\n\nПодберем для вас удобное время?'
            };
            document.getElementById('campaign-prompt').value = templates[type] || '';
        }

        // Start Campaign Generation (Draft messages creation)
        async function startCampaign() {
            if (campaignInProgress) {
                alert('Генерация сообщений уже в процессе!');
                return;
            }

            campaignInProgress = true;
            document.getElementById('loading-indicator').style.display = 'block';
            document.getElementById('terminal-section').style.display = 'block';

            const terminal = document.getElementById('terminal-body');
            terminal.innerHTML = '<div class="terminal-row system">> Инициализация генерации черновиков по вашему тексту...</div>';

            const promptText = document.getElementById('campaign-prompt').value;
            const isRaw = document.getElementById('broadcast-opt-raw')?.checked || false;

            try {
                const response = await fetch('/api/reactivation/start', {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json'
                    },
                    body: JSON.stringify({
                        segment: 'all',
                        prompt: promptText,
                        raw_mode: isRaw
                    })
                });

                if (!response.ok) throw new Error('Не удалось запустить генерацию');
                const data = await response.json();

                addLog(`Успешно сгенерированы черновики для ${data.clients_processed} клиентов на основе вашего текста!`, 'success');
                addLog('Теперь вы можете выбрать любого клиента из списка и нажать "Вставить" в панели чата, чтобы отправить сгенерированное сообщение, либо скачать общий JSON файл.', 'success');

                await refreshData();
            } catch (error) {
                console.error(error);
                addLog(`Ошибка при запуске рассылки: ${error.message}`, 'error');
            } finally {
                campaignInProgress = false;
                document.getElementById('loading-indicator').style.display = 'none';
            }
        }

        // Export messages in JSON format
        async function exportMessages() {
            addLog('Подготовка экспорта сообщений...', 'system');
            try {
                const response = await fetch('/api/reactivation/export', {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json'
                    },
                    body: JSON.stringify({
                        format: 'whatsapp'
                    })
                });

                if (!response.ok) throw new Error('Ошибка экспорта сообщений');
                const data = await response.json();

                // Download file
                const blob = new Blob([JSON.stringify(data.messages, null, 2)], {type: 'application/json'});
                const url = URL.createObjectURL(blob);
                
                const a = document.createElement('a');
                a.href = url;
                a.download = `forma_whatsapp_export_${new Date().toISOString().slice(0,10)}.json`;
                document.body.appendChild(a);
                a.click();
                document.body.removeChild(a);
                
                addLog('Сообщения успешно выгружены в JSON файл!', 'success');
            } catch (error) {
                console.error(error);
                addLog('Не удалось экспортировать сообщения: ' + error.message, 'error');
            }
        }

        // Print to log box
        function addLog(text, type = 'system') {
            const terminal = document.getElementById('terminal-body');
            const row = document.createElement('div');
            row.className = `terminal-row ${type}`;
            
            const timestamp = new Date().toLocaleTimeString();
            row.textContent = `[${timestamp}] ${text}`;
            
            terminal.appendChild(row);
            terminal.scrollTop = terminal.scrollHeight;
        }

        // WhatsApp Web Status & Modal Logic
        let waStatus = 'UNKNOWN';
        let campaignPollIntervalId = null;

        async function checkWhatsAppStatus() {
            try {
                const res = await fetch('/api/whatsapp/status');
                if (!res.ok) return;
                const data = await res.json();
                const badge = document.getElementById('wa-status-badge');
                const btnConnect = document.getElementById('btn-connect-wa');
                const qrContainer = document.getElementById('qr-container');

                if (data.authenticated) {
                    badge.innerHTML = '<i class="fas fa-circle" style="color: #00b894; font-size: 8px;"></i> WhatsApp подключен';
                    badge.style.borderColor = 'rgba(0, 184, 148, 0.4)';
                    badge.style.color = '#00b894';
                    btnConnect.style.display = 'none';
                    if (document.getElementById('qr-modal').style.display === 'flex') {
                        qrContainer.innerHTML = `
                            <div style="padding: 10px; text-align: center;">
                                <i class="fas fa-check-circle" style="color: #00b894; font-size: 48px; margin-bottom: 12px; display: block;"></i>
                                <h4 style="color: white; margin-bottom: 6px;">WhatsApp подключен</h4>
                                <p style="color: #b2bec3; font-size: 13px; margin-bottom: 16px;">Сессия активна</p>
                                <button class="btn btn-secondary" style="font-size: 12px;" onclick="resetWhatsAppInLegacyModal()">
                                    <i class="fas fa-sync-alt"></i> Переподключить
                                </button>
                            </div>
                        `;
                    }
                } else {
                    badge.innerHTML = '<i class="fas fa-circle" style="color: #ff7675; font-size: 8px;"></i> WhatsApp отключен';
                    badge.style.borderColor = 'rgba(255, 118, 117, 0.4)';
                    badge.style.color = '#ff7675';
                    btnConnect.style.display = 'inline-flex';

                    if ((data.qr || data.qr_code) && document.getElementById('qr-modal').style.display === 'flex') {
                        qrContainer.innerHTML = `<img src="${data.qr || data.qr_code}" alt="WhatsApp QR Code" style="max-width: 250px; border-radius: 8px; border: 4px solid white;">`;
                    }
                }
            } catch (e) {
                console.error('Error checking WhatsApp status:', e);
            }
        }

        async function resetWhatsAppInLegacyModal() {
            if (!confirm('Переподключить WhatsApp?')) return;
            const qrContainer = document.getElementById('qr-container');
            if (qrContainer) qrContainer.innerHTML = '<i class="fas fa-spinner fa-spin fa-3x" style="color:#a29bfe;"></i><p style="margin-top:10px;color:#b2bec3;">Сброс сессии...</p>';
            try {
                await fetch('/api/whatsapp/reset-session', { method: 'POST' });
                setTimeout(checkWhatsAppStatus, 2000);
            } catch (e) { console.error(e); }
        }

        function showQrModal() {
            document.getElementById('qr-modal').style.display = 'flex';
            checkWhatsAppStatus();
        }

        function closeQrModal() {
            document.getElementById('qr-modal').style.display = 'none';
        }

        function launchCampaign() {
            const count = selectedBroadcastPhones.size;
            const bodyEl = document.getElementById('launch-modal-dynamic-body');
            const confirmBtn = document.getElementById('launch-modal-confirm-btn');

            if (count > 0) {
                const selectedClients = (allClients || []).filter(c => selectedBroadcastPhones.has(c.phone));
                let preview = selectedClients.slice(0, 5).map(c => `<b>${escapeHtml(c.name || 'Клиент')}</b> (+${escapeHtml(c.phone)})`).join(', ');
                if (selectedClients.length > 5) preview += `<br><span style="color: #a0aec0; font-size: 0.8rem;">... и ещё ${selectedClients.length - 5} контактов</span>`;

                bodyEl.innerHTML = `
                    <div style="background: rgba(0, 184, 148, 0.1); border: 1px solid rgba(0, 184, 148, 0.3); border-radius: 8px; padding: 12px; margin-bottom: 15px; text-align: left;">
                        <div style="font-weight: 700; color: #00b894; margin-bottom: 6px;">
                            <i class="fas fa-check-circle"></i> Выбрано контактов: ${count}
                        </div>
                        <div style="font-size: 0.85rem; color: #e2e8f0; max-height: 80px; overflow-y: auto;">
                            ${preview}
                        </div>
                    </div>
                    <p style="margin-bottom: 20px; font-size: 0.95rem; color: #cbd5e0;">
                        Рассылка будет выполнена <strong>только по выбранным ${count} контактам</strong>.
                    </p>
                `;
                confirmBtn.style.display = 'inline-flex';
                confirmBtn.innerHTML = `Отправить (${count})`;
            } else {
                bodyEl.innerHTML = `
                    <div style="background: rgba(253, 203, 110, 0.1); border: 1px solid rgba(253, 203, 110, 0.3); border-radius: 8px; padding: 12px; margin-bottom: 15px; text-align: left;">
                        <div style="font-weight: 700; color: #ffeaa7; margin-bottom: 6px;">
                            <i class="fas fa-exclamation-triangle"></i> Контакты не выбраны
                        </div>
                        <div style="font-size: 0.85rem; color: #cbd5e0;">
                            Чтобы не отправить рассылку всей базе случайно, выберите нужные контакты галочками в таблице слева или нажмите:
                        </div>
                    </div>
                    <div style="display: flex; flex-direction: column; gap: 8px;">
                        <button type="button" class="btn btn-secondary" onclick="selectAllFilteredFinalClients(); launchCampaign();">
                            <i class="fas fa-check-double"></i> Выбрать всех отфильтрованных (${filteredClients.length})
                        </button>
                        <button type="button" class="btn btn-secondary" onclick="selectTopNFinalClients(5); launchCampaign();">
                            <i class="fas fa-users"></i> Выбрать первые 5 контактов
                        </button>
                    </div>
                `;
                confirmBtn.style.display = 'none';
            }

            document.getElementById('launch-confirm-modal').style.display = 'flex';
        }

        function closeLaunchConfirmModal() {
            document.getElementById('launch-confirm-modal').style.display = 'none';
        }

        async function confirmLaunchCampaign() {
            closeLaunchConfirmModal();
            const promptText = document.getElementById('campaign-prompt').value;
            const delaySec = parseFloat(document.getElementById('campaign-delay').value) || 60.0;
            const limitVal = parseInt(document.getElementById('campaign-limit').value) || 0;
            const target_phones = Array.from(selectedBroadcastPhones);

            if (target_phones.length === 0) {
                alert('Пожалуйста, выберите хотя бы один контакт галочкой в таблице.');
                return;
            }

            document.getElementById('terminal-section').style.display = 'block';
            addLog(`Инициализация целевой рассылки по ${target_phones.length} контактам (пауза: ${delaySec}с)...`, 'system');

            const isRaw = document.getElementById('broadcast-opt-raw')?.checked || false;

            try {
                const res = await fetch('/api/reactivation/launch', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        prompt: promptText,
                        delay_sec: delaySec,
                        limit: limitVal,
                        target_phones: target_phones,
                        raw_mode: isRaw
                    })
                });
                if (!res.ok) throw new Error('Не удалось запустить рассылку');
                const data = await res.json();
                addLog(data.message, 'success');

                if (campaignPollIntervalId) clearInterval(campaignPollIntervalId);
                campaignPollIntervalId = setInterval(pollCampaignStatus, 1500);
            } catch (e) {
                addLog('Ошибка запуска рассылки: ' + e.message, 'error');
            }
        }

        let lastLogCount = 0;
        async function pollCampaignStatus() {
            try {
                const res = await fetch('/api/reactivation/campaign_status');
                if (!res.ok) return;
                const data = await res.json();

                if (data.logs && data.logs.length > lastLogCount) {
                    for (let i = lastLogCount; i < data.logs.length; i++) {
                        addLog(data.logs[i], 'system');
                    }
                    lastLogCount = data.logs.length;
                }

                if (!data.is_running && campaignPollIntervalId) {
                    clearInterval(campaignPollIntervalId);
                    campaignPollIntervalId = null;
                    addLog('Фоновая рассылка завершена!', 'success');
                    await refreshData();
                }
            } catch (e) {
                console.error('Error polling campaign status:', e);
            }
        }

        setInterval(checkWhatsAppStatus, 5000);
        checkWhatsAppStatus();
