/* Protect answers while HTMX saves; no client-side documentary decisions. */
(() => {
  const workspace = document.getElementById('analysis-workspace');
  if (!workspace) return;
  const dirty = new Set();
  const inFlight = new Set();
  const versions = new WeakMap();
  const sent = new WeakMap();
  const updateConclude = () => workspace.querySelectorAll('[data-conclude]').forEach(button => {
    button.disabled = inFlight.size > 0;
    button.title = inFlight.size ? 'Aguarde o salvamento das respostas.' : '';
  });
  const markDirty = event => {
    const form = event.target.closest('.check-form');
    if (!form) return;
    dirty.add(form);
    versions.set(form, (versions.get(form) || 0) + 1);
  };
  workspace.addEventListener('input', markDirty, true);
  workspace.addEventListener('change', markDirty, true);
  workspace.addEventListener('submit', event => {
    if (event.target.querySelector('[data-conclude]') && inFlight.size) {
      event.preventDefault();
      event.stopImmediatePropagation();
    }
  }, true);
  document.body.addEventListener('htmx:beforeRequest', event => {
    const form = event.detail.elt.closest('.check-form');
    if (form) {
      inFlight.add(event.detail.xhr);
      sent.set(event.detail.xhr, {form, version: versions.get(form)});
      updateConclude();
    }
  });
  const flashTimers = new WeakMap();
  const flashSaved = (form, ok) => {
    const badge = form.querySelector('.check-saved');
    if (!badge) return;
    const now = new Date();
    const hhmm = String(now.getHours()).padStart(2, '0') + ':' + String(now.getMinutes()).padStart(2, '0');
    badge.textContent = ok ? ('✓ Salvo ' + hhmm) : '✕ Não salvo';
    badge.classList.toggle('is-error', !ok);
    badge.classList.add('is-visible');
    const prev = flashTimers.get(badge);
    if (prev) clearTimeout(prev);
    if (ok) flashTimers.set(badge, setTimeout(() => badge.classList.remove('is-visible'), 3000));
  };
  const finalizeRequest = event => {
    const xhr = event.detail && event.detail.xhr;
    if (xhr) inFlight.delete(xhr);
    const pending = xhr ? sent.get(xhr) : null;
    if (!pending) {
      updateConclude();
      return;
    }
    const invalidFields = JSON.parse((xhr.getResponseHeader && xhr.getResponseHeader('X-Draft-Invalid-Fields')) || '[]');
    Array.from(pending.form.elements).forEach(field => {
      if (invalidFields.includes(field.name)) field.setAttribute('aria-invalid', 'true');
      else field.removeAttribute('aria-invalid');
    });
    if (versions.get(pending.form) === pending.version) dirty.delete(pending.form);
    const savedHeader = xhr.getResponseHeader && xhr.getResponseHeader('X-Draft-Saved');
    const ok = event.detail.successful && savedHeader !== 'false';
    flashSaved(pending.form, ok);
    if (!event.detail.successful) {
      const summary = document.getElementById('analysis-summary');
      if (summary) {
        const alert = document.createElement('p');
        alert.setAttribute('role', 'alert');
        alert.textContent = 'Não foi possível salvar. Tente Salvar item antes de sair.';
        summary.appendChild(alert);
      }
    }
    updateConclude();
  };
  document.body.addEventListener('htmx:afterRequest', finalizeRequest);
  document.body.addEventListener('htmx:sendError', finalizeRequest);
  document.body.addEventListener('htmx:responseError', finalizeRequest);
  document.body.addEventListener('htmx:afterSwap', updateConclude);

  /* "Documento não apresentado": bloqueia (e limpa) os metadados do documento,
     pois não há documento a descrever. A observação permanece editável. */
  const lockDocFields = form => {
    const selected = form.querySelector('input[name$="status"][type="radio"]:checked');
    const missing = selected && selected.value === 'DOC_NAO_APRESENTADO';
    const details = form.querySelector('.document-details');
    if (details) {
      details.classList.toggle('doc-not-presented', !!missing);
      details.querySelectorAll('input, select, textarea').forEach(field => {
        if (missing && !field.disabled) {
          if (field.type === 'checkbox' || field.type === 'radio') field.checked = false;
          else field.value = '';
        }
        field.disabled = !!missing;
      });
    }
  };
  const applyDocLocks = () => workspace.querySelectorAll('.check-form').forEach(lockDocFields);
  workspace.addEventListener('change', event => {
    if (event.target.matches('input[name$="status"][type="radio"]')) {
      lockDocFields(event.target.closest('.check-form'));
    }
  }, true);
  document.body.addEventListener('htmx:afterSwap', applyDocLocks);
  applyDocLocks();

  /* Aviso de experiência prévia: botão para inserir o texto na observação. */
  workspace.addEventListener('click', event => {
    const button = event.target.closest('[data-insert-note]');
    if (!button) return;
    event.preventDefault();
    const form = button.closest('.check-form');
    const notes = form && form.querySelector('textarea[name$="notes"]');
    if (!notes || notes.disabled) return;
    const text = button.getAttribute('data-insert-note');
    if (notes.value.includes(text)) return;
    notes.value = (notes.value.trim() ? notes.value.trim() + '\n' : '') + text;
    notes.dispatchEvent(new Event('change', {bubbles: true}));
  });
  window.addEventListener('beforeunload', event => {
    if (dirty.size || inFlight.size) {event.preventDefault(); event.returnValue = '';}
  });
})();
