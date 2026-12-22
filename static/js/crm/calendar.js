/**
 * CRM Module: calendar.js
 * Extracted during architectural refactoring
 */

        // ====================================================================
        // CALENDAR RENDERING ENGINE
        // ====================================================================
        function renderCalendar() {
            const container = document.getElementById('calViewArea');
            if (!container) return;

            if (currentCalView === 'month') {
                renderMonthCalendar(container);
            } else if (currentCalView === 'week') {
                renderWeekCalendar(container);
            } else if (currentCalView === 'day') {
                renderDayCalendar(container);
            }
        }

        function getFilteredCalendarBookings() {
            const query = (document.getElementById('bookingSearchInput')?.value || '').toLowerCase().trim();
            let filtered = allBookings;

            if (currentCalFilter !== 'all') {
                if (currentCalFilter === 'completed') {
                    filtered = filtered.filter(b => b.status === 'completed' || b.status === 'cancelled' || b.status === 'отменен' || b.status === 'отменено' || b.status === 'no_show' || b.status === 'неявка');
                } else if (currentCalFilter === 'no_show') {
                    filtered = filtered.filter(b => b.status === 'no_show' || b.status === 'неявка');
                } else {
                    filtered = filtered.filter(b => b.status === currentCalFilter);
                }
            }

            if (query) {
                filtered = filtered.filter(b =>
                    (b.client_name && b.client_name.toLowerCase().includes(query)) ||
                    (b.client_phone && b.client_phone.includes(query)) ||
                    (b.service_name && b.service_name.toLowerCase().includes(query))
                );
            }

            return filtered;
        }

        function updateCalendarStatsSummary(bookingsInPeriod) {
            const total = bookingsInPeriod.length;
            const confirmed = bookingsInPeriod.filter(b => b.status === 'confirmed').length;
            const pending = bookingsInPeriod.filter(b => b.status === 'new').length;
            const rev = bookingsInPeriod.reduce((sum, b) => sum + (parseFloat(b.amount) || 0), 0);

            const elTotal = document.getElementById('calPeriodTotal');
            const elConf = document.getElementById('calPeriodConfirmed');
            const elPend = document.getElementById('calPeriodPending');
            const elRev = document.getElementById('calPeriodRevenue');

            if (elTotal) elTotal.textContent = total;
            if (elConf) elConf.textContent = confirmed;
            if (elPend) elPend.textContent = pending;
            if (elRev) elRev.textContent = `${Math.round(rev).toLocaleString('ru-RU')} ₽`;
        }

        // --- MONTH VIEW ---
        function renderMonthCalendar(container) {
            const year = currentCalDate.getFullYear();
            const month = currentCalDate.getMonth();
            const todayStr = formatDateISO(new Date());

            const titleEl = document.getElementById('calCurrentPeriodTitle');
            if (titleEl) titleEl.textContent = `${RU_MONTHS_NAMES[month]} ${year}`;

            const filteredBookings = getFilteredCalendarBookings();

            // First day of month (0 = Sun, 1 = Mon ... -> convert Mon = 0 .. Sun = 6)
            const firstDayOfMonth = new Date(year, month, 1);
            let startDayOfWeek = firstDayOfMonth.getDay() - 1;
            if (startDayOfWeek === -1) startDayOfWeek = 6;

            const daysInMonth = new Date(year, month + 1, 0).getDate();
            const daysInPrevMonth = new Date(year, month, 0).getDate();

            let html = `
                <div class="cal-month-header">
                    <div class="cal-month-th">Пн</div>
                    <div class="cal-month-th">Вт</div>
                    <div class="cal-month-th">Ср</div>
                    <div class="cal-month-th">Чт</div>
                    <div class="cal-month-th">Пт</div>
                    <div class="cal-month-th weekend">Сб</div>
                    <div class="cal-month-th weekend">Вс</div>
                </div>
                <div class="cal-month-days-grid">
            `;

            let visibleBookings = [];

            // Prev month filler days
            for (let i = startDayOfWeek - 1; i >= 0; i--) {
                const dNum = daysInPrevMonth - i;
                const prevDate = new Date(year, month - 1, dNum);
                const prevDateStr = formatDateISO(prevDate);
                const cellBookings = filteredBookings.filter(b => b.booking_date === prevDateStr);
                visibleBookings.push(...cellBookings);

                html += `
                    <div class="cal-day-cell other-month" onclick="openBookingForDate('${prevDateStr}')">
                        <div class="cal-day-header">
                            <span class="cal-day-num">${dNum}</span>
                        </div>
                        <div class="cal-day-events">
                            ${renderDayEventChips(cellBookings)}
                        </div>
                    </div>
                `;
            }

            // Current month days
            for (let d = 1; d <= daysInMonth; d++) {
                const dateObj = new Date(year, month, d);
                const dateStr = formatDateISO(dateObj);
                const isToday = dateStr === todayStr;
                const dayOfWeek = (startDayOfWeek + d - 1) % 7;
                const isWeekend = dayOfWeek === 5 || dayOfWeek === 6;

                const cellBookings = filteredBookings.filter(b => b.booking_date === dateStr);
                visibleBookings.push(...cellBookings);

                html += `
                    <div class="cal-day-cell ${isToday ? 'today' : ''} ${isWeekend ? 'weekend' : ''}">
                        <div class="cal-day-header">
                            <span class="cal-day-num">${d}</span>
                            <button class="cal-day-add-btn" onclick="openBookingForDate('${dateStr}'); event.stopPropagation();" title="Добавить запись на ${d} ${RU_MONTHS[month]}">
                                <i class="fas fa-plus"></i>
                            </button>
                        </div>
                        <div class="cal-day-events" onclick="openBookingForDate('${dateStr}')">
                            ${renderDayEventChips(cellBookings)}
                        </div>
                    </div>
                `;
            }

            // Next month filler days (fill up to 35 or 42 cells)
            const totalCellsSoFar = startDayOfWeek + daysInMonth;
            const nextMonthCells = totalCellsSoFar <= 35 ? (35 - totalCellsSoFar) : (42 - totalCellsSoFar);
            for (let d = 1; d <= nextMonthCells; d++) {
                const nextDate = new Date(year, month + 1, d);
                const nextDateStr = formatDateISO(nextDate);
                const cellBookings = filteredBookings.filter(b => b.booking_date === nextDateStr);
                visibleBookings.push(...cellBookings);

                html += `
                    <div class="cal-day-cell other-month" onclick="openBookingForDate('${nextDateStr}')">
                        <div class="cal-day-header">
                            <span class="cal-day-num">${d}</span>
                        </div>
                        <div class="cal-day-events">
                            ${renderDayEventChips(cellBookings)}
                        </div>
                    </div>
                `;
            }

            html += `</div>`;
            container.innerHTML = html;

            updateCalendarStatsSummary(visibleBookings);
        }

        function renderDayEventChips(cellBookings) {
            if (!cellBookings || cellBookings.length === 0) return '';
            const sorted = [...cellBookings].sort((a, b) => (a.booking_time || '').localeCompare(b.booking_time || ''));

            return sorted.map(b => {
                const statusCls = `status-${b.status || 'new'}`;
                const itemInfo = getItemTypeInfo(b.service_name);
                let clientDisplayName = (b.client_name || 'Клиент').trim();
                if (clientDisplayName.length > 20) {
                    clientDisplayName = clientDisplayName.split(/[\/\n\r:,]/)[0].trim().slice(0, 18);
                } else {
                    clientDisplayName = typeof window.extractFirstName === 'function' ? window.extractFirstName(clientDisplayName) : clientDisplayName.split(' ')[0];
                }
                let cleanServiceName = (itemInfo.cleanName || b.service_name || '').trim();
                if (cleanServiceName.length > 25) {
                    cleanServiceName = cleanServiceName.split(/[\/\n\r:,]/)[0].trim().slice(0, 22);
                }
                const timeStr = escapeHtml(b.booking_time ? b.booking_time.slice(0, 5) : '—');
                const fullClientName = escapeHtml(b.client_name || 'Клиент');
                const fullServiceName = escapeHtml(itemInfo.cleanName || b.service_name || '');

                const isAi = typeof window.isAiBooking === 'function' ? window.isAiBooking(b.source) : (!b.source || b.source === 'ai_assistant');
                const sourceIcon = isAi 
                    ? '<i class="fas fa-robot" style="color: #c084fc; font-size: 0.72rem; margin-right: 2px;" title="Записано ассистентом"></i>' 
                    : '<i class="fas fa-user-edit" style="color: #94a3b8; font-size: 0.72rem; margin-right: 2px;" title="Записано вручную"></i>';
                const sourceText = isAi ? '[Ассистент]' : '[Ручная]';

                return `
                    <div class="cal-event-chip ${statusCls}" onclick="showBookingDetailsModal(${b.id}, event)" title="${timeStr} ${sourceText} — ${fullClientName} (${fullServiceName})">
                        <b>${timeStr}</b> ${sourceIcon}${escapeHtml(clientDisplayName)}: ${escapeHtml(cleanServiceName)}
                    </div>
                `;
            }).join('');
        }

        // --- WEEK VIEW ---
        function renderWeekCalendar(container) {
            const todayStr = formatDateISO(new Date());
            const filteredBookings = getFilteredCalendarBookings();

            // Find Monday of the current week
            const curr = new Date(currentCalDate);
            const day = curr.getDay();
            const diff = curr.getDate() - (day === 0 ? 6 : day - 1);
            const monday = new Date(curr.setDate(diff));

            const weekDays = [];
            for (let i = 0; i < 7; i++) {
                const d = new Date(monday);
                d.setDate(monday.getDate() + i);
                weekDays.push(d);
            }

            const startMonth = RU_MONTHS[weekDays[0].getMonth()];
            const endMonth = RU_MONTHS[weekDays[6].getMonth()];
            const titleEl = document.getElementById('calCurrentPeriodTitle');
            if (titleEl) {
                if (weekDays[0].getMonth() === weekDays[6].getMonth()) {
                    titleEl.textContent = `${weekDays[0].getDate()} – ${weekDays[6].getDate()} ${startMonth} ${weekDays[6].getFullYear()}`;
                } else {
                    titleEl.textContent = `${weekDays[0].getDate()} ${startMonth} – ${weekDays[6].getDate()} ${endMonth} ${weekDays[6].getFullYear()}`;
                }
            }

            const hours = [];
            for (let h = 8; h <= 21; h++) {
                hours.push(String(h).padStart(2, '0') + ':00');
            }

            let html = `
                <div class="cal-week-wrapper">
                    <div class="cal-week-grid">
                        <div class="cal-time-col-header"></div>
            `;

            // Weekday Headers
            weekDays.forEach((d, idx) => {
                const dStr = formatDateISO(d);
                const isToday = dStr === todayStr;
                html += `
                    <div class="cal-week-header-cell ${isToday ? 'today' : ''}">
                        <div style="font-weight: 600; color: ${idx >= 5 ? '#f472b6' : 'var(--text-main)'};">${RU_WEEKDAYS_SHORT[idx]}</div>
                        <div style="font-size: 0.8rem; color: var(--text-muted);">${d.getDate()} ${RU_MONTHS[d.getMonth()].slice(0, 3)}</div>
                    </div>
                `;
            });

            const visibleBookings = [];

            // Hours & Slots
            hours.forEach(hourStr => {
                const hourNum = parseInt(hourStr.split(':')[0]);
                html += `<div class="cal-time-label">${hourStr}</div>`;

                weekDays.forEach(d => {
                    const dateStr = formatDateISO(d);
                    const isToday = dateStr === todayStr;

                    const slotBookings = filteredBookings.filter(b => {
                        if (b.booking_date !== dateStr) return false;
                        if (!b.booking_time) return false;
                        const bHour = parseInt(b.booking_time.split(':')[0]);
                        return bHour === hourNum;
                    });
                    visibleBookings.push(...slotBookings);

                    html += `
                        <div class="cal-week-slot ${isToday ? 'today' : ''}" onclick="openBookingForDate('${dateStr}', '${hourStr}')">
                            ${slotBookings.map(b => {
                                const statusCls = `status-${b.status || 'new'}`;
                                const itemInfo = getItemTypeInfo(b.service_name);
                                let clientDisplayName = (b.client_name || 'Клиент').trim();
                                if (clientDisplayName.length > 18) {
                                    clientDisplayName = clientDisplayName.split(/[\/\n\r:,]/)[0].trim().slice(0, 16);
                                }
                                let cleanServiceName = (itemInfo.cleanName || b.service_name || '').trim();
                                if (cleanServiceName.length > 22) {
                                    cleanServiceName = cleanServiceName.split(/[\/\n\r:,]/)[0].trim().slice(0, 20);
                                }
                                const timeStr = escapeHtml(b.booking_time || '—');
                                const fullClientName = escapeHtml(b.client_name || 'Клиент');
                                const fullServiceName = escapeHtml(itemInfo.cleanName || b.service_name || '');

                                const isAi = typeof window.isAiBooking === 'function' ? window.isAiBooking(b.source) : (!b.source || b.source === 'ai_assistant');
                                const sourceIcon = isAi 
                                    ? '<i class="fas fa-robot" style="color: #c084fc; font-size: 0.68rem; margin-left: 2px;" title="Записано ассистентом"></i>' 
                                    : '<i class="fas fa-user-edit" style="color: #94a3b8; font-size: 0.68rem; margin-left: 2px;" title="Записано вручную"></i>';
                                const sourceText = isAi ? '[Ассистент]' : '[Ручная]';

                                return `
                                    <div class="cal-week-event-card ${statusCls}" onclick="showBookingDetailsModal(${b.id}, event)" title="${timeStr} ${sourceText} — ${fullClientName} (${fullServiceName})">
                                        <div class="cal-week-card-title" style="font-weight: 700; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">
                                            <i class="fas fa-clock" style="font-size: 0.7rem; opacity: 0.85;"></i> ${timeStr} ${sourceIcon} ${escapeHtml(clientDisplayName)}
                                        </div>
                                        <div style="font-size: 0.72rem; opacity: 0.85; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">
                                            ${escapeHtml(cleanServiceName)}
                                        </div>
                                    </div>
                                `;
                            }).join('')}
                        </div>
                    `;
                });
            });

            html += `
                    </div>
                </div>
            `;
            container.innerHTML = html;

            updateCalendarStatsSummary(visibleBookings);
        }

        // --- DAY VIEW ---
        function renderDayCalendar(container) {
            const todayStr = formatDateISO(new Date());
            const dateStr = formatDateISO(currentCalDate);
            const isToday = dateStr === todayStr;

            const dayOfWeekIdx = currentCalDate.getDay() === 0 ? 6 : currentCalDate.getDay() - 1;
            const titleEl = document.getElementById('calCurrentPeriodTitle');
            if (titleEl) {
                titleEl.textContent = `${RU_WEEKDAYS[dayOfWeekIdx]}, ${currentCalDate.getDate()} ${RU_MONTHS[currentCalDate.getMonth()]} ${currentCalDate.getFullYear()}`;
            }

            const filteredBookings = getFilteredCalendarBookings();
            const dayBookings = filteredBookings.filter(b => b.booking_date === dateStr);

            const hours = [];
            for (let h = 8; h <= 21; h++) {
                hours.push(String(h).padStart(2, '0') + ':00');
            }

            let html = `
                <div class="cal-day-timeline">
            `;

            hours.forEach(hourStr => {
                const hourNum = parseInt(hourStr.split(':')[0]);
                const slotBookings = dayBookings.filter(b => {
                    if (!b.booking_time) return false;
                    const bHour = parseInt(b.booking_time.split(':')[0]);
                    return bHour === hourNum;
                });

                html += `
                    <div class="cal-day-hour-row">
                        <div class="cal-day-hour-time">${hourStr}</div>
                        <div class="cal-day-hour-content">
                `;

                if (slotBookings.length > 0) {
                    slotBookings.forEach(b => {
                        const itemInfo = getItemTypeInfo(b.service_name);
                        const isNoShow = b.status === 'no_show' || b.status === 'неявка';
                        let statusBadge = '';
                        if (b.status === 'new') statusBadge = '<span class="status-badge status-new">Ожидает</span>';
                        else if (b.status === 'confirmed') statusBadge = '<span class="status-badge status-confirmed">Подтверждена</span>';
                        else if (b.status === 'completed') statusBadge = '<span class="status-badge status-completed">Проведено</span>';
                        else if (isNoShow) statusBadge = '<span class="status-badge status-noshow"><i class="fas fa-user-slash"></i> Неявка</span>';
                        else statusBadge = '<span class="status-badge status-cancelled">Отменено</span>';

                        html += `
                            <div class="cal-day-booking-card" onclick="showBookingDetailsModal(${b.id}, event)" style="cursor: pointer;">
                                <div style="display: flex; gap: 1rem; align-items: center; flex: 1; min-width: 240px;">
                                    <div style="font-size: 1.1rem; font-weight: 700; color: var(--accent-purple-light); white-space: nowrap;">
                                        <i class="fas fa-clock"></i> ${escapeHtml(b.booking_time)}
                                    </div>
                                    <div>
                                        <div style="font-weight: 600; font-size: 1rem; color: white;">${escapeHtml(b.client_name)}</div>
                                        <div style="font-size: 0.85rem; color: var(--text-muted); margin-top: 2px;">
                                            <span style="color: var(--accent-pink);">${itemInfo.label}</span> ${escapeHtml(itemInfo.cleanName || b.service_name)}
                                            ${b.amount ? ` · <b style="color: var(--accent-green);">${Number(b.amount).toLocaleString('ru-RU')} ₽</b>` : ''}
                                        </div>
                                        ${b.notes ? `<div style="font-size: 0.8rem; color: var(--accent-yellow); margin-top: 3px;"><i class="fas fa-comment-alt"></i> ${escapeHtml(b.notes)}</div>` : ''}
                                    </div>
                                </div>

                                <div style="display: flex; gap: 0.5rem; align-items: center; flex-wrap: wrap;">
                                    ${typeof window.getBookingSourceBadge === 'function' ? window.getBookingSourceBadge(b.source) : ''}
                                    ${statusBadge}
                                    <button class="btn-action" style="padding: 0.35rem 0.65rem; font-size: 0.8rem;" onclick="showBookingDetailsModal(${b.id}, event); event.stopPropagation();">
                                        <i class="fas fa-eye"></i> Детали
                                    </button>
                                </div>
                            </div>
                        `;
                    });
                } else {
                    html += `
                        <div class="cal-day-free-slot" onclick="openBookingForDate('${dateStr}', '${hourStr}')">
                            <i class="fas fa-plus-circle"></i> Свободное время — Нажмите, чтобы записать клиента
                        </div>
                    `;
                }

                html += `
                        </div>
                    </div>
                `;
            });

            html += `</div>`;
            container.innerHTML = html;

            updateCalendarStatsSummary(dayBookings);
        }

