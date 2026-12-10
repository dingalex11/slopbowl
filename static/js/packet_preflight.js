// Packet preflight UI: one server-side report for both the manual and Buzzpoint paths.
// The report is advisory to the operator and authoritative only for blocking errors.
(function () {
    'use strict';

    function escapeText(value) {
        return String(value == null ? '' : value);
    }

    function render(report, holder) {
        if (!holder) return;
        holder.replaceChildren();
        if (!report || typeof report !== 'object') return;
        const summary = document.createElement('p');
        summary.className = report.ok ? 'text-xs font-mono text-neonGreen' : 'text-xs font-mono text-neonPink';
        summary.textContent = report.ok
            ? `${report.questionCount} question${report.questionCount === 1 ? '' : 's'} ready${report.duplicates?.length ? ` · ${report.duplicates.length} duplicate warning${report.duplicates.length === 1 ? '' : 's'}` : ''}.`
            : `${report.questionCount} question${report.questionCount === 1 ? '' : 's'}; fix the errors below.`;
        holder.appendChild(summary);

        if (Array.isArray(report.errors) && report.errors.length) {
            const list = document.createElement('ul');
            list.className = 'mt-2 space-y-1 text-[11px] font-mono text-neonPink';
            report.errors.slice(0, 5).forEach((item) => {
                const row = document.createElement('li');
                row.textContent = `Error: ${item}`;
                list.appendChild(row);
            });
            holder.appendChild(list);
        }
        if (Array.isArray(report.warnings) && report.warnings.length) {
            const list = document.createElement('ul');
            list.className = 'mt-2 space-y-1 text-[11px] font-mono text-neonAmber';
            report.warnings.slice(0, 4).forEach((item) => {
                const row = document.createElement('li');
                row.textContent = `Note: ${item}`;
                list.appendChild(row);
            });
            holder.appendChild(list);
        }
        if (report.preview && report.preview.tossup_text) {
            const preview = document.createElement('div');
            preview.className = 'mt-3 p-3 bg-black border border-borderDark rounded-xl text-[11px] font-mono text-slate-300';
            const title = document.createElement('p');
            title.className = 'text-[9px] uppercase tracking-widest text-slate-500 mb-1';
            title.textContent = 'First question preview';
            const text = document.createElement('p');
            text.className = 'text-slate-200 leading-relaxed';
            text.textContent = escapeText(report.preview.tossup_text);
            const answer = document.createElement('p');
            answer.className = 'mt-2 text-neonGreen';
            answer.textContent = `Answer: ${escapeText(report.preview.tossup_answer)}`;
            preview.append(title, text, answer);
            holder.appendChild(preview);
        }
    }

    async function inspect(bank) {
        const response = await fetch('/api/packets/preflight', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ bank }),
        });
        const report = await response.json().catch(() => null);
        if (!response.ok || !report || typeof report !== 'object') {
            throw new Error(report?.detail || 'The packet preflight service is unavailable.');
        }
        return report;
    }

    window.PacketPreflight = { inspect, render };
})();
