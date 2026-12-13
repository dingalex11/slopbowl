const csvDropZone = document.getElementById('csv-drop-zone');
const csvFileInput = document.getElementById('csv-file-input');
const teamStatsBody = document.getElementById('team-stats-body');
const playerStatsBody = document.getElementById('player-stats-body');
const csvStatusText = document.getElementById('csv-status-text');
const csvCountBadge = document.getElementById('csv-count-badge');
const subjectStatsHead = document.getElementById('subject-stats-head');
const subjectStatsBody = document.getElementById('subject-stats-body');
const questionCountBadge = document.getElementById('question-count-badge');
const questionSubjectFilters = document.getElementById('question-subject-filters');
const questionBuzzList = document.getElementById('question-buzz-list');

// The match CSV's Category is a packet label (Life Science); the subject table folds those
// labels onto the same design subjects the Buzzboard uses, so both pages split identically.
const ANALYTICS_SUBJECT_ALIASES = {
    'life science': 'Biology',
    biology: 'Biology',
    'physical science': 'Physics',
    physics: 'Physics',
    chemistry: 'Chemistry',
    'earth science': 'Earth and Space',
    'earth and space': 'Earth and Space',
    math: 'Math',
    mathematics: 'Math',
    energy: 'Energy',
    'general science': 'General Science',
};
const ANALYTICS_SUBJECT_ORDER = [
    'Biology', 'Chemistry', 'Physics', 'Math', 'Earth and Space', 'Energy', 'General Science',
];
const ANALYTICS_SUBJECT_SHORT = {
    Biology: 'BIO', Chemistry: 'CHM', Physics: 'PHY', Math: 'MTH',
    'Earth and Space': 'ESS', Energy: 'EGY', 'General Science': 'GEN',
};
const ANALYTICS_SUBJECT_COLORS = {
    Biology: '#00ff66',
    Chemistry: '#b026ff',
    Physics: '#00f3ff',
    Math: '#facc15',
    'Earth and Space': '#fb923c',
    Energy: '#ff0055',
    'General Science': '#94a3b8',
};
const ANALYTICS_SUBJECT_FALLBACK_COLORS = ['#2dd4bf', '#f472b6', '#a3e635', '#60a5fa', '#c084fc', '#fbbf24'];
// A bonus is worth 10 points in the match rules. Keep the conversion math in one place.
const ANALYTICS_BONUS_POINT_VALUE = 10;

let globalTeamStats = {};
let globalPlayerStats = {};
let globalSubjects = new Set();
let globalQuestions = new Map();
let globalQuestionOrder = [];
let questionSubjectFilter = 'ALL';
let openQuestionKeys = new Set();
let gamesProcessed = new Set();

if(csvDropZone) {
    csvDropZone.addEventListener('dragover', (e) => { e.preventDefault(); csvDropZone.classList.add('dragover'); });
    csvDropZone.addEventListener('dragleave', () => { csvDropZone.classList.remove('dragover'); });
    csvDropZone.addEventListener('drop', (e) => {
        e.preventDefault();
        csvDropZone.classList.remove('dragover');
        if (e.dataTransfer.files.length) handleCSVFiles(e.dataTransfer.files);
    });
}

if(csvFileInput) {
    csvFileInput.addEventListener('change', (e) => {
        if (e.target.files.length) handleCSVFiles(e.target.files);
    });
}

function resetAnalytics() {
    globalTeamStats = {};
    globalPlayerStats = {};
    globalSubjects.clear();
    globalQuestions.clear();
    globalQuestionOrder = [];
    questionSubjectFilter = 'ALL';
    openQuestionKeys = new Set();
    gamesProcessed.clear();
    if(teamStatsBody) teamStatsBody.innerHTML = '<tr><td colspan="8" class="py-4 text-center text-slate-600">Awaiting data...</td></tr>';
    if(playerStatsBody) playerStatsBody.innerHTML = '<tr><td colspan="7" class="py-4 text-center text-slate-600">Awaiting data...</td></tr>';
    if(subjectStatsHead) subjectStatsHead.innerHTML = '<th class="py-2 px-3">TEAM</th><th class="py-2 px-3">HEARD</th><th class="py-2 px-3">TU PTS</th><th class="py-2 px-3 text-neonGreen">PPTUH</th><th class="py-2 px-3 text-teamA">TU CORR</th><th class="py-2 px-3 text-red-400">NEGS</th><th class="py-2 px-3 text-purple-300">BONUS %</th>';
    if(subjectStatsBody) subjectStatsBody.innerHTML = '<tr><td colspan="7" class="py-4 text-center text-slate-600">Awaiting data...</td></tr>';
    if(questionCountBadge) questionCountBadge.textContent = '0 QUESTIONS';
    if(questionSubjectFilters) questionSubjectFilters.replaceChildren();
    if(questionBuzzList) questionBuzzList.innerHTML = '<p class="text-xs font-mono text-slate-500">Awaiting data...</p>';
    if(csvCountBadge) csvCountBadge.style.display = "none";
    if(csvStatusText) {
        csvStatusText.innerText = "SYSTEM READY // WAITING FOR MATCH CSV";
        csvStatusText.className = "text-xs font-mono mt-1 block uppercase text-slate-400";
    }
}

async function handleCSVFiles(files) {
    if (files.length > 20) {
        if (csvStatusText) csvStatusText.innerText = "Select no more than 20 match files at a time.";
        return;
    }
    if (csvStatusText) {
        csvStatusText.innerText = "PROCESSING CSV DATA...";
        csvStatusText.className = "text-xs font-mono mt-1 block uppercase text-amber-500 font-bold";
    }
    let accepted = 0;
    for (let i = 0; i < files.length; i++) {
        const file = files[i];
        if (!file.name.toLowerCase().endsWith('.csv')) continue;
        
        if (file.size > 10 * 1024 * 1024) {
            if (csvStatusText) csvStatusText.innerText = `${file.name} is larger than the 10 MB limit.`;
            continue;
        }
        try {
            const text = await file.text();
            processCSVData(text, file.name);
            accepted += 1;
        } catch (error) {
            if (csvStatusText) csvStatusText.innerText = `${file.name}: ${error.message}`;
        }
    }

    renderAnalyticsTables();
    
    if (csvCountBadge) {
        csvCountBadge.style.display = "block";
        csvCountBadge.innerText = `${gamesProcessed.size} GAMES PROCESSED`;
    }
    if (csvStatusText && accepted > 0) {
        csvStatusText.innerText = "ANALYTICS COMPILED SUCCESSFULLY";
        csvStatusText.className = "text-xs font-mono mt-1 block uppercase text-teamA font-bold";
    }
}

function parseCSVRows(csvText) {
    if (csvText.length > 10 * 1024 * 1024) throw new Error('CSV exceeds the 10 MB limit');
    const rows = [];
    let row = [];
    let field = '';
    let quoted = false;
    for (let i = 0; i < csvText.length; i++) {
        const char = csvText[i];
        if (quoted) {
            if (char === '"' && csvText[i + 1] === '"') { field += '"'; i++; }
            else if (char === '"') quoted = false;
            else field += char;
        } else if (char === '"') quoted = true;
        else if (char === ',') { row.push(field); field = ''; }
        else if (char === '\n') {
            row.push(field.replace(/\r$/, ''));
            rows.push(row);
            if (rows.length > 100000) throw new Error('CSV exceeds the 100,000 row limit');
            row = [];
            field = '';
        }
        else field += char;
    }
    if (quoted) throw new Error('Malformed CSV: unclosed quoted field');
    if (field.length || row.length) { row.push(field.replace(/\r$/, '')); rows.push(row); }
    return rows;
}

function analyticsSubjectFor(category) {
    const raw = String(category || '').trim();
    if (!raw) return 'Uncategorized';
    return ANALYTICS_SUBJECT_ALIASES[raw.toLowerCase()] || raw;
}

function analyticsSubjectShort(subject) {
    const raw = String(subject || '').trim();
    if (ANALYTICS_SUBJECT_SHORT[raw]) return ANALYTICS_SUBJECT_SHORT[raw];
    return raw ? raw.slice(0, 3).toUpperCase() : '—';
}

function analyticsSubjectColor(subject) {
    const raw = String(subject || '').trim();
    if (ANALYTICS_SUBJECT_COLORS[raw]) return ANALYTICS_SUBJECT_COLORS[raw];
    let hash = 0;
    for (let index = 0; index < raw.length; index += 1) {
        hash = ((hash * 31) + raw.charCodeAt(index)) >>> 0;
    }
    return ANALYTICS_SUBJECT_FALLBACK_COLORS[hash % ANALYTICS_SUBJECT_FALLBACK_COLORS.length];
}

function compareAnalyticsSubjects(a, b) {
    const ia = ANALYTICS_SUBJECT_ORDER.indexOf(a);
    const ib = ANALYTICS_SUBJECT_ORDER.indexOf(b);
    if (ia === -1 && ib === -1) return a.localeCompare(b);
    if (ia === -1) return 1;
    if (ib === -1) return -1;
    return ia - ib;
}

function ensureTeamSubject(team, subject) {
    const stats = globalTeamStats[team];
    if (!stats) return null;
    if (!stats.subjects) stats.subjects = {};
    if (!stats.subjects[subject]) {
        stats.subjects[subject] = { tossupPoints: 0, bonusPoints: 0, bonusHeard: 0, correct: 0, negs: 0, heard: new Set() };
    }
    return stats.subjects[subject];
}

function processCSVData(csvText, fileName) {
    const rows = parseCSVRows(csvText);
    if (!rows.length) return;
    if (gamesProcessed.has(fileName)) return;
    gamesProcessed.add(fileName);
    const headers = rows[0].map((header) => header.trim());
    const fileTeams = new Set();
    const fileQuestions = new Set();
    const fileBossups = new Set();
    const fileQuestionMeta = new Map();
    const fileQuestionStatus = new Map();
    const fileQuestionBuzzes = new Map();
    const teamQuestionStats = new Map();
    const teamBonusStats = new Map();

    rows.slice(1).forEach((values) => {
        const row = {};
        headers.forEach((header, i) => { row[header] = values[i] ? values[i].trim() : ''; });
        const eventType = row['Event_Type'];
        const team = row['Team'];
        const player = row['Player'];
        if (!team || !eventType) return;
        // Dead tossups and challenges log Team "None". Keep their question in the
        // heard count, but never show a fake None team in Team Performance.
        const isFakeTeam = String(team).trim() === 'None';
        const qNum = row['Q_Num'];
        // A manual score adjustment is not a question, so it contributes no subject or
        // question-buzzpoint row. Everything else carries its packet metadata.
        const isQuestionEvent = Boolean(qNum) && eventType !== 'MANUAL_OVERRIDE';
        if (isQuestionEvent) {
            fileQuestions.add(qNum);
            let meta = fileQuestionMeta.get(qNum);
            if (!meta) {
                meta = {
                    category: row['Category'] || '',
                    type: row['Type'] || '',
                    text: row['QuestionText'] || '',
                    answer: row['Answer'] || '',
                    bonusText: row['BonusText'] || '',
                    bonusAnswer: row['BonusAnswer'] || '',
                };
                fileQuestionMeta.set(qNum, meta);
            } else {
                for (const [field, header] of [
                    ['category', 'Category'], ['type', 'Type'], ['text', 'QuestionText'],
                    ['answer', 'Answer'], ['bonusText', 'BonusText'], ['bonusAnswer', 'BonusAnswer'],
                ]) {
                    if (!meta[field] && row[header]) meta[field] = row[header];
                }
            }
            if (eventType === 'BOSSUP') fileBossups.add(qNum);
            if (eventType === 'DEAD_TOSSUP' || eventType === 'CHALLENGE') {
                fileQuestionStatus.set(qNum, eventType === 'DEAD_TOSSUP' ? 'dead' : 'challenge');
            }
            if (!fileQuestionBuzzes.has(qNum)) fileQuestionBuzzes.set(qNum, []);
        }
        if (isFakeTeam) return;
        fileTeams.add(team);

        const points = parseInt(row['Points']) || 0;
        const isCorrect = row['Correct'] === 'True';
        const buzzTime = parseFloat(row['Buzz_Time']) || 0.0;
        const buzzpoint = row['Buzzpoint'] || "";

        if (!globalTeamStats[team]) {
            globalTeamStats[team] = { games: new Set(), heard: new Set(), subjects: {}, total_points: 0, tossup_points: 0, bonus_points: 0, bonus_heard: 0, correct: 0, negs: 0, interrupts: 0 };
        }
        globalTeamStats[team].games.add(fileName);
        globalTeamStats[team].total_points += points;

        if (eventType === 'TOSSUP' || eventType === 'TOSSUP_REBOUND' || eventType === 'BOSSUP') {
            globalTeamStats[team].tossup_points += points;
            if (isCorrect) globalTeamStats[team].correct += 1;
            if (points === -4) { globalTeamStats[team].negs += 1; globalTeamStats[team].interrupts += 1; }
            if (isQuestionEvent) {
                if (!teamQuestionStats.has(team)) teamQuestionStats.set(team, new Map());
                const byQuestion = teamQuestionStats.get(team);
                const entry = byQuestion.get(qNum) || { points: 0, correct: 0, negs: 0 };
                entry.points += points;
                if (isCorrect) entry.correct += 1;
                if (points === -4) entry.negs += 1;
                byQuestion.set(qNum, entry);
                if (player) {
                    fileQuestionBuzzes.get(qNum).push({
                        team, player, correct: isCorrect, points, buzzpoint, buzzTime, eventType,
                    });
                }
            }
        } else if (eventType === 'UNJUDGED') {
            // A judge outage stops the question with no verdict. Keep the buzz, but mark
            // it neutral so the card does not claim the tossup had no buzz.
            if (isQuestionEvent && player) {
                fileQuestionBuzzes.get(qNum).push({
                    team, player, correct: null, unjudged: true, points: 0, buzzpoint, buzzTime, eventType,
                });
            }
        } else if (eventType === 'BONUS') {
            globalTeamStats[team].bonus_points += points;
            globalTeamStats[team].bonus_heard += 1;
            if (isQuestionEvent) {
                if (!teamBonusStats.has(team)) teamBonusStats.set(team, new Map());
                const byQuestion = teamBonusStats.get(team);
                const bucket = byQuestion.get(qNum) || { points: 0, heard: 0 };
                bucket.points += points;
                bucket.heard += 1;
                byQuestion.set(qNum, bucket);
            }
        }

        if (player && (eventType === 'TOSSUP' || eventType === 'TOSSUP_REBOUND' || eventType === 'BOSSUP')) {
            const pKey = `${team} - ${player}`;
            if (!globalPlayerStats[pKey]) {
                globalPlayerStats[pKey] = { team: team, games: new Set(), buzzes: 0, points: 0, correct: 0, negs: 0, int_attempts: 0, int_correct: 0, total_speed: 0.0 };
            }
            
            let p = globalPlayerStats[pKey];
            p.games.add(fileName);
            p.buzzes += 1;
            p.points += points;
            if (buzzTime > 0) p.total_speed += buzzTime;

            const isInterrupt = (buzzpoint.toLowerCase() !== "full read" && buzzpoint !== "") || points === -4;
            
            if (isCorrect) p.correct += 1;
            if (points === -4) p.negs += 1;

            if (isInterrupt) {
                p.int_attempts += 1;
                if (isCorrect) p.int_correct += 1;
            }
        }
    });

    // One question record per file and question number, with the packet text copied in.
    for (const [qNum, meta] of fileQuestionMeta) {
        const subject = analyticsSubjectFor(meta.category);
        meta.subject = subject;
        if (subject) globalSubjects.add(subject);
        const key = `${fileName}\u0000${qNum}`;
        globalQuestions.set(key, {
            key,
            fileName,
            qNum,
            category: meta.category,
            subject,
            type: meta.type,
            text: meta.text,
            answer: meta.answer,
            bonusText: meta.bonusText,
            bonusAnswer: meta.bonusAnswer,
            buzzes: fileQuestionBuzzes.get(qNum) || [],
            status: fileQuestionStatus.get(qNum) || '',
            heard: fileTeams.size * (fileBossups.has(qNum) ? 2 : 1),
        });
        globalQuestionOrder.push(key);
    }

    // Every team in a match hears every question, including the questions the other
    // team answered. A rebound or bonus adds no tossup; a bossup is one extra tossup
    // heard for each team, counted once per question no matter how many buzzes it had.
    for (const team of fileTeams) {
        const stats = globalTeamStats[team];
        if (!stats) continue;
        for (const qNum of fileQuestions) stats.heard.add(`${fileName}:${qNum}`);
        for (const qNum of fileBossups) stats.heard.add(`${fileName}:bossup:${qNum}`);

        // The subject heard count mirrors the total: every question in the file, plus a
        // bossup's second tossup. Points come only from the team's own tossup rows.
        for (const [qNum, meta] of fileQuestionMeta) {
            const bucket = ensureTeamSubject(team, meta.subject);
            if (bucket) bucket.heard.add(`${fileName}:${qNum}`);
        }
        for (const qNum of fileBossups) {
            const meta = fileQuestionMeta.get(qNum);
            if (!meta) continue;
            const bucket = ensureTeamSubject(team, meta.subject);
            if (bucket) bucket.heard.add(`${fileName}:bossup:${qNum}`);
        }
        const questionStats = teamQuestionStats.get(team);
        if (questionStats) {
            for (const [qNum, entry] of questionStats) {
                const meta = fileQuestionMeta.get(qNum);
                if (!meta) continue;
                const bucket = ensureTeamSubject(team, meta.subject);
                if (bucket) {
                    bucket.tossupPoints += entry.points;
                    bucket.correct += entry.correct;
                    bucket.negs += entry.negs;
                }
            }
        }
        const bonusByQuestion = teamBonusStats.get(team);
        if (bonusByQuestion) {
            for (const [qNum, bonus] of bonusByQuestion) {
                const meta = fileQuestionMeta.get(qNum);
                if (!meta) continue;
                const bucket = ensureTeamSubject(team, meta.subject);
                if (bucket) {
                    bucket.bonusPoints += bonus.points;
                    bucket.bonusHeard += bonus.heard;
                }
            }
        }
    }
}

function renderAnalyticsTables() {
    if(teamStatsBody) teamStatsBody.innerHTML = "";
    const sortedTeams = Object.entries(globalTeamStats).sort((a, b) => (b[1].total_points / b[1].games.size) - (a[1].total_points / a[1].games.size));
    if (!sortedTeams.length && teamStatsBody) {
        const empty = document.createElement('tr');
        const cell = document.createElement('td');
        cell.colSpan = 8;
        cell.className = 'py-4 text-center text-slate-600';
        cell.textContent = 'Awaiting data...';
        empty.appendChild(cell);
        teamStatsBody.appendChild(empty);
    }
    
    sortedTeams.forEach(([team, data]) => {
        const gp = data.games.size;
        const ppg = (data.total_points / gp).toFixed(2);
        // PPB is points per bonus played, not per correct tossup. A bossup replaces
        // the bonus and has no BONUS row, so it cannot lower this denominator.
        const ppb = data.bonus_heard > 0 ? (data.bonus_points / data.bonus_heard).toFixed(2) : "\u2014";
        const ppth = data.heard.size > 0 ? (data.tossup_points / data.heard.size).toFixed(2) : "\u2014";

        const tr = document.createElement('tr');
        const teamCell = document.createElement('td');
        teamCell.className = 'py-2 px-3 font-bold';
        teamCell.textContent = team;
        tr.append(teamCell);
        for (const [value, className] of [
            [gp, 'py-2 px-3'], [data.total_points, 'py-2 px-3'], [ppg, 'py-2 px-3 text-teamA'],
            [ppb, 'py-2 px-3 text-purple-300 font-bold'], [ppth, 'py-2 px-3 text-teamA font-bold'],
            [data.correct, 'py-2 px-3'], [data.negs, 'py-2 px-3 text-red-400']
        ]) {
            const cell = document.createElement('td');
            cell.className = className;
            cell.textContent = String(value);
            tr.append(cell);
        }
        if(teamStatsBody) teamStatsBody.appendChild(tr);
    });

    if(playerStatsBody) playerStatsBody.innerHTML = "";
    const sortedPlayers = Object.entries(globalPlayerStats).sort((a, b) => b[1].points - a[1].points);
    if (!sortedPlayers.length && playerStatsBody) {
        const empty = document.createElement('tr');
        const cell = document.createElement('td');
        cell.colSpan = 7;
        cell.className = 'py-4 text-center text-slate-600';
        cell.textContent = 'Awaiting data...';
        empty.appendChild(cell);
        playerStatsBody.appendChild(empty);
    }

    sortedPlayers.forEach(([pKey, p]) => {
        const gp = p.games.size;
        const ppg = (p.points / gp).toFixed(2);
        const ppa = p.buzzes > 0 ? (p.points / p.buzzes).toFixed(2) : "0.00";
        const intRate = p.buzzes > 0 ? ((p.int_attempts / p.buzzes) * 100).toFixed(1) : "0.0";
        const intAcc = p.int_attempts > 0 ? ((p.int_correct / p.int_attempts) * 100).toFixed(1) : "0.0";
        const avgSpd = p.buzzes > 0 && p.total_speed > 0 ? (p.total_speed / p.buzzes).toFixed(3) : "N/A";

        const tr = document.createElement('tr');
        const identityCell = document.createElement('td');
        identityCell.className = 'py-2 px-3 font-bold';
        const playerName = document.createElement('span');
        playerName.className = 'block';
        playerName.textContent = pKey.split('-').slice(1).join('-').trim();
        const teamName = document.createElement('span');
        teamName.className = 'text-[9px] text-slate-500';
        teamName.textContent = p.team;
        identityCell.append(playerName, teamName);
        tr.append(identityCell);
        for (const [value, className] of [
            [p.points, 'py-2 px-3'], [ppg, 'py-2 px-3'], [ppa, 'py-2 px-3 text-amber-300 font-bold'],
            [`${intAcc}%`, `py-2 px-3 ${intAcc > 50 ? 'text-teamA' : 'text-slate-400'}`],
            [`${intRate}%`, 'py-2 px-3 text-red-400'], [avgSpd, 'py-2 px-3 text-cyan-400']
        ]) {
            const cell = document.createElement('td');
            cell.className = className;
            cell.textContent = String(value);
            tr.append(cell);
        }
        if(playerStatsBody) playerStatsBody.appendChild(tr);
    });

    renderSubjectStats();
    renderQuestionBuzzpoints();
}

function subjectBonusConversion(points, heard) {
    return heard > 0 ? (points / (heard * ANALYTICS_BONUS_POINT_VALUE)) * 100 : null;
}

function subjectConversionLabel(value) {
    return value === null ? '\u2014' : `${value.toFixed(1)}%`;
}

function createSubjectStatCell(bucket, teamLabel, subject, heard) {
    const cell = document.createElement('td');
    cell.className = 'py-2 px-2 text-center font-mono align-top';
    if (!bucket || !heard) {
        cell.textContent = '\u2014';
        cell.style.color = '#475569';
        cell.title = `${teamLabel} \u00b7 ${subject}: no questions heard`;
        return cell;
    }
    const ppth = bucket.tossupPoints / heard;
    const main = document.createElement('span');
    main.className = 'analytics-subject-ppth block font-bold';
    main.textContent = ppth.toFixed(2);
    main.style.color = ppth < 0 ? '#ff0055' : (ppth >= 2 ? analyticsSubjectColor(subject) : '#cbd5e1');
    const conversion = subjectBonusConversion(bucket.bonusPoints, bucket.bonusHeard);
    const detail = document.createElement('span');
    detail.className = 'analytics-subject-detail block text-[10px] leading-tight text-slate-400';
    detail.textContent = `${bucket.correct}C \u00b7 ${bucket.negs}N \u00b7 B ${conversion === null ? '\u2014' : `${conversion.toFixed(0)}%`}`;
    cell.append(main, detail);
    const bonusText = bucket.bonusHeard
        ? `${bucket.bonusPoints} bonus pts / ${bucket.bonusHeard} heard (${(bucket.bonusPoints / bucket.bonusHeard).toFixed(2)} PPB, ${conversion.toFixed(1)}% conversion)`
        : 'no bonuses heard';
    const negLabel = bucket.negs === 1 ? 'neg' : 'negs';
    cell.title = `${teamLabel} \u00b7 ${subject}: ${bucket.tossupPoints} tossup pts / ${heard} heard \u00b7 ${bucket.correct} correct, ${bucket.negs} ${negLabel} \u00b7 ${bonusText}`;
    return cell;
}

// The subject table's summary comes from its own buckets, so its columns always add up
// even when a malformed tossup row cannot be placed in a subject.
function sumSubjectBuckets(data, subjects) {
    let tossupPoints = 0;
    let correct = 0;
    let negs = 0;
    let bonusPoints = 0;
    let bonusHeard = 0;
    for (const subject of subjects) {
        const bucket = data.subjects && data.subjects[subject];
        if (!bucket) continue;
        tossupPoints += bucket.tossupPoints;
        correct += bucket.correct;
        negs += bucket.negs;
        bonusPoints += bucket.bonusPoints;
        bonusHeard += bucket.bonusHeard;
    }
    return { tossupPoints, correct, negs, bonusPoints, bonusHeard };
}

function buildSubjectTotals(sortedTeams, subjects) {
    const totals = { heard: 0, tossupPoints: 0, correct: 0, negs: 0, bonusPoints: 0, bonusHeard: 0, subjects: {} };
    for (const [, data] of sortedTeams) {
        totals.heard += data.heard.size;
        for (const subject of subjects) {
            const bucket = data.subjects && data.subjects[subject];
            if (!bucket) continue;
            if (!totals.subjects[subject]) {
                totals.subjects[subject] = { heard: 0, tossupPoints: 0, correct: 0, negs: 0, bonusPoints: 0, bonusHeard: 0 };
            }
            const target = totals.subjects[subject];
            target.heard += bucket.heard.size;
            target.tossupPoints += bucket.tossupPoints;
            target.correct += bucket.correct;
            target.negs += bucket.negs;
            target.bonusPoints += bucket.bonusPoints;
            target.bonusHeard += bucket.bonusHeard;
        }
    }
    for (const subject of subjects) {
        const bucket = totals.subjects[subject];
        if (!bucket) continue;
        totals.tossupPoints += bucket.tossupPoints;
        totals.correct += bucket.correct;
        totals.negs += bucket.negs;
        totals.bonusPoints += bucket.bonusPoints;
        totals.bonusHeard += bucket.bonusHeard;
    }
    return totals;
}

function renderSubjectStats() {
    if (!subjectStatsHead || !subjectStatsBody) return;
    const subjects = [...globalSubjects].sort(compareAnalyticsSubjects);
    subjectStatsHead.replaceChildren();
    for (const [label, className, title] of [
        ['TEAM', 'py-2 px-3', ''],
        ['HEARD', 'py-2 px-3', 'Tossups heard, including bossups'],
        ['TU PTS', 'py-2 px-3', 'Tossup points, including negs'],
        ['PPTUH', 'py-2 px-3 text-neonGreen', 'Points per tossup heard'],
        ['TU CORR', 'py-2 px-3 text-teamA', 'Correct tossup answers'],
        ['NEGS', 'py-2 px-3 text-red-400', 'Tossups answered for -4'],
        ['BONUS %', 'py-2 px-3 text-purple-300', `Bonus conversion: bonus points / (${ANALYTICS_BONUS_POINT_VALUE} x bonuses heard)`],
    ]) {
        const th = document.createElement('th');
        th.className = className;
        th.textContent = label;
        if (title) th.title = title;
        subjectStatsHead.appendChild(th);
    }
    subjects.forEach((subject) => {
        const th = document.createElement('th');
        th.className = 'py-2 px-2 text-center';
        th.textContent = analyticsSubjectShort(subject);
        th.title = `${subject} \u2014 points per tossup heard`;
        th.style.color = analyticsSubjectColor(subject);
        subjectStatsHead.appendChild(th);
    });

    subjectStatsBody.replaceChildren();
    const sortedTeams = Object.entries(globalTeamStats).sort((a, b) => (b[1].total_points / b[1].games.size) - (a[1].total_points / a[1].games.size));
    if (!sortedTeams.length) {
        const empty = document.createElement('tr');
        const cell = document.createElement('td');
        cell.colSpan = 7 + subjects.length;
        cell.className = 'py-4 text-center text-slate-600';
        cell.textContent = 'Awaiting data...';
        empty.appendChild(cell);
        subjectStatsBody.appendChild(empty);
        return;
    }

    sortedTeams.forEach(([team, data]) => {
        const tr = document.createElement('tr');
        const subjectSummary = sumSubjectBuckets(data, subjects);
        const overallPpth = data.heard.size > 0 ? (subjectSummary.tossupPoints / data.heard.size).toFixed(2) : '\u2014';
        const overallConversion = subjectBonusConversion(subjectSummary.bonusPoints, subjectSummary.bonusHeard);
        for (const [value, className] of [
            [team, 'py-2 px-3 font-bold'], [data.heard.size, 'py-2 px-3'],
            [subjectSummary.tossupPoints, 'py-2 px-3'], [overallPpth, 'py-2 px-3 text-teamA font-bold'],
            [subjectSummary.correct, 'py-2 px-3'], [subjectSummary.negs, 'py-2 px-3 text-red-400'],
            [subjectConversionLabel(overallConversion), `py-2 px-3 ${overallConversion === null ? 'text-slate-600' : 'text-purple-300 font-bold'}`],
        ]) {
            const cell = document.createElement('td');
            cell.className = className;
            cell.textContent = String(value);
            tr.appendChild(cell);
        }
        subjects.forEach((subject) => {
            const bucket = data.subjects && data.subjects[subject];
            tr.appendChild(createSubjectStatCell(bucket, team, subject, bucket ? bucket.heard.size : 0));
        });
        subjectStatsBody.appendChild(tr);
    });

    const totals = buildSubjectTotals(sortedTeams, subjects);

    const totalRow = document.createElement('tr');
    totalRow.className = 'border-t-2 border-neonAmber/50 bg-black/40 font-bold';
    const totalPpth = totals.heard > 0 ? (totals.tossupPoints / totals.heard).toFixed(2) : '\u2014';
    const totalConversion = subjectBonusConversion(totals.bonusPoints, totals.bonusHeard);
    for (const [value, className] of [
        ['ALL TEAMS', 'py-2 px-3 font-black text-neonAmber'],
        [totals.heard, 'py-2 px-3'], [totals.tossupPoints, 'py-2 px-3'],
        [totalPpth, 'py-2 px-3 text-teamA'], [totals.correct, 'py-2 px-3'],
        [totals.negs, 'py-2 px-3 text-red-400'],
        [subjectConversionLabel(totalConversion), `py-2 px-3 ${totalConversion === null ? 'text-slate-600' : 'text-purple-300'}`],
    ]) {
        const cell = document.createElement('td');
        cell.className = className;
        cell.textContent = String(value);
        totalRow.appendChild(cell);
    }
    subjects.forEach((subject) => {
        const bucket = totals.subjects[subject];
        totalRow.appendChild(createSubjectStatCell(bucket, 'ALL TEAMS', subject, bucket ? bucket.heard : 0));
    });
    subjectStatsBody.appendChild(totalRow);
}

function renderQuestionSubjectFilters(subjects) {
    if (!questionSubjectFilters) return;
    questionSubjectFilters.replaceChildren();
    for (const subject of ['ALL', ...subjects]) {
        const active = questionSubjectFilter === subject;
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.dataset.subject = subject;
        btn.textContent = subject === 'ALL' ? 'All subjects' : subject;
        btn.className = `px-2 py-1 rounded text-[10px] font-mono uppercase border transition ${
            active
                ? 'bg-neonCyan text-black border-neonCyan font-bold'
                : 'bg-black text-slate-400 border-borderDark hover:text-white'
        }`;
        btn.addEventListener('click', () => {
            questionSubjectFilter = subject;
            renderQuestionBuzzpoints();
        });
        questionSubjectFilters.appendChild(btn);
    }
}

function renderQuestionBuzzpoints() {
    const questions = globalQuestionOrder
        .map((key) => globalQuestions.get(key))
        .filter(Boolean);
    const subjects = [...new Set(questions.map((question) => question.subject).filter(Boolean))]
        .sort(compareAnalyticsSubjects);
    if (questionSubjectFilter !== 'ALL' && !subjects.includes(questionSubjectFilter)) {
        questionSubjectFilter = 'ALL';
    }
    const filtered = questionSubjectFilter === 'ALL'
        ? questions
        : questions.filter((question) => question.subject === questionSubjectFilter);
    if (questionCountBadge) {
        questionCountBadge.textContent = questionSubjectFilter === 'ALL'
            ? `${questions.length} QUESTION${questions.length === 1 ? '' : 'S'}`
            : `${filtered.length} OF ${questions.length} QUESTIONS`;
    }
    renderQuestionSubjectFilters(subjects);
    if (!questionBuzzList) return;
    questionBuzzList.replaceChildren();
    if (!filtered.length) {
        const empty = document.createElement('p');
        empty.className = 'text-xs font-mono text-slate-500';
        empty.textContent = questions.length
            ? 'No questions match this subject filter.'
            : 'Awaiting data...';
        questionBuzzList.appendChild(empty);
        return;
    }
    filtered.forEach((question) => questionBuzzList.appendChild(buildQuestionBuzzCard(question)));
}

function questionChip(text, className, color) {
    const chip = document.createElement('span');
    chip.className = className;
    chip.textContent = text;
    if (color) chip.style.color = color;
    return chip;
}

function appendBuzzHighlightedText(target, text, buzzes) {
    // Highlight the word or phrase each player buzzed on, like the Buzzboard. The text
    // comes from the CSV, so every piece is added as a text node, never as HTML.
    const hits = [];
    const seen = new Set();
    for (const buzz of buzzes) {
        const phrase = String(buzz.buzzpoint || '').trim();
        if (!phrase || /^full read$/i.test(phrase)) continue;
        const needle = phrase.toLowerCase();
        if (seen.has(needle)) continue;
        const start = text.toLowerCase().indexOf(needle);
        if (start === -1) continue;
        seen.add(needle);
        hits.push({ start, end: start + phrase.length, buzz });
    }
    hits.sort((a, b) => a.start - b.start);
    let cursor = 0;
    for (const hit of hits) {
        if (hit.start < cursor) continue;
        target.appendChild(document.createTextNode(text.slice(cursor, hit.start)));
        const mark = document.createElement('mark');
        mark.className = 'analytics-buzz-word rounded-sm px-0.5';
        const color = hit.buzz.unjudged ? '#fbbf24' : (hit.buzz.correct ? '#00ff66' : '#ff0055');
        mark.style.background = `${color}26`;
        mark.style.borderBottom = `2px solid ${color}`;
        mark.style.color = '#f8fafc';
        mark.textContent = text.slice(hit.start, hit.end);
        const verdict = hit.buzz.unjudged ? 'unjudged' : (hit.buzz.correct ? 'correct' : 'incorrect');
        mark.title = `${hit.buzz.player || 'Buzz'} (${hit.buzz.team || 'Unknown team'}) buzzed on this word \u2014 ${verdict}`;
        target.appendChild(mark);
        cursor = hit.end;
    }
    target.appendChild(document.createTextNode(text.slice(cursor)));
}

function buildQuestionBuzzCard(question) {
    const card = document.createElement('div');
    card.className = 'question-buzz-card bg-panel border border-borderDark rounded-xl overflow-hidden';
    card.dataset.q = question.qNum;
    card.dataset.file = question.fileName;
    const accent = analyticsSubjectColor(question.subject);
    card.style.borderLeft = `3px solid ${accent}`;

    const head = document.createElement('button');
    head.type = 'button';
    head.className = 'w-full text-left px-3 py-2.5 flex flex-wrap items-center gap-x-3 gap-y-1.5 hover:bg-panelHover transition';
    head.appendChild(questionChip(`Q${question.qNum}`, 'text-neonAmber font-mono font-bold text-xs'));
    const fileChip = questionChip(question.fileName, 'px-1.5 py-0.5 rounded bg-black border border-borderDark text-slate-400 font-mono text-[9px] max-w-[190px] truncate');
    fileChip.title = question.fileName;
    head.appendChild(fileChip);
    const subjectChip = questionChip(
        question.category || question.subject,
        'px-2 py-0.5 rounded bg-black border font-mono text-[10px] font-bold uppercase',
        accent,
    );
    subjectChip.style.borderColor = `${accent}88`;
    subjectChip.style.background = `${accent}14`;
    subjectChip.title = `Subject: ${question.subject}`;
    head.appendChild(subjectChip);
    head.appendChild(questionChip(
        question.type ? `Tossup \u00b7 ${question.type}` : 'Tossup',
        'px-2 py-0.5 rounded bg-black border border-borderDark text-slate-300 font-mono text-[10px] uppercase',
    ));
    if (question.status) {
        head.appendChild(questionChip(
            question.status === 'dead' ? 'DEAD' : 'CHALLENGE',
            'px-2 py-0.5 rounded bg-black border border-neonPink/60 text-neonPink font-mono text-[10px] font-black uppercase',
        ));
    }
    const correct = question.buzzes.filter((buzz) => buzz.correct).length;
    head.appendChild(questionChip(
        `${question.heard} heard \u00b7 ${question.buzzes.length} buzz${question.buzzes.length === 1 ? '' : 'es'} \u00b7 ${correct} correct`,
        'ml-auto text-[10px] font-mono text-slate-500 uppercase whitespace-nowrap',
    ));
    const snippet = document.createElement('span');
    snippet.className = 'basis-full min-w-0 truncate text-[11px] font-mono text-slate-400';
    snippet.textContent = question.text || 'No question text in this CSV \u2014 re-export the match to include it.';
    head.appendChild(snippet);
    const arrow = questionChip('\u25be', 'text-slate-500 transition-transform duration-200');
    head.appendChild(arrow);
    card.appendChild(head);

    const open = openQuestionKeys.has(question.key);
    if (open) {
        arrow.style.transform = 'rotate(180deg)';
        // The open body shows the full text; the header preview would repeat it.
        snippet.classList.add('hidden');
    }
    const body = document.createElement('div');
    body.className = `border-t border-borderDark p-3 space-y-3 bg-black/40 ${open ? '' : 'hidden'}`;
    card.appendChild(body);

    const prose = document.createElement('p');
    prose.className = 'text-[13px] leading-relaxed text-slate-200 whitespace-pre-wrap';
    if (question.text) {
        appendBuzzHighlightedText(prose, question.text, question.buzzes);
    } else {
        prose.textContent = 'This export did not carry the question text. Re-export the match to include it.';
    }
    body.appendChild(prose);

    const answerRow = document.createElement('div');
    answerRow.className = 'flex flex-wrap items-center gap-2';
    const answerBtn = document.createElement('button');
    answerBtn.type = 'button';
    answerBtn.className = 'px-2 py-1 rounded bg-black border border-borderDark text-[10px] font-mono font-bold uppercase text-slate-300 hover:border-neonGreen hover:text-neonGreen transition';
    answerBtn.textContent = 'Show answer';
    answerRow.appendChild(answerBtn);
    const answerBox = document.createElement('div');
    answerBox.className = 'bg-black border border-borderDark rounded-lg p-2.5 text-xs font-mono text-slate-200 space-y-1 hidden';
    const answerLine = document.createElement('p');
    answerLine.appendChild(questionChip('Answer: ', 'font-bold text-neonGreen'));
    answerLine.appendChild(questionChip(question.answer || '\u2014', ''));
    answerBox.appendChild(answerLine);
    if (question.bonusText || question.bonusAnswer) {
        const bonusLine = document.createElement('p');
        bonusLine.className = 'text-slate-300';
        bonusLine.appendChild(questionChip('Bonus: ', 'font-bold text-neonCyan'));
        bonusLine.appendChild(questionChip(question.bonusText || '\u2014', ''));
        answerBox.appendChild(bonusLine);
        const bonusAnswerLine = document.createElement('p');
        bonusAnswerLine.appendChild(questionChip('Bonus answer: ', 'font-bold text-neonCyan'));
        bonusAnswerLine.appendChild(questionChip(question.bonusAnswer || '\u2014', ''));
        answerBox.appendChild(bonusAnswerLine);
    }
    answerBtn.addEventListener('click', () => {
        const hidden = answerBox.classList.toggle('hidden');
        answerBtn.textContent = hidden ? 'Show answer' : 'Hide answer';
    });
    body.appendChild(answerRow);
    body.appendChild(answerBox);

    if (!question.buzzes.length) {
        const none = document.createElement('p');
        none.className = 'text-[11px] font-mono text-slate-500';
        none.textContent = question.status === 'dead'
            ? 'No buzz \u2014 the tossup died.'
            : (question.status === 'challenge' ? 'No buzz \u2014 the question was challenged.' : 'No tossup buzz recorded.');
        body.appendChild(none);
    } else {
        const wrap = document.createElement('div');
        wrap.className = 'overflow-x-auto';
        const table = document.createElement('table');
        table.className = 'w-full text-left font-mono text-[11px] whitespace-nowrap';
        const thead = document.createElement('thead');
        const headRow = document.createElement('tr');
        headRow.className = 'border-b border-borderDark text-[9px] text-slate-500 uppercase';
        for (const label of ['PLAYER', 'TEAM', 'BUZZPOINT', 'TIME', 'RESULT']) {
            const th = document.createElement('th');
            th.className = 'py-1.5 pr-4';
            th.textContent = label;
            headRow.appendChild(th);
        }
        thead.appendChild(headRow);
        table.appendChild(thead);
        const tbody = document.createElement('tbody');
        tbody.className = 'divide-y divide-borderDark text-slate-300';
        question.buzzes.forEach((buzz) => {
            const tr = document.createElement('tr');
            for (const value of [buzz.player, buzz.team]) {
                const cell = document.createElement('td');
                cell.className = 'py-1.5 pr-4';
                cell.textContent = value || '\u2014';
                tr.appendChild(cell);
            }
            const pointCell = document.createElement('td');
            pointCell.className = 'py-1.5 pr-4 text-slate-400';
            pointCell.textContent = buzz.buzzpoint || '\u2014';
            tr.appendChild(pointCell);
            const timeCell = document.createElement('td');
            timeCell.className = 'py-1.5 pr-4 text-cyan-400';
            timeCell.textContent = buzz.buzzTime > 0 ? `${buzz.buzzTime.toFixed(2)}s` : '\u2014';
            tr.appendChild(timeCell);
            const resultCell = document.createElement('td');
            if (buzz.unjudged) {
                resultCell.className = 'py-1.5 pr-4 font-bold text-neonAmber';
                resultCell.textContent = 'Unjudged';
            } else {
                resultCell.className = `py-1.5 pr-4 font-bold ${buzz.correct ? 'text-neonGreen' : 'text-neonPink'}`;
                const kind = buzz.eventType === 'TOSSUP_REBOUND' ? ' (rebound)' : (buzz.eventType === 'BOSSUP' ? ' (bossup)' : '');
                resultCell.textContent = `${buzz.correct ? 'Correct' : 'Incorrect'} ${buzz.points > 0 ? '+' : ''}${buzz.points}${kind}`;
            }
            tr.appendChild(resultCell);
            tbody.appendChild(tr);
        });
        table.appendChild(tbody);
        wrap.appendChild(table);
        body.appendChild(wrap);
    }

    head.addEventListener('click', () => {
        const hidden = body.classList.toggle('hidden');
        arrow.style.transform = hidden ? 'rotate(0deg)' : 'rotate(180deg)';
        snippet.classList.toggle('hidden', !hidden);
        if (hidden) openQuestionKeys.delete(question.key);
        else openQuestionKeys.add(question.key);
    });
    return card;
}
// ... [Existing analytics.js code] ...

const btnCloudAnalytics = document.getElementById('btn-cloud-analytics');

if (btnCloudAnalytics) {
    btnCloudAnalytics.addEventListener('click', async () => {
        if (!window.loadMatchLogsFromCloud) return;
        
        if (csvStatusText) {
            csvStatusText.innerText = "FETCHING CLOUD LOGS...";
            csvStatusText.className = "text-xs font-mono mt-1 block uppercase text-amber-500 font-bold";
        }
        
        try {
            const logs = await window.loadMatchLogsFromCloud();
            
            if (logs.length === 0) {
                alert("No match logs found in your cloud profile.");
                resetAnalytics();
                return;
            }
            
            // Standard CSV Headers expected by your processCSVData function
            const headers = ["Q_Num", "Event_Type", "Team", "Player", "Correct", "Points", "Buzzpoint", "Buzz_Time", "Score_A", "Score_B", "Category", "Type", "QuestionText", "Answer", "BonusText", "BonusAnswer"];
            
            logs.forEach(cloudDoc => {
                const fileName = `cloud_${cloudDoc.roomId}_${cloudDoc.updatedAt}.csv`;
                let csvContent = headers.join(",") + "\n";
                
                // Convert the JSON payload array back to a raw CSV string
                cloudDoc.log.forEach(row => {
                    const values = headers.map(h => {
                        let val = row[h] !== undefined ? row[h] : "";
                        // Wrap in quotes to prevent internal commas from breaking the parser
                        return `"${String(val).replaceAll('"', '""')}"`; 
                    });
                    csvContent += values.join(",") + "\n";
                });
                
                // Feed the generated CSV string directly into your existing parser!
                processCSVData(csvContent, fileName);
            });
            
            renderAnalyticsTables();
            
            if (csvCountBadge) {
                csvCountBadge.style.display = "block";
                csvCountBadge.innerText = `${gamesProcessed.size} GAMES PROCESSED`;
            }
            if (csvStatusText) {
                csvStatusText.innerText = "CLOUD ANALYTICS COMPILED SUCCESSFULLY";
                csvStatusText.className = "text-xs font-mono mt-1 block uppercase text-teamA font-bold";
            }
            
        } catch (err) {
            console.error("Error loading cloud analytics:", err);
            if (csvStatusText) {
                csvStatusText.innerText = "ERROR FETCHING CLOUD LOGS";
                csvStatusText.className = "text-xs font-mono mt-1 block uppercase text-red-500 font-bold";
            }
            alert("Failed to load cloud logs. Check console for details.");
        }
    });
}