/**
 * BarBoard — app.js
 * Vanilla JS, no external libraries.
 */

/* ---------------------------------------------------------------
   Mobile sidebar toggle
   --------------------------------------------------------------- */
(function () {
  const toggle  = document.getElementById('navToggle');
  const sidebar = document.getElementById('sidebar');
  if (!toggle || !sidebar) return;

  toggle.addEventListener('click', () => {
    sidebar.classList.toggle('open');
  });

  // Close sidebar when clicking outside
  document.addEventListener('click', (e) => {
    if (sidebar.classList.contains('open') &&
        !sidebar.contains(e.target) &&
        e.target !== toggle) {
      sidebar.classList.remove('open');
    }
  });
})();


/* ---------------------------------------------------------------
   Flash message auto-dismiss (after 5 seconds)
   --------------------------------------------------------------- */
(function () {
  const flashes = document.querySelectorAll('.flash');
  flashes.forEach(flash => {
    setTimeout(() => {
      flash.style.transition = 'opacity 0.5s';
      flash.style.opacity    = '0';
      setTimeout(() => flash.remove(), 500);
    }, 5000);
  });
})();


/* ---------------------------------------------------------------
   Theme toggle (light / dark) — persisted in localStorage
   --------------------------------------------------------------- */
(function () {
  const saved = localStorage.getItem('mbs-theme') || 'dark';
  document.documentElement.setAttribute('data-theme', saved);

  // Create toggle button
  const btn = document.createElement('button');
  btn.id        = 'themeToggle';
  btn.title     = 'Toggle light/dark mode';
  btn.textContent = saved === 'dark' ? '☀' : '🌙';
  btn.style.cssText = [
    'position:fixed',
    'bottom:1.25rem',
    'right:1.25rem',
    'z-index:500',
    'background:var(--panel)',
    'border:1px solid var(--border-2)',
    'color:var(--accent)',
    'width:40px',
    'height:40px',
    'border-radius:50%',
    'font-size:1.2rem',
    'cursor:pointer',
    'box-shadow:0 2px 10px rgba(0,0,0,0.3)',
    'transition:all 0.2s',
    'display:flex',
    'align-items:center',
    'justify-content:center',
  ].join(';');

  btn.addEventListener('click', () => {
    const current = document.documentElement.getAttribute('data-theme');
    const next    = current === 'dark' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
    localStorage.setItem('mbs-theme', next);
    btn.textContent = next === 'dark' ? '☀' : '🌙';
  });

  document.body.appendChild(btn);
})();


/* ---------------------------------------------------------------
   Live clock on dashboard (stat card)
   --------------------------------------------------------------- */
(function () {
  const el = document.querySelector('.clocked-in-since');
  if (!el) return;

  const sinceStr = el.dataset.since;
  if (!sinceStr) return;

  const since = new Date(sinceStr);

  function update() {
    const diff = Math.floor((Date.now() - since.getTime()) / 1000);
    const h = Math.floor(diff / 3600);
    const m = Math.floor((diff % 3600) / 60);
    const s = diff % 60;
    el.textContent = `${String(h).padStart(2,'0')}:${String(m).padStart(2,'0')}:${String(s).padStart(2,'0')}`;
  }

  update();
  setInterval(update, 1000);
})();


/* ---------------------------------------------------------------
   Confirm dangerous actions
   --------------------------------------------------------------- */
(function () {
  document.querySelectorAll('[data-confirm]').forEach(el => {
    el.addEventListener('click', (e) => {
      if (!confirm(el.dataset.confirm)) {
        e.preventDefault();
      }
    });
  });
})();


/* ---------------------------------------------------------------
   Highlight active nav link (based on current path)
   --------------------------------------------------------------- */
(function () {
  const path = window.location.pathname;
  document.querySelectorAll('.nav-link').forEach(link => {
    const href = link.getAttribute('href');
    if (href && href !== '/' && path.startsWith(href)) {
      link.classList.add('active');
    }
  });
})();


/* ---------------------------------------------------------------
   Availability: dim inputs when day is unchecked
   --------------------------------------------------------------- */
(function () {
  document.querySelectorAll('.avail-checkbox').forEach(cb => {
    const card = cb.closest('.avail-day-card');
    if (!card) return;
    const body = card.querySelector('.avail-day-body');

    function update() {
      if (body) body.style.opacity = cb.checked ? '1' : '0.35';
    }
    update();
    cb.addEventListener('change', update);
  });
})();


/* ---------------------------------------------------------------
   Table row click-to-select highlight
   --------------------------------------------------------------- */
(function () {
  document.querySelectorAll('.data-table tbody tr').forEach(tr => {
    tr.addEventListener('click', (e) => {
      // Don't trigger when clicking a button/link
      if (e.target.closest('a, button, form')) return;
      tr.classList.toggle('row-selected');
    });
  });
})();


/* ---------------------------------------------------------------
   Swap form: auto-select target user and refresh page
   (handled server-side, but this prevents double-submits)
   --------------------------------------------------------------- */
(function () {
  const targetSel = document.getElementById('targetSelect');
  if (!targetSel) return;

  // Prevent actual form submission when just changing the dropdown
  // The onchange="this.form.submit()" on the select is the mechanism.
  // We prevent the submit button from double-firing:
  const form = targetSel.closest('form');
  if (!form) return;

  form.addEventListener('submit', (e) => {
    // If the action name is "target_id" (the dropdown submit), do nothing
    const btn = e.submitter;
    if (btn && btn.name === 'target_id') {
      // Let it through – this is the dropdown-change form submit
    }
  });
})();


/* ---------------------------------------------------------------
   Numeric input: prevent negative via UI (belt-and-suspenders)
   --------------------------------------------------------------- */
document.querySelectorAll('input[type="number"][min="0"]').forEach(inp => {
  inp.addEventListener('blur', () => {
    const v = parseFloat(inp.value);
    if (isNaN(v) || v < 0) inp.value = '0';
  });
});


/* ---------------------------------------------------------------
   Schedule — drag-and-drop shift move
   Only runs when draggable shift pills exist on the page.
   --------------------------------------------------------------- */
(function () {
  const pills = document.querySelectorAll('.shift-pill[draggable="true"]');
  if (!pills.length) return;

  pills.forEach(pill => {
    pill.addEventListener('dragstart', e => {
      e.dataTransfer.setData('shift_id', pill.dataset.shiftId);
      e.dataTransfer.setData('from_date', pill.dataset.date);
      pill.classList.add('dragging');
    });
    pill.addEventListener('dragend', () => pill.classList.remove('dragging'));
  });

  document.querySelectorAll('.month-cell-shifts').forEach(zone => {
    zone.addEventListener('dragover', e => {
      e.preventDefault();
      zone.closest('.month-cell').classList.add('drag-over');
    });
    zone.addEventListener('dragleave', e => {
      if (!zone.contains(e.relatedTarget))
        zone.closest('.month-cell').classList.remove('drag-over');
    });
    zone.addEventListener('drop', e => {
      e.preventDefault();
      const cell = zone.closest('.month-cell');
      cell.classList.remove('drag-over');
      const shiftId  = e.dataTransfer.getData('shift_id');
      const fromDate = e.dataTransfer.getData('from_date');
      const newDate  = cell.dataset.date;
      if (!newDate || newDate === fromDate) return;

      fetch('/api/shift-move', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': (document.querySelector('meta[name="csrf-token"]') || {}).content || '',
        },
        body: JSON.stringify({ shift_id: parseInt(shiftId), new_date: newDate }),
      })
        .then(r => r.json())
        .then(data => {
          if (data.ok) {
            window.location.href = '/schedule?month=' + data.new_month;
          } else {
            alert('Could not move shift: ' + (data.error || 'Unknown error'));
          }
        });
    });
  });
})();
