import json
import subprocess
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parent.parent
CORE_JS = REPO_ROOT / "static" / "js" / "crm" / "core.js"
REACTIVATOR_JS = REPO_ROOT / "static" / "js" / "crm" / "reactivator.js"


def _run_node_harness(scenario_js: str) -> dict:
    """Executes core.js + reactivator.js in a Node vm/sandbox with a minimal DOM stub."""
    harness = f"""
const fs = require('fs');
const vm = require('vm');

function makeClassList(initial = []) {{
    const set = new Set(initial);
    return {{
        add: (...cls) => cls.forEach(c => set.add(c)),
        remove: (...cls) => cls.forEach(c => set.delete(c)),
        contains: (c) => set.has(c),
        [Symbol.iterator]: () => set.values(),
    }};
}}

function makeElement(id, tag = 'div') {{
    const el = {{
        id,
        tagName: tag.toUpperCase(),
        style: {{ setProperty: () => {{}} }},
        classList: makeClassList(),
        children: [],
        _innerHTML: '',
        _textContent: '',
        value: '',
        checked: false,
        scrollTop: 0,
        scrollHeight: 100,
        appendChild(child) {{
            this.children.push(child);
            return child;
        }},
        get innerHTML() {{
            if (this.children.length > 0) {{
                return this.children.map(c => `<div class="${{c.className || ''}}">${{c.textContent}}</div>`).join('');
            }}
            return this._innerHTML;
        }},
        set innerHTML(val) {{
            this._innerHTML = String(val);
            this.children = [];
        }},
        get textContent() {{
            if (this.children.length > 0) {{
                return this.children.map(c => c.textContent).join('\\n');
            }}
            return this._textContent;
        }},
        set textContent(val) {{
            this._textContent = String(val);
            this.children = [];
        }},
        querySelector: () => null,
        querySelectorAll: () => [],
        focus: () => {{}},
    }};
    return el;
}}

const elements = new Map();
function getOrCreateEl(id) {{
    if (!elements.has(id)) elements.set(id, makeElement(id));
    return elements.get(id);
}}

const terminalBody = getOrCreateEl('terminal-body');
terminalBody.innerHTML = '<div class="terminal-row system">> Готов к запуску рассылки...</div>';
getOrCreateEl('terminal-section');

const fetchCalls = [];
let mockStatusResponse = {{
    is_running: false,
    logs: ['[1/1] Отправка (личный MAX) для Тест'],
    remaining_today: 15,
    daily_limit: 15,
}};

async function mockFetch(url, init = {{}}) {{
    fetchCalls.push({{ url: String(url), init }});
    if (String(url).includes('/api/reactivation/campaign_status')) {{
        return {{
            ok: true,
            status: 200,
            json: async () => mockStatusResponse,
        }};
    }}
    return {{
        ok: true,
        status: 200,
        json: async () => ({{ status: 'success', messages: [], clients: [] }}),
    }};
}}

const documentObj = {{
    cookie: '',
    body: makeElement('body', 'body'),
    getElementById: (id) => elements.get(id) || null,
    createElement: (tag) => makeElement('', tag),
    querySelector: () => null,
    querySelectorAll: () => [],
    addEventListener: () => {{}},
}};

const context = {{
    console,
    setTimeout,
    clearTimeout,
    setInterval: () => 42,
    clearInterval: () => {{}},
    fetch: mockFetch,
    document: documentObj,
    elements,
    fetchCalls,
    setMockStatusResponse: (val) => {{ mockStatusResponse = val; }},
    Headers: class Headers {{}},
    confirm: () => true,
    alert: () => {{}},
    flatpickr: () => ({{}}),
    fetchBookings: () => {{}},
    fetchServices: () => {{}},
    fetchFullClients: () => {{}},
    initRoiDate: () => {{}},
    loadRoiAnalytics: () => {{}},
    loadQualityFlywheelData: () => {{}},
    loadTelephonyData: () => {{}},
    checkWhatsAppStatus: () => {{}},
    checkMaxPersonalStatus: () => {{}},
    checkTenantMaxBotConfig: () => {{}},
    checkTenantTelegramConfig: () => {{}},
    fetchReactivatorSkills: () => {{}},
    renderReactivationClients: () => {{}},
    updateBroadcastSelectionUI: () => {{}},
    initDashboard: () => {{}},
    addEventListener: () => {{}},
    location: {{ hash: '' }},
    Date,
    Set,
    Map,
    Array,
    Object,
    String,
    Number,
    Boolean,
    RegExp,
    JSON,
    Math,
    encodeURIComponent,
    decodeURIComponent,
}};
context.window = context;
context.globalThis = context;

vm.createContext(context);
vm.runInContext(fs.readFileSync({json.dumps(str(CORE_JS))}, 'utf8'), context);
vm.runInContext(fs.readFileSync({json.dumps(str(REACTIVATOR_JS))}, 'utf8'), context);

const scenarioPromise = vm.runInContext(`(async () => {{
    {scenario_js}
}})()`, context);

scenarioPromise.then((res) => {{
    process.stdout.write(JSON.stringify(res));
}}).catch((err) => {{
    process.stderr.write(err && err.stack ? err.stack : String(err));
    process.exit(1);
}});
"""
    proc = subprocess.run(
        ["node", "-e", harness],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
    )
    assert proc.returncode == 0, f"Node harness failed: {proc.stderr}"
    return json.loads(proc.stdout)


def test_switching_master_via_login_clears_broadcast_terminal_and_log_cursor():
    """При смене кабинета (выход/вход другого мастера) окно рассылки очищается и сбрасывается счётчик логов."""
    res = _run_node_harness("""
        applyTenantUI({ username: 'gladkaya', business_type: 'gladkaya', full_name: 'Татьяна Гладкая' });
        addLog('Инициализация целевой рассылки по 1 контактам (пауза 45с)...', 'system');
        addLog('Рассылка сообщений успешно запущена в фоновом режиме для gladkaya', 'success');
        addLog('[1/1] Отправка (личный MAX) для Домина Мария (+79094020558)...', 'system');

        // Имитируем, что поллинг уже прочитал 3 строки лога предыдущего кабинета
        setMockStatusResponse({
            is_running: false,
            logs: ['log1', 'log2', 'log3'],
            remaining_today: 15,
            daily_limit: 15,
        });
        await pollCampaignStatus();

        const beforeSwitch = document.getElementById('terminal-body').textContent;

        // Переключаемся на другой кабинет (выход -> вход или прямая смена пользователя)
        await handleLogout();
        applyTenantUI({ username: 'test', business_type: 'test', full_name: 'Александра' });

        const afterSwitchHtml = document.getElementById('terminal-body').innerHTML;
        const afterSwitchText = document.getElementById('terminal-body').textContent;

        // В новом кабинете запускается рассылка с 1 строкой лога — она не должна быть пропущена из-за старого lastLogCount
        setMockStatusResponse({
            is_running: false,
            logs: ['[1/1] Отправка (личный MAX) для Клиент Тест'],
            remaining_today: 15,
            daily_limit: 15,
        });
        await pollCampaignStatus();
        const afterNewPollText = document.getElementById('terminal-body').textContent;

        return { beforeSwitch, afterSwitchHtml, afterSwitchText, afterNewPollText };
    """)

    assert "Домина Мария" in res["beforeSwitch"]
    assert "Домина Мария" not in res["afterSwitchText"]
    assert "gladkaya" not in res["afterSwitchText"]
    assert "Готов к запуску рассылки..." in res["afterSwitchHtml"]
    assert "[1/1] Отправка (личный MAX) для Клиент Тест" in res["afterNewPollText"]


def test_switching_cockpit_tenant_clears_broadcast_terminal_and_polls_new_tenant():
    """При переключении кабинета в Live Pilot Cockpit окно рассылки очищается и поллинг идёт по новому тенанту."""
    res = _run_node_harness("""
        applyTenantUI({ username: 'admin', role: 'admin', business_type: 'gladkaya' });
        selectCockpitTenant('gladkaya');
        addLog('Рассылка сообщений успешно запущена в фоновом режиме для gladkaya', 'success');

        const beforeSwitch = document.getElementById('terminal-body').textContent;
        selectCockpitTenant('test');
        const afterSwitchHtml = document.getElementById('terminal-body').innerHTML;
        const afterSwitchText = document.getElementById('terminal-body').textContent;

        fetchCalls.length = 0;
        await pollCampaignStatus();
        const statusPollUrls = fetchCalls
            .map(c => c.url)
            .filter(u => u.includes('/api/reactivation/campaign_status'));

        return { beforeSwitch, afterSwitchHtml, afterSwitchText, statusPollUrls };
    """)

    assert "gladkaya" in res["beforeSwitch"]
    assert "gladkaya" not in res["afterSwitchText"]
    assert "Готов к запуску рассылки..." in res["afterSwitchHtml"]
    assert any("business_type=test" in url for url in res["statusPollUrls"])


def test_same_tenant_reapply_preserves_active_terminal_logs():
    """Негативный кейс: повторный вызов applyTenantUI/selectCockpitTenant для того же кабинета не затирает текущие логи."""
    res = _run_node_harness("""
        applyTenantUI({ username: 'gladkaya', business_type: 'gladkaya', full_name: 'Татьяна Гладкая' });
        selectCockpitTenant('gladkaya');
        addLog('Активный лог рассылки', 'system');

        // Повторный вызов для того же кабинета
        applyTenantUI({ username: 'gladkaya', business_type: 'gladkaya', full_name: 'Татьяна Гладкая' });
        selectCockpitTenant('gladkaya');

        return { text: document.getElementById('terminal-body').textContent };
    """)

    assert "Активный лог рассылки" in res["text"]


def test_reset_terminal_handles_missing_dom_and_null_user_gracefully():
    """Граничный случай: отсутствие #terminal-body в DOM или null user не вызывают ошибок."""
    res = _run_node_harness("""
        elements.delete('terminal-body');
        applyTenantUI(null);
        selectCockpitTenant('test');
        await handleLogout();
        return { ok: true };
    """)

    assert res["ok"] is True
