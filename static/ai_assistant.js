/*
 * In-app AI business assistant widget.
 *
 * A floating launcher opens a conversation panel (full-screen sheet on phones).
 * Answers stream over SSE from /api/ai/chat/stream, cite the reports they came
 * from, and can be stopped. All data access is read-only and permission-gated
 * on the server; this file only renders.
 *
 * Every piece of server text is inserted with textContent or after escaping.
 */
(function () {
    'use strict';
    if (document.getElementById('gai-panel') || window.__printerAIWidget) return;
    window.__printerAIWidget = true;

    // ------------------------------------------------------------------ config
    var AI_IDLE_TIMEOUT_MS = 60000;      // abort when no data arrives for this long
    var MAX_THREAD_MESSAGES = 8;         // last 4 turns are sent as history
    var STAGE_INTERVAL_MS = 2200;        // how often the "working" label changes
    var STAGES = ['Checking which reports you can see…', 'Reading report data…', 'Comparing the numbers…', 'Writing the answer…'];
    var STARTERS = [
        { icon: 'wallet', text: 'কোন কাস্টমারের কাছে টাকা বাকি আছে?', lang: 'bn' },
        { icon: 'package', text: 'Which products should we restock?', lang: 'en' },
        { icon: 'trend', text: 'এই মাসে বিক্রি কেমন হয়েছে?', lang: 'bn' },
        { icon: 'users', text: 'Who are our most profitable customers this year?', lang: 'en' }
    ];

    // ------------------------------------------------------------------ icons
    function svg(paths, size) {
        var s = size || 18;
        return '<svg xmlns="http://www.w3.org/2000/svg" width="' + s + '" height="' + s + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + paths + '</svg>';
    }
    var ICONS = {
        sparkle: svg('<path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z"/>'),
        close: svg('<path d="M18 6 6 18"/><path d="m6 6 12 12"/>'),
        history: svg('<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l3 2"/>'),
        plus: svg('<path d="M12 5v14"/><path d="M5 12h14"/>'),
        expand: svg('<path d="M15 3h6v6"/><path d="M9 21H3v-6"/><path d="M21 3l-7 7"/><path d="M3 21l7-7"/>'),
        shrink: svg('<path d="M4 14h6v6"/><path d="M20 10h-6V4"/><path d="M14 10l7-7"/><path d="M3 21l7-7"/>'),
        send: svg('<path d="M5 12h14"/><path d="m13 6 6 6-6 6"/>'),
        stop: '<svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="5" width="14" height="14" rx="3" fill="currentColor"/></svg>',
        back: svg('<path d="m15 18-6-6 6-6"/>'),
        copy: svg('<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/>', 15),
        check: svg('<path d="M20 6 9 17l-5-5"/>', 15),
        report: svg('<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/><path d="M9 14h6"/><path d="M9 17h4"/>', 13),
        wallet: svg('<path d="M19 7V5a2 2 0 0 0-2-2H5a2 2 0 0 0 0 4h14a2 2 0 0 1 2 2v3"/><path d="M3 5v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-3"/><path d="M18 12h4v4h-4a2 2 0 0 1 0-4z"/>', 16),
        package: svg('<path d="m7.5 4.3 9 5.2"/><path d="M21 8a2 2 0 0 0-1-1.7l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.7l7 4a2 2 0 0 0 2 0l7-4a2 2 0 0 0 1-1.7z"/><path d="M3.3 7 12 12l8.7-5"/><path d="M12 22V12"/>', 16),
        trend: svg('<path d="m22 7-8.5 8.5-5-5L2 17"/><path d="M16 7h6v6"/>', 16),
        users: svg('<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.9"/><path d="M16 3.1a4 4 0 0 1 0 7.8"/>', 16),
        bulb: svg('<path d="M9 18h6"/><path d="M10 22h4"/><path d="M12 2a7 7 0 0 0-4 12.7c.6.5 1 1.3 1 2.3h6c0-1 .4-1.8 1-2.3A7 7 0 0 0 12 2z"/>', 16),
        chart: svg('<path d="M3 3v18h18"/><path d="M7 15l4-4 3 3 5-6"/>', 16),
        search: svg('<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/>', 15),
        shield: svg('<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>', 12)
    };

    // ------------------------------------------------------------------ styles
    var css = [
        '#gai-root{--g-bg:#0a0e18;--g-surface:#121829;--g-surface-2:#182036;--g-line:rgba(255,255,255,.08);--g-line-strong:rgba(255,255,255,.14);',
        '--g-text:#e9edf6;--g-muted:#8d96ab;--g-faint:#5d667c;--g-a1:#7c9cff;--g-a2:#b38bff;--g-a3:#5eead4;--g-danger:#ff8f8f;',
        '--g-ease:cubic-bezier(.16,1,.3,1);font-family:"Plus Jakarta Sans","Noto Sans Bengali",system-ui,-apple-system,"Segoe UI",sans-serif;-webkit-font-smoothing:antialiased}',
        '#gai-root *,#gai-root *::before,#gai-root *::after{box-sizing:border-box}',
        '#gai-root [hidden]{display:none!important}',
        '#gai-root button{font:inherit;color:inherit;cursor:pointer;background:none;border:0}',
        '#gai-root :focus-visible{outline:2px solid var(--g-a1);outline-offset:2px;border-radius:10px}',

        /* launcher */
        '.gai-launch{position:fixed;right:24px;bottom:24px;z-index:60;display:flex;align-items:center;gap:10px;height:54px;padding:0 20px 0 8px;border-radius:999px;',
        'background:linear-gradient(#0d1322,#0d1322) padding-box,linear-gradient(120deg,var(--g-a1),var(--g-a2),var(--g-a3)) border-box;border:1.5px solid transparent!important;',
        'color:#fff;box-shadow:0 18px 40px -14px rgba(76,96,200,.65),0 2px 6px rgba(0,0,0,.25);transition:transform .35s var(--g-ease),box-shadow .35s var(--g-ease)}',
        '.gai-launch:hover{transform:translateY(-2px);box-shadow:0 24px 48px -14px rgba(124,108,255,.75),0 2px 6px rgba(0,0,0,.25)}',
        '.gai-launch:active{transform:scale(.97)}',
        '.gai-launch-label{font-size:13.5px;font-weight:700;letter-spacing:-.01em}',
        '.gai-launch-label small{display:block;font-size:10.5px;font-weight:600;color:var(--g-muted);letter-spacing:0}',
        '.gai-launch[aria-expanded="true"]{opacity:0;pointer-events:none;transform:scale(.9)}',

        /* orb avatar */
        '.gai-orb{position:relative;width:38px;height:38px;border-radius:50%;flex:none;display:grid;place-items:center;color:#fff;',
        'background:conic-gradient(from 0deg,var(--g-a1),var(--g-a2),var(--g-a3),var(--g-a1));animation:gai-spin 8s linear infinite}',
        '.gai-orb::after{content:"";position:absolute;inset:3px;border-radius:50%;background:radial-gradient(circle at 35% 30%,#2a3560,#0d1322 70%)}',
        '.gai-orb>svg{position:relative;z-index:1;animation:gai-spin 8s linear infinite reverse}',
        '.gai-orb.sm{width:28px;height:28px}.gai-orb.sm>svg{width:14px;height:14px}',
        '.gai-orb.lg{width:64px;height:64px}.gai-orb.lg>svg{width:28px;height:28px}',
        '.gai-orb.pulse{box-shadow:0 0 0 0 rgba(124,156,255,.5);animation:gai-spin 8s linear infinite,gai-pulse 1.8s var(--g-ease) infinite}',
        '@keyframes gai-spin{to{transform:rotate(360deg)}}',
        '@keyframes gai-pulse{0%{box-shadow:0 0 0 0 rgba(124,156,255,.45)}100%{box-shadow:0 0 0 12px rgba(124,156,255,0)}}',

        /* panel */
        '.gai-panel{position:fixed;right:24px;bottom:24px;z-index:61;width:420px;height:min(680px,calc(100vh - 48px));display:flex;flex-direction:column;overflow:hidden;',
        'color:var(--g-text);background:radial-gradient(520px 260px at 100% -10%,rgba(124,156,255,.18),transparent 70%),radial-gradient(420px 240px at -10% 110%,rgba(94,234,212,.10),transparent 70%),var(--g-bg);',
        'border:1px solid var(--g-line-strong);border-radius:24px;box-shadow:0 40px 90px -30px rgba(0,0,0,.7),0 0 0 1px rgba(0,0,0,.2);',
        'transform-origin:bottom right;transition:width .4s var(--g-ease),height .4s var(--g-ease)}',
        '.gai-panel[hidden]{display:none}',
        '.gai-panel.is-open{animation:gai-open .42s var(--g-ease) both}',
        '.gai-panel.is-wide{width:min(760px,calc(100vw - 48px));height:calc(100vh - 48px)}',
        '@keyframes gai-open{from{opacity:0;transform:translateY(14px) scale(.96)}to{opacity:1;transform:none}}',

        '.gai-head{display:flex;align-items:center;gap:12px;padding:16px 14px 14px 18px;border-bottom:1px solid var(--g-line);background:rgba(10,14,24,.55);backdrop-filter:blur(14px)}',
        '.gai-head-text{flex:1;min-width:0}',
        '.gai-title{margin:0;font-size:15px;font-weight:800;letter-spacing:-.02em;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
        '.gai-sub{display:flex;align-items:center;gap:6px;margin-top:2px;font-size:11.5px;color:var(--g-muted);white-space:nowrap;overflow:hidden}',
        '.gai-sub>span:last-child{overflow:hidden;text-overflow:ellipsis}',
        '.gai-dot{width:6px;height:6px;border-radius:50%;background:var(--g-a3);box-shadow:0 0 8px var(--g-a3)}',
        '.gai-icon-btn{width:34px;height:34px;display:grid;place-items:center;border-radius:11px;color:var(--g-muted);transition:background .2s,color .2s}',
        '.gai-icon-btn:hover{background:rgba(255,255,255,.07);color:var(--g-text)}',
        '.gai-icon-btn[disabled]{opacity:.4;cursor:not-allowed}',

        /* body */
        '.gai-body{position:relative;flex:1;min-height:0}',
        '.gai-scroll{position:absolute;inset:0;overflow-y:auto;padding:20px 18px 12px;scroll-behavior:smooth;scrollbar-width:thin;scrollbar-color:rgba(255,255,255,.12) transparent}',
        '.gai-view[hidden]{display:none}',

        /* welcome */
        '.gai-welcome{display:flex;flex-direction:column;align-items:center;text-align:center;padding:14px 4px 4px;animation:gai-rise .5s var(--g-ease) both}',
        '.gai-welcome h4{margin:18px 0 6px;font-size:21px;font-weight:800;letter-spacing:-.03em;background:linear-gradient(120deg,#fff 30%,#c9d3ff);-webkit-background-clip:text;background-clip:text;color:transparent}',
        '.gai-welcome p{margin:0;max-width:300px;font-size:12.5px;line-height:1.6;color:var(--g-muted)}',
        '.gai-section-label{align-self:flex-start;margin:22px 2px 10px;font-size:10.5px;font-weight:700;letter-spacing:.12em;text-transform:uppercase;color:var(--g-faint)}',
        '.gai-starters{display:grid;grid-template-columns:1fr 1fr;gap:8px;width:100%}',
        '.gai-starter{display:flex;flex-direction:column;align-items:flex-start;gap:10px;padding:13px 13px 12px;text-align:left;border-radius:16px;',
        'background:var(--g-surface)!important;border:1px solid var(--g-line)!important;font-size:12.5px;line-height:1.45;color:var(--g-text);',
        'transition:transform .25s var(--g-ease),border-color .25s,background .25s;animation:gai-rise .5s var(--g-ease) both}',
        '.gai-starter:hover{transform:translateY(-2px);border-color:rgba(124,156,255,.45)!important;background:var(--g-surface-2)!important}',
        '.gai-starter-icon{width:28px;height:28px;border-radius:9px;display:grid;place-items:center;color:#c9d3ff;background:rgba(124,156,255,.13)}',
        '.gai-quick{display:grid;grid-template-columns:1fr 1fr;gap:8px;width:100%}',
        '.gai-quick button{display:flex;align-items:center;gap:10px;padding:11px 12px;border-radius:14px;border:1px dashed var(--g-line-strong)!important;font-size:12.5px;font-weight:700;color:var(--g-text);transition:border-color .2s,background .2s}',
        '.gai-quick button:hover{border-color:rgba(94,234,212,.5)!important;background:rgba(94,234,212,.05)}',
        '.gai-quick button span{display:block;font-size:10.5px;font-weight:600;color:var(--g-muted)}',
        '.gai-quick svg{color:var(--g-a3);flex:none}',

        /* messages */
        '.gai-msgs{display:flex;flex-direction:column;gap:18px}',
        '.gai-msg{display:flex;gap:10px;animation:gai-rise .4s var(--g-ease) both}',
        '.gai-msg.user{justify-content:flex-end}',
        '.gai-bubble-user{max-width:82%;padding:10px 14px;border-radius:18px 18px 6px 18px;font-size:13.5px;line-height:1.55;color:#0b1020;font-weight:500;',
        'background:linear-gradient(135deg,#dfe6ff,#efe6ff);white-space:pre-wrap;word-break:break-word}',
        '.gai-ai{flex:1;min-width:0}',
        '.gai-ai-name{display:flex;align-items:center;gap:8px;margin:4px 0 6px;font-size:12px;font-weight:700;color:var(--g-muted)}',
        '.gai-answer{font-size:13.5px;line-height:1.7;color:var(--g-text);word-break:break-word}',
        '.gai-answer p{margin:0 0 10px}.gai-answer p:last-child{margin-bottom:0}',
        '.gai-answer ul,.gai-answer ol{margin:4px 0 10px;padding-left:20px}.gai-answer li{margin:3px 0}',
        '.gai-answer strong{color:#fff;font-weight:700}',
        '.gai-table{margin:6px 0 12px;overflow-x:auto;border:1px solid var(--g-line);border-radius:12px}',
        '.gai-table table{width:max-content;min-width:100%;border-collapse:collapse;font-size:12px;line-height:1.45;word-break:normal}',
        '.gai-table th{text-align:left;padding:8px 10px;font-size:10.5px;font-weight:700;letter-spacing:.04em;color:var(--g-muted);background:rgba(255,255,255,.04);white-space:nowrap}',
        '.gai-table td{padding:8px 10px;border-top:1px solid var(--g-line);vertical-align:top;font-variant-numeric:tabular-nums}',
        '.gai-table td{white-space:nowrap}.gai-table td:first-child{white-space:normal;min-width:130px;max-width:200px}',
        '.gai-answer code{font-family:ui-monospace,Consolas,monospace;font-size:12px;padding:1px 5px;border-radius:6px;background:rgba(255,255,255,.08)}',
        '.gai-answer.is-error{padding:10px 12px;border-radius:14px;color:#ffc9c9;background:rgba(255,120,120,.08);border:1px solid rgba(255,120,120,.22)}',
        '.gai-answer.is-stopped::after{content:" — stopped";color:var(--g-faint);font-size:12px}',
        '.gai-caret{display:inline-block;width:7px;height:15px;margin-left:2px;vertical-align:-2px;border-radius:2px;background:linear-gradient(var(--g-a1),var(--g-a2));animation:gai-blink 1s steps(2) infinite}',
        '@keyframes gai-blink{50%{opacity:0}}',
        '.gai-working{display:flex;align-items:center;gap:10px;padding:10px 12px;border-radius:14px;background:var(--g-surface);border:1px solid var(--g-line);font-size:12.5px;color:var(--g-muted)}',
        '.gai-dots{display:inline-flex;gap:4px}.gai-dots i{width:6px;height:6px;border-radius:50%;background:var(--g-a1);animation:gai-bounce 1.2s infinite ease-in-out}',
        '.gai-dots i:nth-child(2){animation-delay:.15s;background:var(--g-a2)}.gai-dots i:nth-child(3){animation-delay:.3s;background:var(--g-a3)}',
        '@keyframes gai-bounce{0%,80%,100%{transform:translateY(0);opacity:.5}40%{transform:translateY(-4px);opacity:1}}',
        '.gai-meta{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin-top:10px}',
        '.gai-source{display:inline-flex;align-items:center;gap:5px;padding:4px 10px 4px 8px;border-radius:999px;font-size:11px;font-weight:700;text-decoration:none;',
        'color:#cfd8ff;background:rgba(124,156,255,.12);border:1px solid rgba(124,156,255,.28);transition:background .2s,border-color .2s}',
        '.gai-source:hover{background:rgba(124,156,255,.22);border-color:rgba(124,156,255,.5)}',
        '.gai-context{margin-top:8px;font-size:11px;line-height:1.5;color:var(--g-faint)}',
        '.gai-actions{display:flex;gap:2px;margin-top:6px;opacity:.75;transition:opacity .2s}.gai-msg:hover .gai-actions{opacity:1}',
        '.gai-mini{display:inline-flex;align-items:center;gap:5px;padding:4px 8px;border-radius:8px;font-size:11px;font-weight:600;color:var(--g-muted)}',
        '.gai-mini:hover{background:rgba(255,255,255,.06);color:var(--g-text)}',

        /* history */
        '.gai-hist-head{display:flex;align-items:center;gap:8px;margin-bottom:12px}',
        '.gai-hist-head h4{margin:0;font-size:14px;font-weight:800}',
        '.gai-search{display:flex;align-items:center;gap:8px;padding:0 12px;margin-bottom:12px;border-radius:12px;background:var(--g-surface);border:1px solid var(--g-line);color:var(--g-muted)}',
        '.gai-search input{flex:1;min-width:0;height:38px;border:0;outline:0;background:transparent;color:var(--g-text);font:inherit;font-size:13px}',
        '.gai-hist-item{display:block;width:100%;text-align:left;padding:11px 12px;margin-bottom:6px;border-radius:14px;border:1px solid var(--g-line)!important;transition:background .2s,border-color .2s}',
        '.gai-hist-item:hover{background:var(--g-surface);border-color:var(--g-line-strong)!important}',
        '.gai-hist-top{display:flex;justify-content:space-between;gap:8px;font-size:10.5px;color:var(--g-faint)}',
        '.gai-hist-kind{font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:#a9b7ff}',
        '.gai-hist-q{margin-top:4px;font-size:13px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
        '.gai-hist-a{margin-top:2px;font-size:11.5px;color:var(--g-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
        '.gai-empty{padding:28px 8px;text-align:center;font-size:12.5px;color:var(--g-muted)}',

        /* composer */
        '.gai-composer{padding:12px 14px 12px;border-top:1px solid var(--g-line);background:rgba(10,14,24,.7);backdrop-filter:blur(14px)}',
        '.gai-field{display:flex;align-items:flex-end;gap:8px;padding:6px 6px 6px 14px;border-radius:18px;background:var(--g-surface);border:1px solid var(--g-line-strong);transition:border-color .2s,box-shadow .2s}',
        '.gai-field:focus-within{border-color:rgba(124,156,255,.6);box-shadow:0 0 0 4px rgba(124,156,255,.12)}',
        '.gai-input{flex:1;min-width:0;max-height:140px;padding:9px 0;resize:none;border:0;outline:0;background:transparent;color:var(--g-text);font:inherit;font-size:13.5px;line-height:1.5}',
        '.gai-input::placeholder{color:var(--g-faint)}',
        '.gai-send{width:38px;height:38px;flex:none;display:grid;place-items:center;border-radius:13px;color:#0b1020!important;',
        'background:linear-gradient(135deg,#c7d3ff,#e6d8ff)!important;transition:transform .2s var(--g-ease),opacity .2s,filter .2s}',
        '.gai-send:hover{filter:brightness(1.08)}.gai-send:active{transform:scale(.93)}',
        '.gai-send:disabled{opacity:.35;cursor:not-allowed}',
        '.gai-send.is-stop{background:#ffd6d6!important;color:#7a1d1d!important}',
        '.gai-foot{display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:8px;padding:0 4px;font-size:10.5px;color:var(--g-faint)}',
        '.gai-foot span{display:inline-flex;align-items:center;gap:5px}',
        '.gai-foot.is-error{color:var(--g-danger)}',
        '.gai-kbd{padding:1px 5px;border-radius:5px;border:1px solid var(--g-line-strong);font-size:10px}',
        '.gai-sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}',
        '@keyframes gai-rise{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}',

        /* phones: full-screen sheet */
        '@media (max-width:640px){',
        '.gai-launch{right:16px;bottom:16px;padding:0 8px;height:52px}.gai-launch-label{display:none}',
        '.gai-panel,.gai-panel.is-wide{inset:0;right:0;bottom:0;width:100%;height:100%;height:100dvh;border-radius:0;border:0}',
        '.gai-expand{display:none!important}.gai-starters,.gai-quick{grid-template-columns:1fr}',
        '.gai-starter{flex-direction:row;align-items:center;padding:11px 12px}.gai-hint{display:none!important}',
        '.gai-input{font-size:16px}}',
        '@media (prefers-reduced-motion:reduce){#gai-root *,#gai-root *::before,#gai-root *::after{animation:none!important;transition:none!important}}'
    ].join('');

    var style = document.createElement('style');
    style.id = 'gai-styles';
    style.textContent = css;
    document.head.appendChild(style);

    // ------------------------------------------------------------------ markup
    var root = document.createElement('div');
    root.id = 'gai-root';
    root.innerHTML =
        '<button id="gai-toggle" class="gai-launch" type="button" aria-controls="gai-panel" aria-expanded="false" aria-label="Open the AI assistant">' +
            '<span class="gai-orb">' + ICONS.sparkle + '</span>' +
            '<span class="gai-launch-label"><span class="gai-name">Business Assistant</span><small>Ask about your reports</small></span>' +
        '</button>' +
        '<section id="gai-panel" class="gai-panel" role="dialog" aria-modal="false" aria-labelledby="gai-title" hidden>' +
            '<header class="gai-head">' +
                '<span class="gai-orb" id="gai-head-orb">' + ICONS.sparkle + '</span>' +
                '<div class="gai-head-text">' +
                    '<h3 id="gai-title" class="gai-title gai-name">Business Assistant</h3>' +
                    '<div class="gai-sub"><span class="gai-dot"></span><span id="gai-head-status">Live report data · read-only</span></div>' +
                '</div>' +
                '<button type="button" class="gai-icon-btn" id="gai-new" aria-label="New chat" title="New chat">' + ICONS.plus + '</button>' +
                '<button type="button" class="gai-icon-btn" id="gai-history-btn" aria-label="Previous chats" title="Previous chats">' + ICONS.history + '</button>' +
                '<button type="button" class="gai-icon-btn gai-expand" id="gai-expand" aria-label="Expand" title="Expand">' + ICONS.expand + '</button>' +
                '<button type="button" class="gai-icon-btn" id="gai-close" aria-label="Close the AI assistant" title="Close (Esc)">' + ICONS.close + '</button>' +
            '</header>' +
            '<div class="gai-body">' +
                '<div class="gai-scroll" id="gai-scroll">' +
                    '<div class="gai-view" id="gai-chat-view">' +
                        '<div id="gai-welcome"></div>' +
                        '<div class="gai-msgs" id="gai-msgs"></div>' +
                    '</div>' +
                    '<div class="gai-view" id="gai-history-view" hidden>' +
                        '<div class="gai-hist-head">' +
                            '<button type="button" class="gai-icon-btn" id="gai-back" aria-label="Back to chat">' + ICONS.back + '</button>' +
                            '<h4>Previous chats</h4>' +
                        '</div>' +
                        '<label class="gai-search">' + ICONS.search + '<input id="gai-history-search" type="search" placeholder="Search past chats" aria-label="Search past chats"></label>' +
                        '<div id="gai-history-list"></div>' +
                    '</div>' +
                '</div>' +
            '</div>' +
            '<form class="gai-composer" id="gai-form">' +
                '<div class="gai-field">' +
                    '<textarea id="gai-input" class="gai-input" rows="1" maxlength="2000" placeholder="Ask in English or বাংলা…" aria-label="Ask the AI assistant"></textarea>' +
                    '<button id="gai-send" class="gai-send" type="submit" aria-label="Send" disabled>' + ICONS.send + '</button>' +
                '</div>' +
                '<div class="gai-foot" id="gai-foot"><span>' + ICONS.shield + '<span id="gai-status">Answers come from reports you can open. Check the sources.</span></span><span class="gai-hint" title="Shift+Enter for a new line"><span class="gai-kbd">Enter</span> to send</span></div>' +
            '</form>' +
            '<div class="gai-sr" id="gai-live" aria-live="polite"></div>' +
        '</section>';
    document.body.appendChild(root);

    function $(id) { return document.getElementById(id); }
    var toggle = $('gai-toggle');
    var panel = $('gai-panel');
    var scroller = $('gai-scroll');
    var chatView = $('gai-chat-view');
    var historyView = $('gai-history-view');
    var welcome = $('gai-welcome');
    var msgs = $('gai-msgs');
    var form = $('gai-form');
    var input = $('gai-input');
    var sendBtn = $('gai-send');
    var statusEl = $('gai-status');
    var footEl = $('gai-foot');
    var liveEl = $('gai-live');
    var headOrb = $('gai-head-orb');
    var headStatus = $('gai-head-status');
    var expandBtn = $('gai-expand');
    var historyList = $('gai-history-list');
    var historySearch = $('gai-history-search');

    var thread = [];          // conversation sent to the server as history
    var busy = false;
    var activeController = null;
    var stopReason = null;
    var lastFocus = null;

    // ------------------------------------------------------------------ helpers
    function escapeHtml(text) {
        return String(text == null ? '' : text)
            .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    }

    function relativeUrl(url) {
        // Only accept same-app relative paths; never render an absolute or protocol URL.
        return typeof url === 'string' && /^\/[^/]/.test(url) ? url : null;
    }

    function detectLang(text) {
        return /[ঀ-৿]/.test(text || '') ? 'bn' : 'en';
    }

    /** Light, safe formatting: text is escaped first, then **bold**, `code`, lists and paragraphs. */
    function formatAnswer(text) {
        var escaped = escapeHtml(text).replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>').replace(/`([^`]+)`/g, '<code>$1</code>');
        var lines = escaped.split(/\r?\n/);
        var html = '';
        var list = null;
        var para = [];
        var table = [];
        function flushPara() { if (para.length) { html += '<p>' + para.join('<br>') + '</p>'; para = []; } }
        function flushList() { if (list) { html += '</' + list + '>'; list = null; } }
        function cells(row) { return row.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(function (c) { return c.trim(); }); }
        function flushTable() {
            if (!table.length) return;
            var rows = table.filter(function (r) { return !/^\s*\|?[\s:|-]+\|?\s*$/.test(r); });
            var hasHeader = table.length > 1 && /^\s*\|?[\s:|-]+\|?\s*$/.test(table[1]);
            html += '<div class="gai-table"><table>' + rows.map(function (r, i) {
                var tag = hasHeader && i === 0 ? 'th' : 'td';
                return '<tr>' + cells(r).map(function (c) { return '<' + tag + '>' + c + '</' + tag + '>'; }).join('') + '</tr>';
            }).join('') + '</table></div>';
            table = [];
        }
        lines.forEach(function (line) {
            if (/^\s*\|.*\|\s*$/.test(line)) { flushList(); flushPara(); table.push(line); return; }
            flushTable();
            var bullet = line.match(/^\s*[-*•]\s+(.*)$/);
            var number = line.match(/^\s*\d+[.)]\s+(.*)$/);
            if (bullet || number) {
                flushPara();
                var kind = bullet ? 'ul' : 'ol';
                if (list !== kind) { flushList(); html += '<' + kind + '>'; list = kind; }
                html += '<li>' + (bullet || number)[1] + '</li>';
            } else if (!line.trim()) {
                flushList(); flushPara();
            } else {
                flushList();
                para.push(line.replace(/^#{1,6}\s+/, ''));
            }
        });
        flushTable(); flushList(); flushPara();
        return html;
    }

    function setStatus(text, isError) {
        statusEl.textContent = text;
        footEl.classList.toggle('is-error', !!isError);
    }

    function announce(text) {
        liveEl.textContent = '';
        window.setTimeout(function () { liveEl.textContent = text; }, 30);
    }

    function nearBottom() {
        return scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 80;
    }

    function autoGrow() {
        input.style.height = 'auto';
        input.style.height = Math.min(input.scrollHeight, 140) + 'px';
        sendBtn.disabled = !busy && !input.value.trim();
    }

    // ------------------------------------------------------------------ name/config
    (async function loadConfig() {
        try {
            var res = await fetch('/api/ai/config', { credentials: 'include' });
            var data = await res.json();
            if (data && data.assistant_name) {
                Array.prototype.forEach.call(document.querySelectorAll('#gai-root .gai-name'), function (el) {
                    el.textContent = data.assistant_name;
                });
            }
        } catch (e) { /* keep the default name */ }
    })();

    // ------------------------------------------------------------------ welcome
    function renderWelcome() {
        welcome.innerHTML =
            '<div class="gai-welcome">' +
                '<span class="gai-orb lg">' + ICONS.sparkle + '</span>' +
                '<h4>How can I help today?</h4>' +
                '<p>I read your sales, stock and customer reports and answer with the numbers, and link to the report each answer came from. I only see reports you have access to, and I never change data.</p>' +
                '<div class="gai-section-label">Try asking</div>' +
                '<div class="gai-starters">' +
                    STARTERS.map(function (s, i) {
                        return '<button type="button" class="gai-starter" data-starter="' + i + '" lang="' + s.lang + '" style="animation-delay:' + (80 + i * 60) + 'ms">' +
                            '<span class="gai-starter-icon">' + ICONS[s.icon] + '</span>' + escapeHtml(s.text) + '</button>';
                    }).join('') +
                '</div>' +
                '<div class="gai-section-label">Quick reports</div>' +
                '<div class="gai-quick">' +
                    '<button type="button" data-gai-action="insights">' + ICONS.bulb + '<div>Business insights<span>Highlights and risks</span></div></button>' +
                    '<button type="button" data-gai-action="forecast">' + ICONS.chart + '<div>3-month forecast<span>Directional estimate</span></div></button>' +
                '</div>' +
            '</div>';
        welcome.hidden = false;
    }

    function hideWelcome() { welcome.hidden = true; }

    welcome.addEventListener('click', function (event) {
        var starter = event.target.closest('[data-starter]');
        if (starter) { ask(STARTERS[Number(starter.dataset.starter)].text); return; }
        var action = event.target.closest('[data-gai-action]');
        if (action) runAction(action.dataset.gaiAction);
    });

    // ------------------------------------------------------------------ messages
    function addUserMessage(text) {
        var row = document.createElement('div');
        row.className = 'gai-msg user';
        var bubble = document.createElement('div');
        bubble.className = 'gai-bubble-user';
        bubble.lang = detectLang(text);
        bubble.textContent = text;
        row.appendChild(bubble);
        msgs.appendChild(row);
        return row;
    }

    function addAssistantMessage() {
        var row = document.createElement('div');
        row.className = 'gai-msg';
        row.innerHTML =
            '<span class="gai-orb sm pulse">' + ICONS.sparkle + '</span>' +
            '<div class="gai-ai">' +
                '<div class="gai-ai-name gai-name"></div>' +
                '<div class="gai-working"><span class="gai-dots"><i></i><i></i><i></i></span><span class="gai-stage"></span></div>' +
                '<div class="gai-answer" hidden></div>' +
                '<div class="gai-meta" hidden></div>' +
                '<div class="gai-context" hidden></div>' +
                '<div class="gai-actions" hidden></div>' +
            '</div>';
        row.querySelector('.gai-ai-name').textContent = document.querySelector('#gai-title').textContent;
        msgs.appendChild(row);
        return {
            row: row,
            orb: row.querySelector('.gai-orb'),
            working: row.querySelector('.gai-working'),
            stage: row.querySelector('.gai-stage'),
            answer: row.querySelector('.gai-answer'),
            meta: row.querySelector('.gai-meta'),
            context: row.querySelector('.gai-context'),
            actions: row.querySelector('.gai-actions')
        };
    }

    function renderSources(view, sources) {
        view.meta.innerHTML = '';
        var seen = {};
        (Array.isArray(sources) ? sources : []).forEach(function (src) {
            var href = relativeUrl(src && src.url);
            if (!href || seen[href]) return;
            seen[href] = true;
            var a = document.createElement('a');
            a.className = 'gai-source';
            a.href = href;
            a.innerHTML = ICONS.report;
            var label = document.createElement('span');
            label.textContent = (src.report || 'Report') + (src.period ? ' · ' + src.period : '');
            a.appendChild(label);
            view.meta.appendChild(a);
        });
        view.meta.hidden = !view.meta.children.length;
    }

    function periodLabel(value) {
        if (!value || !/^\d{4}-\d{2}$/.test(value)) return value || 'unknown';
        var parts = value.split('-');
        var months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
        return months[Number(parts[1]) - 1] + ' ' + parts[0];
    }

    function setContext(view, meta, isForecast) {
        if (!meta || !meta.sales_period || !meta.sales_period.to) return;
        var text = 'Sales data through ' + periodLabel(meta.sales_period.to);
        if (meta.data_is_stale) text += ' (latest available; may lag the current month)';
        if (meta.missing_months && meta.missing_months.length) {
            text += '. Missing month' + (meta.missing_months.length === 1 ? '' : 's') + ': ' + meta.missing_months.map(periodLabel).join(', ');
        }
        text += '.';
        if (isForecast) {
            text += meta.forecast_sufficient === false ? ' Not enough recent months for a reliable forecast.' : ' Directional estimate, not a guarantee.';
        }
        view.context.textContent = text;
        view.context.hidden = false;
    }

    function addCopyAction(view, text) {
        var btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'gai-mini';
        btn.innerHTML = ICONS.copy + '<span>Copy</span>';
        btn.addEventListener('click', function () {
            var done = function () {
                btn.innerHTML = ICONS.check + '<span>Copied</span>';
                window.setTimeout(function () { btn.innerHTML = ICONS.copy + '<span>Copy</span>'; }, 1600);
            };
            if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(done, function () {});
        });
        view.actions.appendChild(btn);
        view.actions.hidden = false;
    }

    function addRetryAction(view, onRetry) {
        var btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'gai-mini';
        btn.innerHTML = ICONS.history + '<span>Try again</span>';
        btn.addEventListener('click', function () {
            if (busy) return;
            view.row.remove();
            onRetry();
        });
        view.actions.appendChild(btn);
        view.actions.hidden = false;
    }

    function showAnswer(view, text, opts) {
        var o = opts || {};
        view.working.hidden = true;
        view.answer.hidden = false;
        view.answer.lang = detectLang(text);
        view.answer.classList.toggle('is-error', !!o.error);
        view.answer.classList.toggle('is-stopped', !!o.stopped);
        view.answer.innerHTML = o.error ? escapeHtml(text) : formatAnswer(text) + (o.streaming ? '<span class="gai-caret"></span>' : '');
    }

    // ------------------------------------------------------------------ panel
    function openPanel() {
        if (!panel.hidden) return;
        lastFocus = document.activeElement;
        panel.hidden = false;
        panel.classList.remove('is-open');
        void panel.offsetWidth;
        panel.classList.add('is-open');
        toggle.setAttribute('aria-expanded', 'true');
        showChatView();
        window.setTimeout(function () { input.focus(); }, 60);
    }

    function closePanel() {
        if (panel.hidden) return;
        panel.hidden = true;
        toggle.setAttribute('aria-expanded', 'false');
        (lastFocus && document.body.contains(lastFocus) ? lastFocus : toggle).focus();
    }

    function showChatView() {
        chatView.hidden = false;
        historyView.hidden = true;
    }

    function showHistoryView() {
        chatView.hidden = true;
        historyView.hidden = false;
        historySearch.value = '';
        loadHistory(null);
        historySearch.focus();
    }

    function newChat() {
        if (busy) stopAI();
        thread = [];
        msgs.innerHTML = '';
        renderWelcome();
        showChatView();
        setStatus('Answers come from reports you can open. Check the sources.', false);
        input.focus();
    }

    toggle.addEventListener('click', openPanel);
    $('gai-close').addEventListener('click', closePanel);
    $('gai-new').addEventListener('click', newChat);
    $('gai-history-btn').addEventListener('click', showHistoryView);
    $('gai-back').addEventListener('click', function () { showChatView(); input.focus(); });
    expandBtn.addEventListener('click', function () {
        var wide = panel.classList.toggle('is-wide');
        expandBtn.innerHTML = wide ? ICONS.shrink : ICONS.expand;
        expandBtn.setAttribute('aria-label', wide ? 'Shrink' : 'Expand');
        expandBtn.title = wide ? 'Shrink' : 'Expand';
    });
    document.addEventListener('keydown', function (event) {
        if (event.key === 'Escape' && !panel.hidden) closePanel();
    });

    // ------------------------------------------------------------------ history
    var historyTimer = null;
    historySearch.addEventListener('input', function () {
        window.clearTimeout(historyTimer);
        historyTimer = window.setTimeout(function () { loadHistory(historySearch.value.trim() || null); }, 250);
    });

    async function loadHistory(keyword) {
        historyList.innerHTML = '<div class="gai-empty">Loading…</div>';
        try {
            var url = '/api/ai/history?limit=30' + (keyword ? '&keyword=' + encodeURIComponent(keyword) : '');
            var res = await fetch(url, { credentials: 'include' });
            var data = await res.json().catch(function () { return {}; });
            if (!res.ok || !data.success) throw new Error(data.message || 'Failed to load history');
            renderHistory(data.chats || []);
        } catch (err) {
            historyList.innerHTML = '<div class="gai-empty">Previous chats could not be loaded.</div>';
        }
    }

    var historyItems = [];
    function renderHistory(chats) {
        historyItems = chats;
        if (!chats.length) {
            historyList.innerHTML = '<div class="gai-empty">No previous chats found.</div>';
            return;
        }
        historyList.innerHTML = chats.map(function (c, i) {
            var when = c.created_at ? new Date(c.created_at).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '';
            var kind = c.action_type || 'chat';
            var question = c.question || (kind.charAt(0).toUpperCase() + kind.slice(1));
            return '<button type="button" class="gai-hist-item" data-history="' + i + '">' +
                '<div class="gai-hist-top"><span class="gai-hist-kind">' + escapeHtml(kind) + '</span><span>' + escapeHtml(when) + '</span></div>' +
                '<div class="gai-hist-q" lang="' + detectLang(question) + '">' + escapeHtml(question) + '</div>' +
                '<div class="gai-hist-a">' + escapeHtml((c.answer || '').slice(0, 140)) + '</div>' +
                '</button>';
        }).join('');
    }

    historyList.addEventListener('click', function (event) {
        var item = event.target.closest('[data-history]');
        if (!item) return;
        var chat = historyItems[Number(item.dataset.history)];
        if (!chat) return;
        if (busy) stopAI();
        msgs.innerHTML = '';
        hideWelcome();
        thread = [];
        if (chat.question) addUserMessage(chat.question);
        var view = addAssistantMessage();
        view.orb.classList.remove('pulse');
        showAnswer(view, chat.answer || '');
        view.context.textContent = 'Saved answer from ' + (chat.created_at ? new Date(chat.created_at).toLocaleString() : 'an earlier chat') + '. The numbers may have changed since.';
        view.context.hidden = false;
        addCopyAction(view, chat.answer || '');
        if (chat.question && chat.answer) thread = [{ role: 'user', content: chat.question }, { role: 'assistant', content: chat.answer }];
        showChatView();
        scroller.scrollTop = 0;
        setStatus('Showing a previous chat. Ask a follow-up to continue.', false);
    });

    // ------------------------------------------------------------------ streaming
    function stopAI() {
        if (!activeController) return;
        stopReason = 'user';
        activeController.abort();
    }

    function setBusyUI(isBusy) {
        busy = isBusy;
        sendBtn.classList.toggle('is-stop', isBusy);
        sendBtn.innerHTML = isBusy ? ICONS.stop : ICONS.send;
        sendBtn.setAttribute('aria-label', isBusy ? 'Stop the answer' : 'Send');
        sendBtn.disabled = !isBusy && !input.value.trim();
        headOrb.classList.toggle('pulse', isBusy);
        headStatus.textContent = isBusy ? 'Working on your answer…' : 'Live report data · read-only';
        Array.prototype.forEach.call(document.querySelectorAll('#gai-root [data-gai-action]'), function (b) { b.disabled = isBusy; });
    }

    function failureMessage(err) {
        if (stopReason === 'timeout') return 'The assistant took too long to respond. Please try again.';
        if (err && err.name === 'TypeError') return 'Could not reach the server. Check the connection and try again.';
        return err && err.message ? err.message : 'The AI assistant is temporarily unavailable. Please try again.';
    }

    function readJsonBody(body) {
        return body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : { method: 'POST' };
    }

    async function streamAI(url, body, isForecast, onRetry) {
        if (busy) return null;
        hideWelcome();
        showChatView();
        stopReason = null;
        activeController = new AbortController();
        var signal = activeController.signal;
        var view = addAssistantMessage();
        view.row.scrollIntoView({ block: 'start', behavior: 'smooth' });
        setBusyUI(true);
        setStatus('Reading only the reports you can open.', false);

        var stageIndex = 0;
        view.stage.textContent = STAGES[0];
        var stageTimer = window.setInterval(function () {
            stageIndex = Math.min(stageIndex + 1, STAGES.length - 1);
            view.stage.textContent = STAGES[stageIndex];
        }, STAGE_INTERVAL_MS);

        var idleTimer = null;
        function resetIdleTimer() {
            window.clearTimeout(idleTimer);
            idleTimer = window.setTimeout(function () { stopReason = 'timeout'; if (activeController) activeController.abort(); }, AI_IDLE_TIMEOUT_MS);
        }
        resetIdleTimer();

        var answer = '';
        var sources = [];
        var frame = 0;
        function paint() {
            frame = 0;
            var follow = nearBottom();
            showAnswer(view, answer, { streaming: true });
            if (follow) scroller.scrollTop = scroller.scrollHeight;
        }

        try {
            var options = readJsonBody(body);
            options.credentials = 'include';
            options.signal = signal;
            var res = await fetch(url, options);

            if ((res.status === 404 || res.status === 405) && url.endsWith('/stream')) {
                var legacy = await fetch(url.slice(0, -7), options);
                var data = await legacy.json().catch(function () { return {}; });
                if (!legacy.ok || !data.success) throw new Error(data.message || 'Server returned ' + legacy.status);
                answer = data.answer || '';
                sources = (data.metadata && data.metadata.sources) || data.sources || [];
                setContext(view, data.metadata, isForecast);
            } else {
                if (!res.ok || !res.body) {
                    var message = 'Server returned ' + res.status;
                    try { message = (await res.json()).message || message; } catch (e) { /* keep status text */ }
                    throw new Error(message);
                }
                var reader = res.body.getReader();
                var decoder = new TextDecoder();
                var buffer = '';
                while (true) {
                    var chunk = await reader.read();
                    if (chunk.done) break;
                    resetIdleTimer();
                    buffer += decoder.decode(chunk.value, { stream: true });
                    var sep;
                    while ((sep = buffer.indexOf('\n\n')) !== -1) {
                        var raw = buffer.slice(0, sep);
                        buffer = buffer.slice(sep + 2);
                        var line = raw.split('\n').find(function (l) { return l.indexOf('data:') === 0; });
                        if (!line) continue;
                        var evt;
                        try { evt = JSON.parse(line.slice(5).trim()); } catch (e) { continue; }
                        if (evt.error) throw new Error(evt.error);
                        if (evt.meta) {
                            if (evt.meta.sources) sources = evt.meta.sources;
                            setContext(view, evt.meta, isForecast);
                            continue;
                        }
                        if (evt.delta) {
                            answer += evt.delta;
                            if (!frame) frame = window.requestAnimationFrame(paint);
                        }
                    }
                }
            }
            if (!answer.trim()) throw new Error('The assistant returned an empty answer. Please try again.');
            showAnswer(view, answer);
            renderSources(view, sources);
            addCopyAction(view, answer);
            setStatus(sources.length ? 'Answer based on the linked reports.' : 'Answers come from reports you can open. Check the sources.', false);
            announce('Answer ready.');
            return { answer: answer, sources: sources };
        } catch (err) {
            if (stopReason === 'user') {
                if (answer.trim()) {
                    showAnswer(view, answer, { stopped: true });
                    renderSources(view, sources);
                    addCopyAction(view, answer);
                } else {
                    showAnswer(view, 'Stopped before an answer arrived.', { error: true });
                }
                setStatus('Stopped.', false);
                announce('Stopped.');
                return null;
            }
            var msg = failureMessage(err);
            showAnswer(view, msg, { error: true });
            if (typeof onRetry === 'function') addRetryAction(view, onRetry);
            setStatus(msg, true);
            announce(msg);
            return null;
        } finally {
            if (frame) window.cancelAnimationFrame(frame);
            window.clearInterval(stageTimer);
            window.clearTimeout(idleTimer);
            view.orb.classList.remove('pulse');
            activeController = null;
            setBusyUI(false);
        }
    }

    async function ask(text) {
        var message = String(text || '').trim();
        if (!message || busy) return;
        openPanel();
        hideWelcome();
        addUserMessage(message);
        input.value = '';
        autoGrow();
        var history = thread.slice();
        async function run() {
            var result = await streamAI('/api/ai/chat/stream', { message: message, history: history }, false, run);
            if (result && result.answer) {
                thread.push({ role: 'user', content: message });
                thread.push({ role: 'assistant', content: result.answer });
                thread = thread.slice(-MAX_THREAD_MESSAGES);
            }
        }
        await run();
    }

    function runAction(action) {
        if (busy || (action !== 'insights' && action !== 'forecast')) return;
        openPanel();
        hideWelcome();
        addUserMessage(action === 'forecast' ? '3-month forecast' : 'Business insights');
        function run() { return streamAI('/api/ai/' + action + '/stream', null, action === 'forecast', run); }
        run();
    }

    // ------------------------------------------------------------------ composer
    input.addEventListener('input', autoGrow);
    input.addEventListener('keydown', function (event) {
        if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
            event.preventDefault();
            if (!busy) ask(input.value);
        }
    });
    form.addEventListener('submit', function (event) {
        event.preventDefault();
        if (busy) { stopAI(); return; }
        ask(input.value);
    });

    renderWelcome();
})();
