(() => {
  const tabs = Array.from(document.querySelectorAll('.surface-tab'));
  const panels = new Map(tabs.map(tab => [tab.dataset.panel, document.getElementById(tab.dataset.panel)]));
  const pathLabel = document.getElementById('window-path');

  function activateTab(tab, focus = false) {
    tabs.forEach(item => {
      const selected = item === tab;
      item.setAttribute('aria-selected', String(selected));
      item.tabIndex = selected ? 0 : -1;
      const panel = panels.get(item.dataset.panel);
      if (panel) panel.hidden = !selected;
    });
    if (pathLabel && tab.dataset.path) pathLabel.textContent = tab.dataset.path;
    if (focus) tab.focus();
  }

  tabs.forEach((tab, index) => {
    tab.addEventListener('click', () => activateTab(tab));
    tab.addEventListener('keydown', event => {
      let nextIndex = null;
      if (event.key === 'ArrowRight') nextIndex = (index + 1) % tabs.length;
      else if (event.key === 'ArrowLeft') nextIndex = (index - 1 + tabs.length) % tabs.length;
      else if (event.key === 'Home') nextIndex = 0;
      else if (event.key === 'End') nextIndex = tabs.length - 1;
      if (nextIndex === null) return;
      event.preventDefault();
      activateTab(tabs[nextIndex], true);
    });
  });

  const status = document.getElementById('copy-status');
  async function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch {
        // Fall through to the selection fallback when clipboard permission is denied.
      }
    }
    const area = document.createElement('textarea');
    area.value = text;
    area.setAttribute('readonly', '');
    area.style.position = 'fixed';
    area.style.opacity = '0';
    document.body.appendChild(area);
    area.select();
    let ok = false;
    try { ok = document.execCommand('copy'); } catch { ok = false; }
    area.remove();
    return ok;
  }

  document.querySelectorAll('[data-copy-target]').forEach(button => {
    const original = button.textContent;
    let timer;
    button.addEventListener('click', async () => {
      const target = document.getElementById(button.dataset.copyTarget);
      if (!target) return;
      const copied = await copyText(target.textContent.trim());
      if (status) status.textContent = copied ? 'Copied to clipboard' : 'Could not copy to clipboard';
      button.textContent = copied ? 'Copied' : 'Copy failed';
      if (copied) button.dataset.copied = 'true';
      clearTimeout(timer);
      timer = setTimeout(() => {
        button.textContent = original;
        delete button.dataset.copied;
        if (status) status.textContent = '';
      }, 1800);
    });
  });

  const header = document.querySelector('.site-header');
  const onScroll = () => { if (header) header.classList.toggle('is-scrolled', window.scrollY > 8); };
  onScroll();
  window.addEventListener('scroll', onScroll, { passive: true });

  const reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const reveal = document.querySelectorAll('[data-reveal]');
  if (!reduced && 'IntersectionObserver' in window && reveal.length) {
    reveal.forEach(element => element.classList.add('will-reveal'));
    const observer = new IntersectionObserver(entries => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        entry.target.classList.add('is-visible');
        observer.unobserve(entry.target);
      }
    }, { threshold: 0.12, rootMargin: '0px 0px -4% 0px' });
    reveal.forEach(element => observer.observe(element));
  }
})();
