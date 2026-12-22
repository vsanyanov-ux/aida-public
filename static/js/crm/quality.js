/**
 * CRM Module: quality.js
 * Quality Flywheel main coordinator, failure triage and few-shot management
 */

/**
 * CRM Module: quality.js
 * Extracted during architectural refactoring
 */

        // ====================================================================
        // QUALITY FLYWHEEL & FAILURE TRIAGE LOGIC
        // ====================================================================
        let qualityFeedbacks = [];
        let qualityFewShots = [];
        let qualityRsiIterations = [];
        let qualityActiveSubTab = 'feedbacks';

        function switchQualitySubTab(subTab) {
            qualityActiveSubTab = subTab;
            const btnFeedbacks = document.getElementById('q-subtab-feedbacks');
            const btnFewshots = document.getElementById('q-subtab-fewshots');
            const btnRsi = document.getElementById('q-subtab-rsi');
            const viewFeedbacks = document.getElementById('q-view-feedbacks');
            const viewFewshots = document.getElementById('q-view-fewshots');
            const viewRsi = document.getElementById('q-view-rsi');

            if (btnFeedbacks) btnFeedbacks.classList.remove('active');
            if (btnFewshots) btnFewshots.classList.remove('active');
            if (btnRsi) btnRsi.classList.remove('active');

            if (viewFeedbacks) viewFeedbacks.style.display = 'none';
            if (viewFewshots) viewFewshots.style.display = 'none';
            if (viewRsi) viewRsi.style.display = 'none';

            if (subTab === 'feedbacks') {
                if (btnFeedbacks) btnFeedbacks.classList.add('active');
                if (viewFeedbacks) viewFeedbacks.style.display = 'block';
                renderQualityData();
            } else if (subTab === 'fewshots') {
                if (btnFewshots) btnFewshots.classList.add('active');
                if (viewFewshots) viewFewshots.style.display = 'block';
                renderQualityData();
            } else if (subTab === 'rsi') {
                if (btnRsi) btnRsi.classList.add('active');
                if (viewRsi) viewRsi.style.display = 'block';
                loadRsiHistory();
            }
        }

        function filterQualityErrors() {
            switchQualitySubTab('feedbacks');
            const filterEl = document.getElementById('qFilterType');
            if (filterEl) {
                filterEl.value = 'negative';
                renderQualityData();
            }
            const viewEl = document.getElementById('q-view-feedbacks');
            if (viewEl) {
                viewEl.scrollIntoView({ behavior: 'smooth', block: 'start' });
            }
        }



        function renderQualityData() {
            const query = (document.getElementById('qSearchInput')?.value || '').toLowerCase().trim();
            const filterType = document.getElementById('qFilterType')?.value || 'all';

            if (qualityActiveSubTab === 'feedbacks') {
                renderQualityFeedbacksTable(query, filterType);
            } else {
                renderQualityFewShotsTable(query);
            }
        }

        function renderQualityFeedbacksTable(query, filterType) {
            const tbody = document.getElementById('qualityFeedbackTbody');
            if (!tbody) return;

            let filtered = qualityFeedbacks.filter(item => {
                if (filterType === 'negative' && item.feedback_type !== 'negative' && (item.score > 0.6)) return false;
                if (filterType === 'unpromoted') {
                    const isNeg = item.feedback_type === 'negative' || (item.score !== undefined && item.score <= 0.6);
                    const isPromoted = Boolean(item.is_promoted_to_few_shot || item.promoted_to_few_shot);
                    if (!isNeg || isPromoted) return false;
                }
                if (filterType === 'correction' && item.feedback_type !== 'correction') return false;
                if (filterType === 'positive' && item.feedback_type !== 'positive' && (item.score < 0.9)) return false;

                if (query) {
                    const text = `${item.user_query || ''} ${item.bot_response || ''} ${item.correction_text || ''} ${item.session_id || ''}`.toLowerCase();
                    if (!text.includes(query)) return false;
                }
                return true;
            });

            if (filtered.length === 0) {
                tbody.innerHTML = `<tr><td colspan="6" style="text-align: center; color: var(--text-muted); padding: 2.5rem;">Отметок фидбека не найдено</td></tr>`;
                return;
            }

            tbody.innerHTML = filtered.map(item => {
                const fbType = item.feedback_type || 'feedback';
                let typeBadge = '';
                if (fbType === 'negative' || (item.score !== undefined && item.score <= 0.6)) {
                    typeBadge = `<span style="display:inline-flex; align-items:center; gap:4px; padding:3px 8px; border-radius:12px; font-size:0.75rem; background:rgba(239,68,68,0.15); color:#f87171; border:1px solid rgba(239,68,68,0.3); font-weight:600;"><i class="fas fa-times-circle"></i> Ошибка 👎</span>`;
                } else if (fbType === 'correction') {
                    typeBadge = `<span style="display:inline-flex; align-items:center; gap:4px; padding:3px 8px; border-radius:12px; font-size:0.75rem; background:rgba(167,139,250,0.15); color:#a78bfa; border:1px solid rgba(167,139,250,0.3); font-weight:600;"><i class="fas fa-pencil-alt"></i> Правка ✏️</span>`;
                } else {
                    typeBadge = `<span style="display:inline-flex; align-items:center; gap:4px; padding:3px 8px; border-radius:12px; font-size:0.75rem; background:rgba(52,211,153,0.15); color:#34d399; border:1px solid rgba(52,211,153,0.3); font-weight:600;"><i class="fas fa-check-circle"></i> Успешно 👍</span>`;
                }

                const isPromoted = Boolean(item.is_promoted_to_few_shot || item.promoted_to_few_shot);
                const promotedBadge = isPromoted ? `<span style="margin-left:4px; font-size:0.7rem; color:#fbbf24; font-weight:600;" title="Уже в Few-Shot базе"><i class="fas fa-star"></i> В эталоне</span>` : '';
                const dateStr = item.created_at ? item.created_at.replace('T', ' ').slice(0, 16) : '—';
                const sessionStr = item.session_id ? `<div style="font-size:0.75rem; color:var(--text-muted);">${escapeHtml(item.session_id)}</div>` : '';

                return `
                    <tr style="border-bottom: 1px solid rgba(255,255,255,0.05);">
                        <td style="font-weight:600; color:var(--text-muted);">${item.id}</td>
                        <td>
                            <div style="font-size:0.82rem; font-weight:600;">${dateStr}</div>
                            ${sessionStr}
                        </td>
                        <td>${typeBadge}${promotedBadge}</td>
                        <td style="font-size:0.85rem; color:var(--text-main); line-height:1.4;">
                            ${item.dialog_context ? `
                                <div style="font-size:0.75rem; color:#94a3b8; background:rgba(139,92,246,0.08); border-left:3px solid #8b5cf6; padding:4px 8px; border-radius:6px; margin-bottom:6px;">
                                    <span style="color:#a78bfa; font-weight:600;"><i class="fas fa-history"></i> Контекст диалога:</span> ${escapeHtml(item.dialog_context)}
                                </div>
                            ` : ''}
                            <div style="background:rgba(0,0,0,0.2); padding:8px 12px; border-radius:8px; border-left:3px solid #3b82f6;">
                                ${formatChatMessage(item.user_query || '—')}
                            </div>
                        </td>
                        <td style="font-size:0.85rem; line-height:1.4;">
                            <div style="color:rgba(255,255,255,0.85); margin-bottom:4px;">
                                ${formatChatMessage(item.bot_response || '—')}
                            </div>
                            ${item.correction_text ? `
                                <div style="margin-top:6px; padding:6px 10px; border-radius:6px; background:rgba(167,139,250,0.1); border:1px dashed #a78bfa; color:#e9d5ff; font-size:0.8rem;">
                                    <b>🌟 Эталон оператора:</b> ${formatChatMessage(item.correction_text)}
                                </div>
                            ` : ''}
                        </td>
                        <td style="text-align:right; white-space:nowrap;">
                            <button class="btn-secondary" style="font-size:0.75rem; padding:0.35rem 0.65rem; margin-right:4px;" onclick="viewSessionFullChat('${escapeJs(item.session_id || '')}', '${escapeJs(item.business_type || 'gladkaya')}')" title="Посмотреть всю переписку сессии">
                                <i class="fas fa-comments"></i> Чат
                            </button>
                            <button class="btn-secondary" style="font-size:0.75rem; padding:0.35rem 0.65rem; background:${isPromoted ? 'rgba(52,211,153,0.15)' : 'linear-gradient(135deg, rgba(167,139,250,0.2), rgba(124,58,237,0.2))'}; border:1px solid ${isPromoted ? '#34d399' : '#a78bfa'}; color:${isPromoted ? '#6ee7b7' : '#ddd6fe'}; margin-right:4px;" onclick="openPromoteToFewShotModal(${item.id}, '${escapeJs(item.user_query || '')}', '${escapeJs(item.bot_response || '')}', '${escapeJs(item.correction_text || '')}', '${escapeJs(item.dialog_context || '')}')" title="${isPromoted ? 'Уже добавлен в Few-Shot (нажмите для обновления)' : 'Сделать эталоном для нейросети'}">
                                <i class="fas ${isPromoted ? 'fa-check-circle' : 'fa-star'}"></i> ${isPromoted ? 'В эталоне' : 'В Эталон'}
                            </button>
                            <button class="btn-secondary" style="font-size:0.75rem; padding:0.35rem 0.6rem; color:#f87171; border-color:rgba(239,68,68,0.3);" onclick="deleteFeedbackItem(${item.id})" title="Удалить запись фидбека">
                                <i class="fas fa-trash"></i>
                            </button>
                        </td>
                    </tr>
                `;
            }).join('');
        }

        function renderQualityFewShotsTable(query) {
            const tbody = document.getElementById('qualityFewShotTbody');
            if (!tbody) return;

            let filtered = qualityFewShots.filter(item => {
                if (query) {
                    const text = `${item.user_query || ''} ${item.ideal_response || ''} ${item.category || ''}`.toLowerCase();
                    if (!text.includes(query)) return false;
                }
                return true;
            });

            if (filtered.length === 0) {
                tbody.innerHTML = `<tr><td colspan="6" style="text-align: center; color: var(--text-muted); padding: 2.5rem;">Эталонов Few-Shot пока не создано</td></tr>`;
                return;
            }

            tbody.innerHTML = filtered.map(item => {
                const categoryBadge = `<span style="padding:2px 6px; border-radius:6px; background:rgba(255,255,255,0.08); font-size:0.75rem; color:var(--text-muted);">${escapeHtml(item.category || 'general')}</span>`;
                const recordNum = item.dataset_number !== undefined ? item.dataset_number : item.id;
                return `
                    <tr style="border-bottom: 1px solid rgba(255,255,255,0.05);">
                        <td style="white-space:nowrap;">
                            <span style="font-weight:700; color:var(--text-main); font-size:0.88rem;">#${recordNum}</span>
                            <div style="font-size:0.7rem; color:var(--text-muted); font-family:monospace;">id:${item.id}</div>
                        </td>
                        <td>${categoryBadge}</td>
                        <td style="font-size:0.85rem;">
                            <div style="background:rgba(0,0,0,0.2); padding:8px 12px; border-radius:8px; border-left:3px solid #fbbf24; color:var(--text-main);">
                                ${formatChatMessage(item.user_query || '—')}
                            </div>
                        </td>
                        <td style="font-size:0.85rem; color:#e9d5ff; line-height:1.4;">
                            <div style="background:rgba(167,139,250,0.08); padding:8px 12px; border-radius:8px; border:1px solid rgba(167,139,250,0.2);">
                                ${formatChatMessage(item.ideal_response || '—')}
                            </div>
                        </td>
                        <td style="text-align:center;">
                            <span style="font-size:0.75rem; padding:2px 8px; border-radius:12px; background:rgba(52,211,153,0.15); color:#34d399; font-weight:600;">
                                <i class="fas fa-check"></i> Активен
                            </span>
                        </td>
                        <td style="text-align:right; white-space:nowrap;">
                            <button class="btn-secondary" style="font-size:0.75rem; padding:0.35rem 0.6rem; color:#a78bfa; border-color:rgba(167,139,250,0.3); margin-right:4px;" onclick="openEditFewShotModal(${item.id})" title="Редактировать эталон">
                                <i class="fas fa-edit"></i>
                            </button>
                            <button class="btn-secondary" style="font-size:0.75rem; padding:0.35rem 0.6rem; color:#f87171; border-color:rgba(239,68,68,0.3);" onclick="deleteFewShotExample(${item.id})" title="Удалить эталон">
                                <i class="fas fa-trash"></i>
                            </button>
                        </td>
                    </tr>
                `;
            }).join('');
        }

        function openNewFewShotModal() {
            const biz = document.getElementById('qFilterBusiness')?.value || 'gladkaya';
            document.getElementById('fewShotModalTitle').innerHTML = '<i class="fas fa-plus-circle" style="color: #fbbf24;"></i> Новый эталон (Few-Shot)';
            document.getElementById('fs_id').value = '';
            document.getElementById('fs_feedback_id').value = '';
            document.getElementById('fs_business').value = biz;
            document.getElementById('fs_category').value = 'procedure';
            document.getElementById('fs_query').value = '';
            document.getElementById('fs_response').value = '';

            const saveBtn = document.getElementById('fs_save_btn');
            if (saveBtn) saveBtn.innerHTML = '<i class="fas fa-save"></i> Сохранить в Few-Shot';

            const modal = document.getElementById('qualityFewShotModal');
            if (modal) modal.classList.add('active');
        }

        function openPromoteToFewShotModal(fbId, userQuery, botResponse, correctionText, dialogContext = '') {
            const biz = document.getElementById('qFilterBusiness')?.value || 'gladkaya';
            document.getElementById('fewShotModalTitle').innerHTML = `<i class="fas fa-star" style="color: #fbbf24;"></i> Создать эталон из фидбека #${fbId}`;
            document.getElementById('fs_id').value = '';
            document.getElementById('fs_feedback_id').value = fbId;
            document.getElementById('fs_business').value = biz;
            document.getElementById('fs_category').value = 'procedure';

            let promptTrigger = userQuery;
            if (dialogContext && !userQuery.includes('[Контекст:')) {
                promptTrigger = `[Контекст: ${dialogContext}] Клиент: ${userQuery}`;
            }

            document.getElementById('fs_query').value = promptTrigger;
            document.getElementById('fs_response').value = correctionText || botResponse;

            const saveBtn = document.getElementById('fs_save_btn');
            if (saveBtn) saveBtn.innerHTML = '<i class="fas fa-save"></i> Сохранить в Few-Shot';

            const modal = document.getElementById('qualityFewShotModal');
            if (modal) modal.classList.add('active');
        }

        async function viewSessionFullChat(sessionId, businessType = 'gladkaya') {
            if (!sessionId) {
                alert('У этой записи не указан идентификатор сессии');
                return;
            }
            const modal = document.getElementById('sessionChatHistoryModal');
            const title = document.getElementById('sessionChatModalTitle');
            const container = document.getElementById('sessionChatMessagesContainer');
            if (!modal || !container) return;

            if (title) title.innerHTML = `<i class="fas fa-comments" style="color: #38bdf8;"></i> Вся переписка: <span style="font-size:0.8rem; color:#94a3b8; font-weight:normal;">${escapeHtml(sessionId)}</span>`;
            container.innerHTML = '<div style="text-align: center; color: var(--text-muted); padding: 2rem;"><i class="fas fa-spinner fa-spin"></i> Загрузка сообщений...</div>';
            modal.classList.add('active');

            try {
                const res = await fetch(`/api/feedback/session/${encodeURIComponent(sessionId)}/messages?business_type=${encodeURIComponent(businessType)}`);
                const data = await res.json();
                if (data.messages && data.messages.length > 0) {
                    container.innerHTML = data.messages.map(m => {
                        const isUser = m.role === 'user';
                        const roleClass = isUser ? 'client' : 'assistant';
                        const sender = isUser ? 'Клиент' : 'Кира';
                        return `
                            <div class="chat-bubble ${roleClass}" style="margin-bottom: 0.5rem; max-width: 90%;">
                                <span class="chat-bubble-sender" style="font-size: 0.7rem;">${sender}</span>
                                <div class="chat-bubble-content" style="font-size: 0.85rem;">${formatChatMessage(m.text || m.content || '')}</div>
                            </div>
                        `;
                    }).join('');
                    container.scrollTop = container.scrollHeight;
                } else {
                    container.innerHTML = '<div style="text-align: center; color: var(--text-muted); padding: 2rem;">В этой сессии пока нет сохраненных сообщений в хранилище.</div>';
                }
            } catch (e) {
                container.innerHTML = `<div style="text-align: center; color: #f87171; padding: 2rem;">Ошибка загрузки переписки: ${escapeHtml(e.message)}</div>`;
            }
        }

        function closeSessionChatModal() {
            const modal = document.getElementById('sessionChatHistoryModal');
            if (modal) modal.classList.remove('active');
        }

        function openEditFewShotModal(id) {
            const item = qualityFewShots.find(x => x.id === id);
            if (!item) {
                alert('Эталон не найден');
                return;
            }
            const biz = item.business_type || document.getElementById('qFilterBusiness')?.value || 'gladkaya';
            const recordNum = item.dataset_number !== undefined ? item.dataset_number : id;
            document.getElementById('fewShotModalTitle').innerHTML = `<i class="fas fa-edit" style="color: #a78bfa;"></i> Редактирование эталона #${recordNum} <span style="font-size:0.8rem; color:var(--text-muted); font-weight:normal;">(ID: ${id})</span>`;
            document.getElementById('fs_id').value = id;
            document.getElementById('fs_feedback_id').value = '';
            document.getElementById('fs_business').value = biz;
            document.getElementById('fs_category').value = item.category || 'procedure';
            document.getElementById('fs_query').value = item.user_query || '';
            document.getElementById('fs_response').value = item.ideal_response || '';

            const saveBtn = document.getElementById('fs_save_btn');
            if (saveBtn) saveBtn.innerHTML = '<i class="fas fa-save"></i> Сохранить изменения';

            const modal = document.getElementById('qualityFewShotModal');
            if (modal) modal.classList.add('active');
        }

        function closeFewShotModal() {
            const modal = document.getElementById('qualityFewShotModal');
            if (modal) modal.classList.remove('active');
        }

        async function handleSaveFewShot(event) {
            event.preventDefault();
            const fsId = document.getElementById('fs_id')?.value;
            const fbId = document.getElementById('fs_feedback_id')?.value;
            const biz = document.getElementById('fs_business')?.value || 'gladkaya';
            const cat = document.getElementById('fs_category')?.value || 'procedure';
            const userQ = document.getElementById('fs_query')?.value.trim();
            const idealR = document.getElementById('fs_response')?.value.trim();

            if (!userQ || !idealR) {
                alert('Пожалуйста, заполните вопрос клиента и эталонный ответ');
                return;
            }

            try {
                if (fsId) {
                    // Режим обновления существующего эталона
                    const payload = {
                        business_type: biz,
                        category: cat,
                        user_query: userQ,
                        ideal_response: idealR
                    };

                    const res = await fetch(`/api/few-shot/${fsId}`, {
                        method: 'PUT',
                        headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify(payload)
                    });

                    if (res.ok) {
                        closeFewShotModal();
                        if (typeof showToast === 'function') {
                            showToast(`✨ Эталон #${fsId} успешно обновлен!`);
                        }
                        loadQualityFlywheelData();
                    } else {
                        const err = await res.json();
                        alert(`Ошибка обновления: ${err.detail || 'Не удалось обновить эталон'}`);
                    }
                } else {
                    // Режим добавления нового эталона
                    const payload = {
                        business_type: biz,
                        category: cat,
                        user_query: userQ,
                        ideal_response: idealR,
                        quality_score: 1.0,
                        is_verified: 1,
                        feedback_id: fbId ? parseInt(fbId) : null
                    };

                    const res = await fetch('/api/few-shot', {
                        method: 'POST',
                        headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify(payload)
                    });

                    if (res.ok) {
                        closeFewShotModal();
                        if (typeof showToast === 'function') {
                            showToast('🌟 Эталон успешно сохранен и активирован в Few-Shot базе!');
                        }
                        loadQualityFlywheelData();
                    } else {
                        const err = await res.json();
                        alert(`Ошибка сохранения: ${err.detail || 'Не удалось сохранить эталон'}`);
                    }
                }
            } catch (e) {
                console.error('Save Few-Shot error:', e);
                alert('Ошибка сети при сохранении эталона');
            }
        }

        async function deleteFewShotExample(id) {
            if (!confirm(`Удалить эталон #${id} из базы Few-Shot?`)) return;
            const biz = document.getElementById('qFilterBusiness')?.value || 'gladkaya';
            try {
                const res = await fetch(`/api/few-shot/${id}?business_type=${encodeURIComponent(biz)}`, {method: 'DELETE'});
                if (res.ok) {
                    if (typeof showToast === 'function') {
                        showToast(`Эталон #${id} удален`);
                    }
                    loadQualityFlywheelData();
                } else {
                    alert('Не удалось удалить эталон');
                }
            } catch (e) {
                console.error('Delete error:', e);
            }
        }

        async function deleteFeedbackItem(id) {
            if (!confirm(`Удалить запись фидбека #${id}?`)) return;
            const biz = document.getElementById('qFilterBusiness')?.value || 'gladkaya';
            try {
                const res = await fetch(`/api/feedback/${id}?business_type=${encodeURIComponent(biz)}`, {method: 'DELETE'});
                if (res.ok) {
                    if (typeof showToast === 'function') {
                        showToast(`Запись фидбека #${id} удалена`);
                    }
                    loadQualityFlywheelData();
                } else {
                    alert('Не удалось удалить запись фидбека');
                }
            } catch (e) {
                console.error('Delete feedback error:', e);
            }
        }


        function exportQualityFlywheelDataset() {
            const biz = document.getElementById('qFilterBusiness')?.value || 'gladkaya';
            const failures = qualityFeedbacks.filter(f => f.feedback_type === 'negative' || (f.score !== undefined && f.score <= 0.6) || f.feedback_type === 'correction');
            
            const dataset = {
                dataset_name: `Golden Dataset Failures (${biz})`,
                business_type: biz,
                generated_at: new Date().toISOString(),
                total_cases: failures.length,
                eval_cases: failures.map(f => ({
                    eval_case_id: `fb_${f.id}`,
                    business_type: biz,
                    user_input: f.user_query,
                    bot_response_failure: f.bot_response,
                    ideal_response_reference: f.correction_text || null,
                    score: f.score,
                    feedback_type: f.feedback_type,
                    created_at: f.created_at
                }))
            };

            const dataStr = "data:text/json;charset=utf-8," + encodeURIComponent(JSON.stringify(dataset, null, 2));
            const downloadAnchor = document.createElement('a');
            downloadAnchor.setAttribute("href", dataStr);
            downloadAnchor.setAttribute("download", `golden_dataset_${biz}_${Date.now()}.json`);
            document.body.appendChild(downloadAnchor);
            downloadAnchor.click();
            downloadAnchor.remove();

            if (typeof showToast === 'function') {
                showToast(`📥 Выгружено ${failures.length} кейсов в Golden Dataset JSON!`);
            }
        }

