/*
 * Shared request guard and state helpers for report pages.
 *
 * 1. Every same-origin `fetch` to /api/ gets a time limit, so a slow or hung
 *    server can never leave a page stuck on "Loading…". When the limit is hit,
 *    or the network fails, the promise rejects with a readable Error that the
 *    page's existing catch block shows.
 * 2. `ReportUI` gives pages one consistent way to show loading, empty and
 *    error states, including a "Try again" button.
 *
 * Load this before the page's own scripts.
 */
(function () {
    'use strict';

    const DEFAULT_TIMEOUT_MS = 25000;
    const NO_TIMEOUT_PATTERN = /\/stream(\?|$)|\/api\/ai\//;
    const TIMEOUT_MESSAGE = 'The server took too long to respond. The database may be busy — please try again.';
    const NETWORK_MESSAGE = 'Could not reach the server. Check the connection and try again.';

    const nativeFetch = window.fetch.bind(window);

    function requestUrl(input) {
        if (typeof input === 'string') return input;
        if (input && typeof input.url === 'string') return input.url;
        return String(input);
    }

    function isGuardedRequest(url) {
        let parsed;
        try { parsed = new URL(url, window.location.href); } catch (err) { return false; }
        if (parsed.origin !== window.location.origin) return false;
        if (!parsed.pathname.startsWith('/api/')) return false;
        return !NO_TIMEOUT_PATTERN.test(parsed.pathname);
    }

    function pageTimeoutMs() {
        const raw = document.documentElement.dataset.requestTimeoutMs;
        const value = Number(raw);
        return Number.isFinite(value) && value >= 1000 ? value : DEFAULT_TIMEOUT_MS;
    }

    function friendlyError(message, name, cause) {
        const error = new Error(message);
        error.name = name;
        error.cause = cause;
        return error;
    }

    window.fetch = function guardedFetch(input, init) {
        const url = requestUrl(input);
        if (!isGuardedRequest(url)) return nativeFetch(input, init);

        const options = Object.assign({}, init);
        const controller = new AbortController();
        const callerSignal = options.signal;
        let timedOut = false;

        if (callerSignal) {
            if (callerSignal.aborted) controller.abort();
            else callerSignal.addEventListener('abort', () => controller.abort(), { once: true });
        }
        options.signal = controller.signal;

        const timer = setTimeout(() => { timedOut = true; controller.abort(); }, pageTimeoutMs());

        return nativeFetch(input, options).then(
            (response) => { clearTimeout(timer); return response; },
            (err) => {
                clearTimeout(timer);
                if (timedOut) throw friendlyError(TIMEOUT_MESSAGE, 'TimeoutError', err);
                if (err && err.name === 'AbortError') throw err; // the caller cancelled on purpose
                throw friendlyError(NETWORK_MESSAGE, 'NetworkError', err);
            }
        );
    };

    function resolve(target) {
        return typeof target === 'string' ? document.getElementById(target) : target;
    }

    function stateBox(tone) {
        const box = document.createElement('div');
        box.className = 'report-state report-state--' + tone;
        box.setAttribute('role', tone === 'error' ? 'alert' : 'status');
        box.style.cssText = [
            'display:flex', 'flex-wrap:wrap', 'align-items:center', 'justify-content:center', 'gap:10px',
            'padding:18px 16px', 'margin:8px 0', 'border-radius:14px', 'font-size:13px', 'font-weight:600',
            'text-align:center', 'line-height:1.5'
        ].join(';');
        const tones = {
            error: 'background:#fdecea;color:#b42318;border:1px solid #f5c9c5',
            empty: 'background:#f8fafc;color:#64748b;border:1px dashed #cbd5e1',
            loading: 'background:#f8fafc;color:#64748b;border:1px solid #e2e8f0'
        };
        box.style.cssText += ';' + tones[tone];
        return box;
    }

    function place(target, node) {
        const el = resolve(target);
        if (!el) return null;
        if (el.tagName === 'TBODY' || el.tagName === 'TABLE') {
            const columns = (el.closest('table') || el).querySelectorAll('thead th').length || 1;
            const row = document.createElement('tr');
            const cell = document.createElement('td');
            cell.colSpan = columns;
            cell.appendChild(node);
            row.appendChild(cell);
            el.replaceChildren(row);
        } else {
            el.replaceChildren(node);
        }
        return node;
    }

    const ReportUI = {
        /** Show a loading message in a container or table body. */
        loading(target, message) {
            const box = stateBox('loading');
            box.textContent = message || 'Loading…';
            return place(target, box);
        },

        /** Show an empty-result message. */
        empty(target, message) {
            const box = stateBox('empty');
            box.textContent = message || 'No records match these filters.';
            return place(target, box);
        },

        /** Show an error with an optional "Try again" button that calls onRetry. */
        error(target, message, onRetry) {
            const box = stateBox('error');
            const text = document.createElement('span');
            text.textContent = message || 'Something went wrong while loading this report.';
            box.appendChild(text);
            if (typeof onRetry === 'function') {
                box.appendChild(ReportUI.retryButton(onRetry));
            }
            return place(target, box);
        },

        /** A small "Try again" button; usable next to an existing status line. */
        retryButton(onRetry) {
            const button = document.createElement('button');
            button.type = 'button';
            button.textContent = 'Try again';
            button.style.cssText = 'padding:6px 12px;border-radius:10px;border:1px solid currentColor;background:#fff;'
                + 'font-size:12px;font-weight:700;cursor:pointer;color:inherit';
            button.addEventListener('click', () => onRetry());
            return button;
        },

        /** Readable message for an error thrown by a fetch or a failed response. */
        message(err, fallback) {
            if (err && (err.name === 'TimeoutError' || err.name === 'NetworkError')) return err.message;
            // Parser and type errors carry developer text ("Unexpected token <"), not a user message.
            const internal = err && (err.name === 'SyntaxError' || err.name === 'TypeError');
            if (!internal && err && err.message) return err.message;
            return fallback || 'Something went wrong while loading this report.';
        }
    };

    window.ReportUI = ReportUI;
})();
