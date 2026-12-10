// Offline in-person room session.
//
// A local room is created by the server without Firebase. The returned token is kept
// on this device and sent as `local_token` in AUTH_INIT instead of a Firebase ID
// token. Match logs are mirrored locally so a dropped network does not lose the only
// copy of a completed round.
(function () {
    'use strict';

    const TOKEN_PREFIX = 'slopbowl.local.token.';
    const ROOM_PREFIX = 'slopbowl.local.room.';
    const LOG_PREFIX = 'slopbowl.local.log.';
    const DB_NAME = 'slopbowl-local';
    const DB_STORE = 'match_logs';
    let dbPromise = null;

    function storageGet(key) {
        try { return window.localStorage ? window.localStorage.getItem(key) : null; } catch (error) { return null; }
    }
    function storageSet(key, value) {
        try { if (window.localStorage) window.localStorage.setItem(key, value); } catch (error) { /* private mode */ }
    }
    function storageRemove(key) {
        try { if (window.localStorage) window.localStorage.removeItem(key); } catch (error) { /* private mode */ }
    }

    function checked() {
        const checkbox = document.getElementById('manual-offline-mode');
        return Boolean(checkbox && checkbox.checked);
    }

    function tokenFor(roomId) {
        if (!roomId) return null;
        return storageGet(TOKEN_PREFIX + roomId) || window._localRoomToken || null;
    }

    function isLocalRoom(roomId) {
        return Boolean(roomId && (String(roomId).startsWith('local-') || tokenFor(roomId)));
    }

    function currentRoom() {
        const roomId = storageGet(ROOM_PREFIX + 'current');
        return roomId && tokenFor(roomId) ? roomId : null;
    }

    function remember(room) {
        if (!room || !room.room_id || !room.local_token) return;
        const roomId = room.room_id;
        storageSet(TOKEN_PREFIX + roomId, room.local_token);
        storageSet(ROOM_PREFIX + 'current', roomId);
        window._localRoomToken = room.local_token;
    }

    function clearRoom(roomId) {
        const id = roomId || currentRoom();
        if (id) {
            storageRemove(TOKEN_PREFIX + id);
            storageRemove(LOG_PREFIX + id);
            if (storageGet(ROOM_PREFIX + 'current') === id) storageRemove(ROOM_PREFIX + 'current');
            if (window._localRoomToken) window._localRoomToken = null;
        }
    }

    async function createRoom(mode) {
        const response = await fetch('/api/rooms/local', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ mode: mode === 'in_person_ai' ? 'in_person_ai' : 'in_person' }),
        });
        const result = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(result.detail || 'Could not create an offline room.');
        if (!result.room_id || !result.local_token) throw new Error('The local room service returned no session.');
        remember(result);
        return result;
    }

    function openDb() {
        if (dbPromise || !window.indexedDB) return dbPromise;
        dbPromise = new Promise((resolve) => {
            const request = window.indexedDB.open(DB_NAME, 1);
            request.onupgradeneeded = () => {
                const db = request.result;
                if (!db.objectStoreNames.contains(DB_STORE)) db.createObjectStore(DB_STORE);
            };
            request.onsuccess = () => resolve(request.result);
            request.onerror = () => resolve(null);
        });
        return dbPromise;
    }

    async function saveLogIndexed(roomId, logData) {
        if (!window.indexedDB) return;
        try {
            const db = await openDb();
            if (!db) return;
            await new Promise((resolve, reject) => {
                const transaction = db.transaction(DB_STORE, 'readwrite');
                transaction.objectStore(DB_STORE).put({ roomId, log: logData, updatedAt: new Date().toISOString() }, roomId);
                transaction.oncomplete = resolve;
                transaction.onerror = () => reject(transaction.error);
            });
        } catch (error) {
            console.warn('Local IndexedDB match log backup failed:', error);
        }
    }

    async function loadLogIndexed(roomId) {
        if (!window.indexedDB) return null;
        try {
            const db = await openDb();
            if (!db) return null;
            return await new Promise((resolve) => {
                const request = db.transaction(DB_STORE, 'readonly').objectStore(DB_STORE).get(roomId);
                request.onsuccess = () => resolve(request.result ? request.result.log : null);
                request.onerror = () => resolve(null);
            });
        } catch (error) {
            return null;
        }
    }

    function saveLog(roomId, logData) {
        if (!roomId || !Array.isArray(logData)) return;
        const payload = { roomId, log: logData, updatedAt: new Date().toISOString() };
        storageSet(LOG_PREFIX + roomId, JSON.stringify(payload));
        saveLogIndexed(roomId, logData);
    }

    async function loadLog(roomId) {
        if (!roomId) return null;
        const raw = storageGet(LOG_PREFIX + roomId);
        if (raw) {
            try {
                const parsed = JSON.parse(raw);
                if (parsed && Array.isArray(parsed.log)) return parsed.log;
            } catch (error) { /* fall through to IndexedDB */ }
        }
        return loadLogIndexed(roomId);
    }

    function refreshResumeButton() {
        const button = document.getElementById('btn-resume-local-match');
        if (!button) return;
        button.classList.toggle('hidden', !currentRoom());
    }

    async function resume() {
        const roomId = currentRoom();
        if (!roomId || !window.connectWebSocket) return false;
        window.activeRoomId = roomId;
        if (typeof currentRoomId !== 'undefined') currentRoomId = roomId;
        if (typeof navigateTo === 'function') navigateTo(5);
        window.connectWebSocket(roomId, null, tokenFor(roomId));
        return true;
    }

    window.LocalMode = {
        isEnabled: checked,
        setEnabled(value) {
            const checkbox = document.getElementById('manual-offline-mode');
            if (checkbox) checkbox.checked = Boolean(value);
        },
        createRoom,
        remember,
        tokenFor,
        isLocalRoom,
        currentRoom,
        clearRoom,
        saveLog,
        loadLog,
        resume,
        refreshResumeButton,
    };
    window.saveMatchLogLocally = saveLog;

    document.addEventListener('DOMContentLoaded', () => {
        refreshResumeButton();
        const checkbox = document.getElementById('manual-offline-mode');
        if (checkbox) checkbox.addEventListener('change', refreshResumeButton);
    });
})();
