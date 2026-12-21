/* Argus : présentation du tableau de bord. Lit window.ARGUS_DATA (dashboard.py) et ne décide d'aucun résultat. */
(() => {
  const body = document.body;
  const root = body.dataset.root;
  const main = document.getElementById('contenu');
  const SEVERITY = { blocker: 'bloquant', critical: 'critique', major: 'majeur', minor: 'mineur', info: 'information' };
  const RANK = Object.keys(SEVERITY);
  const ORDER = ['failed', 'blocked', 'running', 'passed', 'planned', 'not_run'];
  const TONE = { passed: 'ok', failed: 'ko', blocked: 'bl', running: 'run', planned: 'pre', not_run: 'jam', pass: 'ok', fail: 'ko',
    skip: 'jam' };
  const MARK = { ok: '✓', ko: '✕', bl: '‖', run: '●', pre: '○', jam: '◌' };
  const WORD = { passed: ['réussi', 'réussis'], failed: ['échoué', 'échoués'], blocked: ['bloqué', 'bloqués'],
    running: ['en cours', 'en cours'],
    planned: ['prévu', 'prévus'], not_run: ['non exécuté', 'non exécutés'] };
  const FILL = { ok: ['#cfe3b2', '#b2d491', '#7fc278'], ko: ['#f3b89c', '#e8946f', '#d0683a'], bl: ['#fcdcbd', '#ecc6a2', '#d8ab83'],
    run: ['#e7ddf5', '#d6cbe8', '#bfb0d9'], pre: ['#fffaf2', '#f1e8dc', '#ddd1c1'] };
  const GHOST = { unplanned: 'aucun cas prévu', unexplored: 'jamais exploré', unknown: 'inconnu de l’inventaire' };
  const INK = '#1d1b18';
  let data = window.ARGUS_DATA;

  /** Crée un élément ; le texte passe toujours par des nœuds de texte, jamais par du HTML. */
  function put(node, attrs, children) {
    for (const [key, value] of Object.entries(attrs || {})) {
      if (value === false || value == null) continue;
      if (key === 'css') Object.assign(node.style, value);
      else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value === true ? '' : value);
    }
    for (const child of children.flat(Infinity)) {
      if (child != null && child !== false) node.append(child.nodeType ? child : document.createTextNode(String(child)));
    }
    return node;
  }
  const h = (tag, attrs, ...children) => put(document.createElement(tag), attrs, children);
  const s = (tag, attrs, ...children) => put(document.createElementNS('http://www.w3.org/2000/svg', tag), attrs, children);
  /** Remplace le contenu d'une zone, sans ce qui n'a rien à montrer. */
  const fill = (region, ...nodes) => region.replaceChildren(...nodes.flat(Infinity).filter((node) => node != null && node !== false));
  const plural = (count, one, many) => `${count} ${count > 1 ? many : one}`;
  const count = (number, status) => plural(number, ...WORD[status]);
  const pill = (status, text) => h('span', { class: `pill p-${TONE[status]}` }, `${MARK[TONE[status]]} ${text ?? WORD[status][0]}`);
  const hour = (iso) => (iso ? new Date(iso).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' }).replace(':', ' h ') : '');
  const day = (iso) => (iso ? `${new Date(iso).toLocaleDateString('fr-FR')} à ${hour(iso)}` : '');
  const clock = (seconds) => (Number.isFinite(seconds)
      ? `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(Math.floor(seconds % 60)).padStart(2, '0')}` : '--:--');
  function span(ms) {
    if (ms < 1000) return `${ms} ms`;
    if (ms < 60000) return `${String(Math.round(ms / (ms < 10000 ? 100 : 1000)) / (ms < 10000 ? 10 : 1)).replace('.', ',')} s`;
    return `${Math.floor(ms / 60000)} min ${String(Math.round((ms % 60000) / 1000)).padStart(2, '0')}`;
  }
  /** Valeur connue, inconnue ou sans objet : trois affichages distincts. */
  const stated = (measure, format) => (measure.state === 'known' ? format(measure.value) : measure.state === 'na' ? 'sans objet'
      : 'inconnue');
  const percent = (value) => `${Math.round(value * 100)} %`;
  const query = () => new URLSearchParams(location.hash.slice(1));
  const face = (points, color, more) => s('path', { d: `M${points.map((point) => point.join(' ')).join('L')}Z`, fill: color, stroke: INK,
    'stroke-width': 1.5, 'stroke-linejoin': 'round', ...more });
  const cube = (tone) => s('svg', { class: 'cube-s', viewBox: '0 0 36 36', 'aria-hidden': 'true' },
    face([[18, 4], [31, 11.5], [31, 24.5], [18, 32], [5, 24.5], [5, 11.5]], FILL[tone][1]),
      face([[18, 19], [31, 11.5], [31, 24.5], [18, 32]], FILL[tone][2]),
    face([[5, 11.5], [18, 4], [31, 11.5], [18, 19]], FILL[tone][0]));

  /** Bouton de copie : le libellé dit ce qui est copié ; si le presse-papiers est refusé, le texte s'affiche. */
  function copier(label, text, more = '') {
    const node = h('button', { type: 'button', class: `button ${more}`, 'aria-live': 'polite', onclick: async () => {
      try { await navigator.clipboard.writeText(text); node.textContent = 'Copié'; setTimeout(() => { node.textContent = label; },
          1800); } catch {
        node.replaceWith(h('div', { class: 'cmd', tabindex: 0 }, text));
      }
    } }, label);
    return node;
  }
  const command = (text, label) => h('div', { class: 'cmd' }, h('span', {}, text), copier(label, text, 'button-quiet'));

  function header() {
    const view = body.dataset.view;
    const item = view === 'cas' && data.cases.find((candidate) => candidate.id === body.dataset.case);
    const quiet = ['empty', 'exploring'].includes(data.stage);
    const links = [['index.html', data.campaign.title, view === 'index' || view === 'cas'], ['plan.html', 'Plan', view === 'plan'],
      ['inventaire.html', 'Découverte', view === 'inventaire'], ['index.html#vue=cas', 'Cas', false]];
    const retry = item ? item.command && copier('Copier la commande de relance du cas', item.command)
      : data.stage === 'campaign' && data.commands.retry && copier('Copier la commande de relance des échecs', data.commands.retry);
    fill(document.getElementById('entete'), h('a', { class: 'logo', href: `${root}/index.html` },
        s('svg', { width: 30, height: 30, viewBox: '0 0 30 30', 'aria-hidden': 'true' },
      face([[15, 3], [27, 10], [27, 22], [15, 29], [3, 22], [3, 10]], '#cfe3b2'), face([[15, 17], [27, 10], [27, 22], [15, 29]], '#7fc278'),
      s('path', { d: 'M3 10l12 7 12-7M15 17v12', fill: 'none', stroke: INK, 'stroke-width': 1.5 }),
      s('ellipse', { cx: 15, cy: 10, rx: 4.6, ry: 2.4, fill: '#fffaf2', stroke: INK, 'stroke-width': 1.3 }),
        s('circle', { cx: 15, cy: 10, r: 1.3, fill: INK })), 'Argus'),
    quiet ? null : h('nav', { class: 'navl', 'aria-label': 'Vues de la campagne' }, links.map(([href, label, on]) =>
      h('a', { href: `${root}/${href}`, class: on ? 'on' : null, 'aria-current': on ? (view === 'cas' ? 'true' : 'page') : null }, label))),
    h('span', { class: 'sp' }), quiet ? null : retry);
    const others = data.campaigns.filter((other) => !other.current);
    const local = location.protocol === 'file:';
    fill(document.getElementById('pied'),
      `Tableau de bord local · ${data.campaign.title} · build ${data.campaign.build} · ${data.campaign.env} · `,
      data.campaign.phase === 'closed' ? 'campagne close' : local ? `instantané de ${hour(data.generated_at)}, sans actualisation`
        : 'actualisation automatique',
      others.length ? [' · autres campagnes du dossier : ', others.map((other, i) => [i ? ', ' : '',
        local && other.href ? h('a', { href: `${root}/${other.href}` }, `Ouvrir ${other.title}`) : other.title,
          ` (${other.verdict.label.toLowerCase()})`])] : null);
  }

  /** Ville isométrique : une tour par fonction et par rôle, un étage par cas. Chaque tour porte son équivalent en texte. */
  function city(planOnly) {
    const { roles, rows } = data.matrix;
    const R = rows.length, C = roles.length, a = 54, b = 27, edge = 14, wide = 7.6;
    const tallest = Math.max(1, ...rows.flatMap((row) => row.cells.map((cell) => cell.cases)));
    const H = Math.min(8, 150 / tallest);
    const P = (r, c) => [(c - r) * a, (c + r) * b];
    const box = (r, c, z, height, tone) => {
      const [x, y] = P(r + 0.5, c + 0.5), aa = a * 0.7, bb = b * 0.7, dash = tone ? {} : { 'stroke-dasharray': '4 3' }, color = tone
        ? FILL[tone] : ['none', 'none', 'none'];
      const T = [x, y - bb - z - height], Rt = [x + aa, y - z - height], B = [x, y + bb - z - height], L = [x - aa, y - z - height];
      return [face([L, B, [B[0], B[1] + height], [L[0], L[1] + height]], color[1], dash),
        face([B, Rt, [Rt[0], Rt[1] + height], [B[0], B[1] + height]], color[2], dash),
        face([T, Rt, B, L], color[0], dash)];
    };
    const [t, rt, bt, lt] = [P(0, 0), P(0, C), P(R, C), P(R, 0)];
    const parts = [face([lt, bt, [bt[0], bt[1] + edge], [lt[0], lt[1] + edge]], '#f6eee3'),
      face([bt, rt, [rt[0], rt[1] + edge], [bt[0], bt[1] + edge]], '#ddd3c3'), face([t, rt, bt, lt], '#fffaf2')];
    const line = (from, to) => s('path', { d: `M${from.join(' ')}L${to.join(' ')}`, stroke: '#e6ddd0', 'stroke-width': 1 });
    for (let r = 1; r < R; r += 1) parts.push(line(P(r, 0), P(r, C)));
    for (let c = 1; c < C; c += 1) parts.push(line(P(0, c), P(R, c)));
    rows.forEach((row, r) => { const p = P(r + 0.5, C); parts.push(s('text', { class: 'lab', x: p[0] + 18, y: p[1] + 26 },
            row.feature)); });
    roles.forEach((role, c) => { const p = P(R, c + 0.5); parts.push(s('text',
            { class: 'lab', x: p[0] - 16, y: p[1] + 30, 'text-anchor': 'end' }, role)); });
    let top = 0;
    const cells = rows.flatMap((row, r) => row.cells.map((cell, c) => ({ row, cell, r, c }))).sort((x, y) => (x.r + x.c) - (y.r + y.c) ||
        x.c - y.c);
    for (const { row, cell, r, c } of cells) {
      if (cell.state === 'na') continue;
      const [x, y] = P(r + 0.5, c + 0.5);
      if (cell.state !== 'planned') {
        parts.push(s('g', { class: 'gh', role: 'img', 'aria-label': `${row.feature}, ${cell.role} : ${GHOST[cell.state]}` },
            box(r, c, 0, 26, null)));
        continue;
      }
      const stack = planOnly ? [[cell.cases, 'pre']] : [[cell.passed, 'ok'], [cell.blocked, 'bl'], [cell.failed, 'ko'],
        [cell.planned + cell.not_run, 'pre']];
      const tower = [];
      let z = 0;
      for (const [floors, tone] of stack) {
        if (floors) { tower.push(box(r, c, z, floors * H, tone)); z += floors * H; }
      }
      if (!planOnly && cell.running) tower.push(s('g', { class: 'flt' }, box(r, c, z + 16, Math.max(12, cell.running * H), 'run')));
      if (!planOnly && cell.failed) {
        const pole = y - z - b * 0.7;
        tower.push(s('path', { d: `M${x} ${pole + 4}V${pole - 34}`, stroke: INK, 'stroke-width': 2, 'stroke-linecap': 'round' }),
          s('path', { class: 'flag', d: `M${x} ${pole - 34}l17 9v12l-17 -9z`, fill: '#d0683a', stroke: INK, 'stroke-width': 1.5,
              'stroke-linejoin': 'round' }));
      }
      top = Math.min(top, y - b * 0.7 - z - 48);
      const told = planOnly ? plural(cell.cases, 'cas prévu', 'cas prévus')
        : ORDER.filter((status) => cell[status]).map((status) => count(cell[status], status)).join(', ');
      parts.push(s('a', { href: `${root}/index.html#${new URLSearchParams({ fonction: row.feature, role: cell.role, vue: 'cas' })}`,
            'aria-label': `${row.feature}, ${cell.role} : ${told}` }, tower));
    }
    const left = Math.min(lt[0], ...roles.map((role, c) => P(R, c + 0.5)[0] - 16 - role.length * wide)) - 8;
    const right = Math.max(rt[0], ...rows.map((row, r) => P(r + 0.5, C)[0] + 18 + row.feature.length * wide)) + 8;
    const bottom = bt[1] + edge + 42, width = Math.max(right - left, 760), height = Math.max(bottom - top, 460);
    const cellText = (cell) => (cell.state === 'planned' ? ORDER.filter((status) => cell[status]).map((status) => count(cell[status],
          status)).join(', ')
      : cell.state === 'na' ? 'sans objet' : GHOST[cell.state]);
    return h('div', { class: 'city' },
      s('svg', { viewBox: `${left - (width - right + left) / 2} ${bottom - height} ${width} ${height}`, role: 'group',
          'aria-label': 'Couverture : une tour par fonction et par rôle, un étage par cas' }, parts),
      h('div', { class: 'legende' }, (planOnly ? [['t-pre', 'un étage par cas prévu'], ['t-jam', 'écran vu, sans cas']]
        : [['t-ok', 'un étage par cas réussi'], ['t-ko', 'échoué, avec un drapeau'], ['t-bl', 'bloqué'], ['t-run', 'en cours'],
          ['t-pre', 'prévu ou non exécuté'], ['t-jam', 'jamais exploré']])
        .map(([tone, text]) => h('span', {}, h('i', { class: tone }), text))),
      h('details', {}, h('summary', {}, 'Lire la couverture en tableau'),
        h('table', {}, h('thead', {}, h('tr', {}, h('th', { scope: 'col' }, 'Fonction'),
              roles.map((role) => h('th', { scope: 'col' }, role)))),
        h('tbody', {}, rows.map((row) => h('tr', {}, h('th', { scope: 'row' }, `${row.feature} (${row.cases})`),
              row.cells.map((cell) => h('td', {}, cellText(cell)))))))));
  }

  const FILTERS = [['gravite', 'gravité', (c) => c.severity, () => SEVERITY], ['role', 'rôle', (c) => c.role],
    ['cible', 'cible', (c) => c.target, () => Object.fromEntries(data.campaign.targets.map((target) => [target.id, target.label]))],
      ['fonction', 'fonction', (c) => c.feature]];
  function setFilter(changes) {
    const params = query();
    for (const [key, value] of Object.entries(changes)) { if (value) params.set(key, value); else params.delete(key); }
    params.delete('vue');
    history.replaceState(null, '', `#${params}`);
    render();
  }
  function evidence(item) {
    if (item.status === 'running') return h('span', { class: 'preuve' }, 'après la tentative');
    if (item.evidence.video === 'na') return h('span', { class: 'preuve', title: 'Sans objet : rien n’a été exécuté' }, '-');
    const shots = item.evidence.shots ? `, ${plural(item.evidence.shots, 'capture', 'captures')}` : '';
    const lost = item.evidence.shots_missing ? `, ${plural(item.evidence.shots_missing, 'capture manquante', 'captures manquantes')}` : '';
    return item.evidence.video === 'present' && !lost ? h('span', { class: 'preuve' }, `vidéo${shots}`)
      : h('span', { class: 'preuve man' }, `${item.evidence.video === 'present' ? 'vidéo' : 'vidéo manquante'}${shots}${lost}`);
  }
  function list() {
    const params = query(), totals = data.totals;
    const text = (params.get('q') || '').toLowerCase();
    const shown = data.cases.filter((item) => (!params.get('statut') || item.status === params.get('statut')) &&
        (params.get('preuve') !== 'manquante' || item.media_missing.length)
      && (params.get('instable') !== '1' || item.flaky) &&
        (!text || `${item.ref} ${item.scenario} ${item.title} ${item.feature} ${item.role}`.toLowerCase().includes(text))
      && FILTERS.every(([key, , read]) => !params.get(key) || read(item) === params.get(key)))
      .sort((x, y) => ORDER.indexOf(x.status) - ORDER.indexOf(y.status) || RANK.indexOf(x.severity) - RANK.indexOf(y.severity));
    const chip = (id, label, on, changes, tone = '') => h('button', { type: 'button', id: `filtre-${id}`,
        class: `pill ${tone} ${on ? 'on' : ''}`, 'aria-pressed': String(on), onclick: () => setFilter(changes) }, label);
    const none = Object.fromEntries(['statut', 'preuve', 'instable', 'q', ...FILTERS.map(([key]) => key)].map((key) => [key, '']));
    const active = Object.keys(none).some((key) => params.get(key));
    const chips = [chip('tous', `tous ${data.cases.length}`, !active, none),
      ORDER.filter((status) => totals[status]).map((status) => chip(status, `${MARK[TONE[status]]} ${WORD[status][1]} ${totals[status]}`,
          params.get('statut') === status,
        { statut: params.get('statut') === status ? '' : status }, `p-${TONE[status]}`)),
      totals.media_missing ? chip('preuve', `preuve manquante ${totals.media_missing}`, params.get('preuve') === 'manquante',
        { preuve: params.get('preuve') ? '' : 'manquante' }) : null,
      totals.flaky ? chip('instable', `instables ${totals.flaky}`, params.get('instable') === '1',
        { instable: params.get('instable') ? '' : '1' }) : null,
      FILTERS.map(([key, label, read, names]) => h('select', { id: `filtre-${key}`, class: `pill ${params.get(key) ? 'on' : ''}`,
            'aria-label': `Filtrer par ${label}`, onchange: (event) => setFilter({ [key]: event.target.value }) },
        h('option', { value: '' }, `${label} ▾`), [...new Set(data.cases.map(read))].sort().map((value) => h('option',
            { value, selected: params.get(key) === value }, names?.()[value] ?? value)))),
      h('input', { id: 'filtre-q', class: 'pill', type: 'search', placeholder: 'rechercher', 'aria-label': 'Rechercher un cas',
          value: params.get('q') || '', oninput: (event) => setFilter({ q: event.target.value }) })];
    const rows = shown.map((item) => h('a', { class: 'row', href: `${root}/${item.href}` },
        h('span', {}, pill(item.status), item.flaky ? h('span', { class: 'preuve man' }, ' instable') : null),
      h('div', {}, h('div', { class: 'titre' }, `${item.ref} · ${item.title}`),
        h('div', { class: 'sous' }, `${item.feature} · ${item.role}`, h('span', { class: 'cible' }, ` · ${item.target_label}`), item.late
            ? ' · ajout tardif' : '')),
      h('span', { class: 'muted lieu' }, item.target_label), h('span', { class: 'grav' }, h('i', { class: `g-${item.severity}` }),
        SEVERITY[item.severity]),
      item.attempts.length
        ? h('span',
        { class: 'tent', role: 'img',
          'aria-label': `Tentatives : ${item.attempts.map((attempt) => attempt.label.toLowerCase()).join(', ')}` },
        item.attempts.map((attempt) => h('i', { class: `t-${TONE[attempt.status]}` }))) : h('span', { class: 'muted petit' }, 'aucune'),
          evidence(item)));
    return h('section', { class: 'wrap liste', id: 'cas' }, h('div', { class: 'sec-h' },
        h('h2', {}, active ? `${shown.length} cas sur ${data.cases.length}` : `Les ${data.cases.length} cas`),
      h('span', { class: 'muted' }, 'un cas = un scénario sur une cible')), h('div', { class: 'filtres' }, chips),
    shown.length ? h('div', { class: 'cas' }, rows) : h('p', { class: 'muted' }, 'Aucun cas ne correspond à ces filtres.'));
  }

  function campaignView() {
    const totals = data.totals, never = totals.planned + totals.not_run, late = data.cases.filter((item) => item.late).length;
    const worst = data.breakdowns.feature.filter((row) => row.failed).sort((x, y) => y.failed - x.failed)[0];
    const places = data.campaign.targets.map((target) => target.label);
    const zones = data.matrix.rows.flatMap((row) => row.cells.filter((cell) => GHOST[cell.state]).map((cell) => `${row.feature} ${cell.role}`));
    const lost = data.cases.filter((item) => item.media_missing.length).map((item) => item.ref);
    const first = [...data.cases.filter((item) => item.status === 'failed'), ...data.cases.filter((item) => item.status === 'blocked')]
      .sort((x, y) => ORDER.indexOf(x.status) - ORDER.indexOf(y.status) || RANK.indexOf(x.severity) - RANK.indexOf(y.severity)).slice(0, 3);
    const fact = (tone, text) => (text ? h('li', {}, h('span', { class: `sq ${tone}` }), text) : null);
    const share = worst && (worst.failed < totals.failed ? `${worst.failed} des ${totals.failed} échecs`
      : totals.failed > 1 ? `les ${totals.failed} échecs` : 'le seul échec');
    const more = zones.length > 4 ? ` et ${zones.length - 4} autres` : '';
    const success = data.rates.success_among_executed.state === 'known'
      ? `${percent(data.rates.success_among_executed.value)} de réussite sur ce qui a tourné` : 'rien n’a encore tourné';
    const rates = data.rates;
    fill(main, h('section', { class: 'wrap hero' }, h('div', {},
      h('p', { class: 'verdict' },
        h('span', { class: `pill p-${{ verified: 'ok', failed: 'ko', review: 'bl', running: 'run' }[data.verdict.code] ?? 'pre'}` },
          data.verdict.label)),
      h('h1', {}, h('span', {}, `${count(totals.passed, 'passed')}.`),
        h('span', { class: totals.failed ? 'ko' : null }, `${count(totals.failed, 'failed')}.`),
        never ? h('span', {}, `${plural(never, 'jamais lancé', 'jamais lancés')}.`) : totals.blocked
          ? h('span', {}, `${count(totals.blocked, 'blocked')}.`) : null),
      h('p', { class: 'lead' },
        `${data.campaign.scope}, sur ${places.length > 1 ? `${places.slice(0, -1).join(', ')} et ${places.at(-1)}` : places[0]}.`,
        worst ? ` ${worst.key} porte ${share}.` : ''),
      h('div', { class: 'acts' }, totals.failed ? h('a', { class: 'button button-hl', href: '#statut=failed&vue=cas' },
          `Voir ${totals.failed > 1 ? `les ${totals.failed} échecs` : 'l’échec'} →`) : null,
        h('a', { class: 'button', href: `${root}/plan.html` }, 'Voir le plan'),
          data.reports.map((report) => h('a', { class: 'button', href: report.href }, report.label))),
      h('ul', { class: 'facts' },
        fact('t-ko', data.halt
            ? `Dernier lancement arrêté à ${hour(data.halt.at)} : ${data.halt.url} ne répondait pas. Rien n’a été exécuté à ce lancement.`
            : ''),
        fact('t-ko',
          [...data.issues, data.campaign.plan_intact ? '' : 'Le plan initial a été modifié après son gel.'].filter(Boolean).join(' ')),
        fact('t-ok',
          `${stated(rates.plan_verified, percent)} du plan vérifié, ${success}`),
        fact('t-ko', zones.length
            ? `${plural(zones.length, 'zone sans cas', 'zones sans cas')} : ${zones.slice(0, 4).join(', ')}${more}` : ''),
        fact('t-run', totals.running || late
            ? `${totals.running} cas en cours, ${plural(late, 'cas découvert', 'cas découverts')} depuis le plan` : ''),
        fact('t-bl', totals.blocked && never ? `${count(totals.blocked, 'blocked')}` : ''),
        fact('t-bl', totals.flaky ? `${plural(totals.flaky, 'cas instable', 'cas instables')} : un échec précède le succès` : ''),
        fact('t-bl', lost.length
            ? `${plural(lost.length, 'preuve manquante', 'preuves manquantes')} : ${lost.slice(0, 3).join(', ')}${lost.length > 3 ? '…' : ''}` : ''))),
    city(false)),
    h('section', { class: 'sheet' }, h('div', { class: 'wrap trois' },
      h('div', {}, h('div', { class: 'sec-h' }, h('h2', {}, 'En ce moment'), h('span', { class: 'muted' }, `${data.running.length} cas`)),
        data.running.length ? h('div', { class: 'quiz' }, data.running.map((item) => h('div', { class: 'run' },
              h('b', {}, h('a', { href: `${root}/${item.href}` }, `${item.ref} · ${item.title}`)),
          h('span', { class: 'muted petit' },
            [item.target_label, item.attempt > 1 ? `tentative ${item.attempt}` : '', item.progress
              ? `étape ${item.progress.index} sur ${item.progress.total} : ${item.progress.title}` : ''].filter(Boolean).join(' · ')),
          h('div', { class: 'barre' },
            h('i', { css: { width: `${item.progress ? Math.round((100 * item.progress.index) / item.progress.total) : 4}%` } })))))
          : h('p', { class: 'muted petit' }, data.campaign.phase === 'closed' ? 'Campagne close : plus rien ne tourne.'
              : 'Aucun cas ne tourne en ce moment.')),
      h('div', {}, h('div', { class: 'sec-h' }, h('h2', {}, 'Découvert en route'),
          h('span', { class: 'muted' }, late ? `+${late} cas` : '')),
        data.late.length ? data.late.map((group) => h('div', { class: 'item' }, cube('run'),
            h('div', {}, h('div', { class: 't' }, group.reason),
          h('small', {},
            `Ajouté le ${day(group.at)}`,
            group.origin ? `, vu pendant ${data.cases.find((item) => item.id === group.origin)?.ref ?? group.origin}` : '',
            `. ${plural(group.scenarios.length, 'scénario ajouté', 'scénarios ajoutés')} sous ${group.features.join(', ')}.`))))
          : h('p', { class: 'muted petit' }, 'Aucun cas ajouté depuis le gel du plan.')),
      h('div', {}, h('div', { class: 'sec-h' }, h('h2', {}, 'À regarder d’abord')),
        first.length ? first.map((item) => h('div', { class: 'item' }, cube(TONE[item.status]),
            h('div', {}, h('div', { class: 't' }, h('a', { href: `${root}/${item.href}` }, `${item.ref} · ${item.title}`)),
          h('small', {},
            `${SEVERITY[item.severity]} · ${item.target_label}. ${(item.observed || item.reason || 'Observation non relevée.').slice(0, 160)}`))))
          : h('p', { class: 'muted petit' }, 'Aucun échec ni blocage à cette heure.')))), list());
    if (query().get('vue') === 'cas') document.getElementById('cas').scrollIntoView();
  }

  function scenarioBlock(item) {
    const targets = data.cases.filter((other) => other.scenario === item.scenario);
    const lines = (title, items) => (items.length ? [h('h3', {}, title), h('ul', {}, items.map((text) => h('li', {}, text)))] : null);
    return h('details', { class: 'bloc', 'data-key': item.scenario },
      h('summary', {}, `${item.ref} · ${item.title} `, h('span', { class: 'muted petit' },
          `${item.scenario} · ${SEVERITY[item.severity]} · rôle ${item.role}`, item.late ? ' · ajout tardif' : '')),
      item.late ? h('p', { class: 'man' }, `Ajouté le ${day(item.late.at)} : ${item.late.reason}`) : null,
      lines('Préconditions', item.preconditions), lines('Données synthétiques',
        Object.entries(item.data).map(([key, value]) => `${key} : ${value === '' ? '(vide)' : value}`)),
      h('h3', {}, 'Étapes'), h('ol', {}, item.steps.map((text) => h('li', {}, text))), h('h3', {}, 'Effet attendu'),
        h('p', {}, item.expected),
      item.hypothesis ? [h('h3', {}, 'Hypothèse'), h('p', {}, item.hypothesis)] : null, item.source
        ? h('p', { class: 'muted petit' }, `Source : ${item.source}`) : null,
      h('p', {}, 'Cibles : ', targets.map((target, i) => [i ? ' ' : '',
            h('a', { class: `pill p-${TONE[target.status]}`, href: `${root}/${target.href}` },
              `${MARK[TONE[target.status]]} ${target.target_label}`)])));
  }
  function planView() {
    const unique = data.cases.filter((item, i, all) => all.findIndex((other) => other.scenario === item.scenario) === i);
    const screens = data.inventory.screens || [], places = data.campaign.targets.map((target) => target.label).join(', ');
    const forms = screens.reduce((sum, screen) => sum + (screen.forms || []).length, 0);
    const frozen = data.campaign.frozen, done = data.totals.cases - data.totals.planned;
    const features = data.matrix.rows.filter((row) => row.cases).map((row) => {
      const mine = unique.filter((item) => item.feature === row.feature);
      const heavy = RANK.map((rank) => [rank, mine.filter((item) => item.severity === rank).length]).filter(([,
            number]) => number).slice(0, 2);
      return h('details', { class: 'plan-f', 'data-key': `f:${row.feature}` },
        h('summary', { class: 'fc' }, cube('pre'), h('div', {}, h('h3', {}, row.feature),
        h('div', { class: 'ex' }, `${mine.slice(0, 4).map((item) => item.title).join(', ')}${mine.length > 4 ? '…' : '.'}`),
        h('div', { class: 'pp' }, row.cells.filter((cell) => cell.cases).map((cell) => h('span', { class: 'pill' }, cell.role))),
        h('div', { class: 'ex' }, heavy.map(([rank, number]) => `${number} ${SEVERITY[rank]}${number > 1 ? 's' : ''}`).join(' · '))),
      h('div', { class: 'n' }, row.cases, h('small', {}, 'cas'))), mine.map(scenarioBlock));
    });
    const uncovered = data.forms.filter((form) => form.uncovered.length).map((form) => `Formulaire ${form.form} : `
      + `${plural(form.uncovered.length, 'champ sans scénario', 'champs sans scénario')} (${form.uncovered.join(', ')}).`);
    fill(main, h('section', { class: 'wrap plan-h' }, h('div', {},
      h('h1', {}, screens.length ? 'Argus a exploré l’application. Voici ce qu’il propose de tester.'
          : 'Voici ce qu’Argus propose de tester.'),
      h('p', { class: 'lead' }, screens.length
          ? `${[plural(screens.length, 'écran visité', 'écrans visités'), plural((data.inventory.roles || []).length, 'rôle', 'rôles'),
            plural(forms, 'formulaire', 'formulaires')].join(', ')}, sur ${places}. ` : `Sur ${places}. `,
        `Il propose ${data.totals.cases} cas. `, done ? `${plural(done, 'cas a déjà été lancé', 'cas ont déjà été lancés')}.`
          : 'Rien n’a encore tourné.',
        frozen ? ` Plan figé le ${day(frozen.at)}` : ' Le plan n’est pas figé : rien ne peut être exécuté avant.',
        frozen && data.campaign.late ? `, ${plural(data.campaign.late, 'scénario ajouté', 'scénarios ajoutés')} depuis` : '', frozen ? '.' : ''),
      h('div', { class: 'acts' }, data.commands.launch && !done ? copier('Copier la commande de lancement', data.commands.launch,
          'button-primary') : null,
        data.commands.freeze ? copier('Copier la commande qui fige le plan', data.commands.freeze, 'button-primary') : null,
        data.reports.map((report) => h('a', { class: 'button', href: report.href }, report.label)))), city(true)),
    h('section', { class: 'sheet' }, h('div', { class: 'wrap' },
      h('div', { class: 'sec-h' }, h('h2', {}, 'Le plan, fonction par fonction'),
        h('span', { class: 'muted' },
          `${data.totals.cases} cas · ${plural(new Set(unique.map((item) => item.severity)).size, 'gravité', 'gravités')}`)),
      h('div', { class: 'fonc' }, features),
      h('div', { class: 'inconnu' }, h('h3', {}, 'Ce qu’Argus n’a pas pu ouvrir'), data.gaps.length || uncovered.length
          ? h('ul', { class: 'muted' }, [...data.gaps, ...uncovered].map((text) => h('li', {}, text)))
        : h('p', { class: 'muted' }, 'Aucune zone inaccessible relevée.'), data.hypotheses.length
          ? [h('h3', {}, 'Hypothèses'), h('ul', { class: 'muted' }, data.hypotheses.map((text) => h('li', {}, text)))] : null))));
  }

  function inventoryView() {
    const inventory = data.inventory;
    const table = (heads, rows) => h('table', {}, h('thead', {}, h('tr', {}, heads.map((head) => h('th', { scope: 'col' }, head)))),
      h('tbody', {}, rows));
    const screens = (inventory.screens || []).map((screen) => h('details',
        { class: 'bloc', 'data-key': screen.id, open: (screen.forms || []).length > 0 },
      h('summary', {}, `${screen.title || screen.id} `, h('span', { class: 'muted petit' },
          `${screen.url} · ${(screen.roles || []).join(', ') || 'rôle inconnu'} · ${screen.state || ''}`)),
      (screen.actions || []).length
        ? h('p', {}, 'Actions : ', screen.actions.map((act) => `${act.label || act.href} (${act.kind})`).join(', ')) : null,
      (screen.forms || []).map((form) => [h('h3', {}, `Formulaire ${form.id}`, form.skip ? ` · hors périmètre : ${form.skip}` : ''),
        table(['Champ', 'Libellé', 'Type', 'Obligatoire', 'Affiché d’emblée', 'Contraintes', 'Choix'],
          (form.fields || []).map((field) => h('tr', {},
          h('th', { scope: 'row' }, field.name), h('td', {}, field.label || '-'), h('td', {}, field.type),
            h('td', {}, field.required ? 'oui' : 'non'), h('td', {}, field.visible === false ? 'non' : 'oui'),
          h('td', {}, ['min', 'max', 'step', 'minlength', 'maxlength',
              'pattern'].filter((key) => field[key] != null).map((key) => `${key} ${field[key]}`).join(' · ') || '-'),
          h('td', {}, (field.options || []).join(', ') || '-')))),
        (form.dependencies || []).length ? h('ul', {}, form.dependencies.map((rule) => h('li', {},
              `Si ${rule.when.field} = « ${rule.when.value} » : `,
          [rule.shows.length ? `affiche ${rule.shows.join(', ')}` : '', rule.hides.length ? `masque ${rule.hides.join(', ')}` : '',
            rule.requires.length ? `rend obligatoire ${rule.requires.join(', ')}` : ''].filter(Boolean).join(' ; ')))) : null])));
    const block = (title, items, empty) => [h('h2', {}, title), items.length ? h('ul', {}, items.map((text) => h('li', {}, text)))
        : h('p', { class: 'muted' }, empty)];
    fill(main, h('section', { class: 'wrap casp' }, h('h1', {}, 'Ce qu’Argus a découvert'),
      h('p', { class: 'lead muted' }, inventory.base_url
          ? `Exploré sur ${inventory.base_url} le ${day(inventory.explored_at)} · rôles : ${(inventory.roles || []).join(', ')}`
          : 'Aucun inventaire enregistré pour cette campagne.'),
      h('h2', {}, `Écrans (${screens.length})`), screens, block('Parcours observés',
        (inventory.journeys || []).map((step) => `${step.from} vers ${step.to} (${step.role})`), 'Aucun.'),
      block('Règles observées ou documentées',
        (inventory.rules || []).map((rule) => `${rule.form} · ${rule.field} : ${rule.rule} (${rule.source})`), 'Aucune.'),
      block('Hypothèses', data.hypotheses, 'Aucune relevée.'), block('Zones inaccessibles et lacunes', data.gaps, 'Aucune relevée.')));
  }

  /** Lecteur : la vraie vidéo de la tentative, un repère par étape, un drapeau à l'étape en échec. */
  function player(attempt, steps) {
    const video = h('video', { src: `${root}/../${attempt.video}`, preload: 'metadata', playsinline: true,
        'aria-label': `Vidéo de la tentative ${attempt.n}` });
    const chip = h('span', { class: 'tc' }, '00:00 / --:--'), bar = h('i'), where = h('span', { role: 'status' }), marks = h('span', {});
    const range = h('input', { type: 'range', min: 0, max: 1000, value: 0, 'aria-label': 'Position dans la vidéo' });
    const toggle = h('button', { type: 'button', class: 'button button-quiet',
        onclick: () => (video.paused ? video.play() : video.pause()) }, '▶ Lecture');
    const speed = h('button', { type: 'button', class: 'button button-quiet', 'aria-label': 'Changer la vitesse de lecture',
      onclick: () => { video.playbackRate = { 1: 1.5, 1.5: 2, 2: 0.5,
          0.5: 1 }[video.playbackRate] ?? 1; speed.textContent = `×${String(video.playbackRate).replace('.', ',')}`; } }, '×1');
    const length = () => (Number.isFinite(video.duration) && video.duration ? video.duration : (attempt.duration_ms ?? 0) / 1000);
    const timed = steps.map((step, i) => ({ ...step, i })).filter((step) => step.offset_ms != null);
    const sync = () => {
      const total = length(), now = video.currentTime;
      chip.textContent = `${clock(now)} / ${clock(total || NaN)}`;
      bar.style.width = `${total ? Math.min(100, (100 * now) / total) : 0}%`;
      range.value = total ? Math.round((1000 * now) / total) : 0;
      const current = timed.filter((step) => step.offset_ms <= now * 1000 + 50).at(-1);
      where.textContent = current ? `étape ${current.i + 1}${current.status === 'fail' ? ' · anomalie' : ''}` : '';
      toggle.textContent = video.paused ? '▶ Lecture' : '❚❚ Pause';
    };
    const place = () => {
      const total = length();
      fill(marks, total ? timed.map((step) => {
        const left = `${Math.min(100, (100 * step.offset_ms) / (total * 1000))}%`;
        return step.status === 'fail' ? s('svg', { css: { left: `calc(${left} - 2px)` }, width: 26, height: 30, viewBox: '0 0 26 30',
            'aria-hidden': 'true' },
          s('path', { d: 'M2 30V3', stroke: INK, 'stroke-width': 2, 'stroke-linecap': 'round' }),
            s('path', { class: 'flag', d: 'M2 3l17 7-17 7z', fill: '#d0683a', stroke: INK, 'stroke-width': 1.5,
              'stroke-linejoin': 'round' }))
          : h('span', { class: 'seg', css: { left } });
      }) : null);
      video.closest('.scene').classList.toggle('portrait', video.videoHeight > video.videoWidth);
      sync();
    };
    for (const name of ['timeupdate', 'play', 'pause', 'seeked']) video.addEventListener(name, sync);
    for (const name of ['loadedmetadata', 'durationchange']) video.addEventListener(name, place);
    range.addEventListener('input', () => { video.currentTime = (length() * range.value) / 1000; });
    video.addEventListener('fullscreenchange', () => { video.controls = document.fullscreenElement === video; });
    return { seek: (ms) => { video.currentTime = ms / 1000; }, node: h('div', { class: 'lecteur' },
        h('div', { class: 'scene grid-paper' }, chip, video),
      h('div', { class: 'lect' }, h('div', { class: 'tl' }, h('span', { class: 'rail' }, bar), marks, range),
        h('div', { class: 'ctrls' }, h('div', { class: 'g' }, toggle, where), h('div', { class: 'g' }, speed,
          h('button', { type: 'button', class: 'button button-quiet', onclick: () => video.requestFullscreen?.() }, 'Plein écran'))))) };
  }
  function caseView() {
    const item = data.cases.find((candidate) => candidate.id === body.dataset.case);
    if (!item) return fill(main, h('section', { class: 'etat' }, h('div', { class: 'in' }, h('h1', {}, 'Cas introuvable.'),
          h('p', {}, 'Ce cas n’est plus au plan de la campagne.'))));
    const attempt = item.attempts[(Number(query().get('tentative')) || item.attempts.length) - 1] ?? item.attempts.at(-1);
    const steps = attempt?.steps.length ? attempt.steps : item.steps.map((title) => ({ title, status: attempt ? 'unknown' : 'planned' }));
    const broken = steps.findIndex((step) => step.status === 'fail');
    const film = attempt?.video ? player(attempt, steps) : null;
    const ran = attempt && ['pass', 'fail'].includes(attempt.status);
    const observed = attempt ? attempt.observed || (steps[broken] || {}).error || 'Non relevé' : 'Sans objet : aucune exécution';
    const card = (step, i) => {
      const tone = { fail: 'ko', not_run: 'non', planned: 'non', unknown: 'neutre' }[step.status] ?? '';
      const number = film && step.offset_ms != null ? h('button', { type: 'button', class: 'n',
          'aria-label': `Voir dans la vidéo l’étape ${i + 1}`, onclick: () => film.seek(step.offset_ms) }, tone === 'ko' ? '✕' : i + 1)
        : h('span', { class: 'n' }, tone === 'ko' ? '✕' : i + 1);
      const note = { pass: `✓ conforme${step.observed ? ` : ${step.observed}` : ''}`, not_run: broken >= 0
          ? `Arrêtée après l’échec de l’étape ${broken + 1}` : 'Non lancée dans cette tentative',
        unknown: 'Détail de l’étape non enregistré pour cette tentative' }[step.status];
      return h('div', { class: `etape ${tone}` }, number, h('div', {}, h('h3', {}, step.title), note ? h('div', { class: 'ctrl' }, note)
            : null),
        h('span', { class: 'd' }, step.duration_ms != null ? span(step.duration_ms)
            : { not_run: 'non lancée', planned: 'prévue' }[step.status] ?? '-'),
        tone === 'ko' ? h('div', { class: 'ao' }, h('div', {}, h('b', {}, 'Attendu'), item.expected),
          h('div', { class: 'obs' }, h('b', {}, 'Observé'), step.observed || attempt.observed || step.error || 'Non relevé')) : null);
    };
    const shots = attempt ? attempt.shots.filter((shot) => shot.ok) : [];
    const offset = (shot) => (attempt.started && shot.at ? clock(Math.max(0, (new Date(shot.at) - new Date(attempt.started)) / 1000))
        : hour(shot.at));
    const ticket = () => [`${item.ref} · ${item.title}`,
      `${WORD[item.status][0]} · gravité ${SEVERITY[item.severity]} · ${item.target_label} · rôle ${item.role}`,
      `Campagne ${data.campaign.title}, build ${data.campaign.build}, ${data.campaign.env}`, '', 'Étapes :',
        ...steps.map((step, i) => `${i + 1}. ${step.title}${step.status === 'fail' ? ' (échec)' : ''}`), '',
      `Attendu : ${item.expected}`, `Observé : ${observed}`, ...(item.reason ? [`Motif : ${item.reason}`] : []),
        `Preuves : ${attempt?.video || 'pas de vidéo'}${shots.map((shot) => `, ${shot.path}`).join('')}`].join('\n');
    const success = [...item.attempts].reverse().find((one) => one.status === 'pass');
    fill(main, h('section', { class: 'wrap casp' },
      h('div', { class: 'fil' }, h('a', { href: `${root}/index.html` }, data.campaign.title), ' / ',
        h('a', { href: `${root}/index.html#${new URLSearchParams({ fonction: item.feature, vue: 'cas' })}` }, item.feature),
        ` / ${item.ref}`),
      h('h1', {}, `${item.ref} · ${item.title}`),
      h('div', { class: 'tags' }, pill(item.status), item.flaky ? h('span', { class: 'pill p-bl' }, 'instable') : null,
        h('span', { class: `pill ${['blocker', 'critical'].includes(item.severity) ? 'p-fort' : ''}` }, SEVERITY[item.severity]),
        h('span', { class: 'pill' }, item.target_label), h('span', { class: 'pill' }, `rôle ${item.role}`),
          h('span', { class: 'pill' }, `durée ${stated(item.duration, span)}`)),
      h('div', { class: 'tentatives' }, h('span', { class: 'muted petit' }, 'Tentatives'), item.attempts.length
          ? [...item.attempts].reverse().map((one) => h('a', { class: `pill p-${TONE[one.status]} ${one === attempt ? 'on' : ''}`,
        href: `#tentative=${one.n}`, 'aria-current': one === attempt ? 'true' : null },
          `${one.n} · ${hour(one.ended)} ${MARK[TONE[one.status]]}`)) : h('span', { class: 'muted petit' }, 'aucune pour l’instant')),
      h('div', { class: 'g2' }, h('div', {},
        item.reason ? h('div', { class: 'callout-signal' }, item.reason) : null,
        item.progress
          ? h('div', { class: 'callout-signal' },
          `En cours : étape ${item.progress.index} sur ${item.progress.total}, ${item.progress.title}`) : null,
        steps.map(card), broken < 0 ? h('div', { class: 'ao seul' }, h('div', {}, h('b', {}, 'Attendu'), item.expected),
          h('div', {}, h('b', {}, 'Observé'), observed)) : null,
        attempt?.error ? h('details', { class: 'bloc' }, h('summary', {}, 'Détail technique de l’erreur'), h('pre', {}, attempt.error))
          : null),
      h('div', {}, film ? film.node : h('div', { class: 'sansmedia' }, cube(ran ? 'bl' : 'pre'),
          h('h3', {}, ran ? 'Pas de vidéo pour cette tentative' : attempt ? 'Aucune preuve attendue pour cette tentative'
              : 'Pas encore de tentative'),
        h('p', {}, ran
            ? `${attempt.missing.join('. ')}. Les étapes, l’attendu et l’observé restent valables`
              + `${attempt.duration_ms == null ? ', durée non mesurée' : ''}.`
          : attempt ? 'Rien n’a été exécuté : aucune vidéo ni capture n’est attendue.'
            : 'Vidéo et captures arriveront avec la première exécution.')),
      film && attempt.missing.length ? h('div', { class: 'callout-signal capt' }, attempt.missing.join('. ')) : null,
      shots.map((shot) => h('div', { class: 'capt' }, h('div', { class: 'cadre' },
            h('div', { class: 'b' }, h('b', {}, shot.label || 'Capture'),
              h('span', { class: 'muted' }, `${offset(shot)} · tentative ${attempt.n}`)),
        h('a', { href: `${root}/../${shot.path}`, 'aria-label': `Ouvrir la capture « ${shot.label || 'Capture'} » en grand` },
          h('img', { src: `${root}/../${shot.path}`, alt: `${shot.label || 'Capture'}, ${item.ref}, tentative ${attempt.n}`,
              loading: 'lazy' }))),
      h('p', { class: 'muted petit' }, `Capture prise par Argus le ${day(shot.at)}.`))),
      h('div', { class: 'cont' }, item.command ? copier('Copier la commande de relance du cas', item.command) : null,
        ['failed', 'blocked'].includes(item.status) ? copier('Copier le texte du ticket', ticket()) : null,
          data.reports.map((report) => h('a', { class: 'button', href: `${root}/${report.href}` }, report.label))),
      h('dl', {}, h('dt', {}, 'Ajouté'), h('dd', {}, item.late ? `après le gel, le ${day(item.late.at)} : ${item.late.reason}`
            : 'au plan initial'),
        h('dt', {}, 'Dernier succès'),
          h('dd', {}, success ? `tentative ${success.n}, le ${day(success.ended)}${success.video_ok ? '' : ' (sans vidéo : non prouvé)'}`
            : item.attempts.length ? 'aucun' : 'sans objet'),
        h('dt', {}, 'Scénario'), h('dd', {}, item.scenario),
        item.related.length ? [h('dt', {}, 'Cas liés'), h('dd', {}, item.related.map((id, i) => {
          const other = data.cases.find((one) => one.id === id);
          return [i ? ' · ' : '', h('a', { href: `${root}/${other.href}` }, `${other.ref} ${other.target_label}`)];
        }))] : null)))));
  }

  function stateView() {
    const act = data.activity, stop = data.halt, exploring = act.kind === 'exploration';
    const inside = (...nodes) => fill(main, h('section', { class: 'etat' }, h('div', { class: 'in' }, nodes)));
    if (data.stage === 'exploring') {
      return inside(h('div', { class: 'loader', role: 'img', 'aria-label': 'Exploration en cours' }),
        h('h1', {}, 'Argus explore l’application.'),
        h('p', {},
          'Il visite les écrans un par un et note les rôles, les formulaires et les états. Le plan s’affichera ici à la fin de l’exploration.'),
        h('ul', { class: 'trouve' }, h('li', {}, cube('pre'), h('span', {}, plural(act.screens ?? 0, 'écran visité', 'écrans visités'))),
          h('li', {}, cube('pre'),
            h('span', {},
              `${plural((act.roles || []).length, 'rôle reconnu', 'rôles reconnus')}${(act.roles || []).length ? ` : ${act.roles.join(', ')}` : ''}`)),
          h('li', {}, cube('run'), h('span', {}, `en cours : ${act.current || 'démarrage'}`))));
    }
    if (data.stage === 'error') {
      const silent = stop.tries != null, again = exploring ? data.commands.explore : data.commands.launch;
      return inside(s('svg', { width: 120, height: 140, viewBox: '0 -30 120 140', 'aria-hidden': 'true' },
          face([[60, 20], [100, 40], [100, 80], [60, 100], [20, 80], [20, 40]], '#f7d9cb'),
        s('path', { d: 'M20 40l40 20 40-20M60 60v40', fill: 'none', stroke: INK, 'stroke-width': 1.5 }),
          face([[60, 60], [100, 40], [100, 80], [60, 100]], '#d0683a'),
        s('path', { d: 'M60 22V-26', stroke: INK, 'stroke-width': 2, 'stroke-linecap': 'round' }),
          s('path', { class: 'flag', d: 'M60 -26l22 9-22 9z', fill: '#d0683a', stroke: INK, 'stroke-width': 1.5,
            'stroke-linejoin': 'round' })),
      h('h1', {}, silent ? 'L’application ne répond pas.' : 'L’exploration s’est arrêtée.'),
      h('div', { class: 'callout-signal' }, h('b', {}, stop.url), silent
          ? ` n’a pas répondu après ${plural(stop.tries, 'essai', 'essais')} de ${stop.timeout_s} s, à ${hour(stop.at)}. `
          : ` : ${stop.detail}, dernier signe à ${hour(stop.at)}. `,
        exploring ? 'Argus n’a rien exécuté : aucun plan ni résultat n’est faussé. '
          : 'Argus n’a rien exécuté : aucun résultat de cette campagne n’est faussé. ',
        'Vérifiez que l’application de recette tourne, puis relancez.'), again ? command(again, 'Copier la commande de relance') : null);
    }
    return inside(s('svg', { width: 220, height: 140, viewBox: '0 0 220 140', 'aria-hidden': 'true' },
        face([[110, 40], [200, 85], [110, 130], [20, 85]], '#fffaf2'),
      face([[20, 85], [20, 95], [110, 140], [110, 130]], '#f6eee3'), face([[200, 85], [200, 95], [110, 140], [110, 130]], '#ddd3c3'),
      s('g', { transform: 'translate(0 20)' }, s('g', { class: 'gh', stroke: INK, 'stroke-width': 1.5, 'stroke-dasharray': '4 3',
            fill: 'none' },
        s('path', { d: 'M110 50l26 13-26 13-26-13z' }), s('path', { d: 'M84 63v-26l26-13 26 13v26M110 76V50M84 37l26 13 26-13' })))),
    h('h1', {}, 'Aucune campagne pour l’instant.'),
    h('p', {},
      'Lancez Argus sur l’adresse de votre application depuis Claude Code ou Codex. ',
      'Il explore d’abord les écrans, puis vous montre son plan avant d’exécuter quoi que ce soit.'),
    data.commands.explore ? command(data.commands.explore, 'Copier la commande d’exploration') : null);
  }

  let shown = '';
  function render(force = true) {
    const view = body.dataset.view, early = ['empty', 'exploring', 'error'].includes(data.stage);
    const mark = view === 'cas' ? JSON.stringify(data.cases.find((item) => item.id === body.dataset.case) ?? null) : data.revision;
    if (!force && mark === shown) return;
    const first = !shown, active = document.activeElement;
    const focus = active && main.contains(active) ? { id: active.id, caret: active.type === 'search' ? active.selectionStart : null }
      : null;
    const open = new Set([...main.querySelectorAll('details[open]')].map((block) => block.dataset.key));
    shown = mark;
    header();
    (view === 'cas' ? caseView : early ? stateView : view === 'inventaire' ? inventoryView : view === 'plan' || data.stage === 'plan'
        ? planView : campaignView)();
    if (!first) main.querySelectorAll('details[data-key]').forEach((block) => { block.open = open.has(block.dataset.key); });
    const again = focus && focus.id && document.getElementById(focus.id);
    if (again) { again.focus(); if (focus.caret != null) again.setSelectionRange(focus.caret, focus.caret); }
  }
  function poll() {
    const script = h('script', { src: `${root}/data.js?r=${Date.now()}` });
    script.onload = () => { script.remove(); if (window.ARGUS_DATA.revision !== data.revision) { data = window.ARGUS_DATA; render(false); } };
    script.onerror = () => script.remove();
    document.head.append(script);
  }
  window.addEventListener('hashchange', () => render());
  render();
  if (location.protocol !== 'file:' && data.campaign.phase !== 'closed') setInterval(poll, 1000);
})();
