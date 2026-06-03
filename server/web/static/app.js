// Dark mode toggle
(function() {
  var btn = document.querySelectorAll('.theme-toggle-btn');
  if (!btn) return;
  btn.forEach(function(b) {
    b.addEventListener('click', function() {
      var dark = document.documentElement.getAttribute('data-theme') !== 'dark';
      document.documentElement.setAttribute('data-theme', dark ? 'dark' : 'light');
      localStorage.setItem('theme', dark ? 'dark' : 'light');
    });
  });
})();

// Mobile sidebar toggle
(function() {
  var btn = document.getElementById('nav-hamburger');
  var sidebar = document.getElementById('sidebar');
  var overlay = document.getElementById('sidebar-overlay');
  if (!btn || !sidebar || !overlay) return;

  function openSidebar() {
    sidebar.classList.add('open');
    overlay.classList.add('open');
    btn.setAttribute('aria-expanded', 'true');
  }
  function closeSidebar() {
    sidebar.classList.remove('open');
    overlay.classList.remove('open');
    btn.setAttribute('aria-expanded', 'false');
  }

  btn.addEventListener('click', function() {
    sidebar.classList.contains('open') ? closeSidebar() : openSidebar();
  });
  overlay.addEventListener('click', closeSidebar);
  sidebar.querySelectorAll('.sidebar-link').forEach(function(link) {
    link.addEventListener('click', closeSidebar);
  });
})();

// Flash message dismiss
document.querySelectorAll('.flash-dismiss').forEach(btn => {
  btn.addEventListener('click', () => btn.closest('.flash').remove());
});

// Drag-and-drop file zones
document.querySelectorAll('.drop-zone').forEach(zone => {
  const input = zone.querySelector('input[type=file]');
  const labelEl = zone.querySelector('.drop-zone-label');
  let filenameEl = zone.querySelector('.drop-zone-filename');

  function showFilename(name) {
    if (!filenameEl) {
      filenameEl = document.createElement('p');
      filenameEl.className = 'drop-zone-filename';
      zone.appendChild(filenameEl);
    }
    filenameEl.textContent = name;
    labelEl.textContent = 'Change file';
  }

  input.addEventListener('change', () => {
    if (input.files[0]) showFilename(input.files[0].name);
  });

  zone.addEventListener('dragover', e => {
    e.preventDefault();
    zone.classList.add('drop-zone--active');
  });
  zone.addEventListener('dragleave', e => {
    if (!zone.contains(e.relatedTarget)) zone.classList.remove('drop-zone--active');
  });
  zone.addEventListener('drop', e => {
    e.preventDefault();
    zone.classList.remove('drop-zone--active');
    const file = e.dataTransfer.files[0];
    if (!file) return;
    try {
      const dt = new DataTransfer();
      dt.items.add(file);
      input.files = dt.files;
    } catch (_) {}
    showFilename(file.name);
  });
});
