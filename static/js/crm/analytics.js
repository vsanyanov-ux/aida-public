/**
 * CRM Module: analytics.js
 * Extracted during architectural refactoring
 */

        // ====================================================================
        // ROI & UNIT ECONOMICS ANALYTICS LOGIC
        // ====================================================================
        let currentRoiData = null;
        let roiAllDeals = [];
        const ROI_MARGIN_STORAGE_KEY = 'aida_roi_margin_percent';

        function getRoiMarginPercent() {
            const inp = document.getElementById('roiMarginInput');
            let val = inp ? parseFloat(inp.value) : NaN;
            if (Number.isNaN(val)) {
                const saved = parseFloat(localStorage.getItem(ROI_MARGIN_STORAGE_KEY) || '100');
                val = Number.isNaN(saved) ? 100 : saved;
            }
            return Math.min(100, Math.max(0, val));
        }

        function initRoiMargin() {
            const inp = document.getElementById('roiMarginInput');
            if (!inp) return;
            const saved = localStorage.getItem(ROI_MARGIN_STORAGE_KEY);
            if (saved !== null && !Number.isNaN(parseFloat(saved))) {
                inp.value = Math.min(100, Math.max(0, parseFloat(saved)));
            }
        }

        function onRoiMarginChange() {
            const margin = getRoiMarginPercent();
            localStorage.setItem(ROI_MARGIN_STORAGE_KEY, String(margin));
            recalcRoiMetricsLive();
        }

        function initRoiDate() {
            const picker = document.getElementById('roiMonthPicker');
            if (picker && !picker.value) {
                const now = new Date();
                const year = now.getFullYear();
                const month = String(now.getMonth() + 1).padStart(2, '0');
                picker.value = `${year}-${month}`;
            }
        }

        function toggleRoiSettings() {
            const el = document.getElementById('roiExpensesSettings');
            if (el) {
                el.style.display = el.style.display === 'none' ? 'block' : 'none';
            }
        }

        async function loadRoiAnalytics() {
            initRoiDate();
            initRoiMargin();
            const monthVal = document.getElementById('roiMonthPicker')?.value || '';
            const tokensCost = parseFloat(document.getElementById('costTokensInput')?.value || 500);
            const serverCost = parseFloat(document.getElementById('costServerInput')?.value || 500);
            const messengerCost = parseFloat(document.getElementById('costMessengerInput')?.value || 2500);
            const marginPercent = getRoiMarginPercent();

            const tbody = document.getElementById('roiDealsTbody');
            if (tbody) {
                tbody.innerHTML = '<tr><td colspan="8" style="text-align: center; color: var(--text-muted); padding: 2rem;"><i class="fas fa-spinner fa-spin"></i> Загрузка аналитики...</td></tr>';
            }

            try {
                const params = new URLSearchParams({
                    token_cost: tokensCost,
                    server_cost: serverCost,
                    messenger_cost: messengerCost,
                    margin_percent: marginPercent
                });
                if (monthVal) params.append('month', monthVal);

                const res = await fetch(`/api/analytics/roi?${params.toString()}`);
                if (!res.ok) throw new Error('Ошибка загрузки ROI');
                const data = await res.json();
                currentRoiData = data;
                roiAllDeals = data.attributed_bookings || [];
                renderRoiDashboard(data);
            } catch (err) {
                console.error(err);
                if (tbody) {
                    tbody.innerHTML = '<tr><td colspan="8" style="text-align: center; color: var(--accent-pink); padding: 2rem;">Ошибка при загрузке аналитики</td></tr>';
                }
                const gServ = document.getElementById('cjmGridServices');
                const gCosm = document.getElementById('cjmGridCosmetics');
                if (gServ) gServ.innerHTML = '<div style="grid-column: 1 / -1; color: var(--accent-pink); padding: 1rem;">Не удалось загрузить данные пути клиента</div>';
                if (gCosm) gCosm.innerHTML = '<div style="grid-column: 1 / -1; color: var(--accent-pink); padding: 1rem;">Не удалось загрузить данные пути клиента</div>';
                const alertText = document.getElementById('cjmBottleneckText');
                if (alertText) alertText.textContent = 'Ошибка загрузки данных';
            }
        }

        function renderRoiDashboard(data) {
            if (!data || !data.financials) return;

            const f = data.financials;
            const funnel = data.funnel;

            // KPI Cards
            const revElem = document.getElementById('stat-roi-revenue');
            if (revElem) revElem.textContent = `${f.gross_revenue.toLocaleString('ru-RU')} ₽`;

            const expElem = document.getElementById('stat-roi-expenses');
            if (expElem) expElem.textContent = `${f.expenses.total_expenses.toLocaleString('ru-RU')} ₽`;

            const profElem = document.getElementById('stat-roi-profit');
            if (profElem) {
                const prefix = f.net_profit > 0 ? '+' : '';
                profElem.textContent = `${prefix}${f.net_profit.toLocaleString('ru-RU')} ₽`;
                profElem.style.color = f.net_profit >= 0 ? '#10b981' : '#ef4444';
            }

            const marginNoteElem = document.getElementById('stat-roi-margin-note');
            if (marginNoteElem) {
                const mPct = f.margin_percent !== undefined ? f.margin_percent : getRoiMarginPercent();
                const mProfit = f.gross_margin_profit !== undefined ? f.gross_margin_profit : (f.gross_revenue * mPct / 100);
                marginNoteElem.textContent = mPct < 100
                    ? `Маржа ${mPct}%: ${Math.round(mProfit).toLocaleString('ru-RU')} ₽`
                    : '';
            }

            const roiElem = document.getElementById('stat-roi-percent');
            if (roiElem) {
                const prefix = f.roi_percent > 0 ? '+' : '';
                roiElem.textContent = `${prefix}${f.roi_percent}%`;
                roiElem.style.color = f.roi_percent >= 0 ? 'var(--accent-purple)' : '#ef4444';
            }

            const clientsElem = document.getElementById('stat-roi-clients');
            if (clientsElem) clientsElem.textContent = funnel.completed_clients;

            const aovElem = document.getElementById('stat-roi-aov');
            if (aovElem) aovElem.textContent = `${f.average_order_value.toLocaleString('ru-RU')} ₽`;

            const hoursElem = document.getElementById('stat-roi-hours');
            if (hoursElem) hoursElem.textContent = `~${f.saved_labor_hours} ч`;

            // Funnel (if legacy cards present)
            const fDialogs = document.getElementById('funnel-dialogs');
            if (fDialogs) fDialogs.textContent = funnel.total_dialogs;
            const fContacts = document.getElementById('funnel-contacts');
            if (fContacts) fContacts.textContent = funnel.total_new_clients;
            const fBookings = document.getElementById('funnel-bookings');
            if (fBookings) fBookings.textContent = funnel.total_bookings;
            const fPaid = document.getElementById('funnel-paid');
            if (fPaid) fPaid.textContent = funnel.completed_clients;

            const convSummary = document.getElementById('roiFunnelSummary');
            if (convSummary) {
                convSummary.textContent = `Конверсия в оплату: ${funnel.conversion_booking_to_paid}% (из диалога в бронь: ${funnel.conversion_dialog_to_booking}%)`;
            }

            // CJM Customer Journey & Funnels Rendering
            if (data.journey) {
                const j = data.journey;
                renderCjmStepperGrid('cjmGridServices', j.services_funnel || []);
                renderCjmStepperGrid('cjmGridCosmetics', j.cosmetics_funnel || []);

                // Revenue split
                const rSplit = j.revenue_split || { services: f.gross_revenue, cosmetics: 0 };
                const revServElem = document.getElementById('cjmRevServices');
                const revCosmElem = document.getElementById('cjmRevCosmetics');
                if (revServElem) revServElem.textContent = `${(rSplit.services || 0).toLocaleString('ru-RU')} ₽`;
                if (revCosmElem) revCosmElem.textContent = `${(rSplit.cosmetics || 0).toLocaleString('ru-RU')} ₽`;

                // Top Drop-off Diagnostic Alert
                const topD = j.top_dropoff;
                const alertTitle = document.getElementById('cjmBottleneckTitle');
                const alertText = document.getElementById('cjmBottleneckText');
                if (topD && topD.count > 0) {
                    if (alertTitle) alertTitle.innerHTML = `⚠️ Узкое место: Ветка «${topD.branch}» → ${topD.step}`;
                    if (alertText) alertText.innerHTML = `На этом этапе потеряно <b>${topD.count} клиентов</b> (отвал <b>${topD.rate}%</b>). Рекомендация: оптимизировать скрипт/предложение на данном шаге.`;
                } else {
                    if (alertTitle) alertTitle.innerHTML = `✨ Воронка Customer Journey работает стабильно`;
                    if (alertText) alertText.innerHTML = `Критических отвалов на промежуточных этапах за выбранный период не зафиксировано.`;
                }
            }

            renderRoiTable(roiAllDeals);
        }

        function switchCjmTrack(track) {
            const btnServ = document.getElementById('tab-cjm-services');
            const btnCosm = document.getElementById('tab-cjm-cosmetics');
            const gridServ = document.getElementById('cjmGridServices');
            const gridCosm = document.getElementById('cjmGridCosmetics');

            if (track === 'services') {
                if (btnServ) btnServ.classList.add('active');
                if (btnCosm) btnCosm.classList.remove('active');
                if (gridServ) gridServ.style.display = 'grid';
                if (gridCosm) gridCosm.style.display = 'none';
            } else {
                if (btnServ) btnServ.classList.remove('active');
                if (btnCosm) btnCosm.classList.add('active');
                if (gridServ) gridServ.style.display = 'none';
                if (gridCosm) gridCosm.style.display = 'grid';
            }
        }

        function renderCjmStepperGrid(gridId, steps) {
            const container = document.getElementById(gridId);
            if (!container) return;

            if (!steps || steps.length === 0) {
                container.innerHTML = '<div style="grid-column: 1 / -1; color: var(--text-muted); padding: 1rem;">Нет данных по этапам за выбранный период</div>';
                return;
            }

            const icons = {
                'GREETING': 'fa-comments',
                'NEEDS_DISCOVERY': 'fa-search',
                'SERVICE_SELECTION': 'fa-spa',
                'SLOT_SELECTION': 'fa-calendar-check',
                'CONTACT_COLLECTION': 'fa-id-card',
                'BOOKING_CONFIRMED': 'fa-check-circle',
                'PRODUCT_CONSULTATION': 'fa-heartbeat',
                'PRODUCT_OFFER': 'fa-pump-soap',
                'DELIVERY_AND_CONTACTS': 'fa-truck',
                'ORDER_CONFIRMED': 'fa-shopping-bag'
            };

            container.innerHTML = steps.map((s, idx) => {
                const isLast = idx === steps.length - 1;
                const isFirst = idx === 0;
                const icon = icons[s.id] || 'fa-arrow-right';
                const dropRate = s.drop_off_rate || 0;
                const convRate = isFirst ? 100 : (s.conversion_from_prev || 0);
                const dropBadge = (!isFirst && dropRate > 0) 
                    ? `<div style="font-size: 0.7rem; color: #f87171; margin-top: 0.25rem;"><i class="fas fa-arrow-down"></i> -${dropRate}% отвал (${s.drop_off_count})</div>`
                    : `<div style="font-size: 0.7rem; color: #34d399; margin-top: 0.25rem;"><i class="fas fa-check"></i> ${convRate}% конв.</div>`;

                const bgStyle = isLast 
                    ? 'background: rgba(16, 185, 129, 0.12); border: 1px solid rgba(16, 185, 129, 0.3);'
                    : 'background: rgba(0,0,0,0.25); border: 1px solid var(--border-color);';

                return `
                    <div style="${bgStyle} padding: 0.85rem 0.6rem; border-radius: 12px; position: relative;">
                        <div style="font-size: 0.72rem; color: var(--text-muted); text-transform: uppercase; margin-bottom: 0.3rem;">
                            <i class="fas ${icon}" style="margin-right: 4px; color: ${isLast ? 'var(--accent-green)' : '#74b9ff'};"></i> ${s.name}
                        </div>
                        <div style="font-size: 1.35rem; font-weight: 700; color: ${isLast ? 'var(--accent-green)' : 'var(--text-main)'};">
                            ${s.count}
                        </div>
                        ${dropBadge}
                    </div>
                `;
            }).join('');
        }

        function recalcRoiMetricsLive() {
            if (!currentRoiData) return;
            const tokensCost = parseFloat(document.getElementById('costTokensInput')?.value || 0);
            const serverCost = parseFloat(document.getElementById('costServerInput')?.value || 0);
            const messengerCost = parseFloat(document.getElementById('costMessengerInput')?.value || 0);
            const totalExp = tokensCost + serverCost + messengerCost;
            const marginPercent = getRoiMarginPercent();

            let grossRev = 0;
            let completedCount = 0;
            (roiAllDeals || []).forEach(d => {
                const st = String(d.status || '').toLowerCase();
                if (['completed', 'confirmed', 'оплачено', 'завершен'].includes(st)) {
                    grossRev += parseFloat(d.amount || 0);
                    completedCount++;
                }
            });

            const grossMarginProfit = Math.round(grossRev * (marginPercent / 100) * 100) / 100;
            const netProfit = Math.round((grossMarginProfit - totalExp) * 100) / 100;
            const roiPercent = totalExp > 0 ? ((netProfit / totalExp) * 100).toFixed(1) : 0;
            const aov = completedCount > 0 ? (grossRev / completedCount).toFixed(0) : 0;

            if (currentRoiData.financials) {
                currentRoiData.financials.gross_revenue = grossRev;
                currentRoiData.financials.margin_percent = marginPercent;
                currentRoiData.financials.gross_margin_profit = grossMarginProfit;
                currentRoiData.financials.net_profit = netProfit;
                currentRoiData.financials.roi_percent = parseFloat(roiPercent);
                currentRoiData.financials.average_order_value = Number(aov);
                currentRoiData.financials.expenses = {
                    token_cost: tokensCost,
                    server_cost: serverCost,
                    messenger_cost: messengerCost,
                    total_expenses: totalExp
                };
            }

            document.getElementById('stat-roi-revenue').textContent = `${grossRev.toLocaleString('ru-RU')} ₽`;
            document.getElementById('stat-roi-expenses').textContent = `${totalExp.toLocaleString('ru-RU')} ₽`;
            
            const profElem = document.getElementById('stat-roi-profit');
            profElem.textContent = `${netProfit > 0 ? '+' : ''}${netProfit.toLocaleString('ru-RU')} ₽`;
            profElem.style.color = netProfit >= 0 ? '#10b981' : '#ef4444';

            const marginNoteElem = document.getElementById('stat-roi-margin-note');
            if (marginNoteElem) {
                marginNoteElem.textContent = marginPercent < 100
                    ? `Маржа ${marginPercent}%: ${Math.round(grossMarginProfit).toLocaleString('ru-RU')} ₽`
                    : '';
            }

            const roiElem = document.getElementById('stat-roi-percent');
            roiElem.textContent = `${roiPercent > 0 ? '+' : ''}${roiPercent}%`;
            roiElem.style.color = roiPercent >= 0 ? 'var(--accent-purple)' : '#ef4444';

            document.getElementById('stat-roi-aov').textContent = `${Number(aov).toLocaleString('ru-RU')} ₽`;
        }

        function renderRoiTable(deals) {
            const tbody = document.getElementById('roiDealsTbody');
            if (!tbody) return;

            if (!deals || deals.length === 0) {
                tbody.innerHTML = '<tr><td colspan="8" style="text-align: center; color: var(--text-muted); padding: 2rem;">Нет записей или оплат за выбранный месяц</td></tr>';
                return;
            }

            tbody.innerHTML = '';
            deals.forEach((d, idx) => {
                const tr = document.createElement('tr');
                const isPaid = ['completed', 'confirmed', 'оплачено', 'завершен'].includes(String(d.status || '').toLowerCase());
                const badgeColor = isPaid ? 'rgba(16, 185, 129, 0.15); color: #10b981' : 'rgba(245, 158, 11, 0.15); color: #f59e0b';
                const statusLabel = isPaid ? 'Оплачено / Подтверждено' : (d.status === 'new' ? 'Ожидает' : escapeHtml(d.status));
                const sourceBadge = d.source === 'reactivation' 
                    ? '<span class="badge-chip" style="background: rgba(139, 92, 246, 0.15); color: var(--accent-purple);"><i class="fas fa-magic"></i> Реактивация</span>'
                    : '<span class="badge-chip" style="background: rgba(6, 182, 212, 0.15); color: #06b6d4;"><i class="fas fa-robot"></i> ИИ Бот</span>';

                tr.innerHTML = `
                    <td style="color: var(--text-muted); font-size: 0.8rem;">${idx + 1}</td>
                    <td style="font-weight: 600;">${escapeHtml(d.client_name || 'Без имени')}</td>
                    <td style="font-family: monospace; color: var(--text-muted);">${escapeHtml(d.client_phone || '—')}</td>
                    <td>${escapeHtml(d.service_name || 'Консультация')}</td>
                    <td style="color: var(--text-muted);">${escapeHtml(d.booking_date || '—')} ${escapeHtml(d.booking_time || '')}</td>
                    <td><span class="badge-chip" style="background: ${badgeColor}; border: 1px solid currentColor;">${statusLabel}</span></td>
                    <td>${sourceBadge}</td>
                    <td style="text-align: right;">
                        <div style="display: inline-flex; align-items: center; gap: 0.35rem; justify-content: flex-end;">
                            <input type="number" 
                                   value="${parseFloat(d.amount || 0)}" 
                                   min="0" 
                                   step="100" 
                                   style="width: 95px; padding: 0.35rem 0.5rem; background: rgba(0,0,0,0.3); border: 1px solid var(--border-color); border-radius: 6px; color: var(--text-main); font-weight: 600; text-align: right;"
                                   onchange="updateBookingAmountInline(${d.id}, this.value)"
                                   title="Нажмите Enter или кликните вне поля для сохранения">
                            <span style="color: var(--text-muted); font-size: 0.85rem;">₽</span>
                        </div>
                    </td>
                `;
                tbody.appendChild(tr);
            });
        }

        function filterRoiTable() {
            const query = (document.getElementById('roiClientsSearchInput')?.value || '').toLowerCase().trim();
            if (!query) {
                renderRoiTable(roiAllDeals);
                return;
            }
            const filtered = (roiAllDeals || []).filter(d => {
                const name = (d.client_name || '').toLowerCase();
                const phone = (d.client_phone || '').toLowerCase();
                const service = (d.service_name || '').toLowerCase();
                return name.includes(query) || phone.includes(query) || service.includes(query);
            });
            renderRoiTable(filtered);
        }

        async function updateBookingAmountInline(bookingId, newAmount) {
            try {
                const amt = parseFloat(newAmount || 0);
                const res = await fetch(`/api/bookings/${bookingId}/amount`, {
                    method: 'PATCH',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({ amount: amt })
                });
                if (res.ok) {
                    const item = (roiAllDeals || []).find(d => d.id === bookingId);
                    if (item) item.amount = amt;
                    recalcRoiMetricsLive();
                } else {
                    alert('Не удалось обновить сумму чека');
                }
            } catch (e) {
                console.error(e);
            }
        }

        async function copyRoiSummaryReport() {
            if (!currentRoiData || !currentRoiData.financials) {
                alert('Сначала откройте вкладку Экономика и ROI для загрузки данных');
                return;
            }

            const month = currentRoiData.month || document.getElementById('roiMonthPicker')?.value || 'Текущий месяц';
            const f = currentRoiData.financials;
            const funnel = currentRoiData.funnel;

            let clientsList = '';
            let count = 1;
            (roiAllDeals || []).forEach(d => {
                const isPaid = ['completed', 'confirmed', 'оплачено', 'завершен'].includes(String(d.status || '').toLowerCase());
                if (isPaid) {
                    clientsList += `  ├── ${count}. ${d.client_name || 'Клиент'} (${d.service_name || 'Услуга'}) — ${parseFloat(d.amount || 0).toLocaleString('ru-RU')} ₽\n`;
                    count++;
                }
            });
            if (!clientsList) clientsList = '  (пока нет завершенных оплат)\n';

            const marginPct = f.margin_percent !== undefined ? f.margin_percent : getRoiMarginPercent();
            const marginProfit = f.gross_margin_profit !== undefined ? f.gross_margin_profit : Math.round(f.gross_revenue * marginPct / 100);
            const marginLine = marginPct < 100
                ? `\n📊 Маржинальность: ${marginPct}% (валовая прибыль: ${marginProfit.toLocaleString('ru-RU')} ₽)`
                : '';

            const reportText = 
`📈 Отчёт по эффективности ИИ-Администратора за ${month}

• Обработано входящих диалогов: ${funnel.total_dialogs}
• Записано клиентов через ИИ: ${funnel.total_bookings}
• Дошли и оплатили: ${funnel.completed_clients} клиентов
${clientsList}
💵 Итоговая выручка (Gross Revenue): ${f.gross_revenue.toLocaleString('ru-RU')} ₽${marginLine}
⚙️ Затраты на сервис: ${f.expenses.total_expenses.toLocaleString('ru-RU')} ₽
  ├── Токены LLM: ${f.expenses.token_cost} ₽
  ├── Сервер / VPS: ${f.expenses.server_cost} ₽
  └── Мессенджеры (WABA/TG): ${f.expenses.messenger_cost} ₽
────────────────────────────────────────
💎 ЧИСТАЯ ПРИБЫЛЬ (Net Profit): ${f.net_profit > 0 ? '+' : ''}${f.net_profit.toLocaleString('ru-RU')} ₽
🚀 Окупаемость (ROI): ${f.roi_percent > 0 ? '+' : ''}${f.roi_percent}%
📊 Средний чек (AOV): ${f.average_order_value.toLocaleString('ru-RU')} ₽
⏱ Сэкономлено времени администратора: ~${f.saved_labor_hours} ч`;

            try {
                await navigator.clipboard.writeText(reportText);
                alert('✅ Отчёт скопирован в буфер обмена!\n\nТеперь вы можете вставить его в Telegram, WhatsApp или отправить клиенту.');
            } catch (err) {
                console.error(err);
                prompt('Скопируйте текст отчёта вручную:', reportText);
            }
        }

