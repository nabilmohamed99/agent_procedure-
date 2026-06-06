/* ═══════════════════════════════════════════════════════════════
   Procedure DeepAgent — Frontend Logic  v4
   Public demo theme | Vanilla JS
   ═══════════════════════════════════════════════════════════════ */

'use strict';

// ── STATE ────────────────────────────────────────────────────────
const State = {
  procedureReady:         false,
  clarificationActive:    false,
  planValidationActive:   false,
  diagramDraft:           null,
  diagramData:            null,
  diagramRender:          null,   // 'matplotlib'
  hasPng:                 false,
  uploading:              false,
  streaming:              false,
  currentTaskId:          null,
  messages:               [],
  sections:               {},
  planToValidate:         [],
  clarificationQuestions: [],
  hasExecutiveSummaryDocx: false,
  docMode:                false,  // true when a PDF/DOCX is loaded for analysis
  uploadedDocName:        null,
};

// ── DOM REFS ─────────────────────────────────────────────────────
const $ = id => document.getElementById(id);

const DOM = {
  landing:          $('landing'),
  messages:         $('messages'),
  chatInput:        $('chat-input'),
  btnSend:          $('btn-send'),
  btnReset:         $('btn-reset'),
  btnCancel:        $('btn-cancel'),
  progressArea:     $('progress-area'),
  progressLabel:    $('progress-label'),
  progressLog:      $('progress-log'),
  progressBarWrap:  $('progress-bar-wrap'),
  progressBar:      $('progress-bar'),
  statusBadge:      $('status-badge'),
  sidebarDownload:  $('sidebar-download'),
  btnDownloadDocx:  $('btn-download-docx'),
  docxMeta:         $('docx-meta'),
  sectionsPreview:  $('sections-preview'),
  uploadZone:       $('upload-zone'),
  pdfInput:         $('pdf-input'),
  uploadStatus:     $('upload-status'),

  inlineClarify:    $('inline-clarify'),
  clarifyQuestions: $('clarify-questions'),
  btnClarifySubmit: $('btn-clarify-submit'),
  btnClarifySkip:   $('btn-clarify-skip'),

  inlinePlan:       $('inline-plan'),
  planProcName:     $('plan-proc-name'),
  sommaireRows:     $('sommaire-rows'),
  planNotesInput:   $('plan-notes-input'),
  btnPlanConfirm:   $('btn-plan-confirm'),
  btnPlanCancel:    $('btn-plan-cancel'),

  overlayDiagram:       $('overlay-diagram'),
  diagramOverlayTitle:  $('diagram-overlay-title'),
  diagramOverlaySub:    $('diagram-overlay-sub'),
  // matplotlib section
  diagramPngSection:    $('diagram-png-section'),
  diagramPngImg:        $('diagram-png-img'),
  diagramPngLoading:    $('diagram-png-loading'),
  diagramEditPrompt:    $('diagram-edit-prompt'),
  btnDiagramEdit:       $('btn-diagram-edit'),
  diagramEditStatus:    $('diagram-edit-status'),
  // shared
  btnDiagramConfirm:    $('btn-diagram-confirm'),
  btnDiagramCancel:     $('btn-diagram-cancel'),
};

// ── INIT ─────────────────────────────────────────────────────────

document.addEventListener('DOMContentLoaded', () => {
  initEvents();
  loadState();
});

function initEvents() {
  DOM.btnSend.addEventListener('click', sendMessage);
  DOM.chatInput.addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendMessage(); }
  });
  // Auto-resize textarea
  DOM.chatInput.addEventListener('input', () => {
    DOM.chatInput.style.height = 'auto';
    DOM.chatInput.style.height = Math.min(DOM.chatInput.scrollHeight, 120) + 'px';
  });

  DOM.btnReset.addEventListener('click', resetSession);
  DOM.btnCancel.addEventListener('click', cancelGeneration);

  DOM.pdfInput.addEventListener('change', e => {
    if (e.target.files[0]) uploadPdf(e.target.files[0]);
  });
  DOM.uploadZone.addEventListener('dragover', e => {
    e.preventDefault(); DOM.uploadZone.classList.add('drag-over');
  });
  DOM.uploadZone.addEventListener('dragleave', () => {
    DOM.uploadZone.classList.remove('drag-over');
  });
  DOM.uploadZone.addEventListener('drop', e => {
    e.preventDefault(); DOM.uploadZone.classList.remove('drag-over');
    if (e.dataTransfer.files[0]) uploadPdf(e.dataTransfer.files[0]);
  });

  DOM.btnClarifySubmit.addEventListener('click', submitClarification);
  DOM.btnClarifySkip.addEventListener('click',   () => submitClarification(true));

  DOM.btnPlanConfirm.addEventListener('click', confirmPlan);
  DOM.btnPlanCancel.addEventListener('click',  cancelPlan);

  DOM.btnDiagramEdit.addEventListener('click', applyDiagramEdit);
  DOM.btnDiagramConfirm.addEventListener('click', confirmDiagram);
  DOM.btnDiagramCancel.addEventListener('click', () => {
    DOM.overlayDiagram.classList.add('hidden');
    State.diagramDraft = null;
  });
}

// ── LOAD STATE ───────────────────────────────────────────────────

async function loadState() {
  try {
    const data = await api('GET', '/api/state');
    syncState(data);
  } catch (e) {
    console.warn('State load error:', e);
  }
}

function syncState(data) {
  State.procedureReady       = data.procedure_ready;
  State.clarificationActive  = data.clarification_active;
  State.planValidationActive = data.plan_validation_active;
  State.diagramDraft         = data.diagram_draft;
  State.diagramData          = data.diagram_data;
  State.planToValidate       = data.plan_to_validate || [];
  State.clarificationQuestions = data.clarification_questions || [];
  State.hasExecutiveSummaryDocx = data.has_executive_summary_docx || false;
  State.hasExecutiveSummaryPptx = data.has_executive_summary_pptx || false;
  State.docMode              = data.doc_mode || false;
  State.uploadedDocName      = data.uploaded_doc_name || null;

  DOM.messages.innerHTML = '';
  (data.messages || []).forEach(m => appendMessage(m.role, m.content, m.has_docx));

  if (State.clarificationActive && State.clarificationQuestions.length) {
    showClarificationForm(State.clarificationQuestions, data.clarification_intent || 'procedure');
  } else {
    DOM.inlineClarify.classList.add('hidden');
  }
  if (State.planValidationActive && State.planToValidate.length) {
    showPlanForm(State.planToValidate, data.metadata || {});
  } else {
    DOM.inlinePlan.classList.add('hidden');
  }
  if (State.diagramDraft) showDiagramOverlay(State.diagramDraft);

  if (data.has_docx) DOM.sidebarDownload.classList.remove('hidden');

  // If diagram confirmed, show it in chat
  if (State.diagramData) {
    appendDiagramMessage(State.diagramData, true);
  }

  // If executive summary exists, show it in chat
  if (data.executive_summary) {
    appendExecutiveSummaryMessage(data.executive_summary);
  }

  if ((data.messages || []).length > 0) DOM.landing.classList.add('hidden');
  updateStatus();
  loadSections();
}

// ── SEND MESSAGE ──────────────────────────────────────────────────

async function sendMessage() {
  const text = DOM.chatInput.value.trim();
  if (!text || State.streaming) return;

  DOM.chatInput.value = '';
  DOM.chatInput.style.height = 'auto';
  appendMessage('user', text);
  DOM.landing.classList.add('hidden');

  setBusy(true);
  showTypingIndicator();

  try {
    const data = await api('POST', '/api/message', { message: text });

    if (data.status === 'clarification_needed') {
      State.clarificationActive    = true;
      State.clarificationQuestions = data.questions;
      removeTypingIndicator();
      setBusy(false);
      showClarificationForm(data.questions, data.request_intent || 'procedure');
      return;
    }

    if (data.status === 'streaming') {
      startStream(data.task_id, data.mode);
      return;
    }

    removeTypingIndicator();
    setBusy(false);
  } catch (e) {
    removeTypingIndicator();
    appendMessage('assistant', `❌ Erreur : ${e.message}`);
    setBusy(false);
  }
}

// ── TYPING INDICATOR ─────────────────────────────────────────────

function showTypingIndicator() {
  if ($('typing-indicator')) return;
  const div = document.createElement('div');
  div.id = 'typing-indicator';
  div.className = 'message assistant';
  div.innerHTML = `
    <div class="msg-avatar">🤖</div>
    <div class="msg-bubble typing-bubble">
      <span class="typing-dot"></span>
      <span class="typing-dot"></span>
      <span class="typing-dot"></span>
    </div>`;
  DOM.messages.appendChild(div);
  scrollToBottom();
}

function removeTypingIndicator() {
  const el = $('typing-indicator');
  if (el) el.remove();
}

// ── STREAMING PROGRESS BUBBLE ─────────────────────────────────────

let _streamBubble = null;
let _streamBubbleContent = null;

function createStreamBubble() {
  removeTypingIndicator();
  if (_streamBubble) return;
  const div = document.createElement('div');
  div.id = 'stream-bubble';
  div.className = 'message assistant';
  const content = document.createElement('div');
  content.className = 'msg-bubble';
  content.style.minWidth = '220px';
  content.innerHTML = `<div id="stream-steps"></div>`;
  div.appendChild(document.createElement('div')).className = 'msg-avatar';
  div.querySelector('.msg-avatar').textContent = '🤖';
  div.appendChild(content);
  DOM.messages.appendChild(div);
  _streamBubble = div;
  _streamBubbleContent = content.querySelector('#stream-steps');
  scrollToBottom();
}

function updateStreamBubble(text, isDone = false) {
  if (!_streamBubble) createStreamBubble();
  const line = document.createElement('div');
  line.className = 'msg-progress-step';
  line.innerHTML = isDone
    ? `<span class="step-done">✓</span> <span>${escHtml(text)}</span>`
    : `<span class="step-icon">›</span> <span>${escHtml(text)}</span>`;
  _streamBubbleContent.appendChild(line);
  scrollToBottom();
}

function finalizeStreamBubble() {
  _streamBubble = null;
  _streamBubbleContent = null;
  const el = $('stream-bubble');
  if (el) el.remove();
}

// ── SSE STREAM ────────────────────────────────────────────────────

function startStream(taskId, mode) {
  State.currentTaskId = taskId;
  State.streaming     = true;
  // Show cancel button only during section generation (not analyze/plan/diagram)
  const canCancel = mode === 'generate';
  showProgress(modeLabel(mode), canCancel);
  createStreamBubble();

  const es = new EventSource(`/api/stream/${taskId}`);

  es.onmessage = e => {
    const event = JSON.parse(e.data);
    handleStreamEvent(event, es);
  };

  es.onerror = () => {
    es.close();
    finalizeStreamBubble();
    hideProgress();
    setBusy(false);
  };
}

function handleStreamEvent(event, es) {
  const { type, data } = event;

  if (type === 'ping') return;

  if (type === 'stream_end') {
    es.close();
    State.streaming = false;
    finalizeStreamBubble();
    hideProgress();
    setBusy(false);
    DOM.btnCancel.disabled    = false;
    DOM.btnCancel.textContent = '✕ Annuler';
    return;
  }

  if (type === 'progress') {
    const text = data.text || '';
    if (text) updateStreamBubble(text);
    if (data.step === 'execute' && data.total) {
      updateProgressBar(data.current, data.total);
      DOM.progressLabel.textContent = `Génération… (${data.current}/${data.total})`;
    }
    return;
  }

  if (type === 'plan_ready') {
    es.close();
    State.streaming            = false;
    State.planValidationActive = true;
    State.planToValidate       = data.plan;
    finalizeStreamBubble();
    hideProgress();
    DOM.btnSend.disabled   = false;
    DOM.chatInput.disabled = false;
    appendMessage('assistant', data.message);
    showPlanForm(data.plan, data.metadata || {}, data.matched_source || '', data.improve_mode || false);
    return;
  }

  if (type === 'diagram_preview') {
    es.close();
    State.streaming    = false;
    finalizeStreamBubble();
    hideProgress();
    setBusy(false);
    appendMessage('assistant', data.message);
    State.diagramDraft = data.draft;
    showDiagramOverlay(data.draft);
    return;
  }

  if (type === 'diagram_clarification') {
    es.close();
    State.streaming    = false;
    finalizeStreamBubble();
    hideProgress();
    setBusy(false);
    DOM.btnSend.disabled   = false;
    DOM.chatInput.disabled = false;
    appendMessage('assistant', data.message);
    DOM.chatInput.focus();
    return;
  }

  if (type === 'done') {
    es.close();
    State.streaming      = false;
    finalizeStreamBubble();
    hideProgress();
    setBusy(false);
    DOM.btnCancel.disabled    = false;
    DOM.btnCancel.textContent = '✕ Annuler';
    appendMessage('assistant', data.message, data.has_docx || false);
    // Only mark procedure ready if this was a full procedure generation
    if (!State.docMode) {
      State.procedureReady = true;
      DOM.sidebarDownload.classList.remove('hidden');
      if (data.sections) renderSectionsFromList(data.sections);
      loadSections();
      setStatus('done', '✅ Prêt');
    } else {
      setStatus('done', '✅ Prêt');
    }
    return;
  }

  if (type === 'summary_ready') {
    // Executive summary arrived — render it in chat
    // If this is a standalone summary (no procedure) or doc analysis, also close the stream
    if (data.message) {
      // standalone executive_summary_only or doc_analysis path: stream ends after this
      es.close();
      State.streaming = false;
      finalizeStreamBubble();
      hideProgress();
      setBusy(false);
    }
    if (data.summary) {
      // Set flags to show download buttons (will be available after generation completes)
      State.hasExecutiveSummaryDocx = data.has_docx !== undefined ? data.has_docx : true;
      State.hasExecutiveSummaryPptx = data.has_pptx !== undefined ? data.has_pptx : true;
      appendExecutiveSummaryMessage(data.summary);
    }
    return;
  }

  if (type === 'cancelled') {
    es.close();
    State.streaming = false;
    finalizeStreamBubble();
    hideProgress();   // also hides btnCancel
    setBusy(false);
    DOM.btnCancel.disabled    = false;
    DOM.btnCancel.textContent = '✕ Annuler';
    appendMessage('assistant', `⛔ ${data.message}`);
    setStatus('idle', 'Annulé');
    // Reload sidebar — sections written before cancel are on disk
    loadSections();
    return;
  }

  if (type === 'error') {
    es.close();
    State.streaming = false;
    finalizeStreamBubble();
    hideProgress();
    setBusy(false);
    DOM.btnCancel.disabled    = false;
    DOM.btnCancel.textContent = '✕ Annuler';
    appendMessage('assistant', `❌ **Erreur :** ${data.message}`);
    setStatus('error', '❌ Erreur');
  }

  // ── Redirect to a new stream (e.g. doc analysis → diagram) ──────
  if (type === 'redirect_stream') {
    es.close();
    State.streaming = false;
    finalizeStreamBubble();
    // Start the new stream immediately
    startStream(data.task_id, data.mode || 'diagram_only');
  }
}

function modeLabel(mode) {
  return {
    pdf_convert:            '🔄 Conversion du PDF…',
    analyze_plan:           '🟠 Analyse et planification…',
    generate:               '🟠 Génération en cours…',
    edit:                   '🔧 Application des modifications…',
    diagram_only:           '🔷 Génération du diagramme…',
    executive_summary_only: '📋 Génération du résumé exécutif…',
    doc_analysis:           '📄 Analyse du document…',
  }[mode] || '🟠 Traitement en cours…';
}

// ── PDF / DOCX UPLOAD ─────────────────────────────────────────────

async function uploadPdf(file) {
  const ext = file.name.toLowerCase().split('.').pop();
  if (!['pdf', 'docx'].includes(ext)) {
    showUploadStatus('❌ Seuls les fichiers PDF et DOCX sont acceptés.', true);
    return;
  }
  DOM.uploadStatus.classList.remove('hidden');
  DOM.uploadStatus.style.color = 'var(--grey-700)';
  DOM.uploadStatus.textContent = '⏳ Upload en cours…';

  const form = new FormData();
  form.append('file', file);
  try {
    const data = await apiFormData('/api/doc/upload', form);
    State.docMode       = true;
    State.uploadedDocName = data.filename;
    const charInfo = data.chars ? ` (${Math.round(data.chars / 1000)}k caractères extraits)` : '';
    showUploadStatus(`✅ Document chargé : ${data.filename}${charInfo}`);
    // Show a hint in chat
    appendMessage('assistant',
      `📄 Document **${data.filename}** chargé avec succès.\n\n` +
      `Vous pouvez maintenant :\n` +
      `• Demander un **résumé exécutif** → *"Génère un résumé exécutif"*\n` +
      `• Demander un **diagramme** → *"Crée un diagramme de ce processus"*\n` +
      `• Poser des **questions** sur le contenu → *"Quels sont les acteurs ?"*`
    );
    DOM.landing.classList.add('hidden');
  } catch (e) {
    showUploadStatus(`❌ Erreur upload : ${e.message}`, true);
  }
}

function showUploadStatus(msg, isError = false) {
  DOM.uploadStatus.classList.remove('hidden');
  DOM.uploadStatus.style.color = isError ? 'var(--red)' : 'var(--green-dark)';
  DOM.uploadStatus.textContent = msg;
}

// ── CLARIFICATION FORM ────────────────────────────────────────────

function showClarificationForm(questions, intent = 'procedure') {
  // Adapt subtitle and button label based on intent
  const isDiagram = intent === 'diagram_only';
  $('clarify-sub').textContent = isDiagram
    ? 'Quelques précisions pour générer un diagramme pertinent.'
    : 'Répondez pour que l\'agent puisse générer votre procédure.';
  DOM.btnClarifySubmit.textContent = isDiagram ? 'Générer le diagramme' : 'Envoyer et générer';

  DOM.clarifyQuestions.innerHTML = '';
  questions.forEach((q, i) => {
    const div = document.createElement('div');
    div.className = 'question-item';
    div.innerHTML = `
      <label class="question-label">${i + 1}. ${escHtml(q.question)}</label>
      ${q.context ? `<span class="question-context">${escHtml(q.context)}</span>` : ''}
      <textarea data-idx="${i}" data-question="${escAttr(q.question)}"
        placeholder="Votre réponse…" rows="2"></textarea>`;
    DOM.clarifyQuestions.appendChild(div);
  });
  DOM.inlineClarify.classList.remove('hidden');
  DOM.chatInput.disabled = true;
  DOM.btnSend.disabled   = true;
  scrollToBottom();
}

async function submitClarification(skip = false) {
  const answers = {};
  if (!skip) {
    DOM.clarifyQuestions.querySelectorAll('textarea').forEach(ta => {
      const v = ta.value.trim();
      if (v) answers[ta.dataset.question] = v;
    });
  }
  DOM.inlineClarify.classList.add('hidden');
  DOM.chatInput.disabled = false;
  DOM.btnSend.disabled   = false;
  setBusy(true);
  showTypingIndicator();
  try {
    const data = await api('POST', '/api/clarify/submit', { answers, skip: !!skip });
    if (data.status === 'streaming') {
      startStream(data.task_id, data.mode);
    } else {
      removeTypingIndicator();
      setBusy(false);
    }
  } catch (e) {
    removeTypingIndicator();
    appendMessage('assistant', `❌ Erreur : ${e.message}`);
    setBusy(false);
  }
}

// ── PLAN VALIDATION ───────────────────────────────────────────────

const _TYPE_ICONS = {
  introduction: '📖', champ_application: '🎯', documents_reference: '📚',
  definitions: '📝', acteurs: '👥', diagrammes: '🔷', developpement: '⚙️',
  sous_processus: '⚙️', processus_jalon: '🔄', kpi: '📊', annexes: '📎',
  gouvernance: '🏛️', securite: '🔒', enregistrements_qualite: '📋',
};

function _planExplication(sec) {
  // Build a human-readable explanation from section instructions.
  // Returns { short: "≤130 chars for display", full: "full text for tooltip" }
  const raw = (sec.instructions || '').trim();
  if (!raw) return { short: '—', full: '—' };

  // Strip technical directives and bracket patterns from instructions
  let clean = raw
    .replace(/flowchart\s+\w+/gi, '')
    .replace(/sequenceDiagram|stateDiagram|gantt|classDiagram/gi, '')
    .replace(/\b(diagram_count|has_diagrams|section_type|section_id)\b[^\.\n]*/gi, '')
    .replace(/\[[A-Za-z_]+\]/g, '')
    .replace(/\s{2,}/g, ' ')
    .trim();

  // Take the first meaningful sentence (up to first ". " or end)
  const firstDot = clean.search(/\.\s+[A-ZÀ-Ü]/);
  const short    = firstDot > 30 ? clean.slice(0, firstDot + 1) : clean;

  return {
    short: short.length > 130 ? short.slice(0, 128) + '…' : short,
    full:  clean.length > 300  ? clean.slice(0, 298) + '…' : clean,
  };
}

function showPlanForm(plan, meta, matchedSource = '', improveMode = false) {
  DOM.planProcName.textContent = meta?.processus_nom ? meta.processus_nom : '';

  // Show source badge when improving an existing procedure from the knowledge base
  const badge = $('plan-source-badge');
  if (matchedSource) {
    badge.textContent = improveMode
      ? `Amélioration de : ${matchedSource}`
      : `Basé sur : ${matchedSource}`;
    badge.classList.remove('hidden');
  } else {
    badge.classList.add('hidden');
  }

  DOM.sommaireRows.innerHTML = '';
  plan.forEach((sec, i) => {
    const tags = [sec.has_diagrams ? 'diag.' : '', sec.has_tables ? 'table' : ''].filter(Boolean).join(' ');
    const expl = _planExplication(sec);
    const row  = document.createElement('div');
    row.className   = 'sommaire-row';
    row.dataset.index = i;
    row.innerHTML = `
      <span class="col-check"><input type="checkbox" class="som-checkbox" data-idx="${i}" checked /></span>
      <span class="col-num">${i + 1}</span>
      <span class="col-title" title="${escAttr(sec.title)}">${escHtml(sec.title)}</span>
      <span class="col-expl" title="${escAttr(expl.full)}">${escHtml(expl.short)}</span>
      <span class="col-type">${escHtml(sec.section_type || 'custom')}</span>
      <span class="col-tags">${tags}</span>`;
    const cb = row.querySelector('input[type=checkbox]');
    cb.addEventListener('change', () => row.classList.toggle('excluded', !cb.checked));
    DOM.sommaireRows.appendChild(row);
  });
  DOM.planNotesInput.value = '';
  DOM.inlinePlan.classList.remove('hidden');
  DOM.chatInput.disabled = true;
  DOM.btnSend.disabled   = true;
  scrollToBottom();
}

async function confirmPlan() {
  const included = [];
  DOM.sommaireRows.querySelectorAll('input[type=checkbox]').forEach((cb, i) => {
    if (cb.checked) included.push(i);
  });
  if (included.length === 0) { alert('Sélectionnez au moins une section.'); return; }
  const notes = DOM.planNotesInput.value.trim();
  DOM.inlinePlan.classList.add('hidden');
  DOM.chatInput.disabled = false;
  DOM.btnSend.disabled   = false;
  setBusy(true);
  createStreamBubble();
  try {
    const data = await api('POST', '/api/plan/confirm', { included, notes });
    if (data.status === 'streaming') {
      startStream(data.task_id, data.mode);
    } else {
      finalizeStreamBubble();
      setBusy(false);
    }
  } catch (e) {
    finalizeStreamBubble();
    appendMessage('assistant', `❌ Erreur : ${e.message}`);
    setBusy(false);
  }
}

async function cancelPlan() {
  DOM.inlinePlan.classList.add('hidden');
  DOM.chatInput.disabled = false;
  DOM.btnSend.disabled   = false;
  await api('POST', '/api/plan/cancel');
  appendMessage('assistant', 'Plan annulé. Reformulez votre demande.');
}

// ── DIAGRAM OVERLAY ───────────────────────────────────────────────

function showDiagramOverlay(draft) {
  const title      = draft.title  || 'Diagramme';
  const isMatplot  = draft.render === 'matplotlib';
  State.diagramRender = draft.render || 'matplotlib';

  DOM.diagramOverlayTitle.textContent = `Aperçu : ${title}`;

  // ── Matplotlib: show PNG ────────────────────────────────────────
  DOM.diagramOverlaySub.textContent = 'Diagramme généré — modifiez ou confirmez.';
  DOM.diagramPngSection.classList.remove('hidden');

  // Load PNG with cache bust
  DOM.diagramPngLoading.style.display = 'block';
  DOM.diagramPngImg.style.display     = 'none';
  DOM.diagramPngImg.onload = () => {
    DOM.diagramPngLoading.style.display = 'none';
    DOM.diagramPngImg.style.display     = 'block';
  };
  DOM.diagramPngImg.onerror = () => {
    DOM.diagramPngLoading.textContent = '⚠️ PNG non disponible — confirmez pour générer.';
  };
  DOM.diagramPngImg.src = `/api/diagram/png?t=${Date.now()}`;
  DOM.diagramEditPrompt.value = '';
  DOM.diagramEditStatus.textContent = '';

  DOM.overlayDiagram.classList.remove('hidden');
}

async function applyDiagramEdit() {
  const prompt = DOM.diagramEditPrompt.value.trim();
  if (!prompt) return;
  DOM.diagramEditStatus.textContent = '⏳ Modification en cours…';
  DOM.btnDiagramEdit.disabled = true;
  try {
    const data = await api('POST', '/api/diagram/edit', { prompt });
    if (data.ok) {
      State.diagramDraft = { ...data.diagram };
      State.diagramRender = data.diagram.render || 'matplotlib';
      // Refresh PNG
      DOM.diagramPngLoading.style.display = 'block';
      DOM.diagramPngImg.style.display     = 'none';
      DOM.diagramPngImg.onload = () => {
        DOM.diagramPngLoading.style.display = 'none';
        DOM.diagramPngImg.style.display     = 'block';
      };
      DOM.diagramPngImg.src = `/api/diagram/png?t=${Date.now()}`;
      DOM.diagramEditPrompt.value  = '';
      DOM.diagramEditStatus.textContent = '✅ Diagramme mis à jour';
    } else {
      DOM.diagramEditStatus.textContent = '❌ ' + (data.error || 'Erreur');
    }
  } catch (e) {
    DOM.diagramEditStatus.textContent = '❌ ' + e.message;
  }
  DOM.btnDiagramEdit.disabled = false;
}

async function confirmDiagram() {
  DOM.overlayDiagram.classList.add('hidden');
  setBusy(true);
  try {
    const draft   = State.diagramDraft || {};
    const render  = State.diagramRender || draft.render || 'matplotlib';
    const payload = { diagram_spec: draft.diagram_spec };

    const data = await api('POST', '/api/diagram/confirm', payload);
    if (data.ok) {
      State.diagramData   = data.diagram;
      State.diagramRender = data.diagram.render || render;
      State.hasPng        = data.has_png;
      appendDiagramMessage(data.diagram);
    }
  } catch (e) {
    appendMessage('assistant', `❌ Erreur : ${e.message}`);
  }
  setBusy(false);
}

// ── DIAGRAM IN CHAT ───────────────────────────────────────────────

function appendDiagramMessage(diagram, withDownload = true) {
  const isMatplot  = (diagram.render || State.diagramRender) === 'matplotlib';

  const msgDiv = document.createElement('div');
  msgDiv.className = 'message assistant';

  const avatarDiv = document.createElement('div');
  avatarDiv.className = 'msg-avatar';
  avatarDiv.textContent = '🤖';

  const bubble = document.createElement('div');
  bubble.className = 'msg-bubble';
  bubble.style.maxWidth = '700px';

  const titleEl = document.createElement('div');
  titleEl.className = 'msg-diagram-title';
  titleEl.innerHTML = `🔷 <strong>${escHtml(diagram.title || 'Diagramme')}</strong>`;
  bubble.appendChild(titleEl);

  const diagramEl = document.createElement('div');
  diagramEl.className = 'msg-diagram';

  if (isMatplot && State.hasPng) {
    // Show PNG from server
    const img = document.createElement('img');
    img.src   = `/api/diagram/png?t=${Date.now()}`;
    img.alt   = diagram.title || 'Diagramme';
    img.style.cssText = 'max-width:100%;border:1px solid #e0e0e0;border-radius:6px;box-shadow:0 2px 8px rgba(0,0,0,.08)';
    img.onerror = () => { img.style.display='none'; diagramEl.innerHTML += '<em style="color:#888;font-size:12px">PNG non disponible</em>'; };
    diagramEl.appendChild(img);
  } else {
    diagramEl.innerHTML = '<em style="color:#888;font-size:12px">Diagramme généré</em>';
  }

  bubble.appendChild(diagramEl);

  if (withDownload) {
    const actionsDiv = document.createElement('div');
    actionsDiv.className = 'msg-diagram-actions';

    if (State.hasPng) {
      const pngBtn = document.createElement('button');
      pngBtn.className = 'btn-secondary btn-sm';
      pngBtn.textContent = '⬇ Télécharger PNG';
      pngBtn.onclick = () => window.open('/api/diagram/png', '_blank');
      actionsDiv.appendChild(pngBtn);
    }

    const editBtn = document.createElement('button');
    editBtn.className = 'btn-secondary btn-sm';
    editBtn.textContent = '✏️ Modifier';
    editBtn.onclick = () => {
      State.diagramDraft = { ...diagram };
      showDiagramOverlay(diagram);
    };
    actionsDiv.appendChild(editBtn);

    bubble.appendChild(actionsDiv);
  }

  msgDiv.appendChild(avatarDiv);
  msgDiv.appendChild(bubble);
  DOM.messages.appendChild(msgDiv);
  scrollToBottom();
}

function downloadFile(content, filename, type) {
  const blob = new Blob([content], { type });
  const a    = document.createElement('a');
  a.href     = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
}

// ── EXECUTIVE SUMMARY IN CHAT ─────────────────────────────────────

function appendExecutiveSummaryMessage(summary) {
  const msgDiv = document.createElement('div');
  msgDiv.className = 'message assistant';

  const avatarDiv = document.createElement('div');
  avatarDiv.className = 'msg-avatar';
  avatarDiv.textContent = '🤖';

  const bubble = document.createElement('div');
  bubble.className = 'msg-bubble exec-summary-bubble';
  bubble.style.maxWidth = '720px';

  // ── Header ──
  const header = document.createElement('div');
  header.className = 'exec-summary-header';
  const criticite = summary.niveau_criticite || '';
  const criticiteClass = { 'Élevé': 'crit-high', 'Moyen': 'crit-med', 'Faible': 'crit-low' }[criticite] || 'crit-med';
  header.innerHTML = `
    <span class="exec-summary-icon">📋</span>
    <strong>Résumé Exécutif</strong>
    ${criticite ? `<span class="exec-crit-badge ${criticiteClass}">${escHtml(criticite)}</span>` : ''}
    ${summary.domaine ? `<span class="exec-domain-badge">${escHtml(summary.domaine)}</span>` : ''}`;
  bubble.appendChild(header);

  // ── Objet ──
  if (summary.objet) {
    const objet = document.createElement('p');
    objet.className = 'exec-summary-objet';
    objet.textContent = summary.objet;
    bubble.appendChild(objet);
  }

  // ── Résumé narratif ──
  if (summary.resume_narratif) {
    const narr = document.createElement('div');
    narr.className = 'exec-summary-section';
    narr.innerHTML = `<div class="exec-section-title">Synthèse</div>
      <p class="exec-summary-narrative">${escHtml(summary.resume_narratif)}</p>`;
    bubble.appendChild(narr);
  }

  // ── Acteurs clés ──
  if (summary.acteurs_cles && summary.acteurs_cles.length) {
    const acteurs = document.createElement('div');
    acteurs.className = 'exec-summary-section';
    let rows = summary.acteurs_cles.map(a =>
      `<tr><td class="exec-td-role">${escHtml(a.role || '')}</td><td>${escHtml(a.responsabilite || '')}</td></tr>`
    ).join('');
    acteurs.innerHTML = `<div class="exec-section-title">Acteurs clés</div>
      <table class="exec-table"><tbody>${rows}</tbody></table>`;
    bubble.appendChild(acteurs);
  }

  // ── Points critiques ──
  if (summary.points_critiques && summary.points_critiques.length) {
    const pts = document.createElement('div');
    pts.className = 'exec-summary-section';
    const items = summary.points_critiques.map(p => `<li>${escHtml(p)}</li>`).join('');
    pts.innerHTML = `<div class="exec-section-title">Points critiques</div><ul class="exec-list">${items}</ul>`;
    bubble.appendChild(pts);
  }

  // ── Bénéfices attendus ──
  if (summary.benefices_attendus && summary.benefices_attendus.length) {
    const ben = document.createElement('div');
    ben.className = 'exec-summary-section';
    const items = summary.benefices_attendus.map(b => `<li>${escHtml(b)}</li>`).join('');
    ben.innerHTML = `<div class="exec-section-title">Bénéfices attendus</div><ul class="exec-list">${items}</ul>`;
    bubble.appendChild(ben);
  }

  // ── KPIs ──
  if (summary.indicateurs_performance && summary.indicateurs_performance.length) {
    const kpis = document.createElement('div');
    kpis.className = 'exec-summary-section';
    let rows = summary.indicateurs_performance.map(k =>
      `<tr><td class="exec-td-role">${escHtml(k.kpi || '')}</td><td>${escHtml(k.description || '')}</td><td class="exec-td-cible">${escHtml(k.cible || '—')}</td></tr>`
    ).join('');
    kpis.innerHTML = `<div class="exec-section-title">Indicateurs de performance</div>
      <table class="exec-table">
        <thead><tr><th>KPI</th><th>Description</th><th>Cible</th></tr></thead>
        <tbody>${rows}</tbody>
      </table>`;
    bubble.appendChild(kpis);
  }

  // ── Mots-clés ──
  if (summary.mots_cles && summary.mots_cles.length) {
    const tags = document.createElement('div');
    tags.className = 'exec-summary-tags';
    tags.innerHTML = summary.mots_cles.map(k => `<span class="exec-tag">${escHtml(k)}</span>`).join('');
    bubble.appendChild(tags);
  }

  // ── Download buttons ──
  const actions = document.createElement('div');
  actions.className = 'exec-summary-actions';
  
  // DOCX download (check if available via state)
  if (State.hasExecutiveSummaryDocx) {
    const dlDocxBtn = document.createElement('a');
    dlDocxBtn.href      = '/api/download/executive-summary-docx';
    dlDocxBtn.download  = '';
    dlDocxBtn.className = 'btn-primary btn-sm';
    dlDocxBtn.textContent = '⬇ Document DOCX';
    actions.appendChild(dlDocxBtn);
  }
  
  // PPTX download (check if available via state)
  if (State.hasExecutiveSummaryPptx) {
    const dlPptxBtn = document.createElement('a');
    dlPptxBtn.href      = '/api/download/executive-summary-pptx';
    dlPptxBtn.download  = '';
    dlPptxBtn.className = 'btn-primary btn-sm';
    dlPptxBtn.textContent = '⬇ Présentation PPTX';
    actions.appendChild(dlPptxBtn);
  }
  
  bubble.appendChild(actions);

  msgDiv.appendChild(avatarDiv);
  msgDiv.appendChild(bubble);
  DOM.messages.appendChild(msgDiv);
  scrollToBottom();
}

// ── MESSAGES ──────────────────────────────────────────────────────

function appendMessage(role, content, hasDocx = false) {
  const div    = document.createElement('div');
  div.className = `message ${role}`;

  const avatar = document.createElement('div');
  avatar.className = 'msg-avatar';
  avatar.textContent = role === 'user' ? '👤' : '🤖';

  const bubble = document.createElement('div');
  bubble.className = 'msg-bubble';
  bubble.innerHTML = markdownToHtml(content);

  if (hasDocx) {
    const btn = document.createElement('a');
    btn.className = 'msg-docx-btn';
    btn.href      = '/api/download/docx';
    btn.download  = '';
    btn.innerHTML = '⬇ Télécharger le DOCX';
    bubble.appendChild(btn);
  }

  div.appendChild(avatar);
  div.appendChild(bubble);
  DOM.messages.appendChild(div);
  DOM.landing.classList.add('hidden');
  scrollToBottom();
}

function scrollToBottom() {
  DOM.messages.scrollTop = DOM.messages.scrollHeight;
}

// ── SECTIONS SIDEBAR ──────────────────────────────────────────────

async function loadSections() {
  try {
    const data = await api('GET', '/api/sections');
    renderSections(data.sections || {});
  } catch (e) {}
}

function renderSections(sections) {
  State.sections = sections;
  const entries  = Object.entries(sections);
  if (!entries.length) { DOM.sectionsPreview.innerHTML = ''; return; }

  let html = '<div class="sections-preview-title">📄 Sections</div>';
  entries.forEach(([sid, s]) => {
    const tags = [
      s.has_diagrams     ? '🔷' : '',
      s.has_tables       ? '📊' : '',
      s.has_sous_sections? '📑' : '',
    ].filter(Boolean);
    html += `
      <div class="section-item">
        <div class="section-item-title">${escHtml(s.titre)}</div>
        ${s.description ? `<div class="section-item-desc">${escHtml(s.description)}</div>` : ''}
        ${tags.length ? `<div class="section-tags">${tags.map(t => `<span class="section-tag">${t}</span>`).join('')}</div>` : ''}
      </div>`;
  });
  DOM.sectionsPreview.innerHTML = html;
  const n = entries.length;
  DOM.docxMeta.textContent = `${n} section${n > 1 ? 's' : ''} · Procedure`;
}

function renderSectionsFromList(list) {
  const sections = {};
  list.forEach(s => { sections[s.id] = { titre: s.titre }; });
  renderSections(sections);
}

// ── RESET ─────────────────────────────────────────────────────────

async function resetSession() {
  if (!confirm('Réinitialiser la session ? Toute la procédure sera perdue.')) return;
  await api('POST', '/api/reset');
  location.reload();
}

// ── PROGRESS (strip only) ─────────────────────────────────────────

function showProgress(label, showCancel = false) {
  DOM.progressArea.classList.remove('hidden');
  DOM.progressLabel.textContent = label;
  DOM.progressBarWrap.classList.add('hidden');
  DOM.progressBar.style.width = '0%';
  if (showCancel) {
    DOM.btnCancel.classList.remove('hidden');
  } else {
    DOM.btnCancel.classList.add('hidden');
  }
}

function hideProgress() {
  DOM.progressArea.classList.add('hidden');
  DOM.btnCancel.classList.add('hidden');
}

function addProgressLine(text) { /* no-op — progress shown in stream bubble */ }

function updateProgressBar(current, total) {
  DOM.progressBarWrap.classList.remove('hidden');
  const pct = Math.round((current / total) * 100);
  DOM.progressBar.style.width = pct + '%';
  // Show cancel button during section generation
  DOM.btnCancel.classList.remove('hidden');
}

// ── CANCEL GENERATION ─────────────────────────────────────────────

async function cancelGeneration() {
  DOM.btnCancel.disabled    = true;
  DOM.btnCancel.textContent = '⏳ Annulation…';
  try {
    await api('POST', '/api/cancel');
  } catch (e) {
    console.warn('Cancel error:', e);
  }
  // UI will be updated when the 'cancelled' SSE event arrives
}

// ── STATUS / BUSY ─────────────────────────────────────────────────

function setBusy(busy) {
  DOM.btnSend.disabled   = busy;
  DOM.chatInput.disabled = busy;
  if (busy) setStatus('running', '⏳ En cours…');
}

function setStatus(type, label) {
  DOM.statusBadge.className   = `badge badge-${type}`;
  DOM.statusBadge.textContent = label;
}

function updateStatus() {
  if (State.procedureReady) setStatus('done', '✅ Prêt');
  else setStatus('idle', 'Prêt');
}

// ── API HELPERS ───────────────────────────────────────────────────

async function api(method, url, body = null) {
  const opts = {
    method,
    headers: { 'Content-Type': 'application/json' },
    credentials: 'same-origin',
  };
  if (body) opts.body = JSON.stringify(body);
  const res = await fetch(url, opts);
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.error || `HTTP ${res.status}`);
  }
  return res.json();
}

async function apiFormData(url, form) {
  const res = await fetch(url, { method: 'POST', body: form, credentials: 'same-origin' });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.error || `HTTP ${res.status}`);
  }
  return res.json();
}

// ── MARKDOWN → HTML ───────────────────────────────────────────────

function markdownToHtml(text) {
  if (!text) return '';
  let h = escHtml(text);
  h = h.replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>');
  h = h.replace(/(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)/g, '<em>$1</em>');
  h = h.replace(/`([^`]+)`/g, '<code>$1</code>');
  h = h.replace(/\n/g, '<br>');
  return h;
}

function escHtml(str) {
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function escAttr(str) {
  return String(str).replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}
