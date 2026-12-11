const API = location.port === '5050' ? '/api' : 'http://127.0.0.1:5050/api';
const POSTER_BASE = 'https://image.tmdb.org/t/p/w500';
const PLACEHOLDER = 'data:image/svg+xml;utf8,' + encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" width="500" height="750"><rect width="100%" height="100%" fill="#e9ecef"/>' +
    '<text x="50%" y="50%" fill="#adb5bd" font-family="Arial" font-size="36" text-anchor="middle">No poster</text></svg>');

// ---------------------------------------------------------------- helpers
async function api(path, method = 'GET', body) {
    const res = await fetch(API + path, {
        method,
        headers: body ? { 'Content-Type': 'application/json' } : {},
        body: body ? JSON.stringify(body) : undefined,
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || res.statusText);
    return data;
}

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => document.querySelectorAll(sel);
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const fmt = (v) => (v === null || v === undefined) ? '' : (typeof v === 'number' ? v.toLocaleString(undefined, { maximumFractionDigits: 2 }) : v);
const compact = (tree) => (tree || '').replace(/ {2}\(cost=[^)]*\)/g, '');  // hide optimizer estimates, keep actual times
const mdCode = (s) => esc(s).replace(/`([^`]+)`/g, '<code>$1</code>');

function table(rows, cols) {
    if (!rows || !rows.length) return '<p class="text-muted small">No rows.</p>';
    cols = cols || Object.keys(rows[0]);
    const head = cols.map((c) => `<th>${esc(c)}</th>`).join('');
    const body = rows.map((r) => '<tr>' + cols.map((c) => {
        const v = r[c];
        const raw = /(^|_)(id|year|num)$|^year|month_num/.test(c);  // ids and years: no thousands separator
        return `<td class="${typeof v === 'number' ? 'num' : ''}">${esc(raw ? (v ?? '') : fmt(v))}</td>`;
    }).join('') + '</tr>').join('');
    return `<table class="table table-sm table-striped table-bordered data-table"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
}

function stats(items) {
    return items.map(([label, value, cls]) =>
        `<div class="col-6 col-md"><div class="stat ${cls || ''}"><div class="value">${esc(value)}</div><div class="label">${esc(label)}</div></div></div>`).join('');
}

function buttons(container, items, onClick) {
    $(container).innerHTML = items.map(([id, label]) =>
        `<button type="button" class="btn btn-outline-secondary btn-sm me-1 mb-1" data-id="${id}">${esc(label)}</button>`).join('');
    $$(container + ' button').forEach((b) => b.onclick = () => {
        $$(container + ' button').forEach((x) => x.classList.toggle('active', x === b));
        onClick(b.dataset.id);
    });
}

async function busy(btn, fn) {
    const old = btn.textContent;
    btn.disabled = true;
    btn.textContent = 'Running...';
    try { await fn(); } catch (e) { alert(e.message); } finally { btn.disabled = false; btn.textContent = old; }
}

// ---------------------------------------------------------------- tabs
$$('#nav .nav-link').forEach((a) => a.onclick = (e) => {
    e.preventDefault();
    $$('#nav .nav-link, .tab').forEach((x) => x.classList.remove('active'));
    a.classList.add('active');
    $('#' + a.dataset.tab).classList.add('active');
    if (a.dataset.tab === 'indexes' || a.dataset.tab === 'plans') loadExperiments();
    if (a.dataset.tab === 'edit') loadDemoRows();
});

// ---------------------------------------------------------------- overview: stats + poster search
async function loadOverview() {
    const o = await api('/overview');
    const t = Object.fromEntries(o.tables.map((r) => [r.table, r.rows]));
    $('#status').textContent = `Connected to MySQL ${o.mysql_version}, database "${o.database}", data source: ${o.pipeline.source || 'unknown'}`;
    $('#stats').innerHTML = stats([
        ['Movies', fmt(t.movie)], ['People', fmt(t.person)], ['Cast and crew credits', fmt(t.cast_credit + t.crew_credit)],
        ['Rows in 8 tables', fmt(o.total_rows)], ['Size (MB)', o.total_mb],
    ]);
    renderPipeline(o);
    $('#sizes').innerHTML = table(o.tables, ['table', 'rows', 'data_mb', 'index_mb', 'total_mb']) +
        `<p class="text-muted small">Total ${fmt(o.total_rows)} rows, ${o.total_mb} MB on disk (InnoDB data and indexes).</p>`;
}

async function searchMovies(term) {
    const r = await api('/movies/browse?q=' + encodeURIComponent(term || ''));
    $('#num-results').textContent = r.results.length;
    $('#num-total').textContent = fmt(r.total);
    $('#search-ms').textContent = `(${r.ms} ms)`;
    $('#movie-container').innerHTML = r.results.map((m) => `
        <div class="text-center my-3 col-6 col-sm-4 col-md-3 col-lg-2">
            <img alt="${esc(m.title)} Poster" src="${m.poster_path ? POSTER_BASE + esc(m.poster_path) : PLACEHOLDER}"
                 onerror="this.onerror=null;this.src='${PLACEHOLDER}'">
            <h5>${esc(m.title)}</h5>
            <div>${esc(m.release_date || '')}</div>
            <div class="small text-muted">IMDb ${m.imdb_rating ?? 'n/a'} &middot; TMDB ${m.tmdb_vote_avg ?? 'n/a'}</div>
        </div>`).join('');
}
$('#search-form').onsubmit = (e) => { e.preventDefault(); searchMovies($('#search-term').value.trim()); };

// ---------------------------------------------------------------- A. pipeline
const RULES = {
    raw_movie_files: ['', 'Raw TMDB movie files read'],
    R1_dropped_not_released_or_untitled: ['R1', 'Dropped: not released or no title'],
    R2_budget_zero_to_null: ['R2', 'Budget 0 (TMDB "unknown") set to NULL'],
    R2_budget_below_1000_to_null: ['R2', 'Budget under $1,000 (unit error) set to NULL'],
    R2_revenue_zero_to_null: ['R2', 'Revenue 0 (TMDB "unknown") set to NULL'],
    R2_revenue_below_1000_to_null: ['R2', 'Revenue under $1,000 (unit error) set to NULL'],
    R3_runtime_to_null: ['R3', 'Runtime 0 set to NULL'], R3_release_date_to_null: ['R3', 'Empty release date set to NULL'],
    R4_invalid_imdb_id_to_null: ['R4', 'Malformed imdb_id set to NULL'],
    R4_duplicate_imdb_id_to_null: ['R4', 'Duplicate imdb_id set to NULL on the less-voted movie'],
    R5_vote_avg_to_null: ['R5', 'TMDB vote average with 0 votes set to NULL'],
    R6_imdb_rating_matched: ['R6', 'IMDb rating matched on imdb_id'],
    R6_imdb_rating_unmatched: ['R6', 'No IMDb rating found (stays NULL)'],
    R9_duplicate_cast_removed: ['R9', 'Duplicate cast rows removed'],
    R9_duplicate_crew_removed: ['R9', 'Duplicate crew rows removed'],
    R10_known_for_derived: ['R10', 'known_for_department derived from credits'],
};

function renderPipeline(o) {
    $('#stages').innerHTML = stats(Object.entries(o.pipeline.stage_seconds || {}).map(([k, v]) => [k, v + ' s']));
    const rules = Object.entries(o.transform.rules || {})
        .map(([k, v]) => ({ rule: (RULES[k] || ['?'])[0], description: (RULES[k] || [, k])[1], rows: v }))
        .sort((a, b) => (parseInt(a.rule.slice(1)) || 0) - (parseInt(b.rule.slice(1)) || 0));
    $('#cleaning').innerHTML = table(rules);
    const load = Object.entries(o.load.tables || {}).map(([tbl, v]) => ({ table: tbl, rows: v.rows, seconds: v.seconds }));
    $('#loading').innerHTML = `<div class="small text-muted mb-1">Loaded with ${esc(o.load.method || '')} in ${esc(o.load.seconds)} s</div>` + table(load);
}

async function trace(q) {
    const hits = await api('/movies/search?q=' + encodeURIComponent(q));
    if (!hits.length) { $('#trace-pick').innerHTML = '<p class="text-muted small">No match.</p>'; return; }
    $('#trace-pick').innerHTML = '<div class="list-group picklist">' + hits.slice(0, 5).map((h, i) =>
        `<a class="list-group-item list-group-item-action ${i === 0 ? 'active' : ''}" data-id="${h.movie_id}">${esc(h.title)} (${esc(h.year)})</a>`).join('') + '</div>';
    $$('#trace-pick a').forEach((a) => a.onclick = () => {
        $$('#trace-pick a').forEach((x) => x.classList.toggle('active', x === a));
        showTrace(a.dataset.id);
    });
    showTrace(hits[0].movie_id);
}

async function showTrace(id) {
    const t = await api('/movie/' + id);
    $('#trace-raw').textContent = t.raw ? JSON.stringify(t.raw, null, 2) : '(Added from this page, so there is no raw file.)';
    const m = t.movie || {};
    const fields = ['movie_id', 'imdb_id', 'title', 'release_date', 'budget', 'revenue', 'roi', 'tmdb_vote_avg', 'imdb_rating', 'imdb_num_votes'];
    $('#trace-rows').innerHTML = `<div class="small fw-semibold">movie</div>${table(fields.map((f) => ({ column: f, value: m[f] })))}
        <div class="small fw-semibold">movie_genre and genre</div><p class="small">${t.genres.map(esc).join(', ') || 'none'}</p>
        <div class="small fw-semibold">movie_company and production_company</div><p class="small">${t.companies.map(esc).join(', ') || 'none'}</p>
        <div class="small fw-semibold">cast_credit and person (${t.cast_rows} rows, first 8)</div>${table(t.cast)}
        <div class="small fw-semibold">crew_credit and person (${t.crew_rows} rows, directing and writing shown)</div>${table(t.crew)}`;
}
$('#trace-form').onsubmit = (e) => { e.preventDefault(); trace($('#trace-q').value); };

// ---------------------------------------------------------------- B. schema
async function loadSchema() {
    const s = await api('/schema');
    const order = ['movie', 'person', 'genre', 'production_company', 'cast_credit', 'crew_credit', 'movie_genre', 'movie_company'];
    const entities = ['movie', 'person', 'genre', 'production_company'];
    $('#schema').innerHTML = order.filter((t) => s.tables[t]).map((t) => `
        <div class="col-md-6 col-lg-3"><div class="card schema-table h-100 ${entities.includes(t) ? '' : 'junction'}">
        <div class="card-header">${t}</div><ul class="list-group list-group-flush">
        ${s.tables[t].map((c) => `<li class="list-group-item"><span>
            ${c.pk ? '<span class="badge text-bg-dark">PK</span> ' : ''}${c.fk ? '<span class="badge text-bg-primary">FK</span> ' : ''}${c.generated ? '<span class="badge text-bg-secondary">GEN</span> ' : ''}${esc(c.column)}
            ${c.fk ? `<div class="ref">references ${esc(c.fk)}</div>` : ''}</span><span class="type">${esc(c.type)}</span></li>`).join('')}
        </ul></div></div>`).join('');
}

// ---------------------------------------------------------------- C. queries
let queries = [], current = null, chart = null, genreList = [];
async function loadQueries() {
    queries = await api('/queries');
    genreList = await api('/genres');
    buttons('#qlist', queries.map((q) => [q.id, `${q.id}. ${q.title}`]), selectQuery);
    $('#qlist button').click();
}

function paramInput(p) {
    const id = 'p-' + p.name;
    const label = `<label class="form-label small mb-1" for="${id}">${esc(p.label)}</label>`;
    if (p.kind === 'genre' || p.kind === 'genre_all') {
        const opts = (p.kind === 'genre_all' ? ['All'] : []).concat(genreList);
        return `<div class="col-auto">${label}<select class="form-select" id="${id}">${opts.map((g) => `<option ${g === p.default ? 'selected' : ''}>${esc(g)}</option>`).join('')}</select></div>`;
    }
    if (p.name === 'genres') {
        const sel = p.default.split(',');
        return `<div class="col-auto"><label class="form-label small mb-1" for="${id}">Genres (none selected = all)</label>
            <select class="form-select" id="${id}" multiple size="4">${genreList.map((g) => `<option ${sel.includes(g) ? 'selected' : ''}>${esc(g)}</option>`).join('')}</select></div>`;
    }
    const type = p.kind === 'int' ? 'number' : p.kind === 'date' ? 'date' : 'text';
    return `<div class="col-auto">${label}<input class="form-control" id="${id}" type="${type}" value="${esc(p.default)}"></div>`;
}

function selectQuery(id) {
    current = queries.find((q) => q.id === id);
    $('#q-title').textContent = `${current.id}. ${current.title}`;
    $('#q-question').textContent = current.question;
    $('#q-meta').innerHTML = `Intended users: ${esc(current.users)}<br>SQL concepts: ${esc(current.concepts)}`;
    $('#q-form').innerHTML = current.params.map(paramInput).join('') + '<div class="col-auto"><button type="submit" class="btn btn-primary">Run query</button></div>';
    $('#q-sql').textContent = current.sql;
    runQuery();
}

$('#q-form').onsubmit = (e) => { e.preventDefault(); runQuery(); };
$('#q-explain').onchange = () => runQuery();

async function runQuery() {
    const body = { explain: $('#q-explain').checked };
    current.params.forEach((p) => {
        const el = $('#p-' + p.name);
        body[p.name] = el.multiple ? [...el.selectedOptions].map((o) => o.value).join(',') : el.value;
    });
    $('#q-time').textContent = 'Running...';
    try {
        const r = await api('/query/' + current.id, 'POST', body);
        $('#q-time').textContent = `${r.rows.length} rows in ${r.ms} ms`;
        $('#q-result').innerHTML = table(r.rows, r.columns);
        $('#q-plan').classList.toggle('d-none', !r.plan);
        $('#q-plan').textContent = compact(r.plan);
        drawChart(r.rows);
    } catch (e) { $('#q-time').textContent = 'Error: ' + e.message; }
}

function drawChart(rows) {
    if (chart) { chart.destroy(); chart = null; }
    const spec = current.chart;
    const show = spec && rows.length && typeof Chart !== 'undefined';
    $('#chart-wrap').classList.toggle('d-none', !show);
    if (!show) return;
    const [kind, x, y, series] = spec;
    let data;
    if (kind === 'line') {
        const xs = [...new Set(rows.map((r) => r[x]))];
        const groups = [...new Set(rows.map((r) => r[series]))];
        data = { labels: xs, datasets: groups.map((g) => ({
            label: g, data: xs.map((xv) => (rows.find((r) => r[x] === xv && r[series] === g) || {})[y] ?? null), spanGaps: true })) };
    } else {
        data = { labels: rows.map((r) => r[x]), datasets: [{ label: y, data: rows.map((r) => r[y]), backgroundColor: '#0d6efd' }] };
    }
    chart = new Chart($('#q-chart'), {
        type: kind === 'line' ? 'line' : 'bar', data,
        options: { indexAxis: ['Q1', 'Q2', 'Q6'].includes(current.id) ? 'y' : 'x', plugins: { legend: { display: kind === 'line' } },
                   maintainAspectRatio: false, responsive: true },
    });
}

// ---------------------------------------------------------------- D. indexes and E. query plans
let experiments = [];
async function loadExperiments() {
    experiments = await api('/experiments');
    const idx = experiments.filter((e) => e.kind === 'index');
    $('#idx-state').innerHTML = table(idx.map((e) => ({ experiment: e.id, index: e.index_name,
        columns: e.create.split(' ON ')[1], present: e.present ? 'Yes' : 'No' })));
    if (!$('#xlist').innerHTML) {
        buttons('#xlist', idx.map((e) => [e.id, `${e.id}. ${e.title.split(/[:(]/)[0].trim()}`]), (id) => showExperiment(id, '#xresult'));
        buttons('#plist', experiments.filter((e) => e.kind === 'variants').map((e) => [e.id, `${e.id}. ${e.title.split(':')[0]}`]),
            (id) => showExperiment(id, '#presult'));
    }
}
$('#idx-reset').onclick = (e) => busy(e.target, async () => { await api('/indexes/reset', 'POST'); await loadExperiments(); });
$('#idx-apply').onclick = (e) => busy(e.target, async () => { await api('/indexes/apply', 'POST'); await loadExperiments(); });

function showExperiment(id, outSel) {
    const e = experiments.find((x) => x.id === id);
    $(outSel).innerHTML = `<div class="card"><div class="card-body">
        <h5 class="card-title">${esc(e.title)}</h5>
        <p class="small text-muted mb-2">Concepts: ${esc(e.concepts)}. Workload query: ${esc(e.query_ref)}.
        ${e.create ? `<br>Change: <code>${esc(e.create)}</code>` : ''}</p>
        <button class="btn btn-primary btn-sm run-btn">${e.kind === 'index' ? 'Run: drop index, measure, create index, measure' : 'Run'}</button>
        <div class="run-out mt-3"></div></div></div>`;
    const out = $(outSel + ' .run-out');
    $(outSel + ' .run-btn').onclick = (ev) => busy(ev.target, async () => {
        const r = await api(`/experiments/${id}/run`, 'POST');
        out.innerHTML = (r.kind === 'index' ? renderIndexResult(r) : renderVariants(r)) +
            `<div class="observe"><b>What to observe.</b> ${mdCode(e.expect)}</div>`;
        if (r.kind === 'index') loadExperiments();
    });
}

const explainCols = ['table', 'type', 'key', 'rows', 'filtered', 'Extra'];
const estRows = (ex) => ex.reduce((s, r) => s + (Number(r.rows) || 0), 0);

function renderIndexResult(r) {
    const b = r.before, a = r.after;
    return `<div class="row g-3">${stats([
        ['Before (median ms)', b.median_ms], ['After (median ms)', a.median_ms, 'good'], ['Speed-up', r.speedup + 'x', 'good'],
        ['Rows examined, EXPLAIN estimate', `${fmt(estRows(b.explain))} to ${fmt(estRows(a.explain))}`]])}</div>
        <div class="row mt-3">
          <div class="col-lg-6"><h6>Before: baseline design</h6><pre class="code">${esc(b.sql)}</pre>${table(b.explain, explainCols)}</div>
          <div class="col-lg-6"><h6>After: with the index</h6><pre class="code">${esc(a.sql)}</pre>${table(a.explain, explainCols)}</div>
        </div>
        <h6 class="mt-2">EXPLAIN ANALYZE before (${b.median_ms} ms)</h6><pre class="code">${esc(compact(b.tree))}</pre>
        <h6>EXPLAIN ANALYZE after (${a.median_ms} ms)</h6><pre class="code">${esc(compact(a.tree))}</pre>`;
}

function renderVariants(r) {
    return `<div class="row g-3">${stats(r.variants.map((v) => [v.label, v.median_ms + ' ms']))}</div>` +
        r.variants.map((v) => `<h6 class="mt-3">${esc(v.label)}</h6><pre class="code">${esc(v.sql)}</pre>
        <pre class="code">${esc(compact(v.tree))}</pre>`).join('');
}

// ---------------------------------------------------------------- Add / Edit
function loadGenresForm() {
    $('#f-genres').innerHTML = genreList.map((g, i) => `<div class="form-check">
        <input class="form-check-input" type="checkbox" id="g${i}" value="${esc(g)}" ${['Drama', 'Thriller'].includes(g) ? 'checked' : ''}>
        <label class="form-check-label" for="g${i}">${esc(g)}</label></div>`).join('');
}

$('#movie-form').onsubmit = async (e) => {
    e.preventDefault();
    const title = $('#f-title').value.trim();
    if (!title) { $('#f-alert').textContent = 'Title cannot be empty.'; return; }
    $('#f-alert').textContent = '';
    try {
        const r = await api('/movies', 'POST', {
            title, release_date: $('#f-date').value, runtime: $('#f-runtime').value, budget: $('#f-budget').value,
            revenue: $('#f-revenue').value, director: $('#f-director').value,
            genres: [...$$('#f-genres input:checked')].map((x) => x.value),
        });
        $('#dml-out').innerHTML = `<p class="text-body">Committed one transaction (movie_id ${r.movie_id}).</p>
            <pre class="code">${esc(r.statements.join(';\n') + ';')}</pre>${table([r.row])}
            <p>The INSERT did not set <code>roi</code>; MySQL computed it as a stored generated column.</p>`;
        loadDemoRows();
    } catch (err) { $('#f-alert').textContent = err.message; }
};

let picked = null;
$('#u-find').onsubmit = async (e) => {
    e.preventDefault();
    const hits = await api('/movies/search?q=' + encodeURIComponent($('#u-q').value));
    $('#u-pick').innerHTML = '<div class="list-group picklist mb-3">' + hits.slice(0, 5).map((h) =>
        `<a class="list-group-item list-group-item-action" data-id="${h.movie_id}">${esc(h.title)} (${esc(h.year)}): budget ${fmt(h.budget) || 'n/a'}, revenue ${fmt(h.revenue) || 'n/a'}</a>`).join('') + '</div>';
    $$('#u-pick a').forEach((a) => a.onclick = () => {
        $$('#u-pick a').forEach((x) => x.classList.toggle('active', x === a));
        picked = hits.find((h) => String(h.movie_id) === a.dataset.id);
        $('#u-budget').value = picked.budget ?? '';
        $('#u-revenue').value = picked.revenue ?? '';
        $('#u-form').classList.remove('d-none');
    });
};
$('#u-save').onclick = async () => {
    if (!picked) return;
    const r = await api('/movies/' + picked.movie_id, 'PUT', { budget: $('#u-budget').value, revenue: $('#u-revenue').value });
    $('#dml-out').innerHTML = `<pre class="code">${esc(r.statement)};</pre>
        <div class="small fw-semibold">Before</div>${table([r.before])}<div class="small fw-semibold">After</div>${table([r.after])}
        <p><code>roi</code> was recomputed by MySQL automatically.</p>`;
};

async function loadDemoRows() {
    $('#demo-rows').innerHTML = table(await api('/movies/demo'));
}
$('#delete').onclick = async () => {
    const r = await api('/movies/demo', 'DELETE');
    $('#dml-out').innerHTML = `<p>Deleted ${r.deleted} movie(s) and, by cascade, their genre and credit rows.</p>`;
    loadDemoRows();
};

// ---------------------------------------------------------------- start
(async () => {
    try {
        await loadOverview();
        await Promise.all([loadSchema(), loadQueries(), searchMovies('')]);
        loadGenresForm();
        trace('Inception');
    } catch (e) {
        $('#status').textContent = 'Cannot reach the API at ' + API + '. Start it with: python api.py';
        $('#status').classList.replace('text-muted', 'text-danger');
    }
})();
