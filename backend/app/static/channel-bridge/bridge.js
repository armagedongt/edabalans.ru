(function () {
  'use strict';

  let target = JSON.parse(document.getElementById('destination').textContent);
  const status = document.getElementById('status');
  const button = document.getElementById('open-post');
  const app = window.Telegram && window.Telegram.WebApp;
  let navigationRequested = false;
  button.href = target;

  function record(event, granted) {
    fetch('/apps/channel-bridge/event', {
      method: 'POST', credentials: 'omit', cache: 'no-store', keepalive: true,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ init_data: app.initData, event, granted: granted == null ? null : granted })
    }).catch(function () { /* Analytics never delay opening the channel. */ });
  }

  function continueToChannel(requestWriteAccess) {
    if (navigationRequested) return;
    if (requestWriteAccess === true &&
        typeof app.requestWriteAccess === 'function' && app.isVersionAtLeast('6.9')) {
      try {
        record('channel_permission_requested');
        app.requestWriteAccess(function (granted) {
          record('channel_permission_result', granted);
          if (!navigationRequested) openPost();
        });
      } catch (_) {
        record('channel_permission_unavailable');
        openPost();
      }
    } else {
      if (requestWriteAccess === true) record('channel_permission_unavailable');
      openPost();
    }
  }

  function openPost() {
    if (typeof app.openTelegramLink !== 'function') return;
    try {
      // Android guards SDK link commands without a recent in-app tap. Its
      // WebView handles ordinary t.me navigation through the native client.
      if (app.platform === 'android' || app.platform === 'android_x') {
        window.location.replace(target);
      } else {
        app.openTelegramLink(target);
      }
    } catch (error) {
      window.EdabalansBrowserErrors?.report('bridge-open', error, {surface: 'channel-bridge'});
      status.textContent = 'Если канал не открылся, нажмите «Открыть канал».';
      return;
    }
    navigationRequested = true;
    record('channel_open_requested');
    // Desktop was verified by the owner. On mobile, let Telegram finish the
    // navigation; an immediate close can discard it or hide the fallback card.
    if (app.platform === 'tdesktop' || app.platform === 'macos') {
      try { app.close(); } catch (_) { /* Keep the channel link usable. */ }
    }
  }

  if (!app || !app.initData) {
    return;
  }
  button.addEventListener('click', function () {
    // Let the link navigate even if the Telegram SDK silently ignores a command.
    navigationRequested = true;
    record('channel_open_requested');
  });
  app.ready();

  const controller = new AbortController();
  const timer = setTimeout(function () { controller.abort(); }, 3000);
  fetch('/apps/channel-bridge/verify', {
    method: 'POST',
    credentials: 'omit',
    cache: 'no-store',
    referrerPolicy: 'no-referrer',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ init_data: app.initData }),
    signal: controller.signal
  }).then(function (response) {
    if (!response.ok) throw Object.assign(new Error('Verification unavailable'), {status: response.status});
    return response.json();
  }).then(function (data) {
    if (typeof data.destination !== 'string' || !/^https:\/\/t\.me\/Fitness_Talks\/[1-9][0-9]*$/.test(data.destination)) throw new Error('Unexpected destination');
    target = data.destination;
    button.href = target;
    const user = app.initDataUnsafe && app.initDataUnsafe.user;
    const alreadyAllowed = user && user.allows_write_to_pm === true;
    continueToChannel(data.request_write_access === true && !alreadyAllowed);
  }).catch(function (error) {
    if (!navigationRequested) {
      const failure = controller.signal.aborted
        ? Object.assign(new Error('Bridge verification timed out'), {status: 504}) : error;
      window.EdabalansBrowserErrors?.report('bridge-open', failure, {surface: 'channel-bridge'});
      status.textContent = 'Если канал не открылся, нажмите «Открыть канал».';
    }
  }).finally(function () { clearTimeout(timer); });
}());
