/**
 * CRM Module: clients.js
 * Extracted during architectural refactoring
 */

        // ====================================================================
        // CLIENTS DATABASE LOGIC
        // ====================================================================
        async function fetchFullClients() {
            const tbody = document.getElementById('fullClientsTbody');
            try {
                const res = await fetch('/api/clients');
                if (!res.ok) {
                    if (tbody) tbody.innerHTML = `<tr><td colspan="5" style="text-align: center; color: var(--accent-red); padding: 1.5rem;">Ошибка загрузки клиентов (${res.status} ${res.statusText}) <button class="btn-secondary" style="margin-left: 0.5rem; padding: 0.2rem 0.5rem;" onclick="fetchFullClients()"><i class="fas fa-sync-alt"></i> Повторить</button></td></tr>`;
                    return;
                }
                const data = await res.json();
                allFullClients = Array.isArray(data) ? data : [];
                const statElem = document.getElementById('stat-clients');
                if (statElem) {
                    statElem.textContent = allFullClients.length;
                }
                filterFullClientsTable();
            } catch (e) {
                console.error("Ошибка при получении базы клиентов:", e);
                if (tbody) tbody.innerHTML = `<tr><td colspan="5" style="text-align: center; color: var(--accent-red); padding: 1.5rem;">Сетевая ошибка при загрузке клиентов <button class="btn-secondary" style="margin-left: 0.5rem; padding: 0.2rem 0.5rem;" onclick="fetchFullClients()"><i class="fas fa-sync-alt"></i> Повторить</button></td></tr>`;
            }
        }

        function filterFullClientsTable() {
            const query = (document.getElementById('fullClientsSearchInput')?.value || '').toLowerCase().trim();
            let filtered = allFullClients || [];
            if (query) {
                filtered = filtered.filter(c => {
                    const name = (c.name || '').toLowerCase();
                    const phone = (c.phone || '').toLowerCase();
                    const skin = (c.skin_profile || '').toLowerCase();
                    const home = (c.home_care || '').toLowerCase();
                    const notes = (c.notes || '').toLowerCase();
                    return name.includes(query) || phone.includes(query) || skin.includes(query) || home.includes(query) || notes.includes(query);
                });
            }
            const countBadge = document.getElementById('clientsCountBadge');
            if (countBadge) {
                countBadge.textContent = `${filtered.length} контактов`;
            }
            renderFullClientsTable(filtered);
        }

        function renderFullClientsTable(list) {
            const tbody = document.getElementById('fullClientsTbody');
            if (!tbody) return;
            tbody.innerHTML = '';

            if (!list || list.length === 0) {
                tbody.innerHTML = '<tr><td colspan="5" style="text-align: center; color: var(--text-muted); padding: 2rem;">База клиентов пуста</td></tr>';
                return;
            }

            list.forEach(c => {
                const tr = document.createElement('tr');
                const safeName = escapeHtml(c.name || 'Без имени');
                const safePhone = escapeHtml(c.phone || '—');
                const safeBalance = escapeHtml(c.balance || '0.00');
                const skinProfile = c.skin_profile || '';
                const cId = c.id;
                const cNameRaw = c.name || '';
                const cPhoneRaw = c.phone || '';
                const cBalanceRaw = c.balance || '0.00';
                const notesLower = (c.notes || '').toLowerCase();
                const isNoBroadcast = notesLower.includes('нет рассыл') || (c.name || '').toLowerCase().includes('нет рассыл') || notesLower.includes('отказ') || notesLower.includes('стоп');

                tr.innerHTML = `
                    <td>#${cId}</td>
                    <td>
                        <div style="font-weight: 600; color: #ffffff; cursor: pointer; display: flex; align-items: center; gap: 0.5rem; flex-wrap: wrap;" onclick="openClientCard360Modal(${cId})">
                            <span>${safeName}</span>
                            ${isNoBroadcast ? `<span class="badge-chip" style="background: rgba(239, 68, 68, 0.2); color: #f87171; border: 1px solid rgba(239, 68, 68, 0.4); font-size: 0.72rem; padding: 0.15rem 0.45rem; border-radius: 6px; display: inline-flex; align-items: center; gap: 0.3rem;"><i class="fas fa-ban"></i> Нет рассылки</span>` : ''}
                        </div>
                        ${skinProfile ? `<div style="margin-top: 0.25rem;"><span class="tag-pill skin-concern"><i class="fas fa-heartbeat"></i> ${escapeHtml(skinProfile.substring(0, 48))}${skinProfile.length > 48 ? '...' : ''}</span></div>` : ''}
                    </td>
                    <td><code>${safePhone}</code></td>
                    <td><strong style="color: var(--accent-green);">${safeBalance} ₽</strong></td>
                    <td style="text-align: right;">
                        <button class="btn-action" style="background: rgba(236, 72, 153, 0.15); color: #f472b6; border-color: rgba(236, 72, 153, 0.3); padding: 0.35rem 0.65rem;" onclick="openClientCard360Modal(${cId})" title="Открыть 360° досье клиента">
                            <i class="fas fa-id-card"></i> Досье
                        </button>
                        <button class="btn-action edit-btn" style="padding: 0.35rem 0.65rem; margin-left: 0.25rem;" title="Редактировать">
                            <i class="fas fa-edit"></i>
                        </button>
                        <button class="btn-action cancel delete-btn" style="padding: 0.35rem 0.65rem; margin-left: 0.25rem;" title="Удалить">
                            <i class="fas fa-trash-alt"></i>
                        </button>
                    </td>
                `;

                tr.querySelector('.edit-btn')?.addEventListener('click', () => {
                    openEditClientModal(cId, cNameRaw, cPhoneRaw, cBalanceRaw);
                });

                tr.querySelector('.delete-btn')?.addEventListener('click', () => {
                    openDeleteClientModal(cId, cNameRaw);
                });

                tbody.appendChild(tr);
            });
        }

        let clientToDeleteId = null;

        function openDeleteClientModal(id, name) {
            clientToDeleteId = id;
            const nameStr = name ? ` «${escapeHtml(name)}»` : '';
            document.getElementById('confirmDeleteClientText').textContent = `Вы уверены, что хотите удалить клиента${nameStr}? Это действие нельзя отменить.`;
            document.getElementById('confirmDeleteClientModal').classList.add('active');
        }

        function closeConfirmDeleteClientModal() {
            clientToDeleteId = null;
            document.getElementById('confirmDeleteClientModal').classList.remove('active');
        }

        function deleteClientFromEditModal() {
            const id = document.getElementById('ec_id').value;
            const name = document.getElementById('ec_name').value;
            if (id) {
                openDeleteClientModal(id, name);
            }
        }

        async function confirmDeleteClient() {
            if (!clientToDeleteId) return;
            try {
                const res = await fetch(`/api/clients/${clientToDeleteId}`, { method: 'DELETE' });
                if (res.ok) {
                    closeConfirmDeleteClientModal();
                    closeEditClientModal();
                    fetchFullClients();
                } else {
                    alert('Ошибка при удалении клиента');
                }
            } catch (err) {
                console.error(err);
                alert('Сетевая ошибка при удалении клиента');
            }
        }

        function openEditClientModal(id, name, phone, balance) {
            document.getElementById('ec_id').value = id;
            document.getElementById('ec_name').value = name;
            document.getElementById('ec_phone').value = phone;
            document.getElementById('ec_balance').value = balance;
            document.getElementById('editClientModal').classList.add('active');
        }

        function closeEditClientModal() {
            document.getElementById('editClientModal').classList.remove('active');
        }

        async function saveClientEdit(e) {
            e.preventDefault();
            const id = document.getElementById('ec_id').value;
            const data = {
                name: document.getElementById('ec_name').value,
                phone: document.getElementById('ec_phone').value,
                balance: document.getElementById('ec_balance').value
            };

            try {
                const res = await fetch(`/api/clients/${id}`, {
                    method: 'PUT',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify(data)
                });
                if (res.ok) {
                    closeEditClientModal();
                    fetchFullClients();
                }
            } catch (err) { console.error(err); }
        }

        function openAddClientModal() {
            const form = document.getElementById('addClientForm');
            if (form) form.reset();
            const balanceInput = document.getElementById('ac_balance');
            if (balanceInput) balanceInput.value = '0.00';
            const modal = document.getElementById('addClientModal');
            if (modal) modal.classList.add('active');
            setTimeout(() => {
                document.getElementById('ac_name')?.focus();
            }, 50);
        }

        function closeAddClientModal() {
            const modal = document.getElementById('addClientModal');
            if (modal) modal.classList.remove('active');
        }

        async function saveNewClient(e) {
            e.preventDefault();
            const btn = document.getElementById('ac_submit_btn');
            if (btn) btn.disabled = true;

            const name = (document.getElementById('ac_name')?.value || '').trim();
            const phone = (document.getElementById('ac_phone')?.value || '').trim();
            const balance = (document.getElementById('ac_balance')?.value || '0.00').trim();
            const source = document.getElementById('ac_source')?.value || 'direct';

            if (!name || !phone) {
                alert('Пожалуйста, укажите имя и номер телефона');
                if (btn) btn.disabled = false;
                return;
            }

            try {
                const res = await fetch('/api/clients', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({
                        name: name,
                        phone: phone,
                        balance: balance || '0.00',
                        source: source
                    })
                });

                if (res.ok) {
                    closeAddClientModal();
                    await fetchFullClients();
                    if (typeof fetchReactivationClients === 'function') {
                        fetchReactivationClients();
                    }
                } else {
                    const err = await res.json().catch(() => ({}));
                    alert(err.detail || err.message || 'Ошибка при сохранении клиента');
                }
            } catch (err) {
                console.error('Ошибка добавления клиента:', err);
                alert('Сетевая ошибка при добавлении клиента');
            } finally {
                if (btn) btn.disabled = false;
            }
        }

        // ====================================================================
        // 360 CLIENT DOSSIER LOGIC
        // ====================================================================
        let current360ClientCardData = null;

        async function openClientCard360Modal(clientId) {
            try {
                const res = await fetch(`/api/clients/${clientId}/card`);
                if (!res.ok) throw new Error('Ошибка загрузки карточки клиента');
                current360ClientCardData = await res.json();
                const client = current360ClientCardData.client || {};
                const stats = current360ClientCardData.stats || {};
                const bookings = current360ClientCardData.bookings || [];
                const cosmetics = current360ClientCardData.cosmetics || [];

                // Header Info
                document.getElementById('c360_name').textContent = client.name || 'Без имени';
                document.getElementById('c360_phone').textContent = client.phone || '—';
                document.getElementById('c360_birth').textContent = client.birth_date || '—';
                document.getElementById('c360_balance').textContent = `${client.balance || '0.00'} ₽`;
                document.getElementById('c360_ltv').textContent = `${Number(stats.total_ltv || 0).toLocaleString('ru-RU')} ₽`;
                document.getElementById('c360_visits_count').textContent = bookings.length;
                document.getElementById('c360_cosmetics_count').textContent = cosmetics.length;

                // Tab 1 Form Fields
                document.getElementById('c360_id').value = client.id;
                document.getElementById('c360_input_name').value = client.name || '';
                document.getElementById('c360_input_phone').value = client.phone || '';
                document.getElementById('c360_input_skin_profile').value = client.skin_profile || '';
                document.getElementById('c360_input_home_care').value = client.home_care || '';
                document.getElementById('c360_input_birth_date').value = client.birth_date || '';
                document.getElementById('c360_input_balance').value = client.balance || '0.00';
                document.getElementById('c360_input_notes').value = client.notes || '';

                // Tab 2 Bookings Table
                const vTbody = document.getElementById('c360_visits_tbody');
                if (vTbody) {
                    if (bookings.length === 0) {
                        vTbody.innerHTML = '<tr><td colspan="4" style="text-align: center; color: var(--text-muted); padding: 1.5rem;">Записей пока нет</td></tr>';
                    } else {
                        vTbody.innerHTML = bookings.map(b => {
                            const s = String(b.status || '').toLowerCase().trim();
                            let statusColor = 'var(--accent-yellow)';
                            let statusText = 'Ожидает';
                            if (s === 'completed' || s === 'проведено' || s === 'выполнен') {
                                statusColor = 'var(--accent-green)';
                                statusText = 'Проведен';
                            } else if (s === 'confirmed' || s === 'подтвержден') {
                                statusColor = '#60a5fa';
                                statusText = 'Подтвержден';
                            } else if (s === 'no_show' || s === 'неявка') {
                                statusColor = '#fb7185';
                                statusText = 'Неявка';
                            } else if (s === 'cancelled' || s === 'отменен' || s === 'отменено') {
                                statusColor = 'var(--accent-red)';
                                statusText = 'Отменен';
                            }
                            return `
                                <tr>
                                    <td><strong>${escapeHtml(b.booking_date || '')}</strong> <span style="color: var(--text-muted);">${escapeHtml(b.booking_time || '')}</span></td>
                                    <td>${escapeHtml(b.service_name || 'Услуга')}</td>
                                    <td><strong style="color: var(--accent-green);">${Number(b.amount || 0).toLocaleString('ru-RU')} ₽</strong></td>
                                    <td><span style="color: ${statusColor}; font-weight: 600;">● ${statusText}</span></td>
                                </tr>
                            `;
                        }).join('');
                    }
                }

                // Tab 3 Cosmetics List
                const cList = document.getElementById('c360_cosmetics_list');
                if (cList) {
                    if (cosmetics.length === 0) {
                        cList.innerHTML = '<div style="text-align: center; color: var(--text-muted); padding: 2rem;">Назначенных или купленных препаратов пока нет</div>';
                    } else {
                        cList.innerHTML = cosmetics.map(p => {
                            const percent = Math.min(100, Math.max(0, p.percent_used || 0));
                            const daysLeft = p.days_left !== undefined ? p.days_left : 0;
                            const lifecycle = p.lifecycle_days || 45;
                            const barColor = percent >= 90 ? 'var(--accent-red)' : percent >= 70 ? 'var(--accent-yellow)' : 'var(--accent-green)';
                            return `
                                <div style="background: rgba(0,0,0,0.25); border: 1px solid var(--border-color); border-radius: 12px; padding: 1rem; margin-bottom: 0.75rem;">
                                    <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.4rem;">
                                        <h4 style="margin: 0; font-size: 0.95rem; color: #ffffff;">${escapeHtml(p.product_name || 'Препарат')}</h4>
                                        <strong style="color: var(--accent-green);">${Number(p.price || 0).toLocaleString('ru-RU')} ₽</strong>
                                    </div>
                                    <div style="display: flex; justify-content: space-between; font-size: 0.8rem; color: var(--text-muted); margin-bottom: 0.35rem;">
                                        <span>Куплен: ${escapeHtml(p.purchase_date || '—')}</span>
                                        <span style="color: ${barColor}; font-weight: 600;">${daysLeft > 0 ? `Осталось ${daysLeft} из ${lifecycle} дн.` : 'Закончился'}</span>
                                    </div>
                                    <div class="progress-bar-container">
                                        <div class="progress-bar-fill" style="width: ${percent}%; background: ${barColor};"></div>
                                    </div>
                                </div>
                            `;
                        }).join('');
                    }
                }

                switchClientCardTab('profile');
                document.getElementById('clientCard360Modal').classList.add('active');
            } catch (err) {
                console.error(err);
                alert('Не удалось открыть карточку клиента: ' + err.message);
            }
        }

        function closeClientCard360Modal() {
            document.getElementById('clientCard360Modal').classList.remove('active');
        }

        function switchClientCardTab(tabName, btn) {
            document.querySelectorAll('.card-360-tab-btn').forEach(b => b.classList.remove('active'));
            document.querySelectorAll('.card-360-tab-content').forEach(c => c.classList.remove('active'));

            const targetTab = document.getElementById(`c360_tab_${tabName}`);
            if (targetTab) targetTab.classList.add('active');

            if (btn) {
                btn.classList.add('active');
            } else {
                const defaultBtn = document.querySelector(`.card-360-tab-btn[onclick*="${tabName}"]`);
                if (defaultBtn) defaultBtn.classList.add('active');
            }
        }

        async function handleSaveClient360Profile(e) {
            e.preventDefault();
            const cId = document.getElementById('c360_id').value;
            if (!cId) return;

            const payload = {
                name: document.getElementById('c360_input_name').value.trim(),
                phone: document.getElementById('c360_input_phone').value.trim(),
                skin_profile: document.getElementById('c360_input_skin_profile').value.trim(),
                home_care: document.getElementById('c360_input_home_care').value.trim(),
                birth_date: document.getElementById('c360_input_birth_date').value.trim(),
                balance: document.getElementById('c360_input_balance').value.trim(),
                notes: document.getElementById('c360_input_notes').value.trim()
            };

            try {
                const res = await fetch(`/api/clients/${cId}/card`, {
                    method: 'PUT',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payload)
                });
                if (!res.ok) throw new Error('Ошибка сохранения анкеты клиента');
                showToast('✅ Анкета и профиль кожи клиента сохранены!');
                await fetchFullClients();
                await openClientCard360Modal(cId);
            } catch (err) {
                console.error(err);
                alert('Ошибка при сохранении анкеты: ' + err.message);
            }
        }

        function openBookModalForClient() {
            if (!current360ClientCardData || !current360ClientCardData.client) return;
            const client = current360ClientCardData.client;
            closeClientCard360Modal();
            openBookingModal({
                name: client.name || '',
                phone: client.phone || ''
            });
        }

        function openSellCosmeticModalForCurrentClient() {
            if (!current360ClientCardData || !current360ClientCardData.client) return;
            const client = current360ClientCardData.client;
            openSellCosmeticModal('', '', 'cream', 45);
            document.getElementById('sc_client_id').value = client.id;
            document.getElementById('sc_client_name').value = client.name || '';
            document.getElementById('sc_client_phone').value = client.phone || '';
        }

        async function syncClientsFromKnowledgeBase() {
            if (!confirm('Синхронизировать анкеты, профили кожи и назначения из оцифрованной базы знаний?')) return;
            try {
                const res = await fetch('/api/clients/sync-kb', { method: 'POST' });
                if (!res.ok) throw new Error('Ошибка синхронизации');
                const data = await res.json();
                showToast(`📥 Успешно синхронизировано ${data.synced_count || 0} карточек клиентов!`);
                await fetchFullClients();
            } catch (err) {
                console.error(err);
                alert('Не удалось синхронизировать карточки: ' + err.message);
            }
        }

