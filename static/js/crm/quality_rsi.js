/**
 * CRM Module: quality_rsi.js
 * Recursive Self-Improvement iterations, diff viewer and AI Models playground
 */

        // ====================================================================
        // RSI PROMPT ITERATIONS & 1-CLICK ROLLBACK LOGIC
        // ====================================================================
        async function loadRsiHistory() {
            const biz = document.getElementById('qFilterBusiness')?.value || 'gladkaya';
            const tbody = document.getElementById('qualityRsiTbody');
            if (tbody) {
                tbody.innerHTML = `<tr><td colspan="6" style="text-align: center; color: var(--text-muted); padding: 2.5rem;"><i class="fas fa-spinner fa-spin" style="margin-right: 8px;"></i> Загрузка истории версий RSI...</td></tr>`;
            }
            try {
                const res = await fetch(`/api/rsi/history?business_type=${encodeURIComponent(biz)}&limit=50`);
                if (res.ok) {
                    const data = await res.json();
                    qualityRsiIterations = data.iterations || [];
                    const elRsiCount = document.getElementById('q-subtab-rsi-count');
                    if (elRsiCount) elRsiCount.textContent = qualityRsiIterations.length;
                    renderQualityRsi();
                } else {
                    if (tbody) tbody.innerHTML = `<tr><td colspan="6" style="text-align: center; color: #f43f5e; padding: 2rem;">Ошибка загрузки истории версий</td></tr>`;
                }
            } catch (e) {
                console.error('[RSI] Load history error:', e);
                if (tbody) tbody.innerHTML = `<tr><td colspan="6" style="text-align: center; color: #f43f5e; padding: 2rem;">Ошибка сети при загрузке истории версий</td></tr>`;
            }
        }

        function renderQualityRsi() {
            const tbody = document.getElementById('qualityRsiTbody');
            if (!tbody) return;

            if (!qualityRsiIterations || qualityRsiIterations.length === 0) {
                tbody.innerHTML = `
                    <tr>
                        <td colspan="6" style="text-align: center; color: var(--text-muted); padding: 3rem;">
                            <div style="font-size: 2rem; margin-bottom: 0.5rem; opacity: 0.5;">🧬</div>
                            <div style="font-weight: 500; color: #cbd5e1;">История оптимизаций пока пуста</div>
                            <div style="font-size: 0.78rem; margin-top: 0.35rem; color: #94a3b8;">Ночные циклы RSI будут фиксировать каждую проверенную версию промпта здесь.</div>
                        </td>
                    </tr>
                `;
                return;
            }

            let html = '';
            qualityRsiIterations.forEach(item => {
                const iterId = item.id;
                const iterNum = item.iteration_number || item.id;
                const dateStr = item.created_at ? new Date(item.created_at).toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : '—';
                
                // Status badge
                let statusBadge = '';
                if (item.status === 'promoted') {
                    statusBadge = `<span style="display: inline-flex; align-items: center; gap: 5px; padding: 3px 8px; border-radius: 6px; background: rgba(16, 185, 129, 0.15); color: #34d399; font-size: 0.75rem; font-weight: 600; border: 1px solid rgba(16, 185, 129, 0.3);"><i class="fas fa-check-circle"></i> Активна</span>`;
                } else if (item.status === 'rolled_back') {
                    statusBadge = `<span style="display: inline-flex; align-items: center; gap: 5px; padding: 3px 8px; border-radius: 6px; background: rgba(148, 163, 184, 0.15); color: #94a3b8; font-size: 0.75rem; font-weight: 500; border: 1px solid rgba(148, 163, 184, 0.3);"><i class="fas fa-undo"></i> Откачена</span>`;
                } else if (item.status === 'rejected') {
                    statusBadge = `<span style="display: inline-flex; align-items: center; gap: 5px; padding: 3px 8px; border-radius: 6px; background: rgba(244, 63, 94, 0.15); color: #f43f5e; font-size: 0.75rem; font-weight: 500; border: 1px solid rgba(244, 63, 94, 0.3);"><i class="fas fa-times-circle"></i> Отклонена</span>`;
                } else if (item.status === 'dry_run') {
                    statusBadge = `<span style="display: inline-flex; align-items: center; gap: 5px; padding: 3px 8px; border-radius: 6px; background: rgba(56, 189, 248, 0.15); color: #38bdf8; font-size: 0.75rem; font-weight: 500; border: 1px solid rgba(56, 189, 248, 0.3);"><i class="fas fa-vial"></i> Тест (Dry-run)</span>`;
                } else {
                    statusBadge = `<span style="display: inline-flex; align-items: center; gap: 5px; padding: 3px 8px; border-radius: 6px; background: rgba(245, 158, 11, 0.15); color: #fbbf24; font-size: 0.75rem; font-weight: 500; border: 1px solid rgba(245, 158, 11, 0.3);"><i class="fas fa-clock"></i> В процессе</span>`;
                }

                // Score display
                const baseScore = Math.round((item.baseline_score || 0) * 100);
                const candScore = Math.round((item.candidate_score || 0) * 100);
                const regCount = item.regressions_count || 0;
                let scoreHtml = `<div style="font-weight: 600; font-size: 0.85rem; color: #f8fafc;">${candScore}%</div>`;
                if (baseScore > 0) {
                    scoreHtml += `<div style="font-size: 0.72rem; color: var(--text-muted);">${baseScore}% ➔ ${candScore}%</div>`;
                }
                if (regCount > 0) {
                    scoreHtml += `<div style="font-size: 0.7rem; color: #f43f5e;"><i class="fas fa-exclamation-triangle"></i> Регрессий: ${regCount}</div>`;
                } else if (item.status === 'promoted') {
                    scoreHtml += `<div style="font-size: 0.7rem; color: #34d399;"><i class="fas fa-shield-alt"></i> Регрессий: 0</div>`;
                }

                // Summary & Diff button
                const hypothesis = item.hypothesis ? `<div style="font-weight: 600; font-size: 0.85rem; color: #e2e8f0; margin-bottom: 3px;">${escapeHtml(item.hypothesis)}</div>` : '';
                const summary = item.mutation_summary ? `<div style="font-size: 0.78rem; color: var(--text-muted); line-height: 1.4;">${escapeHtml(item.mutation_summary)}</div>` : '<div style="font-size: 0.78rem; color: var(--text-muted);">Без описания</div>';
                const diffBtn = (item.prompt_diff || item.mutation_summary || item.hypothesis) ? `
                    <div style="margin-top: 5px;">
                        <button type="button" class="btn-secondary" style="padding: 3px 8px; font-size: 0.74rem; display: inline-flex; align-items: center; gap: 5px; cursor: pointer; border-color: rgba(244, 63, 94, 0.35); color: #fda4af;" onclick="viewRsiDiff(${iterId})">
                            <i class="fas fa-code-branch" style="color: #f43f5e;"></i> Посмотреть diff изменений
                        </button>
                    </div>
                ` : '';

                // Action: The Rollback Button!
                let actionHtml = '';
                if (item.status === 'promoted') {
                    actionHtml = `
                        <button type="button" style="background: linear-gradient(135deg, #e11d48, #be123c); color: #ffffff; border: none; border-radius: 8px; padding: 0.45rem 0.85rem; font-size: 0.8rem; font-weight: 600; cursor: pointer; display: inline-flex; align-items: center; gap: 6px; box-shadow: 0 3px 10px rgba(225,29,72,0.35); transition: all 0.2s ease;" onmouseover="this.style.opacity='0.9'" onmouseout="this.style.opacity='1'" onclick="triggerRsiRollback(${iterId}, ${iterNum})" title="Откатить системный промпт к состоянию до этой итерации">
                            <i class="fas fa-undo-alt"></i> 1-Click Rollback
                        </button>
                    `;
                } else if (item.status === 'rolled_back') {
                    actionHtml = `<span style="font-size: 0.78rem; color: #94a3b8; display: inline-flex; align-items: center; gap: 5px;"><i class="fas fa-history"></i> Версия возвращена</span>`;
                } else {
                    actionHtml = `<span style="font-size: 0.78rem; color: var(--text-muted);">Откат не требуется</span>`;
                }

                html += `
                    <tr style="border-bottom: 1px solid rgba(255,255,255,0.05);">
                        <td style="vertical-align: middle;">
                            <span style="font-family: monospace; font-size: 0.82rem; font-weight: bold; color: #c4b5fd; background: rgba(167,139,250,0.12); padding: 2px 6px; border-radius: 6px;">#${iterNum}</span>
                        </td>
                        <td style="vertical-align: middle; font-size: 0.8rem; color: var(--text-muted);">${dateStr}</td>
                        <td style="vertical-align: middle;">${statusBadge}</td>
                        <td style="vertical-align: middle; text-align: center;">${scoreHtml}</td>
                        <td style="vertical-align: middle; padding: 0.75rem 0.5rem;">
                            ${hypothesis}
                            ${summary}
                            ${diffBtn}
                        </td>
                        <td style="vertical-align: middle; text-align: right;">${actionHtml}</td>
                    </tr>
                `;
            });

            tbody.innerHTML = html;
        }

        async function triggerRsiRollback(iterationId, iterationNumber) {
            const biz = document.getElementById('qFilterBusiness')?.value || 'gladkaya';
            const confirmed = confirm(
                `⏪ Подтверждение 1-Click Rollback:\n\n` +
                `Вы действительно хотите откатить системный промпт ассистента к версии до итерации #${iterationNumber}?\n\n` +
                `Рабочий файл будет мгновенно восстановлен из резервной копии без остановки сервиса.`
            );
            if (!confirmed) return;

            if (typeof showToast === 'function') {
                showToast(`⏳ Выполняется откат к предыдущей версии...`, 'info');
            }

            try {
                const res = await fetch(`/api/rsi/rollback/${iterationId}`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ business_type: biz })
                });
                const data = await res.json();
                if (res.ok && data.status === 'success') {
                    if (typeof showToast === 'function') {
                        showToast(`✅ ${data.message || 'Промпт успешно возвращен к стабильной версии!'}`, 'success');
                    } else {
                        alert(`✅ ${data.message || 'Промпт успешно возвращен к стабильной версии!'}`);
                    }
                    await loadRsiHistory();
                    await loadQualityFlywheelData();
                } else {
                    const err = data.detail || 'Не удалось выполнить откат';
                    if (typeof showToast === 'function') {
                        showToast(`❌ Ошибка: ${err}`, 'error');
                    } else {
                        alert(`❌ Ошибка: ${err}`);
                    }
                }
            } catch (err) {
                console.error('[RSI Rollback] Network error:', err);
                if (typeof showToast === 'function') {
                    showToast('Сетевая ошибка при выполнении отката', 'error');
                } else {
                    alert('Сетевая ошибка при выполнении отката');
                }
            }
        }

        async function triggerManualRsiCycle() {
            const biz = document.getElementById('qFilterBusiness')?.value || 'gladkaya';
            const btn = document.getElementById('btnTriggerRsi');

            const isTestRun = confirm(
                `⚡ Запуск автономного цикла оптимизации RSI (${biz.toUpperCase()}):\n\n` +
                `• Нажмите [OK] для безопасного ТЕСТОВОГО прогона (Dry-run) без изменения рабочего промпта.\n` +
                `• Нажмите [Отмена], чтобы перейти к боевому внедрению (Auto-Promote).`
            );

            let autoApply = false;
            let dryRun = true;

            if (!isTestRun) {
                const wantPromote = confirm(
                    `🚀 Вы выбрали режим БОЕВОГО АВТО-ВНЕДРЕНИЯ:\n\n` +
                    `Если новая формулировка пройдет Quality Gate (Score >= 95%, 0 регрессий), системный промпт ${biz} будет автоматически обновлен с созданием снимка бэкапа.\n\n` +
                    `Запустить цикл с авто-внедрением?`
                );
                if (!wantPromote) return;
                autoApply = true;
                dryRun = false;
            }

            const origHtml = btn ? btn.innerHTML : '';
            if (btn) {
                btn.disabled = true;
                btn.innerHTML = `<i class="fas fa-spinner fa-spin"></i> <span>Оптимизация...</span>`;
            }

            if (typeof showToast === 'function') {
                showToast(`🧬 Запущен цикл RSI: анализ ошибок, синтез мутации и экзамен допуска...`, 'info');
            }

            try {
                const res = await fetch('/api/rsi/trigger-cycle', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        business_type: biz,
                        auto_apply: autoApply,
                        dry_run: dryRun,
                        threshold: 0.95
                    })
                });
                const data = await res.json();
                if (res.ok && data.status === 'success') {
                    const st = data.rsi_status || 'ok';
                    const score = Math.round((data.candidate_score || 0) * 100);
                    const msg = `Итерация #${data.iteration_id || ''} [${st}]. Экзамен допуска: ${score}%. ${data.message || ''}`;
                    if (typeof showToast === 'function') {
                        showToast(msg, st === 'promoted' ? 'success' : 'info');
                    } else {
                        alert(msg);
                    }
                    await loadRsiHistory();
                    if (typeof loadQualityFlywheelData === 'function') {
                        await loadQualityFlywheelData();
                    }
                } else {
                    const err = data.detail || data.message || 'Ошибка цикла RSI';
                    if (typeof showToast === 'function') {
                        showToast(`❌ Ошибка: ${err}`, 'error');
                    } else {
                        alert(`❌ Ошибка: ${err}`);
                    }
                }
            } catch (err) {
                console.error('[RSI Cycle] Network error:', err);
                if (typeof showToast === 'function') {
                    showToast('Сетевая ошибка при выполнении цикла RSI', 'error');
                } else {
                    alert('Сетевая ошибка при выполнении цикла RSI');
                }
            } finally {
                if (btn) {
                    btn.disabled = false;
                    btn.innerHTML = origHtml;
                }
            }
        }

        function viewRsiDiff(iterationId) {
            const iter = qualityRsiIterations.find(it => it.id === iterationId || it.id == iterationId);
            const modal = document.getElementById('rsiDiffModal');
            if (!modal) {
                console.error('[RSI] Modal #rsiDiffModal not found');
                return;
            }
            const title = document.getElementById('rsiDiffModalTitle');
            const subtitle = document.getElementById('rsiDiffModalSubtitle');
            const content = document.getElementById('rsiDiffModalContent');

            if (!iter) {
                if (title) title.innerHTML = `<i class="fas fa-code-branch" style="color: #f43f5e;"></i> Изменения в итерации #${iterationId}`;
                if (content) content.innerHTML = '<div style="color: #f87171; padding: 1rem; text-align: center;">Итерация не найдена в истории.</div>';
                modal.classList.add('active');
                return;
            }

            const iterNum = iter.iteration_number || iter.id;
            if (title) {
                title.innerHTML = `<i class="fas fa-code-branch" style="color: #f43f5e;"></i> Diff изменений • Итерация #${iterNum}`;
            }

            if (subtitle) {
                const baseScore = Math.round((iter.baseline_score || 0) * 100);
                const candScore = Math.round((iter.candidate_score || 0) * 100);
                subtitle.innerHTML = `
                    <div style="display: flex; flex-direction: column; gap: 4px; background: rgba(255,255,255,0.02); padding: 0.75rem; border-radius: 8px; border: 1px solid rgba(255,255,255,0.05);">
                        <div><strong style="color: #cbd5e1;">Гипотеза:</strong> ${escapeHtml(iter.hypothesis || '—')}</div>
                        <div style="font-size: 0.78rem; color: #94a3b8;"><strong style="color: #cbd5e1;">Экзамен допуска (Quality Gate):</strong> ${candScore}% (до мутации: ${baseScore}%, регрессий: ${iter.regressions_count || 0})</div>
                        ${iter.previous_prompt_path ? `<div style="font-size: 0.72rem; color: #64748b; font-family: monospace;">Архив бэкапа: ${escapeHtml(iter.previous_prompt_path)}</div>` : ''}
                    </div>
                `;
            }

            if (content) {
                if (iter.prompt_diff && iter.prompt_diff.trim()) {
                    const lines = iter.prompt_diff.split('\n');
                    const coloredLines = lines.map(line => {
                        const escaped = escapeHtml(line);
                        if (line.startsWith('+') && !line.startsWith('+++')) {
                            return `<span style="color: #4ade80; background: rgba(74, 222, 128, 0.1); display: block; padding: 1px 4px; border-radius: 2px;">${escaped}</span>`;
                        } else if (line.startsWith('-') && !line.startsWith('---')) {
                            return `<span style="color: #f87171; background: rgba(248, 113, 113, 0.1); display: block; padding: 1px 4px; border-radius: 2px;">${escaped}</span>`;
                        } else if (line.startsWith('@@')) {
                            return `<span style="color: #38bdf8; font-weight: bold; display: block; padding: 2px 4px;">${escaped}</span>`;
                        }
                        return `<span style="color: #cbd5e1; display: block; padding: 1px 4px;">${escaped}</span>`;
                    }).join('');
                    content.innerHTML = coloredLines;
                } else if (iter.mutation_summary) {
                    content.innerHTML = `
                        <div style="padding: 0.5rem; color: #cbd5e1;">
                            <div style="font-size: 0.85rem; font-weight: 600; color: #38bdf8; margin-bottom: 0.5rem;"><i class="fas fa-info-circle"></i> Сводка внесенного правила (Mutation Summary):</div>
                            <div style="font-size: 0.82rem; line-height: 1.6; background: rgba(255,255,255,0.03); padding: 0.75rem; border-radius: 8px; border-left: 3px solid #38bdf8;">
                                ${escapeHtml(iter.mutation_summary)}
                            </div>
                        </div>
                    `;
                } else {
                    content.innerHTML = '<div style="color: var(--text-muted); padding: 1rem; text-align: center;">Текстовый diff изменений для этой тестовой итерации отсутствует.</div>';
                }
            }

            modal.classList.add('active');
        }

        function closeRsiDiffModal() {
            const modal = document.getElementById('rsiDiffModal');
            if (modal) modal.classList.remove('active');
        }

        // Global exports for CRM
        window.switchQualitySubTab = switchQualitySubTab;
        window.switchTrendMode = switchTrendMode;
        window.switchTrendView = switchTrendView;
        window.renderQualityTrends = renderQualityTrends;
        window.renderSvgTrendsChart = renderSvgTrendsChart;
        window.loadQualityFlywheelData = loadQualityFlywheelData;
        window.openEvolutionRoadmapModal = openEvolutionRoadmapModal;
        window.closeEvolutionRoadmapModal = closeEvolutionRoadmapModal;
        window.exportQualityFlywheelDataset = exportQualityFlywheelDataset;
        window.loadRsiHistory = loadRsiHistory;
        window.triggerManualRsiCycle = triggerManualRsiCycle;
        window.renderQualityRsi = renderQualityRsi;
        window.triggerRsiRollback = triggerRsiRollback;
        window.viewRsiDiff = viewRsiDiff;
        window.closeRsiDiffModal = closeRsiDiffModal;

        // Auto-attach direct click event handlers once DOM is ready
        document.addEventListener('DOMContentLoaded', () => {
            const btnBreakdown = document.getElementById('qTrendModeBreakdownBtn');
            if (btnBreakdown) {
                btnBreakdown.addEventListener('click', (e) => {
                    e.preventDefault();
                    switchTrendMode('breakdown');
                });
            }
            const btnOverview = document.getElementById('qTrendModeOverviewBtn');
            if (btnOverview) {
                btnOverview.addEventListener('click', (e) => {
                    e.preventDefault();
                    switchTrendMode('overview');
                });
            }
            const btnViewChart = document.getElementById('qTrendViewChartBtn');
            if (btnViewChart) {
                btnViewChart.addEventListener('click', (e) => {
                    e.preventDefault();
                    switchTrendView('chart');
                });
            }
            const btnViewTable = document.getElementById('qTrendViewTableBtn');
            if (btnViewTable) {
                btnViewTable.addEventListener('click', (e) => {
                    e.preventDefault();
                    switchTrendView('table');
                });
            }
        });



        // ====================================================================
        // AI MODELS ROUTING, PLAYGROUND & BENCHMARK LOGIC
        // ====================================================================
        async function loadRouterConfiguration() {
            try {
                const res = await fetch('/api/models/config');
                if (!res.ok) return;
                const data = await res.json();
                const cfg = data.config || {};
                
                if (cfg.tier1_routine) {
                    const selT1Pri = document.getElementById('sel_tier1_primary');
                    const selT1Fb = document.getElementById('sel_tier1_fallback');
                    if (selT1Pri && cfg.tier1_routine.primary) selT1Pri.value = cfg.tier1_routine.primary;
                    if (selT1Fb && cfg.tier1_routine.fallback) selT1Fb.value = cfg.tier1_routine.fallback;
                }
                if (cfg.tier2_complex) {
                    const selT2Pri = document.getElementById('sel_tier2_primary');
                    const selT2Fb = document.getElementById('sel_tier2_fallback');
                    if (selT2Pri && cfg.tier2_complex.primary) selT2Pri.value = cfg.tier2_complex.primary;
                    if (selT2Fb && cfg.tier2_complex.fallback) selT2Fb.value = cfg.tier2_complex.fallback;
                }

                const badge = document.getElementById('routerFailoverBadge');
                if (badge && data.metrics) {
                    const m = data.metrics;
                    badge.innerHTML = `<i class="fas fa-shield-alt"></i> Защита активна (Запросов: ${m.total_requests}, Fallback: ${m.tier1_fallbacks + m.tier2_fallbacks})`;
                }
            } catch (err) {
                console.error("Ошибка при загрузке конфигурации роутера:", err);
            }
        }

        async function saveRouterConfiguration() {
            const selT1Pri = document.getElementById('sel_tier1_primary')?.value;
            const selT1Fb = document.getElementById('sel_tier1_fallback')?.value;
            const selT2Pri = document.getElementById('sel_tier2_primary')?.value;
            const selT2Fb = document.getElementById('sel_tier2_fallback')?.value;

            const payload = {
                enabled: true,
                tier1_routine: { primary: selT1Pri, fallback: selT1Fb },
                tier2_complex: { primary: selT2Pri, fallback: selT2Fb }
            };

            try {
                const res = await fetch('/api/models/config', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payload)
                });
                if (res.ok) {
                    alert("✅ Матрица роутинга и Fallback моделей успешно сохранена!");
                    loadRouterConfiguration();
                } else {
                    alert("Ошибка при сохранении конфигурации роутера");
                }
            } catch (err) {
                alert("Сетевая ошибка при сохранении: " + err.message);
            }
        }

        function setPgPreset(text) {
            const textarea = document.getElementById('pgUserMessage');
            if (textarea) {
                textarea.value = text;
                textarea.focus();
            }
        }

        async function runPlaygroundComparison() {
            const msgInput = document.getElementById('pgUserMessage');
            const message = msgInput?.value.trim();
            if (!message) {
                alert("Пожалуйста, введите фразу клиента для тестирования.");
                return;
            }

            const modelA = document.getElementById('pgModelA')?.value || 'deepseek-v4-flash';
            const modelB = document.getElementById('pgModelB')?.value || 'qwen3.7-flash';
            const btn = document.getElementById('btnRunPgCompare');

            const respA = document.getElementById('pgResponseA');
            const respB = document.getElementById('pgResponseB');
            const latA = document.getElementById('pgLatencyA');
            const latB = document.getElementById('pgLatencyB');
            const tokA = document.getElementById('pgTokensA');
            const tokB = document.getElementById('pgTokensB');
            const costA = document.getElementById('pgCostA');
            const costB = document.getElementById('pgCostB');

            if (respA) respA.textContent = "⏳ Генерация ответа Модели А...";
            if (respB) respB.textContent = "⏳ Генерация ответа Модели Б...";
            if (btn) { btn.disabled = true; btn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Сравнение...'; }

            try {
                const res = await fetch('/api/models/playground/compare', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        message: message,
                        model_a: modelA,
                        model_b: modelB,
                        business_type: (document.getElementById('qFilterBusiness')?.value || 'gladkaya')
                    })
                });

                let data;
                if (!res.ok) {
                    let errMsg = `Ошибка сервера (HTTP ${res.status})`;
                    try {
                        const errJson = await res.json();
                        if (errJson && (errJson.detail || errJson.message)) {
                            errMsg = errJson.detail || errJson.message;
                        }
                    } catch (_) {
                        if (res.status === 504) errMsg = "Таймаут шлюза (504 Gateway Timeout): сервис не ответил за отведенное время.";
                        else if (res.status === 502) errMsg = "Сервер временно недоступен (502 Bad Gateway).";
                    }
                    throw new Error(errMsg);
                } else {
                    data = await res.json();
                }

                const ra = data.result_a || {};
                const rb = data.result_b || {};

                if (respA) respA.textContent = ra.text || (ra.error ? "❌ Ошибка: " + ra.error : "Пустой ответ");
                if (latA) latA.textContent = `${ra.elapsed_sec || 0} сек`;
                if (tokA) tokA.textContent = `${(ra.input_tokens || 0) + (ra.output_tokens || 0)}`;
                if (costA) costA.textContent = `${ra.cost_rub || 0} ₽`;

                if (respB) respB.textContent = rb.text || (rb.error ? "❌ Ошибка: " + rb.error : "Пустой ответ");
                if (latB) latB.textContent = `${rb.elapsed_sec || 0} сек`;
                if (tokB) tokB.textContent = `${(rb.input_tokens || 0) + (rb.output_tokens || 0)}`;
                if (costB) costB.textContent = `${rb.cost_rub || 0} ₽`;

            } catch (err) {
                alert("Ошибка Playground: " + err.message);
                if (respA) respA.textContent = "Ошибка запуска: " + err.message;
                if (respB) respB.textContent = "Ошибка запуска: " + err.message;
            } finally {
                if (btn) { btn.disabled = false; btn.innerHTML = '<i class="fas fa-play"></i> Сравнить модели'; }
            }
        }

        async function runModelsBenchmark() {
            const modelName = document.getElementById('bmModelSelect')?.value || 'deepseek-v4-flash';
            const btn = document.getElementById('btnRunBenchmark');
            const container = document.getElementById('bmResultsContainer');
            const scoreText = document.getElementById('bmScoreText');
            const costText = document.getElementById('bmCostText');
            const casesList = document.getElementById('bmCasesList');

            if (btn) { btn.disabled = true; btn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Тестирование (5 кейсов)...'; }
            if (container) container.style.display = 'block';
            if (scoreText) { scoreText.textContent = '...'; scoreText.style.color = '#94a3b8'; }
            if (costText) costText.textContent = '...';
            if (casesList) casesList.innerHTML = '<div style="color: #94a3b8; padding: 1rem; text-align: center;">⏳ Прогон 5 контрольных кейсов Киры через ' + modelName + '...<br><span style="font-size: 0.78rem; color: #64748b; margin-top: 4px; display: inline-block;">(Для моделей с глубоким рассуждением Plus/Pro обработка может занять ~30–50 секунд)</span></div>';

            try {
                const res = await fetch('/api/models/evals/benchmark', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        model_name: modelName,
                        business_type: (document.getElementById('qFilterBusiness')?.value || 'gladkaya')
                    })
                });

                let data;
                if (!res.ok) {
                    let errMsg = `Ошибка сервера (HTTP ${res.status})`;
                    try {
                        const errJson = await res.json();
                        if (errJson && (errJson.detail || errJson.message)) {
                            errMsg = errJson.detail || errJson.message;
                        }
                    } catch (_) {
                        if (res.status === 504) errMsg = "Таймаут шлюза (504 Gateway Timeout): экзамен занял слишком много времени.";
                        else if (res.status === 502) errMsg = "Сервер временно недоступен (502 Bad Gateway).";
                    }
                    throw new Error(errMsg);
                } else {
                    data = await res.json();
                }

                if (scoreText) {
                    scoreText.textContent = `${data.pass_rate_percent}% (${data.passed_cases}/${data.total_cases})`;
                    scoreText.style.color = data.pass_rate_percent >= 80 ? '#10b981' : (data.pass_rate_percent >= 60 ? '#fbbf24' : '#ef4444');
                }
                if (costText) costText.textContent = `~${data.total_cost_rub} ₽`;

                if (casesList && data.details) {
                    casesList.innerHTML = data.details.map(item => `
                        <div style="background: rgba(0,0,0,0.3); border-radius: 8px; padding: 0.75rem 1rem; border-left: 4px solid ${item.status === 'PASS' ? '#10b981' : '#ef4444'};">
                            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.35rem;">
                                <strong style="color: #fff; font-size: 0.85rem;">${item.title}</strong>
                                <span style="font-size: 0.72rem; padding: 1px 7px; border-radius: 4px; font-weight: 700; background: ${item.status === 'PASS' ? 'rgba(16,185,129,0.2)' : 'rgba(239,68,68,0.2)'}; color: ${item.status === 'PASS' ? '#10b981' : '#ef4444'};">
                                    ${item.status} (${item.elapsed_sec}s, ${item.cost_rub} ₽)
                                </span>
                            </div>
                            <div style="font-size: 0.75rem; color: #94a3b8; margin-bottom: 0.4rem;">❓ Вопрос: ${item.prompt}</div>
                            <div style="font-size: 0.8rem; color: #cbd5e1; line-height: 1.4; background: rgba(0,0,0,0.2); padding: 0.5rem; border-radius: 6px; white-space: pre-wrap;">${item.response}</div>
                            ${item.issues && item.issues.length ? `<div style="color: #f87171; font-size: 0.72rem; margin-top: 4px;">⚠️ Замечания: ${item.issues.join(', ')}</div>` : ''}
                        </div>
                    `).join('');
                }

            } catch (err) {
                if (scoreText) { scoreText.textContent = 'Ошибка'; scoreText.style.color = '#ef4444'; }
                if (costText) costText.textContent = '—';
                if (casesList) casesList.innerHTML = `<div style="color: #ef4444; padding: 1rem; font-weight: 500;">❌ Ошибка: ${err.message}</div>`;
            } finally {
                if (btn) { btn.disabled = false; btn.innerHTML = '<i class="fas fa-graduation-cap"></i> Запустить экзамен'; }
            }
        }

        async function runLiveEvalsFromUI() {
            const btn = document.getElementById('qRunEvalsBtn');
            const targetBiz = (document.getElementById('qFilterBusiness')?.value || 'gladkaya');
            
            if (!confirm(`Запустить Live-аттестацию Киры на 36 эталонных тестах (DeepSeek)?\nЭто займет около 15–25 секунд.`)) {
                return;
            }

            try {
                if (btn) {
                    btn.disabled = true;
                    btn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> <span>Аттестация Киры (36 тестов)...</span>';
                    btn.style.opacity = '0.75';
                }

                const res = await fetch(`/api/quality/run-evals?business_type=${targetBiz}`, { method: 'POST' });
                const data = await res.json();
                
                if (!data.ok) {
                    alert(data.message || "Не удалось запустить аттестацию");
                    return;
                }

                // Poll status every 3 seconds
                const interval = setInterval(async () => {
                    try {
                        const statusRes = await fetch('/api/quality/evals-status');
                        const statusData = await statusRes.json();

                        if (!statusData.is_running) {
                            clearInterval(interval);
                            if (btn) {
                                btn.disabled = false;
                                btn.innerHTML = '<i class="fas fa-play"></i> <span>Запустить аттестацию (36 тестов)</span>';
                                btn.style.opacity = '1';
                            }

                            if (statusData.status === 'success') {
                                alert(`🎉 Аттестация завершена успешно!\n${statusData.message}`);
                                if (typeof loadQualityTrends === 'function') {
                                    loadQualityTrends();
                                }
                            } else {
                                alert(`⚠️ Аттестация завершилась с ошибкой:\n${statusData.message}`);
                            }
                        }
                    } catch (e) {
                        console.error("Ошибка опроса статуса эвалов:", e);
                    }
                }, 3000);

            } catch (err) {
                alert("Ошибка запуска аттестации: " + err.message);
                if (btn) {
                    btn.disabled = false;
                    btn.innerHTML = '<i class="fas fa-play"></i> <span>Запустить аттестацию (36 тестов)</span>';
                    btn.style.opacity = '1';
                }
            }
        }

        window.loadRouterConfiguration = loadRouterConfiguration;
        window.saveRouterConfiguration = saveRouterConfiguration;
        window.setPgPreset = setPgPreset;
        window.runPlaygroundComparison = runPlaygroundComparison;
        window.runModelsBenchmark = runModelsBenchmark;
        window.runLiveEvalsFromUI = runLiveEvalsFromUI;
