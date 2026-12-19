#!/usr/bin/env node
'use strict';

const assert = require('assert');
const fs = require('fs');
const http = require('http');
const os = require('os');
const path = require('path');
const { execFileSync } = require('child_process');

const args = process.argv.slice(2);
let stagingDir = process.env.AGY_ZH_STAGING || path.join(os.tmpdir(), 'agy-zh-test-staging');
for (let i = 0; i < args.length; i++) {
    if (args[i] === '--staging' && args[i + 1]) {
        stagingDir = path.resolve(args[i + 1]);
        i++;
    }
}
const distDir = path.join(stagingDir, 'dist');

const CORE_15 = [
    'main.js',
    'preload.js',
    'menu.js',
    'tray.js',
    'ipcHandlers.js',
    'customWindowControls.js',
    'updater.js',
    'provisionSplash.js',
    'wsl.js',
    'ideInstall/wizardHtml.js',
    'deviceChooser.js',
    'webviewPopupSecurity.js',
    'computer/computerTray.js',
    'computer/desktopTrayController.js',
    'languageServer.js',
];

let passed = 0;
let failed = 0;

async function test(name, fn) {
    try {
        await fn();
        passed++;
        console.log(`  [PASS] ${name}`);
    } catch (err) {
        failed++;
        console.error(`  [FAIL] ${name}`);
        console.error(`         ${err && err.stack ? err.stack : err}`);
    }
}

function httpGet(url) {
    return new Promise((resolve, reject) => {
        const req = http.get(url, (res) => {
            const chunks = [];
            res.on('data', (c) => chunks.push(c));
            res.on('end', () => {
                resolve({
                    statusCode: res.statusCode,
                    headers: res.headers,
                    body: Buffer.concat(chunks).toString('utf8'),
                });
            });
        });
        req.on('error', reject);
        req.setTimeout(5000, () => {
            req.destroy(new Error('HTTP test request timeout'));
        });
    });
}

function extractBetween(text, startMarker, endMarker, label) {
    const s = text.indexOf(startMarker);
    const e = text.indexOf(endMarker);
    assert(s !== -1, `Missing start marker ${startMarker} in ${label}`);
    assert(e !== -1 && e > s, `Missing end marker ${endMarker} in ${label}`);
    return text.slice(s, e + endMarker.length);
}

// ---------------------------------------------------------------------------
// Minimal DOM + MutationObserver mock for testing real preload.js verbatim
// ---------------------------------------------------------------------------

function createMockDom(initialLang = 'en') {
    const observers = [];

    class MockClassList {
        constructor(el) {
            this._el = el;
        }
        _tokens() {
            return String(this._el.className || '').split(/\s+/).filter(Boolean);
        }
        contains(name) {
            return this._tokens().includes(name);
        }
    }

    function notify(record) {
        for (const obs of observers) {
            if (!obs._active) continue;
            if (record.type === 'attributes') {
                if (!obs._opts.attributes) continue;
                if (obs._opts.attributeFilter && !obs._opts.attributeFilter.includes(record.attributeName)) continue;
                if (obs._target === record.target || (obs._opts.subtree && isDescendant(obs._target, record.target))) {
                    obs._cb([record]);
                }
            } else if (record.type === 'characterData') {
                if (!obs._opts.characterData) continue;
                if (obs._target === record.target || (obs._opts.subtree && isDescendant(obs._target, record.target))) {
                    obs._cb([record]);
                }
            } else if (record.type === 'childList') {
                if (!obs._opts.childList) continue;
                if (obs._target === record.target || (obs._opts.subtree && isDescendant(obs._target, record.target))) {
                    obs._cb([record]);
                }
            }
        }
    }

    function isDescendant(ancestor, node) {
        let cur = node ? node.parentNode : null;
        while (cur) {
            if (cur === ancestor) return true;
            cur = cur.parentNode;
        }
        return false;
    }

    class MockNode {
        constructor(nodeType) {
            this.nodeType = nodeType;
            this.parentNode = null;
            this.parentElement = null;
            this.childNodes = [];
        }
        appendChild(child) {
            child.parentNode = this;
            child.parentElement = this.nodeType === 1 ? this : null;
            this.childNodes.push(child);
            notify({ type: 'childList', target: this, addedNodes: [child] });
            return child;
        }
    }

    class MockText extends MockNode {
        constructor(val) {
            super(3);
            this._val = val;
        }
        get nodeValue() {
            return this._val;
        }
        set nodeValue(v) {
            const old = this._val;
            this._val = v;
            if (old !== v) {
                notify({ type: 'characterData', target: this });
            }
        }
        get textContent() {
            return this._val;
        }
    }

    class MockElement extends MockNode {
        constructor(tagName, attrs = {}) {
            super(1);
            this.tagName = String(tagName).toUpperCase();
            this._attrs = Object.assign({}, attrs);
            this.className = attrs.class || attrs.className || '';
            this.classList = new MockClassList(this);
            this.isContentEditable = Boolean(attrs.contenteditable && attrs.contenteditable !== 'false');
        }
        getAttribute(name) {
            return Object.prototype.hasOwnProperty.call(this._attrs, name) ? this._attrs[name] : null;
        }
        setAttribute(name, val) {
            const s = String(val);
            const prev = this._attrs[name];
            this._attrs[name] = s;
            if (name === 'class') this.className = s;
            if (name === 'contenteditable') this.isContentEditable = s !== 'false';
            if (prev !== s) {
                notify({ type: 'attributes', target: this, attributeName: name });
            }
        }
        get textContent() {
            return this.childNodes
                .map((c) => (c.nodeType === 3 ? c.nodeValue : c.textContent))
                .join('');
        }
    }

    class MockMutationObserver {
        constructor(cb) {
            this._cb = cb;
            this._active = false;
            this._target = null;
            this._opts = {};
            observers.push(this);
        }
        observe(target, opts) {
            this._target = target;
            this._opts = opts || {};
            this._active = true;
        }
        disconnect() {
            this._active = false;
        }
    }

    const html = new MockElement('HTML', { lang: initialLang });
    const body = new MockElement('BODY');
    html.appendChild(body);
    const doc = {
        nodeType: 9,
        documentElement: html,
        body,
        readyState: 'complete',
        addEventListener() {},
        createElement: (tag, attrs) => new MockElement(tag, attrs),
        createTextNode: (t) => new MockText(t),
    };
    return { document: doc, MutationObserver: MockMutationObserver, html, body };
}

function createMockLocalStorage(initial = {}) {
    const store = Object.assign({}, initial);
    return {
        getItem: (k) => (Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null),
        setItem: (k, v) => { store[k] = String(v); },
        removeItem: (k) => { delete store[k]; },
    };
}

// ---------------------------------------------------------------------------
// Main test runner
// ---------------------------------------------------------------------------

(async () => {
    console.log(`=== AGY-ZH Portable Integration Test Suite ===`);
    console.log(`Staging dist: ${distDir}\n`);

    assert(fs.existsSync(distDir), `Staging dist directory not found: ${distDir}`);

    console.log('1. Syntax check (node --check) on all 15 patched modules');
    for (const rel of CORE_15) {
        const full = path.join(distDir, rel);
        await test(`node --check dist/${rel}`, () => {
            assert(fs.existsSync(full), `Missing patched file: ${full}`);
            execFileSync(process.execPath, ['--check', full], { stdio: 'pipe' });
        });
    }

    console.log('\n2. Live loopback HTTP override server tests (real main.js code verbatim)');
    const mainJs = fs.readFileSync(path.join(distDir, 'main.js'), 'utf8');
    const hookSnippet = extractBetween(
        mainJs,
        '// __AGY_ZH_OVERRIDE_SERVER_START__',
        '// __AGY_ZH_OVERRIDE_SERVER_END__',
        'dist/main.js'
    );

    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'agy-zh-test-'));
    const bundledPath = path.join(tmpDir, 'zh_overrides_default.json');
    const userPath = path.join(tmpDir, 'agy-zh-overrides.json');

    let upstreamStatus = 200;
    const upstreamCatalog = {
        '1001': {
            message: '你好，$NAME$！',
            placeholders: { NAME: { content: '$1', example: 'World' } },
        },
        '1002': { message: '上游词条' },
        '1003': { message: '仅默认覆盖' },
        '1004': { message: '用户会覆盖我' },
    };
    const upstreamServer = http.createServer((req, res) => {
        if (req.url && req.url.startsWith('/i18n/zh-CN.json')) {
            if (upstreamStatus !== 200) {
                res.writeHead(upstreamStatus);
                res.end('upstream error');
                return;
            }
            res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
            res.end(JSON.stringify(upstreamCatalog));
            return;
        }
        res.writeHead(404);
        res.end('not found');
    });

    await new Promise((resolve) => upstreamServer.listen(0, '127.0.0.1', resolve));
    const upstreamPort = upstreamServer.address().port;

    try {
        // Write initial bundled defaults + user overrides
        fs.writeFileSync(
            bundledPath,
            JSON.stringify({
                _meta: { version: 'test' },
                overrides: {
                    '1003': '默认覆盖生效',
                    '1004': '默认版本（应被用户覆盖）',
                },
            }),
            'utf8'
        );
        fs.writeFileSync(
            userPath,
            JSON.stringify({
                _comment: 'skip me',
                overrides: {
                    '1001': '嗨，$NAME$（用户定制）',
                    '1004': { message: '用户覆盖生效' },
                },
            }),
            'utf8'
        );

        let registeredHandler = null;
        let registeredFilter = null;
        const mockElectron = {
            app: { getPath: () => tmpDir },
            session: {
                defaultSession: {
                    webRequest: {
                        onBeforeRequest(filter, handler) {
                            registeredFilter = filter;
                            registeredHandler = handler;
                        },
                    },
                },
            },
        };

        // Run real hook code verbatim with AGY_ZH_DISABLED unset
        const activeEnv = Object.assign({}, process.env);
        delete activeEnv.AGY_ZH_DISABLED;
        const runner = new Function('require', 'electron_1', 'process', '__dirname', 'console', hookSnippet);
        runner(require, mockElectron, { env: activeEnv }, tmpDir, console);

        // Wait for loopback server to finish binding
        const srcUrl = `http://127.0.0.1:${upstreamPort}/i18n/en.json?v=1`;
        let redirectURL = '';
        for (let i = 0; i < 50; i++) {
            assert(registeredHandler, 'onBeforeRequest was not registered');
            registeredHandler({ url: srcUrl }, (resp) => {
                redirectURL = resp.redirectURL || '';
            });
            if (redirectURL.includes('/i18n-zh?src=')) break;
            await new Promise((r) => setTimeout(r, 10));
        }

        await test('Registers expected URL filter including localhost/127.0.0.1/gstatic/usercontent', () => {
            assert(registeredFilter && Array.isArray(registeredFilter.urls));
            assert(registeredFilter.urls.some((u) => u.includes('127.0.0.1')));
            assert(registeredFilter.urls.some((u) => u.includes('localhost')));
            assert(registeredFilter.urls.some((u) => u.includes('antigravity.static.usercontent.goog')));
            assert(registeredFilter.urls.some((u) => u.includes('www.gstatic.com')));
        });

        await test('Redirects /i18n/en.json to loopback /i18n-zh?src=...', () => {
            assert(redirectURL.startsWith('http://127.0.0.1:'), `Unexpected redirect: ${redirectURL}`);
            assert(redirectURL.includes('/i18n-zh?src='), `Missing /i18n-zh path: ${redirectURL}`);
        });

        const proxyBase = new URL(redirectURL).origin;

        await test('Merges upstream + bundled defaults + live user overrides & preserves placeholders', async () => {
            const resp = await httpGet(redirectURL);
            assert.strictEqual(resp.statusCode, 200);
            assert.strictEqual(resp.headers['cache-control'], 'no-store');
            assert.strictEqual(resp.headers['access-control-allow-origin'], '*');
            const data = JSON.parse(resp.body);
            assert.strictEqual(data['1001'].message, '嗨，$NAME$（用户定制）');
            assert.deepStrictEqual(data['1001'].placeholders, { NAME: { content: '$1', example: 'World' } });
            assert.strictEqual(data['1002'].message, '上游词条');
            assert.strictEqual(data['1003'].message, '默认覆盖生效');
            assert.strictEqual(data['1004'].message, '用户覆盖生效');
            assert.strictEqual(data['_comment'], undefined);
        });

        await test('Hot-reloads edited agy-zh-overrides.json immediately without restart', async () => {
            fs.writeFileSync(
                userPath,
                JSON.stringify({
                    '1002': '热重载成功！',
                    '1001': {
                        message: '自定义 $NAME$',
                        placeholders: { NAME: { content: '$1', example: 'AGY' } },
                    },
                }),
                'utf8'
            );
            const resp = await httpGet(redirectURL);
            assert.strictEqual(resp.statusCode, 200);
            const data = JSON.parse(resp.body);
            assert.strictEqual(data['1002'].message, '热重载成功！');
            assert.strictEqual(data['1001'].message, '自定义 $NAME$');
            assert.strictEqual(data['1001'].placeholders.NAME.example, 'AGY');
            assert.strictEqual(data['1003'].message, '默认覆盖生效');
        });

        await test('Gracefully ignores malformed user agy-zh-overrides.json', async () => {
            fs.writeFileSync(userPath, '{ this is broken json !!!', 'utf8');
            const resp = await httpGet(redirectURL);
            assert.strictEqual(resp.statusCode, 200);
            const data = JSON.parse(resp.body);
            assert.strictEqual(data['1002'].message, '上游词条');
            assert.strictEqual(data['1003'].message, '默认覆盖生效');
        });

        await test('Rejects SSRF / disallowed origins and non-/i18n/en.json paths with 400', async () => {
            const badUrls = [
                'http://evil.example.com/i18n/en.json',
                'https://127.0.0.1.evil.com/i18n/en.json',
                'http://user:pass@127.0.0.1:80/i18n/en.json',
                `http://127.0.0.1:${upstreamPort}/secret.json`,
                'https://www.gstatic.com:8443/app/i18n/en.json',
                'file:///C:/Windows/win.ini',
            ];
            for (const bad of badUrls) {
                const resp = await httpGet(`${proxyBase}/i18n-zh?src=${encodeURIComponent(bad)}`);
                assert.strictEqual(resp.statusCode, 400, `Expected 400 for ${bad}, got ${resp.statusCode}`);
            }
        });

        await test('Falls back to 302 redirect to zh-CN.json on upstream error', async () => {
            upstreamStatus = 502;
            const resp = await httpGet(redirectURL);
            upstreamStatus = 200;
            assert.strictEqual(resp.statusCode, 302);
            assert.strictEqual(
                resp.headers['location'],
                `http://127.0.0.1:${upstreamPort}/i18n/zh-CN.json?v=1`
            );
        });

        await test('Does not register hook when AGY_ZH_DISABLED=1', () => {
            let called = false;
            const disabledElectron = {
                app: { getPath: () => tmpDir },
                session: {
                    defaultSession: {
                        webRequest: {
                            onBeforeRequest() {
                                called = true;
                            },
                        },
                    },
                },
            };
            runner(require, disabledElectron, { env: { AGY_ZH_DISABLED: '1' } }, tmpDir, console);
            assert.strictEqual(called, false, 'Hook must not register when AGY_ZH_DISABLED=1');
        });
    } finally {
        upstreamServer.close();
        fs.rmSync(tmpDir, { recursive: true, force: true });
    }

    console.log('\n3. Slim preload.js DOM, immunity, and lang-lock tests');
    const preloadJs = fs.readFileSync(path.join(distDir, 'preload.js'), 'utf8');
    const preloadSnippet = extractBetween(
        preloadJs,
        '// __AGY_ZH_PRELOAD_START__',
        '// __AGY_ZH_PRELOAD_END__',
        'dist/preload.js'
    );

    const runPreloadWith = (mockEnv, opts = {}) => {
        const g = {};
        const fn = new Function(
            'globalThis',
            'document',
            'MutationObserver',
            'localStorage',
            'process',
            preloadSnippet
        );
        fn(
            g,
            mockEnv.document,
            mockEnv.MutationObserver,
            createMockLocalStorage(opts.localStorage || {}),
            { env: opts.env || {} }
        );
    };

    const SINGLE_WORDS = [
        'Plan', 'Run', 'Open', 'Close', 'Review', 'High', 'Low',
        'Fast', 'Active', 'Default', 'Clear', 'Back', 'Next', 'No', 'Yes',
    ];

    await test('Zero single-word keys in EXACT_MAP and zero DOM misfires', () => {
        const env = createMockDom('en');
        const nodes = SINGLE_WORDS.map((w) => {
            const span = env.document.createElement('span');
            const t = env.document.createTextNode(w);
            span.appendChild(t);
            env.body.appendChild(span);
            return [w, t];
        });
        runPreloadWith(env);
        for (const [w, t] of nodes) {
            assert.strictEqual(t.nodeValue, w, `Single word "${w}" was misfired to "${t.nodeValue}"`);
        }
    });

    await test('Anchored regex rules translate Thought/agent status strings cleanly', () => {
        const env = createMockDom('en');
        const cases = [
            ['Thought for 12.5s', '已思考 12.5 秒'],
            ['Thought for 2m 30s', '已思考 2 分 30 秒'],
            ['Thought for less than a second', '思考耗时不足 1 秒'],
            ['Thinking...', '思考中…'],
            ['No agents running', '暂无运行中的 Agent'],
            ['3 agents running', '3 个 Agent 运行中'],
            ['Running 1 agent', '正在运行 1 个 Agent'],
        ];
        const nodes = cases.map(([src, expected]) => {
            const div = env.document.createElement('div');
            const t = env.document.createTextNode(src);
            div.appendChild(t);
            env.body.appendChild(div);
            return [src, expected, t];
        });
        runPreloadWith(env);
        for (const [src, expected, t] of nodes) {
            assert.strictEqual(t.nodeValue, expected, `For "${src}" expected "${expected}", got "${t.nodeValue}"`);
        }
    });

    await test('Full physical immunity for CODE/PRE/TEXTAREA/INPUT/contenteditable/editors/prose', () => {
        const env = createMockDom('en');
        const immuneTagNodes = ['CODE', 'PRE', 'KBD', 'SAMP', 'VAR', 'SCRIPT', 'STYLE', 'TEXTAREA', 'INPUT', 'SVG', 'CANVAS'].map((tag) => {
            const el = env.document.createElement(tag, { 'aria-label': 'Thought for 5s', placeholder: 'Thought for 5s' });
            const t = env.document.createTextNode('Thought for 5s');
            el.appendChild(t);
            env.body.appendChild(el);
            return [tag, el, t];
        });
        const immuneAttrNodes = [
            env.document.createElement('div', { contenteditable: 'true' }),
            env.document.createElement('div', { class: 'xterm' }),
            env.document.createElement('div', { class: 'monaco-editor' }),
            env.document.createElement('div', { class: 'cm-editor' }),
            env.document.createElement('div', { class: 'cm-content' }),
            env.document.createElement('div', { class: 'hljs' }),
            env.document.createElement('div', { class: 'prose' }),
            env.document.createElement('div', { class: 'markdown-body' }),
        ].map((el) => {
            const inner = env.document.createElement('span');
            const t = env.document.createTextNode('Thought for 9s');
            inner.appendChild(t);
            el.appendChild(inner);
            env.body.appendChild(el);
            return [el.className || 'contenteditable', t];
        });
        // Explicit UI button inside markdown-body MAY translate
        const md = env.document.createElement('div', { class: 'markdown-body' });
        const btn = env.document.createElement('button');
        const btnText = env.document.createTextNode('Thought for 3s');
        btn.appendChild(btnText);
        md.appendChild(btn);
        env.body.appendChild(md);

        runPreloadWith(env);

        for (const [tag, el, t] of immuneTagNodes) {
            assert.strictEqual(t.nodeValue, 'Thought for 5s', `Tag <${tag}> was NOT immune!`);
            assert.strictEqual(el.getAttribute('aria-label'), 'Thought for 5s', `Tag <${tag}> attr was NOT immune!`);
        }
        for (const [label, t] of immuneAttrNodes) {
            assert.strictEqual(t.nodeValue, 'Thought for 9s', `Container "${label}" was NOT immune!`);
        }
        assert.strictEqual(btnText.nodeValue, '已思考 3 秒', 'Explicit <button> inside .markdown-body should translate');
    });

    await test('Locks <html lang="zh-CN"> and recovers when reset to "en"', () => {
        const env = createMockDom('en');
        runPreloadWith(env);
        assert.strictEqual(env.html.getAttribute('lang'), 'zh-CN');
        env.html.setAttribute('lang', 'en');
        assert.strictEqual(env.html.getAttribute('lang'), 'zh-CN', 'MutationObserver failed to restore lang="zh-CN"');
    });

    await test('Skipped cleanly when localStorage agy_zh_disabled === "1"', () => {
        const env = createMockDom('en');
        const t = env.document.createTextNode('Thought for 7s');
        const div = env.document.createElement('div');
        div.appendChild(t);
        env.body.appendChild(div);
        runPreloadWith(env, { localStorage: { agy_zh_disabled: '1' } });
        assert.strictEqual(env.html.getAttribute('lang'), 'en');
        assert.strictEqual(t.nodeValue, 'Thought for 7s');
    });

    console.log('\n4. ipcHandlers.js buildContextMenuTemplate tests');
    const ipcJs = fs.readFileSync(path.join(distDir, 'ipcHandlers.js'), 'utf8');
    const ctxStart = ipcJs.indexOf('const CONTEXT_MENU_LABELS =');
    const ctxEnd = ipcJs.indexOf('/**\n * Registers all IPC handlers');
    const ctxEndAlt = ctxEnd !== -1 ? ctxEnd : ipcJs.indexOf('/**\r\n * Registers all IPC handlers');
    assert(ctxStart !== -1 && ctxEndAlt > ctxStart, 'Could not locate buildContextMenuTemplate block in ipcHandlers.js');
    const ctxSnippet = ipcJs.slice(ctxStart, ctxEndAlt);

    await test('Translates context menu labels & submenus while preserving item.id and onSelect(item.id)', () => {
        const buildFn = new Function('process', `${ctxSnippet}\nreturn buildContextMenuTemplate;`)({ env: {} });
        const clicked = [];
        const tpl = buildFn([
            { id: 'act-rename', label: 'Rename Conversation' },
            { type: 'separator' },
            {
                id: 'act-diff',
                label: 'View Diff',
                type: 'submenu',
                submenu: [{ id: 'act-copy-path', label: 'Copy Path' }],
            },
            { id: 'act-custom', label: 'Custom Unknown Label' },
        ], (id) => clicked.push(id));

        assert.strictEqual(tpl[0].id, 'act-rename');
        assert.strictEqual(tpl[0].label, '重命名对话');
        tpl[0].click();
        assert.strictEqual(tpl[1].type, 'separator');
        assert.strictEqual(tpl[2].id, 'act-diff');
        assert.strictEqual(tpl[2].label, '查看 Diff');
        assert.strictEqual(tpl[2].submenu[0].id, 'act-copy-path');
        assert.strictEqual(tpl[2].submenu[0].label, '复制路径');
        tpl[2].submenu[0].click();
        assert.strictEqual(tpl[3].label, 'Custom Unknown Label');
        assert.deepStrictEqual(clicked, ['act-rename', 'act-copy-path']);
    });

    await test('Respects AGY_ZH_DISABLED=1 in buildContextMenuTemplate', () => {
        const buildFn = new Function('process', `${ctxSnippet}\nreturn buildContextMenuTemplate;`)({ env: { AGY_ZH_DISABLED: '1' } });
        const tpl = buildFn([{ id: 'r1', label: 'Rename Conversation' }], () => {});
        assert.strictEqual(tpl[0].label, 'Rename Conversation');
    });

    console.log('\n5. Safety invariants (updater, customWindowControls, menu, webviewPopupSecurity)');
    await test('updater.js preserves MenuUpdateStep English enum keys', () => {
        const txt = fs.readFileSync(path.join(distDir, 'updater.js'), 'utf8');
        assert(txt.includes('MenuUpdateStep["CheckForUpdates"] = "Check for Updates";'));
        assert(txt.includes('MenuUpdateStep["RestartToUpdate"] = "Restart to Update";'));
        assert(txt.includes("message: '当前已是最新版本，暂无可用更新'"));
    });
    await test('customWindowControls.js preserves WINDOW_CONTROL_ACTIONS', () => {
        const txt = fs.readFileSync(path.join(distDir, 'customWindowControls.js'), 'utf8');
        assert(txt.includes("minimize: '最小化'"));
        assert(txt.includes("maximize: '最大化'"));
        assert(txt.includes("close: '关闭'"));
        assert(txt.includes("'minimize'") && txt.includes("'maximize'") && txt.includes("'close'"));
    });
    await test('menu.js preserves top-level File/View/Help menu lookups', () => {
        const txt = fs.readFileSync(path.join(distDir, 'menu.js'), 'utf8');
        assert(txt.includes("item.label === 'View'"));
        assert(txt.includes("addItemToSubmenu(menu, 'File', 0,"));
        assert(txt.includes("addItemToSubmenu(menu, 'Help', 0,"));
        assert(txt.includes("label: '切换开发者工具'"));
    });
    await test('webviewPopupSecurity.js preserves role on cut/copy/paste/selectAll', () => {
        const txt = fs.readFileSync(path.join(distDir, 'webviewPopupSecurity.js'), 'utf8');
        assert(txt.includes("{ role: 'cut', label: '剪切', enabled: canCut }"));
        assert(txt.includes("{ role: 'copy', label: '复制', enabled: canCopy }"));
        assert(txt.includes("{ role: 'paste', label: '粘贴', enabled: canPaste }"));
        assert(txt.includes("{ role: 'selectAll', label: '全选', enabled: canSelectAll }"));
    });

    console.log(`\n=== Summary: ${passed} passed, ${failed} failed ===`);
    if (failed > 0) {
        process.exit(1);
    }
})().catch((err) => {
    console.error(err);
    process.exit(1);
});
