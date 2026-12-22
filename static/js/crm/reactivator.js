/**
 * CRM Module: reactivator.js
 * Reactivator campaigns, clients list and batch targeting
 */

/**
 * CRM Module: reactivator.js
 * Extracted during architectural refactoring
 */

        function startReactivatorTabPolling() {
            if (reactivatorTabPollIntervalId) clearInterval(reactivatorTabPollIntervalId);
            reactivatorTabPollIntervalId = setInterval(() => {
                const navElem = document.getElementById('nav-reactivator');
                if (navElem && navElem.classList.contains('active')) {
                    fetchReactivationStats();
                    fetchReactivationClients();
                } else {
                    if (reactivatorTabPollIntervalId) {
                        clearInterval(reactivatorTabPollIntervalId);
                        reactivatorTabPollIntervalId = null;
                    }
                }
            }, 5000);
        }

        // ====================================================================
        // REACTIVATOR & CAMPAIGN LOGIC
        // ====================================================================
        let currentCockpitTenant = 'all';
        let currentEmployeeFilter = 'all';
        let cockpitAttentionOnly = false;
        let currentCampaignQuota = null;

        function updateCampaignQuotaBadge(data) {
            if (!data || typeof data.remaining_today !== 'number' || typeof data.daily_limit !== 'number') return;
            currentCampaignQuota = {
                remaining_today: data.remaining_today,
                daily_limit: data.daily_limit
            };
            const badge = document.getElementById('campaign-daily-quota-badge');
            if (!badge) return;
            badge.textContent = `Сегодня: ${data.remaining_today} / ${data.daily_limit}`;
            if (data.remaining_today <= 0) {
                badge.style.background = 'rgba(239, 68, 68, 0.14)';
                badge.style.color = '#f87171';
                badge.style.borderColor = 'rgba(239, 68, 68, 0.35)';
            } else if (data.remaining_today <= 5) {
                badge.style.background = 'rgba(245, 158, 11, 0.14)';
                badge.style.color = '#fbbf24';
                badge.style.borderColor = 'rgba(245, 158, 11, 0.35)';
            } else {
                badge.style.background = 'rgba(16, 185, 129, 0.12)';
                badge.style.color = '#34d399';
                badge.style.borderColor = 'rgba(16, 185, 129, 0.28)';
            }
        }

        async function fetchCampaignQuota(tenant = currentCockpitTenant) {
            try {
                let url = '/api/reactivation/campaign_status';
                const biz = (tenant && tenant !== 'all') ? tenant : (window.currentUser?.business_type || '');
                if (biz) {
                    url += `?business_type=${encodeURIComponent(biz)}`;
                }
                const res = await fetch(url);
                if (!res.ok) return;
                const data = await res.json();
                updateCampaignQuotaBadge(data);
            } catch (e) { console.error('fetchCampaignQuota error:', e); }
        }

        async function fetchReactivationStats(tenant = currentCockpitTenant) {
            fetchCampaignQuota(tenant);
            fetchReactivatorSkills(tenant);
            try {
                let url = '/api/reactivation/stats';
                if (tenant) {
                    url += `?business_type=${encodeURIComponent(tenant)}`;
                }
                const res = await fetch(url);
                if (!res.ok) return;
                const stats = await res.json();

                const sleepEl = document.getElementById('react-stat-sleeping');
                if (sleepEl) sleepEl.textContent = stats.sleeping;
                const actEl = document.getElementById('react-stat-active');
                if (actEl) actEl.textContent = stats.active;
                const pauEl = document.getElementById('react-stat-paused');
                if (pauEl) pauEl.textContent = stats.paused;
                const recEl = document.getElementById('react-stat-reactivated');
                if (recEl) recEl.textContent = stats.reactivated;
                const roiEl = document.getElementById('react-stat-roi');
                if (roiEl) roiEl.textContent = `${stats.roi ? stats.roi.toLocaleString() : 0} ₽`;

                const banner = document.getElementById('paused-alert-banner');
                const bannerText = document.getElementById('paused-alert-text');
                if (banner && bannerText) {
                    if (stats.paused > 0) {
                        banner.style.display = 'flex';
                        bannerText.textContent = `⚠️ Внимание: ${stats.paused} клиент(ов) на паузе ожидают ответа человека! Нажмите для фильтрации.`;
                    } else {
                        banner.style.display = 'none';
                    }
                }
            } catch (e) { console.error('fetchReactivationStats error:', e); }
        }

        async function fetchReactivationClients() {
            try {
                let url = '/api/reactivation/clients';
                if (currentCockpitTenant) {
                    url += `?business_type=${encodeURIComponent(currentCockpitTenant)}`;
                }
                const res = await fetch(url);
                if (!res.ok) return;
                allReactivationClients = await res.json();
                applyReactivationFilters();
                updateCockpitPilotBadge();
            } catch (e) { console.error('fetchReactivationClients error:', e); }
        }

        async function updateCockpitPilotBadge() {
            try {
                const isAdmin = window.currentUser && (((window.currentUser.role || '').toLowerCase() === 'admin') || ((window.currentUser.username || '').toLowerCase() === 'admin'));
                if (!isAdmin) return;
                let url = '/api/crm/cockpit/summary';
                if (currentCockpitTenant) {
                    url += `?business_type=${encodeURIComponent(currentCockpitTenant)}`;
                }
                const res = await fetch(url);
                if (!res.ok) return;
                const data = await res.json();
                const badge = document.getElementById('cockpit-pilot-badge');
                if (badge && data.total_sessions !== undefined) {
                    badge.innerHTML = `<i class="fas fa-comments"></i> Сессий: ${data.total_sessions} | 🔴 SOS: ${data.attention_count || 0}`;
                }
            } catch (e) { console.debug('Cockpit summary fetch:', e); }
        }

        function selectCockpitTenant(tenant) {
            const prevTenant = currentCockpitTenant;
            currentCockpitTenant = tenant;
            if (prevTenant !== tenant) {
                resetCampaignTerminal();
                if (typeof selectedBroadcastPhones !== 'undefined' && selectedBroadcastPhones.clear) {
                    selectedBroadcastPhones.clear();
                }
                if (typeof updateBroadcastSelectionUI === 'function') {
                    updateBroadcastSelectionUI();
                }
            }
            ['all', 'gladkaya', 'test'].forEach(t => {
                const btn = document.getElementById(`pilot-t-${t}`);
                if (!btn) return;
                if (t === tenant) {
                    btn.classList.add('active-pilot-tenant');
                    if (t === 'all') {
                        btn.style.background = 'rgba(139, 92, 246, 0.35)';
                        btn.style.borderColor = '#a78bfa';
                        btn.style.boxShadow = '0 0 10px rgba(139, 92, 246, 0.4)';
                    } else if (t === 'gladkaya') {
                        btn.style.background = 'rgba(16, 185, 129, 0.25)';
                        btn.style.borderColor = '#34d399';
                        btn.style.boxShadow = '0 0 10px rgba(16, 185, 129, 0.4)';
                    } else if (t === 'test') {
                        btn.style.background = 'rgba(168, 85, 247, 0.25)';
                        btn.style.borderColor = '#c084fc';
                        btn.style.boxShadow = '0 0 10px rgba(168, 85, 247, 0.4)';
                    }
                    btn.style.fontWeight = '700';
                } else {
                    btn.classList.remove('active-pilot-tenant');
                    btn.style.background = '';
                    btn.style.boxShadow = '';
                    btn.style.fontWeight = '';
                    if (t === 'gladkaya') btn.style.borderColor = 'rgba(16, 185, 129, 0.4)';
                    else if (t === 'test') btn.style.borderColor = 'rgba(168, 85, 247, 0.4)';
                    else btn.style.borderColor = '';
                }
            });

            fetchReactivationClients();
            fetchReactivationStats(tenant);
        }

        function filterByEmployeeRole(role) {
            currentEmployeeFilter = (currentEmployeeFilter === role) ? 'all' : role;
            ['receptionist', 'manager'].forEach(r => {
                const btn = document.getElementById(`pilot-role-${r}`);
                if (!btn) return;
                if (currentEmployeeFilter === r) {
                    btn.classList.add('active-role-filter');
                    if (r === 'receptionist') {
                        btn.style.background = 'rgba(16, 185, 129, 0.3)';
                        btn.style.borderColor = '#34d399';
                        btn.style.boxShadow = '0 0 10px rgba(16, 185, 129, 0.5)';
                    } else {
                        btn.style.background = 'rgba(59, 130, 246, 0.3)';
                        btn.style.borderColor = '#60a5fa';
                        btn.style.boxShadow = '0 0 10px rgba(59, 130, 246, 0.5)';
                    }
                    btn.style.fontWeight = '700';
                } else {
                    btn.classList.remove('active-role-filter');
                    btn.style.boxShadow = '';
                    btn.style.fontWeight = '';
                    if (r === 'receptionist') {
                        btn.style.background = 'rgba(16, 185, 129, 0.12)';
                        btn.style.borderColor = 'rgba(16, 185, 129, 0.3)';
                    } else {
                        btn.style.background = 'rgba(59, 130, 246, 0.12)';
                        btn.style.borderColor = 'rgba(59, 130, 246, 0.3)';
                    }
                }
            });
            applyReactivationFilters();
        }

        function filterByCockpitAttention() {
            cockpitAttentionOnly = !cockpitAttentionOnly;
            const alertBtn = document.getElementById('pilot-role-attention');
            if (alertBtn) {
                if (cockpitAttentionOnly) {
                    alertBtn.classList.add('active-sos-filter');
                    alertBtn.style.background = 'rgba(239, 68, 68, 0.35)';
                    alertBtn.style.borderColor = '#ef4444';
                    alertBtn.style.boxShadow = '0 0 12px rgba(239, 68, 68, 0.6)';
                    alertBtn.style.fontWeight = '700';
                } else {
                    alertBtn.classList.remove('active-sos-filter');
                    alertBtn.style.background = 'rgba(239, 68, 68, 0.15)';
                    alertBtn.style.borderColor = 'rgba(239, 68, 68, 0.4)';
                    alertBtn.style.boxShadow = '';
                    alertBtn.style.fontWeight = '';
                }
            }
            applyReactivationFilters();
        }

        function filterReactivationByStatus(status) {
            activeReactivationFilter = status;
            selectedBroadcastPhones.clear();
            document.querySelectorAll('#section-reactivator .sub-tab').forEach(c => c.classList.remove('active'));
            const map = {'all':'chip-all','sleeping':'chip-sleeping','active':'chip-active','paused':'chip-paused','reactivated':'chip-reactivated'};
            if (map[status] && document.getElementById(map[status])) {
                document.getElementById(map[status]).classList.add('active');
            }
            applyReactivationFilters();
        }

        function applyReactivationFilters() {
            const query = (document.getElementById('reactSearchInput')?.value || '').toLowerCase().trim();
            filteredReactivationClients = allReactivationClients || [];

            // 1. Фильтр по статусу (Все, Спят, ИИ, Пауза, Записаны)
            if (activeReactivationFilter !== 'all') {
                filteredReactivationClients = filteredReactivationClients.filter(c => c.status === activeReactivationFilter);
            }

            // 2. Фильтр Cockpit: Роль сотрудника (Ресепшионист vs Менеджер)
            if (currentEmployeeFilter && currentEmployeeFilter !== 'all') {
                filteredReactivationClients = filteredReactivationClients.filter(c => {
                    const r = c.employee_role || '';
                    if (currentEmployeeFilter === 'receptionist') {
                        return r === 'receptionist';
                    }
                    if (currentEmployeeFilter === 'manager') {
                        return r === 'manager' || r === 'manager_wa' || !r;
                    }
                    return true;
                });
            }

            // 3. Фильтр Cockpit: SOS / Внимание оператора
            if (cockpitAttentionOnly) {
                filteredReactivationClients = filteredReactivationClients.filter(c => {
                    return Boolean(c.has_handover || c.is_paused || c.attention || c.status === 'paused');
                });
            }

            // 4. Поиск по имени, телефону и тегам/заметкам (например: волна1, волна2, карантин)
            if (query) {
                filteredReactivationClients = filteredReactivationClients.filter(c => {
                    const name = (c.name || '').toLowerCase();
                    const phone = (c.phone || '').toLowerCase();
                    const notes = (c.notes || '').toLowerCase();
                    return name.includes(query) || phone.includes(query) || notes.includes(query);
                });
            }

            renderReactivationClientsTable(filteredReactivationClients);
        }

        function setReactWaveFilter(tag) {
            const input = document.getElementById('reactSearchInput');
            if (input) {
                input.value = tag || '';
            }
            document.querySelectorAll('.wave-filter-chip').forEach(btn => {
                const isActive = (btn.dataset.wave || '') === (tag || '');
                btn.classList.toggle('active-wave-chip', isActive);
                btn.style.boxShadow = isActive ? '0 0 8px rgba(139, 92, 246, 0.45)' : '';
                btn.style.fontWeight = isActive ? '700' : '';
            });
            applyReactivationFilters();
        }

        function renderReactivationClientsTable(list) {
            const tbody = document.getElementById('reactClientsTbody');
            if (!tbody) return;

            if (list.length === 0) {
                tbody.innerHTML = '<tr><td colspan="5" style="text-align: center; color: var(--text-muted); padding: 1.5rem;">Клиенты не найдены</td></tr>';
                tbody.dataset.renderedSignature = '__empty__';
                tbody.dataset.selectedPhone = String(selectedClientPhone || '');
                updateReactSelectionUI();
                return;
            }

            // Проверка сигнатуры списка: состав, статус, баланс, роль, тенант, волна и состояние фильтров
            const signature = `${currentCockpitTenant}_${currentEmployeeFilter}_${cockpitAttentionOnly}_` + 
                list.map(c => {
                    const nLow = (c.notes || '').toLowerCase();
                    const wTag = nLow.includes('[волна1]') ? 'w1' : (nLow.includes('[волна2]') ? 'w2' : (nLow.includes('[карантин]') ? 'q' : ''));
                    return `${c.phone}_${c.status}_${c.balance || ''}_${c.employee_role || ''}_${c.business_type || ''}_${wTag}`;
                }).join('|');
            const isChatSelectedSame = tbody.dataset.selectedPhone === String(selectedClientPhone || '');
            if (tbody.dataset.renderedSignature === signature && isChatSelectedSame) {
                updateReactTableRowsCheckedState();
                updateReactSelectionUI();
                return;
            }

            tbody.dataset.renderedSignature = signature;
            tbody.dataset.selectedPhone = String(selectedClientPhone || '');
            tbody.innerHTML = '';

            list.forEach(c => {
                const tr = document.createElement('tr');
                const isChatSelected = selectedClientPhone === c.phone;
                const isBroadcastChecked = selectedBroadcastPhones.has(c.phone);

                if (isChatSelected) tr.classList.add('selected');
                if (isBroadcastChecked) tr.classList.add('broadcast-selected');

                tr.onclick = () => selectReactivationClient(c.phone, c.name, c.business_type);

                let badge = '';
                if (c.status === 'reactivated') badge = '<span class="badge-chip badge-reactivated">Записан</span>';
                else if (c.status === 'active') badge = '<span class="badge-chip badge-active">ИИ Активен</span>';
                else if (c.status === 'paused') badge = '<span class="badge-chip badge-paused">Пауза ИИ</span>';
                else badge = '<span class="badge-chip badge-sleeping">Спит</span>';

                // Метка кабинета (если выбран режим "Все")
                let tenantBadge = '';
                if (c.tenant_label) {
                    const tColor = c.business_type === 'gladkaya' ? '#34d399' : '#c084fc';
                    const tBg = c.business_type === 'gladkaya' ? 'rgba(16, 185, 129, 0.15)' : 'rgba(168, 85, 247, 0.15)';
                    tenantBadge = `<span style="font-size: 0.68rem; padding: 1px 5px; border-radius: 4px; background: ${tBg}; color: ${tColor}; margin-left: 6px;">${escapeHtml(c.tenant_label)}</span>`;
                }

                // Метка роли сотрудника
                let roleBadge = '';
                if (c.employee_role === 'receptionist') {
                    roleBadge = `<span style="font-size: 0.68rem; padding: 1px 5px; border-radius: 4px; background: rgba(16, 185, 129, 0.15); color: #34d399; margin-left: 4px;" title="Холодный поток с рекламы (MaxBot)">🛎️ MaxBot</span>`;
                }

                // Метка волны реактивации
                let waveBadge = '';
                const notesLow = (c.notes || '').toLowerCase();
                if (notesLow.includes('[волна1]')) {
                    waveBadge = `<span style="font-size: 0.68rem; padding: 1px 5px; border-radius: 4px; background: rgba(234, 179, 8, 0.18); color: #facc15; margin-left: 4px;" title="Волна 1: лояльные (2+ визита)">🥇 В1</span>`;
                } else if (notesLow.includes('[волна2]')) {
                    waveBadge = `<span style="font-size: 0.68rem; padding: 1px 5px; border-radius: 4px; background: rgba(148, 163, 184, 0.18); color: #cbd5e1; margin-left: 4px;" title="Волна 2: тёплые (1 визит)">🥈 В2</span>`;
                } else if (notesLow.includes('[карантин]')) {
                    waveBadge = `<span style="font-size: 0.68rem; padding: 1px 5px; border-radius: 4px; background: rgba(56, 189, 248, 0.15); color: #7dd3fc; margin-left: 4px;" title="Карантин: на проверку мастеру">🧊 Карантин</span>`;
                }

                // Индикатор SOS
                let sosBadge = '';
                if (c.has_handover) {
                    sosBadge = `<span style="font-size: 0.68rem; padding: 1px 5px; border-radius: 4px; background: rgba(239, 68, 68, 0.25); color: #f87171; margin-left: 4px;" title="Требует внимания оператора">🔴 SOS</span>`;
                }

                tr.innerHTML = `
                    <td style="text-align: center; width: 40px;" onclick="event.stopPropagation()">
                        <input type="checkbox" class="react-client-cb" ${isBroadcastChecked ? 'checked' : ''} onchange="toggleReactClientSelection('${escapeHtml(c.phone)}', this.checked)">
                    </td>
                    <td><strong>${escapeHtml(c.name)}</strong>${tenantBadge}${roleBadge}${waveBadge}${sosBadge}</td>
                    <td><code>${escapeHtml(c.phone)}</code></td>
                    <td>${escapeHtml(c.balance || '0 ₽')}</td>
                    <td>${badge}</td>
                `;
                tbody.appendChild(tr);
            });

            updateReactSelectionUI();
        }

        function toggleReactClientSelection(phone, checked) {
            if (checked) {
                selectedBroadcastPhones.add(phone);
            } else {
                selectedBroadcastPhones.delete(phone);
            }
            updateReactTableRowsCheckedState();
            updateReactSelectionUI();
        }

        function selectAllFilteredReactClients() {
            filteredReactivationClients.forEach(c => {
                if (c.phone) selectedBroadcastPhones.add(c.phone);
            });
            updateReactTableRowsCheckedState();
            updateReactSelectionUI();
        }

        function selectTopNReactClients(n) {
            const topList = filteredReactivationClients.slice(0, n);
            topList.forEach(c => {
                if (c.phone) selectedBroadcastPhones.add(c.phone);
            });
            updateReactTableRowsCheckedState();
            updateReactSelectionUI();
        }

        function clearReactSelection() {
            selectedBroadcastPhones.clear();
            updateReactTableRowsCheckedState();
            updateReactSelectionUI();
        }

        function toggleSelectAllReactClients(checked) {
            if (checked) {
                filteredReactivationClients.forEach(c => {
                    if (c.phone) selectedBroadcastPhones.add(c.phone);
                });
            } else {
                filteredReactivationClients.forEach(c => {
                    if (c.phone) selectedBroadcastPhones.delete(c.phone);
                });
            }
            updateReactTableRowsCheckedState();
            updateReactSelectionUI();
        }

        function updateReactTableRowsCheckedState() {
            const tbody = document.getElementById('reactClientsTbody');
            if (!tbody) return;
            const rows = tbody.querySelectorAll('tr');
            rows.forEach(tr => {
                const cb = tr.querySelector('.react-client-cb');
                if (cb) {
                    const phone = cb.getAttribute('onchange')?.match(/'([^']+)'/)?.[1];
                    if (phone) {
                        const isChecked = selectedBroadcastPhones.has(phone);
                        cb.checked = isChecked;
                        if (isChecked) {
                            tr.classList.add('broadcast-selected');
                        } else {
                            tr.classList.remove('broadcast-selected');
                        }
                    }
                }
            });
        }

        function updateReactSelectionUI() {
            const count = selectedBroadcastPhones.size;
            const badge = document.getElementById('reactSelectedCountBadge');
            if (badge) {
                badge.textContent = count;
                badge.className = count > 0 ? 'badge-chip badge-active' : 'badge-chip badge-sleeping';
            }

            const totalSpan = document.getElementById('reactTotalCountSpan');
            if (totalSpan) {
                totalSpan.textContent = filteredReactivationClients.length;
            }

            const launchBtnBadge = document.getElementById('launchBtnCountBadge');
            if (launchBtnBadge) {
                if (count > 0) {
                    launchBtnBadge.textContent = count;
                    launchBtnBadge.style.display = 'inline-block';
                } else {
                    launchBtnBadge.style.display = 'none';
                }
            }

            const masterCb = document.getElementById('reactSelectAllCheckbox');
            if (masterCb) {
                const totalFiltered = filteredReactivationClients.length;
                if (totalFiltered === 0) {
                    masterCb.checked = false;
                    masterCb.indeterminate = false;
                } else {
                    const selectedInFiltered = filteredReactivationClients.filter(c => selectedBroadcastPhones.has(c.phone)).length;
                    if (selectedInFiltered === totalFiltered) {
                        masterCb.checked = true;
                        masterCb.indeterminate = false;
                    } else if (selectedInFiltered > 0) {
                        masterCb.checked = false;
                        masterCb.indeterminate = true;
                    } else {
                        masterCb.checked = false;
                        masterCb.indeterminate = false;
                    }
                }
            }
        }



        function setQuickPrompt(type) {
            const currentBiz = (window.currentUser && window.currentUser.business_type) || 'gladkaya';
            const ch = (window.currentUser?.ui_config?.primary_channel || '').toLowerCase();
            const isForma = currentBiz === 'forma' || currentBiz === 'potapova';
            const isMaxCabinet = ch === 'max_personal' || ch === 'maxbot' || currentBiz === 'test';

            const templates = {
                'promo': isMaxCabinet
                    ? `Здравствуйте, {имя}! ✨\n\nПриглашаю на персональный косметологический уход и диагностику состояния кожи в этом месяце! 🌸\n🍀 Скидка 15% на первый комплексный уход для лица\n🍀 Подбор домашнего ухода по типу кожи в ПОДАРОК 🎁\n\nНапишите в ответном сообщении удобный день — подберем окошко!`
                    : (isForma 
                        ? `Здравствуйте, {имя}! 🌸\n\nСпециальное предложение от студии «Форма»! ❤️🔥\n🍀 Комплексный уход и восстанавливающие процедуры со скидкой 15%!\n🍀 Консультация мастера и индивидуальный подбор домашнего ухода в ПОДАРОК! 🎁\n🍀 При записи на этой неделе — дополнительный приятный бонус! 💇‍♀️✨\n\nКоличество свободных окошек ограничено. Подберем для вас удобное время?`
                        : `Здравствуйте, {имя}! 🌸\n\nСпециальное предложение от студии красоты! 🔥\n🍀 Скидка 15% на комплексный уход за кожей лица при записи в этом месяце! 🌸\n🍀 Подбор домашнего ухода и консультация косметолога в ПОДАРОК! 🎁\n🍀 При записи вдвоем — дополнительный бонус для каждой! 👯‍♀️\n\nЗаписаться или задать вопрос можно прямо в ответном сообщении! ☝🏼`),
                'cream': `Здравствуйте, {имя}! 🌸\n\nПодскажите, пожалуйста, как ваш крем ({крем})? Не закончился ли еще флакончик? 🥰\nСейчас для домашнего ухода отлично подойдет наше новое средство, которое идеально дополняет уход и помогает сохранять свежесть кожи! ✨\n\nПодберем для вас крем на этот сезон?`,
                'procedure': `Здравствуйте, {имя}! 🌸\n\nПрошло уже некоторое время с вашей последней процедуры — «{процедура}». 💆‍♀️\nЧтобы сохранить отличный эффект, упругость и здоровье кожи, рекомендуем повторить процедуру! 🥰\n\nУ нас есть свободные окошки на этой неделе. Подберем для вас удобное время?`
            };

            const textarea = document.getElementById('campaign-prompt');
            textarea.value = templates[type] || '';
            textarea.focus();
            autoResizeTextarea(textarea);
        }

        let REACTIVATION_SKILL_TEMPLATES = {
            reactivation_choice: {
                stage1: '{имя}, здравствуйте! Это студия Александры. Вы были у нас около года назад — сейчас формируем расписание и закрытые условия для постоянных гостей. Подскажите, что для вас сейчас актуальнее, если выбирать для себя: больше хочется расслабиться (массаж/уход) или освежить образ (губы/косметология)?',
                stage2: '{имя}, добрый день! Не буду отвлекать, просто чтобы не потерялось: для тех, кто был у нас в прошлом году, Александра до конца недели оставила спеццену на скульптурный массаж (2 500 ₽) и губы (6 000 ₽). Если интересно — напишите «+», скину детали и свободные окошки.'
            },
            reactivation_checkin: {
                stage1: '{имя}, добрый день! Это студия Александры. Мы наводим порядок в базе — вы были у нас примерно год назад. Подскажите, пожалуйста, вы сейчас ходите на процедуры или пока на паузе? Можно просто цифрой:\n1 — хожу регулярно\n2 — на паузе, но планирую вернуться\n3 — пока неактуально',
                stage2: '{имя}, добрый день! Не буду отвлекать, просто чтобы не потерялось: для тех, кто был у нас в прошлом году, Александра до конца недели оставила спеццену на скульптурный массаж (2 500 ₽) и губы (6 000 ₽). Если интересно — напишите «+», скину детали и свободные окошки.'
            }
        };

        async function fetchReactivatorSkills(tenant = currentCockpitTenant) {
            const sel = document.getElementById('campaign-skill-id');
            if (!sel) return;
            try {
                const biz = (tenant && tenant !== 'all') ? tenant : (window.currentUser?.business_type || '');
                let url = '/api/reactivation/skills';
                if (biz) {
                    url += `?business_type=${encodeURIComponent(biz)}`;
                }
                const res = await fetch(url);
                if (!res.ok) return;
                const data = await res.json();
                const skills = Array.isArray(data.skills) ? data.skills : [];
                const prevVal = sel.value;

                const newTemplates = {};
                const opts = ['<option value="">Без навыка (обычная рассылка)</option>'];
                skills.forEach(s => {
                    newTemplates[s.id] = {
                        stage1: s.stage1_template || '',
                        stage2: s.stage2_template || ''
                    };
                    const badge = s.badge ? ` (${s.badge})` : '';
                    const escId = String(s.id).replace(/"/g, '&quot;');
                    const escTitle = String(s.title || s.id).replace(/</g, '&lt;').replace(/>/g, '&gt;');
                    opts.push(`<option value="${escId}">🎯 ${escTitle}${badge}</option>`);
                });
                REACTIVATION_SKILL_TEMPLATES = newTemplates;
                sel.innerHTML = opts.join('');
                if (prevVal && newTemplates[prevVal]) {
                    sel.value = prevVal;
                }
            } catch (e) {
                console.error('fetchReactivatorSkills error:', e);
            }
        }

        function onCampaignSkillChange() {
            const skillId = document.getElementById('campaign-skill-id')?.value || '';
            const stage2El = document.getElementById('campaign-stage-2');
            let isStage2 = stage2El?.checked || false;
            if (!skillId || !REACTIVATION_SKILL_TEMPLATES[skillId]) return;

            const skillTpl = REACTIVATION_SKILL_TEMPLATES[skillId];
            if (isStage2 && !skillTpl.stage2) {
                if (stage2El) stage2El.checked = false;
                isStage2 = false;
            }
            const tpl = isStage2
                ? (skillTpl.stage2 || skillTpl.stage1)
                : skillTpl.stage1;
            const textarea = document.getElementById('campaign-prompt');
            if (textarea) {
                textarea.value = tpl;
                autoResizeTextarea(textarea);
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
            autoResizeTextarea(textarea);
        }

        function toggleRawMode(isRaw) {
            const nameCb = document.getElementById('broadcast-opt-name');
            const footerCb = document.getElementById('broadcast-opt-footer');
            if (isRaw) {
                if (nameCb) nameCb.checked = false;
                if (footerCb) footerCb.checked = false;
            } else {
                if (nameCb) nameCb.checked = true;
                if (footerCb) footerCb.checked = true;
            }
        }

        function onBroadcastOptionChange() {
            const rawCb = document.getElementById('broadcast-opt-raw');
            const nameCb = document.getElementById('broadcast-opt-name');
            const footerCb = document.getElementById('broadcast-opt-footer');
            if (rawCb && rawCb.checked && ((nameCb && nameCb.checked) || (footerCb && footerCb.checked))) {
                rawCb.checked = false;
            }
        }

        async function composeWithAI() {
            const textarea = document.getElementById('campaign-prompt');
            const currentVal = textarea.value.trim();
            const idea = prompt("Опишите задачу или тему рассылки (например: скидка 20% на маникюр в пятницу):", currentVal);
            if (!idea) return;

            document.getElementById('terminal-section').style.display = 'block';
            addLog('✨ Нейросеть составляет продающий текст для WhatsApp рассылки...', 'system');

            try {
                const res = await fetch('/api/reactivation/ai_compose', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({prompt: idea})
                });
                if (res.ok) {
                    const data = await res.json();
                    textarea.value = data.text;
                    autoResizeTextarea(textarea);
                    addLog('✨ Текст успешно составлен и помещен в поле! Вы можете отредактировать его.', 'success');
                } else {
                    addLog('Не удалось составить текст через ИИ.', 'error');
                }
            } catch (e) {
                addLog(`Ошибка составления текста ИИ: ${e.message}`, 'error');
            }
        }

        function launchCampaign() {
            const count = selectedBroadcastPhones.size;
            const titleEl = document.getElementById('launchCampaignModalTitle');
            const bodyEl = document.getElementById('launchCampaignModalBody');
            const confirmBtn = document.getElementById('launchConfirmBtn');

            if (count > 0) {
                const selectedClients = (allReactivationClients || []).filter(c => selectedBroadcastPhones.has(c.phone));
                let previewNames = selectedClients.slice(0, 5).map(c => `<b>${escapeHtml(c.name || 'Клиент')}</b> (<span style="font-family: monospace;">+${escapeHtml(c.phone)}</span>)`).join(', ');
                if (selectedClients.length > 5) {
                    previewNames += `<br><span style="color: var(--text-muted); font-size: 0.8rem;">... и ещё ${selectedClients.length - 5} контактов</span>`;
                }

                // Превью сформированного сообщения для первого получателя
                const promptVal = document.getElementById('campaign-prompt')?.value || '';
                const rawName = selectedClients[0]?.name || selectedClients[0]?.first_name || '';
                const firstName = typeof window.extractFirstName === 'function'
                    ? window.extractFirstName(rawName)
                    : (selectedClients[0]?.first_name || (rawName.trim().split(' ')[0] || 'Клиент'));
                const previewMsg = buildPersonalizedMessageForClient(selectedClients[0], promptVal) || '(Стандартная акция салона)';
                const ch = (window.currentUser?.ui_config?.primary_channel || '').toLowerCase();
                const isMaxCabinet = ch === 'max_personal' || ch === 'maxbot' || (window.currentUser?.business_type || '').toLowerCase() === 'test';
                const channelTitle = isMaxCabinet ? 'MAX' : 'WhatsApp';
                const waveLimit = parseInt(document.getElementById('campaign-limit')?.value) || 0;
                const remainingToday = currentCampaignQuota ? currentCampaignQuota.remaining_today : null;
                const dailyLimit = currentCampaignQuota ? currentCampaignQuota.daily_limit : null;
                let effectiveCount = waveLimit > 0 ? Math.min(count, waveLimit) : count;
                if (remainingToday !== null) {
                    effectiveCount = Math.min(effectiveCount, remainingToday);
                }
                const quotaNote = (remainingToday !== null && dailyLimit !== null)
                    ? ` (остаток на сегодня: <strong>${remainingToday}/${dailyLimit}</strong>)`
                    : '';
                const summaryLine = (remainingToday !== null && remainingToday <= 0)
                    ? `<p style="color: #f87171; font-size: 0.92rem; margin-bottom: 0.5rem;"><strong>Суточный лимит исчерпан (${remainingToday}/${dailyLimit}).</strong> Отправка возобновится завтра.</p>`
                    : (effectiveCount < count)
                        ? `<p style="color: var(--text-muted); font-size: 0.92rem; margin-bottom: 0.5rem;">Будет отправлено <strong>${effectiveCount} из ${count} выбранных</strong> контактов через <strong>${channelTitle}</strong>${quotaNote}.</p>`
                        : `<p style="color: var(--text-muted); font-size: 0.92rem; margin-bottom: 0.5rem;">Рассылка будет отправлена <strong>по этим ${count} выбранным контактам</strong> через подключенный мессенджер (<strong>${channelTitle}</strong>)${quotaNote}.</p>`;

                titleEl.innerHTML = `<i class="fas fa-paper-plane" style="color: var(--accent-purple-light, #a855f7);"></i> Подтверждение рассылки`;
                bodyEl.innerHTML = `
                    <div style="background: rgba(37, 211, 102, 0.1); border: 1px solid rgba(37, 211, 102, 0.3); border-radius: 10px; padding: 1rem; margin-bottom: 0.85rem; text-align: left;">
                        <div style="font-weight: 700; color: #4ade80; margin-bottom: 0.5rem; display: flex; align-items: center; gap: 0.4rem;">
                            <i class="fas fa-check-circle"></i> Выбрано получателей: ${count}
                        </div>
                        <div style="font-size: 0.85rem; color: var(--text-main); line-height: 1.5; max-height: 90px; overflow-y: auto;">
                            ${previewNames}
                        </div>
                    </div>
                    <div style="background: rgba(255, 255, 255, 0.03); border: 1px solid var(--border-color); border-radius: 10px; padding: 0.85rem; margin-bottom: 1rem; text-align: left;">
                        <div style="font-size: 0.75rem; text-transform: uppercase; letter-spacing: 0.5px; color: var(--accent-purple-light); margin-bottom: 0.4rem; font-weight: 600;">
                            💬 Превью сообщения для первого клиента (${escapeHtml(firstName)}):
                        </div>
                        <div style="font-size: 0.85rem; color: #e2e8f0; white-space: pre-wrap; line-height: 1.45; max-height: 120px; overflow-y: auto; font-family: inherit;">
                            ${escapeHtml(previewMsg)}
                        </div>
                    </div>
                    ${summaryLine}
                `;
                if (remainingToday !== null && remainingToday <= 0) {
                    confirmBtn.style.display = 'none';
                } else {
                    confirmBtn.style.display = 'inline-flex';
                    confirmBtn.innerHTML = `<i class="fas fa-paper-plane"></i> Запустить рассылку (${effectiveCount})`;
                }
            } else {
                titleEl.innerHTML = `<i class="fas fa-exclamation-triangle" style="color: #f59e0b;"></i> Контакты не выбраны`;
                bodyEl.innerHTML = `
                    <div style="background: rgba(245, 158, 11, 0.1); border: 1px solid rgba(245, 158, 11, 0.3); border-radius: 10px; padding: 1rem; margin-bottom: 1rem; text-align: left;">
                        <div style="font-weight: 700; color: #fbbf24; margin-bottom: 0.4rem; display: flex; align-items: center; gap: 0.4rem;">
                            <i class="fas fa-hand-paper"></i> Выберите контакты для рассылки
                        </div>
                        <div style="font-size: 0.85rem; color: var(--text-muted); line-height: 1.4;">
                            Чтобы избежать случайной отправки сообщений сразу всей базе, отметьте галочками контакты в таблице слева или выберите быстрый вариант:
                        </div>
                    </div>
                    <div style="display: flex; flex-direction: column; gap: 0.5rem; margin-top: 0.75rem;">
                        <button type="button" class="btn-action" style="justify-content: center; padding: 0.6rem;" onclick="selectAllFilteredReactClients(); launchCampaign();">
                            <i class="fas fa-check-double"></i> Выбрать все контакты списка (${filteredReactivationClients.length})
                        </button>
                        <button type="button" class="btn-action" style="justify-content: center; padding: 0.6rem;" onclick="selectTopNReactClients(5); launchCampaign();">
                            <i class="fas fa-users"></i> Выбрать первые 5 контактов
                        </button>
                    </div>
                `;
                confirmBtn.style.display = 'none';
            }

            document.getElementById('launchCampaignModal').classList.add('active');
        }

        function closeLaunchCampaignModal() {
            document.getElementById('launchCampaignModal').classList.remove('active');
        }

        async function confirmLaunchCampaign() {
            closeLaunchCampaignModal();
            const prompt = document.getElementById('campaign-prompt').value;
            const isRaw = document.getElementById('broadcast-opt-raw')?.checked || false;
            const inclFooter = document.getElementById('broadcast-opt-footer')?.checked !== false;
            const inclName = document.getElementById('broadcast-opt-name')?.checked !== false;
            const delay = Math.max(45.0, parseFloat(document.getElementById('campaign-delay').value) || 45.0);
            const limit = parseInt(document.getElementById('campaign-limit').value) || 0;
            const skillId = document.getElementById('campaign-skill-id')?.value || null;
            const isStage2 = document.getElementById('campaign-stage-2')?.checked || false;
            const target_phones = Array.from(selectedBroadcastPhones);

            if (target_phones.length === 0) {
                alert('Пожалуйста, выберите хотя бы один контакт галочкой в таблице для отправки рассылки.');
                return;
            }

            document.getElementById('terminal-section').style.display = 'block';
            addLog(`Инициализация целевой рассылки по ${target_phones.length} контактам (пауза ${delay}с${skillId ? `, навык: ${skillId}, этап ${isStage2 ? 2 : 1}` : ''})...`, 'system');

            const payload = {
                prompt,
                delay_sec: delay,
                limit,
                target_phones,
                raw_mode: isRaw,
                include_footer: inclFooter,
                include_name: inclName,
                skill_id: skillId,
                stage: isStage2 ? 2 : 1,
                only_unanswered: isStage2,
                min_hours_since_stage1: isStage2 ? 48.0 : 0.0
            };
            if (currentCockpitTenant && currentCockpitTenant !== 'all') {
                payload.business_type = currentCockpitTenant;
            } else if (window.currentUser?.business_type) {
                payload.business_type = window.currentUser.business_type;
            }
            if (window.currentUser?.ui_config?.primary_channel) {
                payload.channel = window.currentUser.ui_config.primary_channel;
            }

            try {
                const res = await fetch('/api/reactivation/launch', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify(payload)
                });
                if (res.ok) {
                    const data = await res.json();
                    addLog(data.message, 'success');
                    if (campaignPollIntervalId) clearInterval(campaignPollIntervalId);
                    campaignPollIntervalId = setInterval(pollCampaignStatus, 1500);
                } else {
                    const err = await res.json();
                    addLog(`Ошибка: ${err.detail || 'Не удалось запустить рассылку'}`, 'error');
                }
            } catch (e) { addLog(`Ошибка: ${e.message}`, 'error'); }
        }

        let lastLogCount = 0;
        function resetCampaignTerminal() {
            if (typeof campaignPollIntervalId !== 'undefined' && campaignPollIntervalId) {
                clearInterval(campaignPollIntervalId);
                campaignPollIntervalId = null;
            }
            lastLogCount = 0;
            const body = document.getElementById('terminal-body');
            if (body) {
                body.innerHTML = '<div class="terminal-row system">> Готов к запуску рассылки...</div>';
            }
        }
        window.resetCampaignTerminal = resetCampaignTerminal;

        async function pollCampaignStatus() {
            try {
                let url = '/api/reactivation/campaign_status';
                const biz = (currentCockpitTenant && currentCockpitTenant !== 'all')
                    ? currentCockpitTenant
                    : (window.currentUser?.business_type || '');
                if (biz) {
                    url += `?business_type=${encodeURIComponent(biz)}`;
                }
                const res = await fetch(url);
                if (!res.ok) return;
                const data = await res.json();
                updateCampaignQuotaBadge(data);

                if (data.logs && data.logs.length > lastLogCount) {
                    for (let i = lastLogCount; i < data.logs.length; i++) {
                        addLog(data.logs[i], 'system');
                    }
                    lastLogCount = data.logs.length;
                }

                if (!data.is_running && campaignPollIntervalId) {
                    clearInterval(campaignPollIntervalId);
                    addLog('Рассылка завершена!', 'success');
                    fetchReactivationStats();
                    fetchReactivationClients();
                }
            } catch (e) { console.error(e); }
        }

        async function startCampaign() {
            const prompt = document.getElementById('campaign-prompt').value;
            const isRaw = document.getElementById('broadcast-opt-raw')?.checked || false;
            const inclFooter = document.getElementById('broadcast-opt-footer')?.checked !== false;
            const inclName = document.getElementById('broadcast-opt-name')?.checked !== false;
            const target_phones = selectedBroadcastPhones.size > 0 ? Array.from(selectedBroadcastPhones) : null;
            document.getElementById('terminal-section').style.display = 'block';
            
            if (target_phones) {
                addLog(`Генерация черновиков для выбранных ${target_phones.length} контактов по вашему тексту...`, 'system');
            } else {
                addLog('Генерация черновиков сообщений для всей базы по вашему тексту...', 'system');
            }

            try {
                const res = await fetch('/api/reactivation/start', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({
                        segment: 'all',
                        prompt,
                        target_phones,
                        raw_mode: isRaw,
                        include_footer: inclFooter,
                        include_name: inclName
                    })
                });
                if (res.ok) {
                    const data = await res.json();
                    addLog(`Сгенерированы черновики для ${data.clients_processed} клиентов на основе вашего текста!`, 'success');
                    fetchReactivationStats();
                    fetchReactivationClients();
                    if (selectedClientPhone) {
                        loadChat(selectedClientPhone);
                    }
                }
            } catch (e) { addLog(`Ошибка: ${e.message}`, 'error'); }
        }

        async function exportMessages() {
            try {
                const res = await fetch('/api/reactivation/export', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({format: 'whatsapp'})
                });
                if (res.ok) {
                    const data = await res.json();
                    const blob = new Blob([JSON.stringify(data.messages, null, 2)], {type: 'application/json'});
                    const url = URL.createObjectURL(blob);
                    const a = document.createElement('a');
                    a.href = url;
                    a.download = `reactivation_export_${new Date().toISOString().slice(0,10)}.json`;
                    a.click();
                }
            } catch (e) { console.error(e); }
        }

        function addLog(text, type = 'system') {
            const body = document.getElementById('terminal-body');
            const row = document.createElement('div');
            row.className = `terminal-row ${type}`;
            row.textContent = `[${new Date().toLocaleTimeString()}] ${text}`;
            body.appendChild(row);
            body.scrollTop = body.scrollHeight;
        }

        // ====================================================================
        // WHATSAPP WEB CONNECTION STATUS & RECONNECT LOGIC
