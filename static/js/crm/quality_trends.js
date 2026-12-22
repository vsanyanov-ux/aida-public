/**
 * CRM Module: quality_trends.js
 * Quality trends, SVG charts, bezier smoothing and Evolution Roadmap
 */

        let qualityTrendsData = null;
        let qualityTrendMode = 'overview'; // 'overview' | 'breakdown'

        async function switchTrendMode(mode) {
            qualityTrendMode = mode || 'overview';
            const btnOverview = document.getElementById('qTrendModeOverviewBtn');
            const btnBreakdown = document.getElementById('qTrendModeBreakdownBtn');

            const legItemDataset = document.getElementById('legItemDataset');
            const legItemHandover = document.getElementById('legItemHandover');
            const legItemGate = document.getElementById('legItemGate');
            const legItemEvals = document.getElementById('legItemEvals');
            const legItemOp = document.getElementById('legItemOp');
            const legItemAut = document.getElementById('legItemAut');

            if (qualityTrendMode === 'breakdown') {
                if (btnOverview) btnOverview.classList.remove('active');
                if (btnBreakdown) btnBreakdown.classList.add('active');
                if (legItemDataset) legItemDataset.style.display = 'none';
                if (legItemHandover) legItemHandover.style.display = 'none';
                if (legItemGate) legItemGate.style.display = 'flex';
                if (legItemEvals) legItemEvals.style.display = 'flex';
                if (legItemOp) legItemOp.style.display = 'flex';
                if (legItemAut) legItemAut.style.display = 'flex';
            } else {
                if (btnOverview) btnOverview.classList.add('active');
                if (btnBreakdown) btnBreakdown.classList.remove('active');
                if (legItemDataset) legItemDataset.style.display = 'flex';
                if (legItemHandover) legItemHandover.style.display = 'flex';
                if (legItemGate) legItemGate.style.display = 'flex';
                if (legItemEvals) legItemEvals.style.display = 'none';
                if (legItemOp) legItemOp.style.display = 'none';
                if (legItemAut) legItemAut.style.display = 'none';
            }

            // Always switch to chart view so the user immediately sees the visual change
            switchTrendView('chart');

            // If trends data is not yet loaded, load it on-demand immediately
            if (!qualityTrendsData || !qualityTrendsData.weeks || !qualityTrendsData.weeks.length) {
                const biz = document.getElementById('qFilterBusiness')?.value || 'gladkaya';
                try {
                    const resTr = await fetch(`/api/quality/trends?business_type=${encodeURIComponent(biz)}`);
                    if (resTr.ok) {
                        const dataTr = await resTr.json();
                        qualityTrendsData = dataTr;
                        renderQualityTrends(dataTr);
                        return;
                    }
                } catch (e) {
                    console.warn('[QualityFlywheel] On-demand trends load failed:', e);
                }
            }

            if (qualityTrendsData && qualityTrendsData.weeks) {
                renderSvgTrendsChart(qualityTrendsData.weeks, qualityTrendsData.thresholds || {});
            }
        }

        function switchTrendView(view) {
            const chartCont = document.getElementById('qTrendChartContainer');
            const tableCont = document.getElementById('qTrendTableContainer');
            const btnChart = document.getElementById('qTrendViewChartBtn');
            const btnTable = document.getElementById('qTrendViewTableBtn');

            if (view === 'chart') {
                if (chartCont) chartCont.style.display = 'block';
                if (tableCont) tableCont.style.display = 'none';
                if (btnChart) btnChart.classList.add('active');
                if (btnTable) btnTable.classList.remove('active');
            } else {
                if (chartCont) chartCont.style.display = 'none';
                if (tableCont) tableCont.style.display = 'block';
                if (btnChart) btnChart.classList.remove('active');
                if (btnTable) btnTable.classList.add('active');
            }
        }

        // Global exports for inline HTML onclick handlers
        window.switchTrendMode = switchTrendMode;
        window.switchTrendView = switchTrendView;

        async function loadQualityFlywheelData() {
            const biz = document.getElementById('qFilterBusiness')?.value || 'gladkaya';
            try {
                // Fetch feedbacks, few-shots, trends, and rsi-history in parallel with Promise.allSettled
                const [resFbResult, resFsResult, resTrResult, resRsiResult] = await Promise.allSettled([
                    fetch(`/api/feedback?business_type=${encodeURIComponent(biz)}&limit=150`),
                    fetch(`/api/few-shot?business_type=${encodeURIComponent(biz)}&limit=150`),
                    fetch(`/api/quality/trends?business_type=${encodeURIComponent(biz)}`),
                    fetch(`/api/rsi/history?business_type=${encodeURIComponent(biz)}&limit=50`)
                ]);

                if (resFbResult.status === 'fulfilled' && resFbResult.value.ok) {
                    try {
                        const dataFb = await resFbResult.value.json();
                        qualityFeedbacks = dataFb.items || [];
                    } catch (e) {}
                }

                if (resFsResult.status === 'fulfilled' && resFsResult.value.ok) {
                    try {
                        const dataFs = await resFsResult.value.json();
                        qualityFewShots = dataFs.items || [];
                    } catch (e) {}
                }

                if (resTrResult.status === 'fulfilled' && resTrResult.value.ok) {
                    try {
                        const dataTr = await resTrResult.value.json();
                        qualityTrendsData = dataTr;
                        renderQualityTrends(dataTr);
                    } catch (errTr) {
                        console.warn('[QualityFlywheel] Trends parse error:', errTr);
                    }
                }

                if (resRsiResult.status === 'fulfilled' && resRsiResult.value.ok) {
                    try {
                        const dataRsi = await resRsiResult.value.json();
                        qualityRsiIterations = dataRsi.iterations || [];
                        const elRsiCount = document.getElementById('q-subtab-rsi-count');
                        if (elRsiCount) elRsiCount.textContent = qualityRsiIterations.length;
                        if (qualityActiveSubTab === 'rsi') {
                            renderQualityRsi();
                        }
                    } catch (errRsi) {
                        console.warn('[QualityFlywheel] RSI history parse error:', errRsi);
                    }
                }

                // Сквозная нумерация эталонов: от 1 (самый первый) до N (самый свежий)
                const totalFewShots = qualityFewShots.length;
                qualityFewShots.forEach((item, idx) => {
                    item.dataset_number = Math.max(1, totalFewShots - idx);
                });

                renderQualityStats();
                renderQualityData();
            } catch (e) {
                console.error('[QualityFlywheel] Load error:', e);
            }
        }

        function renderQualityStats() {
            const total = qualityFeedbacks.length;
            const dislikes = qualityFeedbacks.filter(f => f.feedback_type === 'negative' || (f.score !== undefined && f.score <= 0.6)).length;
            const likes = qualityFeedbacks.filter(f => f.feedback_type === 'positive' || (f.score !== undefined && f.score >= 0.9)).length;
            const fewshots = qualityFewShots.length;

            const elTotal = document.getElementById('stat-q-total');
            const elDislikes = document.getElementById('stat-q-dislikes');
            const elLikes = document.getElementById('stat-q-likes');
            const elFewshots = document.getElementById('stat-q-fewshots');

            if (elTotal) elTotal.textContent = total;
            if (elDislikes) elDislikes.textContent = dislikes;
            if (elLikes) elLikes.textContent = likes;
            if (elFewshots) elFewshots.textContent = fewshots;

            const elFbSubtabCount = document.getElementById('q-subtab-feedbacks-count');
            const elFsSubtabCount = document.getElementById('q-subtab-fewshots-count');
            if (elFbSubtabCount) elFbSubtabCount.textContent = total;
            if (elFsSubtabCount) elFsSubtabCount.textContent = fewshots;
        }

        function renderQualityTrends(data) {
            if (!data || !data.weeks || !data.weeks.length) return;
            qualityTrendsData = data;
            const summary = data.summary || {};
            const weeks = data.weeks;

            // 1. Update KPI Summary Cards
            const elHandover = document.getElementById('stat-q-handover');
            const elHandoverBadge = document.getElementById('stat-q-handover-badge');
            if (elHandover) elHandover.textContent = `${summary.current_handover_rate}%`;
            if (elHandoverBadge) {
                elHandoverBadge.textContent = summary.handover_ok ? 'Цель < 10% ✅' : 'Цель < 10% ⏳';
                elHandoverBadge.style.color = summary.handover_ok ? '#10b981' : '#f59e0b';
                elHandoverBadge.style.background = summary.handover_ok ? 'rgba(16, 185, 129, 0.2)' : 'rgba(245, 158, 11, 0.2)';
            }

            const compositeThreshold = summary.composite_threshold || 85.0;
            const pillarThreshold = summary.pillar_threshold || 80.0;

            const gateScore = summary.current_quality_gate_score !== undefined ? summary.current_quality_gate_score : 0;
            const casesCount = summary.regression_cases_count || 6;
            const isGateOk = Boolean(summary.quality_gate_ok);
            const isDatasetOk = Boolean(summary.dataset_ok);

            const evalsScore = summary.evals_score !== undefined ? summary.evals_score : gateScore;
            const evalsTotal = summary.evals_total_cases || casesCount;
            const evalsPassed = summary.evals_passed_cases !== undefined ? summary.evals_passed_cases : Math.round(evalsTotal * (evalsScore / 100));

            const opScore = summary.operator_score !== undefined ? summary.operator_score : 50;
            const opCount = summary.operator_feedbacks_count || 0;
            const opPos = summary.operator_positive_count || 0;
            const opNeg = summary.operator_negative_count || 0;

            const autScore = summary.autonomy_score !== undefined ? summary.autonomy_score : Math.round(100 - (summary.current_handover_rate || 0));

            const evalsOk = (summary.evals_ok !== undefined) ? summary.evals_ok : (evalsScore >= pillarThreshold);
            const opOk = (summary.operator_ok !== undefined) ? summary.operator_ok : (opScore >= pillarThreshold);
            const autOk = (summary.autonomy_ok !== undefined) ? summary.autonomy_ok : (autScore >= pillarThreshold);
            const pillarsOk = (summary.pillars_ok !== undefined) ? summary.pillars_ok : (evalsOk && opOk && autOk);
            const elGate = document.getElementById('stat-q-gate');
            const elGateBadge = document.getElementById('stat-q-gate-badge');
            const elGateDesc = document.getElementById('stat-q-gate-desc');
            const cardGate = document.getElementById('card-q-gate');
            const iconGate = document.getElementById('stat-q-gate-icon');
            const compositeOk = (summary.composite_ok !== undefined) ? summary.composite_ok : (gateScore >= compositeThreshold);

            if (elGate) {
                elGate.textContent = `${gateScore}%`;
                if (compositeOk && pillarsOk) {
                    elGate.style.color = '#10b981';
                } else if (compositeOk && !pillarsOk) {
                    elGate.style.color = '#f59e0b';
                } else {
                    elGate.style.color = '#f43f5e';
                }
            }
            if (elGateBadge) {
                if (summary.quality_gate_badge) {
                    elGateBadge.textContent = summary.quality_gate_badge;
                } else if (!pillarsOk && compositeOk) {
                    elGateBadge.textContent = 'Столп < 80% ⚠️';
                } else if (!compositeOk) {
                    elGateBadge.textContent = isDatasetOk ? `Не пройден (${gateScore}%) 🚨` : `Калибровка ⏳ (< ${compositeThreshold}%)`;
                } else {
                    elGateBadge.textContent = isGateOk ? 'GATE PASSED 🛡️' : 'Калибровка ⏳';
                }

                if (compositeOk && pillarsOk && isGateOk) {
                    elGateBadge.style.color = '#10b981';
                    elGateBadge.style.background = 'rgba(16, 185, 129, 0.2)';
                } else if (!pillarsOk || !compositeOk) {
                    elGateBadge.style.color = '#f43f5e';
                    elGateBadge.style.background = 'rgba(244, 63, 94, 0.2)';
                } else {
                    elGateBadge.style.color = '#f59e0b';
                    elGateBadge.style.background = 'rgba(245, 158, 11, 0.2)';
                }
            }

            // Микро-тренд (Дельта недели)
            const elDelta = document.getElementById('stat-q-gate-delta');
            if (elDelta) {
                let qChange = summary.quality_change;
                if ((qChange === undefined || qChange === null) && weeks && weeks.length >= 2) {
                    const curW = weeks[weeks.length - 1];
                    const prevW = weeks[weeks.length - 2];
                    if (curW && prevW && curW.quality_gate_score !== undefined && prevW.quality_gate_score !== undefined) {
                        qChange = Math.round((curW.quality_gate_score - prevW.quality_gate_score) * 10) / 10;
                    }
                }
                const numChange = Number(qChange);
                if (!isNaN(numChange) && qChange !== null && qChange !== undefined) {
                    if (numChange > 0) {
                        elDelta.textContent = `▲ +${numChange.toFixed(1)}%`;
                        elDelta.style.color = '#10b981';
                        elDelta.style.background = 'rgba(16, 185, 129, 0.2)';
                    } else if (numChange < 0) {
                        elDelta.textContent = `▼ ${numChange.toFixed(1)}%`;
                        elDelta.style.color = '#f43f5e';
                        elDelta.style.background = 'rgba(244, 63, 94, 0.2)';
                    } else {
                        elDelta.textContent = `0.0%`;
                        elDelta.style.color = '#94a3b8';
                        elDelta.style.background = 'rgba(255, 255, 255, 0.1)';
                    }
                } else {
                    elDelta.textContent = `--%`;
                    elDelta.style.color = '#94a3b8';
                    elDelta.style.background = 'rgba(255, 255, 255, 0.1)';
                }
            }

            // Sparkline мини-графика в левой карточке
            renderSparkline(weeks);

            // Подсветка текущей фазы зрелости (Ladder)
            highlightMaturityPhase(gateScore, isGateOk);

            const elCasesCount = document.getElementById('stat-q-cases-count');
            if (elCasesCount) elCasesCount.textContent = casesCount;
            if (cardGate) {
                if (compositeOk && pillarsOk && isGateOk) {
                    cardGate.style.borderColor = 'rgba(16, 185, 129, 0.4)';
                } else if (!compositeOk || !pillarsOk) {
                    cardGate.style.borderColor = 'rgba(239, 68, 68, 0.35)';
                } else {
                    cardGate.style.borderColor = 'var(--glass-border)';
                }
            }
            if (iconGate) {
                iconGate.className = (compositeOk && pillarsOk) ? 'stat-icon green' : 'stat-icon amber';
            }

            // Update Composite 3 Pillars
            const elPillarEvals = document.getElementById('q-pillar-evals');
            const elBarEvals = document.getElementById('q-bar-evals');
            const elSubEvals = document.getElementById('q-sub-evals');

            const elPillarOp = document.getElementById('q-pillar-operator');
            const elBarOp = document.getElementById('q-bar-operator');
            const elSubOp = document.getElementById('q-sub-operator');

            const elPillarAut = document.getElementById('q-pillar-autonomy');
            const elBarAut = document.getElementById('q-bar-autonomy');
            const elSubAut = document.getElementById('q-sub-autonomy');

            if (elPillarEvals) {
                elPillarEvals.textContent = `${evalsScore}%`;
                elPillarEvals.style.color = evalsOk ? '#38bdf8' : '#f43f5e';
            }
            if (elBarEvals) {
                elBarEvals.style.width = `${Math.min(100, Math.max(0, evalsScore))}%`;
                elBarEvals.style.background = evalsOk ? '#38bdf8' : '#f43f5e';
            }
            if (elSubEvals) elSubEvals.textContent = `· ${evalsPassed}/${evalsTotal} кейсов`;

            if (elPillarOp) {
                elPillarOp.textContent = `${opScore}%`;
                elPillarOp.style.color = opOk ? '#ec4899' : '#f43f5e';
            }
            if (elBarOp) {
                elBarOp.style.width = `${Math.min(100, Math.max(0, opScore))}%`;
                elBarOp.style.background = opOk ? '#ec4899' : '#f43f5e';
            }
            if (elSubOp) {
                elSubOp.innerHTML = `· 👍 ${opPos} / <span onclick="filterQualityErrors()" style="cursor: pointer; color: #ef4444; font-weight: 700; text-decoration: underline; text-underline-offset: 2px;" title="Нажмите, чтобы открыть разбор ${opNeg} ошибок">👎 ${opNeg}</span>`;
            }

            if (elPillarAut) {
                elPillarAut.textContent = `${autScore}%`;
                elPillarAut.style.color = autOk ? '#10b981' : '#f43f5e';
            }
            if (elBarAut) {
                elBarAut.style.width = `${Math.min(100, Math.max(0, autScore))}%`;
                elBarAut.style.background = autOk ? '#10b981' : '#f43f5e';
            }
            if (elSubAut) elSubAut.textContent = `· Handover ${summary.current_handover_rate}% (цель <10%)`;

            // Индикаторы-предупреждения над каждым столпом (< 80%)
            const elWarnEvals = document.getElementById('q-warn-evals');
            const elWarnOp = document.getElementById('q-warn-operator');
            const elWarnAut = document.getElementById('q-warn-autonomy');

            if (elWarnEvals) elWarnEvals.style.display = evalsOk ? 'none' : 'inline-block';
            if (elWarnOp) elWarnOp.style.display = opOk ? 'none' : 'inline-block';
            if (elWarnAut) elWarnAut.style.display = autOk ? 'none' : 'inline-block';

            // Блок вывода предупреждений при нарушении порогов (< 90% общий или < 80% столп)
            const elWarnBox = document.getElementById('q-gate-warnings-box');
            if (elWarnBox) {
                let warningItems = [];
                if (Array.isArray(summary.warnings) && summary.warnings.length > 0) {
                    warningItems = summary.warnings;
                } else {
                    if (!compositeOk) {
                        warningItems.push(`Общий балл Composite Quality Gate (${gateScore}%) ниже целевого порога ${compositeThreshold}%.`);
                    }
                    if (!evalsOk) {
                        warningItems.push(`Столп «Эвалы» (${evalsScore}%) ниже допустимого минимума ${pillarThreshold}%.`);
                    }
                    if (!opOk) {
                        warningItems.push(`Столп «Оценки наставника» (${opScore}%) ниже допустимого минимума ${pillarThreshold}%.`);
                    }
                    if (!autOk) {
                        warningItems.push(`Столп «Автономность» (${autScore}%) ниже допустимого минимума ${pillarThreshold}%.`);
                    }
                }

                if (warningItems.length > 0) {
                    elWarnBox.style.display = 'block';
                    elWarnBox.style.background = 'rgba(239, 68, 68, 0.12)';
                    elWarnBox.style.border = '1px solid rgba(239, 68, 68, 0.35)';
                    elWarnBox.style.color = '#fca5a5';
                    elWarnBox.innerHTML = `
                        <div style="display: flex; align-items: flex-start; gap: 0.55rem;">
                            <i class="fas fa-exclamation-triangle" style="color: #ef4444; font-size: 0.95rem; margin-top: 2px; flex-shrink: 0;"></i>
                            <div>
                                <div style="font-weight: 700; color: #f87171; margin-bottom: 3px;">
                                    ⚠️ Предупреждение Quality Gate:
                                </div>
                                <ul style="margin: 0; padding-left: 1.1rem; list-style-type: disc;">
                                    ${warningItems.map(w => `<li style="margin-bottom: 2px;">${w}</li>`).join('')}
                                </ul>
                            </div>
                        </div>
                    `;
                } else {
                    elWarnBox.style.display = 'block';
                    elWarnBox.style.background = 'rgba(16, 185, 129, 0.12)';
                    elWarnBox.style.border = '1px solid rgba(16, 185, 129, 0.35)';
                    elWarnBox.style.color = '#6ee7b7';
                    elWarnBox.innerHTML = `
                        <div style="display: flex; align-items: center; gap: 0.5rem;">
                            <i class="fas fa-check-circle" style="color: #10b981; font-size: 0.95rem; flex-shrink: 0;"></i>
                            <span><b>✅ Quality Gate соблюдён:</b> общий балл ${gateScore}% &ge; ${compositeThreshold}% и все 3 столпа &ge; ${pillarThreshold}%.</span>
                        </div>
                    `;
                }
            }

            const currentSize = summary.current_dataset_size || 0;
            const targetSize = summary.dataset_target || 500;
            const remaining = summary.dataset_remaining !== undefined ? summary.dataset_remaining : Math.max(0, targetSize - currentSize);
            const pct = summary.dataset_pct !== undefined ? summary.dataset_pct : (targetSize > 0 ? ((currentSize / targetSize) * 100).toFixed(1) : 0);

            const elDsTotal = document.getElementById('stat-q-dataset-total');
            const elDsBadge = document.getElementById('stat-q-dataset-badge');
            const elBarDs = document.getElementById('q-bar-dataset');
            const elStagePct = document.getElementById('stat-q-stage-pct');
            if (elDsTotal) elDsTotal.textContent = `${currentSize}`;
            if (elBarDs) elBarDs.style.width = `${Math.min(100, Math.max(0, pct))}%`;
            if (elDsBadge) {
                elDsBadge.textContent = `/ ${targetSize} (${pct}%)`;
                elDsBadge.style.color = summary.dataset_ok ? '#10b981' : '#94a3b8';
            }
            if (elStagePct) {
                elStagePct.textContent = `${pct}%`;
            }

            // Должность и прогресс-бар до звания Управляющего
            const elStage = document.getElementById('stat-q-stage');
            const elStageDesc = document.getElementById('stat-q-stage-desc');
            const elStageTag = document.getElementById('stat-q-stage-tag');

            if (elStage) {
                elStage.textContent = summary.current_role || 'Стажёр';
            }
            if (elStageTag) {
                elStageTag.textContent = summary.current_rank || (currentSize < 150 ? 'Junior' : (currentSize < 300 ? 'Middle' : (currentSize < 500 ? 'Senior' : 'AI Co-Pilot')));
            }
            if (elStageDesc) {
                if (remaining > 0) {
                    elStageDesc.textContent = `До «Управляющего»: ${remaining} эт.`;
                    elStageDesc.style.color = '#fbbf24';
                } else {
                    elStageDesc.textContent = `🏆 Звание достигнуто!`;
                    elStageDesc.style.color = '#10b981';
                }
            }

            const elReadiness = document.getElementById('qReadinessBadge');
            if (elReadiness) {
                if (summary.ready_for_co_pilot) {
                    elReadiness.innerHTML = '<i class="fas fa-check-circle"></i> Этап 4: Допущен к автономным рассылкам';
                    elReadiness.style.background = 'rgba(16, 185, 129, 0.15)';
                    elReadiness.style.color = '#10b981';
                    elReadiness.style.borderColor = 'rgba(16, 185, 129, 0.3)';
                } else {
                    elReadiness.innerHTML = `<i class="fas fa-hourglass-half"></i> ${summary.stage_badge || 'Стажировка: калибровка базы'}`;
                    elReadiness.style.background = 'rgba(245, 158, 11, 0.15)';
                    elReadiness.style.color = '#f59e0b';
                    elReadiness.style.borderColor = 'rgba(245, 158, 11, 0.3)';
                }
            }

            // 2. Render Interactive SVG Chart
            renderSvgTrendsChart(weeks, data.thresholds || {});

            // 3. Render Table
            renderTrendsTable(weeks);
        }

        function highlightMaturityPhase(gateScore, isGateOk) {
            const phases = [
                { id: 'training', active: gateScore < 70 },
                { id: 'calibration', active: gateScore >= 70 && gateScore < 85 },
                { id: 'pilot', active: gateScore >= 85 && gateScore < 95 },
                { id: 'prod', active: gateScore >= 95 }
            ];

            phases.forEach(p => {
                const card = document.getElementById(`phase-card-${p.id}`);
                const badge = document.getElementById(`phase-badge-${p.id}`);
                if (card) {
                    if (p.active) {
                        card.style.transform = 'scale(1.02)';
                        card.style.boxShadow = '0 0 12px rgba(255,255,255,0.15)';
                        card.style.borderColor = p.id === 'prod' ? '#10b981' : (p.id === 'pilot' ? '#38bdf8' : (p.id === 'calibration' ? '#f59e0b' : '#f43f5e'));
                    } else {
                        card.style.transform = 'none';
                        card.style.boxShadow = 'none';
                        card.style.borderColor = 'rgba(255,255,255,0.08)';
                    }
                }
                if (badge) {
                    badge.style.display = p.active ? 'inline-block' : 'none';
                }
            });
        }

        function renderSparkline(weeks) {
            const svg = document.getElementById('stat-q-sparkline');
            if (!svg || !weeks || weeks.length < 2) return;

            const W = 140;
            const H = 26;
            const padX = 6;
            const padY = 4;
            const stepX = (W - padX * 2) / (weeks.length - 1);

            const pts = weeks.map((w, i) => {
                const score = w.quality_gate_score || 0;
                // scale 40%..100%
                const y = H - padY - ((Math.max(40, Math.min(100, score)) - 40) / 60) * (H - padY * 2);
                return { x: padX + i * stepX, y: y };
            });

            let pathD = `M ${pts[0].x} ${pts[0].y}`;
            for (let i = 1; i < pts.length; i++) {
                const prev = pts[i - 1];
                const curr = pts[i];
                const cX = prev.x + (curr.x - prev.x) / 2;
                pathD += ` C ${cX} ${prev.y}, ${cX} ${curr.y}, ${curr.x} ${curr.y}`;
            }

            const lastPt = pts[pts.length - 1];

            svg.innerHTML = `
                <defs>
                    <linearGradient id="sparkGrad" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="0%" stop-color="#10b981" stop-opacity="0.3"/>
                        <stop offset="100%" stop-color="#10b981" stop-opacity="0.0"/>
                    </linearGradient>
                </defs>
                <path d="${pathD} L ${lastPt.x} ${H} L ${pts[0].x} ${H} Z" fill="url(#sparkGrad)" />
                <path d="${pathD}" fill="none" stroke="#10b981" stroke-width="2" stroke-linecap="round" />
                <circle cx="${lastPt.x}" cy="${lastPt.y}" r="3" fill="#10b981" stroke="#0f172a" stroke-width="1.5" />
            `;
        }

        function renderSvgTrendsChart(weeks, thresholds) {
            const svg = document.getElementById('qTrendSvg');
            if (!svg) return;

            const W = 800;
            const H = 280;
            const padL = 60;
            const padR = 60;
            const padT = 38;
            const padB = 42;
            const chartW = W - padL - padR;
            const chartH = H - padT - padB;

            const n = weeks.length;
            const stepX = chartW / (n > 1 ? (n - 1) : 1);

            // Scales
            // Left Y: 0% to 100%
            const getYPercent = (val) => padT + chartH - (Math.min(100, Math.max(0, val)) / 100) * chartH;
            
            // Right Y: Dataset size (0 to 500)
            const maxDs = 500;
            const getYDataset = (val) => padT + chartH - (Math.min(maxDs, Math.max(0, val)) / maxDs) * chartH;

            let svgContent = `
                <defs>
                    <linearGradient id="handoverGrad" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="0%" stop-color="#f43f5e" stop-opacity="0.3"/>
                        <stop offset="100%" stop-color="#f43f5e" stop-opacity="0.0"/>
                    </linearGradient>
                    <linearGradient id="gateGrad" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="0%" stop-color="#10b981" stop-opacity="0.25"/>
                        <stop offset="100%" stop-color="#10b981" stop-opacity="0.0"/>
                    </linearGradient>
                    <linearGradient id="barGrad" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="0%" stop-color="#fbbf24" stop-opacity="0.45"/>
                        <stop offset="100%" stop-color="#fbbf24" stop-opacity="0.1"/>
                    </linearGradient>
                </defs>
            `;

            // Grid Lines & Labels
            const gridPercents = [0, 25, 50, 75, 100];
            gridPercents.forEach(pct => {
                const y = getYPercent(pct);
                const dsVal = Math.round((pct / 100) * maxDs);
                svgContent += `
                    <line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="rgba(255,255,255,0.06)" stroke-dasharray="${pct === 0 ? 'none' : '3,3'}" />
                    <text x="${padL - 10}" y="${y + 4}" font-size="10" fill="#64748b" text-anchor="end">${pct}%</text>
                    <text x="${W - padR + 10}" y="${y + 4}" font-size="10" fill="#94a3b8" text-anchor="start">${dsVal}</text>
                `;
            });

            // Threshold Dashed Lines
            const yHandoverTarget = getYPercent(thresholds.handover_threshold_max || 10.0);
            svgContent += `
                <line x1="${padL}" y1="${yHandoverTarget}" x2="${W - padR}" y2="${yHandoverTarget}" stroke="#f43f5e" stroke-dasharray="5,4" stroke-opacity="0.4" stroke-width="1.5" />
                <text x="${W - padR - 8}" y="${yHandoverTarget - 5}" font-size="9" fill="#f43f5e" font-weight="600" text-anchor="end">Цель Handover &lt; 10%</text>
            `;

            const yGateTarget = getYPercent(thresholds.quality_gate_threshold_min || 85.0);
            svgContent += `
                <line x1="${padL}" y1="${yGateTarget}" x2="${W - padR}" y2="${yGateTarget}" stroke="#10b981" stroke-dasharray="5,4" stroke-opacity="0.5" stroke-width="1.5" />
                <text x="${padL + 10}" y="${yGateTarget - 5}" font-size="9" fill="#10b981" font-weight="600" text-anchor="start">Порог Quality Gate &ge; ${thresholds.quality_gate_threshold_min || 85}%</text>
            `;

            const yPillarTarget = getYPercent(thresholds.pillar_threshold_min || 80.0);
            svgContent += `
                <line x1="${padL}" y1="${yPillarTarget}" x2="${W - padR}" y2="${yPillarTarget}" stroke="#a78bfa" stroke-dasharray="4,3" stroke-opacity="0.4" stroke-width="1.2" />
                <text x="${W - padR - 8}" y="${yPillarTarget - 5}" font-size="9" fill="#a78bfa" font-weight="600" text-anchor="end">Мин. порог столпов &ge; 80%</text>
            `;

            // Helper function for smooth cubic bezier
            const getPathD = (pts) => {
                if (!pts.length) return '';
                let d = `M ${pts[0].x} ${pts[0].y}`;
                for (let i = 1; i < pts.length; i++) {
                    const prev = pts[i - 1];
                    const curr = pts[i];
                    const cp1x = prev.x + (curr.x - prev.x) / 2;
                    const cp2x = cp1x;
                    d += ` C ${cp1x} ${prev.y}, ${cp2x} ${curr.y}, ${curr.x} ${curr.y}`;
                }
                return d;
            };

            const isBreakdown = (qualityTrendMode === 'breakdown');

            if (!isBreakdown) {
                // РЕЖИМ 1: СВОДНЫЙ (Датасет столбики + Handover + Quality Gate)
                // Dataset Bars (Background)
                const barWidth = 32;
                weeks.forEach((w, i) => {
                    const x = padL + i * stepX;
                    const barH = ((w.dataset_size || 0) / maxDs) * chartH;
                    const barY = padT + chartH - barH;
                    svgContent += `
                        <rect x="${x - barWidth / 2}" y="${barY}" width="${barWidth}" height="${barH}" rx="4" fill="url(#barGrad)" stroke="#fbbf24" stroke-opacity="0.3" />
                        <text x="${x}" y="${barY - 6}" font-size="9" fill="#fbbf24" font-weight="600" text-anchor="middle">${w.dataset_size}</text>
                    `;
                });

                const handoverPoints = weeks.map((w, i) => ({ x: padL + i * stepX, y: getYPercent(w.handover_rate) }));
                const gatePoints = weeks.map((w, i) => ({ x: padL + i * stepX, y: getYPercent(w.quality_gate_score) }));

                const handoverPath = getPathD(handoverPoints);
                const gatePath = getPathD(gatePoints);

                // Area fill for Handover
                if (handoverPoints.length) {
                    const areaHandover = `${handoverPath} L ${handoverPoints[handoverPoints.length - 1].x} ${padT + chartH} L ${handoverPoints[0].x} ${padT + chartH} Z`;
                    svgContent += `<path d="${areaHandover}" fill="url(#handoverGrad)" />`;
                }

                // Draw Lines
                svgContent += `
                    <path d="${handoverPath}" fill="none" stroke="#f43f5e" stroke-width="3" stroke-linecap="round" />
                    <path d="${gatePath}" fill="none" stroke="#10b981" stroke-width="3.5" stroke-linecap="round" />
                `;

                // Interactive Dots
                weeks.forEach((w, i) => {
                    const x = padL + i * stepX;
                    const yH = getYPercent(w.handover_rate);
                    const yG = getYPercent(w.quality_gate_score);

                    svgContent += `
                        <circle cx="${x}" cy="${yH}" r="5" fill="#0f172a" stroke="#f43f5e" stroke-width="2.5" class="chart-dot" data-idx="${i}" style="cursor: pointer;" />
                        <circle cx="${x}" cy="${yG}" r="5.5" fill="#0f172a" stroke="#10b981" stroke-width="3" class="chart-dot" data-idx="${i}" style="cursor: pointer;" />
                    `;
                });
            } else {
                // РЕЖИМ 2: ДЕКОМПОЗИЦИЯ СЛОЕВ 3-PILLARS
                // Линии: Эвалы (синяя #38bdf8), Оценки (розовая #ec4899), Автономность (фиолетовая #a78bfa), Итоговый Gate (жирная зеленая #10b981)
                const evalsPoints = weeks.map((w, i) => ({ x: padL + i * stepX, y: getYPercent(w.evals_score || w.quality_gate_score) }));
                const opPoints = weeks.map((w, i) => ({ x: padL + i * stepX, y: getYPercent(w.operator_score || 50) }));
                const autPoints = weeks.map((w, i) => ({ x: padL + i * stepX, y: getYPercent(w.autonomy_score || (100 - w.handover_rate)) }));
                const gatePoints = weeks.map((w, i) => ({ x: padL + i * stepX, y: getYPercent(w.quality_gate_score) }));

                const evalsPath = getPathD(evalsPoints);
                const opPath = getPathD(opPoints);
                const autPath = getPathD(autPoints);
                const gatePath = getPathD(gatePoints);

                svgContent += `
                    <path d="${evalsPath}" fill="none" stroke="#38bdf8" stroke-width="2" stroke-dasharray="4,3" stroke-linecap="round" />
                    <path d="${opPath}" fill="none" stroke="#ec4899" stroke-width="2" stroke-dasharray="4,3" stroke-linecap="round" />
                    <path d="${autPath}" fill="none" stroke="#a78bfa" stroke-width="2" stroke-dasharray="4,3" stroke-linecap="round" />
                    <path d="${gatePath}" fill="none" stroke="#10b981" stroke-width="3.5" stroke-linecap="round" />
                `;

                weeks.forEach((w, i) => {
                    const x = padL + i * stepX;
                    const yE = getYPercent(w.evals_score || w.quality_gate_score);
                    const yO = getYPercent(w.operator_score || 50);
                    const yA = getYPercent(w.autonomy_score || (100 - w.handover_rate));
                    const yG = getYPercent(w.quality_gate_score);

                    svgContent += `
                        <circle cx="${x}" cy="${yE}" r="4" fill="#0f172a" stroke="#38bdf8" stroke-width="2" style="cursor: pointer;" />
                        <circle cx="${x}" cy="${yO}" r="4" fill="#0f172a" stroke="#ec4899" stroke-width="2" style="cursor: pointer;" />
                        <circle cx="${x}" cy="${yA}" r="4" fill="#0f172a" stroke="#a78bfa" stroke-width="2" style="cursor: pointer;" />
                        <circle cx="${x}" cy="${yG}" r="5.5" fill="#0f172a" stroke="#10b981" stroke-width="3" style="cursor: pointer;" />
                    `;
                });
            }

            // РЕЛИЗЫ & ВЕХИ (Milestone Flags) над каждой неделей
            weeks.forEach((w, i) => {
                const x = padL + i * stepX;
                const hasMilestone = Boolean(w.milestone);
                if (hasMilestone) {
                    svgContent += `
                        <line x1="${x}" y1="${padT - 6}" x2="${x}" y2="${padT + chartH}" stroke="#c084fc" stroke-dasharray="2,3" stroke-opacity="0.25" />
                        <g transform="translate(${x - 9}, ${padT - 26})" style="cursor: pointer;" title="${w.milestone}">
                            <rect x="0" y="0" width="18" height="18" rx="4" fill="#3b0764" stroke="#c084fc" stroke-width="1.2" />
                            <text x="9" y="13" font-size="11" text-anchor="middle" fill="#e9d5ff">🚩</text>
                        </g>
                    `;
                }

                // X Axis Label
                svgContent += `
                    <text x="${x}" y="${H - 14}" font-size="11" fill="#cbd5e1" font-weight="500" text-anchor="middle">${w.week_label}</text>
                `;
            });

            svg.innerHTML = svgContent;

            // Attach interactive tooltip handlers
            attachChartTooltips(weeks, padL, stepX, getYPercent);
        }

        function attachChartTooltips(weeks, padL, stepX, getYPercent) {
            const container = document.getElementById('qTrendChartContainer');
            const tooltip = document.getElementById('qChartTooltip');
            if (!container || !tooltip) return;

            container.onmousemove = (e) => {
                const rect = container.getBoundingClientRect();
                const mouseX = e.clientX - rect.left;
                const relX = (mouseX / rect.width) * 800;

                // Find closest week
                let closestIdx = 0;
                let minDist = 99999;
                weeks.forEach((w, i) => {
                    const ptX = padL + i * stepX;
                    const dist = Math.abs(relX - ptX);
                    if (dist < minDist) {
                        minDist = dist;
                        closestIdx = i;
                    }
                });

                if (minDist < 60) {
                    const w = weeks[closestIdx];
                    const prevW = closestIdx > 0 ? weeks[closestIdx - 1] : null;
                    const dScore = prevW ? roundDelta(w.quality_gate_score - prevW.quality_gate_score) : '+0.0%';
                    const dHandover = prevW ? roundDelta(w.handover_rate - prevW.handover_rate) : '+0.0%';

                    // Декомпозиция
                    const evScore = w.evals_score !== undefined ? w.evals_score : w.quality_gate_score;
                    const opScore = w.operator_score !== undefined ? w.operator_score : 50;
                    const autScore = w.autonomy_score !== undefined ? w.autonomy_score : Math.round(100 - w.handover_rate);

                    // Фаза
                    let phaseName = 'Обучение (Песочница)';
                    let phaseColor = '#f43f5e';
                    if (w.quality_gate_score >= 95) {
                        phaseName = 'Автономный прод 🛡️';
                        phaseColor = '#10b981';
                    } else if (w.quality_gate_score >= 85) {
                        phaseName = 'Пилотный запуск 🚀';
                        phaseColor = '#38bdf8';
                    } else if (w.quality_gate_score >= 70) {
                        phaseName = 'Калибровка базы ⏳';
                        phaseColor = '#f59e0b';
                    }

                    tooltip.style.display = 'block';
                    tooltip.innerHTML = `
                        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px; border-bottom: 1px solid rgba(255,255,255,0.08); padding-bottom: 4px;">
                            <span style="font-weight: 700; color: #a78bfa; font-size: 0.85rem;">
                                <i class="fas fa-calendar-week"></i> ${w.full_label}
                            </span>
                            <span style="font-size: 0.7rem; font-weight: 700; color: ${phaseColor}; background: rgba(255,255,255,0.08); padding: 1px 6px; border-radius: 4px;">
                                ${phaseName}
                            </span>
                        </div>

                        ${w.milestone ? `
                        <div style="background: rgba(192, 132, 252, 0.12); border: 1px solid rgba(192, 132, 252, 0.25); border-radius: 6px; padding: 3px 6px; margin-bottom: 6px; font-size: 0.72rem; color: #e9d5ff;">
                            🚩 <strong>Релиз:</strong> ${w.milestone}
                        </div>
                        ` : ''}

                        <div style="margin-bottom: 5px;">
                            <div style="display: flex; justify-content: space-between; align-items: baseline;">
                                <span style="font-weight: 700; color: #10b981; font-size: 0.85rem;">Composite Gate: ${w.quality_gate_score}%</span>
                                <span style="font-size: 0.72rem; color: ${dScore.startsWith('+') ? '#10b981' : '#f43f5e'}; font-weight: 700;">${dScore}</span>
                            </div>
                            <!-- Декомпозиция 3 pillars -->
                            <div style="margin-top: 3px; font-size: 0.72rem; color: #cbd5e1; line-height: 1.4; padding-left: 4px; border-left: 2px solid #10b981;">
                                <div>• 🧪 Эвалы (40%): <b>${evScore}%</b></div>
                                <div>• 👤 Оценки (40%): <b>${opScore}%</b></div>
                                <div>• 🛡️ Автономность (20%): <b>${autScore}%</b> <span style="color:#64748b;">(HO: ${w.handover_rate}%)</span></div>
                            </div>
                        </div>

                        <div style="display: grid; grid-template-columns: auto auto; gap: 3px 8px; margin-bottom: 5px; font-size: 0.73rem; border-top: 1px solid rgba(255,255,255,0.06); padding-top: 4px;">
                            <span style="color: #f43f5e;">• Handover Rate:</span>
                            <span style="font-weight: 700; color: #f43f5e; text-align: right;">${w.handover_rate}% (${w.handovers_count}/${w.total_dialogs})</span>
                            <span style="color: #fbbf24;">• Золотой датасет:</span>
                            <span style="font-weight: 700; color: #fbbf24; text-align: right;">${w.dataset_size} шт. (+${w.new_examples})</span>
                        </div>

                        <div style="font-size: 0.7rem; color: #94a3b8; line-height: 1.3; border-top: 1px solid rgba(255,255,255,0.06); padding-top: 4px;">
                            ${w.comment}
                        </div>
                    `;

                    // Dynamic positioning to prevent clipping on container edges
                    const targetX = (padL + closestIdx * stepX) / 800 * rect.width;
                    const tooltipWidth = tooltip.offsetWidth || 300;
                    let leftPos = targetX - tooltipWidth / 2;
                    if (leftPos + tooltipWidth > rect.width - 12) {
                        leftPos = rect.width - tooltipWidth - 12;
                    }
                    if (leftPos < 12) {
                        leftPos = 12;
                    }
                    tooltip.style.left = `${leftPos}px`;
                    tooltip.style.top = `12px`;
                } else {
                    tooltip.style.display = 'none';
                }
            };

            container.onmouseleave = () => {
                tooltip.style.display = 'none';
            };
        }

        function roundDelta(val) {
            const rounded = Math.round(val * 10) / 10;
            return rounded >= 0 ? `+${rounded}%` : `${rounded}%`;
        }

        function renderTrendsTable(weeks) {
            const tbody = document.getElementById('qualityTrendsTableBody');
            if (!tbody) return;

            tbody.innerHTML = weeks.map((w, idx) => {
                const handoverColor = w.handover_rate <= 10.0 ? '#10b981' : (w.handover_rate <= 20.0 ? '#f59e0b' : '#f43f5e');
                const gateColor = w.quality_gate_score >= 95.0 ? '#10b981' : (w.quality_gate_score >= 85.0 ? '#38bdf8' : '#f59e0b');
                const dsColor = w.dataset_size >= 500 ? '#10b981' : '#fbbf24';

                // Phase badge
                let phaseBadge = '<span style="display:inline-flex; align-items:center; gap:3px; padding:2px 7px; border-radius:6px; font-size:0.72rem; background:rgba(244,63,94,0.15); color:#f43f5e; font-weight:700;">🛑 Обучение</span>';
                if (w.quality_gate_score >= 95.0 && w.dataset_size >= 500) {
                    phaseBadge = '<span style="display:inline-flex; align-items:center; gap:3px; padding:2px 7px; border-radius:6px; font-size:0.72rem; background:rgba(16,185,129,0.15); color:#10b981; font-weight:700;">🛡️ Автономный прод</span>';
                } else if (w.quality_gate_score >= 85.0) {
                    phaseBadge = '<span style="display:inline-flex; align-items:center; gap:3px; padding:2px 7px; border-radius:6px; font-size:0.72rem; background:rgba(56,189,248,0.15); color:#38bdf8; font-weight:700;">🚀 Пилот</span>';
                } else if (w.quality_gate_score >= 70.0) {
                    phaseBadge = '<span style="display:inline-flex; align-items:center; gap:3px; padding:2px 7px; border-radius:6px; font-size:0.72rem; background:rgba(245,158,11,0.15); color:#f59e0b; font-weight:700;">⏳ Калибровка</span>';
                }

                const evScore = w.evals_score !== undefined ? w.evals_score : w.quality_gate_score;
                const opScore = w.operator_score !== undefined ? w.operator_score : 50;
                const autScore = w.autonomy_score !== undefined ? w.autonomy_score : Math.round(100 - w.handover_rate);

                return `
                    <tr style="border-bottom: 1px solid rgba(255,255,255,0.05); transition: background 0.15s ease;">
                        <td style="padding: 0.75rem 0.5rem; font-weight: 600; color: #f8fafc;">
                            ${w.full_label}
                            <div style="font-size: 0.72rem; color: #64748b;">${w.comment}</div>
                        </td>
                        <td style="padding: 0.75rem 0.5rem;">
                            <span style="font-weight: 700; color: ${dsColor};">${w.dataset_size}</span>
                            <span style="font-size: 0.75rem; color: #94a3b8;">(+${w.new_examples})</span>
                        </td>
                        <td style="padding: 0.75rem 0.5rem;">
                            <span style="font-weight: 700; color: ${handoverColor};">${w.handover_rate}%</span>
                            <div style="font-size: 0.72rem; color: #64748b;">${w.handovers_count} / ${w.total_dialogs} диалогов</div>
                        </td>
                        <td style="padding: 0.75rem 0.5rem;">
                            <div style="font-weight: 800; font-size: 0.95rem; color: ${gateColor};">${w.quality_gate_score}%</div>
                            <div style="font-size: 0.7rem; color: #94a3b8; display: flex; gap: 6px;">
                                <span style="color:#38bdf8;">🧪 ${evScore}%</span>
                                <span style="color:#ec4899;">👤 ${opScore}%</span>
                                <span style="color:#a78bfa;">🛡️ ${autScore}%</span>
                            </div>
                        </td>
                        <td style="padding: 0.75rem 0.5rem;">
                            ${phaseBadge}
                        </td>
                        <td style="padding: 0.75rem 0.5rem; color: #e2e8f0; font-size: 0.78rem;">
                            ${w.milestone ? `<span style="color: #c084fc; font-weight: 600;">🚩 ${w.milestone}</span>` : '<span style="color: #64748b;">—</span>'}
                        </td>
                    </tr>
                `;
            }).join('');
        }

        async function openEvolutionRoadmapModal() {
            const modal = document.getElementById('evolutionRoadmapModal');
            if (!modal) return;
            modal.classList.add('active');
            modal.style.display = 'flex';

            const updateSummary = (data) => {
                if (!data || !data.summary) return;
                const s = data.summary;
                const titleEl = document.getElementById('roadmapLiveStageTitle');
                const textEl = document.getElementById('roadmapLiveProgressText');
                const barEl = document.getElementById('roadmapProgressBar');
                if (titleEl) titleEl.textContent = `📍 Ваша текущая позиция: ${s.current_stage}`;
                if (textEl) textEl.textContent = `Накоплено: ${s.current_dataset_size} из 500 эталонов (${s.dataset_pct}%) • Handover: ${s.current_handover_rate}%`;
                if (barEl) barEl.style.width = `${Math.min(100, Math.max(5, s.dataset_pct))}%`;
            };

            if (qualityTrendsData && qualityTrendsData.summary) {
                updateSummary(qualityTrendsData);
            } else {
                try {
                    const biz = document.getElementById('qFilterBusiness')?.value || 'gladkaya';
                    const resTr = await fetch(`/api/quality/trends?business_type=${encodeURIComponent(biz)}`);
                    if (resTr.ok) {
                        qualityTrendsData = await resTr.json();
                        updateSummary(qualityTrendsData);
                    }
                } catch (err) {
                    console.warn('[EvolutionRoadmap] Failed to fetch trends:', err);
                }
            }
        }

        function closeEvolutionRoadmapModal() {
            const modal = document.getElementById('evolutionRoadmapModal');
            if (!modal) return;
            modal.classList.remove('active');
            modal.style.display = 'none';
        }

