const express = require('express');
const { Client, LocalAuth } = require('whatsapp-web.js');
const qrcodeTerminal = require('qrcode-terminal');
const QRCode = require('qrcode');
const http = require('http');
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const app = express();
app.use(express.json());

const PORT = process.env.PORT || 3001;
const FASTAPI_WEBHOOK_URL = process.env.FASTAPI_WEBHOOK_URL || 'http://localhost:8000/api/whatsapp/webhook';

let client = null;
let clientStatus = 'INITIALIZING'; // INITIALIZING, QR_READY, AUTHENTICATED, READY, DISCONNECTED, RESTARTING
let currentQrDataUrl = null;
let currentQrRaw = null;
let currentPairingCode = null;
let lastHealthyTimestamp = Date.now();
let consecutiveHealthFailures = 0;
let isRestarting = false;

const LID_MAP_FILE = path.join(__dirname, '.wwebjs_auth', 'lid_phone_map.json');
const lidToPhoneMap = new Map(); // cleanLid -> cleanPhone
lidToPhoneMap.set('75179241779207', '79001312982');
lidToPhoneMap.set('151466450923650', '79888946661');

function loadLidMap() {
    try {
        if (fs.existsSync(LID_MAP_FILE)) {
            const raw = JSON.parse(fs.readFileSync(LID_MAP_FILE, 'utf8'));
            if (raw && typeof raw === 'object') {
                for (const [k, v] of Object.entries(raw)) {
                    if (k && v) lidToPhoneMap.set(String(k), String(v));
                }
                console.log(`[WhatsApp Bridge] Loaded ${Object.keys(raw).length} LID->phone mappings from disk.`);
            }
        }
    } catch (e) {
        console.warn('[WhatsApp Bridge] Failed to load LID map from disk:', e.message);
    }
}

function saveLidMapping(cleanLid, cleanPhone) {
    if (!cleanLid || !cleanPhone || cleanLid === cleanPhone) return;
    const prev = lidToPhoneMap.get(cleanLid);
    lidToPhoneMap.set(cleanLid, cleanPhone);
    if (prev === cleanPhone) return;
    try {
        const dir = path.dirname(LID_MAP_FILE);
        if (!fs.existsSync(dir)) fs.mkdirSync(dir, { recursive: true });
        fs.writeFileSync(LID_MAP_FILE, JSON.stringify(Object.fromEntries(lidToPhoneMap), null, 2), 'utf8');
    } catch (e) {
        console.warn('[WhatsApp Bridge] Failed to persist LID map:', e.message);
    }
}

loadLidMap();

function removeLockFiles(dirPath) {
    if (!fs.existsSync(dirPath)) return;
    try {
        const files = fs.readdirSync(dirPath);
        for (const file of files) {
            const fullPath = path.join(dirPath, file);
            try {
                const stat = fs.lstatSync(fullPath);
                if (stat.isDirectory()) {
                    removeLockFiles(fullPath);
                } else if (file.includes('Singleton') || file === 'lockfile' || file === 'DevToolsActivePort') {
                    fs.unlinkSync(fullPath);
                    console.log(`[WhatsApp Bridge] Cleaned lock file: ${fullPath}`);
                }
            } catch (err) {
                try {
                    fs.unlinkSync(fullPath);
                    console.log(`[WhatsApp Bridge] Force unlinked lock file: ${fullPath}`);
                } catch (e) {}
            }
        }
    } catch (e) {
        console.error(`[WhatsApp Bridge] Error cleaning lock files in ${dirPath}:`, e.message);
    }
}

function sendBridgeEvent(typeWebhook, data = {}) {
    try {
        const payload = {
            typeWebhook: typeWebhook,
            source: 'whatsapp-web',
            timestamp: Date.now(),
            ...data
        };
        const postData = JSON.stringify(payload);
        const url = new URL(FASTAPI_WEBHOOK_URL);

        const headers = {
            'Content-Type': 'application/json',
            'Content-Length': Buffer.byteLength(postData)
        };
        const bridgeSecret = process.env.BRIDGE_WEBHOOK_SECRET || process.env.X_BRIDGE_TOKEN || '';
        if (bridgeSecret) {
            headers['X-Bridge-Token'] = bridgeSecret;
        }
        const options = {
            hostname: url.hostname,
            port: url.port || (url.protocol === 'https:' ? 443 : 80),
            path: url.pathname + (url.search || ''),
            method: 'POST',
            headers
        };

        const req = http.request(options, (res) => {
            res.on('data', () => {});
        });

        req.on('error', (e) => {
            console.warn(`[WhatsApp Bridge] Webhook event (${typeWebhook}) forward error: ${e.message}`);
        });

        req.write(postData);
        req.end();
    } catch (err) {
        console.warn(`[WhatsApp Bridge] Failed to send bridge event ${typeWebhook}:`, err.message);
    }
}

function createClient() {
    removeLockFiles('./.wwebjs_auth');

    const puppeteerArgs = [
        '--no-sandbox',
        '--disable-setuid-sandbox',
        '--disable-dev-shm-usage',
        '--no-first-run',
        '--no-zygote',
        '--disable-gpu',
        '--disable-blink-features=AutomationControlled'
    ];

    let proxyServer = process.env.WHATSAPP_PROXY || process.env.HTTPS_PROXY || process.env.HTTP_PROXY;
    let proxyAuth = null;
    if (proxyServer) {
        try {
            const parsedUrl = new URL(proxyServer);
            if (parsedUrl.username && parsedUrl.password) {
                proxyAuth = {
                    username: decodeURIComponent(parsedUrl.username),
                    password: decodeURIComponent(parsedUrl.password)
                };
                parsedUrl.username = '';
                parsedUrl.password = '';
                proxyServer = parsedUrl.toString().replace(/\/$/, '');
            }
        } catch (e) {
            // Not a valid full URL (e.g. host:port), keep raw
        }
        console.log(`[WhatsApp Bridge] Using proxy for Chromium: ${proxyServer}${proxyAuth ? ' (with credentials)' : ''}`);
        puppeteerArgs.push(`--proxy-server=${proxyServer}`);
    }
    if (process.env.WHATSAPP_PROXY_USERNAME && process.env.WHATSAPP_PROXY_PASSWORD) {
        proxyAuth = {
            username: process.env.WHATSAPP_PROXY_USERNAME,
            password: process.env.WHATSAPP_PROXY_PASSWORD
        };
    }

    const newClient = new Client({
        authStrategy: new LocalAuth({ dataPath: './.wwebjs_auth' }),
        authTimeoutMs: 600000,
        qrMaxRetries: 0,
        proxyAuthentication: proxyAuth || undefined,
        userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36',
        webVersionCache: {
            type: 'none'
        },
        puppeteer: {
            headless: true,
            protocolTimeout: 120000,
            executablePath: process.env.PUPPETEER_EXECUTABLE_PATH || undefined,
            ignoreDefaultArgs: ['--enable-automation'],
            args: puppeteerArgs
        },
        evalOnNewDoc: () => {
            try {
                Object.defineProperty(Object.getPrototypeOf(navigator), 'webdriver', { get: () => undefined });
                delete Navigator.prototype.webdriver;
                Object.defineProperty(navigator, 'platform', { get: () => 'Win32' });
                window.chrome = { runtime: {}, app: {}, cs: {} };
            } catch (e) {}
        }
    });

    newClient.on('loading_screen', (percent, message) => {
        console.log(`[WhatsApp Bridge] Loading screen: ${percent}% - ${message}`);
    });

    newClient.on('change_state', (state) => {
        console.log(`[WhatsApp Bridge] State changed: ${state}`);
    });

    newClient.on('qr', async (qr) => {
        console.log('[WhatsApp Bridge] Received QR code scan request:');
        qrcodeTerminal.generate(qr, { small: true });
        
        currentQrRaw = qr;
        currentPairingCode = null;
        clientStatus = 'QR_READY';
        
        try {
            currentQrDataUrl = await QRCode.toDataURL(qr);
        } catch (err) {
            console.error('[WhatsApp Bridge] Error generating QR DataURL:', err);
        }

        sendBridgeEvent('sessionStatusChanged', {
            status: 'QR_READY',
            qr: currentQrDataUrl,
            rawQr: currentQrRaw,
            message: 'Требуется сканирование QR-кода (сессия сброшена или не авторизована)'
        });
    });

    newClient.on('code', (code) => {
        console.log('[WhatsApp Bridge] Received 8-digit pairing code:', code);
        currentPairingCode = code;
        sendBridgeEvent('sessionStatusChanged', {
            status: 'CODE_READY',
            code: code,
            message: `Код привязки WhatsApp: ${code}`
        });
    });

    newClient.on('authenticated', () => {
        console.log('[WhatsApp Bridge] Client authenticated successfully!');
        clientStatus = 'AUTHENTICATED';
        currentQrDataUrl = null;
        currentQrRaw = null;
        currentPairingCode = null;
        lastHealthyTimestamp = Date.now();
        consecutiveHealthFailures = 0;
        sendBridgeEvent('sessionStatusChanged', {
            status: 'AUTHENTICATED',
            message: 'WhatsApp успешно аутентифицирован'
        });
    });

    newClient.on('auth_failure', (msg) => {
        console.error('[WhatsApp Bridge] Authentication failure:', msg);
        clientStatus = 'DISCONNECTED';
        sendBridgeEvent('sessionStatusChanged', {
            status: 'AUTH_FAILURE',
            message: String(msg)
        });
    });

    newClient.on('ready', () => {
        console.log('[WhatsApp Bridge] WhatsApp Client is READY to send and receive messages!');
        clientStatus = 'READY';
        currentQrDataUrl = null;
        currentQrRaw = null;
        lastHealthyTimestamp = Date.now();
        consecutiveHealthFailures = 0;
        const phone = newClient.info && newClient.info.wid ? newClient.info.wid.user : null;
        sendBridgeEvent('sessionStatusChanged', {
            status: 'READY',
            phone: phone,
            message: 'WhatsApp клиент подключен и готов к отправке и приему сообщений'
        });
    });

    newClient.on('disconnected', (reason) => {
        console.log('[WhatsApp Bridge] Client was disconnected:', reason);
        clientStatus = 'DISCONNECTED';
        currentQrDataUrl = null;
        currentQrRaw = null;
        sendBridgeEvent('sessionStatusChanged', {
            status: 'DISCONNECTED',
            reason: String(reason),
            message: `Сессия WhatsApp отключена: ${reason}`
        });
        if (!isRestarting) {
            console.log('[WhatsApp Bridge] Scheduling auto-reconnection in 5 seconds...');
            setTimeout(() => restartClient(`Disconnected: ${reason}`), 5000);
        }
    });

    // Unified message handler (incoming & outgoing) -> forward to FastAPI Webhook
    newClient.on('message_create', async (msg) => {
        try {
            if (!msg.body && !msg.type) return;

            // Блокировка публикаций, реакций и ответов на сторисы/статусы WhatsApp
            const isStatusMsg = msg.isStatus === true ||
                                msg.type === 'status_v3' ||
                                (msg.from && msg.from.includes('status@broadcast')) ||
                                (msg.to && msg.to.includes('status@broadcast')) ||
                                (msg.id && msg.id.remote === 'status@broadcast') ||
                                (msg._data && (msg._data.isStatusV3 || (msg._data.id && msg._data.id.remote === 'status@broadcast')));

            let isQuotedStatus = false;
            if (msg._data && msg._data.quotedMsg) {
                const q = msg._data.quotedMsg;
                if (q.isStatusV3 || (q.id && q.id.remote === 'status@broadcast') || (q.from && q.from.includes('status@broadcast'))) {
                    isQuotedStatus = true;
                }
            }

            if (isStatusMsg || isQuotedStatus) {
                console.log('[WhatsApp Bridge] Ignoring status/story message or status reply:', msg.id ? msg.id._serialized : '');
                return;
            }

            const isOutgoing = msg.fromMe === true;
            const typeWebhook = isOutgoing ? 'outgoingMessageReceived' : 'incomingMessageReceived';
            let targetChatId = isOutgoing ? (msg.to || msg.from) : (msg.from || msg.to);

            const cleanTarget = targetChatId ? targetChatId.split('@')[0] : '';
            if (cleanTarget && lidToPhoneMap.has(cleanTarget)) {
                const mappedPhone = lidToPhoneMap.get(cleanTarget);
                console.log(`[WhatsApp Bridge] Mapped targetChatId using memory map: ${targetChatId} -> ${mappedPhone}@c.us`);
                targetChatId = `${mappedPhone}@c.us`;
            }

            // 1. Мгновенная проверка прямых атрибутов сообщения
            const servicePhone = newClient.info && newClient.info.wid ? newClient.info.wid.user : null;
            const candidates = [
                msg.id ? msg.id.remote : null,
                isOutgoing ? msg.to : msg.from,
                msg.author,
                msg._data ? msg._data.author : null,
                msg._data ? msg._data.from : null,
                msg._data ? msg._data.to : null
            ];

            let extractedPhone = null;
            for (const cand of candidates) {
                if (!cand) continue;
                const str = typeof cand === 'string' ? cand : (cand._serialized || (cand.user ? cand.user + '@c.us' : ''));
                const userNum = str.split('@')[0];
                if (str && str.endsWith('@c.us') && !str.includes('75179') && userNum.length <= 12 && userNum !== servicePhone) {
                    extractedPhone = str;
                    break;
                }
            }

            if (extractedPhone) {
                targetChatId = extractedPhone;
                const cleanPhone = extractedPhone.split('@')[0];
                if (cleanTarget && cleanTarget !== cleanPhone) {
                    saveLidMapping(cleanTarget, cleanPhone);
                }
                console.log(`[WhatsApp Bridge] Extracted phone number: ${targetChatId}`);
            } else if (targetChatId && (targetChatId.endsWith('@lid') || targetChatId.includes('75179') || targetChatId.length > 15)) {
                let resolvedPhone = null;
                try {
                    resolvedPhone = await newClient.pupPage.evaluate(async (lid) => {
                        try {
                            const cleanLid = lid.replace('@c.us', '').replace('@lid', '').split('@')[0];
                            if (window.Store) {
                                if (window.Store.LidUtils && typeof window.Store.LidUtils.getPhoneNumber === 'function') {
                                    try {
                                        const res = await window.Store.LidUtils.getPhoneNumber(lid);
                                        const num = res ? (res.user || res) : '';
                                        if (num && typeof num === 'string' && !num.startsWith('75179') && num.length >= 10 && num.length <= 12) {
                                            return num.endsWith('@c.us') ? num : `${num}@c.us`;
                                        }
                                    } catch (e) {}
                                }
                                if (window.Store.Contact && window.Store.Contact.get) {
                                    try {
                                        const cnt = window.Store.Contact.get(lid) || window.Store.Contact.get(`${cleanLid}@lid`);
                                        if (cnt) {
                                            const p = cnt.phoneNumber ? (cnt.phoneNumber.user || cnt.phoneNumber) : (cnt.number || (cnt.id && cnt.id.user ? cnt.id.user : ''));
                                            if (p && typeof p === 'string' && !p.startsWith('75179') && p.length >= 10 && p.length <= 12) {
                                                return p.endsWith('@c.us') ? p : `${p}@c.us`;
                                            }
                                        }
                                    } catch (e) {}
                                }
                                if (window.Store.Chat && window.Store.Chat.models) {
                                    for (const c of window.Store.Chat.models) {
                                        const cId = c.id ? (c.id._serialized || (c.id.user ? c.id.user + '@c.us' : '')) : '';
                                        const cLidUser = c.lid ? (c.lid.user || (c.lid._serialized ? c.lid._serialized.split('@')[0] : '')) : '';
                                        const cContactLidUser = (c.contact && c.contact.id) ? (c.contact.id.user || '') : '';
                                        const phoneUser = (c.contact && c.contact.phoneNumber) ? (c.contact.phoneNumber.user || '') : '';
                                        
                                        if ((cLidUser === cleanLid || cContactLidUser === cleanLid) && cId.endsWith('@c.us') && !cId.includes('75179')) {
                                            return cId;
                                        }
                                        if ((cLidUser === cleanLid || cContactLidUser === cleanLid) && phoneUser && !phoneUser.startsWith('75179')) {
                                            return phoneUser.endsWith('@c.us') ? phoneUser : `${phoneUser}@c.us`;
                                        }
                                    }
                                }
                                if (window.Store.Contact && window.Store.Contact.models) {
                                    for (const cnt of window.Store.Contact.models) {
                                        const cntIdUser = cnt.id ? cnt.id.user : '';
                                        const cntLidUser = cnt.lid ? cnt.lid.user : '';
                                        const phoneUser = cnt.phoneNumber ? (cnt.phoneNumber.user || cnt.phoneNumber) : (cnt.number || '');
                                        if ((cntIdUser === cleanLid || cntLidUser === cleanLid) && phoneUser && !phoneUser.startsWith('75179')) {
                                            return phoneUser.endsWith('@c.us') ? phoneUser : `${phoneUser}@c.us`;
                                        }
                                    }
                                }
                            }
                        } catch (e) {}
                        return null;
                    }, targetChatId);
                } catch (evalErr) {
                    console.error('[WhatsApp Bridge] Error evaluating LID store:', evalErr.message);
                }

                if (resolvedPhone && resolvedPhone.endsWith('@c.us')) {
                    console.log(`[WhatsApp Bridge] Successfully mapped LID ${targetChatId} -> ${resolvedPhone}`);
                    const cleanPhone = resolvedPhone.split('@')[0];
                    if (cleanTarget && cleanTarget !== cleanPhone) {
                        saveLidMapping(cleanTarget, cleanPhone);
                    }
                    targetChatId = resolvedPhone;
                } else {
                    console.warn(`[WhatsApp Bridge] Could not resolve LID ${targetChatId} from store models.`);
                }
            }

            // 2. Дополнительное получение объекта контакта через wwebjs API
            let senderPhoneNumber = null;
            let contactPushName = null;
            try {
                const targetContactId = isOutgoing ? targetChatId : (msg.from || targetChatId);
                let contact = null;
                if (newClient.getContactById) {
                    try {
                        contact = await newClient.getContactById(targetContactId);
                    } catch (c1) {}
                }
                if (!contact && msg.getContact) {
                    try {
                        contact = await msg.getContact();
                    } catch (c2) {}
                }

                if (contact) {
                    contactPushName = contact.name || contact.pushname || contact.shortName || null;
                    const cNum = contact.number || (contact.id ? contact.id.user : '');
                    if (cNum && !cNum.startsWith('75179') && cNum.length >= 10 && cNum.length <= 12) {
                        senderPhoneNumber = cNum;
                        if (cleanTarget && cleanTarget !== cNum) {
                            saveLidMapping(cleanTarget, cNum);
                        }
                        console.log(`[WhatsApp Bridge] Real phone from contact: ${senderPhoneNumber}`);
                    }
                }
            } catch (cErr) {
                console.error('[WhatsApp Bridge] Error getting contact:', cErr.message);
            }

            const isAudio = msg.type === 'ptt' || msg.type === 'audio' || msg.type === 'voice' || (msg._data && (msg._data.type === 'ptt' || msg._data.type === 'audio'));
            const isImage = msg.type === 'image' || (msg.hasMedia && msg.type !== 'ptt' && msg.type !== 'audio') || (msg._data && msg._data.type === 'image');
            let audioData = null;
            let imageData = null;

            if (isAudio || isImage) {
                const mediaType = isAudio ? 'audio' : 'image';
                const defaultMime = isAudio ? 'audio/ogg; codecs=opus' : 'image/jpeg';
                const defaultFilename = isAudio ? 'voice.ogg' : 'image.jpg';

                const msgIdSerialized = (msg.id && typeof msg.id === 'object') ? (msg.id._serialized || msg.id.id) : (msg.id || '');
                const msgIdPlain = (msg.id && typeof msg.id === 'object') ? (msg.id.id || msg.id._serialized) : (msg.id || '');
                const msgRemote = (msg.id && typeof msg.id === 'object') ? (msg.id.remote || '') : '';

                    const mediaMeta = {
                        id: msgIdPlain,
                        serialized: msgIdSerialized,
                        remote: msgRemote,
                        directPath: msg.directPath || (msg._data && msg._data.directPath) || '',
                        encFilehash: msg.encFilehash || (msg._data && msg._data.encFilehash) || '',
                        filehash: msg.filehash || (msg._data && msg._data.filehash) || '',
                        mediaKey: msg.mediaKey || (msg._data && msg._data.mediaKey) || '',
                        mediaKeyTimestamp: msg.mediaKeyTimestamp || (msg._data && msg._data.mediaKeyTimestamp) || '',
                        type: msg.type || (msg._data && msg._data.type) || (isAudio ? 'ptt' : 'image'),
                        mimetype: msg.mimetype || (msg._data && msg._data.mimetype) || defaultMime,
                        isAudio: Boolean(isAudio),
                        isImage: Boolean(isImage)
                    };

                    console.log(`[WhatsApp Bridge] Detected ${mediaType} message ${mediaMeta.serialized || mediaMeta.id} (directPath=${Boolean(mediaMeta.directPath)}, mediaKey=${Boolean(mediaMeta.mediaKey)}). Downloading media...`);
                    for (let attempt = 1; attempt <= 4; attempt++) {
                        try {
                            let evalRes = null;
                            if (newClient.pupPage) {
                                evalRes = await newClient.pupPage.evaluate(async (meta) => {
                                    try {
                                        // 1. Direct decryption via WAWebDownloadManager
                                        if (meta.directPath && meta.mediaKey) {
                                            try {
                                                const downloadMgr = (window.require && window.require('WAWebDownloadManager') && window.require('WAWebDownloadManager').downloadManager) ||
                                                                    (window.Store && window.Store.DownloadManager);
                                                if (downloadMgr && typeof downloadMgr.downloadAndMaybeDecrypt === 'function') {
                                                    const mockQpl = { addAnnotations: () => mockQpl, addPoint: () => mockQpl };
                                                    const decryptedMedia = await downloadMgr.downloadAndMaybeDecrypt({
                                                        directPath: meta.directPath,
                                                        encFilehash: meta.encFilehash,
                                                        filehash: meta.filehash,
                                                        mediaKey: meta.mediaKey,
                                                        mediaKeyTimestamp: meta.mediaKeyTimestamp,
                                                        type: meta.type || (meta.isAudio ? 'ptt' : 'image'),
                                                        signal: new AbortController().signal,
                                                        downloadQpl: mockQpl,
                                                    });
                                                    if (decryptedMedia) {
                                                        const bytes = new Uint8Array(decryptedMedia);
                                                        let binary = '';
                                                        for (let i = 0; i < bytes.byteLength; i++) {
                                                            binary += String.fromCharCode(bytes[i]);
                                                        }
                                                        return {
                                                            data: btoa(binary),
                                                            mimetype: meta.mimetype || (meta.isAudio ? 'audio/ogg; codecs=opus' : 'image/jpeg'),
                                                            filename: meta.isAudio ? 'voice.ogg' : 'image.jpg'
                                                        };
                                                    }
                                                }
                                            } catch (dErr) {}
                                        }

                                        // 2. Search in collections/store
                                        let m = null;
                                        if (window.require) {
                                            try {
                                                const Coll = window.require('WAWebCollections');
                                                if (Coll && Coll.Msg) {
                                                    m = Coll.Msg.get(meta.serialized) || Coll.Msg.get(meta.id);
                                                    if (!m && Coll.Msg.models) {
                                                        m = Coll.Msg.models.find(x => x && x.id && (x.id._serialized === meta.serialized || x.id.id === meta.id));
                                                    }
                                                }
                                            } catch (e) {}
                                        }
                                        if (!m && window.Store) {
                                            if (window.Store.Msg) {
                                                m = window.Store.Msg.get(meta.serialized) || window.Store.Msg.get(meta.id);
                                                if (!m && window.Store.Msg.models) {
                                                    m = window.Store.Msg.models.find(x => x && x.id && (x.id._serialized === meta.serialized || x.id.id === meta.id));
                                                }
                                            }
                                            if (!m && window.Store.Chat && window.Store.Chat.models) {
                                                for (const c of window.Store.Chat.models) {
                                                    if (c.msgs && c.msgs.models) {
                                                        const found = c.msgs.models.find(x => x && x.id && (x.id._serialized === meta.serialized || x.id.id === meta.id));
                                                        if (found) { m = found; break; }
                                                    }
                                                }
                                            }
                                        }

                                        if (m && m.mediaData) {
                                            if (m.mediaData.mediaStage !== 'RESOLVED') {
                                                if (typeof m.downloadMedia === 'function') {
                                                    try { await m.downloadMedia({ downloadEvenIfExpensive: true, rmrReason: 1 }); } catch (e) {}
                                                }
                                                if (typeof m.mediaData.downloadMedia === 'function') {
                                                    try { await m.mediaData.downloadMedia({ downloadEvenIfExpensive: true, rmrReason: 1 }); } catch (e) {}
                                                }
                                            }

                                            const blobUrl = m.mediaData.renderableUrl || m.mediaData._renderableUrl ||
                                                            (m.mediaData.mediaBlob && m.mediaData.mediaBlob._blob ? URL.createObjectURL(m.mediaData.mediaBlob._blob) : null);
                                            if (blobUrl) {
                                                const resp = await fetch(blobUrl);
                                                const buf = await resp.arrayBuffer();
                                                const bytes = new Uint8Array(buf);
                                                let binary = '';
                                                for (let i = 0; i < bytes.byteLength; i++) {
                                                    binary += String.fromCharCode(bytes[i]);
                                                }
                                                return {
                                                    data: btoa(binary),
                                                    mimetype: m.mimetype || m.mediaData.mimetype || (meta.isAudio ? 'audio/ogg; codecs=opus' : 'image/jpeg'),
                                                    filename: meta.isAudio ? 'voice.ogg' : 'image.jpg'
                                                };
                                            }

                                            if (meta.isImage && m.mediaData.preview && typeof m.mediaData.preview === 'string' && m.mediaData.preview.length > 500) {
                                                return {
                                                    data: m.mediaData.preview,
                                                    mimetype: 'image/jpeg',
                                                    filename: 'image.jpg'
                                                };
                                            }
                                        }

                                        // 3. Fallback to window.WWebJS.downloadMedia
                                        if (window.WWebJS && typeof window.WWebJS.downloadMedia === 'function') {
                                            const res = await window.WWebJS.downloadMedia(meta.serialized || meta.id);
                                            if (res && res.data) return res;
                                        }

                                        return { error: 'no_media_data', hasDirectPath: Boolean(meta.directPath), hasMediaKey: Boolean(meta.mediaKey) };
                                    } catch (innerErr) {
                                        return { error: String(innerErr) };
                                    }
                                }, mediaMeta);
                            }

                            if (evalRes && evalRes.data) {
                                const downloadedObj = {
                                    data: evalRes.data,
                                    mimetype: evalRes.mimetype || defaultMime,
                                    filename: evalRes.filename || defaultFilename
                                };
                                if (isAudio) {
                                    audioData = downloadedObj;
                                } else {
                                    imageData = downloadedObj;
                                }
                                console.log(`[WhatsApp Bridge] Successfully downloaded ${mediaType} media on attempt ${attempt} (${downloadedObj.mimetype}, ~${Math.round(downloadedObj.data.length * 0.75 / 1024)} KB)`);
                                break;
                            } else if (evalRes && evalRes.error) {
                                console.warn(`[WhatsApp Bridge] Attempt ${attempt} ${mediaType} download result:`, evalRes.error);
                            }

                            // Fallback to msg.downloadMedia()
                            if (typeof msg.downloadMedia === 'function') {
                                try {
                                    const directMedia = await msg.downloadMedia();
                                    if (directMedia && directMedia.data) {
                                        const downloadedObj = {
                                            data: directMedia.data,
                                            mimetype: directMedia.mimetype || defaultMime,
                                            filename: directMedia.filename || defaultFilename
                                        };
                                        if (isAudio) {
                                            audioData = downloadedObj;
                                        } else {
                                            imageData = downloadedObj;
                                        }
                                        console.log(`[WhatsApp Bridge] Successfully downloaded ${mediaType} media via direct downloadMedia on attempt ${attempt}`);
                                        break;
                                    }
                                } catch (dmErr) {
                                    console.warn(`[WhatsApp Bridge] Attempt ${attempt} direct downloadMedia error:`, dmErr.message || String(dmErr));
                                }
                            }
                        } catch (mErr) {
                            console.warn(`[WhatsApp Bridge] Attempt ${attempt} exception:`, mErr.message || String(mErr));
                        }
                        if (attempt < 4) {
                            await new Promise(resolve => setTimeout(resolve, 800));
                        }
                    }

                    // Fallback: если полное фото высокого разрешения не удалось скачать через браузер, используем превью
                    if (isImage && !imageData && msg._data && typeof msg._data.body === 'string' && (msg._data.body.startsWith('/9j/') || msg._data.body.length > 500)) {
                        imageData = {
                            data: msg._data.body,
                            mimetype: msg.mimetype || (msg._data && msg._data.mimetype) || 'image/jpeg',
                            filename: 'image.jpg'
                        };
                        console.log(`[WhatsApp Bridge] Fallback to preview thumbnail from msg._data.body (~${Math.round(imageData.data.length * 0.75 / 1024)} KB)`);
                    }
                }

            console.log(`[WhatsApp Bridge] ${isOutgoing ? 'Outgoing' : 'Incoming'} ${isAudio ? 'audio' : (imageData ? 'image' : 'text')} message for ${targetChatId}: ${msg.body || (isAudio ? '[Audio/Voice]' : (imageData ? '[Image]' : ''))}`);

            const payload = {
                typeWebhook: typeWebhook,
                source: 'whatsapp-web',
                idMessage: msg.id ? msg.id.id : null,
                chatId: targetChatId,
                instanceData: {
                    idInstance: 1000,
                    wid: newClient.info ? newClient.info.wid._serialized : ''
                },
                senderData: {
                    chatId: targetChatId,
                    sender: msg.from,
                    senderPhoneNumber: senderPhoneNumber || '',
                    senderName: isOutgoing ? 'Оператор' : (contactPushName || (msg._data && msg._data.notifyName ? msg._data.notifyName : 'Клиент')),
                    senderContactName: isOutgoing ? 'Оператор' : (contactPushName || (msg._data && msg._data.notifyName ? msg._data.notifyName : 'Клиент'))
                },
                messageData: {
                    typeMessage: isAudio ? 'audioMessage' : (imageData ? 'imageMessage' : 'textMessage'),
                    textMessageData: {
                        textMessage: msg.body || ''
                    },
                    imageMessageData: imageData ? {
                        base64Data: imageData.data,
                        mimeType: imageData.mimetype,
                        caption: msg.body || '',
                        fileName: imageData.filename
                    } : null,
                    audioMessageData: audioData ? {
                        base64Data: audioData.data,
                        mimeType: audioData.mimetype,
                        fileName: audioData.filename
                    } : null,
                    fileMessageData: audioData ? {
                        downloadUrl: null,
                        base64Data: audioData.data,
                        mimeType: audioData.mimetype,
                        fileName: audioData.filename
                    } : (imageData ? {
                        downloadUrl: null,
                        base64Data: imageData.data,
                        mimeType: imageData.mimetype,
                        fileName: imageData.filename
                    } : null)
                }
            };

            const postData = JSON.stringify(payload);
            const url = new URL(FASTAPI_WEBHOOK_URL);

            const headers = {
                'Content-Type': 'application/json',
                'Content-Length': Buffer.byteLength(postData)
            };
            const bridgeSecret = process.env.BRIDGE_WEBHOOK_SECRET || process.env.X_BRIDGE_TOKEN || '';
            if (bridgeSecret) {
                headers['X-Bridge-Token'] = bridgeSecret;
            }
            const options = {
                hostname: url.hostname,
                port: url.port || (url.protocol === 'https:' ? 443 : 80),
                path: url.pathname + (url.search || ''),
                method: 'POST',
                headers
            };

            const req = http.request(options, (res) => {
                res.on('data', () => {});
            });

            req.on('error', (e) => {
                console.error(`[WhatsApp Bridge] Error forwarding webhook to FastAPI: ${e.message}`);
            });

            req.write(postData);
            req.end();
        } catch (e) {
            console.error('[WhatsApp Bridge] Error handling message_create event:', e);
        }
    });

    return newClient;
}

async function destroyCurrentClient() {
    if (!client) return;
    console.log('[WhatsApp Bridge] Destroying current WhatsApp Client instance...');
    try {
        await Promise.race([
            client.destroy().catch(() => {}),
            new Promise((resolve) => setTimeout(resolve, 4000))
        ]);
    } catch (e) {
        console.warn('[WhatsApp Bridge] Error during client destroy:', e.message);
    }
    client = null;
    removeLockFiles('./.wwebjs_auth');
}

async function startClient() {
    if (isRestarting) return;
    isRestarting = true;
    clientStatus = 'INITIALIZING';
    console.log('[WhatsApp Bridge] Starting WhatsApp Client initialization...');

    try {
        await destroyCurrentClient();
        client = createClient();
        
        // Listen to initialization
        client.initialize().catch(err => {
            console.error('[WhatsApp Bridge] client.initialize() rejected:', err.message);
        });

        // As soon as pupPage is ready, attach console and error logging
        const checkPageInterval = setInterval(() => {
            if (client && client.pupPage && !client.pupPage.isClosed()) {
                clearInterval(checkPageInterval);
                console.log('[WhatsApp Bridge] Attaching console and pageerror listeners to WhatsApp Web pupPage...');
                client.pupPage.on('console', msg => {
                    const text = msg.text();
                    if (msg.type() === 'error' || text.includes('Pairing') || text.includes('Link') || text.includes('Socket') || text.includes('Auth') || text.includes('fail') || text.includes('error')) {
                        console.log(`[Browser Console ${msg.type().toUpperCase()}] ${text}`);
                    }
                });
                client.pupPage.on('pageerror', err => {
                    console.error('[Browser PageError]', err.message);
                });
            }
        }, 300);
        setTimeout(() => clearInterval(checkPageInterval), 30000);
    } catch (err) {
        console.error('[WhatsApp Bridge] Failed to initialize WhatsApp client:', err.message);
        clientStatus = 'DISCONNECTED';
        await destroyCurrentClient();
        console.log('[WhatsApp Bridge] Retrying initialization in 5 seconds...');
        setTimeout(() => {
            isRestarting = false;
            startClient();
        }, 5000);
        return;
    } finally {
        isRestarting = false;
    }
}

async function restartClient(reason = 'Manual / Watchdog') {
    if (isRestarting) {
        console.log(`[WhatsApp Bridge] Restart already in progress. Ignoring request (${reason}).`);
        return;
    }
    console.log(`[WhatsApp Bridge] 🔄 Initiating client restart. Reason: ${reason}`);
    clientStatus = 'RESTARTING';
    await startClient();
}

async function logoutClient(reason = 'Manual Logout / Reset') {
    if (isRestarting) {
        console.log(`[WhatsApp Bridge] Restart/Logout already in progress. Ignoring request (${reason}).`);
        return;
    }
    console.log(`[WhatsApp Bridge] 🚪 Initiating client logout & session wipe. Reason: ${reason}`);
    isRestarting = true;
    clientStatus = 'INITIALIZING';
    currentQrDataUrl = null;
    currentQrRaw = null;

    try {
        if (client) {
            try {
                await Promise.race([
                    client.logout().catch(() => {}),
                    new Promise((resolve) => setTimeout(resolve, 3000))
                ]);
            } catch (e) {
                console.warn('[WhatsApp Bridge] Error during client.logout():', e.message);
            }
            try {
                await Promise.race([
                    client.destroy().catch(() => {}),
                    new Promise((resolve) => setTimeout(resolve, 3000))
                ]);
            } catch (e) {}
            client = null;
        }
    } catch (err) {
        console.warn('[WhatsApp Bridge] Logout cleanup error:', err.message);
    }

    // Completely wipe ./.wwebjs_auth directory so old tokens/session are discarded
    try {
        if (fs.existsSync('./.wwebjs_auth')) {
            fs.rmSync('./.wwebjs_auth', { recursive: true, force: true });
            console.log('[WhatsApp Bridge] Successfully wiped .wwebjs_auth directory');
        }
    } catch (err) {
        console.error('[WhatsApp Bridge] Failed to wipe .wwebjs_auth:', err.message);
    }

    isRestarting = false;
    await startClient();
}

// ── ACTIVE WATCHDOG & HEALTH MONITOR ──────────────────────────────────────────
async function checkClientHealth() {
    if (clientStatus !== 'READY') {
        return {
            ok: clientStatus === 'AUTHENTICATED' || clientStatus === 'INITIALIZING' || clientStatus === 'QR_READY',
            status: clientStatus,
            detail: 'Not in READY state'
        };
    }

    if (!client || !client.pupPage || client.pupPage.isClosed()) {
        return { ok: false, status: clientStatus, detail: 'Puppeteer page is closed/null' };
    }

    try {
        // Fast probe with strict 6s timeout to verify Chromium V8 event loop is alive & responsive
        const probeResult = await Promise.race([
            client.pupPage.evaluate(() => {
                return {
                    title: document.title || '',
                    hasStore: typeof window.Store !== 'undefined',
                    href: window.location.href || ''
                };
            }),
            new Promise((_, reject) => setTimeout(() => reject(new Error('Health probe timed out (6s)')), 6000))
        ]);

        if (probeResult) {
            lastHealthyTimestamp = Date.now();
            consecutiveHealthFailures = 0;
            return { ok: true, status: 'READY', detail: 'Browser responsive', info: probeResult };
        } else {
            return { ok: true, status: 'READY', detail: 'Page alive' };
        }
    } catch (err) {
        consecutiveHealthFailures += 1;
        console.warn(`[Watchdog] Health check failed (${consecutiveHealthFailures}/2): ${err.message}`);
        return { ok: false, status: 'FROZEN', detail: err.message, consecutiveFailures: consecutiveHealthFailures };
    }
}

// Run watchdog every 30 seconds
setInterval(async () => {
    if (clientStatus === 'READY' && !isRestarting) {
        const health = await checkClientHealth();
        if (!health.ok && consecutiveHealthFailures >= 2) {
            console.error(`[Watchdog] 🚨 WhatsApp Web browser is frozen or unresponsive (${consecutiveHealthFailures} consecutive timeouts). Auto-recovering...`);
            consecutiveHealthFailures = 0;
            sendBridgeEvent('sessionStatusChanged', {
                status: 'FROZEN',
                message: 'Браузер WhatsApp Web не отвечает (завис event loop), инициирован перезапуск'
            });
            restartClient('Watchdog freeze recovery (2 consecutive timeouts)');
        }
    }
}, 30000);

// ── API ROUTES ─────────────────────────────────────────────────────────────────

const BRIDGE_AUTH_SECRET = (
    process.env.BRIDGE_WEBHOOK_SECRET ||
    process.env.X_BRIDGE_TOKEN ||
    process.env.BRIDGE_TOKEN ||
    ''
).trim();

app.use((req, res, next) => {
    if (req.path === '/health') {
        return next();
    }
    if (!BRIDGE_AUTH_SECRET) {
        return next();
    }
    const provided = String(req.headers['x-bridge-token'] || '');
    const expectedBuf = Buffer.from(BRIDGE_AUTH_SECRET, 'utf8');
    const providedBuf = Buffer.from(provided, 'utf8');
    if (expectedBuf.length !== providedBuf.length || !crypto.timingSafeEqual(expectedBuf, providedBuf)) {
        return res.status(401).json({ status: 'error', message: 'Invalid or missing X-Bridge-Token' });
    }
    return next();
});

app.get('/health', async (req, res) => {
    const health = await checkClientHealth();
    const statusCode = health.ok ? 200 : (clientStatus === 'INITIALIZING' || clientStatus === 'QR_READY' ? 200 : 503);
    res.status(statusCode).json({
        ok: health.ok,
        status: clientStatus,
        detail: health.detail,
        phone: client && client.info && client.info.wid ? client.info.wid.user : null,
        lastHealthySecondsAgo: Math.round((Date.now() - lastHealthyTimestamp) / 1000),
        uptime: process.uptime()
    });
});

app.get('/status', (req, res) => {
    res.json({
        status: clientStatus,
        authenticated: clientStatus === 'READY' || clientStatus === 'AUTHENTICATED',
        qr: currentQrDataUrl,
        raw_qr: currentQrRaw,
        pairing_code: currentPairingCode,
        phone: client && client.info && client.info.wid ? client.info.wid.user : null,
        is_responsive: consecutiveHealthFailures === 0 && (clientStatus === 'READY' || clientStatus === 'AUTHENTICATED'),
        last_healthy_seconds_ago: Math.round((Date.now() - lastHealthyTimestamp) / 1000)
    });
});

app.get('/qr', (req, res) => {
    res.json({
        qr: currentQrDataUrl,
        pairing_code: currentPairingCode,
        status: clientStatus
    });
});

app.all('/request-code', async (req, res) => {
    let rawPhone = '';
    if (req.body && typeof req.body === 'object') {
        rawPhone = req.body.phoneNumber || req.body.phone || req.body.number || '';
    }
    if (!rawPhone && req.query) {
        rawPhone = req.query.phone || req.query.phoneNumber || req.query.number || '';
    }
    if (!rawPhone) {
        return res.status(400).json({ status: 'error', message: 'Missing phoneNumber' });
    }
    const cleanNumber = rawPhone.toString().replace(/[^0-9]/g, '');
    if (cleanNumber.length < 10 || cleanNumber.length > 15) {
        return res.status(400).json({ status: 'error', message: 'Некорректный номер телефона (ожидается 11 цифр, например 79XXXXXXXXX)' });
    }
    if (!client || !client.pupPage || client.pupPage.isClosed()) {
        return res.status(503).json({ status: 'error', message: 'WhatsApp Bridge не готов' });
    }
    try {
        console.log(`[WhatsApp Bridge] Requesting 8-digit pairing code for: ${cleanNumber}`);
        const debugInfo = await client.pupPage.evaluate(() => {
            return {
                hasAuthStore: typeof window.AuthStore !== 'undefined',
                hasPairingUtils: Boolean(window.AuthStore && window.AuthStore.PairingCodeLinkUtils),
                socketExists: Boolean(window.require && window.require('WAWebSocketModel')),
                readyState: document.readyState
            };
        }).catch(e => ({ evalError: e.message }));
        console.log('[WhatsApp Bridge] AuthStore State before requestPairingCode:', JSON.stringify(debugInfo));

        const code = await client.pupPage.evaluate(async (phoneNumber) => {
            try {
                if (!window.AuthStore) {
                    throw new Error('window.AuthStore is undefined');
                }
                while (!window.AuthStore.PairingCodeLinkUtils) {
                    await new Promise(r => setTimeout(r, 250));
                }
                window.AuthStore.PairingCodeLinkUtils.setPairingType('ALT_DEVICE_LINKING');
                await window.AuthStore.PairingCodeLinkUtils.initializeAltDeviceLinking();
                const res = await window.AuthStore.PairingCodeLinkUtils.startAltLinkingFlow(phoneNumber, true);
                return { ok: true, code: res };
            } catch (err) {
                return {
                    ok: false,
                    error: err && err.message ? err.message : String(err),
                    stack: err && err.stack ? err.stack : null,
                    raw: typeof err === 'object' ? JSON.stringify(err) : String(err)
                };
            }
        }, cleanNumber);

        if (!code.ok) {
            console.error('[WhatsApp Bridge] Detailed Pairing Error in browser:', code);
            return res.status(500).json({ status: 'error', message: code.error || 'Failed to startAltLinkingFlow', details: code });
        }

        currentPairingCode = code.code;
        console.log(`[WhatsApp Bridge] Successfully received pairing code: ${code.code}`);
        return res.json({ status: 'ok', code: code.code });
    } catch (err) {
        console.error('[WhatsApp Bridge] Error requesting pairing code:', err);
        return res.status(500).json({ status: 'error', message: err.message || String(err), stack: err.stack });
    }
});

app.post('/restart', async (req, res) => {
    const reason = req.body && req.body.reason ? req.body.reason : 'Manual API call';
    restartClient(reason);
    res.json({ status: 'ok', message: `Restart scheduled with reason: ${reason}` });
});

app.post('/logout', async (req, res) => {
    const reason = req.body && req.body.reason ? req.body.reason : 'Manual logout';
    logoutClient(reason);
    res.json({ status: 'ok', message: `Logout & reset scheduled: ${reason}` });
});

app.post('/reset', async (req, res) => {
    const reason = req.body && req.body.reason ? req.body.reason : 'Manual reset';
    logoutClient(reason);
    res.json({ status: 'ok', message: `Session reset scheduled: ${reason}` });
});

app.post('/send-message', async (req, res) => {
    const { chatId, message } = req.body;
    
    if (!chatId || !message) {
        return res.status(400).json({ status: 'error', message: 'Missing chatId or message' });
    }

    if (clientStatus !== 'READY' && clientStatus !== 'AUTHENTICATED') {
        return res.status(503).json({ 
            status: 'error', 
            message: `WhatsApp bridge is not ready. Current status: ${clientStatus}` 
        });
    }

    try {
        let formattedChatId = chatId.toString().trim();
        let targetId = formattedChatId;

        if (!targetId.endsWith('@c.us') && !targetId.endsWith('@g.us') && !targetId.endsWith('@lid')) {
            if (targetId.startsWith('75179') || targetId.length > 13) {
                targetId = `${targetId}@lid`;
            } else {
                targetId = `${targetId}@c.us`;
            }
        }

        // Try resolving WID via getNumberId if it's a standard phone number (@c.us) with a 3s timeout
        if (targetId.endsWith('@c.us') && client) {
            try {
                const cleanPhone = targetId.replace('@c.us', '').replace('+', '');
                if (!cleanPhone.startsWith('75179') && cleanPhone.length <= 12) {
                    const numDetails = await Promise.race([
                        client.getNumberId(cleanPhone),
                        new Promise((_, reject) => setTimeout(() => reject(new Error('getNumberId timeout')), 3000))
                    ]);
                    if (numDetails && numDetails._serialized) {
                        targetId = numDetails._serialized;
                        console.log(`[WhatsApp Bridge] getNumberId resolved ${chatId} -> ${targetId}`);
                        if (targetId.includes('@lid')) {
                            const cleanLid = targetId.split('@')[0];
                            saveLidMapping(cleanLid, cleanPhone);
                            console.log(`[WhatsApp Bridge] Cached getNumberId LID mapping: ${cleanLid} -> ${cleanPhone}`);
                        }
                    }
                }
            } catch (numErr) {
                console.warn(`[WhatsApp Bridge] getNumberId lookup failed for ${chatId}: ${numErr.message}`);
            }
        }

        console.log(`[WhatsApp Bridge] Sending message to ${targetId}...`);
        let sentMsg = null;
        
        const sendWithTimeout = (destId, msgText, timeoutMs = 10000) => {
            return Promise.race([
                client.sendMessage(destId, msgText),
                new Promise((_, reject) => setTimeout(() => reject(new Error(`sendMessage timed out after ${timeoutMs}ms`)), timeoutMs))
            ]);
        };

        try {
            sentMsg = await sendWithTimeout(targetId, message, 10000);
        } catch (firstErr) {
            console.warn(`[WhatsApp Bridge] Primary send to ${targetId} failed: ${firstErr.message}`);
            if (targetId.endsWith('@c.us')) {
                const altId = targetId.replace('@c.us', '@lid');
                console.log(`[WhatsApp Bridge] Retrying send with LID format ${altId}...`);
                sentMsg = await sendWithTimeout(altId, message, 8000);
                targetId = altId;
            } else if (targetId.endsWith('@lid')) {
                const altId = targetId.replace('@lid', '@c.us');
                console.log(`[WhatsApp Bridge] Retrying send with c.us format ${altId}...`);
                sentMsg = await sendWithTimeout(altId, message, 8000);
                targetId = altId;
            } else {
                throw firstErr;
            }
        }

        return res.json({
            status: 'success',
            idMessage: (sentMsg && sentMsg.id) ? sentMsg.id.id : null,
            chatId: targetId
        });
    } catch (err) {
        console.error(`[WhatsApp Bridge] Failed to send message to ${chatId}:`, err);
        return res.status(500).json({ status: 'error', message: err.message });
    }
});

// Start express server and WhatsApp Client
app.listen(PORT, () => {
    console.log(`[WhatsApp Bridge] HTTP Server listening on port ${PORT}`);
    startClient();
});
