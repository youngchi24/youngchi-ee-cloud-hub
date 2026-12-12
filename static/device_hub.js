(() => {
  const $ = (id) => document.getElementById(id);
  let devices = [];
  let screenSocket = null;
  let lastObjectUrl = null;
  let pointerStart = null;

  const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const when = (ms) => ms ? new Date(Number(ms)).toLocaleString() : '—';
  const duration = (s) => `${Math.floor(Number(s || 0) / 60)}m ${Number(s || 0) % 60}s`;
  const api = async (url, options = {}) => {
    const response = await fetch(url, {credentials: 'same-origin', ...options, headers: {'Content-Type':'application/json', ...(options.headers || {})}});
    if (!response.ok) {
      let detail = `Request failed (${response.status})`;
      try { const data = await response.json(); detail = data.detail || detail; } catch (_) {}
      throw new Error(detail);
    }
    return response.status === 204 ? null : response.json();
  };

  function renderDeviceOptions() {
    const active = devices.filter(d => !d.revoked);
    const smsDevice = $('sms-device');
    const mirrorDevice = $('mirror-device');
    const priorSms = smsDevice.value;
    const priorMirror = mirrorDevice.value;
    smsDevice.innerHTML = '<option value="">Select a connected phone</option>' + active.map(d => `<option value="${esc(d.id)}">${esc(d.name)}${d.online ? ' · online' : ' · offline'}</option>`).join('');
    mirrorDevice.innerHTML = '<option value="">Select a connected phone</option>' + active.map(d => `<option value="${esc(d.id)}">${esc(d.name)}${d.online ? ' · online' : ' · offline'}</option>`).join('');
    if (active.some(d => d.id === priorSms)) smsDevice.value = priorSms;
    if (active.some(d => d.id === priorMirror)) mirrorDevice.value = priorMirror;
    updateSimOptions();
  }

  function updateSimOptions() {
    const device = devices.find(d => d.id === $('sms-device').value);
    const select = $('sms-sim');
    const sims = device?.sim_cards || [];
    select.innerHTML = '<option value="">Default SMS SIM</option>' + sims.map(s => {
      const id = s.subscriptionId ?? s.subscription_id;
      if (id === undefined || id === null) return '';
      const label = s.displayName || s.carrier || `SIM ${Number(s.slotIndex ?? 0) + 1}`;
      return `<option value="${esc(id)}">${esc(label)}</option>`;
    }).join('');
  }

  async function loadDevices() {
    devices = await api('/api/dashboard/devices');
    $('device-total').textContent = String(devices.filter(d => !d.revoked).length);
    $('device-online').textContent = String(devices.filter(d => d.online).length);
    const visible = devices.filter(d => !d.revoked);
    $('device-list').innerHTML = visible.length ? visible.map(d => {
      const sims = (d.sim_cards || []).map(s => esc(s.displayName || s.carrier || `SIM ${Number(s.slotIndex ?? 0)+1}`)).join(' · ') || 'SIM details not shared';
      return `<article class="device-card"><div class="device-card-top"><div><strong>${esc(d.name)}</strong><div class="muted small">${esc(d.model || 'Android device')} · Android ${esc(d.android_version || 'version unavailable')}</div></div><span class="status-dot ${d.online ? 'online' : 'offline'}">${d.online ? 'Online' : 'Offline'}</span></div><p class="small muted">${sims}</p><p class="small muted">Battery: ${d.battery_percent == null ? 'Unknown' : `${esc(d.battery_percent)}%`}</p><p class="small muted">Last seen: ${d.last_seen ? esc(new Date(d.last_seen).toLocaleString()) : 'Never'}</p><button class="text-button revoke-device" data-id="${esc(d.id)}" type="button">Revoke access</button></article>`;
    }).join('') : '<p class="muted">No phones paired yet. Generate a pairing code to connect your first phone.</p>';
    renderDeviceOptions();
  }

  async function loadSms() {
    const rows = await api('/api/dashboard/sms?limit=200');
    $('sms-rows').innerHTML = rows.length ? rows.map(r => `<tr><td><span class="tag">${esc(r.direction)}</span></td><td>${esc(r.address)}</td><td class="message-cell">${esc(r.body)}</td><td>${esc(r.device_name || r.device_id)}<br><span class="muted small">SIM ${esc(r.sim_subscription_id ?? 'default')}</span></td><td>${esc(when(r.timestamp_ms))}</td><td>${esc(r.status)}</td></tr>`).join('') : '<tr><td colspan="6" class="muted">No synchronized SMS messages yet.</td></tr>';
  }

  async function loadCalls() {
    const rows = await api('/api/dashboard/calls?limit=200');
    $('call-rows').innerHTML = rows.length ? rows.map(r => `<tr><td>${esc(r.call_type)}</td><td>${esc(r.phone_number)}</td><td>${esc(r.contact_name || '—')}</td><td>${esc(r.device_name || r.device_id)}</td><td>${esc(when(r.timestamp_ms))}</td><td>${esc(duration(r.duration_seconds))}</td></tr>`).join('') : '<tr><td colspan="6" class="muted">No call records synchronized yet.</td></tr>';
  }

  $('new-pairing').addEventListener('click', async () => {
    $('pairing-error').textContent = '';
    try {
      const data = await api('/api/dashboard/pairing-code', {method:'POST', body:'{}'});
      $('pairing-code').textContent = data.code;
      $('pairing-expiry').textContent = `Expires ${new Date(data.expires_at).toLocaleTimeString()}`;
      $('pairing-result').hidden = false;
    } catch (e) { $('pairing-error').textContent = e.message; }
  });
  $('copy-pairing').addEventListener('click', async () => {
    try { await navigator.clipboard.writeText($('pairing-code').textContent); $('copy-pairing').textContent = 'Copied'; }
    catch (_) { $('pairing-error').textContent = 'Clipboard unavailable; select and copy the code manually.'; }
  });
  $('refresh-devices').addEventListener('click', () => loadDevices().catch(e => alert(e.message)));
  $('refresh-sms').addEventListener('click', () => loadSms().catch(e => alert(e.message)));
  $('refresh-calls').addEventListener('click', () => loadCalls().catch(e => alert(e.message)));
  $('sms-device').addEventListener('change', updateSimOptions);

  $('device-list').addEventListener('click', async (event) => {
    const button = event.target.closest('.revoke-device');
    if (!button) return;
    if (!confirm('Revoke this phone\'s Cloud Hub access? The phone will need to pair again.')) return;
    try { await api(`/api/dashboard/devices/${encodeURIComponent(button.dataset.id)}/revoke`, {method:'POST', body:'{}'}); await loadDevices(); }
    catch (e) { alert(e.message); }
  });

  $('sms-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    $('sms-result').textContent = 'Queueing…';
    const subscription = $('sms-sim').value;
    try {
      const data = await api('/api/dashboard/sms/send', {method:'POST', body:JSON.stringify({
        device_id: $('sms-device').value,
        sim_subscription_id: subscription === '' ? null : Number(subscription),
        recipient: $('sms-recipient').value,
        body: $('sms-body').value
      })});
      $('sms-result').textContent = `SMS #${data.id} queued. ${data.note}`;
      $('sms-body').value = '';
      await loadSms();
    } catch (e) { $('sms-result').textContent = e.message; }
  });

  function closeScreen() {
    if (screenSocket) { screenSocket.close(); screenSocket = null; }
    $('phone-screen').hidden = true;
    $('screen-placeholder').hidden = false;
    if (lastObjectUrl) { URL.revokeObjectURL(lastObjectUrl); lastObjectUrl = null; }
  }
  $('connect-screen').addEventListener('click', () => {
    closeScreen();
    const deviceId = $('mirror-device').value;
    if (!deviceId) { $('screen-status').textContent = 'Select a phone first.'; return; }
    const scheme = location.protocol === 'https:' ? 'wss:' : 'ws:';
    screenSocket = new WebSocket(`${scheme}//${location.host}/ws/dashboard/screen/${encodeURIComponent(deviceId)}`);
    screenSocket.binaryType = 'blob';
    screenSocket.onopen = () => $('screen-status').textContent = 'Connected to viewer. Start screen sharing from the Android companion.';
    screenSocket.onmessage = (event) => {
      if (typeof event.data === 'string') return;
      if (lastObjectUrl) URL.revokeObjectURL(lastObjectUrl);
      lastObjectUrl = URL.createObjectURL(event.data);
      $('phone-screen').src = lastObjectUrl;
      $('phone-screen').hidden = false;
      $('screen-placeholder').hidden = true;
      $('screen-status').textContent = 'Receiving live screen frames.';
    };
    screenSocket.onerror = () => $('screen-status').textContent = 'Screen stream connection failed. Check that the phone is paired and sharing its screen.';
    screenSocket.onclose = () => $('screen-status').textContent = 'Viewer disconnected.';
  });

  function sendRemotePoints(type, points) {
    if (!$('remote-control-enabled').checked) return;
    if (!screenSocket || screenSocket.readyState !== WebSocket.OPEN) return;
    screenSocket.send(JSON.stringify({type, points}));
  }
  $('phone-screen').addEventListener('pointerdown', (event) => {
    if (!$('remote-control-enabled').checked) return;
    const rect = event.currentTarget.getBoundingClientRect();
    pointerStart = {x: Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width)), y: Math.min(1, Math.max(0, (event.clientY - rect.top) / rect.height))};
  });
  $('phone-screen').addEventListener('pointerup', (event) => {
    if (!pointerStart || !$('remote-control-enabled').checked) { pointerStart = null; return; }
    const rect = event.currentTarget.getBoundingClientRect();
    const end = {x: Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width)), y: Math.min(1, Math.max(0, (event.clientY - rect.top) / rect.height))};
    const distance = Math.hypot(end.x - pointerStart.x, end.y - pointerStart.y);
    if (distance < 0.025) sendRemotePoints('tap', [pointerStart]);
    else sendRemotePoints('swipe', [pointerStart, end]);
    pointerStart = null;
  });
  window.addEventListener('beforeunload', closeScreen);

  Promise.all([loadDevices(), loadSms(), loadCalls()]).catch((e) => console.error('Cloud Hub loading failed:', e));
  window.setInterval(() => loadDevices().catch(() => {}), 15000);
  window.setInterval(() => { loadSms().catch(() => {}); loadCalls().catch(() => {}); }, 30000);
})();
