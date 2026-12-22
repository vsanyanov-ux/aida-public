/**
 * CRM Module: core.js
 * Extracted during architectural refactoring
 */

        // Global States
        let allBookings = [];
        let allReactivationClients = [];
        let filteredReactivationClients = [];
        let selectedBroadcastPhones = new Set();
        let allFullClients = [];
        let activeBookingTab = 'all';
        let activeReactivationFilter = 'all';
        let selectedClientPhone = null;
        let selectedClientName = null;
        let selectedClientDraft = '';
        let bookingToDeleteId = null;
        let chatPollIntervalId = null;
        let campaignPollIntervalId = null;
        let reactivatorTabPollIntervalId = null;
        let whatsAppStatusIntervalId = null;
        let maxStatusIntervalId = null;
        let isAiPaused = false;

        // Calendar Specific States
        let activeBookingsViewMode = 'list'; // 'list' or 'calendar'
        let currentCalView = 'month'; // 'month', 'week', 'day'
        let currentCalDate = new Date();
        let currentCalFilter = 'all'; // 'all', 'new', 'confirmed', 'completed'
        let selectedDetailsBookingId = null;

        const RU_MONTHS = ['января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря'];
        const RU_MONTHS_NAMES = ['Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь', 'Июль', 'Август', 'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь'];
        const RU_WEEKDAYS = ['Понедельник', 'Вторник', 'Среда', 'Четверг', 'Пятница', 'Суббота', 'Воскресенье'];
        const RU_WEEKDAYS_SHORT = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'];

        function stopAllPolling() {
            if (chatPollIntervalId) { clearInterval(chatPollIntervalId); chatPollIntervalId = null; }
            if (campaignPollIntervalId) { clearInterval(campaignPollIntervalId); campaignPollIntervalId = null; }
            if (reactivatorTabPollIntervalId) { clearInterval(reactivatorTabPollIntervalId); reactivatorTabPollIntervalId = null; }
            if (whatsAppStatusIntervalId) { clearInterval(whatsAppStatusIntervalId); whatsAppStatusIntervalId = null; }
            if (maxStatusIntervalId) { clearInterval(maxStatusIntervalId); maxStatusIntervalId = null; }
        }

        // Global Toast Notification Helper
        function showToast(message, type = 'info') {
            let container = document.getElementById('crm-toast-container');
            if (!container) {
                container = document.createElement('div');
                container.id = 'crm-toast-container';
                container.className = 'crm-toast-container';
                document.body.appendChild(container);
            }
            const toast = document.createElement('div');
            toast.className = `crm-toast alert-toast ${type === 'error' ? 'error' : ''}`;
            
            let icon = '';
            if (!message.includes('✨') && !message.includes('🌟') && !message.includes('✅') && !message.includes('🗑️') && !message.includes('🛍️') && !message.includes('📥')) {
                icon = type === 'error' ? '<i class="fa-solid fa-circle-exclamation" style="color: #ef4444;"></i> ' : '<i class="fa-solid fa-circle-check" style="color: #10b981;"></i> ';
            }
            toast.innerHTML = `${icon}<span>${message}</span>`;
            container.appendChild(toast);
            
            setTimeout(() => {
                toast.style.opacity = '0';
                toast.style.transform = 'translateY(-10px)';
                setTimeout(() => {
                    toast.remove();
                    if (container.children.length === 0) {
                        container.remove();
                    }
                }, 300);
            }, 3000);
        }

        function _getCookie(name) {
            const match = document.cookie.match(new RegExp('(^|; )' + name + '=([^;]*)'));
            return match ? decodeURIComponent(match[2]) : null;
        }

        // Global Fetch Interceptor for Auth 401 & CSRF Protection
        const originalFetch = window.fetch;
        window.fetch = async function(resource, init = {}) {
            const method = (init.method || 'GET').toUpperCase();
            if (!['GET', 'HEAD', 'OPTIONS'].includes(method)) {
                const csrf = _getCookie('csrf_token');
                if (csrf) {
                    if (init.headers instanceof Headers) {
                        if (!init.headers.has('X-CSRF-Token')) {
                            init.headers.set('X-CSRF-Token', csrf);
                        }
                    } else if (Array.isArray(init.headers)) {
                        const hasHeader = init.headers.some(h => (h[0] || '').toLowerCase() === 'x-csrf-token');
                        if (!hasHeader) init.headers.push(['X-CSRF-Token', csrf]);
                    } else {
                        init.headers = init.headers || {};
                        if (!init.headers['X-CSRF-Token'] && !init.headers['x-csrf-token']) {
                            init.headers['X-CSRF-Token'] = csrf;
                        }
                    }
                }
            }
            const response = await originalFetch.call(this, resource, init);
            if (response.status === 401) {
                const url = resource ? resource.toString() : '';
                if (!url.includes('/api/auth/check') && !url.includes('/api/auth/login')) {
                    showLoginModal();
                }
            }
            return response;
        };

        let currentTenantUser = null;

        function _resolveClientUiConfig(user) {
            const cfg = user?.ui_config;
            if (cfg && Array.isArray(cfg.allowed_tabs)) {
                return {
                    slug: String(cfg.slug || user?.business_type || 'gladkaya').toLowerCase(),
                    displayName: cfg.display_name || user?.full_name || 'Личный кабинет',
                    subtitle: cfg.subtitle || 'Изолированный личный кабинет',
                    primaryChannel: String(cfg.primary_channel || 'whatsapp').toLowerCase(),
                    allowedTabs: cfg.allowed_tabs,
                    defaultTab: cfg.default_tab || cfg.allowed_tabs[0] || 'bookings',
                    clientsLabel: cfg.clients_label || 'База клиентов',
                    showTelegramSettings: Boolean(cfg.show_telegram_settings),
                    showMaxBotSettings: true,
                    showMaxPersonalSettings: true,
                    showWhatsapp: Boolean(cfg.show_whatsapp !== undefined ? cfg.show_whatsapp : (cfg.primary_channel === 'whatsapp')),
                };
            }
            const fullName = (user?.full_name || '').toLowerCase();
            const username = (user?.username || '').toLowerCase();
            const bType = (user?.business_type || '').toLowerCase();
            const isTest = bType === 'test' ||
                           username === 'test' ||
                           username.startsWith('test_') ||
                           username.includes('alexandra');
            if (isTest) {
                return {
                    slug: 'test',
                    displayName: 'MAX • Тест-кабинет',
                    subtitle: 'Репетиция: Косметолог Александра',
                    primaryChannel: 'max_personal',
                    allowedTabs: ['bookings', 'catalog', 'clients', 'reactivator', 'kb'],
                    defaultTab: 'catalog',
                    clientsLabel: 'База клиентов',
                    showTelegramSettings: false,
                    showMaxBotSettings: true,
                    showMaxPersonalSettings: true,
                    showWhatsapp: false,
                };
            }
            const isForma = bType === 'forma' ||
                            username.includes('forma') ||
                            username.includes('potapova') ||
                            fullName.includes('форма') ||
                            fullName.includes('потапова') ||
                            user?.user_id === 3 ||
                            user?.id === 3;
            if (isForma) {
                return {
                    slug: 'forma',
                    displayName: 'Центр «Форма»',
                    subtitle: 'Реактивация базы & Клиенты',
                    primaryChannel: 'whatsapp',
                    allowedTabs: ['reactivator', 'clients', 'kb'],
                    defaultTab: 'reactivator',
                    clientsLabel: 'База клиентов 360°',
                    showTelegramSettings: false,
                    showMaxBotSettings: true,
                    showMaxPersonalSettings: true,
                    showWhatsapp: true,
                };
            }
            return {
                slug: bType || 'gladkaya',
                displayName: 'AIDA • RSI Platform',
                subtitle: 'ИИ-экосистема бьюти-бизнеса',
                primaryChannel: 'whatsapp',
                allowedTabs: ['bookings', 'catalog', 'clients', 'reactivator', 'telephony', 'kb', 'analytics', 'quality', 'models'],
                defaultTab: 'bookings',
                clientsLabel: 'База клиентов 360°',
                showTelegramSettings: false,
                showMaxBotSettings: true,
                showMaxPersonalSettings: true,
                showWhatsapp: true,
            };
        }

        function _getTenantIdentityKey(user) {
            if (!user) return null;
            return String(user.business_type || user.username || _resolveClientUiConfig(user).slug || '').toLowerCase() || null;
        }

        function applyTenantUI(user) {
            const prevTenantKey = _getTenantIdentityKey(currentTenantUser);
            const nextTenantKey = _getTenantIdentityKey(user);
            currentTenantUser = user;
            window.currentUser = user;

            if (prevTenantKey !== nextTenantKey) {
                if (typeof resetCampaignTerminal === 'function') {
                    resetCampaignTerminal();
                }
                if (typeof selectedBroadcastPhones !== 'undefined' && selectedBroadcastPhones.clear) {
                    selectedBroadcastPhones.clear();
                }
                if (typeof updateBroadcastSelectionUI === 'function') {
                    updateBroadcastSelectionUI();
                }
            }

            const masterNameEl = document.getElementById('master-name-text');
            if (masterNameEl && user) {
                masterNameEl.textContent = user.full_name || user.username || 'Мастер';
            }

            const ui = _resolveClientUiConfig(user);

            // Очищаем предыдущие классы тенанта и канала на body
            Array.from(document.body.classList).forEach(cls => {
                if (cls.startsWith('tenant-') || cls.startsWith('channel-') || cls === 'has-dedicated-tg' || cls === 'has-max-personal') {
                    document.body.classList.remove(cls);
                }
            });
            document.body.classList.add(`tenant-${ui.slug}`);
            document.body.classList.add(`channel-${ui.primaryChannel.replace(/_/g, '-')}`);
            if (ui.showTelegramSettings) {
                document.body.classList.add('has-dedicated-tg');
            }
            if (ui.primaryChannel === 'max_personal' || ui.showMaxPersonalSettings) {
                document.body.classList.add('has-max-personal');
            }

            // Управление правами администратора и видимостью Live Pilot Cockpit
            const isAdmin = user && (((user.role || '').toLowerCase() === 'admin') || ((user.username || '').toLowerCase() === 'admin'));
            const reactivatorLabel = document.getElementById('nav-reactivator-label');
            const reactivatorIcon = document.getElementById('nav-reactivator-icon') || document.querySelector('#nav-reactivator i');
            if (isAdmin) {
                document.body.classList.add('is-admin');
                document.body.classList.remove('is-non-admin');
                if (reactivatorLabel) reactivatorLabel.textContent = 'Диалоги & Cockpit';
                if (reactivatorIcon) {
                    reactivatorIcon.className = 'fas fa-comments';
                    reactivatorIcon.style.color = '#a78bfa';
                }
            } else {
                document.body.classList.add('is-non-admin');
                document.body.classList.remove('is-admin');
                if (reactivatorLabel) reactivatorLabel.textContent = 'Рассылки';
                if (reactivatorIcon) {
                    reactivatorIcon.className = 'fas fa-rocket';
                    reactivatorIcon.style.color = '';
                }
            }

            const allTabIds = ['bookings', 'catalog', 'services', 'cosmetics', 'clients', 'reactivator', 'telephony', 'kb', 'analytics', 'quality', 'models'];
            allTabIds.forEach(tab => {
                const navEl = document.getElementById(`nav-${tab}`);
                if (!navEl) return;
                if (ui.allowedTabs.includes(tab)) {
                    navEl.style.display = '';
                } else {
                    navEl.style.setProperty('display', 'none', 'important');
                }
            });

            const navTitleAnalytics = document.getElementById('nav-title-analytics');
            const showAiSection = ['analytics', 'quality', 'models'].some(t => ui.allowedTabs.includes(t));
            if (navTitleAnalytics) {
                if (showAiSection) navTitleAnalytics.style.display = '';
                else navTitleAnalytics.style.setProperty('display', 'none', 'important');
            }

            const btnTopBooking = document.getElementById('btn-top-new-booking');
            if (btnTopBooking) {
                if (ui.allowedTabs.includes('bookings')) btnTopBooking.style.display = '';
                else btnTopBooking.style.setProperty('display', 'none', 'important');
            }

            const navClientsSpan = document.querySelector('#nav-clients span');
            if (navClientsSpan) {
                navClientsSpan.textContent = ui.clientsLabel;
            }

            const waStatusPill = document.getElementById('wa-status-pill');
            const waAlertsPill = document.getElementById('wa-alerts-pill');
            const maxStatusPill = document.getElementById('max-status-pill');
            const maxBotPill = document.getElementById('maxbot-pill');
            const maxBotAlertsPill = document.getElementById('maxbot-alerts-pill');
            const tgBotPill = document.getElementById('tg-bot-pill');

            // ЕДИНЫЙ СТАНДАРТ: Две основные плашки MAX отображаются во ВСЕХ кабинетах
            if (maxStatusPill) {
                maxStatusPill.style.setProperty('display', 'inline-flex', 'important');
            }
            if (maxBotPill) {
                maxBotPill.style.setProperty('display', 'inline-flex', 'important');
            }

            // WhatsApp отображается ДИНАМИЧЕСКИ: только если он включен/настроен для кабинета
            const showWhatsapp = Boolean(ui.showWhatsapp);
            if (waStatusPill) {
                if (showWhatsapp) {
                    waStatusPill.style.display = '';
                } else {
                    waStatusPill.style.setProperty('display', 'none', 'important');
                }
            }

            // Устаревшие кнопки алертов удалены из шапки (перенесены в Настройки сайдбара)
            if (waAlertsPill) waAlertsPill.style.setProperty('display', 'none', 'important');
            if (maxBotAlertsPill) maxBotAlertsPill.style.setProperty('display', 'none', 'important');
            if (tgBotPill) tgBotPill.style.setProperty('display', 'none', 'important');

            const titleEl = document.querySelector('.logo-text h1');
            if (titleEl) titleEl.textContent = ui.displayName;
            const subEl = document.querySelector('.logo-text p');
            if (subEl) subEl.textContent = ui.subtitle;

            applyReactivatorChannelLabels(ui.primaryChannel);

            const activeTab = document.querySelector('.main-nav-tab.active');
            const activeName = activeTab ? activeTab.id.replace('nav-', '') : '';
            if (!activeName || !ui.allowedTabs.includes(activeName)) {
                switchMainTab(ui.defaultTab);
            }
        }

        function applyReactivatorChannelLabels(channelOrFlag) {
            const isMax = typeof channelOrFlag === 'string'
                ? (channelOrFlag === 'max_personal' || channelOrFlag === 'maxbot')
                : Boolean(channelOrFlag);
            const headerEl = document.querySelector('.campaign-panel-header h2');
            if (headerEl) {
                headerEl.innerHTML = '<i class="fas fa-paper-plane" style="color: var(--accent-purple-light);"></i> Пульт рассылки и реактивации';
            }
            const launchBtn = document.getElementById('btn-launch-campaign');
            if (launchBtn) {
                const badgeEl = document.getElementById('launchBtnCountBadge');
                const badgeOuter = badgeEl ? badgeEl.outerHTML : '<span id="launchBtnCountBadge" style="display: none; margin-left: 6px; background: rgba(255,255,255,0.25); padding: 2px 7px; border-radius: 10px; font-size: 0.8em; font-weight: 700;">0</span>';
                launchBtn.innerHTML = `<i class="fas fa-paper-plane"></i> Запустить рассылку ${badgeOuter}`;
            }
            const placeholderP = document.querySelector('#chat-placeholder p');
            if (placeholderP) {
                placeholderP.textContent = isMax
                    ? 'Выберите клиента из списка слева, чтобы открыть историю диалога в MAX'
                    : 'Выберите клиента из списка слева, чтобы открыть историю диалога в WhatsApp';
            }
            const manualInput = document.getElementById('manual-message-input');
            if (manualInput) {
                manualInput.placeholder = isMax
                    ? 'Напишите сообщение в MAX...'
                    : 'Напишите сообщение в WhatsApp...';
            }
        }

        function startTenantChannelPolling(user) {
            if (whatsAppStatusIntervalId) { clearInterval(whatsAppStatusIntervalId); whatsAppStatusIntervalId = null; }
            if (typeof maxStatusIntervalId !== 'undefined' && maxStatusIntervalId) { clearInterval(maxStatusIntervalId); maxStatusIntervalId = null; }

            const ui = _resolveClientUiConfig(user);
            if (ui.showTelegramSettings && typeof checkTenantTelegramConfig === 'function') {
                checkTenantTelegramConfig();
            }
            if ((ui.showMaxBotSettings || ui.primaryChannel === 'maxbot') && typeof checkTenantMaxBotConfig === 'function') {
                checkTenantMaxBotConfig();
            }

            if (ui.primaryChannel === 'max_personal') {
                if (typeof checkMaxPersonalStatus === 'function') {
                    checkMaxPersonalStatus();
                    maxStatusIntervalId = setInterval(checkMaxPersonalStatus, 10000);
                }
            } else if (ui.primaryChannel === 'maxbot') {
                if (typeof checkTenantMaxBotConfig === 'function') {
                    checkTenantMaxBotConfig();
                    maxStatusIntervalId = setInterval(checkTenantMaxBotConfig, 15000);
                }
            } else {
                if (typeof checkWhatsAppStatus === 'function') {
                    checkWhatsAppStatus();
                    whatsAppStatusIntervalId = setInterval(checkWhatsAppStatus, 10000);
                }
                if (ui.showMaxPersonalSettings && typeof checkMaxPersonalStatus === 'function') {
                    checkMaxPersonalStatus();
                    maxStatusIntervalId = setInterval(checkMaxPersonalStatus, 10000);
                }
            }
        }

        function updateMasterHeaderProfile(user) {
            applyTenantUI(user);
        }

        async function checkAuthAndInit() {
            try {
                const res = await originalFetch('/api/auth/check');
                const data = await res.json();
                if (data.authenticated) {
                    updateMasterHeaderProfile(data.user);
                    hideLoginModal();
                    initDashboard();
                    startTenantChannelPolling(data.user);
                } else {
                    showLoginModal();
                }
            } catch (e) {
                console.error("Auth check failed", e);
                showLoginModal();
            }
        }

        function showLoginModal() {
            stopAllPolling();
            const modal = document.getElementById('loginModal');
            if (modal) {
                const wasActive = modal.classList.contains('active');
                modal.classList.add('active');
                if (!wasActive) {
                    setTimeout(() => document.getElementById('crmUsernameInput')?.focus(), 100);
                }
            }
        }

        function hideLoginModal() {
            const modal = document.getElementById('loginModal');
            if (modal) modal.classList.remove('active');
        }

        async function handleLoginSubmit(event) {
            event.preventDefault();
            const userInput = document.getElementById('crmUsernameInput');
            const passInput = document.getElementById('crmPasswordInput');
            const errorMsg = document.getElementById('loginErrorMsg');
            const submitBtn = document.getElementById('loginSubmitBtn');

            const username = (userInput ? userInput.value.trim() : '') || 'gladkaya';
            const password = passInput.value.trim();

            if (!password) return;

            errorMsg.style.display = 'none';
            submitBtn.disabled = true;
            submitBtn.innerHTML = '<span>Проверка...</span>';

            try {
                const res = await originalFetch('/api/auth/login', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ username: username, password: password })
                });
                const data = await res.json();
                if (res.ok && data.status === 'success') {
                    passInput.value = '';
                    updateMasterHeaderProfile(data.user);
                    hideLoginModal();
                    initDashboard();
                    startTenantChannelPolling(data.user);
                } else {
                    errorMsg.textContent = data.detail || 'Неверный логин или пароль';
                    errorMsg.style.display = 'block';
                }
            } catch (e) {
                errorMsg.textContent = 'Ошибка соединения с сервером';
                errorMsg.style.display = 'block';
            } finally {
                submitBtn.disabled = false;
                submitBtn.innerHTML = '<span>Войти в систему</span>';
            }
        }


        async function handleLogout() {
            if (confirm("Вы действительно хотите выйти из панели CRM?")) {
                try {
                    await originalFetch('/api/auth/logout', { method: 'POST' });
                } catch (e) {}
                currentTenantUser = null;
                window.currentUser = null;
                if (typeof resetCampaignTerminal === 'function') {
                    resetCampaignTerminal();
                }
                if (typeof selectedBroadcastPhones !== 'undefined' && selectedBroadcastPhones.clear) {
                    selectedBroadcastPhones.clear();
                }
                if (typeof updateBroadcastSelectionUI === 'function') {
                    updateBroadcastSelectionUI();
                }
                showLoginModal();
            }
        }

        function getItemTypeInfo(serviceName) {
            if (!serviceName) return { label: 'Услуга:', isProduct: false, cleanName: '' };
            let s = serviceName.trim();
            const sLower = s.toLowerCase();
            const productKeywords = ['крем', 'сыворотк', 'бальзам', 'шампунь', 'маск', 'тоник', 'спрей', 'лосьон', 'пенк', 'пудр', 'гель', 'масл', 'ute', 'myrica', 'virgin', 'aiva', 'celimax', 'sesderma', 'atopalm', 'angiopharm', 'товар', 'косметик'];
            const procedureKeywords = ['чистк', 'пилинг', 'карбокси', 'консультац', 'диагностик', 'разбор', 'урок', 'стрижк', 'массаж', 'прием', 'prx', 'биоре'];
            
            let isProd = false;
            if (procedureKeywords.some(kw => sLower.includes(kw))) {
                isProd = false;
            } else if (productKeywords.some(kw => sLower.includes(kw))) {
                isProd = true;
            }

            let cleanName = s;
            if (isProd) {
                // Очищаем избыточные префиксы вроде "Заказ крема", "Заказ товара", "Покупка", "Заказ"
                cleanName = cleanName.replace(/^(?:заказ(?:\s+(?:крема|товара|косметики|продукции))?|покупка(?:\s+(?:крема|товара|косметики))?|оформление(?:\s+заказа)?)\s*[:\-]?\s*/i, '').trim();
                if (!cleanName) cleanName = s;
            }

            return {
                label: isProd ? 'Товар:' : 'Услуга:',
                isProduct: isProd,
                cleanName: cleanName
            };
        }

        // --- Sidebar Mobile / Responsive Toggle ---
        function toggleSidebar(show) {
            const sidebar = document.getElementById('crmSidebar');
            const backdrop = document.getElementById('sidebarBackdrop');
            if (!sidebar) return;
            const isOpen = sidebar.classList.contains('open');
            const nextState = (typeof show === 'boolean') ? show : !isOpen;
            if (nextState) {
                sidebar.classList.add('open');
                if (backdrop) backdrop.classList.add('active');
            } else {
                sidebar.classList.remove('open');
                if (backdrop) backdrop.classList.remove('active');
            }
        }
        window.toggleSidebar = toggleSidebar;

        // --- Main Navigation Tabs ---
        function switchMainTab(tabName) {
            const ui = _resolveClientUiConfig(currentTenantUser);
            if (!ui.allowedTabs.includes(tabName)) {
                tabName = ui.defaultTab;
            }

            document.querySelectorAll('.main-nav-tab').forEach(b => b.classList.remove('active'));
            document.querySelectorAll('.view-section').forEach(s => s.classList.remove('active'));

            const navBtn = document.getElementById(`nav-${tabName}`);
            const secDiv = document.getElementById(`section-${tabName}`);
            if (navBtn) navBtn.classList.add('active');
            if (secDiv) secDiv.classList.add('active');

            // Update Top Bar titles
            const tabMeta = {
                'bookings': { title: 'Заявки', subtitle: 'Омниканальные бронирования и расписание' },
                'catalog': { title: 'Каталог', subtitle: 'Услуги кабинета и профессиональная косметика' },
                'clients': { title: 'База клиентов 360°', subtitle: 'Анамнез, профили кожи и история покупок' },
                'reactivator': { title: 'Умные рассылки', subtitle: 'Автоматическая реактивация спящей базы' },
                'analytics': { title: 'Экономика и ROI', subtitle: 'Финансовые показатели, когорты и выручка' },
                'quality': { title: 'Маховик качества', subtitle: 'Quality Gates, аудит диалогов и метрики ИИ' },
                'models': { title: 'AI Модели & Роутер', subtitle: 'Конфигурация нейросетей и стоимости токенов' },
                'telephony': { title: 'Мост Звонки ➡️ Чат', subtitle: 'Интеграция входящих вызовов и мессенджеров' },
                'kb': { title: 'Обучение ИИ', subtitle: 'Мозг и поведение ИИ-администратора' }
            };

            const titleEl = document.getElementById('topBarTitle');
            const subEl = document.getElementById('topBarSubtitle');
            if (titleEl && tabMeta[tabName]) {
                titleEl.textContent = (tabName === 'clients') ? ui.clientsLabel : tabMeta[tabName].title;
            }
            if (subEl && tabMeta[tabName]) subEl.textContent = tabMeta[tabName].subtitle;

            // Auto close mobile sidebar on navigation
            if (window.innerWidth <= 1024) {
                toggleSidebar(false);
            }

            if (reactivatorTabPollIntervalId) {
                clearInterval(reactivatorTabPollIntervalId);
                reactivatorTabPollIntervalId = null;
            }
            if (chatPollIntervalId) {
                clearInterval(chatPollIntervalId);
                chatPollIntervalId = null;
            }

            if (tabName === 'bookings') fetchBookings();
            if (tabName === 'catalog') {
                if (typeof switchCatalogSubTab === 'function') {
                    switchCatalogSubTab('services');
                } else {
                    fetchServices();
                }
            }
            if (tabName === 'services') fetchServices();
            if (tabName === 'cosmetics') {
                if (typeof switchCatalogSubTab === 'function') {
                    switchCatalogSubTab('cosmetics');
                } else {
                    fetchCosmeticsCatalog();
                    fetchCosmeticsPurchases();
                }
            }
            if (tabName === 'reactivator') {
                fetchReactivationStats();
                fetchReactivationClients();
                startReactivatorTabPolling();
            }
            if (tabName === 'clients') fetchFullClients();
            if (tabName === 'analytics') loadRoiAnalytics();
            if (tabName === 'telephony') loadTelephonyData();
            if (tabName === 'quality') loadQualityFlywheelData();
            if (tabName === 'models') {
                if (typeof loadRouterConfiguration === 'function') loadRouterConfiguration();
            }
            if (tabName === 'kb') {
                if (typeof initKbSection === 'function') initKbSection();
                else if (typeof fetchRegulations === 'function') fetchRegulations();
            }
        }

        // Helper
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

        // Onboarding Modal Handlers
        function openOnboardingModal() {
            const modal = document.getElementById('onboardingModal');
            if (modal) {
                modal.classList.add('active');
                modal.style.display = 'flex';
            }
        }

        function closeOnboardingModal() {
            const modal = document.getElementById('onboardingModal');
            if (modal) {
                modal.classList.remove('active');
                modal.style.display = 'none';
            }
        }

        window.openOnboardingModal = openOnboardingModal;
        window.closeOnboardingModal = closeOnboardingModal;

        // Hash navigation support (e.g. crm.html#quality)
        window.addEventListener('hashchange', () => {
            const hash = (window.location.hash || '').replace('#', '');
            if (hash && document.getElementById(`nav-${hash}`)) {
                switchMainTab(hash);
            }
        });
        document.addEventListener('DOMContentLoaded', () => {
            const hash = (window.location.hash || '').replace('#', '');
            if (hash && document.getElementById(`nav-${hash}`)) {
                setTimeout(() => switchMainTab(hash), 150);
            }
        });

