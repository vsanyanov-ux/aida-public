/**
 * CRM Module: bookings.js
 * Extracted during architectural refactoring
 */

        // ====================================================================
        // BOOKING SOURCE UTILS (AI ASSISTANT VS MANUAL)
        // ====================================================================
        function isAiBooking(source) {
            if (!source) return true;
            const s = String(source).toLowerCase().trim();
            if (s === 'manual' || s === 'admin' || s === 'ручная' || s === 'ручной' || s === 'direct') return false;
            return s.includes('ai') || s.includes('assistant') || s.includes('bot') || s.includes('кира') || s.includes('kira');
        }

        function getBookingSourceBadge(source) {
            const isAi = isAiBooking(source);
            if (isAi) {
                return '<span class="badge-source badge-source-ai" title="Записано ассистентом"><i class="fas fa-robot"></i></span>';
            } else {
                return '<span class="badge-source badge-source-manual" title="Записано вручную"><i class="fas fa-user-edit"></i></span>';
            }
        }

        function getBookingSourceLabel(source) {
            const isAi = isAiBooking(source);
            if (isAi) {
                return '<span style="color: #c084fc; font-weight: 600; display: inline-flex; align-items: center; gap: 0.35rem;"><i class="fas fa-robot"></i> Ассистент</span>';
            } else {
                return '<span style="color: #94a3b8; font-weight: 500; display: inline-flex; align-items: center; gap: 0.35rem;"><i class="fas fa-user-edit"></i> Вручную</span>';
            }
        }
        window.isAiBooking = isAiBooking;
        window.getBookingSourceBadge = getBookingSourceBadge;
        window.getBookingSourceLabel = getBookingSourceLabel;

        // ====================================================================
        // BOOKINGS & CALENDAR LOGIC
        // ====================================================================
        async function fetchBookings() {
            try {
                const res = await fetch('/api/bookings');
                if (!res.ok) throw new Error('Ошибка сети');
                allBookings = await res.json();
                updateBookingsStats();
                filterBookings();
                renderCalendar();
            } catch (err) {
                console.error(err);
                document.getElementById('bookingsGrid').innerHTML = '<div class="empty-state">Ошибка загрузки записей</div>';
            }
        }

        function updateBookingsStats() {
            const todayStr = new Date().toISOString().split('T')[0];
            const todayCount = allBookings.filter(b => b.booking_date === todayStr && b.status !== 'cancelled').length;
            const pendingCount = allBookings.filter(b => b.status === 'new').length;

            document.getElementById('stat-today').textContent = todayCount;
            document.getElementById('stat-pending').textContent = pendingCount;
            document.getElementById('stat-total-bookings').textContent = allBookings.length;
            if (allFullClients && Array.isArray(allFullClients) && document.getElementById('stat-clients')) {
                document.getElementById('stat-clients').textContent = allFullClients.length;
            }
        }

        // View Mode Switcher (List vs Calendar)
        function switchBookingsView(viewMode) {
            activeBookingsViewMode = viewMode;
            const btnList = document.getElementById('viewToggleList');
            const btnCal = document.getElementById('viewToggleCalendar');
            const listSubTabs = document.getElementById('bookingsSubTabs');
            const calFilterTabs = document.getElementById('calendarFilterTabs');
            const gridContainer = document.getElementById('bookingsGrid');
            const calContainer = document.getElementById('bookingsCalendarContainer');

            if (viewMode === 'calendar') {
                if (btnList) btnList.classList.remove('active');
                if (btnCal) btnCal.classList.add('active');
                if (listSubTabs) listSubTabs.style.display = 'none';
                if (calFilterTabs) calFilterTabs.style.display = 'flex';
                if (gridContainer) gridContainer.style.display = 'none';
                if (calContainer) calContainer.style.display = 'flex';
                renderCalendar();
            } else {
                if (btnCal) btnCal.classList.remove('active');
                if (btnList) btnList.classList.add('active');
                if (calFilterTabs) calFilterTabs.style.display = 'none';
                if (listSubTabs) listSubTabs.style.display = 'flex';
                if (calContainer) calContainer.style.display = 'none';
                if (gridContainer) gridContainer.style.display = 'grid';
                filterBookings();
            }
        }

        function handleBookingSearch() {
            filterBookings();
            if (activeBookingsViewMode === 'calendar') {
                renderCalendar();
            }
        }

        function switchBookingSubTab(status, clickedElement = null) {
            activeBookingTab = status;
            document.querySelectorAll('#bookingsSubTabs .sub-tab').forEach(t => t.classList.remove('active'));
            if (clickedElement) {
                clickedElement.classList.add('active');
            } else if (window.event && window.event.target) {
                const btn = window.event.target.closest('.sub-tab');
                if (btn) btn.classList.add('active');
            }
            filterBookings();
        }

        function switchCalendarFilter(status, clickedElement = null) {
            currentCalFilter = status;
            document.querySelectorAll('#calendarFilterTabs .sub-tab').forEach(t => t.classList.remove('active'));
            if (clickedElement) {
                clickedElement.classList.add('active');
            } else if (window.event && window.event.target) {
                const btn = window.event.target.closest('.sub-tab');
                if (btn) btn.classList.add('active');
            }
            renderCalendar();
        }

        function switchCalendarMode(mode) {
            currentCalView = mode;
            ['month', 'week', 'day'].forEach(m => {
                const b = document.getElementById(`calMode${m.charAt(0).toUpperCase() + m.slice(1)}`);
                if (b) b.classList.toggle('active', m === mode);
            });
            renderCalendar();
        }

        function navigateCalendar(delta) {
            if (currentCalView === 'month') {
                currentCalDate = new Date(currentCalDate.getFullYear(), currentCalDate.getMonth() + delta, 1);
            } else if (currentCalView === 'week') {
                currentCalDate = new Date(currentCalDate.getTime() + delta * 7 * 86400000);
            } else if (currentCalView === 'day') {
                currentCalDate = new Date(currentCalDate.getTime() + delta * 86400000);
            }
            renderCalendar();
        }

        function goToTodayCalendar() {
            currentCalDate = new Date();
            renderCalendar();
        }

        function formatDateISO(d) {
            const year = d.getFullYear();
            const month = String(d.getMonth() + 1).padStart(2, '0');
            const day = String(d.getDate()).padStart(2, '0');
            return `${year}-${month}-${day}`;
        }

        // ====================================================================
        // BOOKINGS GRID & LIST LOGIC
        // ====================================================================
        function filterBookings() {
            const query = document.getElementById('bookingSearchInput').value.toLowerCase().trim();
            let filtered = allBookings;

            if (activeBookingTab === 'all') {
                filtered = filtered.filter(b => b.status === 'new' || b.status === 'confirmed');
            } else if (activeBookingTab === 'completed') {
                filtered = filtered.filter(b => b.status === 'completed' || b.status === 'cancelled' || b.status === 'отменен' || b.status === 'отменено' || b.status === 'no_show' || b.status === 'неявка');
            } else if (activeBookingTab === 'no_show') {
                filtered = filtered.filter(b => b.status === 'no_show' || b.status === 'неявка');
            } else {
                filtered = filtered.filter(b => b.status === activeBookingTab);
            }

            if (query) {
                filtered = filtered.filter(b =>
                    (b.client_name && b.client_name.toLowerCase().includes(query)) ||
                    (b.client_phone && b.client_phone.includes(query)) ||
                    (b.service_name && b.service_name.toLowerCase().includes(query))
                );
            }

            renderBookingsGrid(filtered);
        }

        function renderBookingsGrid(list) {
            const grid = document.getElementById('bookingsGrid');
            if (!grid) return;
            grid.innerHTML = '';

            if (list.length === 0) {
                grid.className = 'bookings-empty';
                grid.innerHTML = `
                    <div style="text-align: center; color: var(--text-secondary);">
                        <i class="fas fa-calendar-times" style="font-size: 3rem; margin-bottom: 1rem; opacity: 0.5;"></i>
                        <p style="font-size: 1.1rem; font-weight: 500;">Записей не найдено</p>
                        <p style="font-size: 0.85rem; margin-top: 0.25rem;">Попробуйте изменить параметры поиска или фильтр</p>
                    </div>
                `;
                return;
            }

            if (activeBookingTab === 'completed') {
                grid.className = 'bookings-history-table-container';

                const wrapper = document.createElement('div');
                wrapper.className = 'history-table-wrapper';

                const table = document.createElement('table');
                table.className = 'history-table';
                table.innerHTML = `
                    <thead>
                        <tr>
                            <th>Дата и время</th>
                            <th>Клиент</th>
                            <th>Тип и наименование</th>
                            <th>Источник</th>
                            <th>Статус</th>
                            <th style="text-align: right;">Действия</th>
                        </tr>
                    </thead>
                    <tbody></tbody>
                `;
                const tbody = table.querySelector('tbody');

                list.forEach(b => {
                    let dateFormatted = b.booking_date || '—';
                    if (b.booking_date) {
                        const parts = b.booking_date.split('-');
                        if (parts.length === 3) dateFormatted = `${parseInt(parts[2])} ${RU_MONTHS[parseInt(parts[1])-1]}`;
                    }

                    const isCancelled = b.status === 'cancelled' || b.status === 'отменен' || b.status === 'отменено';
                    const isNoShow = b.status === 'no_show' || b.status === 'неявка';
                    let statusBadge = '';
                    if (b.status === 'completed') {
                        statusBadge = '<span class="status-badge status-completed"><i class="fas fa-check-circle"></i> Проведено</span>';
                    } else if (isNoShow) {
                        statusBadge = '<span class="status-badge status-noshow"><i class="fas fa-user-slash"></i> Неявка</span>';
                    } else if (isCancelled) {
                        statusBadge = '<span class="status-badge status-cancelled"><i class="fas fa-times-circle"></i> Отменено</span>';
                    } else {
                        statusBadge = `<span class="status-badge">${escapeHtml(b.status)}</span>`;
                    }

                    const itemInfo = getItemTypeInfo(b.service_name);
                    const sourceBadge = getBookingSourceBadge(b.source);
                    const tr = document.createElement('tr');
                    tr.innerHTML = `
                        <td>
                            <div class="history-datetime">
                                <span class="history-date"><i class="fas fa-calendar-alt" style="color: var(--accent-purple-light);"></i> ${dateFormatted}</span>
                                <span class="history-time"><i class="fas fa-clock"></i> ${escapeHtml(b.booking_time || '—')}</span>
                            </div>
                        </td>
                        <td>
                            <div class="history-client">
                                <span class="history-client-name">${escapeHtml(b.client_name)}</span>
                                <a href="tel:${b.client_phone}" class="history-client-phone"><i class="fas fa-phone"></i> ${escapeHtml(b.client_phone)}</a>
                            </div>
                        </td>
                        <td>
                            <div class="history-service-info">
                                <span class="history-service-title"><small style="color: var(--text-secondary); margin-right: 4px;">${itemInfo.label}</small>${escapeHtml(itemInfo.cleanName || b.service_name)}</span>
                                ${b.notes ? `<span class="history-service-notes"><i class="fas fa-sticky-note" style="color: var(--accent-yellow); margin-right: 3px;"></i>${escapeHtml(b.notes)}</span>` : ''}
                            </div>
                        </td>
                        <td>
                            ${sourceBadge}
                        </td>
                        <td>
                            ${statusBadge}
                        </td>
                        <td>
                            <div class="history-actions">
                                <button class="btn-action reschedule" style="padding: 0.4rem 0.8rem; font-size: 0.82rem;" onclick="rescheduleBooking(${b.id})" title="Перезаписать клиента на другое время">
                                    <i class="fas fa-calendar-plus"></i> Перезаписать
                                </button>
                                <button class="btn-action confirm" style="padding: 0.4rem 0.8rem; font-size: 0.82rem;" onclick="updateBookingStatus(${b.id}, 'confirmed')" title="Восстановить запись в подтвержденные">
                                    <i class="fas fa-undo"></i> Восстановить
                                </button>
                                <button class="btn-action cancel" style="padding: 0.4rem 0.7rem; font-size: 0.82rem;" onclick="deleteBookingPermanently(${b.id})" title="Удалить запись навсегда">
                                    <i class="fas fa-trash-alt"></i>
                                </button>
                            </div>
                        </td>
                    `;
                    tbody.appendChild(tr);
                });

                wrapper.appendChild(table);
                grid.appendChild(wrapper);
            } else {
                grid.className = 'bookings-grid';

                list.forEach(b => {
                    const card = document.createElement('div');
                    card.className = 'booking-card';

                    const isCancelled = b.status === 'cancelled' || b.status === 'отменен' || b.status === 'отменено';
                    const isNoShow = b.status === 'no_show' || b.status === 'неявка';

                    let statusBadge = '';
                    if (b.status === 'new') statusBadge = '<span class="status-badge status-new">Ожидает</span>';
                    else if (b.status === 'confirmed') statusBadge = '<span class="status-badge status-confirmed">Подтверждена</span>';
                    else if (b.status === 'completed') statusBadge = '<span class="status-badge status-completed">Проведено</span>';
                    else if (isNoShow) statusBadge = '<span class="status-badge status-noshow"><i class="fas fa-user-slash"></i> Неявка</span>';
                    else statusBadge = '<span class="status-badge status-cancelled">Отменено</span>';

                    const sourceBadge = getBookingSourceBadge(b.source);
                    const sourceLabel = getBookingSourceLabel(b.source);

                    let dateFormatted = b.booking_date;
                    if (b.booking_date) {
                        const parts = b.booking_date.split('-');
                        if (parts.length === 3) dateFormatted = `${parseInt(parts[2])} ${RU_MONTHS[parseInt(parts[1])-1]}`;
                    }

                    const showConfirm = b.status !== 'confirmed' && b.status !== 'completed' && !isCancelled && !isNoShow;
                    const showComplete = b.status !== 'completed' && !isCancelled && !isNoShow;
                    const showCancel = b.status !== 'completed' && !isCancelled && !isNoShow;
                    const showNoShow = (b.status === 'confirmed' || b.status === 'new') && !isCancelled && !isNoShow;
                    const showReschedule = isNoShow;

                    let actionsHtml = '';
                    if (showConfirm || showComplete || showCancel || showNoShow || showReschedule) {
                        actionsHtml = `
                        <div class="card-actions">
                            ${showConfirm ? `<button class="btn-action confirm" onclick="event.stopPropagation(); updateBookingStatus(${b.id}, 'confirmed')" title="Подтвердить" aria-label="Подтвердить"><i class="fas fa-check"></i></button>` : ''}
                            ${showComplete ? `<button class="btn-action complete" onclick="event.stopPropagation(); updateBookingStatus(${b.id}, 'completed')" title="Проведено" aria-label="Проведено"><i class="fas fa-check-double"></i></button>` : ''}
                            ${showNoShow ? `<button class="btn-action noshow" onclick="event.stopPropagation(); markBookingNoShow(${b.id})" title="Не пришел" aria-label="Не пришел"><i class="fas fa-user-slash"></i></button>` : ''}
                            ${showReschedule ? `<button class="btn-action reschedule" onclick="event.stopPropagation(); rescheduleBooking(${b.id})" title="Перезаписать" aria-label="Перезаписать"><i class="fas fa-calendar-plus"></i></button>` : ''}
                            ${showCancel ? `<button class="btn-action cancel" onclick="event.stopPropagation(); openConfirmModal(${b.id})" title="Отменить" aria-label="Отменить"><i class="fas fa-times"></i></button>` : ''}
                        </div>`;
                    }

                    const itemInfo = getItemTypeInfo(b.service_name);

                    card.innerHTML = `
                        <div class="card-header">
                            <div>
                                <div class="client-name">${escapeHtml(b.client_name)}</div>
                                <a href="tel:${b.client_phone}" class="client-phone"><i class="fas fa-phone"></i> ${escapeHtml(b.client_phone)}</a>
                            </div>
                            <div style="display: flex; flex-direction: column; align-items: flex-end; gap: 0.35rem;">
                                ${statusBadge}
                                ${sourceBadge}
                            </div>
                        </div>
                        <div class="card-body" onclick="showBookingDetailsModal(${b.id})" style="cursor: pointer;">
                            <div class="detail-item">
                                <span class="detail-label">${itemInfo.label}</span>
                                <span class="detail-value">${escapeHtml(itemInfo.cleanName || b.service_name)}</span>
                            </div>
                            <div class="detail-item">
                                <span class="detail-label">Дата и время:</span>
                                <span class="detail-value">${dateFormatted} в ${escapeHtml(b.booking_time)}</span>
                            </div>
                            ${b.notes ? `<div class="detail-item"><span class="detail-label">Заметка:</span><span class="detail-value">${escapeHtml(b.notes)}</span></div>` : ''}
                        </div>
                        ${actionsHtml}
                    `;
                    grid.appendChild(card);
                });
            }
        }

        async function deleteBookingPermanently(id) {
            if (!confirm('Вы действительно хотите удалить эту запись из истории?')) return;
            try {
                const res = await fetch(`/api/bookings/${id}`, { method: 'DELETE' });
                if (res.ok) {
                    fetchBookings();
                } else {
                    alert('Ошибка при удалении записи');
                }
            } catch (e) {
                console.error(e);
            }
        }

        async function updateBookingStatus(id, newStatus) {
            try {
                const res = await fetch(`/api/bookings/${id}/status`, {
                    method: 'PATCH',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({status: newStatus})
                });
                if (res.ok) {
                    fetchBookings();
                }
            } catch (e) { console.error(e); }
        }

        function openBookingModal(prefilled = {}) {
            document.getElementById('m_name').value = prefilled.name || '';
            document.getElementById('m_phone').value = prefilled.phone || '';
            document.getElementById('m_service').value = prefilled.service || '';
            document.getElementById('m_notes').value = prefilled.notes || '';
            if (document.getElementById('m_source')) {
                document.getElementById('m_source').value = prefilled.source || 'manual';
            }
            if (document.getElementById('m_amount')) {
                document.getElementById('m_amount').value = prefilled.amount || '';
            }
            if (prefilled.date && document.getElementById('m_date')) {
                document.getElementById('m_date').value = prefilled.date;
                if (document.getElementById('m_date')._flatpickr) {
                    document.getElementById('m_date')._flatpickr.setDate(prefilled.date);
                }
            }
            if (prefilled.time && document.getElementById('m_time')) {
                document.getElementById('m_time').value = prefilled.time;
            }
            document.getElementById('bookingModal').classList.add('active');
        }

        function closeBookingModal() {
            document.getElementById('bookingModal').classList.remove('active');
        }

        async function markBookingNoShow(id) {
            const b = allBookings.find(x => x.id === id);
            const clientName = b ? b.client_name : 'клиента';
            if (!confirm(`Отметить неявку для «${clientName}»? Запись сохранится в истории со статусом «Неявка».`)) return;
            await updateBookingStatus(id, 'no_show');
        }

        function rescheduleBooking(id) {
            const b = allBookings.find(x => x.id === id);
            if (!b) return;
            openBookingModal({
                name: b.client_name || '',
                phone: b.client_phone || '',
                service: b.service_name || '',
                amount: b.amount || '',
                source: b.source || 'manual',
                notes: `Перенос визита #${b.id} (неявка ${b.booking_date || ''})`
            });
        }

        function openBookingForDate(dateStr, timeStr = '10:00') {
            openBookingModal({
                date: dateStr,
                time: timeStr
            });
        }

        async function saveBooking(e) {
            e.preventDefault();
            const sourceVal = document.getElementById('m_source')?.value || 'manual';
            const data = {
                client_name: document.getElementById('m_name').value,
                client_phone: document.getElementById('m_phone').value,
                service_name: document.getElementById('m_service').value,
                booking_date: document.getElementById('m_date').value,
                booking_time: document.getElementById('m_time').value,
                notes: document.getElementById('m_notes').value,
                amount: parseFloat(document.getElementById('m_amount')?.value || 0),
                source: sourceVal,
                status: 'new'
            };

            try {
                const res = await fetch('/api/bookings', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify(data)
                });
                if (res.ok) {
                    closeBookingModal();
                    fetchBookings();
                    fetchFullClients();
                    if (document.getElementById('nav-analytics')?.classList.contains('active')) {
                        loadRoiAnalytics();
                    }
                }
            } catch (err) { console.error(err); }
        }

        function openConfirmModal(id) {
            bookingToDeleteId = id;
            document.getElementById('confirmModal').classList.add('active');
        }

        function closeConfirmModal() {
            document.getElementById('confirmModal').classList.remove('active');
        }

        async function confirmDeleteBooking() {
            if (!bookingToDeleteId) return;
            try {
                await updateBookingStatus(bookingToDeleteId, 'cancelled');
                closeConfirmModal();
            } catch (e) { console.error(e); }
        }

        // ====================================================================
        // BOOKING DETAILS & EDIT MODALS
        // ====================================================================
        function showBookingDetailsModal(id, event) {
            if (event) event.stopPropagation();
            selectedDetailsBookingId = id;

            const b = allBookings.find(x => x.id === id);
            if (!b) return;

            document.getElementById('bd_id').textContent = b.id;
            document.getElementById('bd_client_name').textContent = b.client_name || '—';
            document.getElementById('bd_client_phone').textContent = b.client_phone || '—';

            const itemInfo = getItemTypeInfo(b.service_name);
            document.getElementById('bd_service_name').textContent = itemInfo.cleanName || b.service_name || '—';

            let dateFormatted = b.booking_date || '—';
            if (b.booking_date) {
                const parts = b.booking_date.split('-');
                if (parts.length === 3) dateFormatted = `${parseInt(parts[2])} ${RU_MONTHS[parseInt(parts[1])-1]} ${parts[0]}`;
            }
            document.getElementById('bd_datetime').textContent = `${dateFormatted} в ${b.booking_time || '—'}`;

            document.getElementById('bd_amount').textContent = b.amount ? `${Number(b.amount).toLocaleString('ru-RU')} ₽` : 'Не указана (0 ₽)';

            const isNoShow = b.status === 'no_show' || b.status === 'неявка';
            let statusBadge = '';
            if (b.status === 'new') statusBadge = '<span class="status-badge status-new">Ожидает</span>';
            else if (b.status === 'confirmed') statusBadge = '<span class="status-badge status-confirmed">Подтверждена</span>';
            else if (b.status === 'completed') statusBadge = '<span class="status-badge status-completed">Проведено</span>';
            else if (isNoShow) statusBadge = '<span class="status-badge status-noshow"><i class="fas fa-user-slash"></i> Неявка</span>';
            else statusBadge = '<span class="status-badge status-cancelled">Отменено</span>';
            document.getElementById('bd_status_badge').innerHTML = statusBadge;

            const sourceLabel = getBookingSourceLabel(b.source);
            const bdSourceBadgeEl = document.getElementById('bd_source_badge');
            if (bdSourceBadgeEl) bdSourceBadgeEl.innerHTML = sourceLabel;

            const notesRow = document.getElementById('bd_notes_row');
            if (notesRow) {
                if (b.notes) {
                    notesRow.style.display = 'flex';
                    document.getElementById('bd_notes').textContent = b.notes;
                } else {
                    notesRow.style.display = 'none';
                }
            }

            // Quick contact links
            const cleanPhone = (b.client_phone || '').replace(/\D/g, '');
            const waLink = document.getElementById('bd_wa_link');
            if (waLink) waLink.href = cleanPhone ? `https://wa.me/${cleanPhone}` : '#';

            const telLink = document.getElementById('bd_tel_link');
            if (telLink) telLink.href = cleanPhone ? `tel:+${cleanPhone}` : '#';

            // Button states
            const isCancelled = b.status === 'cancelled' || b.status === 'отменен' || b.status === 'отменено';
            const btnConfirm = document.getElementById('bd_btn_confirm');
            const btnComplete = document.getElementById('bd_btn_complete');
            const btnCancel = document.getElementById('bd_btn_cancel');
            const btnNoShow = document.getElementById('bd_btn_noshow');
            const btnReschedule = document.getElementById('bd_btn_reschedule');

            if (btnConfirm) btnConfirm.style.display = (b.status !== 'confirmed' && b.status !== 'completed' && !isCancelled && !isNoShow) ? 'inline-flex' : 'none';
            if (btnComplete) btnComplete.style.display = (b.status !== 'completed' && !isCancelled && !isNoShow) ? 'inline-flex' : 'none';
            if (btnCancel) btnCancel.style.display = (!isCancelled && !isNoShow) ? 'inline-flex' : 'none';
            if (btnNoShow) btnNoShow.style.display = (b.status === 'confirmed' || b.status === 'new') ? 'inline-flex' : 'none';
            if (btnReschedule) btnReschedule.style.display = (isNoShow || isCancelled) ? 'inline-flex' : 'none';

            document.getElementById('bookingDetailsModal').classList.add('active');
        }

        function closeBookingDetailsModal() {
            document.getElementById('bookingDetailsModal').classList.remove('active');
        }

        async function handleDetailsConfirm() {
            if (!selectedDetailsBookingId) return;
            await updateBookingStatus(selectedDetailsBookingId, 'confirmed');
            closeBookingDetailsModal();
        }

        async function handleDetailsNoShow() {
            if (!selectedDetailsBookingId) return;
            const id = selectedDetailsBookingId;
            closeBookingDetailsModal();
            await markBookingNoShow(id);
        }

        function handleDetailsReschedule() {
            if (!selectedDetailsBookingId) return;
            const id = selectedDetailsBookingId;
            closeBookingDetailsModal();
            rescheduleBooking(id);
        }

        async function handleDetailsComplete() {
            if (!selectedDetailsBookingId) return;
            const b = allBookings.find(x => x.id === selectedDetailsBookingId);
            let enteredAmount = b ? b.amount : 0;
            const promptVal = prompt('Укажите итоговую сумму чека (₽):', enteredAmount || 0);
            if (promptVal !== null) {
                const finalAmount = parseFloat(promptVal) || 0;
                try {
                    await fetch(`/api/bookings/${selectedDetailsBookingId}/status`, {
                        method: 'PATCH',
                        headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({status: 'completed', amount: finalAmount})
                    });
                    fetchBookings();
                } catch (e) { console.error(e); }
            } else {
                await updateBookingStatus(selectedDetailsBookingId, 'completed');
            }
            closeBookingDetailsModal();
        }

        async function handleDetailsCancel() {
            if (!selectedDetailsBookingId) return;
            const id = selectedDetailsBookingId;
            closeBookingDetailsModal();
            openConfirmModal(id);
        }

        function handleDetailsEdit() {
            if (!selectedDetailsBookingId) return;
            const b = allBookings.find(x => x.id === selectedDetailsBookingId);
            if (!b) return;
            closeBookingDetailsModal();
            openEditBookingModal(b);
        }

        function openEditBookingModal(b) {
            document.getElementById('eb_id').value = b.id;
            document.getElementById('eb_name').value = b.client_name || '';
            document.getElementById('eb_phone').value = b.client_phone || '';
            document.getElementById('eb_service').value = b.service_name || '';
            document.getElementById('eb_date').value = b.booking_date || '';
            if (document.getElementById('eb_date')._flatpickr) {
                document.getElementById('eb_date')._flatpickr.setDate(b.booking_date || '');
            }
            document.getElementById('eb_time').value = b.booking_time || '';
            document.getElementById('eb_status').value = b.status || 'new';
            if (document.getElementById('eb_source')) {
                const isAi = isAiBooking(b.source);
                document.getElementById('eb_source').value = isAi ? 'ai_assistant' : 'manual';
            }
            document.getElementById('eb_amount').value = b.amount || '';
            document.getElementById('eb_notes').value = b.notes || '';

            document.getElementById('editBookingModal').classList.add('active');
        }

        function closeEditBookingModal() {
            document.getElementById('editBookingModal').classList.remove('active');
        }

        async function saveBookingEdit(e) {
            e.preventDefault();
            const id = document.getElementById('eb_id').value;
            const data = {
                client_name: document.getElementById('eb_name').value,
                client_phone: document.getElementById('eb_phone').value,
                service_name: document.getElementById('eb_service').value,
                booking_date: document.getElementById('eb_date').value,
                booking_time: document.getElementById('eb_time').value,
                status: document.getElementById('eb_status').value,
                amount: parseFloat(document.getElementById('eb_amount').value || 0),
                notes: document.getElementById('eb_notes').value,
                source: document.getElementById('eb_source')?.value || 'manual'
            };

            try {
                const res = await fetch(`/api/bookings/${id}`, {
                    method: 'PUT',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify(data)
                });
                if (res.ok) {
                    closeEditBookingModal();
                    fetchBookings();
                    fetchFullClients();
                } else {
                    alert('Ошибка при сохранении изменений записи');
                }
            } catch (err) {
                console.error(err);
                alert('Ошибка соединения с сервером');
            }
        }

        window.markBookingNoShow = markBookingNoShow;
        window.rescheduleBooking = rescheduleBooking;
        window.handleDetailsNoShow = handleDetailsNoShow;
        window.handleDetailsReschedule = handleDetailsReschedule;


