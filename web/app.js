(function () {
  'use strict';

  var config = null;
  var visitId = null;
  var captureKey = null;
  var sending = false;
  var formStarted = false;

  var form = document.querySelector('.lead-form');
  var alertBox = document.querySelector('[data-form-alert]');
  var errorList = document.querySelector('[data-error-list]');
  var submitButton = document.querySelector('[data-submit]');
  var statusText = document.querySelector('[data-form-status]');
  var outcomePanel = document.querySelector('[data-outcome-panel]');
  var configError = document.querySelector('#config-erro');
  var configRetry = document.querySelector('#config-retry');

  var segmentLabels = {
    autonomo: 'Autônomo'
  };

  function newKey() {
    if (window.crypto && typeof window.crypto.randomUUID === 'function') {
      return window.crypto.randomUUID();
    }
    var bytes = new Uint8Array(16);
    window.crypto.getRandomValues(bytes);
    return Array.from(bytes).map(function (byte) {
      return byte.toString(16).padStart(2, '0');
    }).join('');
  }

  function getVisitId() {
    if (visitId) return visitId;
    var stored = null;
    try {
      stored = window.sessionStorage.getItem('sitos_visit_id');
    } catch (error) {
      stored = null;
    }
    if (stored && /^[0-9a-f-]{36}$/i.test(stored)) {
      visitId = stored;
      return visitId;
    }
    visitId = newKey();
    try {
      window.sessionStorage.setItem('sitos_visit_id', visitId);
    } catch (error) {
      visitId = visitId;
    }
    return visitId;
  }

  function readAttribution() {
    var allowed = (config && config.allowed_params) || [];
    var params = new URLSearchParams(window.location.search);
    var result = {};
    allowed.forEach(function (name) {
      var value = params.get(name);
      if (value !== null && value.trim()) {
        var normalized = value.trim().toLowerCase();
        if (name !== 'utm_content' || /^[a-z0-9][a-z0-9_-]{0,79}$/.test(normalized)) {
          result[name] = normalized;
        }
      }
    });
    return result;
  }

  function copyFor(key) {
    var page = config.landing_page;
    var values = {
      eyebrow: page.eyebrow,
      headline: page.headline,
      support: page.support,
      pain: page.pain,
      cta: page.cta,
      evidence_example: page.evidence_example,
      consent_text: config.consent.text,
      privacy_link: config.consent.privacy_url
    };
    return values[key];
  }

  function selectedService() {
    var slug = document.querySelector('#servico').value;
    return (config.service_types || []).find(function (item) { return item.slug === slug; });
  }

  function formatToken(value, label) {
    if (value === null || value === undefined) {
      return label + ' a definir pelo profissional';
    }
    return value + ' dias';
  }

  function formatX() {
    var service = selectedService();
    return formatToken(service && service.x_days, 'X');
  }

  function formatR() {
    var service = selectedService();
    return formatToken(service && service.r_days, 'R');
  }

  function updateTokens() {
    var xText = formatX();
    var rText = formatR();
    document.querySelectorAll('[data-token="x"]').forEach(function (node) { node.textContent = xText; });
    document.querySelectorAll('[data-token="r"]').forEach(function (node) { node.textContent = rText; });
  }

  function fillSelect(selector, items, labelFor) {
    var select = document.querySelector(selector);
    select.textContent = '';
    var placeholder = document.createElement('option');
    placeholder.value = '';
    placeholder.textContent = 'Selecione';
    select.appendChild(placeholder);
    items.forEach(function (item) {
      var option = document.createElement('option');
      option.value = item.value;
      option.textContent = labelFor(item);
      select.appendChild(option);
    });
  }

  function applyConfig() {
    document.querySelectorAll('[data-copy]').forEach(function (node) {
      var value = copyFor(node.dataset.copy);
      if (value !== undefined && value !== null) node.textContent = value;
    });
    document.querySelectorAll('[data-copy="privacy_link"]').forEach(function (node) {
      node.setAttribute('href', config.consent.privacy_url);
    });

    fillSelect('#segmento', (config.segments || []).map(function (slug) {
      return { value: slug, label: segmentLabels[slug] || slug };
    }), function (item) { return item.label; });
    fillSelect('#servico', config.service_types || [], function (item) { return item.label; });
    fillSelect('#porte', config.team_size_ranges || [], function (item) { return item.label; });

    var segment = document.querySelector('#segmento');
    if (segment.options.length > 1) segment.selectedIndex = 1;

    updateTokens();
    submitButton.disabled = false;
    configError.hidden = true;
  }

  function postJson(path, body, key) {
    return fetch(path, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'Idempotency-Key': key
      },
      body: JSON.stringify(body)
    }).then(function (response) {
      return response.json().then(function (payload) {
        return { status: response.status, body: payload };
      }).catch(function () {
        return { status: response.status, body: {} };
      });
    });
  }

  function sendEvent(tipo) {
    if (!config) return Promise.resolve(null);
    return postJson('/v1/events', {
      tipo: tipo,
      occurred_at: new Date().toISOString(),
      visit_id: getVisitId(),
      landing_page_slug: config.landing_page.slug,
      attribution: readAttribution()
    }, newKey()).catch(function () { return null; });
  }

  function clearErrors() {
    document.querySelectorAll('[data-field-wrap]').forEach(function (wrapper) {
      wrapper.querySelectorAll('input, select').forEach(function (field) {
        field.removeAttribute('aria-invalid');
      });
      wrapper.querySelectorAll('.field-error').forEach(function (node) {
        node.textContent = '';
        node.hidden = true;
      });
    });
    alertBox.hidden = true;
    errorList.textContent = '';
  }

  function setFieldError(id, message) {
    var field = document.getElementById(id);
    if (!field) return;
    field.setAttribute('aria-invalid', 'true');
    var wrapper = field.closest('[data-field-wrap]');
    var error = wrapper && wrapper.querySelector('.field-error');
    if (error) {
      error.textContent = message;
      error.hidden = false;
    }
  }

  function showAlert(errors) {
    errorList.textContent = '';
    Object.keys(errors).forEach(function (field) {
      var item = document.createElement('li');
      item.textContent = errors[field];
      errorList.appendChild(item);
    });
    alertBox.hidden = false;
    alertBox.focus();
  }

  function clientErrors() {
    var errors = {};
    if (document.querySelector('#nome').value.trim().length < 2) errors.nome = 'Informe seu nome.';
    if (!document.querySelector('#contato').value.trim()) errors.contato = 'Informe e-mail ou WhatsApp.';
    if (!document.querySelector('#segmento').value) errors.segmento = 'Selecione o segmento.';
    if (!document.querySelector('#servico').value) errors.servico = 'Selecione o tipo de serviço.';
    if (!document.querySelector('#porte').value) errors.porte = 'Selecione o porte da equipe.';
    if (!document.querySelector('#consentimento').checked) errors.consentimento = 'Autorização necessária.';
    return errors;
  }

  function fieldLabel(field) {
    var labels = {
      nome: 'Nome',
      contato: 'E-mail ou WhatsApp',
      empresa: 'Empresa',
      segmento: 'Segmento',
      service_type_slug: 'Tipo de serviço',
      servico: 'Tipo de serviço',
      porte: 'Porte da equipe',
      porte_equipe: 'Porte da equipe',
      landing_page_slug: 'Página',
      consentimento: 'Autorização',
      'consent.accepted': 'Autorização',
      'consent.version': 'Autorização',
      'consent.purposes': 'Autorização',
      occurred_at: 'Data do envio'
    };
    return labels[field] || field;
  }

  function showOutcome(title, message, options) {
    outcomePanel.textContent = '';
    var card = document.createElement('section');
    card.className = 'outcome';
    card.tabIndex = -1;
    card.setAttribute('role', options.role || 'status');
    var heading = document.createElement('h3');
    heading.textContent = title;
    var paragraph = document.createElement('p');
    paragraph.textContent = message;
    card.appendChild(heading);
    card.appendChild(paragraph);

    if (options.benefitUrl) {
      var link = document.createElement('p');
      var anchor = document.createElement('a');
      anchor.href = options.benefitUrl;
      anchor.textContent = 'Ver planilha de organização de gastos';
      link.appendChild(anchor);
      card.appendChild(link);
    }

    if (options.buttonLabel) {
      var button = document.createElement('button');
      button.type = 'button';
      button.className = 'secondary';
      button.textContent = options.buttonLabel;
      button.addEventListener('click', function () {
        outcomePanel.textContent = '';
        if (options.onClose) options.onClose();
        card.focus();
      });
      card.appendChild(button);
    }
    outcomePanel.appendChild(card);
    card.focus();
  }

  function hideFields() {
    form.querySelectorAll('.field, .consent, .submit').forEach(function (node) {
      node.hidden = true;
    });
  }

  function showConfirmation(body) {
    hideFields();
    var message = body.message + ' No fluxo, você verá a próxima manutenção calculada com ' +
      formatX() + ' e o lembrete enviado ' + formatR() + ' antes da data prevista. ' +
      'O responsável comercial será avisado em horário comercial.';
    showOutcome('Recebemos seu pedido.', message, { benefitUrl: body.benefit_url, role: 'status' });
  }

  function showDuplicate(body) {
    showOutcome('Já identificamos este contato.', body.message || 'Não criamos um novo cadastro. O atendimento segue com o contato existente.', {
      benefitUrl: body.benefit_url,
      role: 'status',
      buttonLabel: 'Fechar aviso',
      onClose: function () {
        submitButton.disabled = false;
      }
    });
  }

  function showError(message, keepKey) {
    if (!keepKey) captureKey = null;
    showOutcome('Não foi possível enviar.', message || 'Seus dados continuam no formulário. Você pode tentar de novo.', {
      role: 'alert',
      buttonLabel: 'Tentar novamente',
      onClose: function () {
        submitButton.disabled = false;
        statusText.textContent = '';
      }
    });
  }

  function buildPayload() {
    var purposes = ['atendimento', 'material_gastos'];
    if (document.querySelector('#contato-comercial').checked) purposes.push('contato_comercial');
    var empresa = document.querySelector('#empresa').value.trim();
    return {
      occurred_at: new Date().toISOString(),
      landing_page_slug: config.landing_page.slug,
      visit_id: getVisitId(),
      nome: document.querySelector('#nome').value.trim(),
      contato: document.querySelector('#contato').value.trim(),
      empresa: empresa || null,
      segmento: document.querySelector('#segmento').value,
      service_type_slug: document.querySelector('#servico').value,
      porte_equipe: parseInt(document.querySelector('#porte').value, 10),
      consent: {
        accepted: document.querySelector('#consentimento').checked,
        version: config.consent.version,
        purposes: purposes
      },
      attribution: readAttribution()
    };
  }

  function onValidationError(body) {
    var errors = body.field_errors || {};
    var display = {};
    Object.keys(errors).forEach(function (field) {
      var id = field === 'service_type_slug' ? 'servico' : field;
      id = id === 'porte_equipe' ? 'porte' : id;
      id = id === 'consent.accepted' || id === 'consent.version' || id === 'consent.purposes'
        ? 'consentimento'
        : id;
      setFieldError(id, errors[field]);
      display[fieldLabel(field)] = errors[field];
    });
    showAlert(display);
  }

  function submitCapture(event) {
    event.preventDefault();
    if (sending || !config) return;
    clearErrors();
    var errors = clientErrors();
    if (Object.keys(errors).length) {
      var display = {};
      Object.keys(errors).forEach(function (field) {
        setFieldError(field, errors[field]);
        display[fieldLabel(field)] = errors[field];
      });
      showAlert(display);
      return;
    }

    if (!formStarted) {
      formStarted = true;
      sendEvent('form_start');
    }
    if (!captureKey) captureKey = newKey();

    sending = true;
    form.setAttribute('aria-busy', 'true');
    submitButton.disabled = true;
    statusText.textContent = 'Enviando…';

    postJson('/v1/captures', buildPayload(), captureKey).then(function (result) {
      sending = false;
      form.removeAttribute('aria-busy');
      statusText.textContent = '';
      var body = result.body || {};
      if (result.status === 201 || body.code === 'CAPTURE_CREATED') {
        showConfirmation(body);
        return;
      }
      if (body.code === 'CAPTURE_DUPLICATE') {
        submitButton.disabled = true;
        showDuplicate(body);
        return;
      }
      submitButton.disabled = false;
      if (result.status === 422) {
        onValidationError(body);
        showError('Revise os campos destacados.', true);
        return;
      }
      if (result.status === 409 && body.code === 'IDEMPOTENCY_KEY_REUSE') {
        captureKey = null;
      }
      showError(body.message, result.status !== 409);
    }).catch(function () {
      sending = false;
      form.removeAttribute('aria-busy');
      statusText.textContent = '';
      submitButton.disabled = false;
      showError(null, true);
    });
  }

  function loadConfig() {
    configError.hidden = true;
    return fetch('/v1/public/config', { headers: { 'Accept': 'application/json' } })
      .then(function (response) {
        if (!response.ok) throw new Error('config unavailable');
        return response.json();
      })
      .then(function (value) {
        config = value;
        applyConfig();
        return sendEvent('landing_view');
      })
      .catch(function () {
        configError.hidden = false;
        configError.focus();
      });
  }

  form.addEventListener('submit', submitCapture);
  form.addEventListener('focusin', function () {
    if (!formStarted) {
      formStarted = true;
      sendEvent('form_start');
    }
  });
  document.querySelector('#servico').addEventListener('change', updateTokens);
  configRetry.addEventListener('click', loadConfig);
  loadConfig();
})();
