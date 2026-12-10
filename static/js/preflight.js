// Match-day device check. It is intentionally read-only: it asks for microphone
// permission only when the operator clicks, and it never starts a match.
(function () {
    'use strict';

    function row(holder, label, ok, detail) {
        const line = document.createElement('p');
        line.className = ok ? 'text-neonGreen' : 'text-neonAmber';
        line.textContent = `${ok ? 'OK' : 'CHECK'} · ${label}${detail ? ' — ' + detail : ''}`;
        holder.appendChild(line);
    }

    // A successful /healthz only proves HTTP. The match rides a WebSocket, so probe
    // the upgrade path too; the endpoint is read-only and closes immediately.
    function probeSocket() {
        return new Promise((resolve) => {
            let settled = false;
            let socket;
            const finish = (ok, detail) => {
                if (settled) return;
                settled = true;
                clearTimeout(timer);
                try { if (socket) socket.close(); } catch (error) { /* already closed */ }
                resolve({ ok, detail });
            };
            const timer = setTimeout(() => finish(false, 'no response in 2.5s'), 2500);
            try {
                const scheme = window.location.protocol === 'https:' ? 'wss' : 'ws';
                socket = new WebSocket(`${scheme}://${window.location.host}/ws/preflight`);
            } catch (error) {
                finish(false, 'unavailable');
                return;
            }
            socket.onmessage = () => finish(true, 'upgrade accepted');
            socket.onerror = () => finish(false, 'unreachable');
            socket.onclose = () => finish(false, 'closed before ready');
        });
    }

    async function run() {
        const holder = document.getElementById('manual-preflight-status');
        const button = document.getElementById('btn-manual-preflight');
        if (!holder) return;
        holder.classList.remove('hidden');
        holder.replaceChildren();
        if (button) button.disabled = true;
        try {
            row(holder, 'Local server', false, 'checking…');
            holder.replaceChildren();
            try {
                const response = await fetch('/healthz', { cache: 'no-store' });
                row(holder, 'Local server', response.ok, response.ok ? 'reachable' : `HTTP ${response.status}`);
            } catch (error) {
                row(holder, 'Local server', false, 'unreachable');
            }

            const socket = await probeSocket();
            row(holder, 'Room socket', socket.ok, socket.detail);

            if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
                row(holder, 'Microphone', false, 'media devices unavailable');
            } else {
                try {
                    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
                    stream.getTracks().forEach((track) => track.stop());
                    row(holder, 'Microphone', true, 'permission granted');
                } catch (error) {
                    row(holder, 'Microphone', false, 'permission denied; manual buzzers still work');
                }
            }

            const voices = window.speechSynthesis && window.speechSynthesis.getVoices
                ? window.speechSynthesis.getVoices()
                : [];
            row(holder, 'Speech voices', voices.length > 0, voices.length ? `${voices.length} available` : 'none detected; manual mode does not require speech');

            if (navigator.mediaDevices && navigator.mediaDevices.enumerateDevices) {
                try {
                    const devices = await navigator.mediaDevices.enumerateDevices();
                    row(holder, 'Camera', devices.some((device) => device.kind === 'videoinput'), 'optional camera buzz');
                } catch (error) {
                    row(holder, 'Camera', false, 'devices unavailable');
                }
            }

            row(holder, 'Offline mode', Boolean(window.LocalMode), window.LocalMode ? 'available' : 'unavailable');
        } finally {
            if (button) button.disabled = false;
        }
    }

    window.runManualPreflight = run;
})();
