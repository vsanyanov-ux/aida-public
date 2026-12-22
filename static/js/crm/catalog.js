/**
 * CRM Module: catalog.js
 * Extracted during architectural refactoring
 */

        // ====================================================================
        // UNIFIED CATALOG SUB-NAVIGATION (SERVICES VS COSMETICS)
        // ====================================================================
        function switchCatalogSubTab(tab) {
            const btnServices = document.getElementById('catalog-subtab-services');
            const btnCosmetics = document.getElementById('catalog-subtab-cosmetics');
            const viewServices = document.getElementById('catalog-view-services');
            const viewCosmetics = document.getElementById('catalog-view-cosmetics');

            if (btnServices) btnServices.classList.toggle('active', tab === 'services');
            if (btnCosmetics) btnCosmetics.classList.toggle('active', tab === 'cosmetics');

            if (viewServices) viewServices.style.display = tab === 'services' ? 'block' : 'none';
            if (viewCosmetics) viewCosmetics.style.display = tab === 'cosmetics' ? 'block' : 'none';

            if (tab === 'services') {
                fetchServices();
            } else if (tab === 'cosmetics') {
                fetchCosmeticsCatalog();
                fetchCosmeticsPurchases();
            }
        }

        // ====================================================================
        // SERVICES & PROCEDURES CATALOG LOGIC
        // ====================================================================
        let allServices = [];
        let activeServiceCategory = 'all';

        async function fetchServices() {
            try {
                const res = await fetch('/api/services');
                if (!res.ok) throw new Error('Ошибка сети при загрузке услуг');
                allServices = await res.json();
                renderServiceCategories();
                filterServices();
            } catch (err) {
                console.error(err);
                const grid = document.getElementById('servicesGrid');
                if (grid) grid.innerHTML = '<div style="grid-column: 1/-1; text-align: center; color: var(--accent-red); padding: 2.5rem;">Ошибка загрузки каталога услуг</div>';
            }
        }

        function renderServiceCategories() {
            const container = document.getElementById('servicesCategoryPills');
            if (!container) return;
            const categories = Array.from(new Set(allServices.map(s => s.category).filter(Boolean)));
            let html = `<button class="sub-tab ${activeServiceCategory === 'all' ? 'active' : ''}" onclick="filterServicesByCategory('all', this)">Все категории (${allServices.length})</button>`;
            categories.forEach(cat => {
                const count = allServices.filter(s => s.category === cat).length;
                html += `<button class="sub-tab ${activeServiceCategory === cat ? 'active' : ''}" onclick="filterServicesByCategory('${escapeJs(cat)}', this)">${escapeHtml(cat)} (${count})</button>`;
            });
            container.innerHTML = html;
        }

        function filterServicesByCategory(category, btn) {
            activeServiceCategory = category;
            document.querySelectorAll('#servicesCategoryPills .sub-tab').forEach(b => b.classList.remove('active'));
            if (btn) btn.classList.add('active');
            filterServices();
        }

        function filterServices() {
            const query = (document.getElementById('servicesSearchInput')?.value || '').toLowerCase().trim();
            let filtered = allServices || [];

            if (activeServiceCategory !== 'all') {
                filtered = filtered.filter(s => s.category === activeServiceCategory);
            }

            if (query) {
                filtered = filtered.filter(s => {
                    const name = (s.name || '').toLowerCase();
                    const desc = (s.description || '').toLowerCase();
                    const ind = (s.indications || '').toLowerCase();
                    const cat = (s.category || '').toLowerCase();
                    return name.includes(query) || desc.includes(query) || ind.includes(query) || cat.includes(query);
                });
            }

            renderServices(filtered);
        }

        function renderServices(list) {
            const grid = document.getElementById('servicesGrid');
            if (!grid) return;
            grid.innerHTML = '';

            if (!list || list.length === 0) {
                grid.innerHTML = '<div style="grid-column: 1/-1; text-align: center; color: var(--text-muted); padding: 3rem;">Услуги не найдены</div>';
                return;
            }

            list.forEach(s => {
                const card = document.createElement('div');
                card.className = 'catalog-card';
                const safeName = escapeHtml(s.name || 'Услуга');
                const safeCat = escapeHtml(s.category || 'Услуги');
                const safeDesc = escapeHtml(s.description || '');
                const safeInd = escapeHtml(s.indications || '');
                const safeContra = escapeHtml(s.contraindications || '');
                const priceMin = Number(s.price || 0).toLocaleString('ru-RU');
                const priceMax = (s.price_max && Number(s.price_max) > Number(s.price)) ? Number(s.price_max).toLocaleString('ru-RU') : null;
                const priceDisplay = priceMax ? `${priceMin} – ${priceMax} ₽` : `${priceMin} ₽`;
                const duration = s.duration_min || 60;
                const sId = s.id;

                card.innerHTML = `
                    <div>
                        <div class="catalog-card-header">
                            <div>
                                <span class="catalog-badge pink">${safeCat}</span>
                                <h3 class="catalog-card-title" style="margin-top: 0.4rem;">${safeName}</h3>
                            </div>
                            <span class="catalog-badge purple" style="font-size: 0.8rem;"><i class="far fa-clock"></i> ${duration} мин</span>
                        </div>
                        <div class="catalog-card-body">
                            ${safeDesc ? `<p class="catalog-card-desc">${safeDesc}</p>` : ''}
                            ${safeInd ? `<div style="font-size: 0.78rem; color: #cbd5e1; margin-bottom: 0.4rem;"><strong style="color: var(--accent-pink);">🎯 Показания:</strong> ${safeInd}</div>` : ''}
                            ${safeContra ? `<div style="font-size: 0.78rem; color: #fca5a5;"><strong style="color: #f87171;">⚠️ Противопоказания:</strong> ${safeContra}</div>` : ''}
                        </div>
                    </div>
                    <div class="catalog-card-footer">
                        <div class="catalog-price">${priceDisplay}</div>
                        <div style="display: flex; gap: 0.4rem; align-items: center;">
                            <button class="btn-primary" style="padding: 0.4rem 0.8rem; font-size: 0.82rem;" onclick="quickBookService('${escapeJs(s.name)}', ${s.price})">
                                <i class="fas fa-calendar-plus"></i> Записать
                            </button>
                            <button class="btn-action edit-srv-btn" style="padding: 0.4rem 0.6rem;" title="Редактировать">
                                <i class="fas fa-edit"></i>
                            </button>
                            <button class="btn-action cancel delete-srv-btn" style="padding: 0.4rem 0.6rem;" title="Удалить">
                                <i class="fas fa-trash-alt"></i>
                            </button>
                        </div>
                    </div>
                `;

                card.querySelector('.edit-srv-btn')?.addEventListener('click', () => openEditServiceModal(sId));
                card.querySelector('.delete-srv-btn')?.addEventListener('click', () => deleteService(sId, s.name));
                grid.appendChild(card);
            });
        }

        function quickBookService(serviceName, price) {
            openBookingModal({
                service: serviceName,
                amount: price
            });
        }

        function openAddServiceModal() {
            document.getElementById('serviceModalTitle').innerHTML = '<i class="fas fa-plus-circle" style="color: var(--accent-pink);"></i> Новая процедура';
            document.getElementById('serviceForm').reset();
            document.getElementById('srv_id').value = '';
            const srvPriceMax = document.getElementById('srv_price_max');
            if (srvPriceMax) srvPriceMax.value = '';
            document.getElementById('srv_duration').value = '60';
            document.getElementById('serviceModal').classList.add('active');
        }

        function openEditServiceModal(serviceId) {
            const s = allServices.find(item => item.id === serviceId);
            if (!s) return;
            document.getElementById('serviceModalTitle').innerHTML = '<i class="fas fa-edit" style="color: var(--accent-pink);"></i> Редактировать процедуру';
            document.getElementById('srv_id').value = s.id;
            document.getElementById('srv_name').value = s.name || '';
            document.getElementById('srv_category').value = s.category || '';
            document.getElementById('srv_price').value = s.price || 0;
            const srvPriceMax = document.getElementById('srv_price_max');
            if (srvPriceMax) srvPriceMax.value = s.price_max || '';
            document.getElementById('srv_duration').value = s.duration_min || 60;
            document.getElementById('srv_description').value = s.description || '';
            document.getElementById('srv_indications').value = s.indications || '';
            document.getElementById('srv_contraindications').value = s.contraindications || '';
            document.getElementById('serviceModal').classList.add('active');
        }

        function closeServiceModal() {
            document.getElementById('serviceModal').classList.remove('active');
        }

        async function handleSaveService(e) {
            e.preventDefault();
            const sId = document.getElementById('srv_id').value;
            const priceMaxVal = document.getElementById('srv_price_max')?.value;
            const payload = {
                name: document.getElementById('srv_name').value.trim(),
                category: document.getElementById('srv_category').value.trim(),
                price: parseFloat(document.getElementById('srv_price').value) || 0,
                price_max: priceMaxVal ? (parseFloat(priceMaxVal) || null) : null,
                duration_min: parseInt(document.getElementById('srv_duration').value) || 60,
                description: document.getElementById('srv_description').value.trim(),
                indications: document.getElementById('srv_indications').value.trim(),
                contraindications: document.getElementById('srv_contraindications').value.trim()
            };

            try {
                let res;
                if (sId) {
                    res = await fetch(`/api/services/${sId}`, {
                        method: 'PUT',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify(payload)
                    });
                } else {
                    res = await fetch('/api/services', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify(payload)
                    });
                }
                if (!res.ok) throw new Error('Ошибка при сохранении услуги');
                closeServiceModal();
                showToast('✅ Процедура успешно сохранена в каталоге!');
                await fetchServices();
            } catch (err) {
                console.error(err);
                alert('Не удалось сохранить услугу: ' + err.message);
            }
        }

        async function deleteService(serviceId, serviceName) {
            if (!confirm(`Вы действительно хотите удалить процедуру "${serviceName}" из каталога?`)) return;
            try {
                const res = await fetch(`/api/services/${serviceId}`, { method: 'DELETE' });
                if (!res.ok) throw new Error('Ошибка при удалении услуги');
                showToast('🗑️ Процедура удалена');
                await fetchServices();
            } catch (err) {
                console.error(err);
                alert('Ошибка при удалении: ' + err.message);
            }
        }


        // ====================================================================
        // COSMETICS SHOWCASE & REFILL TRACKER LOGIC
        // ====================================================================
        let allCosmeticsCatalog = [];
        let activeCosmeticBrand = 'all';
        let allCosmeticsPurchases = [];

        async function fetchCosmeticsCatalog() {
            try {
                const res = await fetch('/api/cosmetics/catalog');
                if (!res.ok) throw new Error('Ошибка при загрузке каталога косметики');
                allCosmeticsCatalog = await res.json();
                renderCosmeticsBrandFilters();
                filterCosmetics();
            } catch (err) {
                console.error(err);
                const grid = document.getElementById('cosmeticsGrid');
                if (grid) grid.innerHTML = '<div style="grid-column: 1/-1; text-align: center; color: var(--accent-red); padding: 2.5rem;">Ошибка загрузки каталога косметики</div>';
            }
        }

        function renderCosmeticsBrandFilters() {
            const container = document.getElementById('cosmeticsBrandFilters');
            if (!container) return;
            const brands = Array.from(new Set(allCosmeticsCatalog.map(c => c.brand).filter(Boolean)));
            let html = `<button class="filter-chip ${activeCosmeticBrand === 'all' ? 'active' : ''}" onclick="filterCosmeticsByBrand('all', this)">Все бренды</button>`;
            brands.forEach(b => {
                html += `<button class="filter-chip ${activeCosmeticBrand === b ? 'active' : ''}" onclick="filterCosmeticsByBrand('${escapeJs(b)}', this)">${escapeHtml(b)}</button>`;
            });
            container.innerHTML = html;
        }

        function filterCosmeticsByBrand(brand, btn) {
            activeCosmeticBrand = brand;
            document.querySelectorAll('#cosmeticsBrandFilters .filter-chip').forEach(b => b.classList.remove('active'));
            if (btn) btn.classList.add('active');
            filterCosmetics();
        }

        function filterCosmetics() {
            const query = (document.getElementById('cosmeticsSearchInput')?.value || '').toLowerCase().trim();
            let filtered = allCosmeticsCatalog || [];

            if (activeCosmeticBrand !== 'all') {
                filtered = filtered.filter(c => c.brand === activeCosmeticBrand);
            }

            if (query) {
                filtered = filtered.filter(c => {
                    const name = (c.name || '').toLowerCase();
                    const brand = (c.brand || '').toLowerCase();
                    const actives = (c.active_ingredients || '').toLowerCase();
                    const skins = (c.skin_types || '').toLowerCase();
                    const desc = (c.description || '').toLowerCase();
                    return name.includes(query) || brand.includes(query) || actives.includes(query) || skins.includes(query) || desc.includes(query);
                });
            }

            renderCosmeticsCatalog(filtered);
        }

        function renderCosmeticsCatalog(list) {
            const grid = document.getElementById('cosmeticsGrid');
            if (!grid) return;
            grid.innerHTML = '';

            if (!list || list.length === 0) {
                grid.innerHTML = '<div style="grid-column: 1/-1; text-align: center; color: var(--text-muted); padding: 3rem;">Косметика не найдена</div>';
                return;
            }

            list.forEach(item => {
                const card = document.createElement('div');
                card.className = 'catalog-card';
                const safeBrand = escapeHtml(item.brand || 'Бренд');
                const safeName = escapeHtml(item.name || 'Препарат');
                const safeType = item.product_type === 'serum' ? 'Сыворотка' : item.product_type === 'cleanser' ? 'Очищение' : item.product_type === 'toner' ? 'Тонер' : item.product_type === 'spf' ? 'SPF' : 'Крем';
                const safeVol = escapeHtml(item.volume || '');
                const safeActives = item.active_ingredients ? item.active_ingredients.split(',').map(a => a.trim()).filter(Boolean) : [];
                const safeSkins = item.skin_types ? item.skin_types.split(',').map(s => s.trim()).filter(Boolean) : [];
                const safeDesc = escapeHtml(item.description || '');
                const price = Number(item.price || 0).toLocaleString('ru-RU');
                const lifecycle = item.lifecycle_days || 45;
                const itemId = item.id;

                const safeImg = item.image_url ? escapeHtml(item.image_url) : '';

                card.innerHTML = `
                    <div>
                        ${safeImg ? `
                            <div style="text-align: center; margin-bottom: 0.75rem; background: rgba(0,0,0,0.2); border-radius: 8px; padding: 0.4rem; border: 1px solid var(--border-color); overflow: hidden;">
                                <img src="${safeImg}" alt="${safeName}" style="max-height: 140px; width: auto; max-width: 100%; object-fit: contain; border-radius: 6px; cursor: pointer; transition: transform 0.2s ease;" onmouseover="this.style.transform='scale(1.04)'" onmouseout="this.style.transform='scale(1)'" onclick="window.open('${safeImg}', '_blank')" title="Нажмите, чтобы открыть фото в полном размере">
                            </div>
                        ` : ''}
                        <div class="catalog-card-header">
                            <div>
                                <div class="catalog-card-brand">${safeBrand} ${safeVol ? `· ${safeVol}` : ''}</div>
                                <h3 class="catalog-card-title">${safeName}</h3>
                            </div>
                            <div style="display: flex; gap: 0.35rem; align-items: center; flex-wrap: wrap; justify-content: flex-end;">
                                <span class="catalog-badge cyan" title="Активные молекулярные связи формулы" style="background: rgba(56, 189, 248, 0.12); color: #38bdf8; border: 1px solid rgba(56, 189, 248, 0.25); font-size: 0.72rem; padding: 0.2rem 0.5rem; display: inline-flex; align-items: center;">
                                    <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round" style="display: inline-block; vertical-align: -1px; margin-right: 3px;">
                                        <circle cx="6" cy="6" r="3" fill="#38bdf8" fill-opacity="0.25"/>
                                        <circle cx="18" cy="6" r="3" fill="#38bdf8" fill-opacity="0.25"/>
                                        <circle cx="12" cy="18" r="3" fill="#38bdf8" fill-opacity="0.25"/>
                                        <line x1="8.7" y1="7.5" x2="15.3" y2="7.5"/>
                                        <line x1="7.5" y1="8.7" x2="10.5" y2="15.3"/>
                                        <line x1="16.5" y1="8.7" x2="13.5" y2="15.3"/>
                                    </svg>
                                    связи
                                </span>
                                <span class="catalog-badge purple">${safeType}</span>
                            </div>
                        </div>
                        <div class="catalog-card-body">
                            ${safeDesc ? `<p class="catalog-card-desc">${safeDesc}</p>` : ''}
                            ${safeActives.length > 0 ? `
                                <div class="tag-pills-row">
                                    ${safeActives.map(a => `<span class="tag-pill active-ing" title="Активная молекулярная связь"><svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" style="display: inline-block; vertical-align: -1px; margin-right: 3px; color: #38bdf8;"><circle cx="6" cy="6" r="2.8"/><circle cx="18" cy="6" r="2.8"/><circle cx="12" cy="18" r="2.8"/><line x1="8.7" y1="7.5" x2="15.3" y2="7.5"/><line x1="7.5" y1="8.7" x2="10.5" y2="15.3"/><line x1="16.5" y1="8.7" x2="13.5" y2="15.3"/></svg>${escapeHtml(a)}</span>`).join('')}
                                </div>
                            ` : ''}
                            ${safeSkins.length > 0 ? `
                                <div class="tag-pills-row" style="margin-top: 0.35rem;">
                                    ${safeSkins.map(s => `<span class="tag-pill skin-concern" title="Связь с типом кожи / протоколом"><i class="fa-solid fa-circle-nodes" style="color: #34d399; margin-right: 3px; font-size: 0.7rem;"></i>${escapeHtml(s)}</span>`).join('')}
                                </div>
                            ` : ''}
                        </div>
                    </div>
                    <div class="catalog-card-footer">
                        <div>
                            <div class="catalog-price">${price} ₽</div>
                            <div style="font-size: 0.72rem; color: var(--text-muted);"><i class="fas fa-hourglass-half"></i> Ресурс: ~${lifecycle} дн.</div>
                        </div>
                        <div style="display: flex; gap: 0.4rem; align-items: center;">
                            <button class="btn-primary" style="background: linear-gradient(135deg, var(--accent-purple), #6366f1); padding: 0.4rem 0.8rem; font-size: 0.82rem;" onclick="openSellCosmeticModal('${escapeJs(item.name)}', ${item.price}, '${escapeJs(item.product_type || 'cream')}', ${lifecycle})">
                                <i class="fas fa-shopping-bag"></i> Продать
                            </button>
                            <button class="btn-action edit-ci-btn" style="padding: 0.4rem 0.6rem;" title="Редактировать">
                                <i class="fas fa-edit"></i>
                            </button>
                            <button class="btn-action cancel delete-ci-btn" style="padding: 0.4rem 0.6rem;" title="Удалить">
                                <i class="fas fa-trash-alt"></i>
                            </button>
                        </div>
                    </div>
                `;

                card.querySelector('.edit-ci-btn')?.addEventListener('click', () => openEditCosmeticModal(itemId));
                card.querySelector('.delete-ci-btn')?.addEventListener('click', () => deleteCosmeticItem(itemId, item.name));
                grid.appendChild(card);
            });
        }

        function switchCosmeticsSubTab(tab) {
            document.getElementById('cosm-tab-showcase').classList.toggle('active', tab === 'showcase');
            document.getElementById('cosm-tab-refills').classList.toggle('active', tab === 'refills');
            document.getElementById('cosm-view-showcase').style.display = tab === 'showcase' ? 'block' : 'none';
            document.getElementById('cosm-view-refills').style.display = tab === 'refills' ? 'block' : 'none';
            if (tab === 'refills') fetchCosmeticsPurchases();
        }

        async function fetchCosmeticsPurchases() {
            try {
                const res = await fetch('/api/cosmetics/purchases');
                if (!res.ok) throw new Error('Ошибка загрузки покупок');
                allCosmeticsPurchases = await res.json();
                renderCosmeticsRefills();
            } catch (err) {
                console.error(err);
                const tbody = document.getElementById('cosmeticsRefillTbody');
                if (tbody) tbody.innerHTML = '<tr><td colspan="7" style="text-align: center; color: var(--accent-red); padding: 2rem;">Ошибка загрузки журнала расхода</td></tr>';
            }
        }

        function renderCosmeticsRefills() {
            const tbody = document.getElementById('cosmeticsRefillTbody');
            if (!tbody) return;
            tbody.innerHTML = '';

            if (!allCosmeticsPurchases || allCosmeticsPurchases.length === 0) {
                tbody.innerHTML = '<tr><td colspan="7" style="text-align: center; color: var(--text-muted); padding: 2.5rem;">Покупок косметики пока не зафиксировано</td></tr>';
                return;
            }

            allCosmeticsPurchases.forEach((p, idx) => {
                const tr = document.createElement('tr');
                const percent = Math.min(100, Math.max(0, p.percent_used || 0));
                const daysLeft = p.days_left !== undefined ? p.days_left : 0;
                const daysPassed = p.days_passed !== undefined ? p.days_passed : 0;
                const lifecycle = p.lifecycle_days || 45;
                const isDue = p.is_due;
                const barColor = percent >= 90 ? 'var(--accent-red)' : percent >= 70 ? 'var(--accent-yellow)' : 'var(--accent-green)';
                const statusBadge = isDue 
                    ? '<span class="catalog-badge pink"><i class="fas fa-bell"></i> Пора пополнить!</span>' 
                    : percent >= 70 
                    ? '<span class="catalog-badge yellow"><i class="fas fa-hourglass-half"></i> Заканчивается</span>' 
                    : '<span class="catalog-badge green"><i class="fas fa-check"></i> Используется</span>';

                tr.innerHTML = `
                    <td>#${p.id}</td>
                    <td>
                        <div style="font-weight: 600; color: #ffffff;">${escapeHtml(p.client_name || 'Клиент')}</div>
                        <div style="font-size: 0.8rem; color: var(--text-muted);"><code>${escapeHtml(p.client_phone || '—')}</code></div>
                    </td>
                    <td>
                        <div style="font-weight: 500; color: #f8fafc;">${escapeHtml(p.product_name || 'Препарат')}</div>
                        <div style="font-size: 0.78rem; color: var(--text-muted);">${Number(p.price || 0).toLocaleString('ru-RU')} ₽</div>
                    </td>
                    <td>${escapeHtml(p.purchase_date || '—')}</td>
                    <td>
                        <div style="display: flex; justify-content: space-between; font-size: 0.78rem; color: var(--text-muted);">
                            <span>${daysPassed} из ${lifecycle} дн.</span>
                            <span style="font-weight: 600; color: ${barColor};">${daysLeft > 0 ? `Осталось ${daysLeft} дн.` : 'Закончился'}</span>
                        </div>
                        <div class="progress-bar-container">
                            <div class="progress-bar-fill" style="width: ${percent}%; background: ${barColor};"></div>
                        </div>
                    </td>
                    <td style="text-align: center;">${statusBadge}</td>
                    <td style="text-align: right;">
                        <button class="btn-action cancel" style="padding: 0.35rem 0.65rem;" onclick="deleteCosmeticsPurchase(${p.id})">
                            <i class="fas fa-trash-alt"></i>
                        </button>
                    </td>
                `;
                tbody.appendChild(tr);
            });
        }

        function openAddCosmeticModal() {
            document.getElementById('cosmeticItemModalTitle').innerHTML = '<i class="fas fa-plus-circle" style="color: var(--accent-purple);"></i> Новое косметическое средство';
            document.getElementById('cosmeticItemForm').reset();
            document.getElementById('ci_id').value = '';
            document.getElementById('ci_lifecycle').value = '45';
            document.getElementById('ci_image_url').value = '';
            document.getElementById('cosmeticItemModal').classList.add('active');
        }

        function openEditCosmeticModal(itemId) {
            const item = allCosmeticsCatalog.find(c => c.id === itemId);
            if (!item) return;
            document.getElementById('cosmeticItemModalTitle').innerHTML = '<i class="fas fa-edit" style="color: var(--accent-purple);"></i> Редактировать средство';
            document.getElementById('ci_id').value = item.id;
            document.getElementById('ci_brand').value = item.brand || '';
            document.getElementById('ci_type').value = item.product_type || 'cream';
            document.getElementById('ci_name').value = item.name || '';
            document.getElementById('ci_volume').value = item.volume || '';
            document.getElementById('ci_price').value = item.price || 0;
            document.getElementById('ci_lifecycle').value = item.lifecycle_days || 45;
            document.getElementById('ci_active_ingredients').value = item.active_ingredients || '';
            document.getElementById('ci_skin_types').value = item.skin_types || '';
            document.getElementById('ci_image_url').value = item.image_url || '';
            document.getElementById('ci_description').value = item.description || '';
            document.getElementById('cosmeticItemModal').classList.add('active');
        }

        function closeCosmeticItemModal() {
            document.getElementById('cosmeticItemModal').classList.remove('active');
        }

        async function handleSaveCosmeticItem(e) {
            e.preventDefault();
            const itemId = document.getElementById('ci_id').value;
            const payload = {
                brand: document.getElementById('ci_brand').value.trim(),
                product_type: document.getElementById('ci_type').value,
                name: document.getElementById('ci_name').value.trim(),
                volume: document.getElementById('ci_volume').value.trim(),
                price: parseFloat(document.getElementById('ci_price').value) || 0,
                lifecycle_days: parseInt(document.getElementById('ci_lifecycle').value) || 45,
                active_ingredients: document.getElementById('ci_active_ingredients').value.trim(),
                skin_types: document.getElementById('ci_skin_types').value.trim(),
                image_url: document.getElementById('ci_image_url').value.trim(),
                description: document.getElementById('ci_description').value.trim()
            };

            try {
                let res;
                if (itemId) {
                    res = await fetch(`/api/cosmetics/catalog/${itemId}`, {
                        method: 'PUT',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify(payload)
                    });
                } else {
                    res = await fetch('/api/cosmetics/catalog', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify(payload)
                    });
                }
                if (!res.ok) throw new Error('Ошибка при сохранении средства');
                closeCosmeticItemModal();
                showToast('✅ Средство успешно сохранено в каталоге!');
                await fetchCosmeticsCatalog();
            } catch (err) {
                console.error(err);
                alert('Не удалось сохранить средство: ' + err.message);
            }
        }

        function triggerCosmeticsExcelUpload() {
            const input = document.getElementById('cosmeticsExcelFileInput');
            if (input) {
                input.value = '';
                input.click();
            }
        }

        async function handleCosmeticsExcelSelected(event) {
            const file = event.target.files && event.target.files[0];
            if (!file) return;

            showToast(`⏳ Загрузка и импорт таблицы ${file.name}...`);
            const formData = new FormData();
            formData.append('file', file);

            try {
                const res = await fetch('/api/cosmetics/upload-excel', {
                    method: 'POST',
                    body: formData
                });
                const data = await res.json();
                if (!res.ok) {
                    throw new Error(data.detail || 'Ошибка загрузки Excel');
                }
                showToast(`✅ ${data.message || 'Каталог успешно обновлен из Excel!'}`);
                await fetchCosmeticsCatalog();
            } catch (err) {
                console.error(err);
                alert('Ошибка импорта из Excel: ' + err.message);
            }
        }

        async function deleteCosmeticItem(itemId, itemName) {
            if (!confirm(`Вы действительно хотите удалить препарат "${itemName}" из каталога?`)) return;
            try {
                const res = await fetch(`/api/cosmetics/catalog/${itemId}`, { method: 'DELETE' });
                if (!res.ok) throw new Error('Ошибка при удалении товара');
                showToast('🗑️ Препарат удален из каталога');
                await fetchCosmeticsCatalog();
            } catch (err) {
                console.error(err);
                alert('Ошибка при удалении: ' + err.message);
            }
        }

        function openSellCosmeticModal(prodName, prodPrice, prodType, lifecycle) {
            document.getElementById('sellCosmeticForm').reset();
            document.getElementById('sc_client_id').value = '';
            document.getElementById('sc_product_name').value = prodName || '';
            document.getElementById('sc_price').value = prodPrice || '';
            document.getElementById('sc_lifecycle').value = lifecycle || 45;
            document.getElementById('sc_date').value = new Date().toISOString().split('T')[0];

            // Fill datalist
            const datalist = document.getElementById('sellClientsDatalist');
            if (datalist && allFullClients) {
                datalist.innerHTML = allFullClients.map(c => `<option value="${escapeHtml(c.name)}">${escapeHtml(c.phone || '')}</option>`).join('');
            }
            document.getElementById('sellCosmeticModal').classList.add('active');
        }

        function autoFillSellClientPhone(clientName) {
            if (!allFullClients || !clientName) return;
            const match = allFullClients.find(c => (c.name || '').toLowerCase() === clientName.toLowerCase().trim());
            if (match) {
                document.getElementById('sc_client_phone').value = match.phone || '';
                document.getElementById('sc_client_id').value = match.id || '';
            }
        }

        function closeSellCosmeticModal() {
            document.getElementById('sellCosmeticModal').classList.remove('active');
        }

        async function handleSellCosmeticSubmit(e) {
            e.preventDefault();
            const payload = {
                client_id: parseInt(document.getElementById('sc_client_id').value) || null,
                client_name: document.getElementById('sc_client_name').value.trim(),
                client_phone: document.getElementById('sc_client_phone').value.trim(),
                product_name: document.getElementById('sc_product_name').value.trim(),
                price: parseFloat(document.getElementById('sc_price').value) || 0,
                lifecycle_days: parseInt(document.getElementById('sc_lifecycle').value) || 45,
                purchase_date: document.getElementById('sc_date').value
            };

            try {
                const res = await fetch('/api/cosmetics/sell', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payload)
                });
                if (!res.ok) throw new Error('Ошибка при оформлении продажи');
                closeSellCosmeticModal();
                showToast('🛍️ Продажа зафиксирована, таймер расхода запущен!');
                await fetchCosmeticsPurchases();
                if (current360ClientCardData && current360ClientCardData.client && current360ClientCardData.client.id === payload.client_id) {
                    openClientCard360Modal(payload.client_id);
                }
            } catch (err) {
                console.error(err);
                alert('Не удалось оформить продажу: ' + err.message);
            }
        }

        async function deleteCosmeticsPurchase(purchaseId) {
            if (!confirm('Удалить эту запись о покупке?')) return;
            try {
                const res = await fetch(`/api/cosmetics/purchases/${purchaseId}`, { method: 'DELETE' });
                if (!res.ok) throw new Error('Ошибка при удалении');
                showToast('🗑️ Запись о покупке удалена');
                await fetchCosmeticsPurchases();
                if (current360ClientCardData && current360ClientCardData.client) {
                    openClientCard360Modal(current360ClientCardData.client.id);
                }
            } catch (err) {
                console.error(err);
                alert('Ошибка при удалении: ' + err.message);
            }
        }


